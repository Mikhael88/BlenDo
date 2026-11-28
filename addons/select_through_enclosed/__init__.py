bl_info = {
    "name": "Select Through Enclosed (Box / Circle / Lasso)",
    "author": "Michele Faccoli",
    "version": (1, 0, 0),
    "blender": (5, 0, 0),
    "location": "3D Viewport > Shift + Alt + Middle Mouse (add Ctrl to deselect)",
    "description": "Select-through selection that adds only the elements fully inside the drawn area",
    "category": "3D View",
}

import math
import os
import bpy
import bmesh
import gpu
import bpy.utils.previews
from gpu_extras.batch import batch_for_shader


# ---------------------------------------------------------------------------
# 2D geometry (selection area)
# ---------------------------------------------------------------------------

def _point_in_box(x, y, xmin, xmax, ymin, ymax):
    return xmin <= x <= xmax and ymin <= y <= ymax


def _point_in_circle(x, y, cx, cy, r_sq):
    dx = x - cx
    dy = y - cy
    return (dx * dx + dy * dy) <= r_sq


def _point_in_polygon(x, y, poly, bbox):
    """Ray-casting point-in-polygon with a bounding-box pre-check."""
    if x < bbox[0] or x > bbox[1] or y < bbox[2] or y > bbox[3]:
        return False
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def _build_point_tester(shape, box_bounds=None, circle=None, lasso=None):
    """Return a test(x, y) -> bool function for the current shape."""
    if shape == 'BOX':
        xmin, xmax, ymin, ymax = box_bounds
        return lambda x, y: _point_in_box(x, y, xmin, xmax, ymin, ymax)
    if shape == 'CIRCLE':
        cx, cy, radius = circle
        r_sq = radius * radius
        return lambda x, y: _point_in_circle(x, y, cx, cy, r_sq)
    if shape == 'LASSO':
        if not lasso or len(lasso) < 3:
            return lambda x, y: False
        xs = [p[0] for p in lasso]
        ys = [p[1] for p in lasso]
        bbox = (min(xs), max(xs), min(ys), max(ys))
        return lambda x, y: _point_in_polygon(x, y, lasso, bbox)
    return lambda x, y: False


# ---------------------------------------------------------------------------
# Projection 3D -> 2D and selection (Edit Mode & Object Mode)
# ---------------------------------------------------------------------------

def _project_local_to_2d(mvp, co, half_w, half_h):
    """Project a local 3D coordinate to region pixels (None if behind the camera)."""
    x = mvp[0][0] * co[0] + mvp[0][1] * co[1] + mvp[0][2] * co[2] + mvp[0][3]
    y = mvp[1][0] * co[0] + mvp[1][1] * co[1] + mvp[1][2] * co[2] + mvp[1][3]
    w = mvp[3][0] * co[0] + mvp[3][1] * co[1] + mvp[3][2] * co[2] + mvp[3][3]
    if w <= 0.0:
        return None
    inv_w = 1.0 / w
    return (x * inv_w + 1.0) * half_w, (y * inv_w + 1.0) * half_h


def apply_select_through_enclosed(context, persp_mat, region_w, region_h, point_in_area,
                                  deselect=False):
    """Add (or remove, when deselect=True) all elements fully inside the area."""
    half_w = region_w * 0.5
    half_h = region_h * 0.5
    target = not deselect
    changed = False

    if context.mode == 'EDIT_MESH':
        sel_vert, sel_edge, sel_face = context.tool_settings.mesh_select_mode
        objs = context.objects_in_mode_unique_data

        for obj in objs:
            if obj.type != 'MESH':
                continue
            bm = bmesh.from_edit_mesh(obj.data)
            bm.verts.index_update()
            mvp = persp_mat @ obj.matrix_world

            # Project each visible vertex only once
            v_in = [False] * len(bm.verts)
            for idx, v in enumerate(bm.verts):
                if v.hide:
                    continue
                pt = _project_local_to_2d(mvp, v.co, half_w, half_h)
                if pt is not None and point_in_area(pt[0], pt[1]):
                    v_in[idx] = True

            obj_changed = False

            if sel_vert:
                for idx, v in enumerate(bm.verts):
                    if v_in[idx] and v.select != target:
                        v.select = target
                        obj_changed = True

            if sel_edge:
                for e in bm.edges:
                    if e.hide or e.select == target:
                        continue
                    if v_in[e.verts[0].index] and v_in[e.verts[1].index]:
                        e.select = target
                        obj_changed = True

            if sel_face:
                for f in bm.faces:
                    if f.hide or f.select == target:
                        continue
                    if all(v_in[v.index] for v in f.verts):
                        f.select = target
                        obj_changed = True

            if obj_changed:
                bm.select_flush_mode()
                bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
                changed = True

    elif context.mode == 'OBJECT':
        view_layer = context.view_layer
        for obj in context.visible_objects:
            if obj.hide_select or obj.select_get(view_layer=view_layer) == target:
                continue
            mvp = persp_mat @ obj.matrix_world
            # An object is fully inside if all 8 bound_box corners are inside
            all_inside = True
            for corner in obj.bound_box:
                pt = _project_local_to_2d(mvp, corner, half_w, half_h)
                if pt is None or not point_in_area(pt[0], pt[1]):
                    all_inside = False
                    break
            if all_inside:
                obj.select_set(target, view_layer=view_layer)
                changed = True

    return changed


# ---------------------------------------------------------------------------
# Overlay GPU (Box / Circle / Lasso)
# ---------------------------------------------------------------------------

def _draw_overlay(self, context):
    if context.area != self._area:
        return

    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    gpu.state.line_width_set(1.5)

    if self._deselect:
        fill_color = (1.0, 0.35, 0.35, 0.14)
        line_color = (1.0, 0.6, 0.6, 0.90)
    else:
        fill_color = (0.35, 0.65, 1.0, 0.14)
        line_color = (0.55, 0.82, 1.0, 0.90)

    if self._shape == 'BOX':
        x0, y0 = self._start_pos
        x1, y1 = self._cur_pos
        coords = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        tris = [(x0, y0), (x1, y0), (x1, y1), (x0, y0), (x1, y1), (x0, y1)]

        shader.bind()
        shader.uniform_float("color", fill_color)
        batch_for_shader(shader, 'TRIS', {"pos": tris}).draw(shader)

        shader.uniform_float("color", line_color)
        batch_for_shader(shader, 'LINE_LOOP', {"pos": coords}).draw(shader)

    elif self._shape == 'CIRCLE':
        cx, cy = self._cur_pos
        r = self._radius
        segs = 48
        ring = [
            (cx + r * math.cos(2.0 * math.pi * i / segs),
             cy + r * math.sin(2.0 * math.pi * i / segs))
            for i in range(segs)
        ]
        fan = [(cx, cy)] + ring + [ring[0]]

        shader.bind()
        shader.uniform_float("color", fill_color)
        batch_for_shader(shader, 'TRI_FAN', {"pos": fan}).draw(shader)

        shader.uniform_float("color", line_color)
        batch_for_shader(shader, 'LINE_LOOP', {"pos": ring}).draw(shader)

    elif self._shape == 'LASSO':
        if len(self._lasso_pts) >= 2:
            shader.bind()
            shader.uniform_float("color", line_color)
            batch_for_shader(shader, 'LINE_LOOP', {"pos": self._lasso_pts}).draw(shader)

    gpu.state.line_width_set(1.0)
    gpu.state.blend_set('NONE')


# ---------------------------------------------------------------------------
# Modal operator
# ---------------------------------------------------------------------------

def _detect_active_select_shape(context):
    """Read the active toolbar tool (falls back to BOX)."""
    tool = context.workspace.tools.from_space_view3d_mode(context.mode, create=False)
    idname = tool.idname if tool else ""
    if idname == 'builtin.select_circle':
        return 'CIRCLE', tool
    if idname == 'builtin.select_lasso':
        return 'LASSO', tool
    return 'BOX', tool


class VIEW3D_OT_select_through_enclosed(bpy.types.Operator):
    """Select through (Box/Circle/Lasso), keeping only elements fully inside the area"""
    bl_idname = "view3d.select_through_enclosed"
    bl_label = "Select Through Enclosed"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return (
            context.area is not None
            and context.area.type == 'VIEW_3D'
            and context.region is not None
            and context.region_data is not None
            and context.mode in {'EDIT_MESH', 'OBJECT'}
        )

    def _cleanup(self, context):
        if self._draw_handle is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._draw_handle, 'WINDOW')
            self._draw_handle = None
        if self._area is not None:
            self._area.tag_redraw()

    def _run_circle_step(self, context):
        tester = _build_point_tester(
            'CIRCLE',
            circle=(self._cur_pos[0], self._cur_pos[1], self._radius),
        )
        apply_select_through_enclosed(
            context,
            context.region_data.perspective_matrix,
            context.region.width,
            context.region.height,
            tester,
            deselect=self._deselect,
        )

    def invoke(self, context, event):
        self._area = context.area
        self._shape, tool = _detect_active_select_shape(context)
        self._start_pos = (event.mouse_region_x, event.mouse_region_y)
        self._cur_pos = self._start_pos
        self._lasso_pts = [self._start_pos]
        self._radius = 50.0
        self._draw_handle = None
        self._deselect = bool(event.ctrl)

        if self._shape == 'CIRCLE' and tool is not None:
            try:
                props = tool.operator_properties("view3d.select_circle")
                if props and props.radius > 0:
                    self._radius = float(props.radius)
            except Exception:
                pass
            self._run_circle_step(context)

        self._draw_handle = bpy.types.SpaceView3D.draw_handler_add(
            _draw_overlay, (self, context), 'WINDOW', 'POST_PIXEL'
        )
        context.window_manager.modal_handler_add(self)
        self._area.tag_redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type in {'RIGHTMOUSE', 'ESC'}:
            self._cleanup(context)
            return {'CANCELLED'} if self._shape != 'CIRCLE' else {'FINISHED'}

        if event.type == 'MOUSEMOVE':
            pos = (event.mouse_region_x, event.mouse_region_y)
            self._cur_pos = pos

            if self._shape == 'LASSO':
                lx, ly = self._lasso_pts[-1]
                if (pos[0] - lx) ** 2 + (pos[1] - ly) ** 2 >= 16:  # min 4px
                    self._lasso_pts.append(pos)
            elif self._shape == 'CIRCLE':
                self._run_circle_step(context)

            self._area.tag_redraw()
            return {'RUNNING_MODAL'}

        if self._shape == 'CIRCLE':
            if event.type in {'WHEELUPMOUSE', 'RIGHT_BRACKET'} and event.value == 'PRESS':
                self._radius = min(500.0, self._radius + 6.0)
                self._area.tag_redraw()
                return {'RUNNING_MODAL'}
            if event.type in {'WHEELDOWNMOUSE', 'LEFT_BRACKET'} and event.value == 'PRESS':
                self._radius = max(5.0, self._radius - 6.0)
                self._area.tag_redraw()
                return {'RUNNING_MODAL'}

        if event.type == 'MIDDLEMOUSE' and event.value == 'RELEASE':
            if self._shape == 'BOX':
                x0, y0 = self._start_pos
                x1, y1 = self._cur_pos
                tester = _build_point_tester(
                    'BOX',
                    box_bounds=(min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)),
                )
                apply_select_through_enclosed(
                    context,
                    context.region_data.perspective_matrix,
                    context.region.width,
                    context.region.height,
                    tester,
                    deselect=self._deselect,
                )
            elif self._shape == 'LASSO':
                tester = _build_point_tester('LASSO', lasso=self._lasso_pts)
                apply_select_through_enclosed(
                    context,
                    context.region_data.perspective_matrix,
                    context.region.width,
                    context.region.height,
                    tester,
                    deselect=self._deselect,
                )

            self._cleanup(context)
            return {'FINISHED'}

        return {'RUNNING_MODAL'}


# ---------------------------------------------------------------------------
# Sidebar panel
# ---------------------------------------------------------------------------

class VIEW3D_PT_select_through_enclosed(bpy.types.Panel):
    bl_label = "Select Through Enclosed"
    bl_idname = "VIEW3D_PT_select_through_enclosed"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Select"

    @classmethod
    def poll(cls, context):
        return context.mode in {'OBJECT', 'EDIT_MESH'}

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        col.label(text="Shift + Alt + Middle Mouse drag")
        col.label(text="Adds only elements fully inside the area")
        col.label(text="Ctrl + Shift + Alt + Middle Mouse drag: deselects instead")
        col.label(text="Shape follows the active tool: Box, Circle or Lasso")
        col.separator()
        col.label(text="Circle: mouse wheel or [ ] to resize")


# ---------------------------------------------------------------------------
# Registration & keymap (Shift + Alt + MMB)
# ---------------------------------------------------------------------------

_preview = None


def _icon():
    global _preview
    if _preview is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        _preview = bpy.utils.previews.new()
        try:
            _preview.load("main", path, 'IMAGE')
        except Exception:
            pass
    return _preview["main"].icon_id if "main" in _preview else 0


_addon_keymaps = []


def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    bpy.utils.register_class(VIEW3D_OT_select_through_enclosed)
    bpy.utils.register_class(VIEW3D_PT_select_through_enclosed)
    _icon()

    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon if wm else None
    if kc is not None:
        km = kc.keymaps.new(name='3D View', space_type='VIEW_3D')
        kmi = km.keymap_items.new(
            VIEW3D_OT_select_through_enclosed.bl_idname,
            type='MIDDLEMOUSE',
            value='PRESS',
            shift=True,
            alt=True,
        )
        _addon_keymaps.append((km, kmi))

        kmi = km.keymap_items.new(
            VIEW3D_OT_select_through_enclosed.bl_idname,
            type='MIDDLEMOUSE',
            value='PRESS',
            shift=True,
            alt=True,
            ctrl=True,
        )
        _addon_keymaps.append((km, kmi))


def unregister():
    global _preview
    for km, kmi in _addon_keymaps:
        km.keymap_items.remove(kmi)
    _addon_keymaps.clear()

    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None

    bpy.utils.unregister_class(VIEW3D_PT_select_through_enclosed)
    bpy.utils.unregister_class(VIEW3D_OT_select_through_enclosed)


if __name__ == "__main__":
    register()
