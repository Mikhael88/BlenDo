# Outliner Parent Focus

Enhances Blender's Outliner for deep parent/child hierarchies: automatically expands parent
chains to the active object, optionally isolates selected objects with their expanded parents,
tints parent rows directly in the Outliner using a theme-matched red highlight, and provides a
one-click parent pill in the Outliner header to jump to the direct parent (`Shift+Click` keeps
selection).

## Install

Included in the **Mikhael Addons Suite** (recommended), or install standalone:

1. Download this folder (or `outliner_parent_focus.zip`).
2. In Blender: `Edit > Preferences > Add-ons > Install from Disk...` and pick the zip.
3. Enable **Outliner Parent Focus**.

## Usage

1. Open an **Outliner** editor in **View Layer** or **Scenes** display mode.
2. Use the header toggles added by the tool:
   - **Auto**: auto-expands parent hierarchies and scrolls to the active object.
   - **Solo**: isolates selected objects in the Outliner while keeping parent hierarchies open.
   - **Red icon**: toggles the GPU red row highlight on parent/ancestor rows.
3. Click the red parent pill button in the Outliner header to select the direct parent (`Shift+Click` adds the parent to the current selection).

## Hotkeys

No default hotkey. All controls live in the Outliner header (`Outliner > Header`).

## Compatibility

- Blender 5.0+ (tested on Blender 5.3).
- No external dependencies.

## Known limitations

- Works in Outliner `VIEW_LAYER` and `SCENES` display modes only.
- GPU parent-row tinting samples the Outliner framebuffer; custom themes with very low contrast between active row and background may need a custom red color in Preferences.
