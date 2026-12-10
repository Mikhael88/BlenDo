bl_info = {
    "name": "Outliner Task Color",
    "author": "Michele Faccoli",
    "version": (1, 2, 0),
    "blender": (5, 3, 0),
    "location": "Outliner > Object context menu > Task Color",
    "description": "Assign persistent workflow colors to objects and display them in the Outliner",
    "category": "Interface",
}

import os

import bpy
import bpy.utils.previews
from bpy.props import EnumProperty
from bpy.types import Operator

from . import drawing


PROPERTY = "outliner_task_color"
_DRAW_HANDLE = None
_PREVIEW = None


class OUTLINER_OT_task_color_set(Operator):
    bl_idname = "outliner.task_color_set"
    bl_label = "Set Object Task Color"
    bl_description = "Color-code objects in the Outliner without changing their viewport color"
    bl_options = {'REGISTER', 'UNDO'}

    color: EnumProperty(
        name="Task Color",
        items=(
            ('NONE', "None", "Remove the task color", 'X', -1),
            ('COLOR_01', "Color 01", "", 'COLLECTION_COLOR_01', 0),
            ('COLOR_02', "Color 02", "", 'COLLECTION_COLOR_02', 1),
            ('COLOR_03', "Color 03", "", 'COLLECTION_COLOR_03', 2),
            ('COLOR_04', "Color 04", "", 'COLLECTION_COLOR_04', 3),
            ('COLOR_05', "Color 05", "", 'COLLECTION_COLOR_05', 4),
            ('COLOR_06', "Color 06", "", 'COLLECTION_COLOR_06', 5),
            ('COLOR_07', "Color 07", "", 'COLLECTION_COLOR_07', 6),
            ('COLOR_08', "Color 08", "", 'COLLECTION_COLOR_08', 7),
        ),
        default='NONE',
    )

    @classmethod
    def poll(cls, context):
        if context.active_object is not None:
            return True
        return any(
            isinstance(item, bpy.types.Object)
            for item in (getattr(context, "selected_ids", ()) or ())
        )

    def execute(self, context):
        selected = list(getattr(context, "selected_objects", ()) or ())
        if not selected:
            selected = [
                item for item in (getattr(context, "selected_ids", ()) or ())
                if isinstance(item, bpy.types.Object)
            ]
        objects = selected or (
            [context.active_object] if context.active_object is not None else []
        )
        editable = [
            obj for obj in objects
            if obj.library is None or obj.override_library is not None
        ]
        if not editable:
            self.report({'WARNING'}, "Linked objects must use a library override before editing task colors")
            return {'CANCELLED'}

        for obj in editable:
            if self.color == 'NONE':
                obj.pop(PROPERTY, None)
            else:
                obj[PROPERTY] = int(self.color[-2:]) - 1

        for window in context.window_manager.windows:
            if window.screen is None:
                continue
            for area in window.screen.areas:
                if area.type == 'OUTLINER':
                    area.tag_redraw()
        return {'FINISHED'}


def _icon():
    global _PREVIEW
    if _PREVIEW is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        _PREVIEW = bpy.utils.previews.new()
        _PREVIEW.load("main", path, 'IMAGE')
    return _PREVIEW["main"].icon_id


def _draw_menu(self, _context):
    layout = self.layout
    layout.separator()
    layout.label(text="Task Color", icon_value=_icon())
    row = layout.row(align=True)
    row.operator_enum("outliner.task_color_set", "color", icon_only=True)


def register():
    global _DRAW_HANDLE
    bpy.utils.register_class(OUTLINER_OT_task_color_set)
    bpy.types.OUTLINER_MT_object.append(_draw_menu)
    if not bpy.app.background and _DRAW_HANDLE is None:
        _DRAW_HANDLE = bpy.types.SpaceOutliner.draw_handler_add(
            drawing.draw_outliner_colors, (), 'WINDOW', 'POST_PIXEL')


def unregister():
    global _DRAW_HANDLE, _PREVIEW
    if _DRAW_HANDLE is not None:
        try:
            bpy.types.SpaceOutliner.draw_handler_remove(_DRAW_HANDLE, 'WINDOW')
        except Exception:
            pass
        _DRAW_HANDLE = None
    try:
        bpy.types.OUTLINER_MT_object.remove(_draw_menu)
    except Exception:
        pass
    try:
        bpy.utils.unregister_class(OUTLINER_OT_task_color_set)
    except Exception:
        pass
    if _PREVIEW is not None:
        bpy.utils.previews.remove(_PREVIEW)
        _PREVIEW = None
