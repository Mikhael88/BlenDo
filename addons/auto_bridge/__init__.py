"""Auto Bridge v4.0 - MODO-style bridge with true "Auto Connection" to the flanks.

Features:
  * Detects the flanks (adjacent boundary edges) and welds the new quad faces straight to them
  * Follows the curvature of flanks and boundaries via bilinear / Coons patch interpolation
  * If edge or flank counts differ, it equalizes them by splitting the longest edges -> ALL QUADS
  * If there are no flanks (two loops/cylinders separated in space), it does a direct bridge
    with automatic optimal-twist detection, so the result is never twisted.
"""

bl_info = {
    "name": "Auto Bridge (MODO Auto-Connection)",
    "author": "Michele Faccoli",
    "version": (4, 0, 0),
    "blender": (5, 0, 0),
    "location": "Edit Mode > Ctrl+Shift+B | Edge menu | Context menu | View3D > Sidebar > Edit",
    "description": "Bridges two boundary loops with all-quad faces and auto-welds them to the side flanks, MODO style.",
    "category": "Mesh",
}

import os

import bpy
import bmesh
import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed

VERSION = "v4.0 (MODO Auto Connection)"

_preview = None


def _icon():
    """Return the custom add-on icon id, or 0 when the icon is unavailable."""
    global _preview
    if _preview is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        _preview = bpy.utils.previews.new()
        _preview.load("main", path, 'IMAGE')
    return _preview["main"].icon_id


# ==============================================================================
# HELPERS: BOUNDARY EDGE CHAIN EXTRACTION AND ORDERING
# ==============================================================================

def _get_boundary_edges(bm, selected_only=False):
    if selected_only:
        return [e for e in bm.edges if e.select and len(e.link_faces) == 1]
    return [e for e in bm.edges if len(e.link_faces) == 1]


def _order_edge_chain(edges):
    """Order a list of connected edges into a vertex sequence [v0, v1, ..., vn].
    Returns: (ordered_verts, ordered_edges, is_closed)"""
    if not edges:
        return None, None, False

    adj = {}
    for e in edges:
        for v in e.verts:
            adj.setdefault(v, []).append(e)

    ends = [v for v, es in adj.items() if len(es) == 1]
    is_closed = (len(ends) == 0)

    cur_v = ends[0] if ends else next(iter(adj))
    ordered_verts = [cur_v]
    ordered_edges = []
    prev_e = None

    while True:
        next_e = None
        for e in adj[cur_v]:
            if e is not prev_e:
                next_e = e
                break
        if next_e is None:
            break

        ordered_edges.append(next_e)
        next_v = next_e.other_vert(cur_v)
        if next_v is None:
            break

        if is_closed and next_v == ordered_verts[0]:
            break

        ordered_verts.append(next_v)
        prev_e = next_e
        cur_v = next_v

        if len(ordered_verts) > len(edges) + 2:
            break

    return ordered_verts, ordered_edges, is_closed


def _extract_chains(selected_edges):
    """Group the selected edges into separate connected components."""
    if not selected_edges:
        return []

    edge_set = set(selected_edges)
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

        verts, edges, closed = _order_edge_chain(comp)
        if verts and len(verts) >= 2:
            chains.append({
                'verts': verts,
                'edges': edges,
                'closed': closed
            })

    return chains


# ==============================================================================
# FLANK SEARCH ALONG THE OPEN BOUNDARIES
# ==============================================================================

def _find_boundary_path(start_v, target_verts, allowed_edges):
    """BFS for the shortest path along the unselected boundary edges from start_v to one of target_verts."""
    if start_v in target_verts:
        return [start_v]

    adj = {}
    for e in allowed_edges:
        for v in e.verts:
            adj.setdefault(v, []).append(e)

    queue = [[start_v]]
    visited = {start_v}

    while queue:
        path = queue.pop(0)
        curr = path[-1]

        if curr in target_verts and len(path) > 1:
            return path

        for e in adj.get(curr, []):
            nxt = e.other_vert(curr)
            if nxt not in visited:
                visited.add(nxt)
                queue.append(path + [nxt])

    return None


def _get_chain_edges_from_verts(bm, vert_list):
    """Given an ordered vertex list, return the matching bmesh edges."""
    edges = []
    for i in range(len(vert_list) - 1):
        v1, v2 = vert_list[i], vert_list[i + 1]
        for e in v1.link_edges:
            if e.other_vert(v1) is v2:
                edges.append(e)
                break
    return edges


def _subdivide_chain_to_target(bm, vert_list, target_count):
    """Split the longest chain edges with bmesh.utils.edge_split until len(vert_list) == target_count."""
    while len(vert_list) < target_count:
        longest_edge = None
        max_len = -1.0
        best_idx = 0
        best_v1 = None

        for i in range(len(vert_list) - 1):
            v1, v2 = vert_list[i], vert_list[i + 1]
            if not v1.is_valid or not v2.is_valid:
                continue
            for e in v1.link_edges:
                if e.is_valid and e.other_vert(v1) is v2:
                    ln = (v1.co - v2.co).length
                    if ln > max_len:
                        max_len = ln
                        longest_edge = e
                        best_idx = i
                        best_v1 = v1
                    break

        if not longest_edge:
            break

        _new_e, new_v = bmesh.utils.edge_split(longest_edge, best_v1, 0.5)
        vert_list.insert(best_idx + 1, new_v)

    bm.edges.ensure_lookup_table()
    bm.verts.ensure_lookup_table()
    return vert_list


# ==============================================================================
# BRIDGE WITH AUTO-CONNECTION (MODO STYLE)
# ==============================================================================

def _bridge_with_flanks(bm, chain_A, chain_B, flank_L, flank_R):
    """Build the quad grid by interpolating the 4 boundaries (Coons patch) and welding to the flanks."""
    nu = len(chain_A) - 1
    nv = len(flank_L) - 1

    # Initialize the vertex grid (nv + 1 rows x nu + 1 columns)
    grid = [[None for _ in range(nu + 1)] for _ in range(nv + 1)]

    # Assign the existing boundary vertices
    for u in range(nu + 1):
        grid[0][u] = chain_A[u]
        grid[nv][u] = chain_B[u]

    for v in range(nv + 1):
        grid[v][0] = flank_L[v]
        grid[v][nu] = flank_R[v]

    # Coordinates of the 4 corners
    c00 = chain_A[0].co
    c10 = chain_A[nu].co
    c01 = chain_B[0].co
    c11 = chain_B[nu].co

    # Create the interior vertices with Coons interpolation
    for v in range(1, nv):
        t = v / nv
        pl = flank_L[v].co
        pr = flank_R[v].co

        for u in range(1, nu):
            s = u / nu
            pa = chain_A[u].co
            pb = chain_B[u].co

            # Bilinear blending of the corners
            corner = (1.0 - s) * (1.0 - t) * c00 + s * (1.0 - t) * c10 + (1.0 - s) * t * c01 + s * t * c11
            # Coons blending between the 4 curves
            co = (1.0 - t) * pa + t * pb + (1.0 - s) * pl + s * pr - corner
            grid[v][u] = bm.verts.new(co)

    bm.verts.ensure_lookup_table()

    # Create the quad faces
    created_faces = []
    for v in range(nv):
        for u in range(nu):
            v00 = grid[v][u]
            v10 = grid[v][u + 1]
            v11 = grid[v + 1][u + 1]
            v01 = grid[v + 1][u]

            try:
                f = bm.faces.new([v00, v10, v11, v01])
            except ValueError:
                try:
                    f = bm.faces.new([v00, v01, v11, v10])
                except ValueError:
                    continue
            created_faces.append(f)

    if created_faces:
        try:
            bmesh.ops.recalc_face_normals(bm, faces=created_faces)
        except Exception:
            pass

    return created_faces


# ==============================================================================
# STANDARD BRIDGE FOR ISOLATED LOOPS (NO FLANKS)
# ==============================================================================

def _bridge_disconnected_loops(bm, loop_A, loop_B, segments=1):
    """Bridge two separate loops/cylinders with no adjacent flanks."""
    # 1. Equalize vertex counts if needed
    if len(loop_A) != len(loop_B):
        target = max(len(loop_A), len(loop_B))
        if len(loop_A) < target:
            loop_A = _subdivide_chain_to_target(bm, loop_A, target)
        if len(loop_B) < target:
            loop_B = _subdivide_chain_to_target(bm, loop_B, target)

    # 2. Find the optimal twist by testing both directions
    n = len(loop_A)
    best_cost = 1e18
    best_off = 0
    best_rev = False

    for rev in (False, True):
        test_B = list(reversed(loop_B)) if rev else list(loop_B)
        for off in range(n):
            cost = sum((loop_A[i].co - test_B[(i + off) % n].co).length_squared for i in range(n))
            if cost < best_cost:
                best_cost = cost
                best_off = off
                best_rev = rev

    B_aligned = list(reversed(loop_B)) if best_rev else list(loop_B)
    if best_off != 0:
        B_aligned = B_aligned[best_off:] + B_aligned[:best_off]

    # 3. Build the grid with segments
    created_faces = []
    rows = [loop_A]

    for s in range(1, segments):
        factor = s / segments
        row = []
        for i in range(n):
            co = loop_A[i].co.lerp(B_aligned[i].co, factor)
            row.append(bm.verts.new(co))
        rows.append(row)
    rows.append(B_aligned)

    bm.verts.ensure_lookup_table()

    for s in range(segments):
        r1, r2 = rows[s], rows[s + 1]
        for i in range(n):
            i_next = (i + 1) % n
            v0 = r1[i]
            v1 = r1[i_next]
            v2 = r2[i_next]
            v3 = r2[i]
            try:
                f = bm.faces.new([v0, v1, v2, v3])
            except ValueError:
                try:
                    f = bm.faces.new([v0, v3, v2, v1])
                except ValueError:
                    continue
            created_faces.append(f)

    if created_faces:
        try:
            bmesh.ops.recalc_face_normals(bm, faces=created_faces)
        except Exception:
            pass

    return created_faces


# ==============================================================================
# MAIN OPERATOR
# ==============================================================================

class MESH_OT_auto_bridge(bpy.types.Operator):
    """Bridge two selected boundary loops with quads, auto-welding to the side flanks"""
    bl_idname = "mesh.auto_bridge"
    bl_label = "Auto Bridge"
    bl_options = {'REGISTER', 'UNDO'}

    segments: bpy.props.IntProperty(
        name="Segments (Isolated Loops)",
        description="Number of intermediate cuts between two loops separated in space (no adjacent flanks)",
        default=1,
        min=1,
        max=32
    )

    auto_connect_flanks: bpy.props.BoolProperty(
        name="Auto-Connect Flanks",
        description="Detect the vertices along the side flanks and weld the bridge to them",
        default=True
    )

    @classmethod
    def poll(cls, context):
        ob = context.active_object
        return context.mode == 'EDIT_MESH' and ob is not None and ob.type == 'MESH'

    def execute(self, context):
        ob = context.active_object
        me = ob.data
        bm = bmesh.from_edit_mesh(me)

        # 1. Collect selected boundary edges (link_faces == 1)
        selected_boundary = [e for e in bm.edges if e.select and len(e.link_faces) == 1]
        if len(selected_boundary) < 2:
            self.report({'WARNING'}, "Select at least two boundary edges or loops to bridge.")
            return {'CANCELLED'}

        # 2. Group into chains
        chains = _extract_chains(selected_boundary)
        if len(chains) != 2:
            self.report({'WARNING'}, f"Found {len(chains)} selected chains: select exactly 2 opposite boundaries or loops.")
            return {'CANCELLED'}

        chain_A = chains[0]['verts']
        chain_B = chains[1]['verts']

        # 3. Look for flanks (an opening in the mesh surface)
        has_flanks = False
        flank_L = None
        flank_R = None

        if self.auto_connect_flanks and not chains[0]['closed'] and not chains[1]['closed']:
            all_bound_edges = [e for e in bm.edges if len(e.link_faces) == 1]
            sel_edges_set = set(selected_boundary)
            unselected_boundary = [e for e in all_bound_edges if e not in sel_edges_set]

            # Look for a path between the start of A and B
            path_1 = _find_boundary_path(chain_A[0], {chain_B[0], chain_B[-1]}, unselected_boundary)
            if path_1:
                # If path_1 ends on chain_B[-1], reverse chain_B
                if path_1[-1] == chain_B[-1]:
                    chain_B.reverse()

                path_2 = _find_boundary_path(chain_A[-1], {chain_B[-1]}, unselected_boundary)
                if path_2:
                    flank_L = path_1
                    flank_R = path_2
                    has_flanks = True

        # 4. Run the bridge
        created = []
        if has_flanks:
            # Equalize chain A and B vertex counts if they differ
            if len(chain_A) != len(chain_B):
                target_u = max(len(chain_A), len(chain_B))
                chain_A = _subdivide_chain_to_target(bm, chain_A, target_u)
                chain_B = _subdivide_chain_to_target(bm, chain_B, target_u)

            # Equalize left and right flanks if they differ
            if len(flank_L) != len(flank_R):
                target_v = max(len(flank_L), len(flank_R))
                flank_L = _subdivide_chain_to_target(bm, flank_L, target_v)
                flank_R = _subdivide_chain_to_target(bm, flank_R, target_v)

            created = _bridge_with_flanks(bm, chain_A, chain_B, flank_L, flank_R)
            mode_msg = f"auto-connected to {len(flank_L) - 1} flank segments"
        else:
            # Two isolated loops (no flanks connecting them)
            created = _bridge_disconnected_loops(bm, chain_A, chain_B, segments=self.segments)
            mode_msg = f"isolated loops: {self.segments} segment(s)"

        # 5. Cleanup and refresh
        bmesh.update_edit_mesh(me)
        me.update()

        if created:
            self.report({'INFO'}, f"Auto Bridge finished ({len(created)} quads | {mode_msg}).")
            return {'FINISHED'}
        else:
            self.report({'WARNING'}, "Could not bridge the selected boundaries.")
            return {'CANCELLED'}


# ==============================================================================
# UI & REGISTRATION
# ==============================================================================

class VIEW3D_PT_auto_bridge(bpy.types.Panel):
    bl_label = "Auto Bridge"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Edit"

    @classmethod
    def poll(cls, context):
        ob = context.active_object
        return context.mode == 'EDIT_MESH' and ob is not None and ob.type == 'MESH'

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        col.scale_y = 1.5
        col.operator("mesh.auto_bridge", text="Auto Bridge", icon_value=_icon())
        col = layout.column(align=True)
        col.label(text="Select two opposite boundary loops.", icon='INFO')
        col.label(text="Settings: press F9 after running.")


def _menu_func(self, context):
    self.layout.operator("mesh.auto_bridge", text="Auto Bridge", icon_value=_icon())


_classes = (MESH_OT_auto_bridge, VIEW3D_PT_auto_bridge)
_keymaps = []


def register():
    for c in _classes:
        bpy.utils.register_class(c)

    _icon()  # load the preview collection up front

    # Add to the Edge and Context menus
    bpy.types.VIEW3D_MT_edit_mesh_edges.prepend(_menu_func)
    bpy.types.VIEW3D_MT_edit_mesh_context_menu.prepend(_menu_func)

    # Ctrl+Shift+B shortcut in the Mesh (Edit Mode) keymap
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        km = kc.keymaps.new(name="Mesh", space_type='EMPTY', region_type='WINDOW')
        kmi = km.keymap_items.new("mesh.auto_bridge", 'B', 'PRESS', ctrl=True, shift=True)
        _keymaps.append((km, kmi))


def unregister():
    for km, kmi in _keymaps:
        km.keymap_items.remove(kmi)
    _keymaps.clear()

    bpy.types.VIEW3D_MT_edit_mesh_edges.remove(_menu_func)
    bpy.types.VIEW3D_MT_edit_mesh_context_menu.remove(_menu_func)

    for c in reversed(_classes):
        bpy.utils.unregister_class(c)

    global _preview
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None


if __name__ == "__main__":
    register()
