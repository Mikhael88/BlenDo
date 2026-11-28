bl_info = {
    "name": "MODO Workflow Suite (Action Centers, Pie & Interactive Primitives)",
    "author": "Michele Faccoli",
    "version": (1, 0, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Shift+S (Pie Menu) | View3D > Sidebar (N) > MODO",
    "description": "MODO-style decoupled Action Centers (Center/Axis), dynamic snap cursor, "
                   "perpendicular Selection axes and interactive primitives with 3D locators.",
    "category": "3D View",
}

import bpy
import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed
import bmesh
import blf
import gpu
import math
import os
from gpu_extras.batch import batch_for_shader
from mathutils import Vector, Matrix, Quaternion, Euler
from mathutils.bvhtree import BVHTree
from mathutils.geometry import intersect_line_line
from bpy_extras.view3d_utils import (
    location_3d_to_region_2d,
    region_2d_to_origin_3d,
    region_2d_to_vector_3d,
    region_2d_to_location_3d,
)


# ---------------------------------------------------------------------------
# Constants & Global State
# ---------------------------------------------------------------------------

ORIENTATION_SELECTION = "MODO Selection"
ORIENTATION_ELEMENT = "MODO Element"

_HANDLER_LOCK = False
_LAST_SELECTION_SIG = None
_LAST_ACTIVE_OBJ_SIG = None
_ACTIVE_PRIMITIVE_MODAL = False
_AUTO_LAST_SEL_KEYS = None
_AUTO_CURSOR_STATE = 'FREE'  # 'SELECTION_CENTER' | 'ATTACHED' | 'FREE'
_AUTO_LAST_CURSOR_LOC = None

# ---------------------------------------------------------------------------
# Custom Icon
# ---------------------------------------------------------------------------

_preview = None


def _icon():
    global _preview
    if _preview is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        _preview = bpy.utils.previews.new()
        _preview.load("main", path, 'IMAGE')
    return _preview["main"].icon_id


# ---------------------------------------------------------------------------
# Addon Preferences
# ---------------------------------------------------------------------------

class ModoWorkflowAddonPreferences(bpy.types.AddonPreferences):
    bl_idname = __name__

    enable_pie_shift_s: bpy.props.BoolProperty(
        name="Replace Shift+S with MODO Action Center Pie Menu",
        default=True,
        update=lambda self, ctx: _refresh_keymaps(),
    )
    enable_shift_rmb_cursor_attach: bpy.props.BoolProperty(
        name="Replace Shift+Right Mouse with Pick & Attach Cursor (Drag)",
        default=True,
        update=lambda self, ctx: _refresh_keymaps(),
    )
    enable_auto_selection_axis: bpy.props.BoolProperty(
        name="Auto-update 'MODO Selection' axis on selection change",
        default=True,
    )
    enable_dynamic_cursor_attachment: bpy.props.BoolProperty(
        name="Dynamic 3D Cursor attachment to object/element",
        default=True,
    )
    enable_primitives_menu: bpy.props.BoolProperty(
        name="Show MODO Primitives in Shift+A > Mesh menu",
        default=True,
    )

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        col.prop(self, "enable_pie_shift_s")
        col.prop(self, "enable_shift_rmb_cursor_attach")
        col.prop(self, "enable_auto_selection_axis")
        col.prop(self, "enable_dynamic_cursor_attachment")
        col.prop(self, "enable_primitives_menu")


def get_prefs(context=None):
    ctx = context or bpy.context
    addons = getattr(ctx, "preferences", None)
    if addons and __name__ in addons.addons:
        return addons.addons[__name__].preferences
    return None


# ---------------------------------------------------------------------------
# Scene Properties
# ---------------------------------------------------------------------------

class ModoWorkflowSettings(bpy.types.PropertyGroup):
    active_preset: bpy.props.EnumProperty(
        name="Action Center Preset",
        items=[
            ('AUTOMATIC', "Automatic", "Cursor-based center with World axes"),
            ('SELECTION', "Selection", "Center on selection with MODO Selection axes (perpendicular)"),
            ('ELEMENT', "Element", "Center and axes attached to the picked element"),
            ('LOCAL', "Local", "Individual origins with local axes"),
            ('ORIGIN', "Origin", "World origin (0,0,0) with World axes"),
            ('SCREEN', "Screen", "Center on selection/cursor with View axes"),
            ('PIVOT', "Pivot", "Active element / object pivot with local axes"),
            ('CUSTOM', "Custom (Decoupled)", "Center and Axis set independently"),
        ],
        default='AUTOMATIC',
    )

    center_mode: bpy.props.EnumProperty(
        name="Center (Position/Pivot)",
        items=[
            ('AUTO', "Auto (Cursor)", "Use the 3D Cursor as Action Center"),
            ('SELECTION', "Selection", "Use the selection center (bounding box)"),
            ('ELEMENT', "Element", "Use the element attached to the 3D Cursor"),
            ('ORIGIN', "Origin (0,0,0)", "Place at the world origin (0,0,0)"),
            ('LOCAL', "Local", "Use individual origins (Individual Origins)"),
            ('PIVOT', "Pivot", "Use the pivot / active element (Active Element)"),
        ],
        default='AUTO',
    )

    axis_mode: bpy.props.EnumProperty(
        name="Axis (Orientation)",
        items=[
            ('SELECTION', "Selection (MODO)", "MODO axes computed from the selection (perpendicular on skewed edges)"),
            ('ELEMENT', "Element", "Axes aligned to the attached element"),
            ('LOCAL', "Local", "Object local axes"),
            ('WORLD', "World", "Global world axes"),
            ('SCREEN', "Screen", "Axes aligned to the current view"),
            ('CURSOR', "Cursor", "3D Cursor axes"),
        ],
        default='WORLD',
    )

    auto_update_selection_axis: bpy.props.BoolProperty(
        name="Auto-Update Selection Axis",
        description="Recompute the 'MODO Selection' orientation automatically when the selection changes in Edit Mode",
        default=True,
    )

    # Dynamic Cursor Attachment State
    cursor_attached: bpy.props.BoolProperty(
        name="Cursor Attached",
        description="The 3D Cursor follows the position and rotation of the attached object or element",
        default=False,
    )
    attached_obj_name: bpy.props.StringProperty(
        name="Attached Object",
        default="",
    )
    attached_elem_type: bpy.props.EnumProperty(
        name="Element Type",
        items=[
            ('NONE', "None", ""),
            ('OBJECT', "Object", ""),
            ('VERT', "Vertex", ""),
            ('EDGE', "Edge", ""),
            ('FACE', "Face", ""),
        ],
        default='NONE',
    )
    attached_elem_index: bpy.props.IntProperty(
        name="Element Index",
        default=-1,
    )
    attached_local_location: bpy.props.FloatVectorProperty(
        name="Local Offset",
        size=3,
        default=(0.0, 0.0, 0.0),
    )
    attached_local_quat: bpy.props.FloatVectorProperty(
        name="Local Rotation (Quat)",
        size=4,
        default=(1.0, 0.0, 0.0, 0.0),
    )
    last_target_matrix_flat: bpy.props.FloatVectorProperty(
        name="Last Target Matrix",
        size=16,
        default=(
            1.0, 0.0, 0.0, 0.0,
            0.0, 1.0, 0.0, 0.0,
            0.0, 0.0, 1.0, 0.0,
            0.0, 0.0, 0.0, 1.0,
        ),
    )
    last_cursor_loc: bpy.props.FloatVectorProperty(size=3, default=(0.0, 0.0, 0.0))
    last_cursor_quat: bpy.props.FloatVectorProperty(size=4, default=(1.0, 0.0, 0.0, 0.0))

    # Interactive Primitive Defaults
    prim_seg_x: bpy.props.IntProperty(name="Seg X", default=1, min=1, max=64)
    prim_seg_y: bpy.props.IntProperty(name="Seg Y", default=1, min=1, max=64)
    prim_seg_z: bpy.props.IntProperty(name="Seg Z", default=1, min=1, max=64)
    prim_cyl_vertices: bpy.props.IntProperty(name="Cylinder Sides", default=24, min=3, max=128)
    prim_sphere_segments: bpy.props.IntProperty(name="Sphere Segments", default=24, min=3, max=128)
    prim_sphere_rings: bpy.props.IntProperty(name="Sphere Rings", default=16, min=3, max=128)
    prim_spawn_at_cursor: bpy.props.BoolProperty(
        name="Spawn at Cursor Immediately",
        description="When enabled, creates the primitive at the Cursor with locators right away; "
                    "when disabled you can sketch it with a mouse drag in the viewport",
        default=True,
    )


# ---------------------------------------------------------------------------
# Linear Algebra & Orthonormal Frame Helpers
# ---------------------------------------------------------------------------

def _flatten_mat4(mat):
    return [mat[r][c] for r in range(4) for c in range(4)]


def _unflatten_mat4(seq):
    return Matrix((
        (seq[0], seq[1], seq[2], seq[3]),
        (seq[4], seq[5], seq[6], seq[7]),
        (seq[8], seq[9], seq[10], seq[11]),
        (seq[12], seq[13], seq[14], seq[15]),
    ))


def _mat4_approx_equal(a, b, tol=1e-5):
    for r in range(4):
        for c in range(4):
            if abs(a[r][c] - b[r][c]) > tol:
                return False
    return True


def _vec_approx_equal(a, b, tol=1e-5):
    return (Vector(a) - Vector(b)).length <= tol


def _quat_approx_equal(a, b, tol=1e-5):
    qa = Quaternion(a).normalized()
    qb = Quaternion(b).normalized()
    return abs(qa.dot(qb)) >= (1.0 - tol)


def build_orthonormal_frame_from_y_and_n(y_dir, n_hint):
    """Costruisce una matrice 3x3 ortonormale destrorsa (colonne X, Y, Z)
    con Y allineato a y_dir e Z orthogonalizzato rispetto a Y usando n_hint.
    Garantisce che X e Z siano rigorosamente perpendicolari a Y (edge storto)."""
    y_axis = y_dir.copy()
    if y_axis.length < 1e-8:
        y_axis = Vector((0.0, 1.0, 0.0))
    else:
        y_axis.normalize()

    z_raw = n_hint - y_axis * n_hint.dot(y_axis)
    if z_raw.length < 1e-6:
        up = Vector((0.0, 0.0, 1.0)) if abs(y_axis.z) < 0.9 else Vector((1.0, 0.0, 0.0))
        z_raw = up - y_axis * up.dot(y_axis)
    z_axis = z_raw.normalized()

    x_axis = y_axis.cross(z_axis)
    if x_axis.length < 1e-8:
        up = Vector((1.0, 0.0, 0.0)) if abs(y_axis.x) < 0.9 else Vector((0.0, 0.0, 1.0))
        x_axis = y_axis.cross(up)
    x_axis.normalize()
    z_axis = x_axis.cross(y_axis).normalized()

    mat = Matrix((x_axis, y_axis, z_axis)).transposed()
    return mat


def build_orthonormal_frame_from_z_and_tangent(z_dir, t_hint):
    """Costruisce una matrice 3x3 ortonormale destrorsa (colonne X, Y, Z)
    con Z allineato alla normale z_dir e Y lungo t_hint proiettato sul piano tangente."""
    z_axis = z_dir.copy()
    if z_axis.length < 1e-8:
        z_axis = Vector((0.0, 0.0, 1.0))
    else:
        z_axis.normalize()

    y_raw = t_hint - z_axis * t_hint.dot(z_axis)
    if y_raw.length < 1e-6:
        ref = Vector((0.0, 1.0, 0.0)) if abs(z_axis.y) < 0.9 else Vector((1.0, 0.0, 0.0))
        y_raw = ref - z_axis * ref.dot(z_axis)
    y_axis = y_raw.normalized()

    x_axis = y_axis.cross(z_axis).normalized()
    y_axis = z_axis.cross(x_axis).normalized()

    mat = Matrix((x_axis, y_axis, z_axis)).transposed()
    return mat


def _world_normal_matrix(obj_matrix_world):
    m3 = obj_matrix_world.to_3x3()
    try:
        return m3.inverted().transposed()
    except ValueError:
        return Matrix.Identity(3)


def _edge_frame_bm(edge, M, M_norm):
    p1 = M @ edge.verts[0].co
    p2 = M @ edge.verts[1].co
    center = (p1 + p2) * 0.5
    y_dir = p2 - p1

    n_sum = Vector((0.0, 0.0, 0.0))
    for f in edge.link_faces:
        fn = M_norm @ f.normal
        if fn.length > 1e-8:
            n_sum += fn.normalized()
    if n_sum.length < 1e-6:
        for v in edge.verts:
            vn = M_norm @ v.normal
            if vn.length > 1e-8:
                n_sum += vn.normalized()

    rot_mat = build_orthonormal_frame_from_y_and_n(y_dir, n_sum)
    return center, rot_mat


def _face_frame_bm(face, M, M_norm):
    center = M @ face.calc_center_median()
    z_dir = M_norm @ face.normal

    longest_vec = Vector((0.0, 1.0, 0.0))
    max_len = -1.0
    for e in face.edges:
        ev = (M @ e.verts[1].co) - (M @ e.verts[0].co)
        el = ev.length
        if el > max_len:
            max_len = el
            longest_vec = ev

    rot_mat = build_orthonormal_frame_from_z_and_tangent(z_dir, longest_vec)
    return center, rot_mat


def _vert_frame_bm(vert, M, M_norm):
    center = M @ vert.co
    z_dir = M_norm @ vert.normal

    t_hint = Vector((0.0, 1.0, 0.0))
    for e in vert.link_edges:
        other = e.other_vert(vert)
        ev = (M @ other.co) - center
        if ev.length > 1e-8:
            t_hint = ev
            break

    rot_mat = build_orthonormal_frame_from_z_and_tangent(z_dir, t_hint)
    return center, rot_mat


def compute_modo_selection_frame(context):
    """Calcola (center_world, rot_matrix_3x3_world) in stile MODO Selection.
    In Edit Mode su un edge 'storto', Y segue l'edge e X/Z sono rigorosamente perpendicolari ad esso."""
    obj = getattr(context, "active_object", None)
    if obj is None:
        return None

    if context.mode == 'EDIT_MESH' and obj.type == 'MESH':
        bm = bmesh.from_edit_mesh(obj.data)
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()

        M = obj.matrix_world
        M_norm = _world_normal_matrix(M)

        sel_verts = [v for v in bm.verts if v.select]
        sel_edges = [e for e in bm.edges if e.select]
        sel_faces = [f for f in bm.faces if f.select]

        if not sel_verts and not sel_edges and not sel_faces:
            return None

        active_elem = bm.select_history.active if bm.select_history else None
        sel_mode = context.tool_settings.mesh_select_mode  # (vert, edge, face)

        # Bounding box center in world space di tutti i vertici selezionati
        bbox_min = None
        bbox_max = None
        for v in sel_verts:
            pw = M @ v.co
            if bbox_min is None:
                bbox_min = pw.copy()
                bbox_max = pw.copy()
            else:
                if pw.x < bbox_min.x: bbox_min.x = pw.x
                if pw.y < bbox_min.y: bbox_min.y = pw.y
                if pw.z < bbox_min.z: bbox_min.z = pw.z
                if pw.x > bbox_max.x: bbox_max.x = pw.x
                if pw.y > bbox_max.y: bbox_max.y = pw.y
                if pw.z > bbox_max.z: bbox_max.z = pw.z
        bbox_center = (bbox_min + bbox_max) * 0.5 if bbox_min is not None else Vector((0.0, 0.0, 0.0))

        # Case 1: Single Edge (or Edge mode active edge)
        if len(sel_edges) == 1 and len(sel_faces) == 0:
            return _edge_frame_bm(sel_edges[0], M, M_norm)

        # Case 2: Multiple Edges selected (without full face selection)
        if len(sel_edges) > 1 and len(sel_faces) == 0:
            center = bbox_center
            ref_edge = active_elem if isinstance(active_elem, bmesh.types.BMEdge) and active_elem.select else sel_edges[0]
            ref_dir = ((M @ ref_edge.verts[1].co) - (M @ ref_edge.verts[0].co))
            if ref_dir.length > 1e-8:
                ref_dir.normalize()
            else:
                ref_dir = Vector((0.0, 1.0, 0.0))

            if isinstance(active_elem, bmesh.types.BMEdge) and active_elem.select:
                y_dir = ref_dir
            else:
                y_sum = Vector((0.0, 0.0, 0.0))
                for e in sel_edges:
                    ev = (M @ e.verts[1].co) - (M @ e.verts[0].co)
                    if ev.dot(ref_dir) < 0.0:
                        ev = -ev
                    y_sum += ev
                y_dir = y_sum if y_sum.length > 1e-8 else ref_dir

            n_sum = Vector((0.0, 0.0, 0.0))
            seen_faces = set()
            for e in sel_edges:
                for f in e.link_faces:
                    if f.index not in seen_faces:
                        seen_faces.add(f.index)
                        fn = M_norm @ f.normal
                        if fn.length > 1e-8:
                            n_sum += fn.normalized()
            if n_sum.length < 1e-6:
                for v in sel_verts:
                    vn = M_norm @ v.normal
                    if vn.length > 1e-8:
                        n_sum += vn.normalized()

            return center, build_orthonormal_frame_from_y_and_n(y_dir, n_sum)

        # Case 3: Face(s) selected
        if len(sel_faces) >= 1:
            center = bbox_center
            n_sum = Vector((0.0, 0.0, 0.0))
            for f in sel_faces:
                fn = M_norm @ f.normal
                if fn.length > 1e-8:
                    n_sum += fn.normalized() * max(f.calc_area(), 1e-6)
            ref_face = active_elem if isinstance(active_elem, bmesh.types.BMFace) and active_elem.select else sel_faces[0]
            longest_vec = Vector((0.0, 1.0, 0.0))
            max_len = -1.0
            for e in ref_face.edges:
                ev = (M @ e.verts[1].co) - (M @ e.verts[0].co)
                if ev.length > max_len:
                    max_len = ev.length
                    longest_vec = ev
            return center, build_orthonormal_frame_from_z_and_tangent(n_sum, longest_vec)

        # Case 4: Vertex selection (1, 2, or 3+ vertices)
        if len(sel_verts) == 1:
            return _vert_frame_bm(sel_verts[0], M, M_norm)

        if len(sel_verts) == 2:
            v1, v2 = sel_verts[0], sel_verts[1]
            p1, p2 = M @ v1.co, M @ v2.co
            center = (p1 + p2) * 0.5
            y_dir = p2 - p1
            n_sum = (M_norm @ v1.normal).normalized() + (M_norm @ v2.normal).normalized()
            return center, build_orthonormal_frame_from_y_and_n(y_dir, n_sum)

        if len(sel_verts) >= 3:
            center = bbox_center
            n_sum = sum(((M_norm @ v.normal).normalized() for v in sel_verts if (M_norm @ v.normal).length > 1e-8), Vector())
            t_hint = (M @ sel_verts[1].co) - (M @ sel_verts[0].co)
            return center, build_orthonormal_frame_from_z_and_tangent(n_sum, t_hint)

        # Fallback if somehow mode flags missed
        if sel_mode[1] and sel_edges:
            return _edge_frame_bm(sel_edges[0], M, M_norm)
        return None

    # Object Mode
    loc = compute_selection_bbox_center(context) or obj.matrix_world.to_translation()
    rot_mat = obj.matrix_world.to_3x3().normalized()
    return loc, rot_mat


def compute_element_frame_from_mesh(obj, elem_type, elem_index):
    """Calcola il frame mondo (center_world, rot_matrix_3x3_world) di un elemento specifico
    (OBJECT, VERT, EDGE, FACE) di `obj`, funzionando sia in Object Mode che in Edit Mode."""
    if obj is None:
        return None

    M = obj.matrix_world
    if elem_type == 'OBJECT' or obj.type != 'MESH':
        return M.to_translation(), M.to_3x3().normalized()

    M_norm = _world_normal_matrix(M)
    mesh = obj.data

    if obj.mode == 'EDIT':
        bm = bmesh.from_edit_mesh(mesh)
        if elem_type == 'VERT':
            bm.verts.ensure_lookup_table()
            if 0 <= elem_index < len(bm.verts):
                return _vert_frame_bm(bm.verts[elem_index], M, M_norm)
        elif elem_type == 'EDGE':
            bm.edges.ensure_lookup_table()
            if 0 <= elem_index < len(bm.edges):
                return _edge_frame_bm(bm.edges[elem_index], M, M_norm)
        elif elem_type == 'FACE':
            bm.faces.ensure_lookup_table()
            if 0 <= elem_index < len(bm.faces):
                return _face_frame_bm(bm.faces[elem_index], M, M_norm)
        return None

    # Object Mode Mesh data
    if elem_type == 'VERT':
        if 0 <= elem_index < len(mesh.vertices):
            v = mesh.vertices[elem_index]
            center = M @ v.co
            z_dir = M_norm @ v.normal
            t_hint = Vector((0.0, 1.0, 0.0))
            for e in mesh.edges:
                if e.vertices[0] == elem_index or e.vertices[1] == elem_index:
                    other_idx = e.vertices[1] if e.vertices[0] == elem_index else e.vertices[0]
                    ev = (M @ mesh.vertices[other_idx].co) - center
                    if ev.length > 1e-8:
                        t_hint = ev
                        break
            return center, build_orthonormal_frame_from_z_and_tangent(z_dir, t_hint)

    elif elem_type == 'EDGE':
        if 0 <= elem_index < len(mesh.edges):
            e = mesh.edges[elem_index]
            v1 = mesh.vertices[e.vertices[0]]
            v2 = mesh.vertices[e.vertices[1]]
            p1 = M @ v1.co
            p2 = M @ v2.co
            center = (p1 + p2) * 0.5
            y_dir = p2 - p1

            n_sum = Vector((0.0, 0.0, 0.0))
            vset = {e.vertices[0], e.vertices[1]}
            for poly in mesh.polygons:
                if vset.issubset(poly.vertices):
                    fn = M_norm @ poly.normal
                    if fn.length > 1e-8:
                        n_sum += fn.normalized()
            if n_sum.length < 1e-6:
                n_sum = (M_norm @ v1.normal).normalized() + (M_norm @ v2.normal).normalized()
            return center, build_orthonormal_frame_from_y_and_n(y_dir, n_sum)

    elif elem_type == 'FACE':
        if 0 <= elem_index < len(mesh.polygons):
            poly = mesh.polygons[elem_index]
            center = M @ poly.center
            z_dir = M_norm @ poly.normal
            longest_vec = Vector((0.0, 1.0, 0.0))
            max_len = -1.0
            verts = poly.vertices
            n_v = len(verts)
            for i in range(n_v):
                pa = M @ mesh.vertices[verts[i]].co
                pb = M @ mesh.vertices[verts[(i + 1) % n_v]].co
                ev = pb - pa
                if ev.length > max_len:
                    max_len = ev.length
                    longest_vec = ev
            return center, build_orthonormal_frame_from_z_and_tangent(z_dir, longest_vec)

    return None


# ---------------------------------------------------------------------------
# Custom Transform Orientation & Action Center Sync
# ---------------------------------------------------------------------------

def _find_view3d_override(context):
    if getattr(context, "area", None) and context.area.type == 'VIEW_3D':
        region = next((r for r in context.area.regions if r.type == 'WINDOW'), None)
        if region:
            return {"area": context.area, "region": region}
    wm = getattr(context, "window_manager", None) or bpy.context.window_manager
    if wm:
        for win in wm.windows:
            screen = win.screen
            if not screen:
                continue
            for area in screen.areas:
                if area.type == 'VIEW_3D':
                    region = next((r for r in area.regions if r.type == 'WINDOW'), None)
                    if region:
                        return {"window": win, "screen": screen, "area": area, "region": region}
    return None


def _ensure_custom_orientation_exists(context, name):
    scene = context.scene
    slot = scene.transform_orientation_slots[0]
    prev_type = slot.type

    # Try selecting it first to see if it already exists in scene
    try:
        slot.type = name
        if slot.custom_orientation is not None and slot.custom_orientation.name == name:
            return slot.custom_orientation
    except TypeError:
        pass

    # Create via transform operator (needs active object or View3D context)
    override = _find_view3d_override(context)
    created = False
    try:
        if override:
            with context.temp_override(**override):
                bpy.ops.transform.create_orientation(name=name, use=True, overwrite=True)
        else:
            bpy.ops.transform.create_orientation(name=name, use=True, overwrite=True)
        created = True
    except Exception:
        created = False

    if created:
        try:
            slot.type = name
            co = slot.custom_orientation
            if co is not None:
                return co
        except Exception:
            pass

    # Restore if failed
    try:
        slot.type = prev_type
    except Exception:
        pass
    return None


def apply_custom_orientation(context, name, rot_matrix_3x3, activate=True):
    """Imposta la matrice 3x3 su una TransformOrientation custom senza inquinare lo stack Undo."""
    scene = context.scene
    slot = scene.transform_orientation_slots[0]
    prev_type = slot.type

    co = None
    try:
        slot.type = name
        co = slot.custom_orientation
    except TypeError:
        co = None

    if co is None or co.name != name:
        co = _ensure_custom_orientation_exists(context, name)

    if co is not None:
        co.matrix = rot_matrix_3x3.copy()
        if not activate:
            try:
                slot.type = prev_type
            except Exception:
                pass
        return True
    return False


def sync_blender_center_and_axis(context, center_mode=None, axis_mode=None):
    """Sincronizza i parametri nativi di Blender (Pivot Point + Transform Orientation)
    con le impostazioni disaccoppiate di MODO Workflow Suite."""
    scene = context.scene
    settings = scene.modo_workflow
    c_mode = center_mode or settings.center_mode
    a_mode = axis_mode or settings.axis_mode

    # 1. Center Mode -> Blender Transform Pivot Point
    ts = context.tool_settings
    if c_mode == 'AUTO':
        ts.transform_pivot_point = 'CURSOR'
    elif c_mode == 'SELECTION':
        ts.transform_pivot_point = 'BOUNDING_BOX_CENTER'
    elif c_mode == 'ELEMENT':
        ts.transform_pivot_point = 'CURSOR'
    elif c_mode == 'ORIGIN':
        settings.cursor_attached = False
        scene.cursor.location = Vector((0.0, 0.0, 0.0))
        scene.cursor.rotation_euler = Euler((0.0, 0.0, 0.0), 'XYZ')
        ts.transform_pivot_point = 'CURSOR'
    elif c_mode == 'LOCAL':
        ts.transform_pivot_point = 'INDIVIDUAL_ORIGINS'
    elif c_mode == 'PIVOT':
        ts.transform_pivot_point = 'ACTIVE_ELEMENT'

    # 2. Axis Mode -> Blender Transform Orientation
    slot = scene.transform_orientation_slots[0]
    if a_mode == 'SELECTION':
        frame = compute_modo_selection_frame(context)
        if frame:
            _, rot_mat = frame
            apply_custom_orientation(context, ORIENTATION_SELECTION, rot_mat, activate=True)
        else:
            apply_custom_orientation(context, ORIENTATION_SELECTION, Matrix.Identity(3), activate=True)
    elif a_mode == 'ELEMENT':
        if settings.cursor_attached and settings.attached_obj_name in bpy.data.objects:
            obj = bpy.data.objects[settings.attached_obj_name]
            frame = compute_element_frame_from_mesh(obj, settings.attached_elem_type, settings.attached_elem_index)
            if frame:
                _, rot_mat = frame
                apply_custom_orientation(context, ORIENTATION_ELEMENT, rot_mat, activate=True)
            else:
                slot.type = 'CURSOR'
        else:
            rot_mat = scene.cursor.rotation_euler.to_matrix()
            apply_custom_orientation(context, ORIENTATION_ELEMENT, rot_mat, activate=True)
    elif a_mode == 'LOCAL':
        slot.type = 'LOCAL'
    elif a_mode == 'WORLD':
        slot.type = 'GLOBAL'
    elif a_mode == 'SCREEN':
        slot.type = 'VIEW'
    elif a_mode == 'CURSOR':
        slot.type = 'CURSOR'


def attach_cursor_to_target(context, obj, elem_type, elem_index, world_pos, world_rot_mat3):
    """Posiziona il 3D Cursor e lo aggancia dinamicamente all'oggetto/elemento target."""
    scene = context.scene
    settings = scene.modo_workflow

    world_quat = world_rot_mat3.to_quaternion().normalized()
    scene.cursor.location = world_pos.copy()
    prev_mode = scene.cursor.rotation_mode
    scene.cursor.rotation_mode = 'XYZ'
    scene.cursor.rotation_euler = world_quat.to_euler('XYZ')
    if prev_mode not in {'XYZ', 'QUATERNION', 'AXIS_ANGLE'}:
        scene.cursor.rotation_mode = prev_mode

    frame = compute_element_frame_from_mesh(obj, elem_type, elem_index)
    if frame:
        t_pos, t_rot3 = frame
    else:
        t_pos = obj.matrix_world.to_translation()
        t_rot3 = obj.matrix_world.to_3x3().normalized()

    target_mat = Matrix.Translation(t_pos) @ t_rot3.to_4x4()
    cursor_mat = Matrix.Translation(world_pos) @ world_quat.to_matrix().to_4x4()
    local_mat = target_mat.inverted() @ cursor_mat

    settings.cursor_attached = True
    settings.attached_obj_name = obj.name
    settings.attached_elem_type = elem_type
    settings.attached_elem_index = int(elem_index)
    settings.attached_local_location = local_mat.to_translation()
    settings.attached_local_quat = local_mat.to_quaternion().normalized()
    settings.last_target_matrix_flat = _flatten_mat4(target_mat)
    settings.last_cursor_loc = scene.cursor.location.copy()
    settings.last_cursor_quat = scene.cursor.rotation_euler.to_quaternion().normalized()


def unpin_cursor(context):
    settings = context.scene.modo_workflow
    settings.cursor_attached = False
    settings.attached_obj_name = ""
    settings.attached_elem_type = 'NONE'
    settings.attached_elem_index = -1


def update_attached_cursor(scene, allow_manual_offset=True):
    """Sincronizza il 3D Cursor agganciato quando l'oggetto/elemento target si sposta o ruota.
    Ritorna uno stato: 'NONE', 'TARGET_MOVED', 'CURSOR_MOVED', 'UNCHANGED'."""
    settings = getattr(scene, "modo_workflow", None)
    if not settings or not settings.cursor_attached:
        return 'NONE'

    prefs = get_prefs()
    if prefs and not prefs.enable_dynamic_cursor_attachment:
        return 'NONE'

    obj = bpy.data.objects.get(settings.attached_obj_name)
    if obj is None:
        settings.cursor_attached = False
        return 'NONE'

    frame = compute_element_frame_from_mesh(obj, settings.attached_elem_type, settings.attached_elem_index)
    if frame is None:
        # Fallback to object matrix if element index became invalid
        t_pos = obj.matrix_world.to_translation()
        t_rot3 = obj.matrix_world.to_3x3().normalized()
    else:
        t_pos, t_rot3 = frame

    target_mat = Matrix.Translation(t_pos) @ t_rot3.to_4x4()
    prev_target_mat = _unflatten_mat4(settings.last_target_matrix_flat)

    cur_loc = scene.cursor.location.copy()
    cur_quat = scene.cursor.rotation_euler.to_quaternion().normalized()

    target_changed = not _mat4_approx_equal(target_mat, prev_target_mat, tol=1e-5)
    cursor_changed = (
        not _vec_approx_equal(cur_loc, settings.last_cursor_loc, tol=1e-5)
        or not _quat_approx_equal(cur_quat, settings.last_cursor_quat, tol=1e-5)
    )

    if target_changed:
        local_mat = Matrix.Translation(Vector(settings.attached_local_location)) @ Quaternion(settings.attached_local_quat).to_matrix().to_4x4()
        new_cursor_mat = target_mat @ local_mat
        new_pos = new_cursor_mat.to_translation()
        new_quat = new_cursor_mat.to_quaternion().normalized()

        scene.cursor.location = new_pos
        if settings.axis_mode != 'WORLD':
            scene.cursor.rotation_euler = new_quat.to_euler('XYZ')
        settings.last_target_matrix_flat = _flatten_mat4(target_mat)
        settings.last_cursor_loc = scene.cursor.location.copy()
        settings.last_cursor_quat = scene.cursor.rotation_euler.to_quaternion().normalized()

        if settings.axis_mode == 'ELEMENT':
            slot = scene.transform_orientation_slots[0]
            if slot.custom_orientation and slot.custom_orientation.name == ORIENTATION_ELEMENT:
                slot.custom_orientation.matrix = new_quat.to_matrix()
        return 'TARGET_MOVED'

    elif cursor_changed:
        if allow_manual_offset:
            # L'utente ha spostato manualmente il Cursor mantenendo il vincolo sull'oggetto
            cursor_mat = Matrix.Translation(cur_loc) @ cur_quat.to_matrix().to_4x4()
            local_mat = target_mat.inverted() @ cursor_mat
            settings.attached_local_location = local_mat.to_translation()
            settings.attached_local_quat = local_mat.to_quaternion().normalized()
            settings.last_cursor_loc = cur_loc
            settings.last_cursor_quat = cur_quat
        return 'CURSOR_MOVED'

    return 'UNCHANGED'


_GEOM_BBOX_TYPES = {
    'MESH', 'CURVE', 'SURFACE', 'FONT', 'META',
    'LATTICE', 'GPENCIL', 'GREASEPENCIL', 'VOLUME', 'POINTCLOUD',
}


def compute_selection_bbox_center(context):
    """Calcola il centro della Bounding Box in world space della selezione corrente:
    - Edit Mode: bounding box di tutti i vertici selezionati (anche su più mesh in Edit Mode).
    - Object Mode: bounding box geometrica in world space degli oggetti selezionati
      (o delle loro origini per oggetti senza geometria come Empty/Light/Camera).
    Ritorna None se non c'è nulla selezionato."""
    bbox_min = None
    bbox_max = None

    def _expand(pt):
        nonlocal bbox_min, bbox_max
        if bbox_min is None:
            bbox_min = pt.copy()
            bbox_max = pt.copy()
        else:
            if pt.x < bbox_min.x: bbox_min.x = pt.x
            if pt.y < bbox_min.y: bbox_min.y = pt.y
            if pt.z < bbox_min.z: bbox_min.z = pt.z
            if pt.x > bbox_max.x: bbox_max.x = pt.x
            if pt.y > bbox_max.y: bbox_max.y = pt.y
            if pt.z > bbox_max.z: bbox_max.z = pt.z

    if context.mode == 'EDIT_MESH':
        edit_objs = [o for o in (getattr(context, "objects_in_mode", None) or []) if o.type == 'MESH']
        if not edit_objs:
            active_obj = getattr(context, "active_object", None)
            if active_obj and active_obj.type == 'MESH':
                edit_objs = [active_obj]
        for o in edit_objs:
            bm = bmesh.from_edit_mesh(o.data)
            M = o.matrix_world
            for v in bm.verts:
                if v.select:
                    _expand(M @ v.co)
        return (bbox_min + bbox_max) * 0.5 if bbox_min is not None else None

    sel_objs = list(getattr(context, "selected_objects", []) or [])
    if not sel_objs:
        return None
    for o in sel_objs:
        M = o.matrix_world
        if o.type in _GEOM_BBOX_TYPES and getattr(o, "bound_box", None):
            for corner in o.bound_box:
                _expand(M @ Vector(corner))
        else:
            _expand(M.to_translation())
    return (bbox_min + bbox_max) * 0.5 if bbox_min is not None else None


# Alias di compatibilità
compute_selection_median_center = compute_selection_bbox_center


def _get_auto_selection_keys(context):
    """Restituisce una firma pura della selezione (senza matrici di trasformazione)
    per distinguere un cambio selezione da una trasformazione della stessa selezione."""
    if context.mode == 'EDIT_MESH':
        edit_objs = [o for o in (getattr(context, "objects_in_mode", None) or []) if o.type == 'MESH']
        if not edit_objs:
            active_obj = getattr(context, "active_object", None)
            if active_obj and active_obj.type == 'MESH':
                edit_objs = [active_obj]
        if edit_objs:
            per_obj = []
            for o in sorted(edit_objs, key=lambda x: x.name):
                bm = bmesh.from_edit_mesh(o.data)
                sel_v = tuple(v.index for v in bm.verts if v.select)
                sel_e = tuple(e.index for e in bm.edges if e.select)
                sel_f = tuple(f.index for f in bm.faces if f.select)
                per_obj.append((o.name, sel_v, sel_e, sel_f))
            return ('EDIT_MESH', tuple(per_obj))
    sel_names = tuple(sorted(o.name for o in (getattr(context, "selected_objects", []) or [])))
    return (context.mode, sel_names)


def _find_closest_geometry_to_point(context, world_pos, tol=1e-3):
    """Cerca l'elemento geometrico (VERT > EDGE > FACE > OBJECT) più vicino a `world_pos`
    entro `tol` (in unità mondo). Usato in Center=AUTO per agganciare automaticamente
    il 3D Cursor anche quando spostato con lo strumento Cursor nativo + Snap o Cursor to Selected."""
    world_pos = Vector(world_pos)
    best_hit = None
    best_dist = tol
    best_priority = 99  # 0=VERT, 1=EDGE, 2=FACE, 3=OBJECT

    def _consider(priority, dist, candidate):
        nonlocal best_hit, best_dist, best_priority
        if dist > tol:
            return
        if best_hit is None or priority < best_priority or (priority == best_priority and dist < best_dist):
            best_hit = candidate
            best_dist = dist
            best_priority = priority

    # Ordine di priorità oggetti: attivo, selezionati, poi visibili nel view_layer
    candidates = []
    seen = set()
    active_obj = getattr(context, "active_object", None)
    if active_obj:
        candidates.append(active_obj)
        seen.add(active_obj.name)
    for o in (getattr(context, "selected_objects", []) or []):
        if o.name not in seen:
            candidates.append(o)
            seen.add(o.name)
    view_layer = getattr(context, "view_layer", None)
    if view_layer:
        for o in view_layer.objects:
            if o.name not in seen and o.visible_get():
                candidates.append(o)
                seen.add(o.name)

    for obj in candidates:
        M = obj.matrix_world
        # Check object origin
        orig = M.to_translation()
        d_orig = (orig - world_pos).length
        if d_orig <= tol:
            _consider(3, d_orig, (obj, 'OBJECT', -1, orig, M.to_3x3().normalized()))

        if obj.type != 'MESH':
            continue

        try:
            M_inv = M.inverted()
        except ValueError:
            continue

        M_norm = _world_normal_matrix(M)
        local_pos = M_inv @ world_pos

        if obj.mode == 'EDIT' and context.mode == 'EDIT_MESH':
            bm = bmesh.from_edit_mesh(obj.data)
            bm.verts.index_update()
            bm.edges.index_update()
            bm.faces.index_update()
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()

            if len(bm.faces) > 0:
                bvh = BVHTree.FromBMesh(bm)
                loc_hit, _, face_idx, _ = bvh.find_nearest(local_pos)
                if loc_hit is not None and face_idx is not None and 0 <= face_idx < len(bm.faces):
                    hit_world = M @ loc_hit
                    d_face = (hit_world - world_pos).length
                    if d_face <= tol:
                        f = bm.faces[face_idx]
                        for v in f.verts:
                            pw = M @ v.co
                            dv = (pw - world_pos).length
                            if dv <= tol:
                                _, rot = _vert_frame_bm(v, M, M_norm)
                                _consider(0, dv, (obj, 'VERT', v.index, pw, rot))
                        for e in f.edges:
                            p1 = M @ e.verts[0].co
                            p2 = M @ e.verts[1].co
                            ep, _ = _closest_point_on_segment_3d(world_pos, p1, p2)
                            de = (ep - world_pos).length
                            if de <= tol:
                                _, rot = _edge_frame_bm(e, M, M_norm)
                                _consider(1, de, (obj, 'EDGE', e.index, ep, rot))
                        _, rot = _face_frame_bm(f, M, M_norm)
                        _consider(2, d_face, (obj, 'FACE', f.index, hit_world, rot))
            elif len(bm.verts) <= 5000:
                # Wire / point-cloud mesh senza facce
                for v in bm.verts:
                    pw = M @ v.co
                    dv = (pw - world_pos).length
                    if dv <= tol:
                        _, rot = _vert_frame_bm(v, M, M_norm)
                        _consider(0, dv, (obj, 'VERT', v.index, pw, rot))
                for e in bm.edges:
                    p1 = M @ e.verts[0].co
                    p2 = M @ e.verts[1].co
                    ep, _ = _closest_point_on_segment_3d(world_pos, p1, p2)
                    de = (ep - world_pos).length
                    if de <= tol:
                        _, rot = _edge_frame_bm(e, M, M_norm)
                        _consider(1, de, (obj, 'EDGE', e.index, ep, rot))
            continue

        # Object Mode Mesh (o mesh non in Edit Mode)
        mesh = obj.data
        if len(mesh.polygons) > 0:
            try:
                hit, loc_hit, _, face_idx = obj.closest_point_on_mesh(local_pos)
            except Exception:
                hit = False
            if hit and 0 <= face_idx < len(mesh.polygons):
                hit_world = M @ loc_hit
                d_face = (hit_world - world_pos).length
                if d_face <= tol:
                    poly = mesh.polygons[face_idx]
                    for vi in poly.vertices:
                        pw = M @ mesh.vertices[vi].co
                        dv = (pw - world_pos).length
                        if dv <= tol:
                            frame = compute_element_frame_from_mesh(obj, 'VERT', vi)
                            if frame:
                                _consider(0, dv, (obj, 'VERT', vi, pw, frame[1]))
                    verts_list = list(poly.vertices)
                    n_v = len(verts_list)
                    face_pairs = {
                        (min(verts_list[i], verts_list[(i + 1) % n_v]),
                         max(verts_list[i], verts_list[(i + 1) % n_v]))
                        for i in range(n_v)
                    }
                    for e in mesh.edges:
                        key = (min(e.vertices[0], e.vertices[1]), max(e.vertices[0], e.vertices[1]))
                        if key not in face_pairs:
                            continue
                        p1 = M @ mesh.vertices[e.vertices[0]].co
                        p2 = M @ mesh.vertices[e.vertices[1]].co
                        ep, _ = _closest_point_on_segment_3d(world_pos, p1, p2)
                        de = (ep - world_pos).length
                        if de <= tol:
                            frame = compute_element_frame_from_mesh(obj, 'EDGE', e.index)
                            if frame:
                                _consider(1, de, (obj, 'EDGE', e.index, ep, frame[1]))
                    frame = compute_element_frame_from_mesh(obj, 'FACE', face_idx)
                    if frame:
                        _consider(2, d_face, (obj, 'FACE', face_idx, hit_world, frame[1]))

    return best_hit


def _reset_auto_center_to_selection(context):
    """Sgancia eventuali snap e ricentra il 3D Cursor sul Bounding Box Center della selezione corrente."""
    global _AUTO_LAST_SEL_KEYS, _AUTO_CURSOR_STATE, _AUTO_LAST_CURSOR_LOC
    scene = context.scene
    _AUTO_LAST_SEL_KEYS = _get_auto_selection_keys(context)
    center = compute_selection_bbox_center(context)
    if center is not None:
        unpin_cursor(context)
        scene.cursor.location = center
        _AUTO_CURSOR_STATE = 'SELECTION_CENTER'
        _AUTO_LAST_CURSOR_LOC = center.copy()
    else:
        _AUTO_LAST_CURSOR_LOC = scene.cursor.location.copy()


def _get_edit_selection_signature(context):
    obj = getattr(context, "active_object", None)
    if not obj or obj.type != 'MESH' or context.mode != 'EDIT_MESH':
        return None
    bm = bmesh.from_edit_mesh(obj.data)
    sel_v = tuple(v.index for v in bm.verts if v.select)
    sel_e = tuple(e.index for e in bm.edges if e.select)
    sel_f = tuple(f.index for f in bm.faces if f.select)
    act = bm.select_history.active
    act_sig = (type(act).__name__, act.index) if act and act.is_valid else None
    return (obj.name, obj.matrix_world.copy(), sel_v, sel_e, sel_f, act_sig)


@bpy.app.handlers.persistent
def modo_depsgraph_handler(scene, depsgraph):
    global _HANDLER_LOCK, _LAST_SELECTION_SIG, _LAST_ACTIVE_OBJ_SIG
    global _AUTO_LAST_SEL_KEYS, _AUTO_CURSOR_STATE, _AUTO_LAST_CURSOR_LOC
    if _HANDLER_LOCK or _ACTIVE_PRIMITIVE_MODAL:
        return
    if scene is None or not hasattr(scene, "modo_workflow"):
        return

    _HANDLER_LOCK = True
    try:
        settings = scene.modo_workflow
        ctx = bpy.context

        # 1. Center=AUTO (Automatic & decoupled Auto Center)
        if settings.center_mode == 'AUTO':
            sel_keys = _get_auto_selection_keys(ctx)
            if _AUTO_LAST_SEL_KEYS is None:
                _AUTO_LAST_SEL_KEYS = sel_keys
                _AUTO_LAST_CURSOR_LOC = scene.cursor.location.copy()

            if sel_keys != _AUTO_LAST_SEL_KEYS:
                # Cambio selezione: se non vuota, sgancia e ricentra sulla nuova selezione
                _AUTO_LAST_SEL_KEYS = sel_keys
                center = compute_selection_bbox_center(ctx)
                if center is not None:
                    unpin_cursor(ctx)
                    scene.cursor.location = center
                    _AUTO_CURSOR_STATE = 'SELECTION_CENTER'
                    _AUTO_LAST_CURSOR_LOC = center.copy()
                else:
                    # Deselezione totale: il cursore resta dov'è
                    _AUTO_LAST_CURSOR_LOC = scene.cursor.location.copy()
            else:
                # Stessa selezione: gestisci inseguimento geometria o spostamento manuale cursore
                if settings.cursor_attached:
                    status = update_attached_cursor(scene, allow_manual_offset=False)
                    if status == 'TARGET_MOVED':
                        _AUTO_CURSOR_STATE = 'ATTACHED'
                        _AUTO_LAST_CURSOR_LOC = scene.cursor.location.copy()
                    elif status == 'CURSOR_MOVED':
                        # L'utente ha spostato manualmente il cursore: ri-aggancia se vicino a geometria, altrimenti sgancia
                        hit = _find_closest_geometry_to_point(ctx, scene.cursor.location)
                        if hit:
                            hit_obj, elem_type, elem_idx, hit_pos, rot_mat = hit
                            prev_euler = scene.cursor.rotation_euler.copy()
                            attach_cursor_to_target(ctx, hit_obj, elem_type, elem_idx, hit_pos, rot_mat)
                            if settings.axis_mode == 'WORLD':
                                scene.cursor.rotation_euler = prev_euler
                                settings.last_cursor_quat = prev_euler.to_quaternion().normalized()
                            _AUTO_CURSOR_STATE = 'ATTACHED'
                        else:
                            unpin_cursor(ctx)
                            _AUTO_CURSOR_STATE = 'FREE'
                        _AUTO_LAST_CURSOR_LOC = scene.cursor.location.copy()
                else:
                    cur_loc = scene.cursor.location.copy()
                    cursor_moved_manually = (
                        _AUTO_LAST_CURSOR_LOC is not None
                        and not _vec_approx_equal(cur_loc, _AUTO_LAST_CURSOR_LOC, tol=1e-5)
                    )
                    if cursor_moved_manually:
                        hit = _find_closest_geometry_to_point(ctx, cur_loc)
                        if hit:
                            hit_obj, elem_type, elem_idx, hit_pos, rot_mat = hit
                            prev_euler = scene.cursor.rotation_euler.copy()
                            attach_cursor_to_target(ctx, hit_obj, elem_type, elem_idx, hit_pos, rot_mat)
                            if settings.axis_mode == 'WORLD':
                                scene.cursor.rotation_euler = prev_euler
                                settings.last_cursor_quat = prev_euler.to_quaternion().normalized()
                            _AUTO_CURSOR_STATE = 'ATTACHED'
                        else:
                            _AUTO_CURSOR_STATE = 'FREE'
                        _AUTO_LAST_CURSOR_LOC = scene.cursor.location.copy()
                    elif _AUTO_CURSOR_STATE == 'SELECTION_CENTER':
                        center = compute_selection_bbox_center(ctx)
                        if center is not None and not _vec_approx_equal(center, cur_loc, tol=1e-5):
                            scene.cursor.location = center
                            _AUTO_LAST_CURSOR_LOC = center.copy()
        else:
            # Altri center_mode (es. ELEMENT): comportamento standard di aggancio dinamico
            update_attached_cursor(scene, allow_manual_offset=True)

        # 2. Auto MODO Selection Orientation update
        prefs = get_prefs()
        auto_sel = settings.auto_update_selection_axis and (prefs.enable_auto_selection_axis if prefs else True)

        if auto_sel and settings.axis_mode == 'SELECTION':
            if ctx.mode == 'EDIT_MESH':
                sig = _get_edit_selection_signature(ctx)
                if sig != _LAST_SELECTION_SIG:
                    _LAST_SELECTION_SIG = sig
                    frame = compute_modo_selection_frame(ctx)
                    if frame:
                        _, rot_mat = frame
                        apply_custom_orientation(ctx, ORIENTATION_SELECTION, rot_mat, activate=True)
            else:
                obj = getattr(ctx, "active_object", None)
                obj_sig = (obj.name, obj.matrix_world.copy()) if obj else None
                if obj_sig != _LAST_ACTIVE_OBJ_SIG:
                    _LAST_ACTIVE_OBJ_SIG = obj_sig
                    if obj:
                        apply_custom_orientation(
                            ctx,
                            ORIENTATION_SELECTION,
                            obj.matrix_world.to_3x3().normalized(),
                            activate=True,
                        )
    except Exception:
        pass
    finally:
        _HANDLER_LOCK = False


# ---------------------------------------------------------------------------
# GPU Drawing Helpers
# ---------------------------------------------------------------------------

def get_uniform_shader():
    for name in ('UNIFORM_COLOR', '3D_UNIFORM_COLOR', '2D_UNIFORM_COLOR'):
        try:
            return gpu.shader.from_builtin(name)
        except Exception:
            continue
    return None


def draw_lines_3d(shader, pairs, color, width=2.0):
    if not pairs:
        return
    gpu.state.line_width_set(width)
    batch = batch_for_shader(shader, 'LINES', {"pos": pairs})
    shader.uniform_float("color", color)
    batch.draw(shader)


def draw_points_3d(shader, pts, color, size=8.0):
    if not pts:
        return
    gpu.state.point_size_set(size)
    batch = batch_for_shader(shader, 'POINTS', {"pos": pts})
    shader.uniform_float("color", color)
    batch.draw(shader)


def draw_diamond_2d(shader, center_2d, radius, color, width=2.0):
    cx, cy = center_2d
    pts = [
        (cx, cy + radius), (cx + radius, cy),
        (cx + radius, cy), (cx, cy - radius),
        (cx, cy - radius), (cx - radius, cy),
        (cx - radius, cy), (cx, cy + radius),
    ]
    gpu.state.line_width_set(width)
    batch = batch_for_shader(shader, 'LINES', {"pos": pts})
    shader.uniform_float("color", color)
    batch.draw(shader)


def draw_square_2d(shader, center_2d, half_size, color, fill=False):
    cx, cy = center_2d
    s = half_size
    if fill:
        tris = [
            (cx - s, cy - s), (cx + s, cy - s), (cx + s, cy + s),
            (cx - s, cy - s), (cx + s, cy + s), (cx - s, cy + s),
        ]
        batch = batch_for_shader(shader, 'TRIS', {"pos": tris})
        shader.uniform_float("color", color)
        batch.draw(shader)
    else:
        lines = [
            (cx - s, cy - s), (cx + s, cy - s),
            (cx + s, cy - s), (cx + s, cy + s),
            (cx + s, cy + s), (cx - s, cy + s),
            (cx - s, cy + s), (cx - s, cy - s),
        ]
        gpu.state.line_width_set(2.0)
        batch = batch_for_shader(shader, 'LINES', {"pos": lines})
        shader.uniform_float("color", color)
        batch.draw(shader)


# ---------------------------------------------------------------------------
# Action Center Operators & Interactive Element Picker
# ---------------------------------------------------------------------------

class MODO_OT_set_action_center_preset(bpy.types.Operator):
    bl_idname = "modo.set_action_center_preset"
    bl_label = "Set MODO Action Center"
    bl_description = "Set an Action Center preset (Center + Axis) in MODO style"
    bl_options = {'REGISTER', 'UNDO'}

    preset: bpy.props.EnumProperty(
        name="Preset",
        items=[
            ('AUTOMATIC', "Automatic", ""),
            ('SELECTION', "Selection", ""),
            ('ELEMENT', "Element", ""),
            ('LOCAL', "Local", ""),
            ('ORIGIN', "Origin", ""),
            ('SCREEN', "Screen", ""),
            ('PIVOT', "Pivot", ""),
        ],
        default='SELECTION',
    )

    def execute(self, context):
        settings = context.scene.modo_workflow
        settings.active_preset = self.preset

        if self.preset == 'AUTOMATIC':
            settings.center_mode = 'AUTO'
            settings.axis_mode = 'WORLD'
            _reset_auto_center_to_selection(context)
            sync_blender_center_and_axis(context)

        elif self.preset == 'SELECTION':
            settings.center_mode = 'SELECTION'
            settings.axis_mode = 'SELECTION'
            frame = compute_modo_selection_frame(context)
            if frame:
                center, rot_mat = frame
                context.scene.cursor.location = center
                context.scene.cursor.rotation_euler = rot_mat.to_euler('XYZ')
            sync_blender_center_and_axis(context)

        elif self.preset == 'ELEMENT':
            settings.center_mode = 'ELEMENT'
            settings.axis_mode = 'ELEMENT'
            sync_blender_center_and_axis(context)
            if context.area and context.area.type == 'VIEW_3D':
                bpy.ops.modo.pick_action_center('INVOKE_DEFAULT', set_center=True, set_axis=True)
                return {'FINISHED'}

        elif self.preset == 'LOCAL':
            settings.center_mode = 'LOCAL'
            settings.axis_mode = 'LOCAL'
            sync_blender_center_and_axis(context)

        elif self.preset == 'ORIGIN':
            unpin_cursor(context)
            settings.center_mode = 'ORIGIN'
            settings.axis_mode = 'WORLD'
            sync_blender_center_and_axis(context)

        elif self.preset == 'SCREEN':
            settings.center_mode = 'SELECTION'
            settings.axis_mode = 'SCREEN'
            sync_blender_center_and_axis(context)

        elif self.preset == 'PIVOT':
            settings.center_mode = 'PIVOT'
            settings.axis_mode = 'LOCAL'
            sync_blender_center_and_axis(context)

        self.report({'INFO'}, f"Action Center MODO: {self.preset}")
        return {'FINISHED'}


class MODO_OT_set_center_mode(bpy.types.Operator):
    bl_idname = "modo.set_center_mode"
    bl_label = "Set Center (Position)"
    bl_description = "Decouple and set only the Action Center position/pivot"
    bl_options = {'REGISTER', 'UNDO'}

    center: bpy.props.EnumProperty(
        items=[
            ('AUTO', "Auto (Cursor)", ""),
            ('SELECTION', "Selection", ""),
            ('ELEMENT', "Element", ""),
            ('ORIGIN', "Origin", ""),
            ('LOCAL', "Local", ""),
            ('PIVOT', "Pivot", ""),
        ],
        default='AUTO',
    )

    def execute(self, context):
        settings = context.scene.modo_workflow
        settings.center_mode = self.center
        settings.active_preset = 'CUSTOM'
        if self.center == 'AUTO':
            _reset_auto_center_to_selection(context)
        sync_blender_center_and_axis(context)
        if self.center == 'ELEMENT' and not settings.cursor_attached:
            if context.area and context.area.type == 'VIEW_3D':
                bpy.ops.modo.pick_action_center('INVOKE_DEFAULT', set_center=True, set_axis=False)
                return {'FINISHED'}
        self.report({'INFO'}, f"MODO Center: {self.center}")
        return {'FINISHED'}


class MODO_OT_set_axis_mode(bpy.types.Operator):
    bl_idname = "modo.set_axis_mode"
    bl_label = "Set Axis (Orientation)"
    bl_description = "Decouple and set only the gizmo axis orientation"
    bl_options = {'REGISTER', 'UNDO'}

    axis: bpy.props.EnumProperty(
        items=[
            ('SELECTION', "Selection (MODO)", ""),
            ('ELEMENT', "Element", ""),
            ('LOCAL', "Local", ""),
            ('WORLD', "World", ""),
            ('SCREEN', "Screen", ""),
            ('CURSOR', "Cursor", ""),
        ],
        default='SELECTION',
    )

    def execute(self, context):
        settings = context.scene.modo_workflow
        settings.axis_mode = self.axis
        settings.active_preset = 'CUSTOM'
        sync_blender_center_and_axis(context)
        if self.axis == 'ELEMENT' and not settings.cursor_attached:
            if context.area and context.area.type == 'VIEW_3D':
                bpy.ops.modo.pick_action_center('INVOKE_DEFAULT', set_center=False, set_axis=True)
                return {'FINISHED'}
        self.report({'INFO'}, f"MODO Axis: {self.axis}")
        return {'FINISHED'}


class MODO_OT_snap_attach_cursor_to_selection(bpy.types.Operator):
    bl_idname = "modo.snap_attach_cursor_to_selection"
    bl_label = "Snap & Attach Cursor to Selection"
    bl_description = "Place the 3D Cursor on the selection (with perpendicular MODO axes) and attach it dynamically to the object/element"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        obj = context.active_object
        if obj is None:
            self.report({'WARNING'}, "No active object")
            return {'CANCELLED'}

        frame = compute_modo_selection_frame(context)
        if not frame:
            self.report({'WARNING'}, "Select an object or at least one vertex/edge/face")
            return {'CANCELLED'}

        center, rot_mat = frame
        elem_type = 'OBJECT'
        elem_index = -1

        if context.mode == 'EDIT_MESH' and obj.type == 'MESH':
            bm = bmesh.from_edit_mesh(obj.data)
            act = bm.select_history.active if bm.select_history else None
            if isinstance(act, bmesh.types.BMVert) and act.select:
                elem_type, elem_index = 'VERT', act.index
            elif isinstance(act, bmesh.types.BMEdge) and act.select:
                elem_type, elem_index = 'EDGE', act.index
            elif isinstance(act, bmesh.types.BMFace) and act.select:
                elem_type, elem_index = 'FACE', act.index
            else:
                sel_f = [f for f in bm.faces if f.select]
                sel_e = [e for e in bm.edges if e.select]
                sel_v = [v for v in bm.verts if v.select]
                if len(sel_f) == 1:
                    elem_type, elem_index = 'FACE', sel_f[0].index
                elif len(sel_e) == 1:
                    elem_type, elem_index = 'EDGE', sel_e[0].index
                elif len(sel_v) == 1:
                    elem_type, elem_index = 'VERT', sel_v[0].index

        attach_cursor_to_target(context, obj, elem_type, elem_index, center, rot_mat)
        settings = context.scene.modo_workflow
        settings.center_mode = 'AUTO'
        settings.axis_mode = 'ELEMENT'
        settings.active_preset = 'ELEMENT'
        sync_blender_center_and_axis(context)

        self.report({'INFO'}, f"Cursor attached to {obj.name} ({elem_type})")
        return {'FINISHED'}


class MODO_OT_unpin_cursor(bpy.types.Operator):
    bl_idname = "modo.unpin_cursor"
    bl_label = "Unpin 3D Cursor"
    bl_description = "Detach the 3D Cursor from the object/element it was attached to"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        unpin_cursor(context)
        self.report({'INFO'}, "3D Cursor unpinned")
        return {'FINISHED'}


class MODO_OT_refresh_selection_axis(bpy.types.Operator):
    bl_idname = "modo.refresh_selection_axis"
    bl_label = "Recompute Selection Axis (MODO)"
    bl_description = "Recompute the perpendicular axes from the current selection right away"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        frame = compute_modo_selection_frame(context)
        if not frame:
            self.report({'WARNING'}, "No active selection")
            return {'CANCELLED'}
        _, rot_mat = frame
        apply_custom_orientation(context, ORIENTATION_SELECTION, rot_mat, activate=True)
        context.scene.modo_workflow.axis_mode = 'SELECTION'
        self.report({'INFO'}, "'MODO Selection' orientation updated")
        return {'FINISHED'}


def _closest_point_on_segment_3d(pt, a, b):
    ab = b - a
    denom = ab.dot(ab)
    if denom < 1e-10:
        return a.copy(), 0.0
    t = max(0.0, min(1.0, (pt - a).dot(ab) / denom))
    return a + ab * t, t


def _get_view3d_window_region_and_rv3d(context):
    """Restituisce sempre la region 'WINDOW' e il suo RegionView3D, anche se invocato dal pannello UI (N-Sidebar)."""
    area = getattr(context, "area", None)
    if area and area.type == 'VIEW_3D':
        win_region = next((r for r in area.regions if r.type == 'WINDOW'), None)
        rv3d = area.spaces.active.region_3d if area.spaces.active else getattr(context, "region_data", None)
        if win_region and rv3d:
            return win_region, rv3d
    return getattr(context, "region", None), getattr(context, "region_data", None)


def _mouse_2d_in_window_region(context, event):
    """Converte le coordinate globali del mouse nella region 'WINDOW' della Vista 3D."""
    win_region, _ = _get_view3d_window_region_and_rv3d(context)
    if win_region is not None:
        return Vector((event.mouse_x - win_region.x, event.mouse_y - win_region.y))
    return Vector((event.mouse_region_x, event.mouse_region_y))


def _pick_element_under_mouse(context, mouse_2d, snap_to_center=False):
    """Trova l'elemento sotto il mouse (VERT > EDGE > FACE) e calcola
    (obj, elem_type, elem_index, world_pos, rot_mat3)."""
    region, rv3d = _get_view3d_window_region_and_rv3d(context)
    if not region or not rv3d:
        return None

    ray_origin = region_2d_to_origin_3d(region, rv3d, mouse_2d)
    ray_dir = region_2d_to_vector_3d(region, rv3d, mouse_2d)

    depsgraph = context.evaluated_depsgraph_get()
    hit, hit_loc, hit_norm, face_idx, hit_obj, _ = context.scene.ray_cast(depsgraph, ray_origin, ray_dir)
    if not hit or hit_obj is None or hit_obj.type != 'MESH':
        return None

    M = hit_obj.matrix_world
    M_norm = _world_normal_matrix(M)

    # Check if in Edit Mode on hit_obj
    if hit_obj.mode == 'EDIT' and context.mode == 'EDIT_MESH':
        bm = bmesh.from_edit_mesh(hit_obj.data)
        bm.verts.index_update()
        bm.edges.index_update()
        bm.faces.index_update()
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()

        if 0 <= face_idx < len(bm.faces):
            f = bm.faces[face_idx]
            # 1. Check Vertices of hit face (priority within 15px)
            best_v = None
            best_vd = 15.0
            for v in f.verts:
                p_w = M @ v.co
                p_2d = location_3d_to_region_2d(region, rv3d, p_w)
                if p_2d:
                    d = (p_2d - mouse_2d).length
                    if d < best_vd:
                        best_vd = d
                        best_v = v
            if best_v is not None:
                c, rot = _vert_frame_bm(best_v, M, M_norm)
                return hit_obj, 'VERT', best_v.index, c, rot

            # 2. Check Edges of hit face (priority within 15px)
            best_e = None
            best_ed = 15.0
            best_e_pt = None
            for e in f.edges:
                p1 = M @ e.verts[0].co
                p2 = M @ e.verts[1].co
                s1 = location_3d_to_region_2d(region, rv3d, p1)
                s2 = location_3d_to_region_2d(region, rv3d, p2)
                if s1 and s2:
                    s_pt, t = _closest_point_on_segment_3d(Vector((mouse_2d.x, mouse_2d.y, 0.0)), Vector((s1.x, s1.y, 0.0)), Vector((s2.x, s2.y, 0.0)))
                    d = (Vector((s_pt.x, s_pt.y)) - mouse_2d).length
                    if d < best_ed:
                        best_ed = d
                        best_e = e
                        best_e_pt = (p1 + p2) * 0.5 if snap_to_center else p1.lerp(p2, t)
            if best_e is not None:
                c, rot = _edge_frame_bm(best_e, M, M_norm)
                return hit_obj, 'EDGE', best_e.index, (c if snap_to_center else best_e_pt), rot

            # 3. Face
            c, rot = _face_frame_bm(f, M, M_norm)
            return hit_obj, 'FACE', f.index, (c if snap_to_center else hit_loc), rot

    # Object Mode (or non-active mesh)
    mesh = hit_obj.data
    if 0 <= face_idx < len(mesh.polygons):
        poly = mesh.polygons[face_idx]
        # 1. Vertices of hit face
        best_vi = None
        best_vd = 15.0
        for vi in poly.vertices:
            p_w = M @ mesh.vertices[vi].co
            p_2d = location_3d_to_region_2d(region, rv3d, p_w)
            if p_2d:
                d = (p_2d - mouse_2d).length
                if d < best_vd:
                    best_vd = d
                    best_vi = vi
        if best_vi is not None:
            frame = compute_element_frame_from_mesh(hit_obj, 'VERT', best_vi)
            if frame:
                return hit_obj, 'VERT', best_vi, frame[0], frame[1]

        # 2. Edges of hit face (build edge lookup only for face vertex pairs)
        verts_list = list(poly.vertices)
        face_pairs = {(min(verts_list[i], verts_list[(i + 1) % len(verts_list)]),
                       max(verts_list[i], verts_list[(i + 1) % len(verts_list)]))
                      for i in range(len(verts_list))}
        best_ei = None
        best_ed = 15.0
        best_e_pt = None
        for e in mesh.edges:
            key = (min(e.vertices[0], e.vertices[1]), max(e.vertices[0], e.vertices[1]))
            if key not in face_pairs:
                continue
            p1 = M @ mesh.vertices[e.vertices[0]].co
            p2 = M @ mesh.vertices[e.vertices[1]].co
            s1 = location_3d_to_region_2d(region, rv3d, p1)
            s2 = location_3d_to_region_2d(region, rv3d, p2)
            if s1 and s2:
                s_pt, t = _closest_point_on_segment_3d(Vector((mouse_2d.x, mouse_2d.y, 0.0)), Vector((s1.x, s1.y, 0.0)), Vector((s2.x, s2.y, 0.0)))
                d = (Vector((s_pt.x, s_pt.y)) - mouse_2d).length
                if d < best_ed:
                    best_ed = d
                    best_ei = e.index
                    best_e_pt = (p1 + p2) * 0.5 if snap_to_center else p1.lerp(p2, t)
        if best_ei is not None:
            frame = compute_element_frame_from_mesh(hit_obj, 'EDGE', best_ei)
            if frame:
                return hit_obj, 'EDGE', best_ei, (frame[0] if snap_to_center else best_e_pt), frame[1]

        # 3. Face
        frame = compute_element_frame_from_mesh(hit_obj, 'FACE', face_idx)
        if frame:
            return hit_obj, 'FACE', face_idx, (frame[0] if snap_to_center else hit_loc), frame[1]

    # Generic fallback
    rot = build_orthonormal_frame_from_z_and_tangent(hit_norm, Vector((0.0, 1.0, 0.0)))
    return hit_obj, 'OBJECT', -1, hit_loc, rot


def _draw_pick_3d(self, context):
    if not self.hover_result:
        return
    _, _, _, pos, rot = self.hover_result
    shader = get_uniform_shader()
    if not shader:
        return

    # Scale axes nicely based on view distance
    rv3d = context.region_data
    dist = (pos - rv3d.view_matrix.inverted().to_translation()).length if rv3d else 2.0
    axis_len = max(0.05, dist * 0.12)

    x_dir = rot.col[0].normalized() * axis_len
    y_dir = rot.col[1].normalized() * axis_len
    z_dir = rot.col[2].normalized() * axis_len

    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    draw_lines_3d(shader, [pos, pos + x_dir], (1.0, 0.25, 0.25, 1.0), 3.0)
    draw_lines_3d(shader, [pos, pos + y_dir], (0.25, 1.0, 0.35, 1.0), 3.0)
    draw_lines_3d(shader, [pos, pos + z_dir], (0.25, 0.55, 1.0, 1.0), 3.0)
    draw_points_3d(shader, [pos], (0.1, 0.95, 1.0, 1.0), 10.0)
    gpu.state.blend_set('NONE')


def _draw_pick_2d(self, context):
    shader = get_uniform_shader()
    if not shader:
        return

    font_id = 0
    blf.size(font_id, 14)
    hud_y = context.region.height - 40

    if self.hover_result:
        hit_obj, elem_type, elem_idx, pos, _ = self.hover_result
        p_2d = location_3d_to_region_2d(context.region, context.region_data, pos)
        if p_2d:
            gpu.state.blend_set('ALPHA')
            draw_diamond_2d(shader, (p_2d.x, p_2d.y), 10.0, (0.1, 0.95, 1.0, 1.0), 2.5)
            gpu.state.blend_set('NONE')

        blf.color(font_id, 0.1, 0.95, 1.0, 1.0)
        blf.position(font_id, 24, hud_y, 0)
        blf.draw(font_id, f"MODO PICK ELEMENT | Snap: {elem_type} #{elem_idx} on '{hit_obj.name}'")
    else:
        blf.color(font_id, 1.0, 0.85, 0.2, 1.0)
        blf.position(font_id, 24, hud_y, 0)
        blf.draw(font_id, "MODO PICK ELEMENT | Hover a Vertex / Edge / Face of a mesh...")

    is_drag = getattr(self, "is_drag_mode", False)
    blf.color(font_id, 1.0, 1.0, 1.0, 0.9)
    blf.position(font_id, 24, hud_y - 22, 0)
    if is_drag:
        blf.draw(font_id, "Drag (Shift+RMB) on Vertex/Edge/Face | Release: Lock & Attach Cursor | Ctrl: Element Center | Esc: Cancel")
    else:
        blf.draw(font_id, "LMB: Lock Cursor & Attach | Ctrl: Element Center | Esc / RMB: Cancel")


def _apply_pick_result(context, res, set_center=True, set_axis=True):
    """Applica il risultato del pick posizionando e agganciando dinamicamente il 3D Cursor."""
    hit_obj, elem_type, elem_idx, pos, rot_mat = res
    attach_cursor_to_target(context, hit_obj, elem_type, elem_idx, pos, rot_mat)

    settings = context.scene.modo_workflow
    if set_center:
        settings.center_mode = 'ELEMENT'
    if set_axis:
        settings.axis_mode = 'ELEMENT'
    if set_center and set_axis:
        settings.active_preset = 'ELEMENT'
    elif set_center or set_axis:
        settings.active_preset = 'CUSTOM'
    sync_blender_center_and_axis(context)
    return hit_obj, elem_type, elem_idx


class MODO_OT_pick_action_center(bpy.types.Operator):
    bl_idname = "modo.pick_action_center"
    bl_label = "Pick & Attach Action Center"
    bl_description = "Click any vertex, edge or face to place and dynamically attach the Cursor and axes"
    bl_options = {'REGISTER', 'UNDO'}

    set_center: bpy.props.BoolProperty(default=True)
    set_axis: bpy.props.BoolProperty(default=True)

    hover_result = None
    is_drag_mode = False
    _draw_handle_3d = None
    _draw_handle_2d = None

    def cleanup(self, context):
        if self._draw_handle_3d is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._draw_handle_3d, 'WINDOW')
            self._draw_handle_3d = None
        if self._draw_handle_2d is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._draw_handle_2d, 'WINDOW')
            self._draw_handle_2d = None
        if context.area:
            context.area.tag_redraw()

    def modal(self, context, event):
        if context.area:
            context.area.tag_redraw()

        if event.type in {'MOUSEMOVE', 'LEFT_CTRL', 'RIGHT_CTRL'}:
            mouse_2d = _mouse_2d_in_window_region(context, event)
            self.hover_result = _pick_element_under_mouse(context, mouse_2d, snap_to_center=event.ctrl)
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            mouse_2d = _mouse_2d_in_window_region(context, event)
            res = self.hover_result or _pick_element_under_mouse(context, mouse_2d, snap_to_center=event.ctrl)
            if res:
                hit_obj, elem_type, elem_idx = _apply_pick_result(
                    context, res, set_center=self.set_center, set_axis=self.set_axis
                )
                self.cleanup(context)
                self.report({'INFO'}, f"Cursor attached to {elem_type} #{elem_idx} of {hit_obj.name}")
                return {'FINISHED'}
            self.report({'WARNING'}, "No element under the cursor")
            return {'RUNNING_MODAL'}

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self.cleanup(context)
            return {'CANCELLED'}

        # Consente navigazione camera durante il pick
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            return {'PASS_THROUGH'}

        return {'RUNNING_MODAL'}

    def invoke(self, context, event):
        if context.area.type != 'VIEW_3D':
            self.report({'WARNING'}, "Run in the 3D Viewport")
            return {'CANCELLED'}
        self.hover_result = None
        self.is_drag_mode = False
        self._draw_handle_3d = bpy.types.SpaceView3D.draw_handler_add(
            _draw_pick_3d, (self, context), 'WINDOW', 'POST_VIEW'
        )
        self._draw_handle_2d = bpy.types.SpaceView3D.draw_handler_add(
            _draw_pick_2d, (self, context), 'WINDOW', 'POST_PIXEL'
        )
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}


class MODO_OT_cursor_drag_attach(bpy.types.Operator):
    bl_idname = "modo.cursor_drag_attach"
    bl_label = "Place & Attach Cursor (Shift+RMB Drag)"
    bl_description = "Overrides Shift+Right Mouse: drag to snap the 3D Cursor to vertices/edges/faces and release to attach it dynamically"
    bl_options = {'REGISTER', 'UNDO'}

    hover_result = None
    is_drag_mode = True
    _draw_handle_3d = None
    _draw_handle_2d = None
    _prev_cursor_loc = Vector()
    _prev_cursor_euler = Euler()
    _prev_attached = False

    def cleanup(self, context):
        if self._draw_handle_3d is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._draw_handle_3d, 'WINDOW')
            self._draw_handle_3d = None
        if self._draw_handle_2d is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._draw_handle_2d, 'WINDOW')
            self._draw_handle_2d = None
        if context.area:
            context.area.tag_redraw()

    def _update_cursor_preview(self, context, mouse_2d, snap_to_center):
        self.hover_result = _pick_element_under_mouse(context, mouse_2d, snap_to_center=snap_to_center)
        if self.hover_result:
            _, _, _, pos, rot_mat = self.hover_result
            context.scene.cursor.location = pos
            context.scene.cursor.rotation_euler = rot_mat.to_quaternion().normalized().to_euler('XYZ')
        else:
            region, rv3d = _get_view3d_window_region_and_rv3d(context)
            if region and rv3d:
                loc = region_2d_to_location_3d(region, rv3d, mouse_2d, context.scene.cursor.location)
                context.scene.cursor.location = loc

    def modal(self, context, event):
        if context.area:
            context.area.tag_redraw()

        if event.type in {'MOUSEMOVE', 'LEFT_CTRL', 'RIGHT_CTRL'}:
            mouse_2d = _mouse_2d_in_window_region(context, event)
            self._update_cursor_preview(context, mouse_2d, event.ctrl)
            return {'RUNNING_MODAL'}

        if event.type == 'RIGHTMOUSE' and event.value == 'RELEASE':
            global _AUTO_CURSOR_STATE, _AUTO_LAST_CURSOR_LOC
            mouse_2d = _mouse_2d_in_window_region(context, event)
            self._update_cursor_preview(context, mouse_2d, event.ctrl)
            if self.hover_result:
                settings = context.scene.modo_workflow
                update_axis = (settings.axis_mode == 'ELEMENT')
                hit_obj, elem_type, elem_idx = _apply_pick_result(
                    context, self.hover_result, set_center=False, set_axis=update_axis
                )
                if settings.axis_mode == 'WORLD':
                    context.scene.cursor.rotation_euler = Euler((0.0, 0.0, 0.0), 'XYZ')
                    settings.last_cursor_quat = context.scene.cursor.rotation_euler.to_quaternion().normalized()
                _AUTO_CURSOR_STATE = 'ATTACHED'
                _AUTO_LAST_CURSOR_LOC = context.scene.cursor.location.copy()
                self.cleanup(context)
                self.report({'INFO'}, f"Cursor attached to {elem_type} #{elem_idx} of {hit_obj.name}")
            else:
                unpin_cursor(context)
                _AUTO_CURSOR_STATE = 'FREE'
                _AUTO_LAST_CURSOR_LOC = context.scene.cursor.location.copy()
                self.cleanup(context)
            return {'FINISHED'}

        if event.type == 'ESC' and event.value == 'PRESS':
            context.scene.cursor.location = self._prev_cursor_loc
            context.scene.cursor.rotation_euler = self._prev_cursor_euler
            context.scene.modo_workflow.cursor_attached = self._prev_attached
            self.cleanup(context)
            return {'CANCELLED'}

        return {'RUNNING_MODAL'}

    def invoke(self, context, event):
        if not context.area or context.area.type != 'VIEW_3D':
            return {'PASS_THROUGH'}

        self._prev_cursor_loc = context.scene.cursor.location.copy()
        self._prev_cursor_euler = context.scene.cursor.rotation_euler.copy()
        self._prev_attached = context.scene.modo_workflow.cursor_attached
        context.scene.modo_workflow.cursor_attached = False
        self.is_drag_mode = True

        mouse_2d = _mouse_2d_in_window_region(context, event)
        self._update_cursor_preview(context, mouse_2d, event.ctrl)

        self._draw_handle_3d = bpy.types.SpaceView3D.draw_handler_add(
            _draw_pick_3d, (self, context), 'WINDOW', 'POST_VIEW'
        )
        self._draw_handle_2d = bpy.types.SpaceView3D.draw_handler_add(
            _draw_pick_2d, (self, context), 'WINDOW', 'POST_PIXEL'
        )
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}


# ---------------------------------------------------------------------------
# Pure Interactive Primitive Geometry Builders (Testabili & Riutilizzabili)
# ---------------------------------------------------------------------------

def _axis_steps(a, b, count):
    if count <= 1:
        return [a, b]
    return [a + (b - a) * (i / count) for i in range(count + 1)]


def build_segmented_box_bmesh(bm, min_v, max_v, seg_x=1, seg_y=1, seg_z=1, basis_mat=None):
    """Genera un box suddiviso in seg_x x seg_y x seg_z dentro `bm` in coordinate locali di `basis_mat`."""
    bm.clear()
    seg_x = max(1, int(seg_x))
    seg_y = max(1, int(seg_y))
    seg_z = max(1, int(seg_z))

    x0, x1 = min(min_v.x, max_v.x), max(min_v.x, max_v.x)
    y0, y1 = min(min_v.y, max_v.y), max(min_v.y, max_v.y)
    z0, z1 = min(min_v.z, max_v.z), max(min_v.z, max_v.z)

    if abs(x1 - x0) < 1e-5:
        x1 = x0 + 1e-5
    if abs(y1 - y0) < 1e-5:
        y1 = y0 + 1e-5
    if abs(z1 - z0) < 1e-5:
        z1 = z0 + 1e-5

    xs = _axis_steps(x0, x1, seg_x)
    ys = _axis_steps(y0, y1, seg_y)
    zs = _axis_steps(z0, z1, seg_z)

    vmap = {}

    def get_v(ix, iy, iz):
        key = (ix, iy, iz)
        v = vmap.get(key)
        if v is None:
            p = Vector((xs[ix], ys[iy], zs[iz]))
            if basis_mat is not None:
                p = basis_mat @ p
            v = bm.verts.new(p)
            vmap[key] = v
        return v

    # -Z e +Z
    for ix in range(seg_x):
        for iy in range(seg_y):
            bm.faces.new((get_v(ix, iy, 0), get_v(ix, iy + 1, 0), get_v(ix + 1, iy + 1, 0), get_v(ix + 1, iy, 0)))
            bm.faces.new((get_v(ix, iy, seg_z), get_v(ix + 1, iy, seg_z), get_v(ix + 1, iy + 1, seg_z), get_v(ix, iy + 1, seg_z)))

    # -Y e +Y
    for ix in range(seg_x):
        for iz in range(seg_z):
            bm.faces.new((get_v(ix, 0, iz), get_v(ix + 1, 0, iz), get_v(ix + 1, 0, iz + 1), get_v(ix, 0, iz + 1)))
            bm.faces.new((get_v(ix, seg_y, iz), get_v(ix, seg_y, iz + 1), get_v(ix + 1, seg_y, iz + 1), get_v(ix + 1, seg_y, iz)))

    # -X e +X
    for iy in range(seg_y):
        for iz in range(seg_z):
            bm.faces.new((get_v(0, iy, iz), get_v(0, iy, iz + 1), get_v(0, iy + 1, iz + 1), get_v(0, iy + 1, iz)))
            bm.faces.new((get_v(seg_x, iy, iz), get_v(seg_x, iy + 1, iz), get_v(seg_x, iy + 1, iz + 1), get_v(seg_x, iy, iz + 1)))

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)


def build_cylinder_bmesh(bm, min_v, max_v, radial_segs=24, height_segs=1, basis_mat=None):
    """Genera un cilindro adattato esattamente al bounding box [min_v, max_v] con suddivisioni assiali."""
    bm.clear()
    radial_segs = max(3, int(radial_segs))
    height_segs = max(1, int(height_segs))

    center = (min_v + max_v) * 0.5
    size = Vector((
        max(1e-5, abs(max_v.x - min_v.x)),
        max(1e-5, abs(max_v.y - min_v.y)),
        max(1e-5, abs(max_v.z - min_v.z)),
    ))
    rx = size.x * 0.5
    ry = size.y * 0.5
    zs = _axis_steps(min(min_v.z, max_v.z), max(min_v.z, max_v.z), height_segs)

    rings = []
    for iz, z in enumerate(zs):
        ring = []
        for ir in range(radial_segs):
            ang = 2.0 * math.pi * ir / radial_segs
            p = Vector((center.x + rx * math.cos(ang), center.y + ry * math.sin(ang), z))
            if basis_mat is not None:
                p = basis_mat @ p
            ring.append(bm.verts.new(p))
        rings.append(ring)

    # Side quads
    for iz in range(height_segs):
        r0 = rings[iz]
        r1 = rings[iz + 1]
        for ir in range(radial_segs):
            ir_next = (ir + 1) % radial_segs
            bm.faces.new((r0[ir], r0[ir_next], r1[ir_next], r1[ir]))

    # Bottom and top caps
    bm.faces.new(tuple(reversed(rings[0])))
    bm.faces.new(tuple(rings[-1]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)


def build_sphere_bmesh(bm, min_v, max_v, segs=24, rings=16, basis_mat=None):
    """Genera una UV Sphere adattata esattamente al bounding box [min_v, max_v]."""
    bm.clear()
    segs = max(3, int(segs))
    rings = max(3, int(rings))

    center = (min_v + max_v) * 0.5
    half = Vector((
        max(1e-5, abs(max_v.x - min_v.x) * 0.5),
        max(1e-5, abs(max_v.y - min_v.y) * 0.5),
        max(1e-5, abs(max_v.z - min_v.z) * 0.5),
    ))

    bmesh.ops.create_uvsphere(bm, u_segments=segs, v_segments=rings, radius=1.0)
    for v in bm.verts:
        p = Vector((
            center.x + v.co.x * half.x,
            center.y + v.co.y * half.y,
            center.z + v.co.z * half.z,
        ))
        if basis_mat is not None:
            p = basis_mat @ p
        v.co = p
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)


def build_plane_bmesh(bm, min_v, max_v, seg_x=1, seg_y=1, basis_mat=None):
    """Genera un piano suddiviso seg_x x seg_y adattato esattamente al bounding box [min_v, max_v]."""
    bm.clear()
    seg_x = max(1, int(seg_x))
    seg_y = max(1, int(seg_y))

    x0, x1 = min(min_v.x, max_v.x), max(min_v.x, max_v.x)
    y0, y1 = min(min_v.y, max_v.y), max(min_v.y, max_v.y)
    z_mid = (min_v.z + max_v.z) * 0.5

    if abs(x1 - x0) < 1e-5:
        x1 = x0 + 1e-5
    if abs(y1 - y0) < 1e-5:
        y1 = y0 + 1e-5

    xs = _axis_steps(x0, x1, seg_x)
    ys = _axis_steps(y0, y1, seg_y)

    grid = []
    for ix in range(seg_x + 1):
        col = []
        for iy in range(seg_y + 1):
            p = Vector((xs[ix], ys[iy], z_mid))
            if basis_mat is not None:
                p = basis_mat @ p
            col.append(bm.verts.new(p))
        grid.append(col)

    for ix in range(seg_x):
        for iy in range(seg_y):
            bm.faces.new((grid[ix][iy], grid[ix + 1][iy], grid[ix + 1][iy + 1], grid[ix][iy + 1]))

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)


def build_primitive_bmesh(bm, primitive_type, min_v, max_v, seg_x=1, seg_y=1, seg_z=1,
                          cyl_verts=24, sphere_segs=24, sphere_rings=16, basis_mat=None):
    if primitive_type == 'CUBE':
        build_segmented_box_bmesh(bm, min_v, max_v, seg_x, seg_y, seg_z, basis_mat=basis_mat)
    elif primitive_type == 'CYLINDER':
        build_cylinder_bmesh(bm, min_v, max_v, radial_segs=cyl_verts, height_segs=seg_z, basis_mat=basis_mat)
    elif primitive_type == 'SPHERE':
        build_sphere_bmesh(bm, min_v, max_v, segs=sphere_segs, rings=sphere_rings, basis_mat=basis_mat)
    elif primitive_type == 'PLANE':
        build_plane_bmesh(bm, min_v, max_v, seg_x=seg_x, seg_y=seg_y, basis_mat=basis_mat)


# ---------------------------------------------------------------------------
# Interactive Primitive Creation Operator (with 3-Axis Dedicated Locators)
# ---------------------------------------------------------------------------

def _get_action_center_basis(context):
    """Restituisce la matrice 4x4 di base (posizione + orientamento) su cui creare la primitiva."""
    scene = context.scene
    settings = scene.modo_workflow
    slot_type = scene.transform_orientation_slots[0].type
    pos = scene.cursor.location.copy()

    rot3 = Matrix.Identity(3)
    if settings.axis_mode == 'SELECTION':
        frame = compute_modo_selection_frame(context)
        if frame:
            rot3 = frame[1]
            if settings.center_mode == 'SELECTION':
                pos = frame[0]
    elif settings.axis_mode == 'ELEMENT' or slot_type == ORIENTATION_ELEMENT:
        co = scene.transform_orientation_slots[0].custom_orientation
        if co is not None:
            rot3 = co.matrix.copy()
        else:
            rot3 = scene.cursor.rotation_euler.to_matrix()
    elif settings.axis_mode == 'CURSOR' or slot_type == 'CURSOR':
        rot3 = scene.cursor.rotation_euler.to_matrix()
    elif settings.axis_mode == 'LOCAL' and context.active_object:
        rot3 = context.active_object.matrix_world.to_3x3().normalized()
    elif settings.axis_mode == 'SCREEN' and context.region_data:
        rot3 = context.region_data.view_matrix.inverted().to_3x3().normalized()

    return Matrix.Translation(pos) @ rot3.to_4x4()


def _closest_param_on_line_from_mouse(context, mouse_2d, line_origin_w, line_dir_w):
    """Proietta il raggio del mouse sulla retta 3D (line_origin_w + t * line_dir_w) e restituisce t."""
    region = context.region
    rv3d = context.region_data
    ray_o = region_2d_to_origin_3d(region, rv3d, mouse_2d)
    ray_d = region_2d_to_vector_3d(region, rv3d, mouse_2d)

    res = intersect_line_line(line_origin_w, line_origin_w + line_dir_w, ray_o, ray_o + ray_d)
    if res is None:
        return 0.0
    p_on_axis, _ = res
    return (p_on_axis - line_origin_w).dot(line_dir_w.normalized())


def _ray_to_basis_plane(context, mouse_2d, basis_mat, z_local=0.0):
    """Interseca il raggio del mouse con il piano XY locale di basis_mat (a quota z_local)."""
    region = context.region
    rv3d = context.region_data
    ray_o = region_2d_to_origin_3d(region, rv3d, mouse_2d)
    ray_d = region_2d_to_vector_3d(region, rv3d, mouse_2d)

    plane_pt = basis_mat @ Vector((0.0, 0.0, z_local))
    plane_no = basis_mat.to_3x3().col[2].normalized()

    denom = ray_d.dot(plane_no)
    if abs(denom) < 1e-5:
        fallback_w = region_2d_to_location_3d(region, rv3d, mouse_2d, plane_pt)
        return basis_mat.inverted() @ fallback_w
    t = (plane_pt - ray_o).dot(plane_no) / denom
    if t < 0.0:
        fallback_w = region_2d_to_location_3d(region, rv3d, mouse_2d, plane_pt)
        return basis_mat.inverted() @ fallback_w
    hit_w = ray_o + ray_d * t
    return basis_mat.inverted() @ hit_w


def _draw_prim_3d(self, context):
    if self.stage == 'SKETCH_WAIT':
        return
    shader = get_uniform_shader()
    if not shader:
        return

    bmat = self.basis_mat
    mn, mx = self.min_v, self.max_v
    mid = (mn + mx) * 0.5

    # Bounding Box wireframe
    corners = [
        bmat @ Vector((mn.x, mn.y, mn.z)),
        bmat @ Vector((mx.x, mn.y, mn.z)),
        bmat @ Vector((mx.x, mx.y, mn.z)),
        bmat @ Vector((mn.x, mx.y, mn.z)),
        bmat @ Vector((mn.x, mn.y, mx.z)),
        bmat @ Vector((mx.x, mn.y, mx.z)),
        bmat @ Vector((mx.x, mx.y, mx.z)),
        bmat @ Vector((mn.x, mx.y, mx.z)),
    ]
    bbox_lines = [
        corners[0], corners[1], corners[1], corners[2], corners[2], corners[3], corners[3], corners[0],
        corners[4], corners[5], corners[5], corners[6], corners[6], corners[7], corners[7], corners[4],
        corners[0], corners[4], corners[1], corners[5], corners[2], corners[6], corners[3], corners[7],
    ]

    handles = self.get_world_handles()

    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')

    draw_lines_3d(shader, bbox_lines, (1.0, 0.8, 0.25, 0.45), 1.5)

    # 3 Axis lines connecting -X..+X, -Y..+Y, -Z..+Z
    draw_lines_3d(shader, [handles['NEG_X'], handles['POS_X']], (1.0, 0.25, 0.25, 0.9), 2.5)
    draw_lines_3d(shader, [handles['NEG_Y'], handles['POS_Y']], (0.25, 1.0, 0.35, 0.9), 2.5)
    if self.primitive_type != 'PLANE':
        draw_lines_3d(shader, [handles['NEG_Z'], handles['POS_Z']], (0.25, 0.6, 1.0, 0.9), 2.5)

    gpu.state.blend_set('NONE')


def _draw_prim_2d(self, context):
    shader = get_uniform_shader()
    if not shader:
        return

    region = context.region
    rv3d = context.region_data
    font_id = 0

    if self.stage == 'EDIT_HANDLES':
        handles = self.get_world_handles()
        handle_colors = {
            'POS_X': (1.0, 0.28, 0.28, 1.0),
            'NEG_X': (1.0, 0.28, 0.28, 1.0),
            'POS_Y': (0.28, 1.0, 0.38, 1.0),
            'NEG_Y': (0.28, 1.0, 0.38, 1.0),
            'POS_Z': (0.3, 0.65, 1.0, 1.0),
            'NEG_Z': (0.3, 0.65, 1.0, 1.0),
            'CENTER': (1.0, 0.9, 0.15, 1.0),
        }
        handle_labels = {
            'POS_X': "+X", 'NEG_X': "-X",
            'POS_Y': "+Y", 'NEG_Y': "-Y",
            'POS_Z': "+Z", 'NEG_Z': "-Z",
            'CENTER': "C",
        }

        gpu.state.blend_set('ALPHA')
        for key, w_pos in handles.items():
            if self.primitive_type == 'PLANE' and key in {'POS_Z', 'NEG_Z'}:
                continue
            p2d = location_3d_to_region_2d(region, rv3d, w_pos)
            if not p2d:
                continue
            is_hot = (key == self.active_handle or key == self.hover_handle)
            col = (1.0, 1.0, 1.0, 1.0) if is_hot else handle_colors[key]
            size = 8.0 if is_hot else 6.0
            if key == 'CENTER':
                draw_diamond_2d(shader, (p2d.x, p2d.y), size + 2.0, col, 2.5)
            else:
                draw_square_2d(shader, (p2d.x, p2d.y), size, col, fill=True)
                draw_square_2d(shader, (p2d.x, p2d.y), size + 2.0, (0.0, 0.0, 0.0, 0.7), fill=False)
            blf.size(font_id, 11)
            blf.color(font_id, *col)
            blf.position(font_id, p2d.x + 10, p2d.y + 6, 0)
            blf.draw(font_id, handle_labels[key])
        gpu.state.blend_set('NONE')

    # HUD
    sx = abs(self.max_v.x - self.min_v.x)
    sy = abs(self.max_v.y - self.min_v.y)
    sz = abs(self.max_v.z - self.min_v.z)

    blf.size(font_id, 14)
    hud_y = region.height - 40
    blf.color(font_id, 0.15, 0.95, 1.0, 1.0)
    blf.position(font_id, 24, hud_y, 0)

    if self.stage == 'SKETCH_WAIT':
        blf.draw(font_id, f"MODO {self.primitive_type} | Drag on the plane to sketch the base (or R to spawn at Cursor)")
    elif self.stage == 'SKETCH_BASE':
        blf.draw(font_id, f"MODO {self.primitive_type} (Base) | X: {sx:.3f}m  Y: {sy:.3f}m | Release to switch to 3-Axis Locators")
    else:
        seg_info = f"Seg: X={self.seg_x} Y={self.seg_y} Z={self.seg_z}"
        if self.primitive_type == 'CYLINDER':
            seg_info = f"Sides={self.cyl_verts} | Seg Z={self.seg_z}"
        elif self.primitive_type == 'SPHERE':
            seg_info = f"Seg={self.sphere_segs} | Rings={self.sphere_rings}"
        blf.draw(font_id, f"MODO {self.primitive_type} | X: {sx:.3f}m  Y: {sy:.3f}m  Z: {sz:.3f}m | {seg_info}")

    blf.size(font_id, 12)
    blf.color(font_id, 1.0, 1.0, 1.0, 0.9)
    blf.position(font_id, 24, hud_y - 22, 0)
    blf.draw(
        font_id,
        "Drag Locators (±X/±Y/±Z/C) | Alt: Symmetric | Ctrl: Snap 0.1m | Shift: Precision | Wheel (+X/Y/Z): Segments | Space/Enter: Confirm | Esc: Cancel"
    )


class MODO_OT_interactive_primitive(bpy.types.Operator):
    bl_idname = "modo.interactive_primitive"
    bl_label = "MODO Interactive Primitive (3 Axes)"
    bl_description = "Create geometry in real time by dragging the 3 axes through dedicated MODO-style locators"
    bl_options = {'REGISTER', 'UNDO'}

    primitive_type: bpy.props.EnumProperty(
        name="Primitive Type",
        items=[
            ('CUBE', "Cube / Box", ""),
            ('CYLINDER', "Cylinder", ""),
            ('SPHERE', "Sphere", ""),
            ('PLANE', "Plane", ""),
        ],
        default='CUBE',
    )

    spawn_mode: bpy.props.EnumProperty(
        name="Start Mode",
        items=[
            ('AUTO', "From Settings", ""),
            ('CURSOR', "At Cursor (Locators)", ""),
            ('SKETCH', "Sketch with Mouse (Base + Locators)", ""),
        ],
        default='AUTO',
    )

    # Runtime attributes
    basis_mat = Matrix.Identity(4)
    min_v = Vector((-0.5, -0.5, 0.0))
    max_v = Vector((0.5, 0.5, 1.0))
    seg_x = 1
    seg_y = 1
    seg_z = 1
    cyl_verts = 24
    sphere_segs = 24
    sphere_rings = 16

    stage = 'EDIT_HANDLES'
    active_handle = None
    hover_handle = None
    drag_start_param = 0.0
    drag_start_min = Vector()
    drag_start_max = Vector()
    drag_start_center_w = Vector()
    sketch_start_local = Vector()

    preview_obj = None
    target_edit_obj = None
    was_edit_mode = False
    _draw_handle_3d = None
    _draw_handle_2d = None

    def get_world_handles(self):
        mn, mx = self.min_v, self.max_v
        mid = (mn + mx) * 0.5
        b = self.basis_mat
        return {
            'POS_X': b @ Vector((mx.x, mid.y, mid.z)),
            'NEG_X': b @ Vector((mn.x, mid.y, mid.z)),
            'POS_Y': b @ Vector((mid.x, mx.y, mid.z)),
            'NEG_Y': b @ Vector((mid.x, mn.y, mid.z)),
            'POS_Z': b @ Vector((mid.x, mid.y, mx.z)),
            'NEG_Z': b @ Vector((mid.x, mid.y, mn.z)),
            'CENTER': b @ mid,
        }

    def _rebuild_preview(self):
        if self.preview_obj is None:
            return
        bm = bmesh.new()
        build_primitive_bmesh(
            bm,
            self.primitive_type,
            self.min_v,
            self.max_v,
            seg_x=self.seg_x,
            seg_y=self.seg_y,
            seg_z=self.seg_z,
            cyl_verts=self.cyl_verts,
            sphere_segs=self.sphere_segs,
            sphere_rings=self.sphere_rings,
            basis_mat=None,
        )
        bm.to_mesh(self.preview_obj.data)
        bm.free()
        self.preview_obj.data.update()
        self.preview_obj.matrix_world = self.basis_mat

    def _create_preview_object(self, context):
        mesh = bpy.data.meshes.new(f"_MODO_Preview_{self.primitive_type}")
        obj = bpy.data.objects.new(f"MODO_{self.primitive_type.title()}", mesh)
        context.collection.objects.link(obj)
        obj.matrix_world = self.basis_mat
        obj.show_wire = True
        obj.show_all_edges = True
        self.preview_obj = obj
        self._rebuild_preview()

    def _remove_draw_handlers(self):
        if self._draw_handle_3d is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._draw_handle_3d, 'WINDOW')
            self._draw_handle_3d = None
        if self._draw_handle_2d is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._draw_handle_2d, 'WINDOW')
            self._draw_handle_2d = None

    def _cleanup_cancel(self, context):
        global _ACTIVE_PRIMITIVE_MODAL
        _ACTIVE_PRIMITIVE_MODAL = False
        self._remove_draw_handlers()
        if self.preview_obj is not None:
            mesh = self.preview_obj.data
            bpy.data.objects.remove(self.preview_obj, do_unlink=True)
            if mesh and mesh.users == 0:
                bpy.data.meshes.remove(mesh)
            self.preview_obj = None
        if self.was_edit_mode and self.target_edit_obj:
            context.view_layer.objects.active = self.target_edit_obj
            if self.target_edit_obj.mode != 'EDIT':
                bpy.ops.object.mode_set(mode='EDIT')
        if context.area:
            context.area.tag_redraw()

    def _commit_finish(self, context):
        global _ACTIVE_PRIMITIVE_MODAL
        _ACTIVE_PRIMITIVE_MODAL = False
        self._remove_draw_handlers()

        if self.preview_obj is None:
            return

        if self.was_edit_mode and self.target_edit_obj and self.target_edit_obj.type == 'MESH':
            # Merge preview mesh geometry into active Edit Mesh
            target = self.target_edit_obj
            context.view_layer.objects.active = target
            if target.mode != 'EDIT':
                bpy.ops.object.mode_set(mode='EDIT')

            bm_target = bmesh.from_edit_mesh(target.data)
            for v in bm_target.verts:
                v.select = False
            for e in bm_target.edges:
                e.select = False
            for f in bm_target.faces:
                f.select = False

            bm_src = bmesh.new()
            bm_src.from_mesh(self.preview_obj.data)
            rel_mat = target.matrix_world.inverted() @ self.basis_mat

            vert_map = {}
            for v in bm_src.verts:
                nv = bm_target.verts.new(rel_mat @ v.co)
                nv.select = True
                vert_map[v] = nv
            for f in bm_src.faces:
                try:
                    nf = bm_target.faces.new(tuple(vert_map[v] for v in f.verts))
                    nf.select = True
                except ValueError:
                    pass

            bm_src.free()
            bm_target.select_flush(True)
            bmesh.update_edit_mesh(target.data)

            mesh = self.preview_obj.data
            bpy.data.objects.remove(self.preview_obj, do_unlink=True)
            if mesh and mesh.users == 0:
                bpy.data.meshes.remove(mesh)
            self.preview_obj = None
        else:
            # Object Mode: keep created object, set origin to geometry center cleanly
            obj = self.preview_obj
            obj.show_wire = False
            mid_local = (self.min_v + self.max_v) * 0.5
            mesh = obj.data
            for v in mesh.vertices:
                v.co -= mid_local
            mesh.update()
            world_center = self.basis_mat @ mid_local
            obj.matrix_world = Matrix.Translation(world_center) @ self.basis_mat.to_3x3().to_4x4()

            for o in context.selected_objects:
                o.select_set(False)
            obj.select_set(True)
            context.view_layer.objects.active = obj
            self.preview_obj = None

        if context.area:
            context.area.tag_redraw()

    def _hit_test_handles(self, context, mouse_2d):
        handles = self.get_world_handles()
        region = context.region
        rv3d = context.region_data
        best_k = None
        best_d = 18.0
        for key, w_pos in handles.items():
            if self.primitive_type == 'PLANE' and key in {'POS_Z', 'NEG_Z'}:
                continue
            p2d = location_3d_to_region_2d(region, rv3d, w_pos)
            if p2d:
                d = (p2d - mouse_2d).length
                if d < best_d:
                    best_d = d
                    best_k = key
        return best_k

    def _adjust_segments(self, delta, event):
        settings = bpy.context.scene.modo_workflow
        axis_hint = None
        if event.type in {'X'} or (self.hover_handle and self.hover_handle.endswith('_X')):
            axis_hint = 'X'
        elif event.type in {'Y'} or (self.hover_handle and self.hover_handle.endswith('_Y')):
            axis_hint = 'Y'
        elif event.type in {'Z'} or (self.hover_handle and self.hover_handle.endswith('_Z')):
            axis_hint = 'Z'

        if self.primitive_type == 'CYLINDER':
            if axis_hint == 'Z':
                self.seg_z = max(1, min(64, self.seg_z + delta))
            else:
                self.cyl_verts = max(3, min(128, self.cyl_verts + delta * 2))
        elif self.primitive_type == 'SPHERE':
            if axis_hint == 'Z':
                self.sphere_rings = max(3, min(128, self.sphere_rings + delta * 2))
            else:
                self.sphere_segs = max(3, min(128, self.sphere_segs + delta * 2))
        else:
            if axis_hint == 'X':
                self.seg_x = max(1, min(64, self.seg_x + delta))
            elif axis_hint == 'Y':
                self.seg_y = max(1, min(64, self.seg_y + delta))
            elif axis_hint == 'Z':
                self.seg_z = max(1, min(64, self.seg_z + delta))
            else:
                self.seg_x = max(1, min(64, self.seg_x + delta))
                self.seg_y = max(1, min(64, self.seg_y + delta))
                if self.primitive_type != 'PLANE':
                    self.seg_z = max(1, min(64, self.seg_z + delta))

        settings.prim_seg_x = self.seg_x
        settings.prim_seg_y = self.seg_y
        settings.prim_seg_z = self.seg_z
        settings.prim_cyl_vertices = self.cyl_verts
        settings.prim_sphere_segments = self.sphere_segs
        settings.prim_sphere_rings = self.sphere_rings
        self._rebuild_preview()

    def modal(self, context, event):
        if context.area:
            context.area.tag_redraw()

        mouse_2d = Vector((event.mouse_region_x, event.mouse_region_y))

        # Confirm
        if event.type in {'RET', 'NUMPAD_ENTER', 'SPACE'} and event.value == 'PRESS':
            if self.stage == 'SKETCH_WAIT':
                self.stage = 'EDIT_HANDLES'
                self._create_preview_object(context)
            self._commit_finish(context)
            self.report({'INFO'}, f"MODO {self.primitive_type} creato!")
            return {'FINISHED'}

        # Cancel
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._cleanup_cancel(context)
            return {'CANCELLED'}

        # Reset / Spawn at Cursor
        if event.type == 'R' and event.value == 'PRESS':
            self.min_v = Vector((-0.5, -0.5, 0.0))
            self.max_v = Vector((0.5, 0.5, 0.0 if self.primitive_type == 'PLANE' else 1.0))
            self.stage = 'EDIT_HANDLES'
            if self.preview_obj is None:
                self._create_preview_object(context)
            else:
                self._rebuild_preview()
            return {'RUNNING_MODAL'}

        if event.type == 'C' and event.value == 'PRESS':
            size = self.max_v - self.min_v
            self.min_v = Vector((-size.x * 0.5, -size.y * 0.5, -size.z * 0.5))
            self.max_v = Vector((size.x * 0.5, size.y * 0.5, size.z * 0.5))
            self._rebuild_preview()
            return {'RUNNING_MODAL'}

        # Segment control via Wheel or +/-
        if event.type in {'WHEELUPMOUSE', 'NUMPAD_PLUS'} and event.value in {'PRESS', 'NOTHING'}:
            if event.ctrl or event.shift or self.hover_handle or self.stage == 'EDIT_HANDLES':
                # Allow zoom if ALT is held, otherwise Wheel adjusts segments if hovering handle or Shift held;
                # actually let's let WheelUp/Down adjust segments when Shift or handle hover or +/- keys,
                # or let's make +/- always adjust segments and Wheel adjust segments when Shift or hovering handle.
                if event.type == 'NUMPAD_PLUS' or event.shift or self.hover_handle is not None:
                    self._adjust_segments(1, event)
                    return {'RUNNING_MODAL'}
                return {'PASS_THROUGH'}
        if event.type in {'WHEELDOWNMOUSE', 'NUMPAD_MINUS'} and event.value in {'PRESS', 'NOTHING'}:
            if event.type == 'NUMPAD_MINUS' or event.shift or self.hover_handle is not None:
                self._adjust_segments(-1, event)
                return {'RUNNING_MODAL'}
            return {'PASS_THROUGH'}

        # Stage 1: Sketch on workplane
        if self.stage == 'SKETCH_WAIT':
            if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
                local_pt = _ray_to_basis_plane(context, mouse_2d, self.basis_mat, z_local=0.0)
                self.sketch_start_local = local_pt.copy()
                self.min_v = Vector((local_pt.x, local_pt.y, 0.0))
                self.max_v = Vector((local_pt.x + 0.01, local_pt.y + 0.01, 0.0 if self.primitive_type == 'PLANE' else 0.5))
                self.stage = 'SKETCH_BASE'
                self._create_preview_object(context)
                return {'RUNNING_MODAL'}
            if event.type == 'MIDDLEMOUSE':
                return {'PASS_THROUGH'}
            return {'RUNNING_MODAL'}

        if self.stage == 'SKETCH_BASE':
            if event.type == 'MOUSEMOVE':
                local_pt = _ray_to_basis_plane(context, mouse_2d, self.basis_mat, z_local=0.0)
                if event.ctrl:
                    local_pt.x = round(local_pt.x * 10.0) / 10.0
                    local_pt.y = round(local_pt.y * 10.0) / 10.0
                self.min_v.x = min(self.sketch_start_local.x, local_pt.x)
                self.max_v.x = max(self.sketch_start_local.x, local_pt.x)
                self.min_v.y = min(self.sketch_start_local.y, local_pt.y)
                self.max_v.y = max(self.sketch_start_local.y, local_pt.y)
                self._rebuild_preview()
                return {'RUNNING_MODAL'}
            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                if abs(self.max_v.x - self.min_v.x) < 0.02:
                    self.max_v.x = self.min_v.x + 0.5
                if abs(self.max_v.y - self.min_v.y) < 0.02:
                    self.max_v.y = self.min_v.y + 0.5
                self.stage = 'EDIT_HANDLES'
                self._rebuild_preview()
                return {'RUNNING_MODAL'}
            return {'RUNNING_MODAL'}

        # Stage 2: Interactive 3-Axis Locator Handles
        if event.type == 'MOUSEMOVE':
            if self.active_handle is None:
                self.hover_handle = self._hit_test_handles(context, mouse_2d)
                return {'RUNNING_MODAL'}

            if self.active_handle == 'CENTER':
                # Move entire primitive along view plane or XY plane
                mid_local = (self.drag_start_min + self.drag_start_max) * 0.5
                delta_local = _ray_to_basis_plane(context, mouse_2d, self.basis_mat, z_local=mid_local.z) - self.drag_start_local_hit
                if event.shift:
                    delta_local *= 0.2
                if event.ctrl:
                    delta_local.x = round(delta_local.x * 10.0) / 10.0
                    delta_local.y = round(delta_local.y * 10.0) / 10.0
                self.min_v = self.drag_start_min + delta_local
                self.max_v = self.drag_start_max + delta_local
                self._rebuild_preview()
                return {'RUNNING_MODAL'}

            # Axis locator drag (±X, ±Y, ±Z)
            axis_idx = {'X': 0, 'Y': 1, 'Z': 2}[self.active_handle[-1]]
            is_pos = self.active_handle.startswith('POS_')
            axis_dir_w = self.basis_mat.to_3x3().col[axis_idx].normalized()
            param = _closest_param_on_line_from_mouse(context, mouse_2d, self.drag_start_center_w, axis_dir_w)
            delta = param - self.drag_start_param
            if event.shift:
                delta *= 0.2

            new_min = self.drag_start_min.copy()
            new_max = self.drag_start_max.copy()

            if is_pos:
                val = self.drag_start_max[axis_idx] + delta
                if event.ctrl:
                    val = round(val * 10.0) / 10.0
                if event.alt:
                    # Symmetric resize around center
                    center_c = (self.drag_start_min[axis_idx] + self.drag_start_max[axis_idx]) * 0.5
                    half = max(0.005, abs(val - center_c))
                    new_max[axis_idx] = center_c + half
                    new_min[axis_idx] = center_c - half
                else:
                    new_max[axis_idx] = max(new_min[axis_idx] + 0.005, val)
            else:
                val = self.drag_start_min[axis_idx] + delta
                if event.ctrl:
                    val = round(val * 10.0) / 10.0
                if event.alt:
                    center_c = (self.drag_start_min[axis_idx] + self.drag_start_max[axis_idx]) * 0.5
                    half = max(0.005, abs(center_c - val))
                    new_min[axis_idx] = center_c - half
                    new_max[axis_idx] = center_c + half
                else:
                    new_min[axis_idx] = min(new_max[axis_idx] - 0.005, val)

            self.min_v = new_min
            self.max_v = new_max
            self._rebuild_preview()
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            hit = self._hit_test_handles(context, mouse_2d)
            if hit:
                self.active_handle = hit
                self.drag_start_min = self.min_v.copy()
                self.drag_start_max = self.max_v.copy()
                handles = self.get_world_handles()
                self.drag_start_center_w = handles[hit].copy()
                if hit == 'CENTER':
                    mid_local = (self.min_v + self.max_v) * 0.5
                    self.drag_start_local_hit = _ray_to_basis_plane(context, mouse_2d, self.basis_mat, z_local=mid_local.z)
                else:
                    axis_idx = {'X': 0, 'Y': 1, 'Z': 2}[hit[-1]]
                    axis_dir_w = self.basis_mat.to_3x3().col[axis_idx].normalized()
                    self.drag_start_param = _closest_param_on_line_from_mouse(
                        context, mouse_2d, self.drag_start_center_w, axis_dir_w
                    )
                return {'RUNNING_MODAL'}
            return {'PASS_THROUGH'}

        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            if self.active_handle is not None:
                self.active_handle = None
                return {'RUNNING_MODAL'}

        # Pass through MiddleMouse / Orbit navigation
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            return {'PASS_THROUGH'}

        return {'RUNNING_MODAL'}

    def invoke(self, context, event):
        global _ACTIVE_PRIMITIVE_MODAL
        if context.area.type != 'VIEW_3D':
            self.report({'WARNING'}, "Run in the 3D Viewport")
            return {'CANCELLED'}

        settings = context.scene.modo_workflow
        self.basis_mat = _get_action_center_basis(context)
        self.seg_x = settings.prim_seg_x
        self.seg_y = settings.prim_seg_y
        self.seg_z = settings.prim_seg_z
        self.cyl_verts = settings.prim_cyl_vertices
        self.sphere_segs = settings.prim_sphere_segments
        self.sphere_rings = settings.prim_sphere_rings

        self.was_edit_mode = (context.mode == 'EDIT_MESH' and context.active_object is not None)
        self.target_edit_obj = context.active_object if self.was_edit_mode else None

        # Remember Edit Mode or Object Mode cleanly: preview object lives in Object collection
        # while active_object stays untouched until commit, OR in Object mode we make preview active.
        if self.was_edit_mode:
            # Creating a separate preview object is allowed in Edit Mode via bpy.data.objects.new
            pass

        self.active_handle = None
        self.hover_handle = None
        self.preview_obj = None

        use_cursor_spawn = (
            self.spawn_mode == 'CURSOR'
            or (self.spawn_mode == 'AUTO' and settings.prim_spawn_at_cursor)
        )

        self.min_v = Vector((-0.5, -0.5, 0.0))
        self.max_v = Vector((0.5, 0.5, 0.0 if self.primitive_type == 'PLANE' else 1.0))

        _ACTIVE_PRIMITIVE_MODAL = True

        if use_cursor_spawn:
            self.stage = 'EDIT_HANDLES'
            self._create_preview_object(context)
        else:
            self.stage = 'SKETCH_WAIT'

        self._draw_handle_3d = bpy.types.SpaceView3D.draw_handler_add(
            _draw_prim_3d, (self, context), 'WINDOW', 'POST_VIEW'
        )
        self._draw_handle_2d = bpy.types.SpaceView3D.draw_handler_add(
            _draw_prim_2d, (self, context), 'WINDOW', 'POST_PIXEL'
        )
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}


# ---------------------------------------------------------------------------
# Pie Menu (Shift + S) & Submenus (Zero-Overlap) & Sidebar Panel & Add Menu
# ---------------------------------------------------------------------------

class VIEW3D_MT_modo_center_submenu(bpy.types.Menu):
    bl_label = "Center (Position / Pivot)"
    bl_idname = "VIEW3D_MT_modo_center_submenu"

    def draw(self, context):
        layout = self.layout
        settings = context.scene.modo_workflow
        for key, lbl, icon in (
            ('AUTO', "Auto (Cursor)", 'ORIENTATION_CURSOR'),
            ('SELECTION', "Selection (BBox)", 'RESTRICT_SELECT_OFF'),
            ('ELEMENT', "Element (Attached)", 'VERTEXSEL'),
            ('ORIGIN', "Origin (0,0,0)", 'ORIENTATION_GLOBAL'),
            ('LOCAL', "Local (Individual Origins)", 'ORIENTATION_LOCAL'),
            ('PIVOT', "Pivot (Active Element)", 'PIVOT_ACTIVE'),
        ):
            op = layout.operator("modo.set_center_mode", text=lbl, icon=icon)
            op.center = key
        layout.separator()
        layout.label(text=f"Current: {settings.center_mode}")


class VIEW3D_MT_modo_axis_submenu(bpy.types.Menu):
    bl_label = "Axis (Orientation)"
    bl_idname = "VIEW3D_MT_modo_axis_submenu"

    def draw(self, context):
        layout = self.layout
        settings = context.scene.modo_workflow
        for key, lbl, icon in (
            ('SELECTION', "Selection (MODO Perp.)", 'RESTRICT_SELECT_OFF'),
            ('ELEMENT', "Element (Attached)", 'VERTEXSEL'),
            ('LOCAL', "Local", 'ORIENTATION_LOCAL'),
            ('WORLD', "World", 'ORIENTATION_GLOBAL'),
            ('SCREEN', "Screen (View)", 'ORIENTATION_VIEW'),
            ('CURSOR', "Cursor", 'ORIENTATION_CURSOR'),
        ):
            op = layout.operator("modo.set_axis_mode", text=lbl, icon=icon)
            op.axis = key
        layout.separator()
        layout.operator("modo.refresh_selection_axis", text="Recompute Selection Axis", icon='FILE_REFRESH')
        layout.label(text=f"Current: {settings.axis_mode}")


class VIEW3D_MT_modo_decouple_submenu(bpy.types.Menu):
    bl_label = "Decouple Center / Axis & Pin"
    bl_idname = "VIEW3D_MT_modo_decouple_submenu"

    def draw(self, context):
        layout = self.layout
        settings = context.scene.modo_workflow

        layout.menu("VIEW3D_MT_modo_center_submenu", text=f"Center: {settings.center_mode}", icon='PIVOT_CURSOR')
        layout.menu("VIEW3D_MT_modo_axis_submenu", text=f"Axis: {settings.axis_mode}", icon='ORIENTATION_GIMBAL')
        layout.separator()
        layout.operator("modo.set_action_center_preset", text="Pivot (Active Element)", icon='PIVOT_ACTIVE').preset = 'PIVOT'
        layout.operator("modo.snap_attach_cursor_to_selection", text="Snap & Pin Cursor to Selection", icon='PINNED')
        if settings.cursor_attached:
            layout.operator(
                "modo.unpin_cursor",
                text=f"Unpin Cursor ({settings.attached_obj_name})",
                icon='UNPINNED',
            )
        else:
            layout.operator("modo.pick_action_center", text="Pick & Attach Element", icon='EYEDROPPER')


class VIEW3D_MT_modo_snap_submenu(bpy.types.Menu):
    bl_label = "Snap Blender & Cursor"
    bl_idname = "VIEW3D_MT_modo_snap_submenu"

    def draw(self, context):
        layout = self.layout
        layout.operator("view3d.snap_cursor_to_selected", text="Cursor to Selected", icon='CURSOR')
        layout.operator("view3d.snap_selected_to_cursor", text="Selection to Cursor", icon='RESTRICT_SELECT_OFF').use_offset = False
        layout.operator("view3d.snap_selected_to_cursor", text="Selection to Cursor (Keep Offset)").use_offset = True
        layout.separator()
        layout.operator("view3d.snap_cursor_to_center", text="Cursor to World Origin", icon='ORIENTATION_GLOBAL')
        layout.operator("view3d.snap_cursor_to_active", text="Cursor to Active")
        layout.operator("view3d.snap_selected_to_grid", text="Selection to Grid", icon='SNAP_GRID')
        layout.operator("object.origin_set", text="Origin to 3D Cursor", icon='OBJECT_ORIGIN').type = 'ORIGIN_CURSOR'


class VIEW3D_MT_modo_action_center_pie(bpy.types.Menu):
    bl_label = "MODO Action Center"
    bl_idname = "VIEW3D_MT_modo_action_center_pie"

    def draw(self, context):
        layout = self.layout
        settings = context.scene.modo_workflow
        pie = layout.menu_pie()

        # 8 fette pulite senza box inferiori per evitare qualsiasi overlap:
        # 1. WEST: Selection (MODO Perpendicular)
        pie.operator(
            "modo.set_action_center_preset",
            text="Selection (Perp.)",
            icon_value=_icon(),
        ).preset = 'SELECTION'

        # 2. EAST: Element (Pick & Attach)
        pie.operator(
            "modo.set_action_center_preset",
            text="Element (Pick & Pin)",
            icon='VERTEXSEL',
        ).preset = 'ELEMENT'

        # 3. SOUTH: Local
        pie.operator(
            "modo.set_action_center_preset",
            text="Local",
            icon='ORIENTATION_LOCAL',
        ).preset = 'LOCAL'

        # 4. NORTH: Automatic (Cursor)
        pie.operator(
            "modo.set_action_center_preset",
            text="Automatic (Cursor)",
            icon='ORIENTATION_CURSOR',
        ).preset = 'AUTOMATIC'

        # 5. NORTH-WEST: Origin
        pie.operator(
            "modo.set_action_center_preset",
            text="Origin (0,0,0)",
            icon='ORIENTATION_GLOBAL',
        ).preset = 'ORIGIN'

        # 6. NORTH-EAST: Screen
        pie.operator(
            "modo.set_action_center_preset",
            text="Screen (View)",
            icon='ORIENTATION_VIEW',
        ).preset = 'SCREEN'

        # 7. SOUTH-WEST: Snap Blender Submenu
        pie.menu(
            "VIEW3D_MT_modo_snap_submenu",
            text="Snap Cursor / Sel",
            icon='SNAP_ON',
        )

        # 8. SOUTH-EAST: Disaccoppia Center / Axis / Pivot / Pin
        pie.menu(
            "VIEW3D_MT_modo_decouple_submenu",
            text=f"Center/Axis ({settings.center_mode}/{settings.axis_mode})",
            icon_value=_icon(),
        )


class VIEW3D_MT_modo_primitives_submenu(bpy.types.Menu):
    bl_label = "MODO Interactive Primitives (Locators)"
    bl_idname = "VIEW3D_MT_modo_primitives_submenu"

    def draw(self, context):
        layout = self.layout
        layout.operator("modo.interactive_primitive", text="Cube (3-Axis Locators)", icon='MESH_CUBE').primitive_type = 'CUBE'
        layout.operator("modo.interactive_primitive", text="Cylinder (3-Axis Locators)", icon='MESH_CYLINDER').primitive_type = 'CYLINDER'
        layout.operator("modo.interactive_primitive", text="Sphere (3-Axis Locators)", icon='MESH_UVSPHERE').primitive_type = 'SPHERE'
        layout.operator("modo.interactive_primitive", text="Plane (3-Axis Locators)", icon='MESH_PLANE').primitive_type = 'PLANE'


def _draw_add_mesh_menu(self, context):
    prefs = get_prefs(context)
    if prefs and not prefs.enable_primitives_menu:
        return
    self.layout.separator()
    self.layout.menu("VIEW3D_MT_modo_primitives_submenu", icon_value=_icon())


class VIEW3D_PT_modo_workflow_panel(bpy.types.Panel):
    bl_label = "MODO Workflow Suite"
    bl_idname = "VIEW3D_PT_modo_workflow_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "MODO"

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        layout = self.layout
        settings = context.scene.modo_workflow

        # 1. Action Center Presets
        box_ac = layout.box()
        box_ac.label(text=f"Action Center ({settings.active_preset})", icon='ORIENTATION_GIMBAL')
        grid = box_ac.grid_flow(columns=2, align=True)
        for key, lbl in (
            ('AUTOMATIC', "Automatic"),
            ('SELECTION', "Selection"),
            ('ELEMENT', "Element"),
            ('LOCAL', "Local"),
            ('ORIGIN', "Origin"),
            ('SCREEN', "Screen"),
            ('PIVOT', "Pivot"),
        ):
            grid.operator("modo.set_action_center_preset", text=lbl, depress=(settings.active_preset == key)).preset = key

        # 2. Disaccoppiamento Center & Axis
        box_dec = layout.box()
        box_dec.label(text="Decouple Center & Axis", icon='LINKED')
        col_c = box_dec.column(align=True)
        col_c.label(text=f"Center (Pivot): {settings.center_mode}")
        rc = col_c.grid_flow(columns=3, align=True)
        for key, lbl in (
            ('AUTO', "Auto"),
            ('SELECTION', "Sel"),
            ('ELEMENT', "Elem"),
            ('ORIGIN', "Origin"),
            ('LOCAL', "Local"),
            ('PIVOT', "Pivot"),
        ):
            rc.operator("modo.set_center_mode", text=lbl, depress=(settings.center_mode == key)).center = key

        col_a = box_dec.column(align=True)
        col_a.label(text=f"Axis (Orientation): {settings.axis_mode}")
        ra = col_a.grid_flow(columns=3, align=True)
        for key, lbl in (
            ('SELECTION', "Sel MODO"),
            ('ELEMENT', "Elem"),
            ('LOCAL', "Local"),
            ('WORLD', "World"),
            ('SCREEN', "Screen"),
            ('CURSOR', "Cursor"),
        ):
            ra.operator("modo.set_axis_mode", text=lbl, depress=(settings.axis_mode == key)).axis = key

        box_dec.prop(settings, "auto_update_selection_axis")
        box_dec.operator("modo.refresh_selection_axis", icon='FILE_REFRESH')

        # 3. Cursor Dinamico Agganciato
        box_pin = layout.box()
        box_pin.label(text="Dynamic 3D Cursor (Pin)", icon='CURSOR')
        if settings.cursor_attached:
            box_pin.label(text=f"Attached to: {settings.attached_obj_name} ({settings.attached_elem_type} #{settings.attached_elem_index})", icon='PINNED')
            box_pin.operator("modo.unpin_cursor", text="Unpin Cursor", icon='UNPINNED')
        else:
            box_pin.label(text="Status: Free", icon='UNPINNED')
        col_p = box_pin.column(align=True)
        col_p.operator("modo.pick_action_center", text="Pick & Attach to Element", icon='EYEDROPPER')
        col_p.operator("modo.snap_attach_cursor_to_selection", text="Snap & Attach to Selection", icon_value=_icon())

        # 4. Primitive Interattive con 3 Assi
        box_pr = layout.box()
        box_pr.label(text="Create MODO Geometry (3-Axis Locators)", icon='MESH_CUBE')
        box_pr.prop(settings, "prim_spawn_at_cursor")
        gp = box_pr.grid_flow(columns=2, align=True)
        gp.scale_y = 1.3
        gp.operator("modo.interactive_primitive", text="Cube", icon='MESH_CUBE').primitive_type = 'CUBE'
        gp.operator("modo.interactive_primitive", text="Cylinder", icon='MESH_CYLINDER').primitive_type = 'CYLINDER'
        gp.operator("modo.interactive_primitive", text="Sphere", icon='MESH_UVSPHERE').primitive_type = 'SPHERE'
        gp.operator("modo.interactive_primitive", text="Plane", icon='MESH_PLANE').primitive_type = 'PLANE'

        col_s = box_pr.column(align=True)
        col_s.label(text="Default subdivisions:")
        row_xyz = col_s.row(align=True)
        row_xyz.prop(settings, "prim_seg_x")
        row_xyz.prop(settings, "prim_seg_y")
        row_xyz.prop(settings, "prim_seg_z")
        row_cs = col_s.row(align=True)
        row_cs.prop(settings, "prim_cyl_vertices")
        row_cs.prop(settings, "prim_sphere_segments")
        col_s.prop(settings, "prim_sphere_rings")


# ---------------------------------------------------------------------------
# Keymaps & Registration
# ---------------------------------------------------------------------------

addon_keymaps = []


def _clear_keymaps():
    for km, kmi in addon_keymaps:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    addon_keymaps.clear()


def _install_keymaps():
    _clear_keymaps()
    wm = bpy.context.window_manager
    if not wm or not wm.keyconfigs.addon:
        return

    prefs = get_prefs()
    kc = wm.keyconfigs.addon
    km = kc.keymaps.get("3D View")
    if km is None or km.space_type != 'VIEW_3D':
        km = kc.keymaps.new(name="3D View", space_type='VIEW_3D')

    # Rimuove eventuali duplicati rimasti da reload
    for kmi in list(km.keymap_items):
        if (
            kmi.idname == "wm.call_menu_pie"
            and getattr(kmi.properties, "name", "") == VIEW3D_MT_modo_action_center_pie.bl_idname
        ) or kmi.idname == MODO_OT_cursor_drag_attach.bl_idname:
            km.keymap_items.remove(kmi)

    if prefs is None or prefs.enable_pie_shift_s:
        kmi = km.keymap_items.new("wm.call_menu_pie", type='S', value='PRESS', shift=True)
        kmi.properties.name = VIEW3D_MT_modo_action_center_pie.bl_idname
        addon_keymaps.append((km, kmi))

    if prefs is None or prefs.enable_shift_rmb_cursor_attach:
        kmi_rmb = km.keymap_items.new(
            MODO_OT_cursor_drag_attach.bl_idname, type='RIGHTMOUSE', value='PRESS', shift=True
        )
        addon_keymaps.append((km, kmi_rmb))


def _refresh_keymaps():
    _install_keymaps()


classes = (
    ModoWorkflowAddonPreferences,
    ModoWorkflowSettings,
    MODO_OT_set_action_center_preset,
    MODO_OT_set_center_mode,
    MODO_OT_set_axis_mode,
    MODO_OT_snap_attach_cursor_to_selection,
    MODO_OT_unpin_cursor,
    MODO_OT_refresh_selection_axis,
    MODO_OT_pick_action_center,
    MODO_OT_cursor_drag_attach,
    MODO_OT_interactive_primitive,
    VIEW3D_MT_modo_center_submenu,
    VIEW3D_MT_modo_axis_submenu,
    VIEW3D_MT_modo_decouple_submenu,
    VIEW3D_MT_modo_snap_submenu,
    VIEW3D_MT_modo_action_center_pie,
    VIEW3D_MT_modo_primitives_submenu,
    VIEW3D_PT_modo_workflow_panel,
)


def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    for cls in classes:
        bpy.utils.register_class(cls)

    bpy.types.Scene.modo_workflow = bpy.props.PointerProperty(type=ModoWorkflowSettings)

    if modo_depsgraph_handler not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(modo_depsgraph_handler)

    try:
        bpy.types.VIEW3D_MT_mesh_add.append(_draw_add_mesh_menu)
    except Exception:
        pass

    _install_keymaps()
    _icon()


def unregister():
    global _preview

    _clear_keymaps()

    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None

    try:
        bpy.types.VIEW3D_MT_mesh_add.remove(_draw_add_mesh_menu)
    except Exception:
        pass

    if modo_depsgraph_handler in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(modo_depsgraph_handler)

    if hasattr(bpy.types.Scene, "modo_workflow"):
        del bpy.types.Scene.modo_workflow

    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
