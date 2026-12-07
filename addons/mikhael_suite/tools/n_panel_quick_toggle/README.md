# N-Panel Quick Toggle

Right-click any button inside a 3D Viewport (or editor) N-panel drawn by an add-on or
extension to see **Disable Add-on: \<Name\>** directly in the button context menu.

## Install

Included in the **Mikhael Addons Suite** (recommended), or install standalone:

1. Download this folder (or `n_panel_quick_toggle.zip`).
2. In Blender: `Edit > Preferences > Add-ons > Install from Disk...` and pick the zip.
3. Enable **N-Panel Quick Toggle**.

## Usage

1. Enable **N-Panel Quick Toggle**.
2. Right-click any button or property inside an add-on's sidebar panel.
3. Choose **Disable Add-on: \<Name\>** from the context menu (`qt.disable_addon`).

## Hotkeys

No default hotkey. Integrates into Blender's button right-click context menu (`UI_MT_button_context_menu`).

## Compatibility

- Blender 5.0+ (tested on Blender 5.3).
- No external dependencies.

## Known limitations

- Panels are hooked once during `register()`. Add-ons enabled *after* N-Panel Quick Toggle are not hooked until you disable and re-enable N-Panel Quick Toggle.
- All tools bundled inside the **Mikhael Addons Suite** share the suite module, so disabling from one suite panel would disable the whole suite; use the suite's Preferences checkboxes to toggle individual suite tools.
