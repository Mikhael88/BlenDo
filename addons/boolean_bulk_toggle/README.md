# Boolean Bulk Toggle

One button (or `Ctrl+Shift+B`) to disable every Boolean modifier on the selected
objects and one to bring them back exactly as they were. The addon remembers each
object's viewport/render state per modifier, so re-enabling does not blindly turn
on Booleans you had already switched off manually. Useful when a heavy Boolean
stack makes the viewport sluggish while you model.

## Install

1. Download the `boolean_bulk_toggle` folder (or zip it).
2. Blender > Preferences > Add-ons > Install from Disk and pick the zip
   (or copy the folder into your `scripts/addons` directory).
3. Enable **Boolean Bulk Toggle** in the Add-ons list.

## Usage

1. Select the objects whose Boolean modifiers you want to mute.
2. Open the 3D Viewport sidebar with `N` and switch to the **Booleans** tab.
3. Pick a **Scope**: *Selected* or *Whole Scene*.
4. Press **Disable All** (or **Enable All** when nothing is active). The status
   line above the button shows how many Booleans are active out of the total found.
5. The smaller **Disable** / **Enable** buttons apply one direction only.
6. Optional: **Also Affect Render** also switches render visibility, and
   **Include Untouched Booleans** makes *Enable* turn on Booleans the addon never
   disabled.

## Hotkeys

| Key | Mode | Action |
| --- | --- | --- |
| `Ctrl+Shift+B` | Object Mode | `object.boolean_bulk_toggle` (toggle, same as the main button) |

The shortcut is registered in the `Object Mode` keymap and can be changed in
Preferences > Keymap > Object Mode.

## Compatibility

- Blender 5.0+ (tested on 5.3).
- No external dependencies.

## Known limitations

- Only `BOOLEAN` modifiers are handled; other modifier types are ignored.
- The previous state is stored per object, so duplicating an object copies the
  snapshot too, and renaming a modifier loses its snapshot.
- When **Also Affect Render** is off, only viewport visibility is toggled and the
  render state is left as is.
