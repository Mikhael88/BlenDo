# Retired / excluded from release

These stay in the live Blender folders; they are NOT part of this repo.

## Duplicates (best version kept)
| Retired | Kept instead | Why |
|---|---|---|
| sculpt_alt_invert_only_v1_0_1.py | sculpt_alt_invert (v1_0_3) | older copy, register crash |
| disable-emulate-3mouse-buttons.py | sculpt_alt_invert (v1_0_3) | same tool, broken register on 5.3 |
| camera_match.py | arch_camera_match | superseded (v1.4, multi-ground pins) |
| center_and_ground_addon.py | auto_align_ground | overlapping centering/grounding |
| center_objects.py | auto_align_ground | overlapping centering |
| crea_locatore_addon.py | srg_locator | overlapping locator creation |
| pie-menu-MODO-style-view.py (4.4) | modo_view_pie (v1.5) | older copy |
| blender-modo-bridge.py (4.3/4.4) | modo_workflow_suite / rizomuv_bridge | no bl_info, superseded |
| zbrush for Blender.py (4.4) | multires_hotkeys | same D/Shift+D tool; its unique Ctrl+D subdivide merged into multires_hotkeys; it also destructively edited user keymaps |

## Merged into mesh_prep_kit
Both plugins were folded into `addons/mesh_prep_kit` (**v2.0.0**, 2026-11-27). Their sources are
archived outside the repo at `C:\Users\morga\Documents\blender-addons-excluded\` and both names are
on the permanent blocklist in `tools/excluded.json`. All 19 legacy `bl_idname`s are still registered
by the merged addon.

| Retired | Replaced by | Why |
|---|---|---|
| cad_prep_toolkit (v1.1.0) | mesh_prep_kit (v2.0.0) | merged into mesh_prep_kit v2.0.0 |
| mesh_cleaner_plus (v1.2.0) | mesh_prep_kit (v2.0.0) | merged into mesh_prep_kit v2.0.0 |

Legacy → canonical operator id mapping (copied from `addons/mesh_prep_kit/README.md`):

| Legacy id (still registered) | Maps to | Behaviour |
|---|---|---|
| `mc45.remove_doubles_exact` | `mc45.remove_doubles_distance` | `exact=True` |
| `cadprep.merge_by_distance` | `mc45.remove_doubles_distance` | `threshold=0.0001`, `exact=False` |
| `cadprep.ngons_to_quads` | `mc45.tris_to_quads` | `decompose_ngons=True`, `only_selected=True`, 65° |
| `cadprep.clear_custom_normals` | `mc45.clear_custom_normals` | `recalc_outside=True`, `add_smooth_by_angle=True` |
| `mc45.quick_clean_scene` | `mc45.quick_clean_object` | `scope=SCENE` (or `SELECTED` via `only_selected=True`) |

## Third-party (not ours to redistribute)
BlenderGIS, TexTools, SimpleBake, Realtime Materials, Quad Remesher Bridge,
keKit Pro, YT Tools, Blender Loom, Blender MCP (all copies), Bevel After Boolean (bab_port).

## Junk
.bak files, __MACOSX, __pycache__, "Nuovo Documento di testo.py", UVtransfer.py (no bl_info),
install_overwrite_save.py, test_addon_installation.py, schermata-laterale-UV.py,
gltf2_io_draco_compression_extension.py (glTF exporter fragment),
blender-plugin (2).py (Andrea Baino / Cosmo Studio - someone else's tool),
xol_link (4.4, unidentified).
