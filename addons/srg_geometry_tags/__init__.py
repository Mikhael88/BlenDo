bl_info = {
    "name": "Serie R - Geometry Tags",
    "author": "Michele Faccoli",
    "version": (1, 0, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Sidebar > Serie R",
    "description": "Tag objects by geometric cluster (identical, similar, unique) "
                   "and isolate one cluster at a time from a dropdown.",
    "category": "Object",
}

import bpy
import bpy.utils.previews
import json
import os
import re
from collections import Counter, defaultdict
from mathutils import Vector

try:
    import numpy as np
except Exception:
    np = None

BINS = 16
PROP_ID = "srg_id"        # identico: firma esatta del solido
PROP_ID_N = "srg_id_n"    # quante copie
PROP_SIM = "srg_sim"      # molto simile: cluster di forma
PROP_SIM_N = "srg_sim_n"
PROP_LBL = "srg_lbl"      # etichetta leggibile
PROP_DIMS = "srg_dims"    # mm, stringa
TOL_HIST = 0.10           # distanza L1 max fra istogrammi radiali
TOL_DIM = 0.005           # 5 mm di tolleranza per lato
TOL_NV = 0.20             # 20% sul numero di vertici
TOL_AREA = 0.20


# --------------------------------------------------------------------------- #
# firme
# --------------------------------------------------------------------------- #
_mat_cache = {}


def material_signature(mat):
    if mat is None:
        return ()
    if mat.name_full in _mat_cache:
        return _mat_cache[mat.name_full]
    sig = None
    try:
        if mat.use_nodes and mat.node_tree:
            for n in mat.node_tree.nodes:
                if n.type == 'BSDF_PRINCIPLED':
                    b = n.inputs["Base Color"].default_value
                    sig = (round(b[0], 2), round(b[1], 2), round(b[2], 2),
                           round(n.inputs["Metallic"].default_value, 1),
                           round(n.inputs["Roughness"].default_value, 1))
                    break
    except Exception:
        sig = None
    if sig is None:
        sig = (round(mat.diffuse_color[0], 2), round(mat.diffuse_color[1], 2),
               round(mat.diffuse_color[2], 2), round(mat.metallic, 1), round(mat.roughness, 1))
    _mat_cache[mat.name_full] = sig
    return sig


def mesh_descriptor(me):
    """Firma invariante per posizione/rotazione: vertici, facce, area, estensioni, istogramma."""
    nv = len(me.vertices)
    nf = len(me.polygons)
    if nv == 0:
        return dict(nv=0, nf=0, area=0.0, dims=(0.0, 0.0, 0.0), hist=tuple([0.0] * BINS))
    if np is not None:
        co = np.empty(nv * 3, dtype=np.float64)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        r = np.linalg.norm(co - co.mean(axis=0), axis=1)
        rmax = float(r.max()) or 1.0
        hist, _ = np.histogram(r / rmax, bins=BINS, range=(0.0, 1.0))
        hist = hist / float(hist.sum())
        dims = np.sort(co.max(axis=0) - co.min(axis=0))
        areas = np.empty(nf, dtype=np.float64)
        me.polygons.foreach_get("area", areas)
        area = float(areas.sum()) if nf else 0.0
        return dict(nv=nv, nf=nf, area=area,
                    dims=tuple(float(x) for x in dims),
                    hist=tuple(float(x) for x in hist))
    co = [tuple(v.co) for v in me.vertices]
    cx = sum(p[0] for p in co) / nv
    cy = sum(p[1] for p in co) / nv
    cz = sum(p[2] for p in co) / nv
    r = [((p[0] - cx) ** 2 + (p[1] - cy) ** 2 + (p[2] - cz) ** 2) ** 0.5 for p in co]
    rmax = max(r) or 1.0
    hist = [0.0] * BINS
    for v in r:
        hist[min(BINS - 1, int(v / rmax * BINS))] += 1.0 / nv
    xs = [p[0] for p in co]; ys = [p[1] for p in co]; zs = [p[2] for p in co]
    dims = tuple(sorted([max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)]))
    return dict(nv=nv, nf=nf, area=sum(p.area for p in me.polygons),
                dims=dims, hist=tuple(hist))


def exact_key(d):
    return (d["nv"], d["nf"], round(d["area"], 5), tuple(round(x, 3) for x in d["dims"]))


def stem(name):
    base = name.split(".")[0] if name.rsplit(".", 1)[-1].isdigit() else name
    return base.strip() or name


def dims_label(dims):
    return "×".join("%.1f" % (d * 1000.0) for d in dims) + " mm"


def similar(da, db):
    if abs(da["nv"] - db["nv"]) > max(6, TOL_NV * max(1, da["nv"])):
        return False
    if abs(da["area"] - db["area"]) > max(1e-6, TOL_AREA * max(1e-9, da["area"])):
        return False
    for x, y in zip(da["dims"], db["dims"]):
        if abs(x - y) > TOL_DIM:
            return False
    return sum(abs(x - y) for x, y in zip(da["hist"], db["hist"])) <= TOL_HIST


# --------------------------------------------------------------------------- #
# operatore: analizza e tagga
# --------------------------------------------------------------------------- #
class SRG_OT_analyze(bpy.types.Operator):
    """Compute geometric clusters and write tags on the objects"""
    bl_idname = "srg.analyze"
    bl_label = "Analyze Geometry and Tag"
    bl_options = {'REGISTER', 'UNDO'}

    solo_selezione: bpy.props.BoolProperty(
        name="Selected Only", default=False,
        description="Analyze only the selected objects (useful in huge scenes)")

    def execute(self, context):
        scene = context.scene
        objs = [o for o in (context.selected_objects if self.solo_selezione else scene.objects)
                if o.type == 'MESH' and o.data]
        if not objs:
            self.report({'ERROR'}, "No mesh to analyze")
            return {'CANCELLED'}

        cache = {}
        desc = {}
        for o in objs:
            key = o.data.name_full
            if key not in cache:
                cache[key] = mesh_descriptor(o.data)
            desc[o.name] = cache[key]

        # --- identici -------------------------------------------------------
        by_key = defaultdict(list)
        for o in objs:
            by_key[exact_key(desc[o.name])].append(o)

        # --- molto simili fra chi non ha gemelli esatti ----------------------
        buckets = defaultdict(list)
        for o in objs:
            d = desc[o.name]
            buckets[(round(d["dims"][0], 2), round(d["dims"][1], 2))].append(o)
        parent = {o.name: o.name for o in objs}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def union(x, y):
            rx, ry = find(x), find(y)
            if rx != ry:
                parent[ry] = rx

        for group in buckets.values():
            if len(group) < 2:
                continue
            for i in range(len(group)):
                di = desc[group[i].name]
                for j in range(i + 1, len(group)):
                    dj = desc[group[j].name]
                    if similar(di, dj):
                        union(group[i].name, group[j].name)

        sim_groups = defaultdict(list)
        for o in objs:
            sim_groups[find(o.name)].append(o)

        # --- scrittura dei tag ---------------------------------------------
        n_id_clusters = 0
        n_sim_clusters = 0
        id_counter = 0
        for k, group in sorted(by_key.items(), key=lambda kv: -len(kv[1])):
            if len(group) < 2:
                continue
            n_id_clusters += 1
            id_counter += 1
            cid = "ID%03d" % id_counter
            d = desc[group[0].name]
            lbl = "%d× %s · %s" % (len(group), Counter(stem(o.name) for o in group).most_common(1)[0][0],
                                   dims_label(d["dims"]))
            for o in group:
                o[PROP_ID] = cid
                o[PROP_ID_N] = len(group)
                o[PROP_LBL] = lbl
                o[PROP_DIMS] = dims_label(d["dims"])

        sim_counter = 0
        for _root, group in sorted(sim_groups.items(), key=lambda kv: -len(kv[1])):
            if len(group) < 2:
                continue
            # scarta i gruppi che sono gia' tutti identici fra loro
            if len({exact_key(desc[o.name]) for o in group}) == 1:
                continue
            n_sim_clusters += 1
            sim_counter += 1
            cid = "SIM%03d" % sim_counter
            d = desc[group[0].name]
            lbl = "~%d× %s · %s" % (len(group), Counter(stem(o.name) for o in group).most_common(1)[0][0],
                                    dims_label(d["dims"]))
            for o in group:
                o[PROP_SIM] = cid
                o[PROP_SIM_N] = len(group)
                if PROP_LBL not in o:
                    o[PROP_LBL] = lbl
                o["srg_lbl_sim"] = lbl

        # pulizia tag stantii su oggetti che non sono piu' in un cluster
        for o in objs:
            if PROP_ID in o and len(by_key[exact_key(desc[o.name])]) < 2:
                del o[PROP_ID]

        unici = sum(1 for o in objs if PROP_ID not in o and PROP_SIM not in o)
        scene.srg_stats = "identical: %d clusters · similar: %d clusters · unique: %d objects" % (
            n_id_clusters, n_sim_clusters, unici)
        self.report({'INFO'}, scene.srg_stats)
        return {'FINISHED'}


# --------------------------------------------------------------------------- #
# operatore: seleziona / isola il cluster scelto
# --------------------------------------------------------------------------- #
def _cluster_objects(context, category, cid):
    prop = PROP_ID if category == 'ID' else PROP_SIM
    return [o for o in context.scene.objects if o.type == 'MESH' and o.get(prop) == cid]


class SRG_OT_select(bpy.types.Operator):
    """Select the objects of the chosen cluster and frame them"""
    bl_idname = "srg.select_cluster"
    bl_label = "Select Cluster"
    bl_options = {'REGISTER', 'UNDO'}

    isola: bpy.props.BoolProperty(name="Isolate (hide the rest)", default=True)
    inquadra: bpy.props.BoolProperty(name="Frame in View", default=True)

    def execute(self, context):
        scene = context.scene
        objs = _cluster_objects(context, scene.srg_category, scene.srg_cluster)
        if not objs:
            self.report({'WARNING'}, "Empty or missing cluster")
            return {'CANCELLED'}
        vl = context.view_layer
        for o in vl.objects:
            try:
                o.select_set(False)
                if self.isola:
                    o.hide_set(True)
            except Exception:
                pass
        for o in objs:
            try:
                o.hide_set(False)
                o.select_set(True)
            except Exception:
                pass
        vl.objects.active = objs[0]
        if self.inquadra:
            try:
                for area in context.screen.areas:
                    if area.type == 'VIEW_3D':
                        with context.temp_override(area=area, region=[r for r in area.regions if r.type == 'WINDOW'][0]):
                            bpy.ops.view3d.view_selected()
                        break
            except Exception:
                pass
        self.report({'INFO'}, "%d objects in cluster %s" % (len(objs), scene.srg_cluster))
        return {'FINISHED'}


class SRG_OT_pick_from_active(bpy.types.Operator):
    """Point the dropdown at the active object's cluster and select it"""
    bl_idname = "srg.pick_from_active"
    bl_label = "Cluster of Active Object"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        o = context.active_object or (context.selected_objects[0] if context.selected_objects else None)
        if o is None:
            self.report({'WARNING'}, "No active object")
            return {'CANCELLED'}
        scn = context.scene
        if o.get(PROP_ID) and o.get(PROP_ID_N, 1) >= 2:
            scn.srg_category = 'ID'
            scn.srg_cluster = o[PROP_ID]
        elif o.get(PROP_SIM):
            scn.srg_category = 'SIM'
            scn.srg_cluster = o[PROP_SIM]
        else:
            self.report({'WARNING'}, "%s has no geometric twin (unique)" % o.name)
            return {'CANCELLED'}
        return bpy.ops.srg.select_cluster(isola=True, inquadra=True)


def _bucket(props):
    """(prop, cid) -> set di nomi oggetto, in un solo passaggio sulla scena."""
    out = defaultdict(set)
    for o in bpy.context.scene.objects:
        if o.type != 'MESH':
            continue
        for p in props:
            cid = o.get(p)
            if cid:
                out[(p, cid)].add(o.name)
    return out


def _select_names(context, names, isola=True, inquadra=True):
    vl = context.view_layer
    objs = [vl.objects[n] for n in names if n in vl.objects]
    if not objs:
        return []
    for o in vl.objects:
        try:
            o.select_set(False)
            if isola:
                o.hide_set(True)
        except Exception:
            pass
    for o in objs:
        try:
            o.hide_set(False)
            o.select_set(True)
        except Exception:
            pass
    vl.objects.active = objs[0]
    if inquadra:
        try:
            for area in context.screen.areas:
                if area.type == 'VIEW_3D':
                    with context.temp_override(area=area,
                                               region=[r for r in area.regions if r.type == 'WINDOW'][0]):
                        bpy.ops.view3d.view_selected()
                    break
        except Exception:
            pass
    return objs


def obj_diag_mm(o):
    try:
        return max(o.dimensions) * 1000.0
    except Exception:
        return 0.0


_key_cache = {}


def _key_of(o, cache=None):
    """Chiave geometrica stabile: usa il tag se c'e', altrimenti calcola la firma."""
    cid = o.get(PROP_ID)
    if cid:
        return cid
    if not o.data:
        return "K?" + o.name
    dn = o.data.name_full
    if dn not in _key_cache:
        _key_cache[dn] = "K".join(["K", str(exact_key(mesh_descriptor(o.data)))])
    return _key_cache[dn]


def _fam_collections():
    """nome collection di famiglia -> oggetti mesh (una sola famiglia per oggetto)."""
    out = defaultdict(list)
    for o in bpy.context.scene.objects:
        if o.type != 'MESH':
            continue
        fam = None
        for c in o.users_collection:
            if c.name.startswith("R "):
                fam = c.name
                break
        if fam is None and o.users_collection:
            fam = o.users_collection[0].name
        if fam:
            out[fam].append(o)
    return out


def _breakdown(buckets, keys, n=3):
    items = sorted(((len(buckets.get(k, ())), k) for k in keys), reverse=True)[:n]
    parts = []
    for cnt, key in items:
        p, _, cid = key.partition(":") if isinstance(key, str) else (key[0], "", key[1])
        lbl = ""
        for o in buckets.get(key, ()):
            ob = bpy.context.scene.objects.get(o)
            if ob is not None:
                lbl = ob.get("srg_lbl_sim" if p == PROP_SIM else PROP_LBL, "") or ""
                break
        lbl = re.sub(r"^~?\d+×\s*", "", lbl)
        parts.append("%d× %s" % (cnt, lbl or cid))
    return " · ".join(parts)


class SRG_OT_find_selected(bpy.types.Operator):
    """Find in the scene the equivalents of ALL selected objects (union of their clusters)"""
    bl_idname = "srg.find_selected"
    bl_label = "Find Equivalents of Selection"
    bl_options = {'REGISTER', 'UNDO'}

    modo: bpy.props.EnumProperty(
        name="Search",
        items=[('BOTH', "Parts: identical + similar", "For each selected object, exact twins and near-twins"),
               ('ID', "Parts: identical only", "For each selected object, its exact twins"),
               ('SIM', "Parts: similar only", "Near-twins with the same dimensions"),
               ('GRUPPO', "Group (assembly)",
                "Find in which products the ENTIRE selected combination appears")],
        default='BOTH')
    min_size: bpy.props.FloatProperty(
        name="Minimum Size (mm)", default=80.0, min=0.0, max=5000.0,
        description="Ignore objects whose largest dimension is below this threshold "
                    "(screws, hinges, small hardware): they are neither searched nor selected")
    isola: bpy.props.BoolProperty(name="Isolate", default=True)
    inquadra: bpy.props.BoolProperty(name="Frame in View", default=True)

    def execute(self, context):
        scn = context.scene
        src = [o for o in context.selected_objects if o.type == 'MESH' and o.data]
        if not src:
            self.report({'WARNING'}, "Select at least one mesh")
            return {'CANCELLED'}
        min_size = self.min_size
        src_big = [o for o in src if obj_diag_mm(o) >= min_size]
        esclusi = len(src) - len(src_big)
        nota = " · %d skipped < %d mm" % (esclusi, int(min_size)) if esclusi else ""

        if self.modo == 'GRUPPO':
            return self._gruppo(context, src_big, nota)

        props = []
        if self.modo in ('BOTH', 'ID'):
            props.append(PROP_ID)
        if self.modo in ('BOTH', 'SIM'):
            props.append(PROP_SIM)

        buckets = defaultdict(set)
        for o in scn.objects:
            if o.type != 'MESH' or obj_diag_mm(o) < min_size:
                continue
            for p in props:
                cid = o.get(p)
                if cid:
                    buckets[(p, cid)].add(o.name)

        keys, senza = set(), []
        for o in src_big:
            hit = [(p, o[p]) for p in props if o.get(p)]
            if hit:
                keys.update(hit)
            else:
                senza.append(o.name)
        if not keys:
            msg = "No equivalent above %d mm" % int(min_size)
            self.report({'WARNING'}, msg)
            scn.srg_last_stats = msg
            return {'CANCELLED'}

        members = set(o.name for o in src_big)
        for k in keys:
            members |= buckets.get(k, set())
        extra = len(members) - len(src_big)

        objs = _select_names(context, members, self.isola, self.inquadra)
        scn.srg_last_ids = ";".join("%s:%s" % (p, cid) for p, cid in sorted(keys))
        scn.srg_last_names = "|".join(o.name for o in objs)
        scn.srg_last_stats = ("%d selected · %d clusters · %d objects (+%d twins)%s%s" % (
            len(src_big), len(keys), len(objs), extra,
            " · %d without twins" % len(senza) if senza else "", nota))
        self.report({'INFO'}, scn.srg_last_stats + "  |  " + _breakdown(buckets, keys))
        return {'FINISHED'}

    def _gruppo(self, context, src_big, nota):
        """The whole selected combination must appear again in a product."""
        scn = context.scene
        if not src_big:
            msg = "No selected part is larger than %d mm" % int(self.min_size)
            self.report({'WARNING'}, msg)
            scn.srg_last_stats = msg
            return {'CANCELLED'}
        tagged = [o for o in src_big if o.get(PROP_ID)]
        unici = len(src_big) - len(tagged)
        nota2 = " · %d unique parts skipped" % unici if unici else ""
        if not tagged:
            msg = "all selected parts are unique in the scene: no group to look for"
            self.report({'WARNING'}, msg + nota)
            scn.srg_last_stats = msg + nota
            return {'CANCELLED'}
        sel_counter = Counter(_key_of(o) for o in tagged)
        total = sum(sel_counter.values())
        colls = _fam_collections()
        hits, best = [], (0.0, "")
        for cname, members in colls.items():
            cc = Counter(_key_of(o) for o in members if obj_diag_mm(o) >= self.min_size)
            got = sum(min(sel_counter[k], cc.get(k, 0)) for k in sel_counter)
            cov = got / float(total) if total else 0.0
            if cov >= 0.999:
                hits.append(cname)
            elif cov > best[0]:
                best = (cov, cname)
        if not hits:
            msg = "no product contains all %d parts" % total
            if best[1]:
                msg += " · best: %s at %d%%" % (best[1], int(round(best[0] * 100)))
            self.report({'WARNING'}, msg + nota)
            scn.srg_last_stats = msg + nota
            return {'CANCELLED'}

        wanted = set(sel_counter)
        names = set()
        for cname in hits:
            for o in colls[cname]:
                if obj_diag_mm(o) >= self.min_size and _key_of(o) in wanted:
                    names.add(o.name)
        objs = _select_names(context, names, self.isola, self.inquadra)
        scn.srg_last_ids = ""
        scn.srg_last_names = "|".join(o.name for o in objs)
        scn.srg_last_stats = "group of %d parts · %d products · %d objects%s%s" % (
            total, len(hits), len(objs), nota2, nota)
        self.report({'INFO'}, scn.srg_last_stats)
        return {'FINISHED'}


class SRG_OT_reselect_last(bpy.types.Operator):
    """Reselect the last result found"""
    bl_idname = "srg.reselect_last"
    bl_label = "Reselect Last Result"
    bl_options = {'REGISTER', 'UNDO'}

    isola: bpy.props.BoolProperty(name="Isolate", default=True)

    def execute(self, context):
        scn = context.scene
        if scn.srg_last_names:
            names = {n for n in scn.srg_last_names.split("|") if n}
            objs = _select_names(context, names, self.isola, True)
            self.report({'INFO'}, "%d objects" % len(objs))
            return {'FINISHED'}
        if not scn.srg_last_ids:
            self.report({'WARNING'}, "No previous result")
            return {'CANCELLED'}
        keys = set()
        for tok in scn.srg_last_ids.split(";"):
            p, _, cid = tok.partition(":")
            if p and cid:
                keys.add((p, cid))
        buckets = _bucket({p for p, _ in keys})
        members = set()
        for k in keys:
            members |= buckets.get(k, set())
        objs = _select_names(context, members, self.isola, True)
        self.report({'INFO'}, "%d objects" % len(objs))
        return {'FINISHED'}


class SRG_OT_show_all(bpy.types.Operator):
    """Clear the isolation and show every object"""
    bl_idname = "srg.show_all"
    bl_label = "Show All"

    def execute(self, context):
        for o in context.view_layer.objects:
            try:
                o.hide_set(False)
            except Exception:
                pass
        return {'FINISHED'}


class SRG_OT_tag_to_collection(bpy.types.Operator):
    """Gather the current cluster into a quarantine collection (nothing is deleted)"""
    bl_idname = "srg.to_quarantine"
    bl_label = "Cluster to Quarantine"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        objs = _cluster_objects(context, scene.srg_category, scene.srg_cluster)
        if not objs:
            self.report({'WARNING'}, "Empty cluster")
            return {'CANCELLED'}
        name = "ZZ_%s_%s" % ("IDENTICAL" if scene.srg_category == 'ID' else "SIMILAR", scene.srg_cluster)
        coll = bpy.data.collections.get(name) or bpy.data.collections.new(name)
        if coll.name not in [c.name for c in scene.collection.children]:
            scene.collection.children.link(coll)
        try:
            coll.color_tag = 'COLOR_01' if scene.srg_category == 'ID' else 'COLOR_04'
        except Exception:
            pass
        for o in objs:
            for c in list(o.users_collection):
                c.objects.unlink(o)
            coll.objects.link(o)
        self.report({'INFO'}, "%d objects -> %s" % (len(objs), name))
        return {'FINISHED'}


class SRG_OT_export(bpy.types.Operator):
    """Export the cluster list as JSON next to the .blend file"""
    bl_idname = "srg.export_json"
    bl_label = "Export JSON Report"

    def execute(self, context):
        scene = context.scene
        out = defaultdict(list)
        for o in scene.objects:
            if o.type != 'MESH':
                continue
            for prop in (PROP_ID, PROP_SIM):
                if o.get(prop):
                    out[o[prop]].append(o.name)
        path = os.path.join(os.path.dirname(bpy.data.filepath) or os.path.expanduser("~"),
                            "srg_clusters.json")
        data = {k: dict(n=len(v), objects=sorted(v)[:200]) for k, v in sorted(out.items())}
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1, ensure_ascii=False)
        self.report({'INFO'}, "written " + path)
        return {'FINISHED'}


# --------------------------------------------------------------------------- #
# icona
# --------------------------------------------------------------------------- #
_preview = None


def _icon():
    return _preview["main"].icon_id if _preview is not None else 0


def _load_icon():
    global _preview
    path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
    if not os.path.isfile(path):
        return
    try:
        _preview = bpy.utils.previews.new()
        _preview.load("main", path, 'IMAGE')
    except Exception:
        _preview = None


# --------------------------------------------------------------------------- #
# pannello
# --------------------------------------------------------------------------- #
class SRG_PT_panel(bpy.types.Panel):
    bl_label = "Geometry Tags"
    bl_idname = "SRG_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Serie R"

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        scn = context.scene
        lay = self.layout

        col = lay.column(align=True)
        col.operator("srg.analyze", text="Analyze Geometry and Tag", icon_value=_icon())
        col.label(text=scn.srg_stats if scn.srg_stats else "Not analyzed yet",
                  icon='INFO')

        lay.separator()
        box = lay.box()
        box.label(text="Equivalents of Multiple Objects", icon='DUPLICATE')
        box.prop(scn, "srg_multi_modo", text="Search")
        box.prop(scn, "srg_min_size", text="Min Size (mm)", slider=True)
        opm = box.operator("srg.find_selected", text="Find Equivalents", icon='VIEWZOOM')
        opm.modo = scn.srg_multi_modo
        opm.min_size = scn.srg_min_size
        opm.isola = True
        if scn.srg_last_stats:
            box.label(text=scn.srg_last_stats, icon='INFO')
            box.operator("srg.reselect_last", text="Reselect Last Result",
                         icon='RESTRICT_SELECT_OFF')

        lay.separator()
        box = lay.box()
        box.label(text="Cluster Browser", icon='OUTLINER_OB_GROUP_INSTANCE')
        box.prop(scn, "srg_category", text="Category")
        box.prop(scn, "srg_filter", text="Filter", icon='VIEWZOOM')
        box.prop(scn, "srg_cluster", text="Cluster")
        box.operator("srg.pick_from_active", text="Cluster of Active Object",
                     icon='EYEDROPPER')

        row = box.row(align=True)
        row.operator("srg.select_cluster", text="Isolate Cluster",
                     icon='RESTRICT_SELECT_OFF').isola = True
        row.operator("srg.show_all", text="Show All", icon='HIDE_OFF')

        row2 = box.row(align=True)
        op = row2.operator("srg.select_cluster", text="Select Only", icon='MOUSE_LMB')
        op.isola = False
        op.inquadra = True
        row2.operator("srg.to_quarantine", text="Quarantine",
                      icon='COLLECTION_NEW')

        lay.separator()
        lay.operator("srg.export_json", text="Export JSON Report", icon='TEXT')


# --------------------------------------------------------------------------- #
# dropdown
# --------------------------------------------------------------------------- #
def _items_cluster(self, context):
    prop = PROP_ID if self.srg_category == 'ID' else PROP_SIM
    needle = (self.srg_filter or "").strip().lower()
    counts = Counter()
    labels = {}
    for o in context.scene.objects:
        cid = o.get(prop)
        if not cid:
            continue
        counts[cid] += 1
        if cid not in labels:
            labels[cid] = o.get("srg_lbl_sim" if prop == PROP_SIM else PROP_LBL, cid)
    items = [("NONE", "— Select a cluster —", "Nothing selected")]
    for cid, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        lbl = labels.get(cid, cid)
        if needle and needle not in ("%s %s" % (cid, lbl)).lower():
            continue
        items.append((cid, "%s — %s" % (cid, lbl),
                      "%d objects in this cluster" % n))
        if len(items) > 400:
            break
    return items


# --------------------------------------------------------------------------- #
# registrazione
# --------------------------------------------------------------------------- #
classes = (SRG_OT_analyze, SRG_OT_select, SRG_OT_pick_from_active, SRG_OT_find_selected,
           SRG_OT_reselect_last, SRG_OT_show_all, SRG_OT_tag_to_collection, SRG_OT_export,
           SRG_PT_panel)


def register():
    _load_icon()
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.srg_stats = bpy.props.StringProperty(default="")
    bpy.types.Scene.srg_last_stats = bpy.props.StringProperty(default="")
    bpy.types.Scene.srg_last_ids = bpy.props.StringProperty(default="")
    bpy.types.Scene.srg_last_names = bpy.props.StringProperty(default="")
    bpy.types.Scene.srg_min_size = bpy.props.FloatProperty(
        name="Minimum Size (mm)", default=80.0, min=0.0, max=5000.0,
        description="Below this threshold small hardware is ignored by searches")
    bpy.types.Scene.srg_multi_modo = bpy.props.EnumProperty(
        name="Search",
        items=[('BOTH', "Parts: identical + similar", "Exact twins and near-twins of each object"),
               ('ID', "Parts: identical only", "For each selected object, its exact twins"),
               ('SIM', "Parts: similar only", "Same dimensions, nearly identical shape"),
               ('GRUPPO', "Group (assembly)",
                "Find in which products the ENTIRE selected combination appears")],
        default='BOTH')
    bpy.types.Scene.srg_filter = bpy.props.StringProperty(
        name="Filter", default="",
        description="Filter the dropdown by cluster id or name: e.g. 'screw', 'door', '7LM'")
    bpy.types.Scene.srg_category = bpy.props.EnumProperty(
        name="Category",
        items=[('ID', "Identical", "Same solid, identical geometry (screws, bolts, double panels)"),
               ('SIM', "Very Similar", "Same dimensions and similar shape, but not identical")],
        default='ID')
    bpy.types.Scene.srg_cluster = bpy.props.EnumProperty(
        name="Cluster", items=_items_cluster, default=0,
        description="Geometric clusters found in the scene: pick one to isolate it")


def unregister():
    global _preview
    if _preview is not None:
        try:
            bpy.utils.previews.remove(_preview)
        except Exception:
            pass
        _preview = None
    for prop in ("srg_stats", "srg_filter", "srg_category", "srg_cluster",
                 "srg_last_stats", "srg_last_ids", "srg_last_names", "srg_min_size",
                 "srg_multi_modo"):
        try:
            delattr(bpy.types.Scene, prop)
        except Exception:
            pass
    for c in reversed(classes):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()
