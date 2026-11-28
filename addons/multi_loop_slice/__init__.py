bl_info = {
    "name": "Multi Curved Loop Cut",
    "author": "Michele Faccoli",
    "version": (1, 0, 0),
    "blender": (5, 0, 0),
    "location": "3D View > Sidebar (N) > Multi Loop",
    "description": "Inserts loops across several selected edge rings while preserving curvature",
    "category": "Mesh",
}

import os

import bpy
import bmesh
import bpy.utils.previews
from bpy.props import IntProperty, FloatProperty, EnumProperty, BoolProperty

FALLOFF_ITEMS = [
    ("SMOOTH", "Smooth", ""),
    ("SPHERE", "Sphere", ""),
    ("ROOT", "Root", ""),
    ("INVERSE_SQUARE", "Inverse Square", ""),
    ("LINEAR", "Linear", ""),
    ("SHARP", "Sharp", ""),
]

_preview = None


def _icon():
    """Lazily load the add-on icon; returns 0 when unavailable (e.g. headless)."""
    global _preview
    if _preview is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        try:
            pcoll = bpy.utils.previews.new()
            pcoll.load("main", path, 'IMAGE')
        except Exception:
            return 0
        _preview = pcoll
    return _preview["main"].icon_id


class MCL_OT_multi_curved_loopcut(bpy.types.Operator):
    bl_idname = "mesh.multi_curved_loopcut"
    bl_label = "Multi Curved Loop Cut"
    bl_description = "Insert curved loops across all selected edge rings"
    bl_options = {'REGISTER', 'UNDO'}

    cuts: IntProperty(
        name="Cuts",
        description="Number of loops to insert on each edge ring",
        default=1, min=1, max=64
    )
    factor: FloatProperty(
        name="Position",
        description="Loop position between the two borders (0 = one side, 1 = the other, 0.5 = center)",
        default=0.5, min=0.0, max=1.0
    )
    smooth: FloatProperty(
        name="Curvature",
        description="Smoothing amount used to preserve curvature",
        default=1.0, min=0.0, max=2.0
    )
    smooth_falloff: EnumProperty(
        name="Falloff",
        description="Falloff curve applied to the smoothing",
        items=FALLOFF_ITEMS,
        default="SMOOTH"
    )
    respect_sharp: BoolProperty(
        name="Respect Edge Sharp",
        description="Skip edges marked as sharp (non-smooth) when cutting",
        default=False
    )

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and obj.type == 'MESH' and obj.mode == 'EDIT'

    def execute(self, context):
        obj = context.active_object
        if obj is None or obj.type != 'MESH' or obj.mode != 'EDIT':
            self.report({'WARNING'}, "Select a mesh in Edit Mode first.")
            return {'CANCELLED'}

        me = obj.data
        bm = bmesh.from_edit_mesh(me)

        # Require edge selection mode.
        if not context.tool_settings.mesh_select_mode[1]:
            self.report({'WARNING'}, "Switch to Edge select mode (2) and select edge rings, not loops.")
            return {'CANCELLED'}

        sel_edges = [e for e in bm.edges if e.select]
        if not sel_edges:
            self.report({'WARNING'}, "No edges selected.")
            return {'CANCELLED'}

        # Optionally skip sharp edges.
        if self.respect_sharp:
            filtered = [e for e in sel_edges if e.smooth]
            if filtered:
                sel_edges = filtered

        # edge_percents positions the cuts at 'factor' along every selected edge.
        edge_percents = {e: self.factor for e in sel_edges}

        try:
            bmesh.ops.subdivide_edges(
                bm,
                edges=sel_edges,
                cuts=self.cuts,
                use_grid_fill=False,
                smooth=self.smooth,
                smooth_falloff=self.smooth_falloff,
                edge_percents=edge_percents,
                use_smooth_even=False
            )
        except Exception as ex:
            self.report({'ERROR'}, f"subdivide_edges failed: {ex}")
            return {'CANCELLED'}

        bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)
        return {'FINISHED'}


class MCL_PT_panel(bpy.types.Panel):
    bl_label = "Multi Loop (Curved)"
    bl_idname = "MCL_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Multi Loop'

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and obj.type == 'MESH' and obj.mode == "EDIT"

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        layout = self.layout
        box = layout.box()
        col = box.column(align=True)
        col.label(text="Select edge rings: Alt+Ctrl+Click", icon='INFO')
        col.label(text="Edge select mode is required.")
        col.operator("mesh.multi_curved_loopcut", text="Multi Curved Loop Cut",
                     icon_value=_icon())


classes = (MCL_OT_multi_curved_loopcut, MCL_PT_panel)


def menu_func(self, context):
    self.layout.operator(MCL_OT_multi_curved_loopcut.bl_idname,
                         text="Multi Curved Loop Cut", icon_value=_icon())


def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.VIEW3D_MT_edit_mesh_edges.append(menu_func)


def unregister():
    bpy.types.VIEW3D_MT_edit_mesh_edges.remove(menu_func)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
    global _preview
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None


if __name__ == "__main__":
    register()
