# Selection UX

Select and deselect objects through occluding geometry using transient X-Ray ray picking, and automatically distinguish active (selected) meshes from inactive (unselected) meshes in the 3D Viewport using separate display modes and inactive geometry fade controls.

## Install

Install the **BlenDo** extension zip from `dist/` (or use the auto-updating repository described in the main README), enable it, then flag **Selection UX** in BlenDo Preferences.

## Usage

1. Open the 3D Viewport in **Object Mode**.
2. Press **Alt + Left Mouse** over overlapping meshes to select the farthest object along the cursor ray (transient X-Ray select-through).
3. Press **Ctrl + Alt + Left Mouse** over overlapping meshes to deselect the farthest object along the cursor ray.
4. Open **3D Viewport > Sidebar (N) > UX > Selection Display** to configure display differentiation:
   - Toggle **Make Active Different from Inactive** to automatically switch selected meshes to the **Active** display type (`Default`, `Solid`, `Wireframe`, `Bounds`) and unselected meshes to the **Inactive** display type.
   - Optionally enable **Fade Inactive Geometry** and adjust **Fade Alpha**.
   - Click **Apply Now** to force-refresh all meshes in the active scene.

## Hotkeys

| Key | Mode | Action |
|---|---|---|
| Alt + Left Mouse | Object Mode (3D View) | Select farthest mesh under cursor (select through) |
| Ctrl + Alt + Left Mouse | Object Mode (3D View) | Deselect farthest mesh under cursor (deselect through) |

## Compatibility

- Blender **5.0+** (tested on 5.3).
- Standard library + `bpy` only; no external dependencies.
- Registers shortcuts only in `keyconfigs.addon` and restores original mesh `display_type` values when disabled or unregistered.

## Known limitations

- Select/deselect through and active/inactive display switching operate on **Mesh** objects in **Object Mode**.
- Ray-cast selection picks the farthest intersecting mesh along the cursor ray rather than cycling through intermediate layers.
