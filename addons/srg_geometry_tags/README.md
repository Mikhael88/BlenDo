# Serie R — Geometry Tags (srg_geometry_tags)

Blender add-on that groups objects by geometric cluster: identical copies, very
similar parts (same dimensions and nearly the same shape) and unique objects.
Every object in a cluster gets tags, and a dropdown in the 3D View sidebar lets
you browse the clusters, isolate one at a time, frame it, move it to a
quarantine collection, or find every equivalent of the current selection across
the scene. All analysis is position/rotation independent, so duplicates moved
around the scene still match.

## Install

1. Download/copy the `srg_geometry_tags` folder (or a zip of it).
2. Blender > **Edit > Preferences > Add-ons > Install from Disk…** and pick the
   zip, or copy the folder into your `scripts/addons` directory.
3. Enable **Serie R — Geometry Tags** in the add-on list.

## Usage

The UI lives in the 3D Viewport sidebar: press `N`, open the **Serie R** tab,
panel **Geometry Tags**.

1. Click **Analyze Geometry and Tag**. Every mesh in the scene is measured
   (vertex/face count, surface area, sorted dimensions, radial histogram) and
   tagged `srg_id` (identical), `srg_sim` (very similar) or left untagged
   (unique). The result line under the button reports the cluster counts.
2. In **Cluster Browser** pick **Category** (*Identical* or *Very Similar*).
3. Optionally type in **Filter** to narrow the dropdown by cluster id or name
   (for example `screw`, `door`, `ID003`).
4. Choose a cluster from the **Cluster** dropdown. Entries are labelled
   `ID001 — 3× Panel · 1200×600×18 mm` (cluster id, count, dominant base name,
   bounding dimensions in millimetres).
5. Click **Isolate Cluster** to hide everything else and select/frame the
   cluster, or **Select Only** to select and frame without hiding the rest.
   **Show All** clears the isolation.
6. **Cluster of Active Object** jumps the dropdown to the cluster of the active
   object.
7. **Equivalents of Multiple Objects**: with several parts selected, choose a
   search mode (**Parts: identical + similar**, **Parts: identical only**,
   **Parts: similar only**, **Group (assembly)**), set the minimum size in mm to
   skip small hardware, then click **Find Equivalents**. **Reselect Last Result**
   repeats the previous search without recomputing it.
8. **Quarantine** moves the current cluster into a `ZZ_*` collection without
   deleting anything. **Export JSON Report** writes `srg_clusters.json` next to
   the current `.blend` file (keys: cluster id, `n`, `objects`).

## Hotkeys

None. The add-on registers no keymaps; all actions are buttons in the
**Serie R > Geometry Tags** panel.

## Compatibility

- Blender 5.0 or newer (developed and tested on Blender 5.3).
- No external dependencies: standard library + `bpy` only. `numpy` is used
  when available (it ships with Blender) and a pure-Python fallback runs
  otherwise.

## Known limitations

- Tags are custom object properties (`srg_id`, `srg_sim`, `srg_lbl`, …), not a
  UI list; they are only refreshed when you run **Analyze Geometry and Tag**.
- Stale `srg_sim` tags on objects that stopped matching are not cleared, only
  `srg_id`; re-analyze after big edits.
- "Similar" is a tolerance test (5 mm per side, 20% vertex/area, histogram
  distance 0.10), not a full shape-matching algorithm; heavily remeshed or
  re-scaled parts may fall into different clusters.
- Cluster dropdown is capped at 400 entries; use **Filter** on bigger scenes.
- The quarantine collection is created at scene root and objects are unlinked
  from all their previous collections.
