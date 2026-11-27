# Smoothing Groups (MODO-style)

Blender has no smoothing groups: it expresses smooth/sharp shading through sharp
edges. This addon adds the MODO-style concept on top of that model. You assign
the selected faces to a group (A-Z, a-z, 0-9); borders between faces of different
groups automatically become sharp edges, while shading inside the same group stays
smooth. A face belongs to exactly one group, and the map is per-mesh (group names
are not shared between objects). Group data is stored in a FACE/INT mesh attribute
named `smoothing_group` (-1 = no group), so it is saved with the .blend file and
never adds geometry.

## Install

1. Download or zip the `smoothing_groups` folder.
2. Blender > Preferences > Add-ons > Install from Disk, pick the zip.
3. Enable "Smoothing Groups (MODO-style)" in the Add-ons list.

## Usage

1. Select a mesh object and enter Edit Mode (Tab).
2. Select the faces you want to group.
3. Press `Ctrl+Shift+G` (or use Mesh > Faces / Mesh > Edges > Smoothing Groups…) to open the manager.
4. Click a letter or digit button to assign the selected faces to that group.
   Buttons marked with `*` are already used somewhere on this mesh.
5. Repeat for the other face regions: the borders between different groups become sharp edges.
6. Use **Select** to select all faces of the active group, **Clear Groups** to
   remove the attribute, and **Hard Edge by Angle (45.3°)** to mark sharp edges by
   angle, like MODO's Hard Edge Smoothing.

## Hotkeys

| Key | Mode | Action |
| --- | --- | --- |
| `Ctrl+Shift+G` | Edit Mode (Mesh) | Open the Smoothing Groups manager (`mesh.sgroup_manager`) |
| `Ctrl+F` | Edit Mode | Face menu, contains "Smoothing Groups…" (Blender default) |

## Compatibility

- Blender 5.0+ (tested on Blender 5.3).
- No external dependencies; uses only `bpy`, `bmesh` and `bpy.utils.previews`.

## Known limitations

- Group names are single characters (A-Z, a-z, 0-9), 62 per mesh, and are not
  shared between objects.
- Only works in Edit Mode; there is no Object Mode panel.
- The sharp edges are recomputed only when faces are assigned, so editing
  topology afterwards may need a group re-assign or **Hard Edge by Angle**.
- Sharp edges are geometry state: applying **Clear Groups** leaves existing sharp
  edges alone unless "Remove Sharp Edges Too" is enabled.
