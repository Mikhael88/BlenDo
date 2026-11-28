# Blender Addons

A collection of independent workflow tools for **Blender 5.x** (tested on 5.3), built around
MODO-style modeling habits, architectural camera work, sculpting shortcuts, render passes and
optimized asset export.

Browse the catalog with icons and usage notes on the **[GitHub Pages site](https://mikhael88.github.io/blender-addons/)**,
or use the table below.

## Install

### Auto-updating extension repository (recommended)

Every push to `main` rebuilds all addons as Blender extensions and publishes a repository index
on the Pages site. Add it once, then install and update everything from inside Blender:

1. **Edit → Preferences → Extensions**.
2. Open the **Repositories** dropdown (top right) → **Add Remote Repository…**
3. URL: `https://mikhael88.github.io/blender-addons/extensions/index.json`
4. Click **Add Repository**, then install the addons you want from the Extensions list.

Updates are offered by Blender's **Check for Updates** (and periodically at startup when
*Allow Online Access* is enabled); versions are bumped automatically on each push, so no manual
re-download is needed.

> Upgrading from an old zip? Install the extension and enable it once: the legacy copy is
> disabled and moved to `config/legacy_addon_backup/` automatically (restore it manually if
> needed). Never enable a legacy copy and its extension at the same time.

### Install from disk

1. Download the zip of the tool you want from `dist/` (or the Pages site).
2. Blender → Edit → Preferences → Add-ons → **Install from Disk…** → pick the zip.
3. Enable the addon. Each tool is independent — install only what you need.

## Catalog

| Tool | Category | What it does | Docs |
|---|---|---|---|
| Asset Optimizer | Import-Export | GLB export with texture resize, decimation, KTX2/PNG, Draco/Meshopt | [read](addons/asset_optimizer/README.md) |
| Auto Align & Ground | Object | Origin to geometry, center X/Y, base to Z=0, apply transforms | [read](addons/auto_align_ground/README.md) |
| Batch Camera Render | Render | Background multi-camera render queue with reorderable list | [read](addons/batch_camera_render/README.md) |
| Boolean Bulk Toggle | Object | Enable/disable all Boolean modifiers on selection at once | [read](addons/boolean_bulk_toggle/README.md) |
| Cycles Fixed-Res IPR | Render | Locked-resolution GPU Cycles preview with fast denoise | [read](addons/cycles_fixed_ipr/README.md) |
| Edge Angle Selector | Mesh | Select edges by dihedral angle with live threshold | [read](addons/edge_angle_selector/README.md) |
| Electric Flow Arrows | Animation | Animated flow arrows with separate easing and repetitions | [read](addons/electric_flow_arrows/README.md) |
| Mesh Prep Kit | Mesh | Cleanup and CAD prep in one panel: merge, holes, tris/n-gons to quads, normals, materials, origin, UVs | [read](addons/mesh_prep_kit/README.md) |
| MODO Mirror | Mesh | Mirror selection with axis choice, MODO-style | [read](addons/modo_mirror/README.md) |
| MODO Passes | Render | Scene-state render pass variants with batch rendering | [read](addons/modo_passes/README.md) |
| MODO View Pie | 3D View | MODO-style view pie on Ctrl+Space | [read](addons/modo_view_pie/README.md) |
| MODO Workflow Suite | 3D View | Action centers, dynamic cursor, selection axes, pies, primitives | [read](addons/modo_workflow_suite/README.md) |
| Multi Curved Loop Cut | Mesh | Curved loop cuts on multiple edge rings | [read](addons/multi_loop_slice/README.md) |
| Multi-Object Material Assign | Material | Assign material to faces across all multi-edit objects | [read](addons/multi_object_material_assign/README.md) |
| Multires Hotkeys | Sculpt | D / Shift+D multires levels, Ctrl+D subdivide | [read](addons/multires_hotkeys/README.md) |
| Quick Camera Gizmo | Camera | On-screen gizmo to select/switch cameras in camera view | [read](addons/quick_camera_gizmo/README.md) |
| Quick Material Assign | Material | Alt+M material assign on faces; M stays merge | [read](addons/quick_material_assign/README.md) |
| Real World UV Scale | UV | Scale UVs to real-world size from area or edge reference | [read](addons/real_world_uv_scale/README.md) |
| Select Through Enclosed | 3D View | Box/circle/lasso select-through of fully enclosed elements | [read](addons/select_through_enclosed/README.md) |
| Selection Memory | Mesh | Per-mode selection memory on 1/2/3, MODO-style | [read](addons/selection_memory/README.md) |
| Smoothing Groups | Mesh | Per-face smoothing groups → sharp edges, Ctrl+Shift+G | [read](addons/smoothing_groups/README.md) |

Retired duplicates and excluded third-party addons are documented in [RETIRED.md](RETIRED.md).
Plugins permanently removed from the release at the owner's request are listed in [EXCLUDED.md](EXCLUDED.md).

## Repo layout

```
addons/<name>/      one package per tool: __init__.py, icons/, README.md
docs/               GitHub Pages catalog (index.html + assets)
docs/extensions/    auto-generated extension repository (index.json + zips)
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

# rebuild the auto-updating extension repository (docs/extensions/)
python tools/build_extensions.py
```

Conventions for contributions: [tools/CONVENTIONS.md](tools/CONVENTIONS.md).
Instructions for AI agents and maintainers: [AGENTS.md](AGENTS.md).

License: GPL-3.0 — see [LICENSE](LICENSE).
