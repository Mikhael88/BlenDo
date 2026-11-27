# Excluded from the release (permanent)

Removed at the owner's request on 2026-11-27. These plugins must **not** be
re-added to this repo in future updates. The machine-readable list lives in
[tools/excluded.json](tools/excluded.json); the icon generator, release builder
and integration checker all skip these names automatically.

| Plugin | Folder name |
|---|---|
| AIL FX — Neon Edge Glow | `ail_fx` |
| Arch Camera Match | `arch_camera_match` |
| Auto Bridge | `auto_bridge` |
| Continuous Bridge | `continuous_bridge` |
| Geo Clipper | `geo_clipper` |
| GLB Optimizer Pro | `glb_optimizer_pro` |
| Pie Rename Children | `pie_rename_children` |
| RizomUV Bridge | `rizomuv_bridge` |
| Sculpt Alt+LMB Invert | `sculpt_alt_invert` |
| Serie R — Geometry Tags | `srg_geometry_tags` |
| Serie R — Hierarchy Select | `srg_hierarchy` |
| Serie R — Instance on Locator | `srg_instance_locator` |
| Serie R — Origin + Locator | `srg_locator` |

Polished copies are archived locally outside the repo at
`C:\Users\morga\Documents\blender-addons-excluded\` (the original scripts also
remain in the live Blender addons folders, untouched).

Note: `cad_prep_toolkit` still contains a guarded "Extra Modeling Tools" box
that appears only if some installed addon provides `mesh.auto_bridge`; with
Auto Bridge excluded it simply never shows. No code dependency remains.