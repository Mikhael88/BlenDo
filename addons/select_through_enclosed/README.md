# Select Through Enclosed (Box / Circle / Lasso)

A select-through tool for the 3D Viewport: drag a Box, Circle or Lasso area and
only the elements **fully inside** it are added to the selection, regardless of
what is in front of them. Works in Object Mode (objects are enclosed when their
whole bounding box is inside the area) and in Edit Mode on meshes (vertices,
edges and faces, following the current mesh select mode). Elements that are
only partially inside the area are ignored, so you never grab a mesh or a face
that pokes outside the drawn shape.

## Install

1. Download the `select_through_enclosed` folder and zip it (the zip must contain
   the folder with `__init__.py` and `icons/icon.png` inside).
2. In Blender: **Edit > Preferences > Add-ons > Install from Disk…**, pick the zip.
3. Enable **Select Through Enclosed (Box / Circle / Lasso)** if it is not enabled
   automatically.

## Usage

1. Open a 3D Viewport in Object Mode or Edit Mode on a mesh.
2. Pick the selection tool shape you want in the toolbar (Box Select, Circle
   Select or Lasso Select). The add-on follows the active tool; Box is the
   fallback.
3. Hold **Shift + Alt** and drag with **Middle Mouse**. The add-on draws its own
   highlight overlay for the area.
4. Release **Middle Mouse** to apply. The matching elements are added to the
   existing selection.
5. To remove instead of add, hold **Ctrl + Shift + Alt** while dragging with
   **Middle Mouse**: the overlay turns red and the enclosed elements are
   deselected.
6. For Circle Select, use the mouse wheel or `[` / `]` during the drag to change
   the circle radius.
7. Press **Esc** or **Right Mouse** to cancel (Circle applies live while dragging,
   so cancelling keeps the last applied step).

The panel **View3D > Sidebar (N) > Select > Select Through Enclosed** shows the
shortcut reminder.

## Hotkeys

| Key | Mode | Action |
| --- | --- | --- |
| Shift + Alt + Middle Mouse (drag) | Object Mode, Edit Mode (mesh) | Draw the selection area and add enclosed elements |
| Ctrl + Shift + Alt + Middle Mouse (drag) | Object Mode, Edit Mode (mesh) | Draw the selection area and deselect enclosed elements |
| Mouse wheel / `[` / `]` | Circle drag | Shrink / grow the circle radius |
| Esc / Right Mouse | During the drag | Cancel (Box/Lasso) or stop (Circle) |

## Compatibility

- Blender 5.0+ (tested on Blender 5.3).
- No external dependencies; no Python packages beyond Blender's own `bpy`,
  `bmesh` and `gpu` modules.
- Uses the add-on keymap (`keyconfigs.addon`), so it never touches your personal
  or default keymaps. Uninstalling/ disabling removes its shortcut.

## Known limitations

- Only mesh objects are supported in Edit Mode; other editable types are ignored.
- Object Mode enclosure is tested on the object bounding box, so a rotated object
  can be rejected even if all its visible geometry is inside the area.
- Hidden elements (`hide`, `hide_select`) are never selected.
- Circle mode applies the selection continuously while dragging, so it does not
  offer a single "preview then commit" step like Box and Lasso.
