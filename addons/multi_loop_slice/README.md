# Multi Curved Loop Cut

Multi Curved Loop Cut inserts one or more loop cuts across **several selected edge rings at once**,
keeping the original curvature instead of producing flat, evenly spaced cuts. It is a thin, focused
front-end over `bmesh.ops.subdivide_edges()`: every selected edge is split at the same relative
position, with an adjustable smoothing amount and falloff, so hand-picked rings on cylinders, tubes
or organic shapes get evenly curved loops in a single undoable step.

## Installation

1. Download or clone this folder and zip the `multi_loop_slice` directory (the zip must contain
   `__init__.py` at its root, next to the `icons` folder).
2. In Blender: **Edit > Preferences > Add-ons > Install from Disk...**, pick the zip.
3. Enable **Multi Curved Loop Cut** in the add-on list.

## Usage

1. Select a mesh object and enter **Edit Mode** (`Tab`).
2. Switch to **Edge** select mode (`2`).
3. Select one edge per ring you want to cut — `Alt+Ctrl+Click` selects a full edge ring.
   Loops do not work: the tool needs rings (edges running across the surface).
4. Open the 3D Viewport sidebar (`N`) and go to the **Multi Loop** tab, or use
   **Edge > Multi Curved Loop Cut** in the Edge menu.
5. Press **Multi Curved Loop Cut**, then tune the parameters in the operator panel
   (bottom-left, or `F9`):
   - **Cuts** — number of loops per ring (1–64).
   - **Position** — where the cuts sit relative to the two borders (0 = one side, 0.5 = center).
   - **Curvature** — smoothing amount that preserves the original surface curvature (0–2).
   - **Falloff** — falloff curve used by the smoothing.
   - **Respect Edge Sharp** — skips edges tagged as non-smooth (sharp).

## Hotkeys

No default hotkey is assigned; the operator can be bound in
**Preferences > Keymap** as `mesh.multi_curved_loopcut` (3D View, Mesh mode).

| Key | Mode | Action |
| --- | --- | --- |
| `Alt+Ctrl+Click` | Edit Mode (Edge) | Select an edge ring (Blender built-in, prerequisite) |
| `F9` | Edit Mode | Re-open the operator panel to tweak the last cut |

## Compatibility

- Blender 5.0 or newer (tested on Blender 5.3).
- No external dependencies: standard library, `bpy` and `bmesh` only.
- Uses only `bmesh.ops.subdivide_edges()` parameters available in Blender 5.x.

## Known limitations

- Only edge **rings** produce the intended result; selecting loops cuts along the wrong direction.
- Edge **Sharp** detection relies on the "smooth" edge flag and is therefore approximate.
- The cut is a plain subdivision (grid fill is off), so the touched faces become n-gons and may
  need a manual cleanup afterwards.
- Works on the active mesh object only; multi-object editing is not handled.
