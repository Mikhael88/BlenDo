# Mesh Cleaner Plus

Mesh Cleaner Plus is a MODO-style cleanup toolkit for mesh objects in Blender. It bundles the
everyday "make this mesh sane again" steps into one sidebar panel: merge vertices (exact
duplicates or by distance), delete loose geometry, convert triangles to quads with a BMesh-based
pass that respects UVs, sharp edges and materials, fill boundary holes, recalculate normals, clear
stored split/custom normals, drop unused material slots, and run the whole chain at once on the
active object or over every mesh in the scene (with a recap popup listing what changed).

## Installation

1. Download the addon folder or a zip of it (`mesh_cleaner_plus`).
2. In Blender: **Edit > Preferences > Add-ons > Install from Disk...**
3. Pick the zip (or the `__init__.py` inside the folder).
4. Enable **Mesh Cleaner Plus** in the add-on list.

## Usage

The UI lives in the 3D Viewport sidebar:

1. Open the 3D Viewport and press **N** to show the sidebar.
2. Select the **Mesh Cleaner** tab.
3. Select a mesh object (the cleanup buttons are disabled when the active object is not a mesh).
4. Use one of the groups:

   - **Merge & Loose** – *Merge Exact Doubles* (distance 0), *Merge by Distance* (threshold from
     the add-on preferences), *Delete Loose*.
   - **Topology** – *Tris to Quads* (maximum angle from the preferences), *Fill Holes* (optional
     side limit).
   - **Normals & Materials** – *Fix Normals*, *Clear Stored Vertex Normals*, *Remove Empty
     Material Slots*.
   - **Quick Clean (Active Object)** – runs merge by distance, exact merge, delete loose, tris to
     quads, fill holes, normals, custom normal clearing (optional) and material slot cleanup in a
     single undo step.
   - **Scene** – *Quick Clean All Meshes* or *Quick Clean Selected Meshes*, followed by a recap
     popup with per-object and total counts.

Defaults for the threshold values are edited in **Edit > Preferences > Add-ons > Mesh Cleaner
Plus > Defaults**.

Notes:

- Cleanup operators work on the active object and switch it to Edit Mode internally, then return
  it to Object Mode.
- *Merge by Distance*, *Tris to Quads*, *Fill Holes* and *Fix Normals* read their thresholds from
  the preferences when launched from the panel.

## Hotkeys

None. The add-on registers no keymaps; every action is a sidebar button. Operator ids are kept
stable so existing user shortcuts such as `bpy.ops.mc45.tris_to_quads()` keep working.

## Compatibility

- Blender 5.0 or newer (developed and tested on Blender 5.3).
- No external dependencies, standard library and `bpy`/`bmesh` only.
- Headless/background safe: no scene or window state is touched at register time, and the recap
  popup is skipped in `--background` (reports are still emitted).

## Known limitations

- *Fill Holes* fills every boundary loop; there is no per-loop selection filter.
- Custom normal clearing works by name heuristics: it removes non-internal `FLOAT_VECTOR`
  attributes whose name contains "normal"/"normals" or ends with `_nrm`.
- Scene Quick Clean processes every mesh object in the view layer; hidden or disabled objects are
  included when running "All Meshes".
- The recap popup is viewport-only; in background mode the summary is limited to operator reports.
