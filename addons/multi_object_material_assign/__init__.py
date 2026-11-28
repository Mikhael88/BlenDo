bl_info = {
    "name": "Multi-Object Material Assign",
    "author": "Michele Faccoli",
    "version": (1, 2, 0),
    "blender": (5, 0, 0),
    "location": "Properties > Material > Assign (mesh Edit Mode), Shader Editor > Slot popover",
    "description": "Assigns the active material to the selected faces of every mesh in multi-object Edit Mode",
    "category": "Material",
}

import os

import bpy
import bmesh
import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed

_preview = None


def _icon():
    """Lazy custom-icon lookup; returns 0 when the image is unavailable."""
    global _preview
    if _preview is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        try:
            _preview = bpy.utils.previews.new()
            _preview.load("main", path, 'IMAGE')
        except Exception:
            _preview = None
            return 0
    try:
        return _preview["main"].icon_id
    except KeyError:
        return 0


def _edit_meshes(context):
    """Meshes taking part in the current Edit Mode session."""
    return [
        obj for obj in getattr(context, "objects_in_mode", ())
        if obj.type == 'MESH'
    ]


class MATERIAL_OT_assign_to_all(bpy.types.Operator):
    """Assign the active material to the selected faces of every mesh
edited at once (multi-object Edit Mode: several objects highlighted in the viewport)"""
    bl_idname = "object.material_assign_to_all"
    bl_label = "Assign"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return (
            context.mode == 'EDIT_MESH' and
            context.active_object is not None and
            context.active_object.type == 'MESH'
        )

    def execute(self, context):
        active_obj = context.active_object

        if not active_obj.material_slots:
            self.report({'WARNING'}, "Active object has no material slots")
            return {'CANCELLED'}

        mat = active_obj.active_material
        if mat is None:
            self.report({'WARNING'}, "No active material on active object")
            return {'CANCELLED'}

        edit_objects = [obj for obj in _edit_meshes(context) if obj.select_get()]

        assigned_faces = 0
        assigned_objects = 0

        for obj in edit_objects:
            # Reuse an existing slot for this material, or add one
            mat_index = None
            for i, slot in enumerate(obj.material_slots):
                if slot.material == mat:
                    mat_index = i
                    break

            if mat_index is None:
                obj.data.materials.append(mat)
                mat_index = len(obj.material_slots) - 1

            obj.active_material_index = mat_index

            bm = bmesh.from_edit_mesh(obj.data)
            selected = [f for f in bm.faces if f.select]
            if selected:
                for face in selected:
                    face.material_index = mat_index
                bmesh.update_edit_mesh(obj.data)
                assigned_faces += len(selected)
                assigned_objects += 1

        if assigned_faces:
            self.report(
                {'INFO'},
                f"Assigned '{mat.name}' to {assigned_faces} faces on "
                f"{assigned_objects} objects"
            )
        else:
            # No faces selected anywhere: keep the native behaviour
            bpy.ops.object.material_slot_assign()

        return {'FINISHED'}


def _draw_multi_edit_layout(panel, context):
    """Native material slot block with Assign routed to all edit-mode objects."""
    layout = panel.layout
    ob = context.object
    slot = context.material_slot

    is_sortable = len(ob.material_slots) > 1
    row = layout.row()
    row.template_list(
        "MATERIAL_UL_matslots", "", ob, "material_slots",
        ob, "active_material_index", rows=5 if is_sortable else 3,
    )

    col = row.column(align=True)
    col.operator("object.material_slot_add", icon='ADD', text="")
    col.operator("object.material_slot_remove", icon='REMOVE', text="")
    col.separator()
    col.menu("MATERIAL_MT_context_menu", icon='DOWNARROW_HLT', text="")
    if is_sortable:
        col.separator()
        col.operator("object.material_slot_move", icon='TRIA_UP', text="").direction = 'UP'
        col.operator("object.material_slot_move", icon='TRIA_DOWN', text="").direction = 'DOWN'

    row = layout.row()
    row.template_ID(ob, "active_material", new="material.new")
    if slot:
        row.prop(slot, "link", icon_only=True)

    row = layout.row(align=True)
    row.operator("object.material_assign_to_all", text="Assign", icon_value=_icon())
    if ob.type != 'FONT':
        row.operator("object.material_slot_select", text="Select")
        row.operator("object.material_slot_deselect", text="Deselect")

    count = len(_edit_meshes(context))
    layout.label(text=f"Assign affects all {count} objects in multi-edit", icon='INFO')


def _make_patched_draw(original_draw):
    """Draw the multi-object layout only in multi-object Edit Mode."""
    def patched_draw(self, context):
        ob = context.object
        if ob is None or ob.mode != 'EDIT' or len(_edit_meshes(context)) < 2:
            original_draw(self, context)
            return
        try:
            _draw_multi_edit_layout(self, context)
        except Exception:  # never blank the panel if a native API moves
            original_draw(self, context)

    return patched_draw


PANELS_TO_PATCH = (
    'EEVEE_MATERIAL_PT_context_material',
    'CYCLES_PT_context_material',
    'NODE_PT_material_slots',
)

_originals = {}


def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    bpy.utils.register_class(MATERIAL_OT_assign_to_all)
    _icon()
    for pname in PANELS_TO_PATCH:
        panel = getattr(bpy.types, pname, None)
        if panel is None or pname in _originals:
            continue
        original = panel.draw
        _originals[pname] = original
        panel.draw = _make_patched_draw(original)


def unregister():
    global _preview
    for pname, original in _originals.items():
        panel = getattr(bpy.types, pname, None)
        if panel is not None:
            panel.draw = original
    _originals.clear()
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None
    bpy.utils.unregister_class(MATERIAL_OT_assign_to_all)


if __name__ == "__main__":
    register()
