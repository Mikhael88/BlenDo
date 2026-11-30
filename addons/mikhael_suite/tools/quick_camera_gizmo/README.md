# Quick Camera Gizmo

A small on-screen button for the 3D Viewport in Camera View. Clicking it selects the
active camera, focuses the Properties editor on the Camera tab, and opens a popup menu
that lists every camera in the scene so you can switch between them in one click.
The button position and its visibility are configurable in the add-on preferences.

## Install

1. Download the `quick_camera_gizmo` folder as a `.zip` archive (zip the folder itself,
   not its contents).
2. In Blender open `Edit > Preferences > Add-ons`.
3. Click the arrow at the top right and choose `Install from Disk...`, then pick the zip.
4. Enable the checkbox next to "Quick Camera Gizmo".

## Usage

1. Open a 3D Viewport and press `Numpad 0` (or `View > Cameras > Active Camera`) to
   enter Camera View. The small camera button appears near the top-left corner.
2. Click the button: the scene camera becomes the selected/active object and the
   Properties editor switches to the Camera data tab.
3. In the popup menu that opens, click a camera name to make it the active camera,
   enter Camera View and show its properties. The current camera is marked with a
   filled radio dot.
4. Adjust the button position and whether it is shown outside Camera View in
   `Edit > Preferences > Add-ons > Quick Camera Gizmo`.

The button is drawn in the 3D Viewport only; it is not available in background mode.

## Hotkeys

No hotkeys are registered. The add-on is mouse-driven through the on-screen button.

| Key | Mode | Action |
| --- | ---- | ------ |
| -   | -    | none   |

## Compatibility

- Blender 5.0 or newer (tested on 5.3).
- No external dependencies; the icon is bundled in `icons/icon.png`.

## Known limitations

- The button is drawn in the top-left corner of each 3D Viewport in Camera View.
- Cameras hidden in the view layer can be activated but not selected in the viewport.
- The popup lists all scene cameras, including ones hidden in the Outliner.
- The button uses Blender's built-in camera icon; the custom add-on icon is shown in
  the popup menu header and the preferences panel entry.
