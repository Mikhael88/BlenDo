# Auto Align & Ground

One-click object prep for Blender: it sets the origin on the geometry, centers the
object on X/Y, drops its base onto the floor plane (Z=0) and applies all
transforms, leaving every processed object clean, at the world origin and ready
for export or further modeling. Works on a single object or on a whole selection,
either one by one or as a group that keeps its internal spacing.

## Install

1. Download the `auto_align_ground` folder (or its zip).
2. In Blender: **Edit > Preferences > Add-ons > Install from Disk...**
3. Pick the zip and enable **Auto Align & Ground** in the add-on list.

## Usage

1. Select one or more objects in the 3D Viewport (Object Mode).
2. Open the Sidebar with `N` and go to the **Align & Ground** tab (tab name is
   configurable in the add-on preferences).
3. Choose which steps to run in the **Steps** box:
   - **Origin to Geometry First** – moves the origin to the geometry center.
   - **Center on X & Y** – moves the object to X=0, Y=0.
   - **Ground Base to Floor (Z=0)** – puts the lowest point on the floor.
   - **Apply All Transforms** – bakes location, rotation and scale.
4. Pick a **Mode**: *Individual* aligns each object separately, *Collective*
   keeps the selection together as one unit.
5. Choose the **Final Pivot**: *Base Center (Floor)* or *Geometry Center*.
6. Press **Align & Ground Selected**.

The same action is also in the Object menu: **Object > Transform > Auto Align &
Ground (Floor Z=0)**, and in the object context menu (`Right Mouse Button`).

## Hotkeys

| Key | Mode | Action |
| --- | --- | --- |
| none | — | This add-on ships no default hotkey. |

## Compatibility

- Blender 5.0 or newer (tested on 5.3).
- No external add-ons or Python dependencies required.

## Known limitations

- Origins and transforms are modified destructively; undo with `Ctrl+Z` if needed.
- Objects sharing mesh data are made single-user automatically only when
  **Make Single User** is enabled; otherwise applying transforms may be skipped
  with a warning.
- Grounding uses the world-space bounding box, so animation and modifiers that
  change the evaluated mesh at a later frame are not taken into account.
