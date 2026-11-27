bl_info = {
    "name": "Sculpt: Alt+LMB Invert (Sculpt Only)",
    "author": "Michele Faccoli",
    "version": (1, 0, 4),
    "blender": (5, 0, 0),
    "location": "3D Viewport > Sidebar (N) > Tool > Alt+LMB Invert",
    "description": "Disables 'Emulate 3 Mouse Button' only while in Sculpt Mode, so Alt+LMB inverts the brush; restores your preference when you leave Sculpt Mode.",
    "category": "Sculpting",
}

import os

import bpy
import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed
from bpy.app.handlers import persistent

# ---- Runtime state (module-level) ----
_prev_emulate_state = None   # user's preference captured when entering Sculpt
_last_mode = None            # last mode seen by the handler
_autoswitch_enabled = True   # panel toggle (module global, no RNA setattr)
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


def _get_inputs_prefs():
    return bpy.context.preferences.inputs


def _get_active_object(ctx=None):
    ctx = ctx or bpy.context
    obj = getattr(ctx, "active_object", None)
    if obj is None:
        view_layer = getattr(ctx, "view_layer", None)
        objects = getattr(view_layer, "objects", None)
        obj = getattr(objects, "active", None)
    return obj


def _get_emulate_state():
    return bool(_get_inputs_prefs().use_mouse_emulate_3_button)


def _set_emulate_state(value):
    _get_inputs_prefs().use_mouse_emulate_3_button = bool(value)


def _restore_preference():
    """Give the user's original preference back, if we are holding it."""
    global _prev_emulate_state
    if _prev_emulate_state is not None:
        _set_emulate_state(_prev_emulate_state)
        _prev_emulate_state = None


def _apply_autoswitch(context=None):
    global _last_mode, _prev_emulate_state
    obj = _get_active_object(context)
    current_mode = getattr(obj, "mode", None)

    if not _autoswitch_enabled:
        # Nothing to switch; give back whatever we are holding.
        _restore_preference()
        _last_mode = current_mode
        return

    # Only react on actual mode change
    if current_mode == _last_mode:
        return
    _last_mode = current_mode

    if current_mode == 'SCULPT':
        if _prev_emulate_state is None:
            _prev_emulate_state = _get_emulate_state()
        _set_emulate_state(False)
    else:
        _restore_preference()


@persistent
def sculpt_alt_invert_handler(_scene, _depsgraph=None):
    try:
        _apply_autoswitch()
    except Exception:
        # Keep the handler silent to avoid UI spam
        pass


class SCULPTALTINV_OT_toggle_autoswitch(bpy.types.Operator):
    """Turn the automatic Emulate 3 Mouse Button switch on or off"""
    bl_idname = "sculpt_alt_invert.toggle_autoswitch"
    bl_label = "Toggle Autoswitch"
    bl_options = {'REGISTER', 'INTERNAL'}

    def execute(self, context):
        global _autoswitch_enabled, _last_mode
        _autoswitch_enabled = not _autoswitch_enabled
        _last_mode = None  # force a fresh evaluation on the next handler call
        _apply_autoswitch(context)
        self.report({'INFO'}, "Autoswitch %s" % ("enabled" if _autoswitch_enabled else "disabled"))
        return {'FINISHED'}


class SCULPTALTINV_PT_panel(bpy.types.Panel):
    bl_label = "Alt+LMB Invert (Sculpt only)"
    bl_idname = "SCULPTALTINV_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Tool'
    bl_context = ".sculpt_mode"  # Show only in Sculpt Mode

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        row = col.row(align=True)
        if _autoswitch_enabled:
            row.operator(
                "sculpt_alt_invert.toggle_autoswitch",
                text="Autoswitch: On", icon='CHECKBOX_HLT', depress=True,
            )
        else:
            row.operator(
                "sculpt_alt_invert.toggle_autoswitch",
                text="Autoswitch: Off", icon='CHECKBOX_DEHLT',
            )

        try:
            emulate_on = _get_emulate_state()
        except Exception:
            emulate_on = None
        if emulate_on is None:
            col.label(text="Emulate 3 Mouse Button: unknown", icon='QUESTION')
        else:
            col.label(
                text="Emulate 3 Mouse Button: %s" % ("On" if emulate_on else "Off"),
                icon='CHECKBOX_HLT' if emulate_on else 'CHECKBOX_DEHLT',
            )
        col.separator()
        col.label(text="In Sculpt Mode: emulation disabled", icon='INFO')
        col.label(text="Outside Sculpt Mode: your setting restored")


classes = (
    SCULPTALTINV_OT_toggle_autoswitch,
    SCULPTALTINV_PT_panel,
)


def register():
    global _last_mode
    _last_mode = None
    for cls in classes:
        bpy.utils.register_class(cls)

    if sculpt_alt_invert_handler not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(sculpt_alt_invert_handler)


def unregister():
    global _last_mode
    if sculpt_alt_invert_handler in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(sculpt_alt_invert_handler)

    _restore_preference()
    _last_mode = None

    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)

    global _preview
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None
