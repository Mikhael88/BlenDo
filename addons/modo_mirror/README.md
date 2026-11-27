# MODO-style Mirror

Adds a MODO-style mirror command to Blender's Edit Mode context menu: it duplicates
the current mesh selection, mirrors the duplicate along X, Y or Z and welds the
seam with a 0.0001 scene-unit merge distance. The axis is picked in a small dialog before
the operation runs, so a single entry covers all three directions.

## Install

1. Download this folder (or a zip of it).
2. In Blender: `Edit > Preferences > Add-ons > Install from Disk...` and pick the zip.
3. Enable **MODO-style Mirror Tool** if it is not enabled automatically.

## Usage

1. Enter Edit Mode on a mesh object.
2. Select the geometry to mirror (vertices, edges or faces).
3. Right-click in the 3D Viewport and choose **Mirror Selection (MODO-style)**
   from the context menu.
4. Pick the axis (X / Y / Z) in the dialog and confirm.

The mirror uses Blender's current Transform Pivot Point, exactly like
`Mesh > Mirror`. Set the pivot to **3D Cursor** (with the cursor at the origin)
to mirror across the world origin, or to **Individual Origins** to mirror each
selected island around itself.

## Hotkeys

No default hotkey. The operator is `mesh.modo_style_mirror` and can be bound in
`Preferences > Keymap` under the 3D View / Mesh keymaps if desired.

## Compatibility

- Blender 5.0+ (tested on 5.3).
- No external dependencies; the bundled icon is optional and the add-on falls
  back to the built-in mirror icon when it is missing.

## Known limitations

- Edit Mode only; it is a no-op outside mesh Edit Mode.
- Welding uses a fixed 0.0001 merge distance, so very small geometry may collapse.
- Axis is limited to the global X/Y/Z; there is no arbitrary-axis or local-axis option.
