# CAD & Hard Surface Prep Toolkit

A small cleanup kit for meshes imported from CAD and hard-surface modelling. From a single N-panel it merges coincident vertices, moves origins onto the geometry, strips imported custom split normals, converts N-gons into clean quads, aligns UV scale across objects and assigns one neutral white PBR material per mesh — the repetitive steps usually done by hand after every CAD import.

## Install

1. Download this folder as a zip (`cad_prep_toolkit.zip`, keeping the `cad_prep_toolkit/` folder and its `icons/icon.png` inside).
2. In Blender: **Edit > Preferences > Add-ons > Install from Disk...** and pick the zip.
3. Enable **CAD & Hard Surface Prep Toolkit** in the add-on list.

## Usage

The whole toolkit lives in the 3D Viewport sidebar: press `N`, open the **CAD Prep** tab.

1. **1. Cleanup & Pivot** — works in Object or Edit Mode on the selected meshes.
   - *Merge by Distance (0.1 mm)*: welds duplicate vertices; adjust the threshold in the operator panel (bottom left) after running.
   - *Origin to Geometry*: centers each origin, median or bounding-box center.
   - *Clear Custom Normals*: removes CAD custom split normals, recalculates normals outward and adds a 30° Smooth by Angle modifier.
2. **2. N-gons to Quads** — in Edit Mode, select the faces you want to fix.
   - *Select Cylinder N-gons* selects only N-gons with an even vertex count (the ones that can become quads); *All N-gons* selects every face with more than four vertices.
   - *Convert Selected to Quads* triangulates the selection and re-merges it into quads, respecting sharp edges and UV seams.
3. **3. UV Unwrap & Alignment** — in Object Mode.
   - *Auto Smart Unwrap* runs Smart UV Project on each selected mesh (66° angle limit).
   - *Align UV Scale (Proportional)* averages island scale across the selected objects; objects whose name contains one of the exclude keywords (decals, logos, print variants) are left untouched. Edit the keyword list in the operator panel.
4. **4. Materials** — *Assign Clean &lt;Name&gt;-MATS* gives every selected mesh its own `<mesh name>-mats` material with a plain white Principled BSDF (roughness 0.5, metallic 0).
5. **Extra Modeling Tools** — appears only if the running Blender exposes `mesh.auto_bridge`.

## Hotkeys

None. This add-on registers no keymaps; every action is a button in the **CAD Prep** sidebar tab.

## Compatibility

- Blender 5.0+ (developed and tested on Blender 5.3).
- No external dependencies; only `bpy`, `bmesh` and the bundled icon.
- *Smooth by Angle* relies on the Geometry Nodes asset shipped with Blender's Essentials library; if it is unavailable the add-on skips that step silently.

## Known limitations

- Only mesh objects are processed; curves, empties and CAD/STEP empties are ignored.
- UV scale alignment matches average island scale, it does not pack islands or set a target texel density.
- Decal/logo exclusion is name-based: objects must contain one of the keywords to be skipped.
- *Assign &lt;Name&gt;-MATS* clears the existing material slots of each mesh and shares a material only when the name already exists with a single user.
- The custom icon may not appear in `--background` runs (no GPU context); this is expected and does not affect operators.
