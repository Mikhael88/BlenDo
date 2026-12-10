# AGENTS.md — instructions for AI agents & new chats

Read this before making any change to this repository.

## What this is

Monorepo of **27 Blender 5.x tools** packaged in **BlenDo** (technical extension ID and folder: `mikhael_suite` under `addons/mikhael_suite/tools/` for in-place updates; tested on 5.3) + a GitHub Pages catalog.
Owner: Michele Faccoli (GitHub: `Mikhael88`). Docs/UI language: **English**.

- Repo: https://github.com/Mikhael88/BlenDo (public, GPL-3.0)
- Pages site: https://mikhael88.github.io/BlenDo/ — served from `docs/` on `main`; every push rebuilds it automatically
- Local workspace: `C:\Users\morga\Documents\blender-addons`

## Hard rules

1. **Never re-add excluded plugins.** `tools/excluded.json` lists 15 names: 13 permanently
   removed at the owner's request (2026-11-27) plus `cad_prep_toolkit` and
   `mesh_cleaner_plus`, merged into `mesh_prep_kit` v2.0.0 — see `EXCLUDED.md`. The icon
   generator, release builder and integration checker skip them automatically. Do not edit
   that list or recreate those folders under `addons/`.
2. **Live Blender addons are read-only reference.**
   `C:\Users\morga\AppData\Roaming\Blender Foundation\Blender\<ver>\scripts\addons`
   (versions 4.3–5.3) holds the owner's original messy scripts. Never modify them
   without explicit owner approval.
3. **Never write to `keyconfigs.user` or `keyconfigs.default`** — addon keyconfig only.
4. **Keep existing operator `bl_idname`s and hotkeys** (muscle memory, existing user keymaps).
5. English `bl_info`/UI/README; author `"Michele Faccoli"` (co-authored tools:
   `"Michele Faccoli, Andrea"`); `"blender": (5, 0, 0)` minimum.
6. **Max 3 attempts per issue.** If still stuck, stop and ask the owner.
7. Headless-safe `register()`: no scene/window/GPU access, no prints; persistent state
   in ID properties, never `setattr` on WindowManager. Details in `tools/CONVENTIONS.md`.

## Repo map

```
addons/<name>/     one package per tool: __init__.py, icons/icon.png, README.md
docs/              Pages site (index.html, catalog.json, icons/, dist/) — GENERATED, don't hand-edit
dist/              install zips — generated, gitignored (docs/dist/*.zip is committed for Pages)
tools/             checkers, builder, icon generator, conventions, catalog, exclusion list
RETIRED.md         old duplicates kept out of the release
EXCLUDED.md        permanent removals (owner decision)
```

## Tools

| File | Purpose |
|---|---|
| `tools/CONVENTIONS.md` | Plugin code/UI/keymap/icon rules + README format. **Read before touching any plugin.** |
| `tools/check_addon.py` | Single-plugin gate: register/unregister ×2, headless. Prints `PASS`/`FAIL`. |
| `tools/check_all.py` | Integration gate: registers ALL plugins together, scans real keymap collisions, unregisters in reverse → `tools/integration_report.json`. |
| `tools/build_release.py` | Rebuilds zips + `docs/` assets from `addons/` and `tools/catalog.json`; deletes artifacts of excluded names. |
| `tools/build_extensions.py` | Builds the Blender extension repository (`docs/extensions/index.json` + zips); CI runs it on every push with an auto-bumped version. |
| `tools/legacy_cleanup.py` | Injected into every extension as `_legacy_cleanup.py`; on first enable it disables and backs up an older `scripts/addons/` copy of the same addon. |
| `tools/make_icons.py` | Regenerates every `icons/icon.png` + `tools/contact_sheet.png`. Pure-stdlib rasterizer; one glyph function per plugin in the `GLYPHS` dict. |
| `tools/catalog.json` | Site data: `repo_url` + per-plugin `{name,title,category,blurb,usage}`. Per-plugin README is the source of truth; keep in sync. |
| `tools/excluded.json` | Permanent blocklist (rule 1). |
| `tools/fleet_sessions.json` | Historical: subagent session map of the initial polish fleet (completed). |

## Commands (Windows PowerShell)

```powershell
# health-check one plugin
& "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" --background --factory-startup --python "C:\Users\morga\Documents\blender-addons\tools\check_addon.py" -- <name>

# integration check (all plugins together)
& "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" --background --factory-startup --python "C:\Users\morga\Documents\blender-addons\tools\check_all.py"

# regenerate icons / rebuild zips + pages assets (any Python 3)
python tools\make_icons.py
python tools\build_release.py

# rebuild the auto-updating extension repository (needs Blender 5.3)
python tools\build_extensions.py
```

Bundled Blender Python: `C:\Program Files\Blender Foundation\Blender 5.3\5.3\python\bin\python.exe`.

## Change workflows

**Modify a plugin:** edit `addons/<name>/` → `check_addon` → `check_all` →
`build_release` → commit → push. Never skip the two checks.

**Add a plugin:** new folder `addons/<name>/` per `CONVENTIONS.md` (never an excluded
name) → add a glyph to `GLYPHS` in `make_icons.py` and run it → add an entry to
`tools/catalog.json` → add a row to the README catalog table → `check_addon` +
`check_all` + `build_release` → commit → push.

**Remove a plugin:** owner decision only. Move the folder out of the repo (archive,
don't delete), add the name to `tools/excluded.json`, remove its catalog entry and
README row, rebuild, commit, push.

## Publishing

`gh` CLI installed at `C:\Program Files\GitHub CLI\gh.exe` (may not be on PATH in old
shells — use the full path), authenticated as `Mikhael88`, git credential helper
configured: plain `git push` works. Pages source: `main` branch, `/docs` folder.
Every push to `main` runs `.github/workflows/extensions.yml`, which rebuilds
`docs/extensions/` with version `1.0.<run_number>` and commits it back (`[skip ci]`).

## Environment gotchas (Windows)

- PowerShell `>` redirection writes UTF-16; Python stdout defaults to cp1252 and
  raises on unicode. Write files from Python with `encoding="utf-8"`, or set
  `$env:PYTHONIOENCODING="utf-8"`.
- PowerShell strips double quotes inside `python -c '...'` — write a temporary `.py`
  script instead. Approved temp dir: `C:\Users\morga\AppData\Local\Temp\opencode`.
- git "LF will be replaced by CRLF" warnings are harmless.
- Don't start persistent/dev servers in blocking shell calls.

## Blender 5.x API facts (learned the hard way)

- `addon_utils.enable()` returns **None** on register failure (prints the exception,
  doesn't raise) — always check the return value.
- Multires: `mod.sculpt_level` was renamed `mod.sculpt_levels` in 5.x.
  `multires_hotkeys` has a compat getter/setter — reuse that pattern.
- `window_manager.popup_menu()` **hard-crashes** `--background` (access violation) —
  guard with `bpy.app.background` (see `mesh_prep_kit`).
- Custom preview icons: `icon_id` reads 0 in `--background` (no GPU context) — expected,
  not a bug; verify visually in GUI. `import bpy.utils.previews` is required on 5.3.
- Keymap spaces: `"Object Mode"`/`"Mesh"` → `space_type='EMPTY'`; `"Sculpt"`/`"3D View"`
  → `'VIEW_3D'`; region `'WINDOW'`.
- `bpy.utils.script_paths_add` does not exist — the checkers load packages via
  `importlib.util.spec_from_file_location(..., submodule_search_locations=[pkg])`.

## Current status (2026-12-07)

- 27/27 tools PASS individually and registered together inside `mikhael_suite`; **0 keymap collisions**.
- Deliberate native-key overrides (documented in each README — keep them):
  Ctrl+Space view pie (`modo_view_pie`), Shift+S MODO pie + Shift+RMB cursor attach
  (`modo_workflow_suite`, toggleable in prefs), 1/2/3 select-mode with memory
  (`selection_memory`), D/Shift+D multires levels over Annotate while enabled
  (`multires_hotkeys`).
- `cad_prep_toolkit` and `mesh_cleaner_plus` were merged into `mesh_prep_kit` v2.0.0
  (2026-11-27), which keeps all 19 legacy `bl_idname`s. Their dead "Extra Modeling Tools /
  Auto Bridge" box was intentionally dropped in the merge: `bpy.ops.mesh.auto_bridge` does
  not exist in Blender 5.3, so it could never show.
- **Pending owner action:** GUI eyeball check of panels/icons (headless checks can't
  render UI). After the owner approves, replace the live Blender 5.3 addon copies with
  the polished versions of the 21 keepers, backing up originals first. The 15 excluded
  plugins' live copies stay untouched.