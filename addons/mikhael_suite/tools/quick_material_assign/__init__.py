bl_info = {
    "name": "Quick Material Assign (Alt+M)",
    "author": "Michele Faccoli",
    "version": (1, 3, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Sidebar > MODO Tools, Edit Mode (Alt+M)",
    "description": "Assign a material to selected faces with Alt+M, leaving M as Blender's Merge.",
    "category": "Material",
}

import os

import bmesh
import bpy
import bpy.utils.previews

_preview = None


def _icon():
    """Return the custom icon id, or 0 when unavailable (e.g. in background)."""
    global _preview
    if _preview is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        _preview = bpy.utils.previews.new()
        _preview.load("main", path, 'IMAGE')
    return _preview["main"].icon_id


def assign_material_to_selection(context, material_name):
    obj = context.active_object
    if obj is None or obj.type != 'MESH' or context.mode != 'EDIT_MESH':
        return False

    mat = bpy.data.materials.get(material_name)
    if mat is None:
        mat = bpy.data.materials.new(name=material_name)

    if mat.name not in [m.name for m in obj.data.materials if m is not None]:
        obj.data.materials.append(mat)

    mat_index = obj.data.materials.find(mat.name)
    if mat_index < 0:
        return False

    bm = bmesh.from_edit_mesh(obj.data)
    applied = False
    for face in bm.faces:
        if face.select:
            face.material_index = mat_index
            applied = True
    bmesh.update_edit_mesh(obj.data)
    return applied


class OBJECT_OT_assign_material_altm(bpy.types.Operator):
    bl_idname = "object.assign_material_altm"
    bl_label = "Assign Material (Alt+M)"
    bl_description = "Assign the material to the selected faces (Alt+M in Edit Mode)"
    bl_options = {'REGISTER', 'UNDO'}

    material_name: bpy.props.StringProperty(
        name="Material Name",
        description="Name of the material to create or reuse",
        default="NewMaterial",
    )

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj is not None and obj.type == 'MESH' and context.mode == 'EDIT_MESH'

    def execute(self, context):
        if not context.tool_settings.mesh_select_mode[2]:
            self.report({'INFO'}, "Alt+M skipped: switch to face select mode first")
            return {'CANCELLED'}

        if not assign_material_to_selection(context, self.material_name):
            self.report({'WARNING'}, "No faces selected: nothing to assign")
            return {'CANCELLED'}

        self.report({'INFO'}, f"Material '{self.material_name}' assigned")
        return {'FINISHED'}


class VIEW3D_PT_material_assign_panel(bpy.types.Panel):
    bl_label = "Quick Material Assign"
    bl_idname = "VIEW3D_PT_material_assign_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "MODO Tools"

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        col.operator("object.assign_material_altm", icon_value=_icon())
        col.label(text="Edit Mode, face select · Alt+M", icon='INFO')


addon_keymaps = []
classes = (
    OBJECT_OT_assign_material_altm,
    VIEW3D_PT_material_assign_panel,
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

    wm = getattr(bpy.context, "window_manager", None)
    kc = wm.keyconfigs.addon if wm is not None else None
    if kc is None:
        return

    km = None
    for existing in kc.keymaps:
        if existing.name == 'Mesh' and existing.space_type == 'EMPTY':
            km = existing
            break
    if km is None:
        km = kc.keymaps.new(name='Mesh', space_type='EMPTY')
    kmi = km.keymap_items.new(
        "object.assign_material_altm", type='M', value='PRESS', alt=True)
    addon_keymaps.append((km, kmi))


def unregister():
    global _preview

    for km, kmi in addon_keymaps:
        km.keymap_items.remove(kmi)
    addon_keymaps.clear()

    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)

    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None


if __name__ == "__main__":
    register()
