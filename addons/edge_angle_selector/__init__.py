bl_info = {
    "name": "Edge Angle Selector (Live)",
    "author": "Michele Faccoli, Andrea",
    "version": (1, 1, 0),
    "blender": (5, 0, 0),
    "location": "3D Viewport > Sidebar > Mesh Cleaner > Edge Angle",
    "description": "Select mesh edges by dihedral angle with a live threshold slider.",
    "category": "Mesh",
}

import os

import bpy
import bmesh
import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed
from math import degrees, acos

# -------------------------
# Icon
# -------------------------

_preview = None


def _load_icon():
    global _preview
    path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
    if not os.path.isfile(path):
        return
    _preview = bpy.utils.previews.new()
    _preview.load("main", path, 'IMAGE')


def _icon():
    return _preview["main"].icon_id if _preview else 0


# -------------------------
# Core logic
# -------------------------

def _select_edges_by_angle(obj, threshold_deg: float, mode: str = 'GREATER', include_boundary: bool = False, only_selected_faces: bool = False):
    if bpy.context.object != obj:
        bpy.context.view_layer.objects.active = obj
    if obj.mode != 'EDIT':
        bpy.ops.object.mode_set(mode='EDIT')

    bm = bmesh.from_edit_mesh(obj.data)
    bm.faces.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.normal_update()

    for e in bm.edges:
        e.select = False

    thr = float(threshold_deg)
    mode_greater = (mode == 'GREATER')

    for e in bm.edges:
        lf = e.link_faces
        n_faces = len(lf)

        if n_faces == 2:
            f1, f2 = lf[0], lf[1]
            if only_selected_faces and (not f1.select or not f2.select):
                continue

            n1 = f1.normal
            n2 = f2.normal
            dot = max(-1.0, min(1.0, n1.dot(n2)))
            ang = degrees(acos(dot))  # 0..180 degrees

            pick = (ang >= thr) if mode_greater else (ang <= thr)
            if pick:
                e.select = True

        elif n_faces == 1:
            if include_boundary:
                ang = 180.0
                pick = (ang >= thr) if mode_greater else (ang <= thr)
                if pick:
                    e.select = True
        else:
            continue

    bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)


# -------------------------
# Properties with live update
# -------------------------

def _update_live_selection(self, context):
    try:
        settings = context.scene.edge_angle_selector
        if not settings.live_enable:
            return
        obj = context.view_layer.objects.active
        if not obj or obj.type != 'MESH' or obj.mode != 'EDIT':
            return
        # IMPORTANT: threshold property is an ANGLE → stored in radians.
        _select_edges_by_angle(
            obj,
            threshold_deg=degrees(settings.threshold_rad),
            mode=settings.mode,
            include_boundary=settings.include_boundary,
            only_selected_faces=settings.only_selected_faces
        )
    except Exception:
        pass


class EdgeAngleSelectorSettings(bpy.types.PropertyGroup):
    mode: bpy.props.EnumProperty(
        name="Rule",
        description="Selection rule applied to the threshold",
        items=(
            ('GREATER', "≥ Threshold", "Select edges whose angle is greater than or equal to the threshold"),
            ('LESS', "≤ Threshold", "Select edges whose angle is less than or equal to the threshold"),
        ),
        default='GREATER',
        update=_update_live_selection
    )

    threshold_rad: bpy.props.FloatProperty(
        name="Angle",
        description="Dihedral angle threshold between two adjacent faces",
        default=30.0 * 3.141592653589793 / 180.0,
        min=0.0, max=3.141592653589793,
        subtype='ANGLE',
        update=_update_live_selection
    )

    include_boundary: bpy.props.BoolProperty(
        name="Include Boundary Edges",
        description="Treat open boundary edges (one face) as 180° so they match the threshold",
        default=False,
        update=_update_live_selection
    )

    only_selected_faces: bpy.props.BoolProperty(
        name="Only Edges Between Selected Faces",
        description="Restrict selection to edges shared by two currently selected faces",
        default=False,
        update=_update_live_selection
    )

    live_enable: bpy.props.BoolProperty(
        name="Live Selection",
        description="Re-run the edge selection whenever a setting changes",
        default=True
    )


# -------------------------
# Operators
# -------------------------

class EAS_OT_select_now(bpy.types.Operator):
    """Select edges matching the current threshold settings"""
    bl_idname = "eas.select_edges_by_angle_now"
    bl_label = "Select Now"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.view_layer.objects.active
        return obj is not None and obj.type == 'MESH' and obj.mode == 'EDIT'

    def execute(self, context):
        obj = context.view_layer.objects.active
        if not obj or obj.type != 'MESH' or obj.mode != 'EDIT':
            self.report({'WARNING'}, "Switch to Edit Mode on a mesh object first")
            return {'CANCELLED'}
        s = context.scene.edge_angle_selector
        _select_edges_by_angle(
            obj,
            threshold_deg=degrees(s.threshold_rad),
            mode=s.mode,
            include_boundary=s.include_boundary,
            only_selected_faces=s.only_selected_faces
        )
        self.report({'INFO'}, "Edge selection updated")
        return {'FINISHED'}


class EAS_OT_clear_selection(bpy.types.Operator):
    """Deselect all edges, keeping vertex and face selection"""
    bl_idname = "eas.clear_edge_selection"
    bl_label = "Clear Edge Selection"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.view_layer.objects.active
        return obj is not None and obj.type == 'MESH' and obj.mode == 'EDIT'

    def execute(self, context):
        obj = context.view_layer.objects.active
        if not obj or obj.type != 'MESH' or obj.mode != 'EDIT':
            self.report({'WARNING'}, "Switch to Edit Mode on a mesh object first")
            return {'CANCELLED'}
        bm = bmesh.from_edit_mesh(obj.data)
        for e in bm.edges:
            e.select = False
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
        return {'FINISHED'}


# -------------------------
# UI
# -------------------------

class EAS_PT_panel(bpy.types.Panel):
    bl_label = "Edge Angle"
    bl_idname = "EAS_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Mesh Cleaner"

    @classmethod
    def poll(cls, context):
        obj = context.view_layer.objects.active
        return obj is not None and obj.type == 'MESH'

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        layout = self.layout
        s = context.scene.edge_angle_selector

        col = layout.column(align=True)
        col.prop(s, "live_enable", toggle=True)
        col.separator()
        col.prop(s, "mode")
        col.prop(s, "threshold_rad")
        col.separator()
        col.prop(s, "include_boundary")
        col.prop(s, "only_selected_faces")

        row = layout.row(align=True)
        row.operator("eas.select_edges_by_angle_now", text="Select Now",
                     icon='SELECT_EXTEND')
        row.operator("eas.clear_edge_selection", text="Clear", icon='X')


# -------------------------
# Registration
# -------------------------

classes = (
    EdgeAngleSelectorSettings,
    EAS_OT_select_now,
    EAS_OT_clear_selection,
    EAS_PT_panel,
)


def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    global _preview
    _preview = None
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.edge_angle_selector = bpy.props.PointerProperty(
        type=EdgeAngleSelectorSettings)
    _load_icon()


def unregister():
    global _preview
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None
    del bpy.types.Scene.edge_angle_selector
    for c in reversed(classes):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()
