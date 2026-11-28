bl_info = {
    "name": "Multires Hotkeys",
    "author": "Michele Faccoli, Andrea",
    "version": (1, 1, 0),
    "blender": (5, 0, 0),
    "location": "Sculpt Mode > Sidebar > Multires",
    "description": "Switch Multires Sculpt levels and subdivide with D / Shift+D / Ctrl+D",
    "category": "Sculpt",
}

import os

import bpy
import bpy.utils.previews

_preview = None


def _icon():
    if _preview is None:
        return 0
    return _preview["main"].icon_id


def get_sculpt_level(mod):
    # Blender 5.x renamed sculpt_level to sculpt_levels.
    return getattr(mod, "sculpt_levels", getattr(mod, "sculpt_level", 0))


def set_sculpt_level(mod, value):
    if hasattr(mod, "sculpt_levels"):
        mod.sculpt_levels = value
    else:
        mod.sculpt_level = value


def get_multires(obj):
    if not obj or obj.type != 'MESH':
        return None
    for mod in obj.modifiers:
        if mod.type == 'MULTIRES':
            return mod
    return None


class MULTIRES_OT_level_up(bpy.types.Operator):
    bl_idname = "multires.level_up"
    bl_label = "Increase Multires Level"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        obj = context.active_object
        mod = get_multires(obj)
        if mod:
            level = get_sculpt_level(mod)
            if level < mod.total_levels:
                set_sculpt_level(mod, level + 1)
        return {'FINISHED'}


class MULTIRES_OT_level_down(bpy.types.Operator):
    bl_idname = "multires.level_down"
    bl_label = "Decrease Multires Level"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        obj = context.active_object
        mod = get_multires(obj)
        if mod:
            level = get_sculpt_level(mod)
            if level > 0:
                set_sculpt_level(mod, level - 1)
        return {'FINISHED'}


class MULTIRES_OT_ctx_subdivide(bpy.types.Operator):
    bl_idname = "object.multires_ctx_subdivide"
    bl_label = "Multires Subdivide"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        obj = context.object
        mod = get_multires(obj)
        if not mod:
            self.report({'WARNING'}, "No Multires modifier found")
            return {'CANCELLED'}
        current_mode = obj.mode
        bpy.ops.object.mode_set(mode='OBJECT', toggle=False)
        bpy.ops.object.multires_subdivide(modifier=mod.name)
        bpy.ops.object.mode_set(mode=current_mode, toggle=False)
        return {'FINISHED'}


class VIEW3D_PT_multires_hotkeys(bpy.types.Panel):
    bl_label = "Multires"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Multires"

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        layout = self.layout
        mod = get_multires(context.object)
        if not mod:
            layout.label(text="No Multires modifier", icon='ERROR')
            return
        layout.label(text="Level %d / %d" % (get_sculpt_level(mod), mod.total_levels))
        col = layout.column(align=True)
        col.operator("multires.level_up", text="Level Up", icon_value=_icon())
        col.operator("multires.level_down", text="Level Down", icon_value=_icon())
        col.operator("object.multires_ctx_subdivide", text="Subdivide",
                     icon_value=_icon())


addon_keymaps = []


def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    global _preview
    bpy.utils.register_class(MULTIRES_OT_level_up)
    bpy.utils.register_class(MULTIRES_OT_level_down)
    bpy.utils.register_class(MULTIRES_OT_ctx_subdivide)
    bpy.utils.register_class(VIEW3D_PT_multires_hotkeys)

    if _preview is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if os.path.isfile(path):
            _preview = bpy.utils.previews.new()
            _preview.load("main", path, 'IMAGE')

    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        km = kc.keymaps.new(name="Sculpt", space_type='VIEW_3D',
                            region_type='WINDOW')
        kmi = km.keymap_items.new("multires.level_up", 'D', 'PRESS')
        addon_keymaps.append((km, kmi))
        kmi = km.keymap_items.new("multires.level_down", 'D', 'PRESS', shift=True)
        addon_keymaps.append((km, kmi))
        kmi = km.keymap_items.new("object.multires_ctx_subdivide", 'D', 'PRESS',
                                  ctrl=True)
        addon_keymaps.append((km, kmi))


def unregister():
    global _preview
    for km, kmi in addon_keymaps:
        km.keymap_items.remove(kmi)
    addon_keymaps.clear()

    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None

    bpy.utils.unregister_class(VIEW3D_PT_multires_hotkeys)
    bpy.utils.unregister_class(MULTIRES_OT_ctx_subdivide)
    bpy.utils.unregister_class(MULTIRES_OT_level_down)
    bpy.utils.unregister_class(MULTIRES_OT_level_up)


if __name__ == "__main__":
    register()
