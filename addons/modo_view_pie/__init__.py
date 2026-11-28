# SPDX-License-Identifier: GPL-3.0-or-later

bl_info = {
    "name": "Modo Style View Pie Menu",
    "author": "Michele Faccoli",
    "version": (2, 0, 0),
    "blender": (5, 0, 0),
    "location": "3D Viewport > Ctrl+Space",
    "description": (
        "Pie menu with Modo-style standard views (front/back/left/right/top/bottom, "
        "camera, perspective) plus maximize/restore in the center slot."
    ),
    "category": "3D View",
}

import os

import bpy
import bpy.utils.previews

_preview = None


def _icon():
    """Custom addon icon id, or 0 when the icon file is missing."""
    global _preview
    if _preview is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        _preview = bpy.utils.previews.new()
        _preview.load("main", path, 'IMAGE')
    return _preview["main"].icon_id


class VIEW3D_MT_pie_modo_style_views(bpy.types.Menu):
    bl_label = "Modo Style Views"
    bl_idname = "VIEW3D_MT_pie_modo_style_views"

    def draw(self, context):
        layout = self.layout
        pie = layout.menu_pie()

        # Eight pie directions
        pie.operator("view3d.view_axis", text="Left").type = 'LEFT'         # ←
        pie.operator("view3d.view_axis", text="Right").type = 'RIGHT'       # →
        pie.operator("view3d.view_axis", text="Bottom").type = 'BOTTOM'     # ↓
        pie.operator("view3d.view_axis", text="Top").type = 'TOP'           # ↑
        pie.operator("view3d.view_camera", text="Camera")                   # ↖
        pie.operator("view3d.view_persportho", text="Perspective")          # ↗
        pie.operator("view3d.view_axis", text="Back").type = 'BACK'         # ↙
        pie.operator("view3d.view_axis", text="Front").type = 'FRONT'       # ↘

        # Extra button below the pie: maximize / restore area
        layout.separator()
        layout.operator(
            "screen.screen_full_area",
            text="Maximize / Restore",
            icon_value=_icon(),
        )


addon_keymaps = []


def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    bpy.utils.register_class(VIEW3D_MT_pie_modo_style_views)

    _icon()

    wm = getattr(bpy.context, "window_manager", None)
    kc = getattr(wm, "keyconfigs", None)
    kc = getattr(kc, "addon", None) if kc else None
    if kc:
        km = kc.keymaps.new(name='3D View', space_type='VIEW_3D')
        kmi = km.keymap_items.new("wm.call_menu_pie", type='SPACE', value='PRESS', ctrl=True)
        kmi.properties.name = "VIEW3D_MT_pie_modo_style_views"
        addon_keymaps.append((km, kmi))


def unregister():
    for km, kmi in addon_keymaps:
        km.keymap_items.remove(kmi)
    addon_keymaps.clear()

    bpy.utils.unregister_class(VIEW3D_MT_pie_modo_style_views)

    global _preview
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None


if __name__ == "__main__":
    register()
