bl_info = {
    "name": "MODO Slice",
    "author": "Michele Faccoli",
    "version": (1, 0, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Edit Mesh > Alt+K | View3D > Sidebar (N) > MODO",
    "description": "MODO-style interactive viewport slice tool with 2D line positioning, "
                   "vertex/midpoint snapping, live cut preview and multi-slice support.",
    "category": "Mesh",
}

import math
import os
import bpy
import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed
import bmesh
import blf
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Vector
from bpy_extras.view3d_utils import (
    location_3d_to_region_2d,
    region_2d_to_location_3d,
    region_2d_to_vector_3d,
)


# ---------------------------------------------------------------------------
# Module-level Draw Handler Registry
# ---------------------------------------------------------------------------

_ACTIVE_HANDLERS = []  # list of (space_cls, handle, draw_type)
_ACTIVE_MODAL_OP = None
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


def _register_draw_handler(space_cls, callback, args, draw_type):
    handle = space_cls.draw_handler_add(callback, args, 'WINDOW', draw_type)
    _ACTIVE_HANDLERS.append((space_cls, handle, draw_type))
    return handle


def _remove_draw_handler(handle):
    for i, (space_cls, h, _dt) in enumerate(_ACTIVE_HANDLERS):
        if h == handle:
            try:
                space_cls.draw_handler_remove(h, 'WINDOW')
            except Exception:
                pass
            _ACTIVE_HANDLERS.pop(i)
            return


def _remove_all_draw_handlers():
    for space_cls, h, _dt in list(_ACTIVE_HANDLERS):
        try:
            space_cls.draw_handler_remove(h, 'WINDOW')
        except Exception:
            pass
    _ACTIVE_HANDLERS.clear()


# ---------------------------------------------------------------------------
# GPU Helpers
# ---------------------------------------------------------------------------

def get_uniform_shader():
    for name in ('UNIFORM_COLOR', '3D_UNIFORM_COLOR', '2D_UNIFORM_COLOR'):
        try:
            return gpu.shader.from_builtin(name)
        except Exception:
            continue
    return None


def _draw_lines(shader, pairs, color, width=1.5):
    if not pairs:
        return
    gpu.state.line_width_set(width)
    batch = batch_for_shader(shader, 'LINES', {"pos": pairs})
    shader.uniform_float("color", color)
    batch.draw(shader)


def _draw_points(shader, pts, color, size=6.0):
    if not pts:
        return
    gpu.state.point_size_set(size)
    batch = batch_for_shader(shader, 'POINTS', {"pos": pts})
    shader.uniform_float("color", color)
    batch.draw(shader)


def _draw_square_2d(shader, center_2d, half_size, color, fill=False, width=1.5):
    cx, cy = center_2d.x, center_2d.y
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
        _draw_lines(shader, lines, color, width=width)


def _draw_diamond_2d(shader, center_2d, radius, color, fill=False, width=2.0):
    cx, cy = center_2d.x, center_2d.y
    r = radius
    if fill:
        tris = [
            (cx, cy + r), (cx + r, cy), (cx, cy - r),
            (cx, cy + r), (cx, cy - r), (cx - r, cy),
        ]
        batch = batch_for_shader(shader, 'TRIS', {"pos": tris})
        shader.uniform_float("color", color)
        batch.draw(shader)
    else:
        lines = [
            (cx, cy + r), (cx + r, cy),
            (cx + r, cy), (cx, cy - r),
            (cx, cy - r), (cx - r, cy),
            (cx - r, cy), (cx, cy + r),
        ]
        _draw_lines(shader, lines, color, width=width)


def _draw_circle_2d(shader, center_2d, radius, color, segments=24, width=1.5):
    cx, cy = center_2d.x, center_2d.y
    lines = []
    step = (2.0 * math.pi) / segments
    for i in range(segments):
        a0 = i * step
        a1 = (i + 1) * step
        lines.append((cx + radius * math.cos(a0), cy + radius * math.sin(a0)))
        lines.append((cx + radius * math.cos(a1), cy + radius * math.sin(a1)))
    _draw_lines(shader, lines, color, width=width)


def _clip_infinite_line_to_rect(p1, p2, w, h):
    """Clip infinite 2D line passing through p1 and p2 to [0, w] x [0, h]."""
    d = p2 - p1
    if d.length < 1e-6 or w <= 0 or h <= 0:
        return None
    dx, dy = d.x, d.y
    t_vals = []
    eps = 1e-9

    if abs(dx) > eps:
        for bx in (0.0, float(w)):
            t = (bx - p1.x) / dx
            y = p1.y + t * dy
            if -1e-4 <= y <= h + 1e-4:
                t_vals.append((t, (bx, max(0.0, min(float(h), y)))))

    if abs(dy) > eps:
        for by in (0.0, float(h)):
            t = (by - p1.y) / dy
            x = p1.x + t * dx
            if -1e-4 <= x <= w + 1e-4:
                t_vals.append((t, (max(0.0, min(float(w), x)), by)))

    if len(t_vals) < 2:
        return None

    t_vals.sort(key=lambda item: item[0])
    return t_vals[0][1], t_vals[-1][1]


# ---------------------------------------------------------------------------
# Core Geometry & Plane Math (Headlessly Testable)
# ---------------------------------------------------------------------------

def compute_slice_plane_world(region, rv3d, p1_2d, p2_2d, depth_ref, snap_co_world=None):
    """Compute world-space (plane_co, plane_no) from a 2D viewport line."""
    if p1_2d is None or p2_2d is None:
        return None, None
    if (p2_2d - p1_2d).length < 1.0:
        return None, None

    ref = snap_co_world if snap_co_world is not None else depth_ref
    pt1 = region_2d_to_location_3d(region, rv3d, p1_2d, ref)
    pt2 = region_2d_to_location_3d(region, rv3d, p2_2d, ref)
    view_ray = region_2d_to_vector_3d(region, rv3d, p1_2d)
    if view_ray.length < 1e-9:
        return None, None
    view_ray = view_ray.normalized()

    line_3d = pt2 - pt1
    cross = line_3d.cross(view_ray)
    if cross.length < 1e-9:
        return None, None

    plane_no_world = cross.normalized()
    plane_co_world = snap_co_world.copy() if snap_co_world is not None else pt1
    return plane_co_world, plane_no_world


def world_plane_to_local(obj, plane_co_world, plane_no_world):
    """Transform world plane (co, no) into obj local space.

    Normal transforms via transpose of linear 3x3 world matrix so non-uniform
    scaling preserves the plane equation (M p - M c) . n = (p - c) . (M^T n) = 0.
    """
    mat_inv = obj.matrix_world.inverted()
    plane_co_local = mat_inv @ plane_co_world
    plane_no_local = obj.matrix_world.to_3x3().transposed() @ plane_no_world
    if plane_no_local.length > 1e-12:
        plane_no_local.normalize()
    return plane_co_local, plane_no_local


def determine_selection_scope(edit_objects):
    """Return 'FACES', 'EDGES', or 'ALL' following MODO's 'nothing selected = all selected'."""
    total_sel_faces = 0
    total_sel_edges = 0
    for obj in edit_objects:
        if obj is None or obj.type != 'MESH':
            continue
        bm = bmesh.from_edit_mesh(obj.data)
        total_sel_faces += sum(1 for f in bm.faces if not f.hide and f.select)
        total_sel_edges += sum(1 for e in bm.edges if not e.hide and e.select)

    if total_sel_faces > 0:
        return 'FACES'
    if total_sel_edges > 0:
        return 'EDGES'
    return 'ALL'


def execute_slice_on_edit_objects(edit_objects, plane_co_world, plane_no_world, dist=1e-5):
    """Execute bisect_plane across edit_objects respecting MODO selection scope."""
    scope = determine_selection_scope(edit_objects)
    cut_count = 0

    for obj in edit_objects:
        if obj is None or obj.type != 'MESH':
            continue
        bm = bmesh.from_edit_mesh(obj.data)

        if scope == 'FACES':
            faces = [f for f in bm.faces if not f.hide and f.select]
            if not faces:
                continue
            edges = list({e for f in faces for e in f.edges if not e.hide})
            verts = list({v for f in faces for v in f.verts if not v.hide})
            geom = verts + edges + faces
            sel_edges_before = {e for e in bm.edges if e.select}
        elif scope == 'EDGES':
            edges = [e for e in bm.edges if not e.hide and e.select]
            if not edges:
                continue
            verts = list({v for e in edges for v in e.verts if not v.hide})
            geom = verts + edges
        else:  # 'ALL'
            faces = [f for f in bm.faces if not f.hide]
            edges = [e for e in bm.edges if not e.hide]
            verts = [v for v in bm.verts if not v.hide]
            geom = verts + edges + faces

        if not geom:
            continue

        p_co_local, p_no_local = world_plane_to_local(obj, plane_co_world, plane_no_world)
        if p_no_local.length < 1e-9:
            continue

        res = bmesh.ops.bisect_plane(
            bm,
            geom=geom,
            dist=dist,
            plane_co=p_co_local,
            plane_no=p_no_local,
            clear_outer=False,
            clear_inner=False,
        )
        geom_cut = res.get("geom_cut", [])
        cut_count += len(geom_cut)

        # Preserve scope cleanly so multi-slice ('SPACE') stays in the exact same mode
        if scope == 'ALL':
            for f in bm.faces:
                f.select = False
            for e in bm.edges:
                e.select = False
            for v in bm.verts:
                v.select = False
            bm.select_flush_mode()
        elif scope == 'FACES':
            for g in res.get("geom", []):
                if isinstance(g, bmesh.types.BMFace) and g.is_valid:
                    g.select = True
                    for e in g.edges:
                        e.select = True
                    for v in g.verts:
                        v.select = True
        elif scope == 'EDGES':
            for f in bm.faces:
                f.select = False
            for g in res.get("geom", []):
                if isinstance(g, (bmesh.types.BMVert, bmesh.types.BMEdge)) and g.is_valid:
                    g.select = True
            for e in bm.edges:
                if e.select:
                    for v in e.verts:
                        v.select = True

        bm.normal_update()
        bmesh.update_edit_mesh(obj.data, loop_triangles=True, destructive=True)

    return cut_count, scope


# ---------------------------------------------------------------------------
# Preferences
# ---------------------------------------------------------------------------

class ModoSlicePreferences(bpy.types.AddonPreferences):
    bl_idname = __name__

    enable_alt_k: bpy.props.BoolProperty(
        name="Enable Alt+K shortcut in Edit Mesh",
        default=True,
        update=lambda self, ctx: _refresh_keymaps(),
    )
    snap_radius: bpy.props.IntProperty(
        name="Snap Radius (px)",
        description="Pixel distance threshold for vertex, midpoint, and 3D cursor snapping",
        default=22,
        min=6,
        max=60,
    )

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "enable_alt_k")
        layout.prop(self, "snap_radius")
        col = layout.column(align=True)
        col.label(text="Tool Shortcuts:")
        col.label(text="  Click / Drag: place or move line or endpoints")
        col.label(text="  V / H / F: Vertical / Horizontal / Free")
        col.label(text="  Ctrl (drag): snap angle every 15°")
        col.label(text="  S / M: toggle Snap / Midpoint Snap")
        col.label(text="  G: grab & move line without holding LMB")
        col.label(text="  Enter: confirm cut | Space: cut and continue | Esc/RMB: exit")


def _get_prefs():
    addon = bpy.context.preferences.addons.get(__name__)
    return addon.preferences if addon else None


# ---------------------------------------------------------------------------
# Modal Operator: MODO_OT_slice
# ---------------------------------------------------------------------------

class MODO_OT_slice(bpy.types.Operator):
    bl_idname = "modo.slice"
    bl_label = "MODO Slice"
    bl_description = "Place a slice line in the 3D Viewport, align with snapping, and confirm with Enter"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return (
            context.mode == 'EDIT_MESH'
            and context.area is not None
            and context.area.type == 'VIEW_3D'
        )

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def invoke(self, context, event):
        global _ACTIVE_MODAL_OP
        if _ACTIVE_MODAL_OP is not None:
            self.report({'WARNING'}, "MODO Slice is already active")
            return {'CANCELLED'}

        if not self.poll(context):
            return {'CANCELLED'}

        self._region = context.region
        self._rv3d = context.region_data
        self._area = context.area
        if self._region is None or self._rv3d is None:
            return {'CANCELLED'}

        prefs = _get_prefs()
        self.snap_radius = prefs.snap_radius if prefs else 22

        # State
        self.has_line = False
        self.p1_2d = None
        self.p2_2d = None
        self.p1_3d = None
        self.p2_3d = None
        self.orientation_lock = 'FREE'  # 'FREE' | 'VERTICAL' | 'HORIZONTAL'
        self.drag_mode = 'NONE'  # 'NONE' | 'DRAW_PENDING' | 'DRAW' | 'MOVE_P1' | 'MOVE_P2' | 'MOVE_LINE' | 'GRAB_LINE'
        self.hover_target = 'NONE'  # 'NONE' | 'P1' | 'P2' | 'MID' | 'LINE'
        self.snap_enabled = True
        self.snap_midpoints = False
        self.locked_snap_3d = None
        self.active_snap_2d = None
        self.active_snap_kind = None
        self.cuts_applied = 0

        # Drag internals
        self._press_mouse = None
        self._drag_start_mouse = None
        self._drag_start_p1 = None
        self._drag_start_p2 = None
        self._last_mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        self._last_persp_matrix = self._rv3d.perspective_matrix.copy()

        # Caches
        self.edit_objects = []
        self.scope = 'ALL'
        self.depth_ref = Vector((0.0, 0.0, 0.0))
        self.snap_verts_3d = []
        self.snap_midpoints_3d = []
        self.snap_cursor_3d = []
        self.snap_targets_2d = []
        self.preview_faces_world = []
        self.preview_edges_world = []
        self.preview_lines_3d = []
        self.preview_points_3d = []

        self._rebuild_cache(context)

        self._handle_3d = _register_draw_handler(
            bpy.types.SpaceView3D, self._draw_callback_3d, (context,), 'POST_VIEW'
        )
        self._handle_2d = _register_draw_handler(
            bpy.types.SpaceView3D, self._draw_callback_2d, (context,), 'POST_PIXEL'
        )
        _ACTIVE_MODAL_OP = self

        context.window.cursor_modal_set('CROSSHAIR')
        self._update_header(context)
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def _cleanup(self, context):
        global _ACTIVE_MODAL_OP
        if getattr(self, "_handle_3d", None) is not None:
            _remove_draw_handler(self._handle_3d)
            self._handle_3d = None
        if getattr(self, "_handle_2d", None) is not None:
            _remove_draw_handler(self._handle_2d)
            self._handle_2d = None
        if context and context.window:
            try:
                context.window.cursor_modal_restore()
            except Exception:
                pass
        if context and context.area:
            try:
                context.area.header_text_set(None)
                context.area.tag_redraw()
            except Exception:
                pass
        if _ACTIVE_MODAL_OP is self:
            _ACTIVE_MODAL_OP = None

    # ------------------------------------------------------------------
    # Cache & Projection
    # ------------------------------------------------------------------

    def _rebuild_cache(self, context):
        objs = [
            o for o in context.objects_in_mode_unique_data
            if o is not None and o.type == 'MESH'
        ]
        if not objs and context.edit_object and context.edit_object.type == 'MESH':
            objs = [context.edit_object]
        self.edit_objects = objs
        self.scope = determine_selection_scope(self.edit_objects)

        self.snap_verts_3d = []
        self.snap_midpoints_3d = []
        self.snap_cursor_3d = [(context.scene.cursor.location.copy(), 'CURSOR')]
        self.preview_faces_world = []
        self.preview_edges_world = []

        bb_min = Vector((float('inf'), float('inf'), float('inf')))
        bb_max = Vector((float('-inf'), float('-inf'), float('-inf')))
        has_bb = False

        max_preview_faces = 25000
        max_extra_verts = 30000

        edit_data_ptrs = set()
        for obj in self.edit_objects:
            edit_data_ptrs.add(obj.data)
            mw = obj.matrix_world
            bm = bmesh.from_edit_mesh(obj.data)

            for v in bm.verts:
                if v.hide:
                    continue
                wco = mw @ v.co
                self.snap_verts_3d.append((wco, 'VERT'))

            for e in bm.edges:
                if e.hide:
                    continue
                w0 = mw @ e.verts[0].co
                w1 = mw @ e.verts[1].co
                self.snap_midpoints_3d.append(((w0 + w1) * 0.5, 'MID'))
                if self.scope == 'EDGES' and e.select:
                    self.preview_edges_world.append((w0, w1))
                    for p in (w0, w1):
                        bb_min.x = min(bb_min.x, p.x)
                        bb_min.y = min(bb_min.y, p.y)
                        bb_min.z = min(bb_min.z, p.z)
                        bb_max.x = max(bb_max.x, p.x)
                        bb_max.y = max(bb_max.y, p.y)
                        bb_max.z = max(bb_max.z, p.z)
                        has_bb = True

            if self.scope in ('ALL', 'FACES'):
                for f in bm.faces:
                    if f.hide:
                        continue
                    if self.scope == 'FACES' and not f.select:
                        continue
                    pts = tuple(mw @ v.co for v in f.verts)
                    if len(self.preview_faces_world) < max_preview_faces:
                        self.preview_faces_world.append(pts)
                    for p in pts:
                        bb_min.x = min(bb_min.x, p.x)
                        bb_min.y = min(bb_min.y, p.y)
                        bb_min.z = min(bb_min.z, p.z)
                        bb_max.x = max(bb_max.x, p.x)
                        bb_max.y = max(bb_max.y, p.y)
                        bb_max.z = max(bb_max.z, p.z)
                        has_bb = True

        # Background visible mesh vertices for snapping (capped)
        extra_count = 0
        for obj in context.visible_objects:
            if obj.type != 'MESH' or obj.data in edit_data_ptrs:
                continue
            mw = obj.matrix_world
            for v in obj.data.vertices:
                if extra_count >= max_extra_verts:
                    break
                self.snap_verts_3d.append((mw @ v.co, 'VERT'))
                extra_count += 1
            if extra_count >= max_extra_verts:
                break

        if has_bb:
            self.depth_ref = (bb_min + bb_max) * 0.5
        elif self.edit_objects:
            self.depth_ref = self.edit_objects[0].matrix_world.translation.copy()
        else:
            self.depth_ref = Vector((0.0, 0.0, 0.0))

        self._project_snap_targets()

    def _project_snap_targets(self):
        region = self._region
        rv3d = self._rv3d
        if region is None or rv3d is None:
            self.snap_targets_2d = []
            return

        w, h = region.width, region.height
        projected = []
        sources = [self.snap_verts_3d, self.snap_cursor_3d]
        if self.snap_midpoints:
            sources.append(self.snap_midpoints_3d)

        for src in sources:
            for co_3d, kind in src:
                co_2d = location_3d_to_region_2d(region, rv3d, co_3d)
                if co_2d is not None and -40.0 <= co_2d.x <= w + 40.0 and -40.0 <= co_2d.y <= h + 40.0:
                    projected.append((co_2d, co_3d, kind))

        self.snap_targets_2d = projected

    def _sync_3d_anchors_from_2d(self):
        if not self.has_line or self.p1_2d is None or self.p2_2d is None:
            return
        ref = self.locked_snap_3d if self.locked_snap_3d is not None else self.depth_ref
        self.p1_3d = region_2d_to_location_3d(self._region, self._rv3d, self.p1_2d, ref)
        self.p2_3d = region_2d_to_location_3d(self._region, self._rv3d, self.p2_2d, ref)
        self._last_persp_matrix = self._rv3d.perspective_matrix.copy()

    def _sync_2d_from_3d_if_view_changed(self):
        rv3d = self._rv3d
        region = self._region
        if rv3d is None or region is None:
            return False
        if rv3d.perspective_matrix == self._last_persp_matrix:
            return False

        self._last_persp_matrix = rv3d.perspective_matrix.copy()
        self._project_snap_targets()

        if self.has_line and self.p1_3d is not None and self.p2_3d is not None:
            p1_new = location_3d_to_region_2d(region, rv3d, self.p1_3d)
            p2_new = location_3d_to_region_2d(region, rv3d, self.p2_3d)
            if p1_new is not None and p2_new is not None and (p2_new - p1_new).length >= 1.0:
                self.p1_2d = p1_new
                self.p2_2d = p2_new
                if self.orientation_lock == 'VERTICAL':
                    mid = (self.p1_2d + self.p2_2d) * 0.5
                    half = max(130.0, (self.p2_2d - self.p1_2d).length * 0.5)
                    self.p1_2d = Vector((mid.x, mid.y - half))
                    self.p2_2d = Vector((mid.x, mid.y + half))
                elif self.orientation_lock == 'HORIZONTAL':
                    mid = (self.p1_2d + self.p2_2d) * 0.5
                    half = max(130.0, (self.p2_2d - self.p1_2d).length * 0.5)
                    self.p1_2d = Vector((mid.x - half, mid.y))
                    self.p2_2d = Vector((mid.x + half, mid.y))

            if self.locked_snap_3d is not None:
                s2d = location_3d_to_region_2d(region, rv3d, self.locked_snap_3d)
                self.active_snap_2d = s2d
            else:
                self.active_snap_2d = None

            self._compute_preview_geometry()
        return True

    def _compute_preview_geometry(self):
        self.preview_lines_3d = []
        self.preview_points_3d = []
        if not self.has_line or self.p1_2d is None or self.p2_2d is None:
            return

        plane_co, plane_no = compute_slice_plane_world(
            self._region,
            self._rv3d,
            self.p1_2d,
            self.p2_2d,
            self.depth_ref,
            snap_co_world=self.locked_snap_3d,
        )
        if plane_co is None:
            return

        eps = 1e-6
        pts_out = self.preview_points_3d
        lines_out = self.preview_lines_3d

        if self.scope == 'EDGES':
            for a, b in self.preview_edges_world:
                da = (a - plane_co).dot(plane_no)
                db = (b - plane_co).dot(plane_no)
                if abs(da) <= eps and abs(db) <= eps:
                    lines_out.append(a)
                    lines_out.append(b)
                    pts_out.append(a)
                    pts_out.append(b)
                elif abs(da) <= eps:
                    pts_out.append(a)
                elif abs(db) <= eps:
                    pts_out.append(b)
                elif (da > 0.0 and db < 0.0) or (da < 0.0 and db > 0.0):
                    t = da / (da - db)
                    pts_out.append(a.lerp(b, t))
            return

        for poly in self.preview_faces_world:
            n = len(poly)
            if n < 3:
                continue
            dists = [(p - plane_co).dot(plane_no) for p in poly]
            min_d = min(dists)
            max_d = max(dists)
            if max_d < -eps or min_d > eps:
                continue

            hits = []
            for i in range(n):
                j = (i + 1) % n
                pa, pb = poly[i], poly[j]
                da, db = dists[i], dists[j]
                if abs(da) <= eps:
                    hits.append(pa)
                if (da > eps and db < -eps) or (da < -eps and db > eps):
                    t = da / (da - db)
                    hits.append(pa.lerp(pb, t))

            # Deduplicate nearby hits on vertices
            unique_hits = []
            for h in hits:
                if not any((h - u).length < 1e-5 for u in unique_hits):
                    unique_hits.append(h)

            if len(unique_hits) < 2:
                continue

            if len(unique_hits) == 2:
                lines_out.append(unique_hits[0])
                lines_out.append(unique_hits[1])
                pts_out.append(unique_hits[0])
                pts_out.append(unique_hits[1])
            else:
                # Order hits along dominant intersection direction in polygon plane
                f_no = (poly[1] - poly[0]).cross(poly[2] - poly[0])
                tangent = plane_no.cross(f_no)
                if tangent.length < 1e-8:
                    tangent = unique_hits[-1] - unique_hits[0]
                if tangent.length > 1e-8:
                    tangent.normalize()
                    origin = unique_hits[0]
                    unique_hits.sort(key=lambda p: (p - origin).dot(tangent))
                for k in range(0, len(unique_hits) - 1, 2):
                    lines_out.append(unique_hits[k])
                    lines_out.append(unique_hits[k + 1])
                pts_out.extend(unique_hits)

    # ------------------------------------------------------------------
    # Snapping & Hit-testing Helpers
    # ------------------------------------------------------------------

    def _find_snap_target(self, mouse_2d):
        if not self.snap_enabled or mouse_2d is None:
            return None
        best = None
        best_dist = float(self.snap_radius)
        for co_2d, co_3d, kind in self.snap_targets_2d:
            d = (co_2d - mouse_2d).length
            if d <= best_dist:
                best_dist = d
                best = (co_2d, co_3d, kind)
        return best

    def _point_to_infinite_line_distance(self, pt, a, b):
        d = b - a
        length = d.length
        if length < 1e-6:
            return (pt - a).length
        u = d / length
        v = pt - a
        return abs(u.x * v.y - u.y * v.x)

    def _update_hover(self, mouse_2d):
        if not self.has_line or self.p1_2d is None or self.p2_2d is None:
            self.hover_target = 'NONE'
            return
        mid = (self.p1_2d + self.p2_2d) * 0.5
        if (mouse_2d - mid).length <= 14.0:
            self.hover_target = 'MID'
        elif (mouse_2d - self.p1_2d).length <= 14.0:
            self.hover_target = 'P1'
        elif (mouse_2d - self.p2_2d).length <= 14.0:
            self.hover_target = 'P2'
        elif self._point_to_infinite_line_distance(mouse_2d, self.p1_2d, self.p2_2d) <= 18.0:
            self.hover_target = 'LINE'
        else:
            self.hover_target = 'NONE'

    def _constrain_endpoint(self, anchor_2d, target_2d, ctrl_held):
        delta = target_2d - anchor_2d
        if delta.length < 1e-5:
            return target_2d.copy()
        if self.orientation_lock == 'VERTICAL':
            return Vector((anchor_2d.x, target_2d.y))
        if self.orientation_lock == 'HORIZONTAL':
            return Vector((target_2d.x, anchor_2d.y))
        if ctrl_held:
            angle = math.atan2(delta.y, delta.x)
            step = math.radians(15.0)
            snapped_angle = round(angle / step) * step
            dist = delta.length
            return Vector((
                anchor_2d.x + dist * math.cos(snapped_angle),
                anchor_2d.y + dist * math.sin(snapped_angle),
            ))
        return target_2d.copy()

    def _move_line_parallel_to_mouse(self, base_p1, base_p2, delta_2d, mouse_2d):
        line_vec = base_p2 - base_p1
        length = line_vec.length
        if length < 1.0:
            return
        u = line_vec / length
        n = Vector((-u.y, u.x))
        candidate_mid = (base_p1 + base_p2) * 0.5 + delta_2d

        snap = self._find_snap_target(mouse_2d)
        if snap is not None:
            s_2d, s_3d, s_kind = snap
            offset = (s_2d - candidate_mid).dot(n)
            mid = candidate_mid + n * offset
            self.p1_2d = mid - u * (length * 0.5)
            self.p2_2d = mid + u * (length * 0.5)
            self.locked_snap_3d = s_3d.copy()
            self.active_snap_2d = s_2d.copy()
            self.active_snap_kind = s_kind
        else:
            self.p1_2d = base_p1 + delta_2d
            self.p2_2d = base_p2 + delta_2d
            self.locked_snap_3d = None
            self.active_snap_2d = None
            self.active_snap_kind = None

        self._sync_3d_anchors_from_2d()
        self._compute_preview_geometry()

    def _shift_existing_line_through_point(self, mouse_2d):
        line_vec = self.p2_2d - self.p1_2d
        length = line_vec.length
        if length < 1.0:
            return
        u = line_vec / length
        snap = self._find_snap_target(mouse_2d)
        if snap is not None:
            s_2d, s_3d, s_kind = snap
            target = s_2d
            self.locked_snap_3d = s_3d.copy()
            self.active_snap_2d = s_2d.copy()
            self.active_snap_kind = s_kind
        else:
            target = mouse_2d
            self.locked_snap_3d = None
            self.active_snap_2d = None
            self.active_snap_kind = None

        self.p1_2d = target - u * (length * 0.5)
        self.p2_2d = target + u * (length * 0.5)
        self._sync_3d_anchors_from_2d()
        self._compute_preview_geometry()

    def _spawn_line_at(self, center_2d, mode):
        snap = self._find_snap_target(center_2d)
        if snap is not None:
            s_2d, s_3d, s_kind = snap
            c = s_2d.copy()
            self.locked_snap_3d = s_3d.copy()
            self.active_snap_2d = s_2d.copy()
            self.active_snap_kind = s_kind
        else:
            c = center_2d.copy()
            self.locked_snap_3d = None
            self.active_snap_2d = None
            self.active_snap_kind = None

        half = 130.0
        if mode == 'HORIZONTAL':
            self.p1_2d = Vector((c.x - half, c.y))
            self.p2_2d = Vector((c.x + half, c.y))
        else:
            self.p1_2d = Vector((c.x, c.y - half))
            self.p2_2d = Vector((c.x, c.y + half))

        self.has_line = True
        self._sync_3d_anchors_from_2d()
        self._compute_preview_geometry()

    def _apply_orientation_lock(self, lock_mode, mouse_2d):
        self.orientation_lock = lock_mode
        if lock_mode == 'FREE':
            return
        if not self.has_line:
            self._spawn_line_at(mouse_2d, lock_mode)
            return

        mid = (self.p1_2d + self.p2_2d) * 0.5
        if self.active_snap_2d is not None:
            mid = self.active_snap_2d.copy()
        half = max(130.0, (self.p2_2d - self.p1_2d).length * 0.5)
        if lock_mode == 'VERTICAL':
            self.p1_2d = Vector((mid.x, mid.y - half))
            self.p2_2d = Vector((mid.x, mid.y + half))
        else:
            self.p1_2d = Vector((mid.x - half, mid.y))
            self.p2_2d = Vector((mid.x + half, mid.y))
        self._sync_3d_anchors_from_2d()
        self._compute_preview_geometry()

    # ------------------------------------------------------------------
    # Cut Execution
    # ------------------------------------------------------------------

    def _perform_cut(self, context):
        if not self.has_line or self.p1_2d is None or self.p2_2d is None:
            return 0, self.scope

        plane_co, plane_no = compute_slice_plane_world(
            self._region,
            self._rv3d,
            self.p1_2d,
            self.p2_2d,
            self.depth_ref,
            snap_co_world=self.locked_snap_3d,
        )
        if plane_co is None:
            return 0, self.scope

        return execute_slice_on_edit_objects(self.edit_objects, plane_co, plane_no)

    # ------------------------------------------------------------------
    # Modal Event Loop
    # ------------------------------------------------------------------

    def modal(self, context, event):
        if context.area != self._area or context.mode != 'EDIT_MESH':
            self._cleanup(context)
            return {'FINISHED'} if self.cuts_applied > 0 else {'CANCELLED'}

        # Navigation pass-through (Blender middle-mouse / wheel / trackpad / MODO Alt+Mouse)
        nav_types = {
            'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE',
            'TRACKPADPAN', 'TRACKPADZOOM', 'MOUSEROTATE',
            'NDOF_MOTION', 'NDOF_BUTTON_MENU', 'NDOF_BUTTON_FIT',
        }
        if event.type in nav_types or (event.alt and event.type in {'LEFTMOUSE', 'RIGHTMOUSE', 'MOUSEMOVE'}):
            return {'PASS_THROUGH'}

        # Sync 3D anchors if viewport camera/zoom/pan changed
        if self._sync_2d_from_3d_if_view_changed():
            self._area.tag_redraw()

        mouse_2d = Vector((event.mouse_region_x, event.mouse_region_y))
        self._last_mouse = mouse_2d

        # Cancel / Exit
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            if self.drag_mode == 'GRAB_LINE':
                self.p1_2d = self._drag_start_p1.copy()
                self.p2_2d = self._drag_start_p2.copy()
                self.drag_mode = 'NONE'
                self._sync_3d_anchors_from_2d()
                self._compute_preview_geometry()
                self._update_header(context)
                self._area.tag_redraw()
                return {'RUNNING_MODAL'}
            self._cleanup(context)
            return {'FINISHED'} if self.cuts_applied > 0 else {'CANCELLED'}

        # Confirm final cut (Enter)
        if event.type in {'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
            if self.has_line:
                cut_count, _scope = self._perform_cut(context)
                self._cleanup(context)
                self.report({'INFO'}, f"MODO Slice: cut applied ({cut_count} elements)")
                return {'FINISHED'}
            self._cleanup(context)
            return {'FINISHED'} if self.cuts_applied > 0 else {'CANCELLED'}

        # Multi-slice (Space): apply cut, push undo, keep line active
        if event.type == 'SPACE' and event.value == 'PRESS':
            if self.has_line:
                bpy.ops.ed.undo_push(message="MODO Slice Step")
                cut_count, _scope = self._perform_cut(context)
                self.cuts_applied += 1
                self._rebuild_cache(context)
                self._compute_preview_geometry()
                self.report({'INFO'}, f"MODO Slice #{self.cuts_applied}: {cut_count} elements cut")
                self._update_header(context)
                self._area.tag_redraw()
            return {'RUNNING_MODAL'}

        # Keyboard toggles
        if event.value == 'PRESS':
            if event.type == 'V':
                self._apply_orientation_lock('VERTICAL', mouse_2d)
                self._update_header(context)
                self._area.tag_redraw()
                return {'RUNNING_MODAL'}
            if event.type == 'H':
                self._apply_orientation_lock('HORIZONTAL', mouse_2d)
                self._update_header(context)
                self._area.tag_redraw()
                return {'RUNNING_MODAL'}
            if event.type == 'F':
                self._apply_orientation_lock('FREE', mouse_2d)
                self._update_header(context)
                self._area.tag_redraw()
                return {'RUNNING_MODAL'}
            if event.type == 'S':
                self.snap_enabled = not self.snap_enabled
                if not self.snap_enabled:
                    self.locked_snap_3d = None
                    self.active_snap_2d = None
                    self.active_snap_kind = None
                self._update_header(context)
                self._area.tag_redraw()
                return {'RUNNING_MODAL'}
            if event.type == 'M':
                self.snap_midpoints = not self.snap_midpoints
                self._project_snap_targets()
                self._update_header(context)
                self._area.tag_redraw()
                return {'RUNNING_MODAL'}
            if event.type == 'G' and self.has_line:
                if self.drag_mode == 'GRAB_LINE':
                    self.drag_mode = 'NONE'
                else:
                    self.drag_mode = 'GRAB_LINE'
                    self._drag_start_mouse = mouse_2d.copy()
                    self._drag_start_p1 = self.p1_2d.copy()
                    self._drag_start_p2 = self.p2_2d.copy()
                self._update_header(context)
                self._area.tag_redraw()
                return {'RUNNING_MODAL'}

        # Left mouse press
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            if self.drag_mode == 'GRAB_LINE':
                self.drag_mode = 'NONE'
                self._update_header(context)
                self._area.tag_redraw()
                return {'RUNNING_MODAL'}

            if self.has_line:
                mid = (self.p1_2d + self.p2_2d) * 0.5
                if (mouse_2d - mid).length <= 14.0:
                    self.drag_mode = 'MOVE_LINE'
                    self._drag_start_mouse = mouse_2d.copy()
                    self._drag_start_p1 = self.p1_2d.copy()
                    self._drag_start_p2 = self.p2_2d.copy()
                    return {'RUNNING_MODAL'}
                if (mouse_2d - self.p1_2d).length <= 14.0:
                    self.drag_mode = 'MOVE_P1'
                    self.orientation_lock = 'FREE'
                    self._drag_start_mouse = mouse_2d.copy()
                    self._update_header(context)
                    return {'RUNNING_MODAL'}
                if (mouse_2d - self.p2_2d).length <= 14.0:
                    self.drag_mode = 'MOVE_P2'
                    self.orientation_lock = 'FREE'
                    self._drag_start_mouse = mouse_2d.copy()
                    self._update_header(context)
                    return {'RUNNING_MODAL'}
                if self._point_to_infinite_line_distance(mouse_2d, self.p1_2d, self.p2_2d) <= 18.0:
                    self.drag_mode = 'MOVE_LINE'
                    self._drag_start_mouse = mouse_2d.copy()
                    self._drag_start_p1 = self.p1_2d.copy()
                    self._drag_start_p2 = self.p2_2d.copy()
                    return {'RUNNING_MODAL'}

                if event.shift:
                    bpy.ops.ed.undo_push(message="MODO Slice Step")
                    cut_count, _scope = self._perform_cut(context)
                    self.cuts_applied += 1
                    self._rebuild_cache(context)
                    self.report({'INFO'}, f"MODO Slice #{self.cuts_applied}: {cut_count} elements cut")

            self.drag_mode = 'DRAW_PENDING'
            self._press_mouse = mouse_2d.copy()
            return {'RUNNING_MODAL'}

        # Left mouse release
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            if self.drag_mode == 'DRAW_PENDING':
                if not self.has_line:
                    self.orientation_lock = 'VERTICAL'
                    self._spawn_line_at(mouse_2d, 'VERTICAL')
                else:
                    self._shift_existing_line_through_point(mouse_2d)
            self.drag_mode = 'NONE'
            self._update_hover(mouse_2d)
            self._update_header(context)
            self._area.tag_redraw()
            return {'RUNNING_MODAL'}

        # Mouse movement
        if event.type == 'MOUSEMOVE':
            if self.drag_mode == 'DRAW_PENDING':
                if (mouse_2d - self._press_mouse).length >= 6.0:
                    self.drag_mode = 'DRAW'
                    snap_start = self._find_snap_target(self._press_mouse)
                    if snap_start is not None:
                        self.p1_2d = snap_start[0].copy()
                        self.locked_snap_3d = snap_start[1].copy()
                        self.active_snap_2d = snap_start[0].copy()
                        self.active_snap_kind = snap_start[2]
                    else:
                        self.p1_2d = self._press_mouse.copy()
                        self.locked_snap_3d = None
                        self.active_snap_2d = None
                        self.active_snap_kind = None
                    self.p2_2d = mouse_2d.copy()
                    self.has_line = True
                else:
                    return {'RUNNING_MODAL'}

            if self.drag_mode == 'DRAW':
                snap_end = self._find_snap_target(mouse_2d)
                if snap_end is not None:
                    raw_target = snap_end[0]
                    self.locked_snap_3d = snap_end[1].copy()
                    self.active_snap_2d = snap_end[0].copy()
                    self.active_snap_kind = snap_end[2]
                else:
                    raw_target = mouse_2d
                    self.locked_snap_3d = None
                    self.active_snap_2d = None
                    self.active_snap_kind = None
                self.p2_2d = self._constrain_endpoint(self.p1_2d, raw_target, event.ctrl)
                self._sync_3d_anchors_from_2d()
                self._compute_preview_geometry()
                self._area.tag_redraw()
                return {'RUNNING_MODAL'}

            if self.drag_mode == 'MOVE_P1':
                snap = self._find_snap_target(mouse_2d)
                if snap is not None:
                    raw_target = snap[0]
                    self.locked_snap_3d = snap[1].copy()
                    self.active_snap_2d = snap[0].copy()
                    self.active_snap_kind = snap[2]
                else:
                    raw_target = mouse_2d
                    self.locked_snap_3d = None
                    self.active_snap_2d = None
                    self.active_snap_kind = None
                self.p1_2d = self._constrain_endpoint(self.p2_2d, raw_target, event.ctrl)
                self._sync_3d_anchors_from_2d()
                self._compute_preview_geometry()
                self._area.tag_redraw()
                return {'RUNNING_MODAL'}

            if self.drag_mode == 'MOVE_P2':
                snap = self._find_snap_target(mouse_2d)
                if snap is not None:
                    raw_target = snap[0]
                    self.locked_snap_3d = snap[1].copy()
                    self.active_snap_2d = snap[0].copy()
                    self.active_snap_kind = snap[2]
                else:
                    raw_target = mouse_2d
                    self.locked_snap_3d = None
                    self.active_snap_2d = None
                    self.active_snap_kind = None
                self.p2_2d = self._constrain_endpoint(self.p1_2d, raw_target, event.ctrl)
                self._sync_3d_anchors_from_2d()
                self._compute_preview_geometry()
                self._area.tag_redraw()
                return {'RUNNING_MODAL'}

            if self.drag_mode in {'MOVE_LINE', 'GRAB_LINE'}:
                delta = mouse_2d - self._drag_start_mouse
                self._move_line_parallel_to_mouse(
                    self._drag_start_p1, self._drag_start_p2, delta, mouse_2d
                )
                self._area.tag_redraw()
                return {'RUNNING_MODAL'}

            # Idle hover update + snap preview hint
            self._update_hover(mouse_2d)
            if not self.has_line:
                snap = self._find_snap_target(mouse_2d)
                if snap is not None:
                    self.active_snap_2d = snap[0]
                    self.active_snap_kind = snap[2]
                else:
                    self.active_snap_2d = None
                    self.active_snap_kind = None
            self._area.tag_redraw()

        return {'RUNNING_MODAL'}

    # ------------------------------------------------------------------
    # Header & GPU Overlays
    # ------------------------------------------------------------------

    def _update_header(self, context):
        if not context or not context.area:
            return
        scope_lbl = {
            'ALL': 'All (no sel.)',
            'FACES': 'Selected Faces',
            'EDGES': 'Selected Edges',
        }.get(self.scope, self.scope)
        lock_lbl = {
            'FREE': 'Free',
            'VERTICAL': 'Vertical',
            'HORIZONTAL': 'Horizontal',
        }.get(self.orientation_lock, self.orientation_lock)
        snap_lbl = "ON" if self.snap_enabled else "OFF"
        mid_lbl = "ON" if self.snap_midpoints else "OFF"
        context.area.header_text_set(
            f"MODO Slice | Scope: {scope_lbl} | Axis: {lock_lbl} [V/H/F] | "
            f"Snap: {snap_lbl} [S] (Mid: {mid_lbl} [M]) | G: Move | Enter: Cut | "
            f"Space: Cut+Continue | Esc: Exit"
        )

    def _draw_callback_3d(self, context):
        if context.area != self._area:
            return
        if not self.has_line or (not self.preview_lines_3d and not self.preview_points_3d):
            return

        shader = get_uniform_shader()
        if shader is None:
            return

        gpu.state.blend_set('ALPHA')
        prev_depth = gpu.state.depth_test_get()
        gpu.state.depth_test_set('NONE')
        try:
            if self.preview_lines_3d:
                _draw_lines(shader, self.preview_lines_3d, (0.15, 0.90, 1.0, 0.92), width=2.2)
            if self.preview_points_3d:
                _draw_points(shader, self.preview_points_3d, (0.20, 0.95, 1.0, 0.95), size=6.0)
        finally:
            gpu.state.depth_test_set(prev_depth)
            gpu.state.blend_set('NONE')

    def _draw_callback_2d(self, context):
        if context.area != self._area:
            return
        region = self._region
        if region is None:
            return

        shader = get_uniform_shader()
        if shader is None:
            return

        gpu.state.blend_set('ALPHA')
        try:
            if self.has_line and self.p1_2d is not None and self.p2_2d is not None:
                clipped = _clip_infinite_line_to_rect(
                    self.p1_2d, self.p2_2d, region.width, region.height
                )
                if clipped is not None:
                    _draw_lines(shader, [clipped[0], clipped[1]], (1.0, 0.55, 0.10, 0.45), width=1.5)

                # Active slice segment
                seg_col = (1.0, 0.85, 0.30, 1.0) if self.hover_target == 'LINE' else (1.0, 0.70, 0.18, 0.95)
                _draw_lines(
                    shader,
                    [(self.p1_2d.x, self.p1_2d.y), (self.p2_2d.x, self.p2_2d.y)],
                    seg_col,
                    width=2.5,
                )

                # Endpoint handles
                for tag, pt in (('P1', self.p1_2d), ('P2', self.p2_2d)):
                    is_hov = (self.hover_target == tag) or (
                        (tag == 'P1' and self.drag_mode == 'MOVE_P1')
                        or (tag == 'P2' and self.drag_mode == 'MOVE_P2')
                    )
                    fill_col = (1.0, 0.95, 0.45, 0.95) if is_hov else (1.0, 0.65, 0.12, 0.85)
                    _draw_square_2d(shader, pt, 6.0 if is_hov else 5.0, fill_col, fill=True)
                    _draw_square_2d(shader, pt, 6.0 if is_hov else 5.0, (0.08, 0.08, 0.08, 0.95), fill=False, width=1.2)

                # Center diamond handle
                mid = (self.p1_2d + self.p2_2d) * 0.5
                mid_hov = (self.hover_target == 'MID') or (self.drag_mode in {'MOVE_LINE', 'GRAB_LINE'})
                mid_col = (1.0, 0.95, 0.45, 0.95) if mid_hov else (1.0, 0.78, 0.25, 0.90)
                _draw_diamond_2d(shader, mid, 8.0 if mid_hov else 6.5, mid_col, fill=True)
                _draw_diamond_2d(shader, mid, 8.0 if mid_hov else 6.5, (0.08, 0.08, 0.08, 0.95), fill=False, width=1.2)

            # Snap indicator
            if self.active_snap_2d is not None:
                snap_col = (1.0, 0.92, 0.20, 0.98)
                _draw_diamond_2d(shader, self.active_snap_2d, 9.0, snap_col, fill=False, width=2.0)
                _draw_circle_2d(shader, self.active_snap_2d, 13.0, (1.0, 0.92, 0.20, 0.55), width=1.5)

            # Bottom HUD text
            font_id = 0
            blf.size(font_id, 13)
            blf.color(font_id, 0.95, 0.95, 0.95, 0.95)
            scope_txt = {'ALL': 'All', 'FACES': 'Sel. Faces', 'EDGES': 'Sel. Edges'}.get(self.scope, self.scope)
            lock_txt = {'FREE': 'Free', 'VERTICAL': 'Vertical [V]', 'HORIZONTAL': 'Horizontal [H]'}.get(
                self.orientation_lock, self.orientation_lock
            )
            snap_txt = f"Snap: {'ON' if self.snap_enabled else 'OFF'} [S]"
            if not self.has_line:
                hud = (
                    f"MODO Slice ({scope_txt}) | Click: Vertical line | Drag: draw | "
                    f"V/H: Vert/Horiz | {snap_txt} | Esc: Exit"
                )
            else:
                hud = (
                    f"MODO Slice ({scope_txt}) | Axis: {lock_txt} | {snap_txt} | "
                    f"Enter: Cut | Space: Cut & Continue ({self.cuts_applied}) | G: Move | Esc: Exit"
                )
            blf.position(font_id, 20, 22, 0)
            blf.draw(font_id, hud)

            if self.active_snap_2d is not None and self.active_snap_kind:
                blf.size(font_id, 11)
                blf.color(font_id, 1.0, 0.94, 0.30, 0.98)
                blf.position(font_id, self.active_snap_2d.x + 14, self.active_snap_2d.y + 10, 0)
                blf.draw(font_id, self.active_snap_kind)
        finally:
            gpu.state.blend_set('NONE')


# ---------------------------------------------------------------------------
# Sidebar Panel (N-Panel > MODO)
# ---------------------------------------------------------------------------

class VIEW3D_PT_modo_slice_panel(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "MODO"
    bl_label = "MODO Slice"

    def draw_header(self, context):
        iv = _icon()
        if iv:
            self.layout.label(text="", icon_value=iv)

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        row = col.row(align=True)
        row.scale_y = 1.4
        iv = _icon()
        if iv:
            row.operator(MODO_OT_slice.bl_idname, text="Slice (Alt+K)", icon_value=iv)
        else:
            row.operator(MODO_OT_slice.bl_idname, text="Slice (Alt+K)", icon='MOD_LINEART')

        if context.mode != 'EDIT_MESH':
            col.label(text="Enter Edit Mode to use Slice", icon='INFO')

        box = layout.box()
        bcol = box.column(align=True)
        bcol.label(text="Quick Controls:")
        bcol.label(text="• Click: vertical line / move line")
        bcol.label(text="• Drag: draw free line")
        bcol.label(text="• V / H / F: Vertical / Horiz. / Free")
        bcol.label(text="• S / M: Vertex / Midpoint Snap")
        bcol.label(text="• G: Move line | Enter: Cut")
        bcol.label(text="• Space: Cut and continue")


# ---------------------------------------------------------------------------
# Keymap & Registration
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

    prefs = _get_prefs()
    kc = wm.keyconfigs.addon
    km = kc.keymaps.get("Mesh")
    if km is None or km.space_type != 'EMPTY':
        km = kc.keymaps.new(name="Mesh", space_type='EMPTY')

    for kmi in list(km.keymap_items):
        if kmi.idname == MODO_OT_slice.bl_idname:
            km.keymap_items.remove(kmi)

    if prefs is None or prefs.enable_alt_k:
        kmi = km.keymap_items.new(MODO_OT_slice.bl_idname, type='K', value='PRESS', alt=True)
        addon_keymaps.append((km, kmi))


def _refresh_keymaps():
    _install_keymaps()


classes = (
    ModoSlicePreferences,
    MODO_OT_slice,
    VIEW3D_PT_modo_slice_panel,
)


def register():
    _icon()
    for cls in classes:
        bpy.utils.register_class(cls)
    _install_keymaps()


def unregister():
    global _preview
    _remove_all_draw_handlers()
    _clear_keymaps()
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None


if __name__ == "__main__":
    register()
