# Selection Memory

Per-mode selection memory for Mesh Edit Mode, MODO-style: vertex, edge and face
mode each keep their own selection, so switching component mode no longer
re-converts (and loses) what you had selected. Pressing `1`, `2` or `3` switches
mode and restores the selection that mode remembered.

## Install

1. Zip the `selection_memory` folder (or download the release zip).
2. Blender > Preferences > Add-ons > **Install from Disk** > pick the zip.
3. Enable **Selection Memory**.

## Usage

1. Enter Edit Mode on a mesh object (`Tab`).
2. Select some vertices, press `2`, select some edges, press `3`, select some faces.
3. Press `1` / `2` / `3` again: the previous selection of that mode comes back.
4. The panel lives in the 3D Viewport sidebar (`N`) > **SelMem** tab. It shows the
   stored selection counts and lets you toggle memory or reset it for the active object.
5. Mode changes made from the header buttons or `Ctrl+Tab` are also tracked
   (the add-on runs a small background timer that mirrors the same logic).

## Hotkeys

| Key | Mode | Action |
|-----|------|--------|
| `1` | Mesh Edit Mode | Vertex mode + restore vertex selection (`mesh.switch_mode_mem`) |
| `2` | Mesh Edit Mode | Edge mode + restore edge selection (`mesh.switch_mode_mem`) |
| `3` | Mesh Edit Mode | Face mode + restore face selection (`mesh.switch_mode_mem`) |

**Deliberate override:** these keys replace Blender's native `1`/`2`/`3`
select-mode shortcuts in Mesh Edit Mode. The add-on only adds them to its own
keymap, so disabling the add-on restores the defaults. If you have another
add-on bound to the same keys in the `Mesh` keymap, one of them will win
depending on load order.

## Compatibility

- Blender 5.0+ (tested on 5.3).
- No external dependencies.

## Known limitations

- Selection is remembered by element index, not by topology. Editing the mesh
  (subdivide, delete, remesh) can make a restored selection point at different
  elements; press **Reset Selection Memory** in the panel to clear it.
- Memory is keyed by object name, so two objects with the same name cannot hold
  separate memories.
- Memory lives only for the Blender session; it is not saved in the .blend file.
- The override applies in Mesh Edit Mode only; the operator is a safe no-op
  elsewhere.
