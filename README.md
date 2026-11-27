# Blender Addons

A collection of independent workflow tools for **Blender 5.x** (tested on 5.3), built around
MODO-style modeling habits, architectural camera work, sculpting shortcuts, render passes and
optimized asset export.

Browse the catalog with icons and usage notes on the **[GitHub Pages site](docs/index.html)**
(published URL added at release time), or use the table below.

## Install

1. Download the zip of the tool you want from `dist/` (or the Pages site).
2. Blender → Edit → Preferences → Add-ons → **Install from Disk…** → pick the zip.
3. Enable the addon. Each tool is independent — install only what you need.

## Catalog

| Tool | Category | What it does | Docs |
|---|---|---|---|
| AIL FX — Neon Edge Glow | Object | Fast neon edge-glow for architectural scenes | [read](addons/ail_fx/README.md) |
| Arch Camera Match | Camera | Photo camera matching with ground pins, tilt-shift, depth anchors | [read](addons/arch_camera_match/README.md) |
| Asset Optimizer | Import-Export | GLB export with texture resize, decimation, KTX2/PNG, Draco/Meshopt | [read](addons/asset_optimizer/README.md) |
| Auto Align & Ground | Object | Origin to geometry, center X/Y, base to Z=0, apply transforms | [read](addons/auto_align_ground/README.md) |
| Auto Bridge | Mesh | MODO-style auto bridge, all-quad, Ctrl+Shift+B | [read](addons/auto_bridge/README.md) |
| Batch Camera Render | Render | Background multi-camera render queue with reorderable list | [read](addons/batch_camera_render/README.md) |
| Boolean Bulk Toggle | Object | Enable/disable all Boolean modifiers on selection at once | [read](addons/boolean_bulk_toggle/README.md) |
| CAD & Hard Surface Prep Toolkit | Mesh | Merge doubles, normals cleanup, n-gons to quads, UV scale align | [read](addons/cad_prep_toolkit/README.md) |
| Continuous Bridge | Mesh | MODO-style continuous bridge with live preview, Alt+Ctrl+Shift+B | [read](addons/continuous_bridge/README.md) |
| Cycles Fixed-Res IPR | Render | Locked-resolution GPU Cycles preview with fast denoise | [read](addons/cycles_fixed_ipr/README.md) |
| Edge Angle Selector | Mesh | Select edges by dihedral angle with live threshold | [read](addons/edge_angle_selector/README.md) |
| Electric Flow Arrows | Animation | Animated flow arrows with separate easing and repetitions | [read](addons/electric_flow_arrows/README.md) |
| Geo Clipper | Render | Cycles clip volumes with per-object camera-ray toggles | [read](addons/geo_clipper/README.md) |
| GLB Optimizer Pro | Import-Export | Hierarchical GLB export, weighted decimation, WebP | [read](addons/glb_optimizer_pro/README.md) |
| Mesh Cleaner Plus | Mesh | MODO-style cleanup: tris→quads, holes, loose, normals, materials | [read](addons/mesh_cleaner_plus/README.md) |
| MODO Mirror | Mesh | Mirror selection with axis choice, MODO-style | [read](addons/modo_mirror/README.md) |
| MODO Passes | Render | Scene-state render pass variants with batch rendering | [read](addons/modo_passes/README.md) |
| MODO View Pie | 3D View | MODO-style view pie on Ctrl+Space | [read](addons/modo_view_pie/README.md) |
| MODO Workflow Suite | 3D View | Action centers, dynamic cursor, selection axes, pies, primitives | [read](addons/modo_workflow_suite/README.md) |
| Multi Curved Loop Cut | Mesh | Curved loop cuts on multiple edge rings | [read](addons/multi_loop_slice/README.md) |
| Multi-Object Material Assign | Material | Assign material to faces across all multi-edit objects | [read](addons/multi_object_material_assign/README.md) |
| Multires Hotkeys | Sculpt | D / Shift+D multires levels, Ctrl+D subdivide | [read](addons/multires_hotkeys/README.md) |
| Pie Rename Children | 3D View | Mouse-forward pie to rename children by parent hierarchy | [read](addons/pie_rename_children/README.md) |
| Quick Camera Gizmo | Camera | On-screen gizmo to select/switch cameras in camera view | [read](addons/quick_camera_gizmo/README.md) |
| Quick Material Assign | Material | Alt+M material assign on faces; M stays merge | [read](addons/quick_material_assign/README.md) |
| Real World UV Scale | UV | Scale UVs to real-world size from area or edge reference | [read](addons/real_world_uv_scale/README.md) |
| RizomUV Bridge | UV | OBJ round-trip to RizomUV and UV reimport | [read](addons/rizomuv_bridge/README.md) |
| Sculpt Alt+LMB Invert | Sculpt | Alt+LMB invert in Sculpt only, emulate-3-button restored elsewhere | [read](addons/sculpt_alt_invert/README.md) |
| Select Through Enclosed | 3D View | Box/circle/lasso select-through of fully enclosed elements | [read](addons/select_through_enclosed/README.md) |
| Selection Memory | Mesh | Per-mode selection memory on 1/2/3, MODO-style | [read](addons/selection_memory/README.md) |
| Smoothing Groups | Mesh | Per-face smoothing groups → sharp edges, Ctrl+Shift+G | [read](addons/smoothing_groups/README.md) |
| Serie R — Geometry Tags | Object | Cluster objects by geometry similarity, isolate clusters | [read](addons/srg_geometry_tags/README.md) |
| Serie R — Hierarchy Select | Object | Double-click selects object + whole hierarchy | [read](addons/srg_hierarchy/README.md) |
| Serie R — Instance on Locator | Object | Shared-mesh instance on locator, Alt+Shift+I | [read](addons/srg_instance_locator/README.md) |
| Serie R — Origin + Locator | Object | Origin to geometry + named Plain Axes locator | [read](addons/srg_locator/README.md) |

Retired duplicates and excluded third-party addons are documented in [RETIRED.md](RETIRED.md).

## Repo layout

```
addons/<name>/      one package per tool: __init__.py, icons/, README.md
docs/               GitHub Pages catalog (index.html + assets)
tools/              icon generator, headless checkers, release builder, conventions
dist/               install-from-disk zips (generated)
```

## Development

```bash
# health-check one plugin headless (register/unregister twice)
blender --background --factory-startup --python tools/check_addon.py -- <name>

# health-check all plugins together + hotkey conflict scan
blender --background --factory-startup --python tools/check_all.py

# regenerate icons / rebuild zips + pages assets
python tools/make_icons.py
python tools/build_release.py
```

Conventions for contributions: [tools/CONVENTIONS.md](tools/CONVENTIONS.md).

License: GPL-3.0 — see [LICENSE](LICENSE).
