# Mikhael Addons Suite: all Mikhael88 blender-addons tools in one
# extension, each toggleable live from the suite preferences.
import bpy
from bpy.props import BoolProperty
from bpy.types import AddonPreferences

from .suite import legacy, registry

_tools = registry.discover()


def _toggle_cb(tool_id):
    def _cb(self, context):
        if bool(getattr(self, tool_id, True)):
            registry.enable_tool(tool_id)
        else:
            registry.disable_tool(tool_id)
    return _cb


_annotations = {}
for _t in _tools:
    _annotations[_t["id"]] = BoolProperty(
        name=_t["name"], description=_t["tagline"], default=True,
        update=_toggle_cb(_t["id"]))


class MikhaelSuitePreferences(AddonPreferences):
    bl_idname = __package__

    def draw(self, context):
        layout = self.layout
        layout.label(text="Toggle the tools you want (applies immediately):")
        box = layout.box()
        for t in _tools:
            box.prop(self, t["id"])


def _enabled_from_prefs(tool_id):
    """Fresh installs (and headless checks) have no saved preferences yet:
    fall back to the tool default, enabled."""
    try:
        prefs = bpy.context.preferences.addons[__package__].preferences
        return bool(getattr(prefs, tool_id, True))
    except (KeyError, AttributeError):
        return True


def register():
    # First-enable migration: switch off standalone copies of our tools
    # before registering anything that could clash with them.
    legacy.disable_legacy_tools(registry.tool_ids(), __package__)
    MikhaelSuitePreferences.__annotations__ = _annotations
    bpy.utils.register_class(MikhaelSuitePreferences)
    for t in _tools:
        if _enabled_from_prefs(t["id"]):
            registry.enable_tool(t["id"])


def unregister():
    registry.disable_all()
    bpy.utils.unregister_class(MikhaelSuitePreferences)
