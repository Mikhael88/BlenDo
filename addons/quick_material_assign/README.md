# Quick Material Assign (Alt+M)

MODO-style material assignment for Blender. In Edit Mode with face select active, press
**Alt+M** to drop a material onto the selected faces; the material is created (or reused)
and added to the mesh's material slots automatically. Plain **M** stays Blender's Merge,
and the operator is also available as a button in the 3D View sidebar.

## What it does

- Assigns one material (default `NewMaterial`) to every selected face of the active mesh.
- Creates the material if it does not exist yet, and appends it as a slot only once.
- Refuses to run unless face select mode is active, so it never fights with vertex/edge
  workflows, and warns when nothing is selected.
- Registers a single shortcut, Alt+M, inside the add-on keymap only (no user keymap edits).

## Install

1. Download or zip the `quick_material_assign` folder (the add-on is a package:
   `__init__.py` + `icons/`).
2. In Blender: **Edit > Preferences > Add-ons > Install from Disk…** and pick the zip.
3. Enable **Quick Material Assign (Alt+M)**.

## Usage

1. Select a mesh object and enter Edit Mode (`Tab`).
2. Switch to face select mode (`3`).
3. Select the faces to paint.
4. Press **Alt+M**, or open the 3D View sidebar (`N`) and use the
   **MODO Tools > Quick Material Assign** panel button.
5. Press `F9` right after to change the material name in the operator panel; the same name
   is reused (not duplicated) on later runs.

## Hotkeys

| Key | Mode | Action |
| --- | --- | --- |
| Alt+M | Edit Mode (Mesh keymap) | `object.assign_material_altm` — assign material to selected faces |
| M | Edit Mode | Unchanged: Blender's Merge |

The shortcut lives in the add-on keymap (`keyconfigs.addon`), so it disappears when the
add-on is disabled and never overrides Blender's default `M`.

## Compatibility

Blender 5.0+ (tested on 5.3). No external dependencies; only `bpy` and standard library.
The panel icon comes from `icons/icon.png` and is loaded with `bpy.utils.previews`
(no icon is shown in `--background` runs, which is expected).

## Known limitations

- Assigns a single material per run; it does not pick from existing slots or show a material
  browser.
- The material name is edited through the operator's redo panel (`F9`), not from the sidebar.
- Works on the active mesh object only; multi-object Edit Mode assigns to the active object.
