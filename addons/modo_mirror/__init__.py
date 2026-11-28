bl_info = {
    "name": "MODO-style Mirror Tool",
    "author": "Michele Faccoli",
    "version": (1, 1, 0),
    "blender": (5, 0, 0),
    "location": "3D Viewport > Mesh context menu (Edit Mode)",
    "description": "Duplicates and mirrors the selected mesh elements along one axis, MODO style",
    "category": "Mesh",
}

import os

import bpy
import bpy.utils.previews

_preview = None


def _icon():
    """Custom add-on icon id, or 0 when the icon is unavailable."""
    global _preview
    if _preview is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        _preview = bpy.utils.previews.new()
        _preview.load("main", path, 'IMAGE')
    return _preview["main"].icon_id


def _draw_operator(layout):
    """Add the mirror entry with the custom icon, falling back to the built-in one."""
    icon_value = _icon()
    if icon_value:
        layout.operator("mesh.modo_style_mirror", icon_value=icon_value)
    else:
        layout.operator("mesh.modo_style_mirror", icon="MOD_MIRROR")


class MESH_OT_modo_style_mirror(bpy.types.Operator):
    bl_idname = "mesh.modo_style_mirror"
    bl_label = "Mirror Selection (MODO-style)"
    bl_description = "Duplicate the selection and mirror it along the chosen axis"
    bl_options = {'REGISTER', 'UNDO'}

    axis: bpy.props.EnumProperty(
        name="Axis",
        description="Axis used to mirror the duplicated geometry",
        items=[
            ('X', "X", "Mirror along the X axis"),
            ('Y', "Y", "Mirror along the Y axis"),
            ('Z', "Z", "Mirror along the Z axis"),
        ],
        default='X',
    )

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj is not None and obj.type == 'MESH' and context.mode == 'EDIT_MESH'

    def draw(self, context):
        layout = self.layout
        icon_value = _icon()
        if icon_value:
            layout.label(text="Mirror Selection", icon_value=icon_value)
        else:
            layout.label(text="Mirror Selection", icon="MOD_MIRROR")
        layout.row(align=True).prop(self, "axis", expand=True)
        layout.label(text="Mirrors around the current pivot point", icon="INFO")
        layout.label(text="Use the 3D Cursor pivot to mirror across the origin")

    def execute(self, context):
        axis = self.axis
        axis_flags = {
            'X': (True, False, False),
            'Y': (False, True, False),
            'Z': (False, False, True),
        }

        bpy.ops.mesh.duplicate()
        bpy.ops.transform.mirror(orient_type='GLOBAL', constraint_axis=axis_flags[axis])
        bpy.ops.mesh.remove_doubles(threshold=0.0001)

        self.report({'INFO'}, "Mirrored the selection along %s" % axis)
        return {'FINISHED'}

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)


def draw_mirror_in_context_menu(self, context):
    if context.mode != 'EDIT_MESH':
        return
    self.layout.separator()
    _draw_operator(self.layout)


classes = (
    MESH_OT_modo_style_mirror,
)


def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    for cls in classes:
        bpy.utils.register_class(cls)
    _icon()
    bpy.types.VIEW3D_MT_edit_mesh_context_menu.append(draw_mirror_in_context_menu)


def unregister():
    bpy.types.VIEW3D_MT_edit_mesh_context_menu.remove(draw_mirror_in_context_menu)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    global _preview
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None


if __name__ == "__main__":
    register()
