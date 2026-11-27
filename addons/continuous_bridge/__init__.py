"""Continuous Bridge — MODO-style continuous bridge for Blender 5.3.

Interactive modal tool: click edge loops / face clusters IN THE ORDER you want
them bridged (Blender has no selection-order tracking; this tool builds the
order from your clicks). Live preview, one undo step on confirm.

Usage (Edit Mode, single active mesh):
  * Ctrl+Shift+Alt+B  (or Ctrl+E > Continuous Bridge, or RMB context menu)
  * LMB        pick a loop/chain (edge) or face/cluster (face) as next span
  * Shift+LMB  add hit face to the last face cluster
  * LMB on an already picked loop/cluster removes that span
  * Backspace  remove last span
  * Wheel / +- segments per span      Left/Right arrows: twist
  * T          tension drag (mouse X)  Shift+Wheel: tension
  * V          Linear <-> Curve        C: Close Bridges (>=3 spans)
  * F          flip normals            X: remove source faces
  * Enter/Space confirm                Esc/RMB cancel (mesh untouched)
  * MMB orbit/pan passes through.

Notes:
  * Unequal loop counts are equalized chain-wide by subdividing loop edges
    (largest-remainder distribution). Bridge faces are ALWAYS quads; adjacent
    source faces may become n-gons (same behaviour as Auto Bridge v4).
  * Curve mode blends a cubic Hermite arc (through loop centroids) with the
    straight chord by Tension; tension=0 is exactly Linear.
  * Auto Connection (A, default ON) welds two OPEN chains to the surrounding
    boundary flanks with a Coons patch, so the bridge follows the surface
    curvature instead of cutting a straight chord. The across-row count comes
    from the flank vert count (equalized, largest-remainder), not `segments`;
    rows still follow `segments` for pairs without flanks.
  * Helpers adapted from auto_bridge_addon.py (chain ordering/extraction),
    prefixed _cb_ to keep the two files independent.
"""

bl_info = {
    "name": "Continuous Bridge (MODO style)",
    "author": "Michele Faccoli",
    "version": (1, 0, 0),
    "blender": (5, 0, 0),
    "location": "Edit Mode > Ctrl+E > Continuous Bridge | Ctrl+Alt+Shift+B",
    "description": "MODO-style continuous bridge: click loops or face clusters in "
                   "order with live preview; segments, twist, curve, tension, close",
    "category": "Mesh",
}

import math
import os

import bpy
import bmesh
import gpu
import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed
from gpu_extras.batch import batch_for_shader
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree
from bpy_extras import view3d_utils

# ==============================================================================
# CONSTANTS
# ==============================================================================

PICK_RADIUS_PX = 18.0
PICK_RADIUS_FACE_PX = 12.0
MAX_SEGMENTS = 64
MAX_LOOP_VERTS = 4096
TWIST_SAMPLE_CAP = 128
PREVIEW_VERT_BUDGET = 200_000

COL_LOOP_PICKED = (0.15, 0.85, 1.00, 1.0)
COL_LOOP_HOVER = (1.00, 0.65, 0.10, 1.0)
COL_RING = (0.55, 0.85, 1.00, 0.55)
COL_SURFACE = (0.15, 0.85, 1.00, 0.15)
COL_ERROR = (1.00, 0.30, 0.30, 1.0)

VERSION = "v1.0"


# ==============================================================================
# PURE GEOMETRY CORE  (no bpy.ops, no UI — headless testable)
# loop = (coords: list[Vector], closed: bool)
# ==============================================================================

def centroid(coords):
    c = Vector()
    for co in coords:
        c += co
    return c / len(coords)


def loop_newell_normal(coords, closed=True):
    n = Vector()
    pairs = zip(coords, coords[1:] + ([coords[0]] if closed else []))
    for a, b in pairs:
        n.x += (a.y - b.y) * (a.z + b.z)
        n.y += (a.z - b.z) * (a.x + b.x)
        n.z += (a.x - b.x) * (a.y + b.y)
    return n.normalized() if n.length > 1e-12 else Vector((0.0, 0.0, 1.0))


def orient_loops(loops):
    """Canonical winding: Newell normal of each loop points along the chain
    axis. Returns list of bools (True = loop order must be reversed)."""
    k = len(loops)
    cents = [centroid(c) for c, _ in loops]
    flags = []
    for i, (coords, closed) in enumerate(loops):
        if k == 1:
            d = Vector((0.0, 0.0, 1.0))
        elif i < k - 1:
            d = cents[i + 1] - cents[i]
        else:
            d = cents[i] - cents[i - 1]
        if d.length < 1e-9:
            flags.append(False)
            continue
        flags.append(loop_newell_normal(coords, closed).dot(d.normalized()) < 0.0)
    return flags


def plan_equalization(counts, closed_flags):
    """Union-find over consecutive loops; target = max count per component."""
    parent = list(range(len(counts)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i in range(len(counts) - 1):
        union(i, i + 1)
    best = {}
    for i, c in enumerate(counts):
        r = find(i)
        best[r] = max(best.get(r, 0), c)
    return [best[find(i)] for i in range(len(counts))]


def split_slots(edge_lengths, k):
    """Distribute k insertion points over edges proportional to length
    (largest remainder, ties -> lower edge index). Returns per-edge list of
    parameters in (0,1). Deterministic: preview == commit."""
    ne = len(edge_lengths)
    if k <= 0 or ne == 0:
        return [[] for _ in range(ne)]
    total = sum(edge_lengths)
    if total <= 1e-12:
        quota = [k / ne] * ne
    else:
        quota = [k * L / total for L in edge_lengths]
    base = [int(math.floor(q)) for q in quota]
    rem = k - sum(base)
    order = sorted(range(ne), key=lambda i: (-(quota[i] - base[i]), i))
    for i in order[:rem]:
        base[i] += 1
    return [[j / (c + 1) for j in range(1, c + 1)] for c in base]


def align_pair(a, b, closed, max_samples=TWIST_SAMPLE_CAP, allow_rev=True):
    """Best cyclic correspondence between equal-length loops.
    Returns (offset, reversed, cost). Deterministic ties -> lowest offset,
    rev=False. Open chains: offset always 0, direction only."""
    n = len(a)
    revs = (False, True) if allow_rev else (False,)
    if not closed:
        best = None
        for rev in revs:
            c = b[::-1] if rev else b
            cost = sum((a[i] - c[i]).length_squared for i in range(n))
            if best is None or cost < best[0]:
                best = (cost, 0, rev)
        return best[1], best[2], best[0]

    step = max(1, n // max_samples)
    if n > 2048:
        step = max(step, 16)
    idx = list(range(0, n, step))
    coarse = {}
    for rev in revs:
        c = b[::-1] if rev else b
        bo, bc = 0, float("inf")
        for off in range(0, n, step):
            cost = sum((a[i] - c[(i + off) % n]).length_squared for i in idx)
            if cost < bc:
                bc, bo = cost, off
        coarse[rev] = bo
    best = None
    for rev in revs:
        c = b[::-1] if rev else b
        bo = coarse[rev]
        offs = [bo] if n > 2048 else sorted({o % n for o in range(bo - step, bo + step + 1)})
        for off in offs:
            cost = sum((a[i] - c[(i + off) % n]).length_squared for i in range(n))
            if best is None or cost < best[0]:
                best = (cost, off, rev)
    return best[1], best[2], best[0]


def permute(seq, rev, off):
    c = seq[::-1] if rev else list(seq)
    return c[off:] + c[:off]


def build_quads(n, span_meta):
    """span_meta: list of (row_start, row_end, closed). Index tuples into the
    flattened ring array (row * n + col)."""
    quads = []
    for r0, r1, closed in span_meta:
        cols = n if closed else n - 1
        for r in range(r0, r1):
            for j in range(cols):
                jn = (j + 1) % n
                quads.append((r * n + j, r * n + jn, (r + 1) * n + jn, (r + 1) * n + j))
    return quads


def _span_interior(a, b, ci, cj, segments, mode, tension, axis=None,
                   out_a=None, out_b=None):
    """Interior rows between two aligned, equal-length loops (no endpoints).

    MODO edge.bridge law (reverse-engineered, see modo_re/bridge_curve_model.md):
    per-vertex-pair cubic Hermite along the span; modes differ only in the
    tangents. s(t) = tension*t + (1-tension)*smoothstep(t), h01 = smoothstep.
      LINEAR : T0 = T1 = tension*d            -> p = A + s(t)*d (straight chord)
      CURVE  : T0 = T1 = tension*(d.axis)*axis -> axial coord eased by s(t),
               in-plane coords eased by h01(t)
      SMOOTH : T0 = tension*(A - A_out), T1 = tension*(B_out - B)
               (A_out/B_out = per-column coords one edge outside the hole)
    """
    rows = []
    for s in range(1, segments):
        t = s / segments
        t2 = t * t
        h01 = t2 * (3.0 - 2.0 * t)
        st = tension * t + (1.0 - tension) * h01
        ring = []
        for col in range(len(a)):
            A, B = a[col], b[col]
            if mode == 'CURVE' and axis is not None:
                d = B - A
                par = d.dot(axis)
                p = A + axis * (st * par) + (d - axis * par) * h01
            elif mode == 'SMOOTH' and out_a is not None and out_b is not None \
                    and out_a[col] is not None and out_b[col] is not None:
                t3 = t2 * t
                h00 = 2 * t3 - 3 * t2 + 1
                h10 = t3 - 2 * t2 + t
                h11 = t3 - t2
                T0 = (A - out_a[col]) * tension
                T1 = (out_b[col] - B) * tension
                p = A * h00 + T0 * h10 + B * h01 + T1 * h11
            else:
                p = A + (B - A) * st
            ring.append(p)
        rows.append(ring)
    return rows


def build_rings(aligned, pairs, cents, segments, mode, tension, close,
                outside=None):
    """aligned: per-loop aligned coords (seam order passed via pairs entry).
    pairs: list of (i, j, B_coords) — B_coords is the seam order when j==0.
    outside: per-loop aligned outside coords (or None entries) for SMOOTH."""
    rows = [aligned[0]]
    for i, j, b in pairs:
        axis = _pair_axis(cents[i], cents[j])
        oa = outside[i] if outside else None
        ob = outside[j] if outside else None
        rows.extend(_span_interior(aligned[i], b, cents[i], cents[j],
                                   segments, mode, tension, axis, oa, ob))
        rows.append(b)
    return rows


def _pair_axis(ca, cb):
    d = cb - ca
    if d.length < 1e-9:
        return Vector((0.0, 0.0, 1.0))
    return d.normalized()


# -- Auto Connection (Coons patch over detected boundary flanks) --------------

def _pdist2(a, b):
    return (a - b).length_squared


def _fit_coons(a, b, fl):
    """Match the two detected flank paths to ORIENTED chain coords a, b.

    `fl` = {"L": path from chain-A end, "R": path from the other end}, each
    {"ids", "eids", "coords"}. Flanks run chain-A -> chain-B; the caller does
    not need to know which chain end each one starts from (matching is by
    endpoint proximity). Returns (b_oriented, left, right, reversed) or None
    when the paths do not touch both chain ends (-> caller falls back to the
    plain ring path).
    """
    if not fl or not a or not b:
        return None
    left, right = fl.get("L"), fl.get("R")
    if not left or not right:
        return None
    tol = 1e-8  # squared distance; endpoints are literally the same vertices
    best = None
    for cand_l, cand_r in ((left, right), (right, left)):
        lc, rc = cand_l["coords"], cand_r["coords"]
        if len(lc) < 2 or len(rc) < 2:
            continue
        if _pdist2(a[0], lc[0]) > tol or _pdist2(a[-1], rc[0]) > tol:
            continue
        for rev in (False, True):
            bb = b[::-1] if rev else b
            d1 = _pdist2(bb[0], lc[-1])
            d2 = _pdist2(bb[-1], rc[-1])
            if d1 > tol or d2 > tol:
                continue
            if best is None or d1 + d2 < best[0]:
                best = (d1 + d2, bb, cand_l, cand_r, rev)
    if best is None:
        return None
    return best[1], best[2], best[3], best[4]


def _equalize_flank(data, target):
    """Insert interpolated points into a flank path coord list so both flanks
    of a Coons pair have `target` verts. Same deterministic largest-remainder
    split_slots scheme the core uses for loop equalization, so preview matches
    the commit-time subdivision of the real boundary edges."""
    coords = data["coords"]
    specs = [[] for _ in range(max(0, len(coords) - 1))]
    if len(coords) >= target:
        return list(coords), specs, list(data["eids"]), list(data["ids"])
    elen = [(coords[i + 1] - coords[i]).length for i in range(len(coords) - 1)]
    specs = split_slots(elen, target - len(coords))
    out = []
    for i, co in enumerate(coords):
        out.append(co)
        if i < len(coords) - 1:
            for t in specs[i]:
                out.append(co.lerp(coords[i + 1], t))
    return out, specs, list(data["eids"]), list(data["ids"])


def _coons_rows(a, b, L, R, n, nv):
    """Interior rows of a Coons patch: rows 1..nv-1 of the (nv+1) x n grid.
    Row 0 is chain A, row nv is chain B, columns 0 / n-1 are the flanks."""
    c00, c10 = a[0], a[-1]
    c01, c11 = b[0], b[-1]
    rows = []
    for v in range(1, nv):
        t = v / nv
        pl, pr = L[v], R[v]
        if n <= 2:
            rows.append([pl, pr])
            continue
        row = [pl] + [Vector() for _ in range(n - 2)] + [pr]
        for u in range(1, n - 1):
            s = u / (n - 1)
            corner = ((1.0 - s) * (1.0 - t) * c00 + s * (1.0 - t) * c10
                      + (1.0 - s) * t * c01 + s * t * c11)
            row[u] = ((1.0 - t) * a[u] + t * b[u]
                      + (1.0 - s) * pl + s * pr - corner)
        rows.append(row)
    return rows


def bridge_plan(loops, opts):
    """Single source of truth for preview AND commit.
    loops: list of (coords, closed). opts: segments, mode, tension, close,
    twist, for_commit. Returns dict with rings/quads/insert_specs/alignments/
    pairs/rev_flags/targets/error/warnings/reduced."""
    segments = max(1, min(MAX_SEGMENTS, int(opts.get("segments", 1))))
    mode = opts.get("mode", 'CURVE')
    tension = max(0.0, min(3.0, float(opts.get("tension", 1.0))))
    close = bool(opts.get("close", False))
    twist = int(opts.get("twist", 0))
    out = {"error": None, "warnings": [], "reduced": False, "segments": segments,
           "close": close, "rings": [], "quads": [], "pairs": [], "seam": None}

    k = len(loops)
    if k < 2:
        out["error"] = "pick at least two loops/clusters"
        return out
    for coords, closed in loops:
        if len(coords) < 2:
            out["error"] = "loop too small (needs >= 2 verts)"
            return out
        per = sum((coords[(i + 1) % len(coords)] - coords[i]).length
                  for i in range(len(coords) if closed else len(coords) - 1))
        if per < 1e-6:
            out["error"] = "degenerate loop (zero perimeter)"
            return out
    if close and k < 3:
        out["error"] = "Close Bridges needs at least 3 spans"
        return out

    rev_flags = orient_loops(loops)
    oriented = [(c[::-1] if f else list(c), cl) for (c, cl), f in zip(loops, rev_flags)]
    counts = [len(c) for c, _ in oriented]
    targets = plan_equalization(counts, [cl for _, cl in oriented])
    n = targets[0]
    if n > MAX_LOOP_VERTS:
        out["error"] = f"loop too large to equalize (> {MAX_LOOP_VERTS} verts)"
        return out
    if max(targets) != min(counts):
        out["warnings"].append(f"equalized to {n} verts/loop")
    if any(cl for _, cl in oriented) and not all(cl for _, cl in oriented):
        out["warnings"].append("mixed open/closed chain")

    # equalized coordinates + deterministic insertion specs
    eq_coords, insert_specs = [], []
    for coords, closed in oriented:
        m = len(coords)
        ne = m if closed else m - 1
        elen = [(coords[(i + 1) % m] - coords[i]).length for i in range(ne)]
        params = split_slots(elen, n - m)
        insert_specs.append(params)
        eq = []
        for i, a in enumerate(coords):
            eq.append(a)
            if i < ne:
                b = coords[(i + 1) % m]
                for t in params[i]:
                    eq.append(a.lerp(b, t))
        eq_coords.append(eq)

    # per-vertex "outside" coords (one edge beyond the hole, same flow) for
    # SMOOTH mode — equalized with the same insertion params, then permuted
    # with the same alignment as the loop coords themselves.
    raw_outside = opts.get("outside")
    eq_outside = None
    if raw_outside is not None:
        eq_outside = []
        for li, (coords, closed) in enumerate(oriented):
            raw = raw_outside[li] if li < len(raw_outside) else None
            if rev_flags[li] and raw is not None:
                raw = raw[::-1]
            m = len(coords)
            if raw is None or len(raw) != m or not any(o is not None for o in raw):
                eq_outside.append(None)
                continue
            params = insert_specs[li]
            eq = []
            ne = m if closed else m - 1
            for i in range(m):
                eq.append(raw[i])
                if i < ne:
                    nxt = raw[(i + 1) % m]
                    for t in params[i]:
                        eq.append(raw[i].lerp(nxt, t)
                                  if raw[i] is not None and nxt is not None else None)
            eq_outside.append(eq)

    # sequential alignment (twist), canonical winding already applied
    pairs_idx = [(i, i + 1) for i in range(k - 1)]
    if close:
        pairs_idx.append((k - 1, 0))
    aligned = {0: eq_coords[0]}
    aligned_out = ({0: eq_outside[0]} if eq_outside is not None else None)
    alignments = []
    seam = None
    pairs = []
    coons_pairs = []
    flanks = opts.get("flanks") or []
    for si, (i, j) in enumerate(pairs_idx):
        a = aligned[i]
        is_seam = close and j == 0
        b = aligned[0] if is_seam else eq_coords[j]
        off, rev, cost = align_pair(a, b, oriented[i][1], allow_rev=not is_seam)
        if cost < 1e-12:
            out["error"] = "loops coincide (zero-area bridge)"
            return out
        off_f = (off + twist) % n if oriented[i][1] else 0
        b_al = permute(b, rev, off_f)
        # Auto Connection: only between two OPEN chains, never on the seam.
        # The flanks dictate correspondence, so they may override the twist
        # direction chosen by align_pair (recorded in `alignments` for commit).
        cm = None
        fl = flanks[si] if si < len(flanks) else None
        if fl and not is_seam and not oriented[i][1] and not oriented[j][1]:
            fit = _fit_coons(a, b_al, fl)
            if fit is not None:
                b_fit, lft, rgt, rev_fit = fit
                if rev_fit:
                    b_al, rev = b_fit, not rev
                target_v = max(len(lft["coords"]), len(rgt["coords"]))
                if target_v >= 2:
                    lc, lsp, lei, lid = _equalize_flank(lft, target_v)
                    rc, rsp, rei, rid = _equalize_flank(rgt, target_v)
                    cm = {"nv": target_v - 1, "L_coords": lc, "R_coords": rc,
                          "L_ids": lid, "L_eids": lei, "L_specs": lsp,
                          "R_ids": rid, "R_eids": rei, "R_specs": rsp}
        if is_seam:
            seam = (rev, off_f)
        else:
            aligned[j] = b_al
            if aligned_out is not None:
                oj = eq_outside[j]
                aligned_out[j] = permute(oj, rev, off_f) if oj is not None else None
        alignments.append((rev, off_f))
        pairs.append((i, j, b_al))
        coons_pairs.append(cm)
    if close and seam is not None and alignments:
        n2 = n
        d = abs(((seam[1] - alignments[0][1] + n2 / 2) % n2) - n2 / 2)
        if d > n2 / 4:
            out["warnings"].append("seam twist differs - arrows to adjust")

    cents = [centroid(c) for c in eq_coords]
    span_meta = []
    coons_out = []
    row_start = 0
    for si, (i, j, b) in enumerate(pairs):
        cm = coons_pairs[si]
        count = cm["nv"] if cm else segments
        span_meta.append((row_start, row_start + count, oriented[i][1]))
        row_start += count
        coons_out.append(None if cm is None else
                         {key: cm[key] for key in
                          ("nv", "L_ids", "L_eids", "L_specs",
                           "R_ids", "R_eids", "R_specs")})
    total_rows = row_start + 1
    out.update({"rev_flags": rev_flags, "targets": targets, "n": n,
                "insert_specs": insert_specs, "alignments": alignments,
                "seam": seam, "pairs": [(i, j) for i, j, _ in pairs],
                "span_meta": span_meta, "coons": coons_out,
                "total_rows": total_rows})
    if not opts.get("for_commit") and n * total_rows > PREVIEW_VERT_BUDGET:
        out["reduced"] = True
        out["rings"] = [aligned[0]] + [b for _, _, b in pairs]
        out["cents"] = cents
        return out
    if any(coons_pairs):
        rings = [aligned[0]]
        for si, (i, j, b) in enumerate(pairs):
            cm = coons_pairs[si]
            if cm:
                rings.extend(_coons_rows(aligned[i], b, cm["L_coords"],
                                         cm["R_coords"], n, cm["nv"]))
            else:
                rings.extend(_span_interior(
                    aligned[i], b, cents[i], cents[j], segments, mode, tension,
                    _pair_axis(cents[i], cents[j]),
                    aligned_out.get(i) if aligned_out else None,
                    aligned_out.get(j) if aligned_out else None))
            rings.append(b)
        out["rings"] = rings
    else:
        out["rings"] = build_rings(aligned, pairs, cents, segments, mode,
                                   tension, close, aligned_out)
    out["quads"] = build_quads(n, span_meta)
    out["cents"] = cents
    return out


# ==============================================================================
# BMESH ADAPTER
# ==============================================================================

def _find_vert_by_co(bm, co, eps=1e-5):
    for v in bm.verts:
        if (v.co - co).length_squared < eps * eps:
            return v
    return None


def _find_edge_by_cos(bm, a_co, b_co, eps=1e-5):
    for e in bm.edges:
        c0, c1 = e.verts[0].co, e.verts[1].co
        if ((c0 - a_co).length_squared < eps * eps and (c1 - b_co).length_squared < eps * eps) or \
           ((c1 - a_co).length_squared < eps * eps and (c0 - b_co).length_squared < eps * eps):
            return e
    return None


def equalize_loops(bm, loops_verts, loops_edges, closed_flags, insert_specs):
    """Subdivide loop edges per insert_specs; returns equalized BMVert lists
    in the same order the pure core used for preview coordinates.
    NOTE: subdivide_edges invalidates BMVert wrappers pool-wide, so the final
    coordinate sequence is recorded first and every vertex is re-resolved by
    position after all subdivisions."""
    expected = []
    todo = []
    for verts, edges, closed, params in zip(loops_verts, loops_edges, closed_flags, insert_specs):
        m = len(verts)
        corner_cos = [v.co.copy() for v in verts]
        seq = []
        for i in range(m):
            seq.append(corner_cos[i])
            if i < len(params):
                a, b = corner_cos[i], corner_cos[(i + 1) % m]
                for t in params[i]:
                    seq.append(a.lerp(b, t))
        expected.append(seq)
        if any(params):
            todo.append((corner_cos, edges, params, m))
    for corner_cos, edges, params, m in todo:
        for ei, plist in enumerate(params):
            if not plist:
                continue
            a_co = corner_cos[ei]
            b_co = corner_cos[(ei + 1) % m]
            e = edges[ei]
            if not e.is_valid:
                e = _find_edge_by_cos(bm, a_co, b_co)
            done = False
            if e is not None:
                try:
                    res = bmesh.ops.subdivide_edges(bm, edges=[e], cuts=len(plist),
                                                    use_grid_fill=False)
                    inner = [g for g in res.get("geom_inner", [])
                             if isinstance(g, bmesh.types.BMVert)]
                    done = len(inner) == len(plist)
                except Exception:
                    done = False
            if not done:
                # fallback: sequential edge_split at exact params
                prev = 0.0
                from_v = _find_vert_by_co(bm, a_co)
                for t in plist:
                    cur_e = _find_edge_by_cos(bm, from_v.co, b_co) if from_v else None
                    if cur_e is None:
                        break
                    fac = (t - prev) / (1.0 - prev)
                    cur_e, nv = bmesh.utils.edge_split(cur_e, from_v, fac)
                    from_v, prev = nv, t
    bm.verts.index_update()
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    # Resolve via an iteration-captured list (not bm.verts[i] random access,
    # whose wrapper cache can alias under bmesh create/free churn).
    verts_iter = list(bm.verts)
    kd = KDTree(len(verts_iter))
    for i, v in enumerate(verts_iter):
        kd.insert(v.co, i)
    kd.balance()
    result = []
    for seq in expected:
        loop = []
        for co in seq:
            _, i, d = kd.find(co)
            if d > 1e-5:
                raise RuntimeError("equalize: expected vertex not found after subdivision")
            loop.append(verts_iter[i])
        result.append(loop)
    return result


def _infer_flip(bm, loops_verts, loops_edges, closed_flags):
    """Majority vote: a source face traversing loop edge a->b means the bridge
    must traverse b->a (opposite traversal = consistent normals)."""
    votes = 0
    for verts, edges, closed in zip(loops_verts, loops_edges, closed_flags):
        m = len(verts)
        ne = m if closed else m - 1
        for ei in range(ne):
            e = edges[ei]
            if not e.is_valid or not e.link_faces:
                continue
            a, b = verts[ei], verts[(ei + 1) % m]
            f = e.link_faces[0]
            fv = list(f.verts)
            fwd = any(fv[i] is a and fv[(i + 1) % len(fv)] is b for i in range(len(fv)))
            votes += 1 if fwd else -1
    return votes > 0


def commit_plan(bm, spans, plan, opts):
    """Replay bridge_plan into the bmesh. Endpoint rings reuse existing verts
    (no duplicates); source faces deleted AFTER creation (FACES_ONLY)."""
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    n = plan["n"]
    span_meta = plan["span_meta"]
    coons = plan.get("coons") or []

    def fetch_loops():
        """Loop wrappers by INDEX, reversed per plan["rev_flags"]. Re-fetched
        after equalization: subdivide_edges invalidates wrappers pool-wide."""
        vmap, emap, _fmap = _cb_index_maps(bm)
        lv = [[vmap[i] for i in s.vert_ids] for s in spans]
        le = [[emap[i] for i in s.edge_ids] for s in spans]
        for i, f in enumerate(plan["rev_flags"]):
            if f:
                lv[i].reverse()
                le[i].reverse()
        return lv, le

    loops_verts, loops_edges = fetch_loops()
    closed_flags = [s.closed for s in spans]
    flip_all = _infer_flip(bm, loops_verts, loops_edges, closed_flags)
    do_flip = flip_all != bool(opts.get("flip", False))

    # Auto Connection: subdivide the real flank boundary edges to the preview
    # equalization so the Coons grid can weld onto existing verts. Runs before
    # the chain capture below (equalize invalidates wrappers).
    for spec in coons:
        if not spec:
            continue
        vmap, emap, _fmap = _cb_index_maps(bm)
        try:
            lv = [vmap[i] for i in spec["L_ids"]]
            rv = [vmap[i] for i in spec["R_ids"]]
            le = [emap[i] for i in spec["L_eids"]]
            re = [emap[i] for i in spec["R_eids"]]
        except KeyError:
            continue
        equalize_loops(bm, [lv, rv], [le, re], [False, False],
                       [spec["L_specs"], spec["R_specs"]])

    loops_verts, loops_edges = fetch_loops()
    eq_verts = equalize_loops(bm, loops_verts, loops_edges, closed_flags,
                              plan["insert_specs"])
    # Capture endpoint vertex INDICES now; wrappers may be invalidated by later
    # pool reallocations, so all new geometry is tracked by index, not reference.
    bm.verts.index_update()
    bm.verts.ensure_lookup_table()
    aligned = [eq_verts[0]]
    for rev, off in plan["alignments"][:len(eq_verts) - 1]:
        aligned.append(permute(eq_verts[len(aligned)], rev, off))
    seam_verts = permute(eq_verts[0], *plan["seam"]) if plan["seam"] else None

    row_verts = {0: aligned[0]}
    for si, (i, j) in enumerate(plan["pairs"]):
        r = span_meta[si][1]
        row_verts[r] = seam_verts if (plan["close"] and j == 0) else aligned[j]

    # Delete source faces FIRST (FACES_ONLY keeps boundary verts/edges) so no
    # deletion happens after bridge creation and created indices never shift.
    # NOTE: collect by ITERATION, not bm.faces[i] random access — under bmesh
    # create/free churn the random-access wrapper cache can alias two indices
    # to one object, while iteration always yields distinct, correct elements.
    if opts.get("remove_faces", True):
        bm.faces.index_update()
        bm.faces.ensure_lookup_table()
        wanted = {fi for s in spans for fi in s.face_ids}
        src = []
        seen = set()
        for f in bm.faces:
            if f.index in wanted and id(f) not in seen and f.is_valid:
                seen.add(id(f))
                src.append(f)
        if src:
            bmesh.ops.delete(bm, geom=src, context='FACES_ONLY')

    # Create intermediate ring verts. Grid positions whose verts already exist:
    # the endpoint rows (picked chains, after equalization) and — Auto
    # Connection — the flank boundary columns (cols 0 / n-1) of the Coons rows.
    bm.verts.index_update()
    bm.verts.ensure_lookup_table()
    total_rows = span_meta[-1][1] + 1 if span_meta else 1
    endpoint_pos = {r * n + c for r in row_verts for c in range(n)}
    special_pos = set()
    for si, spec in enumerate(coons):
        if not spec:
            continue
        base = span_meta[si][0]
        for v in range(1, spec["nv"]):
            special_pos.add((base + v) * n)
            special_pos.add((base + v) * n + (n - 1))
    created_positions = []
    for r in range(total_rows):
        if r in row_verts:
            continue
        for col in range(n):
            pos = r * n + col
            if pos in special_pos:
                continue
            bm.verts.new(plan["rings"][r][col])
            created_positions.append(pos)
    bm.verts.index_update()
    bm.verts.ensure_lookup_table()
    # Resolve every grid position by coordinate AFTER creation. bmesh reuses
    # freed pool slots (a hand-cut hole frees them) and index_update then
    # renumbers the elements that follow, so an index captured before creation
    # is not stable. Planned coords all exist at this point (equalize_loops).
    verts_iter = list(bm.verts)
    kd = KDTree(len(verts_iter))
    for i, v in enumerate(verts_iter):
        kd.insert(v.co, i)
    kd.balance()
    flat_idx = {}
    created_idx = []
    for pos in sorted(endpoint_pos | special_pos | set(created_positions)):
        r, col = divmod(pos, n)
        _co, vi, dist = kd.find(plan["rings"][r][col])
        if dist > 1e-5:
            raise RuntimeError("auto connection: bridge vertex not found")
        flat_idx[pos] = verts_iter[vi].index
    for pos in created_positions:
        created_idx.append(flat_idx[pos])
    vert_by_idx = {v.index: v for v in bm.verts}

    # Create bridge faces, looking verts up in the iteration-built map. Faces
    # are identified by TAG: face slot reuse reorders iteration as well.
    bm.faces.index_update()
    bm.faces.ensure_lookup_table()
    for f in bm.faces:
        f.tag = False
    for q in plan["quads"]:
        vs = [vert_by_idx[flat_idx[i]] for i in q]
        if do_flip:
            vs.reverse()
        try:
            bm.faces.new(vs).tag = True
        except ValueError:
            try:
                bm.faces.new(vs[::-1]).tag = True
            except ValueError:
                continue
    bm.faces.index_update()
    bm.faces.ensure_lookup_table()
    created_faces = [f for f in bm.faces if f.tag]
    for f in created_faces:
        f.tag = False

    if plan["close"] and not opts.get("flip", False) and created_faces:
        try:
            bmesh.ops.recalc_face_normals(bm, faces=created_faces)
        except Exception:
            pass

    sel_vert_idx = (set(flat_idx.values()) | set(created_idx))
    for v in bm.verts:
        v.select = v.index in sel_vert_idx
    for e in bm.edges:
        e.select = False
    for f in bm.faces:
        f.select = False
    for f in created_faces:
        f.select = True
    bm.select_flush(True)
    created_set = set(created_idx)
    created_verts = [v for v in bm.verts if v.index in created_set]
    return {"faces": created_faces, "verts": created_verts}


# ==============================================================================
# PICKING HELPERS  (adapted from auto_bridge_addon.py, prefixed _cb_)
# ==============================================================================

def _cb_index_maps(bm):
    """index -> element maps built by ITERATION (never bm.faces[i] random
    access, whose wrapper cache can alias under bmesh churn). Callers must use
    these maps only while `bm` is alive."""
    bm.verts.index_update()
    bm.edges.index_update()
    bm.faces.index_update()
    return ({v.index: v for v in bm.verts},
            {e.index: e for e in bm.edges},
            {f.index: f for f in bm.faces})


def _cb_pick_index(maps, bvh, origin, direction, project, mouse, radius):
    """Object-space ray -> element INDEX tuple ('EDGE', i) / ('FACE', i) / None.

    Pure picking logic (headless testable): no operator state, no wrappers
    escaping the call. `maps` comes from _cb_index_maps(bm) and `bvh` MUST be
    BVHTree.FromBMesh(bm) for that same bmesh, so BVH face ids == map keys.
    `project(co)` returns a 2D screen point or None.
    """
    _verts, _edges, faces = maps
    loc, _nor, fidx, _dist = bvh.ray_cast(origin, direction, 1.0e6)
    if loc is None:
        return None
    face = faces.get(fidx)
    if face is None:
        return None
    # candidates: hit face edges + edges of its neighbours (keeps the existing
    # widened pick radius; dict preserves that order for tie-breaking).
    cands = {}
    for e in face.edges:
        cands[e.index] = e
    for e in face.edges:
        for lf in e.link_faces:
            for e2 in lf.edges:
                cands.setdefault(e2.index, e2)
    best, best_d = None, radius
    for ei, e in cands.items():
        v0, v1 = e.verts
        p1 = project(v0.co)
        if p1 is None:
            continue
        p2 = project(v1.co)
        if p2 is None:
            continue
        dd = _point_seg_dist(mouse, p1, p2)
        if dd < best_d:
            best_d, best = dd, ei
    if best is not None:
        return ('EDGE', best)
    return ('FACE', face.index)


def _cb_boundary_edges(bm, selected_only=False):
    if selected_only:
        return [e for e in bm.edges if e.select and len(e.link_faces) == 1]
    return [e for e in bm.edges if len(e.link_faces) == 1]


def _cb_boundary_adjacency(bm, skip_edge_ids):
    """Index-keyed adjacency of the boundary edges that were NOT picked.
    Returns {vert_index: [(edge_index, other_vert_index), ...]}."""
    adj = {}
    bm.verts.index_update()
    bm.edges.index_update()
    for e in bm.edges:
        if len(e.link_faces) != 1 or e.index in skip_edge_ids:
            continue
        a, b = e.verts
        adj.setdefault(a.index, []).append((e.index, b.index))
        adj.setdefault(b.index, []).append((e.index, a.index))
    return adj


def _cb_outside_coords(bm, spans):
    """Per-span "outside" vert coords for SMOOTH mode (MODO: the vert one
    edge beyond the hole on the same flow). For each span vert, the neighbor
    NOT on the span pointing most away from the other spans' centroid.
    Returns list (per span) of plain Vector copies / None entries, in span
    vert order — index-only in, plain coords out."""
    bm.verts.ensure_lookup_table()
    span_ids = [list(s.vert_ids) for s in spans]
    all_cents = []
    for ids in span_ids:
        pts = [bm.verts[i].co for i in ids if 0 <= i < len(bm.verts)]
        c = Vector()
        for p in pts:
            c += p
        all_cents.append(c / len(pts) if pts else c)
    out = []
    for li, s in enumerate(spans):
        ids = set(span_ids[li])
        other = Vector()
        cnt = 0
        for oi, c in enumerate(all_cents):
            if oi != li:
                other += c
                cnt += 1
        if cnt == 0:
            out.append(None)
            continue
        other /= cnt
        coords = []
        for vid in span_ids[li]:
            if not (0 <= vid < len(bm.verts)):
                coords.append(None)
                continue
            v = bm.verts[vid]
            best, best_dot = None, -1e30
            for e in v.link_edges:
                o = e.other_vert(v)
                if o.index in ids:
                    continue
                d = o.co - v.co
                away = (v.co - other).normalized() if (v.co - other).length > 1e-12 else Vector((0.0, 0.0, 1.0))
                dot = d.dot(away)
                if dot > best_dot:
                    best_dot, best = dot, o.co.copy()
            coords.append(best)
        out.append(coords)
    return out


def _cb_find_boundary_path(start_idx, target_idx, adj):
    """BFS shortest path along boundary edges, keyed by vert INDEX (port of
    auto_bridge_addon._find_boundary_path). Returns [idx, ...] or None."""
    if start_idx in target_idx:
        return [start_idx]
    queue = [[start_idx]]
    visited = {start_idx}
    while queue:
        path = queue.pop(0)
        cur = path[-1]
        if cur in target_idx and len(path) > 1:
            return path
        for _eid, nxt in adj.get(cur, ()):
            if nxt not in visited:
                visited.add(nxt)
                queue.append(path + [nxt])
    return None


def _cb_coons_flanks(bm, spans):
    """Auto Connection flank detection (index-only; nothing leaves but ints).

    For each successive pair of OPEN picked chains, walk the *unselected*
    boundary edges (BFS shortest path) from both ends of the first chain to the
    ends of the second. Those two paths are the flanks the Coons patch welds
    to. Returns a list aligned with bridge_plan's `pairs`, each entry None or
    {"L": {"ids", "eids", "coords"}, "R": {...}}.
    """
    if len(spans) < 2:
        return None
    used = {ei for s in spans for ei in s.edge_ids}
    adj = _cb_boundary_adjacency(bm, used)
    if not adj:
        return None
    vmap = {v.index: v for v in bm.verts}

    def path_data(path):
        if not path or len(path) < 2:
            return None
        coords, eids = [], []
        for n0, n1 in zip(path, path[1:]):
            v = vmap.get(n0)
            if v is None:
                return None
            eid = next((ej for ej, nxt in adj.get(n0, ()) if nxt == n1), None)
            if eid is None:
                return None
            coords.append(v.co.copy())
            eids.append(eid)
        tail = vmap.get(path[-1])
        if tail is None:
            return None
        coords.append(tail.co.copy())
        return {"ids": list(path), "eids": eids, "coords": coords}

    out = []
    for i in range(len(spans) - 1):
        sa, sb = spans[i], spans[i + 1]
        va, vb = sa.vert_ids, sb.vert_ids
        if (sa.closed or sb.closed or len(va) < 2 or len(vb) < 2
                or va[0] not in vmap or va[-1] not in vmap):
            out.append(None)
            continue
        p1 = _cb_find_boundary_path(va[0], (vb[0], vb[-1]), adj)
        if p1 is None or p1[-1] not in (vb[0], vb[-1]):
            out.append(None)
            continue
        other = vb[0] if p1[-1] == vb[-1] else vb[-1]
        if other == p1[-1]:
            out.append(None)
            continue
        p2 = _cb_find_boundary_path(va[-1], (other,), adj)
        if p2 is None:
            out.append(None)
            continue
        if len(set(p1) & set(p2)) > 2:      # flanks must be disjoint paths
            out.append(None)
            continue
        d1, d2 = path_data(p1), path_data(p2)
        if d1 is None or d2 is None:
            out.append(None)
            continue
        out.append({"L": d1, "R": d2})
    return out


def _cb_order_edge_chain(edges):
    """Order contiguous edges into (verts, edges, is_closed).

    Adjacency is keyed by element INDEX, not by BMElem wrapper object: edit-bmesh
    wrappers can alias under pool churn, which would split one vert into two dict
    keys and make a closed loop look open (returning N+1 verts). Callers must have
    run index_update()/ensure_lookup_table() so .index is valid.
    """
    if not edges:
        return None, None, False
    vmap, emap, adj = {}, {}, {}
    for e in edges:
        emap[e.index] = e
        for v in e.verts:
            vmap[v.index] = v
            adj.setdefault(v.index, []).append(e.index)
    ends = [vi for vi, es in adj.items() if len(es) == 1]
    is_closed = (len(ends) == 0)
    cur = ends[0] if ends else next(iter(adj))
    start = cur
    ordered_vi = [cur]
    ordered_ei = []
    prev_ei = None
    while True:
        next_ei = None
        for ei in adj[cur]:
            if ei != prev_ei:
                next_ei = ei
                break
        if next_ei is None:
            break
        ordered_ei.append(next_ei)
        a, b = emap[next_ei].verts
        nxt = b.index if a.index == cur else a.index
        if is_closed and nxt == start:
            break
        ordered_vi.append(nxt)
        prev_ei = next_ei
        cur = nxt
        if len(ordered_vi) > len(edges) + 2:
            break
    return [vmap[i] for i in ordered_vi], [emap[i] for i in ordered_ei], is_closed


def _cb_extract_chains(selected_edges):
    """Group edges into connected components, each ordered."""
    if not selected_edges:
        return []
    adj = {}
    for e in selected_edges:
        for v in e.verts:
            adj.setdefault(v, []).append(e)
    visited = set()
    chains = []
    for start_e in selected_edges:
        if start_e in visited:
            continue
        comp = []
        stack = [start_e]
        visited.add(start_e)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for v in cur.verts:
                for nxt in adj.get(v, []):
                    if nxt not in visited:
                        visited.add(nxt)
                        stack.append(nxt)
        verts, edges, closed = _cb_order_edge_chain(comp)
        if verts and len(verts) >= 2:
            chains.append({'verts': verts, 'edges': edges, 'closed': closed})
    return chains


def _cb_chain_edges_from_verts(verts, closed):
    """Edges for an ordered vert list (including the closing edge)."""
    edges = []
    pairs = list(zip(verts, verts[1:]))
    if closed:
        pairs.append((verts[-1], verts[0]))
    for v1, v2 in pairs:
        e = next((e for e in v1.link_edges if e.other_vert(v1) is v2), None)
        if e is None:
            return None
        edges.append(e)
    return edges


def _cb_expand_edge(bm, edge, selected_only):
    """Edge -> full loop/chain. Boundary: connected boundary component.
    Interior: Alt+click-style loop walk (valence-4, opposite faces)."""
    if len(edge.link_faces) == 1:
        pool = _cb_boundary_edges(bm, selected_only)
        pool_idx = {e.index for e in pool}
        adj = {}
        for e in pool:
            for v in e.verts:
                adj.setdefault(v.index, []).append(e)
        comp = []
        seen = {edge.index}
        stack = [edge]
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for v in cur.verts:
                for nxt in adj.get(v.index, []):
                    if nxt.index not in seen and nxt.index in pool_idx:
                        seen.add(nxt.index)
                        stack.append(nxt)
        return _cb_order_edge_chain(comp)

    def next_edge(v, e):
        if len(v.link_edges) != 4:
            return None
        fs = set(e.link_faces)
        cands = [e2 for e2 in v.link_edges
                 if e2 is not e and not (set(e2.link_faces) & fs)]
        return cands[0] if len(cands) == 1 else None

    v0, v1 = edge.verts
    v0i = v0.index
    verts = [v0, v1]
    edges = [edge]
    cur_v, prev_e = v1, edge
    closed = False
    for _ in range(len(bm.edges)):
        ne = next_edge(cur_v, prev_e)
        if ne is None:
            break
        nv = ne.other_vert(cur_v)
        edges.append(ne)
        if nv.index == v0i:
            closed = True
            break
        verts.append(nv)
        cur_v, prev_e = nv, ne
    if not closed:
        back = []
        seen_e = {edge.index}
        cur_v, prev_e = v0, edge
        for _ in range(len(bm.edges)):
            ne = next_edge(cur_v, prev_e)
            if ne is None or ne.index in seen_e:
                break
            seen_e.add(ne.index)
            nv = ne.other_vert(cur_v)
            back.append((nv, ne))
            cur_v, prev_e = nv, ne
        back.reverse()
        verts = [p[0] for p in back] + verts
        edges = [p[1] for p in back] + edges
    return verts, edges, closed


def _cb_face_cluster(bm, face):
    """Selected face -> connected selected island; otherwise single face."""
    if not face.select:
        return [face]
    comp = []
    seen = {face}
    stack = [face]
    while stack:
        cur = stack.pop()
        comp.append(cur)
        for e in cur.edges:
            for lf in e.link_faces:
                if lf is not cur and lf.select and lf not in seen:
                    seen.add(lf)
                    stack.append(lf)
    return comp


def _cb_cluster_boundary(cluster):
    """Boundary loop of a face cluster; largest perimeter wins."""
    cset = set(cluster)
    bedges = []
    seen = set()
    for f in cluster:
        for e in f.edges:
            if e in seen:
                continue
            seen.add(e)
            if sum(1 for lf in e.link_faces if lf in cset) == 1:
                bedges.append(e)
    chains = _cb_extract_chains(bedges)
    if not chains:
        return None
    best = max(chains, key=lambda ch: sum(e.calc_length() for e in ch['edges']))
    return best


class _Span:
    __slots__ = ("kind", "vert_ids", "edge_ids", "closed", "face_ids", "label", "perimeter")

    def __init__(self, kind, vert_ids, edge_ids, closed, face_ids, label, perimeter):
        self.kind = kind
        self.vert_ids = vert_ids
        self.edge_ids = edge_ids
        self.closed = closed
        self.face_ids = face_ids
        self.label = label
        self.perimeter = perimeter


# ==============================================================================
# MODAL OPERATOR
# ==============================================================================

class MESH_OT_continuous_bridge(bpy.types.Operator):
    """MODO-style continuous bridge: click loops/face clusters in bridge order"""
    bl_idname = "mesh.continuous_bridge"
    bl_label = "Continuous Bridge (MODO style)"
    bl_options = {'REGISTER', 'UNDO'}

    segments: bpy.props.IntProperty(
        name="Segments", description="Number of quad rows per span",
        default=1, min=1, max=MAX_SEGMENTS)
    twist: bpy.props.IntProperty(
        name="Twist", description="Manual vertex offset added to the automatic twist",
        default=0, min=-64, max=64)
    tension: bpy.props.FloatProperty(
        name="Tension", description="Span easing: 0 = ease in/out, 1 = uniform, "
        "above 1 pushes the rows toward the ends",
        default=1.0, min=0.0, max=3.0)
    mode: bpy.props.EnumProperty(
        name="Mode", items=[('LINEAR', "Linear", "Straight chord spans"),
                            ('CURVE', "Curve", "Axial Hermite spans (MODO default)"),
                            ('SMOOTH', "Smooth", "Hermite spans with rim-continuation tangents")],
        default='CURVE')
    close_bridges: bpy.props.BoolProperty(
        name="Close Bridges", description="Connect the last span back to the first "
        "(needs at least 3 spans)",
        default=False)
    remove_faces: bpy.props.BoolProperty(
        name="Remove Polygons", description="Delete the source faces of face clusters",
        default=True)
    flip: bpy.props.BoolProperty(
        name="Flip Polygons", description="Invert the bridge normals", default=False)
    prefer_edge: bpy.props.BoolProperty(
        name="Prefer Edges", description="Bias picking toward edges", default=False)
    auto_connection: bpy.props.BoolProperty(
        name="Auto Connection",
        description="Weld the bridge to the surrounding boundary flanks; the "
                    "resulting Coons patch follows the surface curvature",
        default=True)

    @classmethod
    def poll(cls, context):
        ob = context.active_object
        return (context.mode == 'EDIT_MESH' and ob is not None and ob.type == 'MESH'
                and context.space_data is not None
                and context.space_data.type == 'VIEW_3D')

    # -- lifecycle -------------------------------------------------------------

    def invoke(self, context, event):
        if not self.poll(context):
            return {'CANCELLED'}
        ob = context.active_object
        me = ob.data
        bm = bmesh.from_edit_mesh(me)
        bm.verts.index_update()
        bm.edges.index_update()
        bm.faces.index_update()
        self._ob = ob
        self._me = me
        self._mw = ob.matrix_world.copy()
        self._inv = self._mw.inverted()
        self._region = context.region
        self._rv3d = context.space_data.region_3d
        self._bvh = BVHTree.FromBMesh(bm)
        self._any_sel = any(e.select for e in bm.edges)
        self.spans = []
        self.plan = None
        self.hover = None
        self._span_pts = []  # picked loops as plain Vector coords (draw only)
        self.header_extra = ""
        self._drag = None
        if len(context.objects_in_mode) > 1:
            self.header_extra = "active object only"
        self._shader_line = None
        self._shader_poly = None
        args = (context,)
        self._handle = context.space_data.draw_handler_add(
            self._draw_cb, args, 'WINDOW', 'POST_VIEW')
        context.area.header_text_set(self._header_text())
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        self.report({'INFO'}, "Continuous Bridge is interactive: run it in the 3D View")
        return {'CANCELLED'}

    def _cleanup(self, context):
        try:
            if getattr(self, "_handle", None) is not None:
                context.space_data.draw_handler_remove(self._handle, 'WINDOW')
        except Exception:
            pass
        self._handle = None
        try:
            context.area.header_text_set(None)
        except Exception:
            pass
        try:
            context.workspace.status_text_set(None)
        except Exception:
            pass

    def modal(self, context, event):
        et, ev = event.type, event.value
        if et == 'MOUSEMOVE':
            if self._drag is not None:
                dx = event.mouse_x - self._drag[0]
                self.tension = max(0.0, min(1.0, self._drag[1] + dx / 300.0))
                self._rebuild()
            else:
                self._update_hover(context, event)
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}

        if et == 'LEFTMOUSE' and ev == 'PRESS':
            if self._drag is not None:
                self._drag = None
            else:
                self._pick(context, event, shift=event.shift)
                self._rebuild()
            context.area.header_text_set(self._header_text())
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}

        if et in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and ev == 'PRESS':
            d = 1 if et == 'WHEELUPMOUSE' else -1
            if event.shift:
                self.tension = max(0.0, min(1.0, self.tension + 0.05 * d))
            else:
                self.segments = max(1, min(MAX_SEGMENTS, self.segments + d))
            self._rebuild()
            context.area.header_text_set(self._header_text())
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}

        if ev == 'PRESS':
            if et in {'EQUAL', 'NUMPAD_PLUS'}:
                self.segments = min(MAX_SEGMENTS, self.segments + 1)
            elif et in {'MINUS', 'NUMPAD_MINUS'}:
                self.segments = max(1, self.segments - 1)
            elif et == 'RIGHT_ARROW':
                self.twist = min(64, self.twist + 1)
            elif et == 'LEFT_ARROW':
                self.twist = max(-64, self.twist - 1)
            elif et == 'T':
                self._drag = (event.mouse_x, self.tension)
                self.header_extra = "tension drag: move mouse X, LMB to end"
            elif et == 'V':
                self.mode = {'LINEAR': 'CURVE', 'CURVE': 'SMOOTH',
                             'SMOOTH': 'LINEAR'}[self.mode]
            elif et == 'C':
                if len(self.spans) >= 3:
                    self.close_bridges = not self.close_bridges
                else:
                    self.header_extra = "Close Bridges needs at least 3 spans"
            elif et == 'F':
                self.flip = not self.flip
            elif et == 'X':
                self.remove_faces = not self.remove_faces
            elif et == 'A':
                self.auto_connection = not self.auto_connection
            elif et in {'BACK_SPACE', 'DEL'}:
                if self.spans:
                    self.spans.pop()
                    self.header_extra = ""
            elif et in {'RETKEY', 'NUMPAD_ENTER', 'SPACE'}:
                return self._confirm(context)
            elif et in {'ESC', 'RIGHTMOUSE'}:
                self._cleanup(context)
                return {'CANCELLED'}
            elif et == 'MIDDLEMOUSE':
                return {'PASS_THROUGH'}
            elif et == 'Z' and event.ctrl:
                return {'RUNNING_MODAL'}  # never undo mid-modal
            else:
                return {'RUNNING_MODAL'}
            self._rebuild()
            context.area.header_text_set(self._header_text())
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}

        if et == 'MIDDLEMOUSE':
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}

    def _confirm(self, context):
        if len(self.spans) < 2:
            self.header_extra = "pick at least two loops/clusters"
            context.area.header_text_set(self._header_text())
            return {'RUNNING_MODAL'}
        try:
            res = self._rebuild(commit=True)
        except Exception as ex:
            self._cleanup(context)
            self.report({'ERROR'}, f"Continuous Bridge failed: {ex}")
            return {'CANCELLED'}
        if res is None:
            context.area.header_text_set(self._header_text())
            return {'RUNNING_MODAL'}
        self._cleanup(context)
        extra = "; ".join(self.plan["warnings"]) if self.plan else ""
        self.report({'INFO'},
                    f"Continuous Bridge: {len(self.spans)} spans, "
                    f"{len(res['faces'])} faces" + (f" ({extra})" if extra else ""))
        return {'FINISHED'}

    # -- state -----------------------------------------------------------------

    def _bm(self):
        bm = bmesh.from_edit_mesh(self._me)
        bm.verts.index_update()
        bm.edges.index_update()
        bm.faces.index_update()
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        return bm

    def _opts(self, commit=False):
        return {"segments": self.segments, "mode": self.mode, "tension": self.tension,
                "close": self.close_bridges and len(self.spans) >= 3,
                "twist": self.twist, "remove_faces": self.remove_faces,
                "flip": self.flip, "for_commit": commit}

    def _rebuild(self, commit=False):
        bm = self._bm()
        verts_by_idx = _cb_index_maps(bm)[0]
        loops = [([verts_by_idx[i].co.copy() for i in s.vert_ids if i in verts_by_idx],
                  s.closed) for s in self.spans]
        # Draw-side cache: picked loops as plain coords, so _draw_cb never
        # touches bmesh wrappers (nor calls from_edit_mesh) across events.
        self._span_pts = []
        for s in self.spans:
            pts = [verts_by_idx[i].co.copy() for i in s.vert_ids if i in verts_by_idx]
            if s.closed and pts:
                pts.append(pts[0].copy())
            self._span_pts.append(pts)
        opts = self._opts(commit)
        if self.auto_connection:
            # Index-only flank detection on the CURRENT bmesh: same state for
            # preview and commit, so preview == commit and Esc never mutates.
            opts["flanks"] = _cb_coons_flanks(bm, self.spans)
        if self.mode == 'SMOOTH':
            # MODO smooth mode: rim-continuation tangents need the vert one
            # edge outside each picked loop (plain coords, index-only in).
            opts["outside"] = _cb_outside_coords(bm, self.spans)
        plan = bridge_plan(loops, opts)
        self.plan = plan
        if plan["error"]:
            self.header_extra = plan["error"]
            return None
        if plan["warnings"]:
            self.header_extra = plan["warnings"][-1]
        if commit:
            res = commit_plan(bm, self.spans, plan, self._opts(True))
            bmesh.update_edit_mesh(self._me)
            self._me.update()
            return res
        return plan

    def _header_text(self):
        p = self.plan
        state = (f"Continuous Bridge | spans: {len(self.spans)} | seg: {self.segments} | "
                 f"twist: {self.twist:+d} | {self.mode} | tension: {self.tension:.2f} | "
                 f"close: {'ON' if self.close_bridges else 'OFF'} | "
                 f"remove: {'ON' if self.remove_faces else 'OFF'} | "
                 f"flip: {'ON' if self.flip else 'OFF'} | "
                 f"auto-conn: {'ON' if self.auto_connection else 'OFF'}")
        if p and p.get("alignments"):
            state += " | auto-twist: " + ",".join(str(a[1]) for a in p["alignments"])
        keys = ("LMB pick  Shift+LMB add face  wheel seg  arrows twist  T tension  "
                "C close  F flip  X remove  V mode  A auto-conn  Bksp undo pick  "
                "Enter OK  Esc cancel")
        extra = f"  ||  {self.header_extra}" if self.header_extra else ""
        return state + "  ||  " + keys + extra

    # -- picking ---------------------------------------------------------------

    def _ray(self, event):
        mx, my = event.mouse_region_x, event.mouse_region_y
        w_o = view3d_utils.region_2d_to_origin_3d(self._region, self._rv3d, (mx, my))
        w_d = view3d_utils.region_2d_to_vector_3d(self._region, self._rv3d, (mx, my))
        o = self._inv @ w_o
        d = (self._inv.to_3x3() @ w_d).normalized()
        return o, d, (mx, my)

    def _hit(self, context, event):
        """Ray -> element INDICES, resolved against ONE fresh bmesh.

        Returns (bm, maps, ('EDGE', idx) | ('FACE', idx) | None). No BMElem
        wrapper leaves this method: edit-mode wrappers are invalidated when the
        mesh is re-evaluated or when from_edit_mesh is called again, so only
        indices may cross a boundary. The BVH is rebuilt from this same bm so
        its face ids always match `maps`.
        """
        bm = self._bm()
        maps = _cb_index_maps(bm)
        self._bvh = BVHTree.FromBMesh(bm)
        o, d, mouse = self._ray(event)
        mode = context.tool_settings.mesh_select_mode
        radius = PICK_RADIUS_PX
        if mode[1] or self.prefer_edge:
            radius *= 1.6
        elif mode[2]:
            radius = PICK_RADIUS_FACE_PX

        def project(co):
            return view3d_utils.location_3d_to_region_2d(
                self._region, self._rv3d, self._mw @ co)

        return bm, maps, _cb_pick_index(maps, self._bvh, o, d, project, mouse, radius)

    def _update_hover(self, context, event):
        self.hover = None
        bm, maps, hit = self._hit(context, event)
        if hit is None:
            return
        kind, index = hit
        if kind == 'EDGE':
            edge = maps[1].get(index)
            if edge is None:
                return
            verts, edges, closed = _cb_expand_edge(bm, edge, self._any_sel)
            if verts and len(verts) >= 2:
                self.hover = [v.co.copy() for v in verts] + ([verts[0].co.copy()] if closed else [])
        else:
            face = maps[2].get(index)
            if face is None:
                return
            cluster = _cb_face_cluster(bm, face)
            ch = _cb_cluster_boundary(cluster)
            if ch:
                self.hover = [v.co.copy() for v in ch['verts']] + \
                             ([ch['verts'][0].co.copy()] if ch['closed'] else [])

    def _pick(self, context, event, shift=False):
        bm, maps, hit = self._hit(context, event)
        if hit is None:
            self.header_extra = "no geometry under cursor"
            return
        kind, index = hit
        edges_by_idx, faces_by_idx = maps[1], maps[2]
        if kind == 'EDGE':
            if shift:
                self.header_extra = "Shift+LMB adds faces to the current cluster"
                return
            edge = edges_by_idx.get(index)
            if edge is None:
                self.header_extra = "no geometry under cursor"
                return
            verts, edges, closed = _cb_expand_edge(bm, edge, self._any_sel)
            if not verts or len(verts) < 2:
                self.header_extra = "could not expand edge to a loop/chain"
                return
            face_ids = []
            adj_faces = {f for e in edges for f in e.link_faces}
            if adj_faces and all(f.select for f in adj_faces):
                face_ids = [f.index for f in adj_faces]
            self._add_span('EDGE', verts, edges, closed, face_ids)
        else:
            face = faces_by_idx.get(index)
            if face is None:
                self.header_extra = "no geometry under cursor"
                return
            cluster = _cb_face_cluster(bm, face)
            if shift and self.spans and self.spans[-1].kind == 'FACE':
                last = self.spans[-1]
                have = set(last.face_ids)
                added = [f for f in cluster if f.index not in have]
                if not added:
                    self.header_extra = "face already in cluster"
                    return
                merged = [faces_by_idx[i] for i in last.face_ids if i in faces_by_idx] + added
                ch = _cb_cluster_boundary(merged)
                if ch is None:
                    self.header_extra = "cluster has no boundary loop"
                    return
                last.face_ids = [f.index for f in merged]
                last.vert_ids = [v.index for v in ch['verts']]
                last.edge_ids = [e.index for e in ch['edges']]
                last.closed = ch['closed']
                last.perimeter = sum(e.calc_length() for e in ch['edges'])
                self.header_extra = f"cluster: {len(last.face_ids)} faces"
                return
            ch = _cb_cluster_boundary(cluster)
            if ch is None:
                self.header_extra = "cluster has no boundary loop"
                return
            if len(cluster) > 1:
                self.header_extra = f"cluster: {len(cluster)} faces"
            self._add_span('FACE', ch['verts'], ch['edges'], ch['closed'],
                           [f.index for f in cluster])

    def _add_span(self, kind, verts, edges, closed, face_ids):
        vids = [v.index for v in verts]
        eids = [e.index for e in edges]
        vset = set(vids)
        for i, s in enumerate(self.spans):
            if set(s.vert_ids) == vset:
                self.spans.pop(i)
                self.header_extra = f"removed {s.label}"
                return
        for s in self.spans:
            other = set(s.vert_ids)
            if vset <= other or other <= vset:
                self.header_extra = "loop already used by another span"
                return
        if any(len(e.link_faces) >= 2 for e in edges):
            self.header_extra = "interior loop: result will be non-manifold"
        elif any(set(vids) & set(s.vert_ids) for s in self.spans):
            self.header_extra = "loops share vertices: result may be non-manifold"
        else:
            self.header_extra = ""
        per = sum(e.calc_length() for e in edges)
        label = f"{'Loop' if kind == 'EDGE' else 'Cluster'} {len(self.spans) + 1}"
        self.spans.append(_Span(kind, vids, eids, closed, face_ids, label, per))

    # -- draw ------------------------------------------------------------------

    def _draw_cb(self, context):
        if getattr(self, "_handle", None) is None:
            return
        if self._shader_poly is None:
            self._shader_poly = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
            self._shader_line = gpu.shader.from_builtin('UNIFORM_COLOR')
        sp = self._shader_poly
        sl = self._shader_line
        blend_prev = gpu.state.blend_get()
        depth_prev = gpu.state.depth_test_get()
        gpu.matrix.push()
        gpu.matrix.multiply_matrix(self._mw)
        try:
            gpu.state.blend_set('ALPHA')
            gpu.state.depth_test_set('NONE')
            size = (context.region.width, context.region.height)

            def polyline(pts, color, width=2.5):
                if len(pts) < 2:
                    return
                batch = batch_for_shader(sp, 'LINE_STRIP', {"pos": pts})
                sp.bind()
                sp.uniform_float("viewportSize", size)
                sp.uniform_float("lineWidth", width)
                sp.uniform_float("color", color)
                batch.draw(sp)

            if self.hover:
                polyline(self.hover, COL_LOOP_HOVER, 3.0)
            for pts in self._span_pts:
                polyline(pts, COL_LOOP_PICKED, 3.0)

            plan = self.plan
            if plan and not plan["error"] and plan["rings"]:
                rings = plan["rings"]
                n = plan.get("n", 0)
                if plan["reduced"] or not plan["quads"]:
                    cents = plan.get("cents") or [centroid(r) for r in rings]
                    polyline(cents, COL_RING, 2.0)
                    for r in rings:
                        pts = list(r) + ([r[0]] if n else [])
                        polyline(pts, COL_RING, 1.5)
                else:
                    segs = []
                    for r in rings:
                        m = len(r)
                        closed_row = True
                        for j in range(m):
                            segs.append(r[j])
                            segs.append(r[(j + 1) % m])
                    for j in range(n):
                        for r in range(len(rings) - 1):
                            segs.append(rings[r][j])
                            segs.append(rings[r + 1][j])
                    batch = batch_for_shader(sl, 'LINES', {"pos": segs})
                    sl.bind()
                    sl.uniform_float("color", COL_RING)
                    batch.draw(sl)
                    tris = []
                    for q in plan["quads"]:
                        a, b, c, d = (rings[q[0] // n][q[0] % n],
                                      rings[q[1] // n][q[1] % n],
                                      rings[q[2] // n][q[2] % n],
                                      rings[q[3] // n][q[3] % n])
                        tris.extend((a, b, c, a, c, d))
                    if tris:
                        gpu.state.depth_test_set('LESS_EQUAL')
                        batch = batch_for_shader(sl, 'TRIS', {"pos": tris})
                        sl.bind()
                        sl.uniform_float("color", COL_SURFACE)
                        batch.draw(sl)
        except Exception:
            pass
        finally:
            gpu.matrix.pop()
            gpu.state.blend_set(blend_prev)
            gpu.state.depth_test_set(depth_prev)


def _point_seg_dist(p, a, b):
    px, py = p
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    if l2 < 1e-12:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


# ==============================================================================
# MENUS + KEYMAP + REGISTER
# ==============================================================================

def _menu_edges(self, context):
    self.layout.operator("mesh.continuous_bridge", text="Continuous Bridge",
                         icon_value=_icon())


def _menu_context(self, context):
    self.layout.operator("mesh.continuous_bridge", text="Continuous Bridge",
                         icon_value=_icon())


_icons = None


def _icon():
    global _icons
    if _icons is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        _icons = bpy.utils.previews.new()
        _icons.load("main", path, 'IMAGE')
    return _icons["main"].icon_id


_classes = (MESH_OT_continuous_bridge,)
_keymaps = []


def register():
    for c in _classes:
        bpy.utils.register_class(c)
    bpy.types.VIEW3D_MT_edit_mesh_edges.append(_menu_edges)
    bpy.types.VIEW3D_MT_edit_mesh_context_menu.append(_menu_context)
    try:
        _icon()
    except Exception:
        pass
    try:
        wm = bpy.context.window_manager
        if wm and wm.keyconfigs.addon:
            km = wm.keyconfigs.addon.keymaps.new(name="Mesh", space_type='EMPTY')
            # Ctrl+Shift+B is taken by auto_bridge_addon; user-remappable.
            kmi = km.keymap_items.new("mesh.continuous_bridge", 'B', 'PRESS',
                                      ctrl=True, shift=True, alt=True)
            _keymaps.append((km, kmi))
    except Exception:
        pass


def unregister():
    for km, kmi in _keymaps:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    _keymaps.clear()
    try:
        bpy.types.VIEW3D_MT_edit_mesh_edges.remove(_menu_edges)
        bpy.types.VIEW3D_MT_edit_mesh_context_menu.remove(_menu_context)
    except Exception:
        pass
    global _icons
    if _icons is not None:
        try:
            bpy.utils.previews.remove(_icons)
        except Exception:
            pass
        _icons = None
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()
