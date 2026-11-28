# Excluded from the release (permanent)

Removed at the owner's request on 2026-11-27. These plugins must **not** be
re-added to this repo in future updates. On 2026-11-28 the owner asked to bring
back the three Serie R locator tools (`srg_locator`, `srg_hierarchy`,
`srg_instance_locator`), which are now part of the release again. The
machine-readable list lives in
[tools/excluded.json](tools/excluded.json); the icon generator, release builder
and integration checker all skip these names automatically.

| Plugin | Folder name |
|---|---|
| AIL FX — Neon Edge Glow | `ail_fx` |
| Arch Camera Match | `arch_camera_match` |
| Auto Bridge | `auto_bridge` |
| CAD & Hard Surface Prep Toolkit | `cad_prep_toolkit` (merged into `mesh_prep_kit`) |
| Continuous Bridge | `continuous_bridge` |
| Geo Clipper | `geo_clipper` |
| GLB Optimizer Pro | `glb_optimizer_pro` |
| Mesh Cleaner Plus | `mesh_cleaner_plus` (merged into `mesh_prep_kit`) |
| Pie Rename Children | `pie_rename_children` |
| RizomUV Bridge | `rizomuv_bridge` |
| Sculpt Alt+LMB Invert | `sculpt_alt_invert` |
| Serie R — Geometry Tags | `srg_geometry_tags` |

Polished copies are archived locally outside the repo at
`C:\Users\morga\Documents\blender-addons-excluded\` (the original scripts also
remain in the live Blender addons folders, untouched).

Note: `cad_prep_toolkit` and `mesh_cleaner_plus` were merged into `mesh_prep_kit`
v2.0.0 (2026-11-27). Their sources are archived at
`C:\Users\morga\Documents\blender-addons-excluded\`, they are blocklisted here so
the old zips can never come back, and their dead "Extra Modeling Tools /
Auto Bridge" box was intentionally dropped — `bpy.ops.mesh.auto_bridge` does not
exist in Blender 5.3. No code dependency remains.