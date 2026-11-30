"""Disable standalone copies of the suite tools on first enable.

Users upgrading from the individual extensions still have them enabled;
registering the same operator ``bl_idname`` twice breaks Blender. This
module finds enabled addons whose module name matches one of our tool
ids (``bl_ext.<repo>.<tool_id>`` or a legacy ``<tool_id>`` copy) and
disables them before the suite registers its tools.
"""
import bpy


def disable_legacy_tools(tool_ids, own_module):
    """Disable enabled addons matching our tool ids. Safe no-op elsewhere."""
    ids = set(tool_ids)
    addons = bpy.context.preferences.addons
    for name in list(addons.keys()):
        if name == own_module or name.rsplit(".", 1)[-1] not in ids:
            continue
        try:
            import addon_utils
            addon_utils.disable(name, default_set=False)
            print(f"Mikhael Addons Suite: disabled legacy '{name}' "
                  "(replaced by the suite)")
        except Exception as ex:
            print(f"Mikhael Addons Suite: could not disable '{name}': {ex}")
