# Modo Style View Pie Menu

A single pie menu that ports the MODO viewport navigation habit to Blender: one keypress
(`Ctrl+Space` in the 3D Viewport) opens a pie with every standard view (front, back, left,
right, top, bottom), the camera view, a perspective/orthographic toggle, and a
maximize/restore area button. It replaces Blender's default maximize-area behavior on that
shortcut — see *Known limitations*.

## Install

1. Download the repository (or just the `modo_view_pie` folder) and zip the `modo_view_pie` folder.
2. In Blender: **Edit > Preferences > Add-ons > Install from Disk…** and pick the zip.
3. Enable **Modo Style View Pie Menu** in the *3D View* category.

## Usage

1. Hover the mouse over a **3D Viewport**.
2. Press **`Ctrl+Space`**. The pie menu opens at the cursor.
3. Click (or flick the mouse toward) a slice:
   - Left / Right / Bottom / Top / Back / Front → snap the view to that axis.
   - Camera → jump to the active scene camera.
   - Perspective → toggle perspective/orthographic.
4. Click **Maximize / Restore** (the button under the pie) to toggle the maximized area.

There is no panel; the add-on is a pure pie menu bound to a shortcut.

## Hotkeys

| Key | Mode / Editor | Action |
| --- | --- | --- |
| `Ctrl+Space` | 3D View (`3D View`, `VIEW_3D` keymap) | Open the Modo Style Views pie menu (`wm.call_menu_pie` → `VIEW3D_MT_pie_modo_style_views`) |

## Compatibility

- Blender 5.0+ (developed and tested on Blender 5.3).
- No external requirements, no Python dependencies.
- Uses only built-in operators (`view3d.view_axis`, `view3d.view_camera`,
  `view3d.view_persportho`, `screen.screen_full_area`).

## Known limitations

- **`Ctrl+Space` override:** the add-on intentionally binds `Ctrl+Space` in the 3D View to
  this pie, shadowing Blender's native *Maximize Area* shortcut. That is deliberate (MODO
  muscle memory). Maximize/restore is still available as the button under the pie; to get
  the native shortcut back, remove or rebind the `wm.call_menu_pie` entry under
  **Preferences > Keymap > 3D View**.
- The pie only appears in the 3D Viewport; it does not affect other editors.
- Maximize/restore acts on the area under the mouse, not necessarily the 3D Viewport.
