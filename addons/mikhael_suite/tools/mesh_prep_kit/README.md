# Mesh Prep Kit

Mesh Prep Kit is the merged successor of **Cad Prep Toolkit** and **Mesh Cleaner Plus**: one sidebar
panel for making imported meshes usable again. It welds duplicates, deletes loose geometry, converts
triangles and CAD n-gons to quads, fills holes, rebuilds normals, clears stored custom normals, drops
empty material slots, and — on request — centres origins, smart-unwraps, aligns UV texel density and
assigns a clean `<Name>-mats` material. A single **Quick Clean** button runs the whole chain in the
canonical order on the active object, the selection or the scene, with a recap of what changed.

## Installation

1. Download the addon folder or a zip of it (`mesh_prep_kit`).
2. In Blender: **Edit > Preferences > Add-ons > Install from Disk...**
3. Pick the zip (or the `__init__.py` inside the folder).
4. Enable **Mesh Prep Kit** in the add-on list.
5. If the old **Mesh Cleaner Plus** add-on is installed, disable it first: both tools register the
   same operator ids, so they cannot be enabled at the same time.

## Usage

The UI lives in the 3D Viewport sidebar:

1. Open the 3D Viewport and press **N** to show the sidebar.
2. Select the **Mesh Prep** tab.
3. Select one or more mesh objects.
4. Use the boxes from top to bottom:

   - **Quick Clean** – pick a scope (*Active*, *Selected*, *Scene*), optionally tick *Include CAD
     Extras*, then *Run Quick Clean*. *Show Recap* replays the last summary.
   - **1. Cleanup & Pivot** – *Merge by Distance*, *Merge Exact Doubles*, *Delete Loose*, *Origin to
     Geometry*, *Clear Stored Normals*.
   - **2. Topology** – *Select Cylinder N-gons* / *All N-gons* (Edit Mode), *Only Selection* /
     *Decompose N-gons* toggles, *Convert to Quads*, *Fill Holes*.
   - **3. Normals & Materials** – *Fix Normals*, *Remove Empty Slots*, *Assign <Name>-MATS*.
   - **4. UV Unwrap & Alignment** – *Auto Smart Unwrap*, *Align UV Scale (Proportional)*.
5. Edit every threshold in **Edit > Preferences > Add-ons > Mesh Prep Kit**.

Quick Clean pipeline (fixed order, each stage is a no-op on a clean mesh):

1. Merge by distance → 2. exact merge → 3. delete loose → 4. tris to quads → 5. fill holes →
6. fix normals → 7. clear stored normals (+ normal attributes, + Smooth by Angle 30°) →
8. remove empty material slots → 9. origin to geometry → 10. smart unwrap (skipped when the mesh
already has UVs) → 11. align UV scale (2+ objects) → 12. assign `<Name>-mats`.

Material assignment is deliberately **last**: the slot cleaner would otherwise delete the freshly
assigned material. *Include CAD Extras* is off by default, so Quick Clean keeps the old
Mesh Cleaner Plus behaviour unless you ask for the CAD part.

## Hotkeys

None. The add-on registers no keymaps; every action is a sidebar button.

## Operator id mapping (legacy → canonical)

All 19 legacy ids still work, so existing keymaps and scripts keep running.

| Legacy id (still registered) | Maps to | Behaviour |
|---|---|---|
| `mc45.remove_doubles_exact` | `mc45.remove_doubles_distance` | `exact=True` |
| `cadprep.merge_by_distance` | `mc45.remove_doubles_distance` | `threshold=0.0001`, `exact=False` |
| `cadprep.ngons_to_quads` | `mc45.tris_to_quads` | `decompose_ngons=True`, `only_selected=True`, 65° |
| `cadprep.clear_custom_normals` | `mc45.clear_custom_normals` | `recalc_outside=True`, `add_smooth_by_angle=True` |
| `mc45.quick_clean_scene` | `mc45.quick_clean_object` | `scope=SCENE` (or `SELECTED` via `only_selected=True`) |

Canonical operators: `mc45.quick_clean_object`, `mc45.remove_doubles_distance`, `mc45.delete_loose`,
`mc45.tris_to_quads`, `mc45.fill_holes`, `mc45.fix_normals`, `mc45.clear_custom_normals`,
`mc45.remove_empty_material_slots`, `mc45.show_recap_popup`, `cadprep.origin_to_geometry`,
`cadprep.select_ngons`, `cadprep.smart_unwrap`, `cadprep.align_uv_scale`, `cadprep.assign_mats`.

Every operator except `mc45.quick_clean_object` and the internal recap runs over **all selected
meshes** and restores the original mode and active object afterwards.

## Compatibility

- Blender 5.0 or newer (developed and tested on Blender 5.3).
- No external dependencies, standard library and `bpy`/`bmesh` only.
- Headless/background safe: no scene or window state is touched at register time, the recap popup is
  skipped in `--background`, and the icon falls back to `icon_id = 0` when no GPU is available.
- Preferences are migrated once from `mesh_cleaner_plus` on first enable, when that add-on is still
  known to Blender (merge distance, tri-to-quad angle, hole sides, inside normals, clear normals).

## Known limitations

- *Fill Holes* fills every boundary loop as one command (fill, triangulate, join to quads); loops `bmesh.ops.holes_fill` skips in 5.x are filled too. New faces are re-oriented against their neighbours, fan-triangulated and merged into quads pairwise (creases above the tris-to-quads angle stay triangulated).
- Custom normal clearing works by name heuristics: it removes non-internal `FLOAT_VECTOR` attributes
  whose name contains "normal" or ends with `_nrm`.
- Scene scope skips hidden objects by default (use *Include Hidden* to include them).
- *Align UV Scale* needs at least two objects with UV maps; decals/logos are excluded by name
  keywords (`padprint, rpet, rpert, antibacterial, postconsumo, logo`).
- *Smooth by Angle* is added from the Essentials asset library; in `--factory-startup --background`
  Blender cancels the call ("asset loading is unfinished"). The add-on ignores that failure — the
  modifier is added normally in the GUI.
- Quick Clean emits one undo step per stage, not one per object.
- The recap popup is viewport-only; in background mode the summary is limited to operator reports.
