# Edge Angle Selector

Selects mesh edges by the dihedral angle between their two adjacent faces. While the
threshold slider moves, the selection in Edit Mode updates live, which makes it quick to
find sharp creases, shallow bevels or any angle band you need to clean up before
modeling or exporting.

## Install

1. Download the `edge_angle_selector` folder (or its zip release).
2. In Blender: **Edit > Preferences > Add-ons > Install from Disk...**
3. Pick `__init__.py` (or the zip) and enable **Edge Angle Selector (Live)**.

## Usage

1. Select a mesh object and enter **Edit Mode**.
2. Open the 3D Viewport sidebar (`N`) and find the **Mesh Cleaner** tab.
3. In the **Edge Angle** panel, keep **Live Selection** enabled.
4. Set the **Rule** (≥ Threshold or ≤ Threshold) and drag **Angle** — the edge
   selection updates as you move the slider.
5. Optional filters:
   - **Include Boundary Edges** — treats open edges (only one face) as 180°, so they
     match any threshold.
   - **Only Edges Between Selected Faces** — restricts the result to edges shared by
     two already selected faces.
6. Click **Select Now** to run the selection once, or **Clear** to deselect all edges
   while keeping vertex/face selection intact.

The settings are stored per scene, so each file keeps its own threshold.

## Hotkeys

None. The add-on has no default shortcuts; assign your own in
**Preferences > Keymap** on the `eas.select_edges_by_angle_now` operator if needed.

## Compatibility

- Blender 5.0 and newer (tested on 5.3).
- No external dependencies, no Python packages required.

## Known limitations

- Works on the active mesh object in Edit Mode only; other objects are ignored.
- Non-manifold edges with more than two faces are skipped.
- Angle is measured between face normals, so flipped normals change the result.
- Boundary edges only match when **Include Boundary Edges** is enabled.
