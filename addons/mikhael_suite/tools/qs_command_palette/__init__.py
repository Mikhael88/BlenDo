# SPDX-License-Identifier: GPL-2.0-or-later
"""QS Command Palette — 1.0 (search, persistent history, scope prefs).

Shift-Space opens a Nuke/Fusion-style palette at the mouse cursor.
Type to fuzzy-search; Enter/click executes: operators are invoked,
disabled addons are enabled (prefs opened), enabled addons open their
preferences, N-sidebar tabs switch the 3D viewport sidebar.
Executed commands are remembered (frequency + recency) in a JSON
history file; AddonPreferences toggle the searchable scope.
"""

bl_info = {
    "name": "QS Command Palette",
    "author": "Michele Faccoli",
    "description": "Nuke/Fusion-style command palette at the mouse cursor "
                   "(operators, addons, N-panel tabs)",
    "version": (1, 0, 0),
    "blender": (5, 0, 0),
    "location": "Shift-Space",
    "category": "Interface",
}

import bpy

from . import actions, history, search, ui


def _tag_redraw(context):
    screen = getattr(context, "screen", None)
    if screen:
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


class QS_OT_command_palette(bpy.types.Operator):
    """Open the QS command palette"""
    bl_idname = "qs.command_palette"
    bl_label = "QS Command Palette"
    bl_options = {'REGISTER'}

    # ---- hit testing (window-space coords) ----
    def _row_at(self, mx, my):
        g = self.geo
        if not (g["x"] <= mx < g["x"] + g["bar_w"]):
            return None
        y_top = g["y"] - g["gap"] - g["pad_y"]
        if not (y_top - g["rows_n"] * g["row_h"] <= my < y_top):
            return None
        i = int((y_top - my) // g["row_h"])
        return i if 0 <= i < g["rows_n"] else None

    def _in_palette(self, mx, my):
        g = self.geo
        if not (g["x"] <= mx < g["x"] + g["bar_w"]):
            return False
        if g["y"] <= my < g["y"] + g["bar_h"]:
            return True
        return (g["y"] - g["gap"] - g["panel_h"] <= my < g["y"] - g["gap"])

    # ---- state ----
    def _refilter(self):
        self._visible = search.search_index(self._index, self.query,
                                            poll_fn=actions.op_poll,
                                            hist=self._history)
        self._active = 0
        self._hover = None

    def _select(self, context, idx):
        entry = self._visible[idx]
        ok, msg = actions.execute_entry(context, entry)
        if ok:
            history.record(entry["kind"], entry["payload"])
        self._finish(context)
        self.report({'INFO' if ok else 'WARNING'}, f"QS: {msg}")
        return {'FINISHED'}

    def _finish(self, context):
        if getattr(self, "_handle", None):
            try:
                bpy.types.SpaceView3D.draw_handler_remove(self._handle,
                                                         'WINDOW')
            except ValueError:
                pass
            self._handle = None
        _tag_redraw(context)

    # ---- operator plumbing ----
    def invoke(self, context, event):
        region = None
        for r in (context.area.regions if context.area else ()):
            if r.type == 'WINDOW':
                region = r
                break
        if region is None:
            self.report({'WARNING'},
                        "QS Command Palette: no window region under cursor")
            return {'CANCELLED'}
        self.mx = getattr(event, "mouse_x", 0) or 0
        self.my = getattr(event, "mouse_y", 0) or 0
        self.query = ""
        self._index = search.build_index()   # built once per invocation
        self._history = history.load()
        self._refilter()
        self.geo = ui.compute_layout(self.mx, self.my, region.x, region.y,
                                     region.width, region.height,
                                     context.preferences.system.ui_scale)
        self._handle = bpy.types.SpaceView3D.draw_handler_add(
            ui.draw_palette, (self,), 'WINDOW', 'POST_PIXEL')
        if context.window_manager.modal_handler_add(self):
            _tag_redraw(context)
            return {'RUNNING_MODAL'}
        # background/headless: no modal handler possible, clean up
        self._finish(context)
        self.report({'WARNING'}, "QS Command Palette: no window, cancelled")
        return {'CANCELLED'}

    def modal(self, context, event):
        ev = event.type

        if ev in {'ESC', 'RIGHTMOUSE'}:
            self._finish(context)
            return {'CANCELLED'}

        if ev == 'LEFTMOUSE' and event.value == 'PRESS':
            idx = self._row_at(event.mouse_x, event.mouse_y)
            if idx is not None and idx < len(self._visible):
                return self._select(context, idx)
            if self._in_palette(event.mouse_x, event.mouse_y):
                return {'RUNNING_MODAL'}       # click on bar: ignore
            self._finish(context)              # click outside: dismiss
            return {'CANCELLED'}

        if ev == 'MOUSEMOVE':
            h = self._row_at(event.mouse_x, event.mouse_y)
            if h is not None and h >= len(self._visible):
                h = None
            if h != self._hover:
                self._hover = h
                _tag_redraw(context)
            return {'RUNNING_MODAL'}

        if event.value == 'PRESS':
            if ev == 'UP_ARROW':
                n = max(1, len(self._visible))
                self._active = (self._active - 1) % n
                _tag_redraw(context)
                return {'RUNNING_MODAL'}
            if ev == 'DOWN_ARROW':
                n = max(1, len(self._visible))
                self._active = (self._active + 1) % n
                _tag_redraw(context)
                return {'RUNNING_MODAL'}
            if ev == 'BACK_SPACE':
                self.query = self.query[:-1]
                self._refilter()
                _tag_redraw(context)
                return {'RUNNING_MODAL'}
            if ev in {'RET', 'NUMPAD_ENTER'} and self._visible:
                return self._select(context, self._active)
            if (event.unicode and event.unicode.isprintable()
                    and not (event.ctrl or event.alt or event.oskey)):
                self.query += event.unicode
                self._refilter()
                _tag_redraw(context)
                return {'RUNNING_MODAL'}

        return {'RUNNING_MODAL'}


class QS_OT_clear_history(bpy.types.Operator):
    """Delete the stored QS command-palette search history"""
    bl_idname = "qs.clear_history"
    bl_label = "Clear Search History"
    bl_options = {'REGISTER'}

    def execute(self, context):
        n = len(history.load())
        history.clear()
        self.report({'INFO'},
                    f"QS: cleared search history ({n} items)" if n
                    else "QS: search history already empty")
        return {'FINISHED'}


class QS_AddonPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    search_ops: bpy.props.BoolProperty(
        name="Search Operators",
        description="Include operators in the palette search",
        default=True)
    search_addons: bpy.props.BoolProperty(
        name="Search Addons",
        description="Include addons and extensions in the palette search",
        default=True)
    search_panels: bpy.props.BoolProperty(
        name="Search N-Panel Tabs",
        description="Include 3D-viewport sidebar tabs in the palette "
                    "search",
        default=True)

    def draw(self, context):
        layout = self.layout
        layout.label(text="Search Scope:")
        col = layout.column()
        col.prop(self, "search_ops")
        col.prop(self, "search_addons")
        col.prop(self, "search_panels")
        layout.separator()
        layout.operator("qs.clear_history", icon='TRASH')


_classes = (QS_OT_command_palette, QS_OT_clear_history,
            QS_AddonPreferences)
_keymaps = []


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon if wm.keyconfigs else None
    if kc:
        km = kc.keymaps.new(name="3D View", space_type='VIEW_3D')
        kmi = km.keymap_items.new(
            "qs.command_palette", 'SPACE', 'PRESS',
            shift=True, ctrl=False, alt=False, oskey=False, any=False)
        _keymaps.append((km, kmi))


def unregister():
    for km, kmi in _keymaps:
        km.keymap_items.remove(kmi)
    _keymaps.clear()
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
    search.invalidate()
