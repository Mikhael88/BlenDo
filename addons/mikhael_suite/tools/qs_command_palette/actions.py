# SPDX-License-Identifier: GPL-2.0-or-later
"""Execution of palette entries: operators, addons, N-panel tabs."""

import bpy

import addon_utils

from . import search


def op_callable(bl_idname):
    """Resolve 'category.name' to the bpy.ops callable, or None."""
    cat, _, name = bl_idname.partition(".")
    try:
        return getattr(getattr(bpy.ops, cat), name)
    except AttributeError:
        return None


def op_poll(bl_idname):
    """True if the operator is usable in the current context."""
    fn = op_callable(bl_idname)
    if fn is None:
        return False
    try:
        return bool(fn.poll())
    except Exception:
        return False


def execute_entry(context, entry):
    """Run a palette entry. Returns (ok, human-readable message)."""
    kind = entry.get("kind")
    if kind == "op":
        return _run_operator(context, entry["payload"])
    if kind == "addon":
        return _run_addon(context, entry["payload"])
    if kind == "panel":
        return _run_panel(context, entry["payload"])
    return False, "unknown entry type"


def _run_operator(context, bl_idname):
    fn = op_callable(bl_idname)
    if fn is None:
        return False, f"operator '{bl_idname}' not found"
    try:
        if not fn.poll():
            return False, f"'{bl_idname}' is not available in this context"
        fn('INVOKE_DEFAULT')
        return True, bl_idname
    except Exception as ex:
        return False, f"'{bl_idname}' failed: {ex}"


def _run_addon(context, module):
    """Enabled -> open its preferences; disabled -> enable it first."""
    if not hasattr(bpy.ops.preferences, "addon_show"):
        return False, "this Blender build has no preferences.addon_show"
    try:
        if module not in bpy.context.preferences.addons:
            addon_utils.enable(module, default_set=True)
    except Exception as ex:
        return False, f"could not enable '{module}': {ex}"
    search.invalidate()   # new panels/operators may have appeared
    try:
        prefs = bpy.context.preferences.addons[module].preferences
    except (KeyError, AttributeError):
        prefs = None
    if prefs is None:
        return True, f"enabled '{module}'"       # no preferences to show
    try:
        bpy.ops.preferences.addon_show(module=module)
    except Exception as ex:                     # non-fatal after enabling
        return True, f"enabled '{module}' (preferences not shown: {ex})"
    return True, f"preferences shown for '{module}'"


def _run_panel(context, category):
    """Open the 3D-view N-sidebar on the given tab category.

    Note: active_panel_category is only writable once the sidebar region
    has been drawn, so the actual switch happens from a short retry timer
    (timers run between redraws).
    """
    space = getattr(context, "space_data", None)
    if space is None or getattr(space, "type", None) != 'VIEW_3D':
        return False, "no 3D viewport for the sidebar tab"
    try:
        space.show_region_ui = True
    except Exception as ex:
        return False, f"could not open the sidebar: {ex}"
    area = getattr(context, "area", None)
    state = {"tries": 0}

    def _switch():
        state["tries"] += 1
        try:
            regions = area.regions if area else ()
        except ReferenceError:
            return None
        for region in regions:
            if region.type != 'UI':
                continue
            try:
                region.active_panel_category = category
            except AttributeError:
                pass
            else:
                return None            # done, stop the timer
        return 0.1 if state["tries"] < 20 else None   # retry after redraw

    bpy.app.timers.register(_switch, first_interval=0.15)
    return True, category
