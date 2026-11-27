# Serie R — Instance on Locator

Places the selected mesh on one or more selected locators (Empty objects) as a
**shared-mesh instance** (linked duplicate, like `Alt+D`), aligning the mesh's
center with the locator's origin and optionally taking the locator's rotation.
The instance can be parented to the locator, so moving or rotating the locator
moves the whole part. A "skip occupied locators" option makes the command
repeatable without creating duplicates.

## Install

1. Download / zip the `srg_instance_locator` folder (a zip of the folder itself).
2. Blender → `Edit > Preferences > Add-ons > Install from Disk…`, pick the zip.
3. Enable **Serie R - Instance on Locator**.

## Usage

UI: 3D Viewport → `N` sidebar → **Locator** tab → **Instance on Locator** panel.

1. In Object Mode, select the **mesh** you want to instance (source object).
2. `Shift`-select the **locator** (Empty) you want to place it on — one mesh
   plus one or more locators. Selection order does not matter as long as both
   are selected; the last selected object stays active.
3. Press `Alt+Shift+I`, or click **Instance on Locator** in the panel.

Options in the panel:

| Option | Meaning |
| --- | --- |
| Create Instance | On: linked duplicate sharing the mesh data. Off: moves the original mesh (requires exactly 1 mesh + 1 locator). |
| Align Rotation to Locator | On: the instance takes the locator's rotation. Off: keeps the source rotation (position only). |
| Parent to Locator | On: the locator becomes the instance's parent. |
| Skip Occupied Locators | On: locators already holding an instance of this mesh (within 1 mm) are skipped. |

The panel shows how many meshes and locators are currently selected, so a wrong
selection is visible before running the command.

## Hotkeys

| Key | Mode / editor | Action |
| --- | --- | --- |
| `Alt+Shift+I` | Object Mode (3D Viewport) | Instance on Locator |

The shortcut is registered in the add-on keymap (`Object Mode`, region
`WINDOW`), so it never overwrites your own keymap and disappears when the add-on
is disabled. Change it in `Preferences > Keymap > Add-ons` if it clashes.

## Compatibility

- Blender 5.0+ (developed and tested on Blender 5.3), Windows/macOS/Linux.
- No external dependencies; only bundled `numpy`, `bpy` and `mathutils`.

## Known limitations

- Alignment uses object bounding-box centers (computed from vertices for
  meshes), so asymmetrical meshes are centered on their bbox, not their visual
  mass or origin.
- Mirroring is not transferred; only location, rotation (locator or source) and
  the source scale are used.
- Move mode (Create Instance off) is limited to exactly one mesh and one locator.
- Locators must be actual Empty objects; meshes used as locators are ignored.
