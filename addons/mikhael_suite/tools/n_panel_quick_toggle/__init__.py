# n_panel_quick_toggle.py
# Single-file legacy add-on for Blender 5.3 (verified on build 02f0899d78e3).
#
# Step 1 vertical slice: right-clicking a button in an N-panel offers
#     "Disable Add-on: <Name>"
# when the panel was drawn by an enabled add-on (legacy add-on or extension).
#
# Implementation note: panels are extended through the official
# Panel.prepend()/remove() API (bpy.types.Panel inherits _GenericUI), the same
# mechanism Blender core uses on already-registered panels. A prepended draw
# runs before the original draw on the same layout, so every button created by
# the panel afterwards inherits the "qt_owner" context string. After remove(),
# cls.draw intentionally stays Blender's dispatcher holding only the original
# draw; that is expected and must NOT be "restored" by hand.
#
# Known Step 1 limitation (accepted): panels are extended only once, during
# register(). Add-ons enabled *after* this one are not extended until this
# add-on is re-registered (disable/enable it in Preferences). No timers and no
# rescan handlers on purpose.

bl_info = {
    "name": "N-Panel Quick Toggle",
    "author": "Michele Faccoli",
    "version": (0, 2, 0),
    "blender": (5, 0, 0),
    "location": "Button right-click menu, N-panel buttons",
    "description": "Disable the add-on that owns a sidebar panel from the button context menu",
    "category": "Interface",
}

import addon_utils
import bpy

# Modules disabled through this add-on (consumed by the Step 2 dropdown).
DISABLED_HERE = set()

_PRETTY = {}     # module name -> bl_info["name"]
_EXTENDED = {}   # panel class -> (module, prepended draw function)
_HOOK_ADDED = False

_QT_ATTR = "_qt_owner_module"


def log(msg):
    """Silent logger to keep register/unregister/draw free of stdout noise."""
    return None


class QT_OT_disable_addon(bpy.types.Operator):
    """Disable the add-on that owns this panel"""
    bl_idname = "qt.disable_addon"
    bl_label = "Disable Add-on"
    bl_options = {'REGISTER'}

    module: bpy.props.StringProperty(
        name="Module",
        description="Add-on module name to disable",
        default="",
    )

    def execute(self, context):
        module = (self.module or "").strip()
        if not module:
            self.report({'WARNING'}, "Empty add-on module name")
            return {'CANCELLED'}
        try:
            if not addon_utils.check(module)[1]:
                self.report({'WARNING'}, f"'{module}' is not an enabled add-on")
                return {'CANCELLED'}
        except Exception as exc:
            self.report({'WARNING'}, f"Failed to check '{module}': {exc}")
            return {'CANCELLED'}
        try:
            result = bpy.ops.preferences.addon_disable(module=module)
        except Exception as exc:
            self.report({'WARNING'}, f"Failed to disable '{module}': {exc}")
            return {'CANCELLED'}
        if 'FINISHED' not in result:
            self.report({'WARNING'}, f"Disable '{module}' returned {result}")
            return {'CANCELLED'}
        try:
            if addon_utils.check(module)[1]:
                self.report({'WARNING'}, f"'{module}' is still enabled")
                return {'CANCELLED'}
        except Exception as exc:
            self.report({'WARNING'}, f"Post-check failed for '{module}': {exc}")
            return {'CANCELLED'}
        DISABLED_HERE.add(module)
        pretty = _PRETTY.get(module) or module
        self.report({'INFO'}, f"Disabled add-on: {pretty}")
        return {'FINISHED'}


def _addon_index():
    """Return (enabled module names, {module: pretty name})."""
    enabled = set()
    pretty = {}
    try:
        modules = addon_utils.modules()  # no enabled_only kwarg on 5.3
    except Exception as exc:
        log(f"addon_utils.modules() failed: {exc!r}")
        return enabled, pretty
    for mod in modules:
        name = getattr(mod, "__name__", "")
        if not name:
            continue
        info = getattr(mod, "bl_info", None)
        display = info.get("name") if isinstance(info, dict) else None
        pretty[name] = display or name
        try:
            if addon_utils.check(name)[1]:
                enabled.add(name)
        except Exception as exc:
            log(f"addon_utils.check({name!r}) failed: {exc!r}")
    return enabled, pretty


def _resolve_owner(cls, enabled):
    """Longest dotted prefix of cls.__module__ that is an enabled add-on."""
    parts = (getattr(cls, "__module__", "") or "").split(".")
    for end in range(len(parts), 0, -1):
        candidate = ".".join(parts[:end])
        if candidate in enabled:
            return candidate
    return ""


def _is_registered(cls):
    for key in (getattr(cls, "bl_idname", None), getattr(cls, "__name__", None)):
        if key and getattr(bpy.types, key, None) is cls:
            return True
    return False


def _panel_classes():
    """All Panel subclasses, recursively, without duplicates."""
    stack = list(bpy.types.Panel.__subclasses__())
    seen, panels = set(), []
    while stack:
        cls = stack.pop()
        if cls in seen:
            continue
        seen.add(cls)
        panels.append(cls)
        stack.extend(cls.__subclasses__())
    return panels


def _draw_funcs_of(cls):
    return getattr(getattr(cls, "draw", None), "_draw_funcs", None)


def _make_owner_func(module):
    def draw_qt_owner(self, context, _module=module):
        # context_string_set is invisible to class-level hasattr on 5.3;
        # call it on the layout instance and never hide the error.
        try:
            self.layout.context_string_set("qt_owner", _module)
        except Exception as exc:
            log(f"context_string_set failed for {_module!r}: {exc!r}")

    setattr(draw_qt_owner, _QT_ATTR, module)
    draw_qt_owner.__name__ = "draw_qt_owner"
    return draw_qt_owner


def _extend_panel(cls, module):
    label = getattr(cls, "__name__", str(cls))
    funcs = _draw_funcs_of(cls) or []
    if any(getattr(f, _QT_ATTR, None) for f in funcs):
        log(f"extend skipped for {label}: qt hook already present")
        return False
    fn = _make_owner_func(module)
    try:
        cls.prepend(fn)
    except Exception as exc:
        log(f"prepend failed for {label}: {exc!r}")
        return False
    _EXTENDED[cls] = (module, fn)
    return True


def draw_menu(self, context):
    try:
        owner = getattr(context, "qt_owner", "")
    except Exception as exc:
        log(f"draw_menu: reading qt_owner failed: {exc!r}")
        return
    if not owner:
        return
    try:
        if not addon_utils.check(owner)[1]:
            log(f"draw_menu: owner {owner!r} is not enabled, entry hidden")
            return
    except Exception as exc:
        log(f"draw_menu: addon_utils.check({owner!r}) failed: {exc!r}")
        return
    pretty = _PRETTY.get(owner) or owner
    self.layout.separator()
    props = self.layout.operator(QT_OT_disable_addon.bl_idname, text=f"Disable Add-on: {pretty}")
    props.module = owner


def register():
    global _HOOK_ADDED

    if not hasattr(bpy.types, "QT_OT_disable_addon"):
        bpy.utils.register_class(QT_OT_disable_addon)

    enabled, pretty = _addon_index()
    _PRETTY.clear()
    _PRETTY.update(pretty)
    if not enabled:
        log("register: no enabled add-ons detected, nothing to extend")

    added = 0
    for cls in _panel_classes():
        if cls in _EXTENDED or not _is_registered(cls):
            continue
        owner = _resolve_owner(cls, enabled)
        if not owner:
            continue
        if owner not in _PRETTY:
            log(f"register: no pretty name for {owner!r}, using module name")
        if _extend_panel(cls, owner):
            added += 1

    if not _HOOK_ADDED:
        try:
            bpy.types.UI_MT_button_context_menu.append(draw_menu)
            _HOOK_ADDED = True
        except Exception as exc:
            log(f"register: appending button context menu hook failed: {exc!r}")

    log(f"register: {added} panel(s) extended, {len(_EXTENDED)} total")


def unregister():
    global _HOOK_ADDED

    if _HOOK_ADDED:
        try:
            bpy.types.UI_MT_button_context_menu.remove(draw_menu)
        except Exception as exc:
            log(f"unregister: removing button context menu hook failed: {exc!r}")
        finally:
            _HOOK_ADDED = False

    for cls, (module, fn) in list(_EXTENDED.items()):
        label = getattr(cls, "__name__", str(cls))
        funcs = _draw_funcs_of(cls)
        if funcs is None:
            log(f"unregister: {label} has no _draw_funcs (draw replaced?), skipping")
            continue
        if fn not in funcs:
            log(f"unregister: {label}: qt hook not found in draw list, nothing to remove")
            continue
        try:
            cls.remove(fn)  # remove() swallows ValueError: verify explicitly
        except Exception as exc:
            log(f"unregister: remove() raised for {label}: {exc!r}")
            continue
        if fn in (_draw_funcs_of(cls) or []):
            log(f"unregister: remove() did not drop the qt hook from {label}")

    _EXTENDED.clear()
    if hasattr(bpy.types, "QT_OT_disable_addon"):
        try:
            bpy.utils.unregister_class(QT_OT_disable_addon)
        except Exception as exc:
            log(f"unregister: removing operator failed: {exc!r}")

    _PRETTY.clear()
    DISABLED_HERE.clear()
    log("unregister: done")


if __name__ == "__main__":
    register()
