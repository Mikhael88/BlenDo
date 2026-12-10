# BlenDo

A collection of independent workflow tools for **Blender 5.x** (tested on 5.3), built around
MODO-style modeling habits, architectural camera work, sculpting shortcuts, render passes and
optimized asset export.

All tools ship inside one extension, **BlenDo**: install it once and flag
the tools you want in its Preferences — each flag toggles the tool live. New tools land inside
the suite, so future updates arrive through the same extension.

Browse the catalog with icons and usage notes on the **[GitHub Pages site](https://mikhael88.github.io/BlenDo/)**,
or use the table below.

## Install

### Auto-updating extension repository (recommended)

Every push to `main` rebuilds the **BlenDo** extension and publishes a repository
index on the Pages site. Add it once, then install and update from inside Blender:

1. **Edit → Preferences → Extensions**.
2. Open the **Repositories** dropdown (top right) → **Add Remote Repository…**
3. URL: `https://mikhael88.github.io/BlenDo/extensions/index.json`
4. Click **Add Repository**, then install **BlenDo** from the Extensions list.

Updates are offered by Blender's **Check for Updates** (and periodically at startup when
*Allow Online Access* is enabled); versions are bumped automatically on each push, so no manual
re-download is needed.

> Upgrading from the old individual tool extensions or zips? Install the suite and enable it
> once: every enabled standalone copy of a suite tool is disabled automatically, and legacy
> zip copies are moved to `config/legacy_addon_backup/` (restore manually if needed). Operator
> IDs are unchanged, so saved .blend files, toolbar buttons and keymaps keep working.

### Install from disk

1. Download the suite zip from `dist/` (or the Pages site).
2. Blender → Edit → Preferences → Add-ons → **Install from Disk…** → pick the zip.
3. Enable the extension, then open its Preferences and flag the tools you want.

## Catalog

| Tool | Category | What it does | Docs |
|---|---|---|---|
| Asset Optimizer | Import-Export | GLB export with texture resize, decimation, KTX2/PNG, Draco/Meshopt | [read](addons/mikhael_suite/tools/asset_optimizer/README.md) |
| Auto Align & Ground | Object | Origin to geometry, center X/Y, base to Z=0, apply transforms | [read](addons/mikhael_suite/tools/auto_align_ground/README.md) |
| Batch Camera Render | Render | Background multi-camera render queue with reorderable list | [read](addons/mikhael_suite/tools/batch_camera_render/README.md) |
| Boolean Bulk Toggle | Object | Enable/disable all Boolean modifiers on selection at once | [read](addons/mikhael_suite/tools/boolean_bulk_toggle/README.md) |
| Cycles Fixed-Res IPR | Render | Locked-resolution GPU Cycles preview with fast denoise | [read](addons/mikhael_suite/tools/cycles_fixed_ipr/README.md) |
| Edge Angle Selector | Mesh | Select edges by dihedral angle with live threshold | [read](addons/mikhael_suite/tools/edge_angle_selector/README.md) |
| Electric Flow Arrows | Animation | Animated flow arrows with separate easing and repetitions | [read](addons/mikhael_suite/tools/electric_flow_arrows/README.md) |
| Mesh Prep Kit | Mesh | Cleanup and CAD prep in one panel: merge, holes, tris/n-gons to quads, normals, materials, origin, UVs | [read](addons/mikhael_suite/tools/mesh_prep_kit/README.md) |
| MODO Mirror | Mesh | Mirror selection with axis choice, MODO-style | [read](addons/mikhael_suite/tools/modo_mirror/README.md) |
| MODO Passes | Render | Scene-state render pass variants with batch rendering | [read](addons/mikhael_suite/tools/modo_passes/README.md) |
| MODO Slice | Mesh | Interactive viewport slice with snapping, live preview, and multi-slice | [read](addons/mikhael_suite/tools/modo_slice/README.md) |
| MODO UV Transform | Mesh | Project 3D meshes onto a target mesh via its UV layout | [read](addons/mikhael_suite/tools/modo_uv_transform/README.md) |
| MODO View Pie | 3D View | MODO-style view pie on Ctrl+Space | [read](addons/mikhael_suite/tools/modo_view_pie/README.md) |
| MODO Wall Mode (Pen) | Add Curve | Pen-style footprint curve drawing with live Geometry Nodes wall | [read](addons/mikhael_suite/tools/modo_wall_mode/README.md) |
| MODO Workflow Suite | 3D View | Action centers, dynamic cursor, selection axes, pies, primitives | [read](addons/mikhael_suite/tools/modo_workflow_suite/README.md) |
| Multi Curved Loop Cut | Mesh | Curved loop cuts on multiple edge rings | [read](addons/mikhael_suite/tools/multi_loop_slice/README.md) |
| Multi-Object Material Assign | Material | Assign material to faces across all multi-edit objects | [read](addons/mikhael_suite/tools/multi_object_material_assign/README.md) |
| Multires Hotkeys | Sculpt | D / Shift+D multires levels, Ctrl+D subdivide | [read](addons/mikhael_suite/tools/multires_hotkeys/README.md) |
| N-Panel Quick Toggle | Interface | Disable the add-on owning a sidebar panel from button right-click menu | [read](addons/mikhael_suite/tools/n_panel_quick_toggle/README.md) |
| Outliner Parent Focus | Interface | Auto-expand parents, solo selected objects, and tint parent rows red | [read](addons/mikhael_suite/tools/outliner_parent_focus/README.md) |
| Outliner Task Color | Interface | Eight persistent object workflow colors in the Outliner, without changing viewport colors | [read](addons/mikhael_suite/tools/outliner_task_color/README.md) |
| QS Command Palette | Interface | Shift+Space fuzzy command palette for operators, add-ons, and N-tabs | [read](addons/mikhael_suite/tools/qs_command_palette/README.md) |
| Quick Camera Gizmo | Camera | On-screen gizmo to select/switch cameras in camera view | [read](addons/mikhael_suite/tools/quick_camera_gizmo/README.md) |
| Quick Material Assign | Material | Alt+M material assign on faces; M stays merge | [read](addons/mikhael_suite/tools/quick_material_assign/README.md) |
| Real World UV Scale | UV | Scale UVs to real-world size from area or edge reference | [read](addons/mikhael_suite/tools/real_world_uv_scale/README.md) |
| Select Through Enclosed | 3D View | Box/circle/lasso select-through of fully enclosed elements | [read](addons/mikhael_suite/tools/select_through_enclosed/README.md) |
| Selection Memory | Mesh | Per-mode selection memory on 1/2/3, MODO-style | [read](addons/mikhael_suite/tools/selection_memory/README.md) |
| Selection UX | 3D View | Select/deselect through with transient X-Ray and active/inactive display | [read](addons/mikhael_suite/tools/selection_ux/README.md) |
| Smoothing Groups | Mesh | Per-face smoothing groups → sharp edges, Ctrl+Shift+G | [read](addons/mikhael_suite/tools/smoothing_groups/README.md) |

Retired duplicates and excluded third-party addons are documented in [RETIRED.md](RETIRED.md).
Plugins permanently removed from the release at the owner's request are listed in [EXCLUDED.md](EXCLUDED.md).

## Repo layout

```
addons/mikhael_suite/   the suite extension: suite/ (registry, legacy migration), tools/<name>/ one package per tool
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
