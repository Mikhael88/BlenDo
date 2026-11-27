# Release conventions (read before editing any plugin)

Workspace: `C:\Users\morga\Documents\blender-addons`. Each plugin lives in
`addons/<name>/` as a package: `__init__.py` + `icons/icon.png` (already generated).
The live Blender addons folders are READ-ONLY reference; never edit them.

## Code
1. `bl_info`: English `name`, `author`: "Michele Faccoli", `version`: 3-int tuple,
   `blender`: (5, 0, 0), `location`, one-line English `description`, standard `category`.
   Keep any `warning`/`doc_url` only if meaningful.
2. No `print()` on register/unregister or hot paths. User feedback via `self.report()`.
3. `register()` must be safe headless/background: never read `context.active_object`,
   `context.scene` data or window state at register time. Defer to handlers/operators.
   Store runtime state in ID properties (`wm["key"]`) or module globals, never
   `setattr(bpy_struct, ...)`.
4. Keymaps: register ONLY in `bpy.context.window_manager.keyconfigs.addon`.
   Use the standard keymap name + matching space/region:
   "Object Mode" → space_type='EMPTY'; "Sculpt" → space_type='VIEW_3D';
   "Mesh" (edit) → space_type='EMPTY'; "3D View" → space_type='VIEW_3D';
   all region_type='WINDOW'.
   Never edit `keyconfigs.user` or `keyconfigs.default`. Keep `(km, kmi)` pairs and
   remove them all in `unregister()`. Guard `if kc:`.
5. KEEP existing operator `bl_idname`s and default hotkeys (users' muscle memory).
   If a hotkey must change, document it in README and in your final summary.
6. Class naming: operators `_OT_`, panels `_PT_`, menus/pies `_MT_`
   (e.g. `VIEW3D_MT_pie_...`). Update every reference when renaming.
7. UI text in English. Clear labels, no abbreviations without tooltip.
   Group related options; sensible defaults; no dead buttons.
8. Custom icon: load `icons/icon.png` with `bpy.utils.previews` in `register()`,
   remove in `unregister()`. Use `icon_value=` on the panel header label
   (`draw_header`), on main operator buttons and pie/menu entries.
   Snippet:
   ```python
   import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed
   _preview = None
   def _icon():
       global _preview
       if _preview is None:
           path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
           if not os.path.isfile(path):
               return 0
           _preview = bpy.utils.previews.new()
           _preview.load("main", path, 'IMAGE')
       return _preview["main"].icon_id
   # unregister: bpy.utils.previews.remove(_preview); _preview = None
   ```
   Note: `icon_id` reads 0 in `--background` (no GPU context); expected —
   the checker only requires register/unregister to succeed.
9. Minimal diffs: fix what is broken or ugly, do not rewrite working logic.
   No new dependencies. Standard library + bpy only.
10. If the same fix fails twice, stop and report it as unresolved instead of retrying.

## Docs
`addons/<name>/README.md`:
- Title + one-paragraph "what it does".
- Install: download zip / Blender > Preferences > Add-ons > Install from Disk.
- Usage: numbered steps, where the UI lives (editor/mode/panel/menu).
- Hotkeys table (key, mode, action).
- Compatibility: Blender 5.0+ (tested on 5.3). External requirements if any.
- Known limitations, honest and short.

## Verify (mandatory before finishing)
Run:
```
"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" --background --factory-startup --python "C:\Users\morga\Documents\blender-addons\tools\check_addon.py" -- <name>
```
It must print `PASS <name>`. Iterate until it does (max 3 attempts per issue).

## Final summary (return as your last message)
- plugin name, PASS/FAIL
- hotkeys: keymap name / space / key+mods / operator id
- operator & class ids registered
- icon wired: yes/no
- unresolved issues or conflicts you suspect with other plugins
