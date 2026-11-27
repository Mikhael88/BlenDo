# modo_passes — implementation contract (v1)

MODO-style render passes for Blender 5.3 (Cycles). A "pass" = sparse container of
RNA property deltas over the base scene ("Setup"). Pass groups = batch units.
Target: Blender 5.3, Python 3.13, legacy add-on (bl_info), Windows.

Package dir (this dir):
`C:\Users\morga\AppData\Roaming\Blender Foundation\Blender\5.3\scripts\addons\modo_passes`

## File ownership (do not touch files owned by others)
- `__init__.py` — orchestrator (already written)
- `properties.py`, `engine.py`, `render.py` — agent M (mimo)
- `pattern.py`, `ui.py`, `tests/build_test_scene.py` — agent F (flash)
- `tests/run_tests.py` — orchestrator

Each module defines `classes = (...)` (PropertyGroups/Operators/UILists/Panels it owns)
and `register()` / `unregister()` handling its own classes. `engine.register()` also
adds its depsgraph handler; `engine.unregister()` removes it. `pattern.py` has no
bpy classes: expose `classes = ()` and no-op register/unregister.
`__init__.py` calls module register() in order: properties, engine, pattern, render, ui.

## Data model (properties.py)
```python
class MPOverride(PropertyGroup):
    target: PointerProperty(type=bpy.types.ID)
    path: StringProperty()          # RNA path relative to target
    value_json: StringProperty()    # pass value, engine.serialize_value format
    setup_json: StringProperty()    # Setup (base) value, same format

class MPPass(PropertyGroup):
    name: StringProperty()          # commercial name ("Less Tonda")
    code: StringProperty()          # production code ("40"); file naming falls back to name
    render_enabled: BoolProperty(default=True)
    overrides: CollectionProperty(type=MPOverride)
    override_index: IntProperty()

class MPPassGroup(PropertyGroup):
    name: StringProperty()
    passes: CollectionProperty(type=MPPass)
    pass_index: IntProperty()

class MPSceneProps(PropertyGroup):
    groups: CollectionProperty(type=MPPassGroup)
    group_index: IntProperty()
    active_group_name: StringProperty()   # "" = none (focused pass group)
    active_pass_name: StringProperty()    # "" = Setup (no pass)
    stack_json: StringProperty()          # ordered [[group, pass], ...]; last = focused
    auto_add: BoolProperty(default=True)
    output_dir: StringProperty(subtype='DIR_PATH', default="//renders/")
    output_pattern: StringProperty(default="{pass}_{output}_{frame:04d}")
    snapshot_json: StringProperty()       # internal: Edit-layer baseline
    pending_json: StringProperty()        # internal: JSON list of touched ID keys

# attach in register(): bpy.types.Scene.mp_passes = PointerProperty(type=MPSceneProps)
# remove in unregister().
```
Helpers in properties.py:
- `get_group(scene, name) -> MPPassGroup|None`
- `get_pass(group, name) -> MPPass|None`
- `active_pass(scene) -> (group, pass)|None`  (resolves names)

## Value serialization (engine.py)
Tagged JSON, single dict: `{"t": <tag>, "v": <payload>}`
- tags: `float,int,bool,str,enum` (v = scalar; enum stored as its string identifier)
- `vec` (v = list of floats, any length: Vector/Color/Euler), `id` (v = [rna_type_identifier, name] or null)
- `none` for unset pointers.
- `serialize_value(value) -> str`, `deserialize_value(json_str) -> value`
- ID resolution map (engine.ID_COLLECTIONS): Object->objects, Material->materials,
  World->worlds, Camera->cameras, Light->lights, Mesh->meshes, Image->images,
  Scene->scenes, Collection->collections, NodeTree->node_groups, ShapeKey->shape_keys,
  Action->actions, Texture->textures. Resolve via `getattr(bpy.data, coll)[name]`;
  missing -> None (deserialize must not raise).
- `id_key(id) -> f"{type(id).__name__}:{id.name}"`, `resolve_id_key(key) -> ID|None`.

## RNA access (engine.py)
- `get_rna_value(target, path)`: `target.path_resolve(path)`; wrap errors -> None.
- `set_rna_value(target, path, value)`: split path at last '.' OUTSIDE brackets into
  parent_path + attr; parent = target.path_resolve(parent_path) or target; setattr.
  Paths use: `nodes["Name"]`, `inputs[0]`, `modifiers["Name"]`, `constraints["Name"]`,
  `material_slots[0]`, `key_blocks["Name"]`, plain attrs (`scale`, `hide_render`, ...).
- Property walker `walk_channels(id, prefix="") -> dict[path, value]`:
  iterate `id.bl_rna.properties`; skip read-only and `rna`-internal props.
  Scalars/vectors/enums/strings/bools -> record. Pointer-to-ID -> record as ID ref;
  recurse ONLY into: `node_tree` (any ID), and collections `modifiers`, `constraints`,
  `material_slots` (objects), `key_blocks` (via `shape_keys` pointer on Mesh: recurse
  `shape_keys.key_blocks`), `nodes` (node trees; for node inputs use index paths
  `inputs[i].default_value`, skip node outputs except record nothing). Depth cap 6.
  Skip node props `location`, `width`, `height`, `color`, `label`, `mute`, `hide`,
  `select`, `show_options`, `show_preview`, `show_texture`, `parent`, `internal_links`.
  For nodes record: `inputs[i].default_value` (all), `image` (TexImage/EnvTex nodes),
  `operation`/`blend_type`/`data_type` enums where present, `shape` etc. not needed.
  Never raise on odd RNA; guard with try/except per property.

## Active stack & pass lifecycle (engine.py)
Snapshot JSON: `{id_key: {path: serialized_value}}`.
Several passes can stay applied together, at most one per group (a "stack").
`stack_json` holds the ordered `[[group, pass], ...]`; the last pair is the
**focused** pass (mirrored in `active_group_name`/`active_pass_name`) and is the
only one that receives edits. Pins from other groups stay applied.
- `capture_snapshot(scene, pass_item) -> str`: current values of all override channels.
- `stack_pairs(scene)` -> `[(group_name, pass_name), ...]`.
- `enter_pass(scene, group_name, pass_name)`:
  `apply_edits` for the current focused pass; drop any stack entry of the same group,
  append the new pair (already-stacked pair only moves the focus, no channel write);
  `_restore_pair_channels(old + new)` then `_apply_pairs(new)` in order (later wins),
  re-snapshot (post-apply = Discard baseline), `pending_json="[]"`.
- `exit_pass(scene, apply=True)`: if apply -> `apply_edits(scene)`;
  restore Setup for the union of every stacked pass' channels; clear stack/names/snapshot/pending.
- `release_pass(scene, group, pass)`: drop one stacked pass, keep the others applied
  (applies its pending edits first when it is focused); focus falls back to the
  previous stack entry, or Setup.
- `restore_stack(scene, pairs)`: re-enter a saved stack (batch render cleanup).
- `rename_pass_reference` / `rename_group_reference`: keep `stack_json` in step
  with renames (and the focused names, through `_set_stack`).
- `apply_edits(scene)`: candidate channels = snapshot channels UNION existing override
  channels of the focused pass. For each candidate whose current value != snapshot value:
  upsert override in the focused pass (match target+path; new override gets
  `setup_json` = snapshot value if present else current-serialized, `value_json` = current).
  Then re-snapshot ALL pass channels; `pending_json="[]"`.
- `discard_edits(scene)`: write snapshot values back; `pending_json="[]"`.
- `override_display(override) -> (target_str, path_str, value_str)` for UI (short strings).
- Ops helpers: `override_remove(scene, ov)` (restore setup value, delete from collection),
  `override_restore(scene, ov)` (value_json = setup_json, apply it),
  `override_push_setup(scene, ov)` (setup_json = value_json).
- Depsgraph handler `@persistent def _on_depsgraph(scene, depsgraph=None)`:
  if scene.mp_passes.active_pass_name (focused pass) and auto_add: for u in depsgraph.updates:
  if u.id is not None: append id_key(u.id) to pending_json (dedupe, cap 500).
  Guard everything in try/except; never raise from handler.
  Register on `bpy.app.handlers.depsgraph_update_post` in engine.register().

## Pattern resolver (pattern.py) — pure Python, no bpy
`resolve(pattern, *, pass_name="", group_name="", output="", scene_name="", camera_name="", frame=1) -> str`
- Tokens: `{pass} {group} {output} {scene} {camera} {frame}` and `{frame:04d}`
  (arbitrary int format spec). Unknown tokens left untouched.
- MODO compat: `<pass> <group> <output> <scene> <camera>`, `<F...>` (n F's = zero-pad n),
  `[...]` optional groups: drop entire bracket group if it contains any token that
  resolves empty; `<none>` -> "".
- `sanitize(name)`: replace `\/:*?"<>|` and whitespace-run with `_`.
- `frame_to_hashes(resolved)`: replace the resolved frame digit run with `####`
  (used for File Output slot names). Helper `for_file_output(pattern, **kw)` =
  resolve with frame placeholder then swap digits to `####`.

## Batch render + outputs (render.py)
- `SOCKET_MAP`: view-layer flag -> Render Layers socket name:
  use_pass_diffuse_direct->'DiffDir', use_pass_diffuse_indirect->'DiffInd',
  use_pass_diffuse_color->'DiffCol', use_pass_glossy_direct->'GlossDir',
  use_pass_glossy_indirect->'GlossInd', use_pass_glossy_color->'GlossCol',
  use_pass_transmission_direct->'TransDir', use_pass_transmission_indirect->'TransInd',
  use_pass_transmission_color->'TransCol', use_pass_shadow->'Shadow',
  use_pass_ambient_occlusion->'AO', use_pass_mist->'Mist', use_pass_normal->'Normal',
  use_pass_position->'Position', use_pass_vector->'Vector', use_pass_z->'Depth',
  use_pass_object_index->'IndexOB', use_pass_material_index->'IndexMA'.
  Plus Cryptomatte (use_pass_cryptomatte_object -> 'CryptoObject00'/'CryptoObject01'
  per levels//2, same for material/asset) and AOVs (view_layer.aovs -> socket name = aov.name).
- `ensure_output_group(scene)`: compositor node tree (scene.use_nodes=True);
  find/create Render Layers node; find/create node group `MP_Outputs`
  (bpy.data.node_groups.new(type='CompositorNodeTree')) containing one
  CompositorNodeOutputFile node; group placed as SIDE BRANCH (Render Layers -> group;
  never touch the existing Composite link). Group interface: one input socket per
  exported pass (interface.new_socket, in_out='INPUT', socket_type='NodeSocketColor').
- `sync_output_slots(scene)`: rebuild group inputs + file output slots to match enabled
  passes of the active view layer (always include 'Image' as first slot, output name
  "Combined"). File output format: OPEN_EXR, color_depth '16', codec 'ZIP',
  file_extensions True.
- `configure_paths(scene, group, pass_item)`:
  dir = bpy.path.abspath(scene.mp_passes.output_dir);
  main: scene.render.filepath = dir + pattern.resolve(output_pattern, output="Combined", ...)
  (frame digits resolved); file output node.base_path = dir; each slot name =
  pattern.for_file_output(output_pattern, output=<output name>, ...) sanitized.
- `MP_OT_render_passes` (bl_idname="mp.render_passes"):
  prop `group_name: StringProperty()`.
  `execute()`: SYNCHRONOUS full batch (background/tests): remember current active pass;
  exit it (apply=True); for each render_enabled pass: enter_pass -> sync_output_slots ->
  configure_paths -> bpy.ops.render.render(write_still=True) -> exit_pass(apply=False);
  finally restore original active pass (enter it again) or leave Setup; report counts.
  `invoke()`: same loop but modal: render via bpy.ops.render.render('INVOKE_DEFAULT',
  write_still=True); temporary render_complete/render_cancel handlers set flags;
  modal timer advances; on cancel/finish run the same cleanup. Keep a module-level
  `_batch_state` dict; handlers removed in cleanup. Must be safe if user cancels.
- `MP_OT_render_active` lives in ui.py (single still of active pass, same path config,
  write_still=True, no enter/exit).

## UI (ui.py)
Panel `MP_PT_passes`: PROPERTIES/WINDOW, bl_context="render", bl_label="Modo Passes",
bl_order high enough to sit near top. Layout:
- Group row: dropdown (enum built dynamically from groups) + add/remove ops. The
  dropdown only selects **which group the panel shows**; it never drops the stack.
- Pass UIList `MP_UL_passes` (template_list rows=4): commercial name (click activates
  the pass) + `code` label (production code, hidden when empty/equal to the name) +
  render_enabled toggle
  (icon 'RESTRICT_RENDER_OFF'/'RESTRICT_RENDER_ON'); the focused pass shows
  'RADIOBUT_ON', passes of other groups that stay applied show 'PINNED'.
- Buttons: New Pass, Remove, Duplicate; Auto Add toggle; Apply / Discard;
  "Exit to Setup" (clears the stack) + "Release" (drops the selected pass only);
  the Active block lists every stacked pass as `group: name (code)`.
- Overrides UIList `MP_UL_overrides` (rows=4): target/path/value via engine.override_display;
  ops per selected: Remove, Restore to Setup, Push to Setup.
- Output box: output_dir, output_pattern; buttons: Render Active Pass, Render Passes (batch).
Operators (all in ui.py unless noted), bl_idname prefix "mp.":
  group_add, group_remove, pass_add, pass_remove, pass_duplicate,
  pass_activate (name: StringProperty; "" = exit to Setup),
  pass_release (name: StringProperty; "" = selected pass),
  apply, discard, override_remove, override_restore, override_push_setup,
  render_active.
All call engine/properties API; wrap mutating ops with a single
`bpy.ops.ed.undo_push(message="Modo Passes: ...")` AFTER the change.
pass_add: create in the viewed group (auto-create group "Group" if none), enter it
immediately (other groups stay stacked).
pass_duplicate: copy overrides (value_json/setup_json/target/path) and code, name "<name>.001" style.
pass_remove / group_remove: release the pass(es) from the stack before deleting.

## Tests
`tests/build_test_scene.py` (agent F): run with
`blender.exe -b --factory-startup --python tests/build_test_scene.py -- <out.blend>`
- enable add-on: bpy.ops.preferences.addon_enable(module="modo_passes")
- build: camera, sun light, cube with 2 materials (MatRed/MatBlue, simple Principled),
  lumigon rig: plane "Lumigon" with emission material "LumiMat" (Environment Texture
  node -> Emission -> Output; image "HDR_A" generated 64x64 float), shape key "Circle"
  on its mesh, Child Of constraint targeting empty "Locator", scale (1,1,1).
  Second generated image "HDR_B".
- create group "G1" with passes via engine API (enter_pass/edit/apply_edits/exit_pass):
  "Red"   -> cube.material_slots[0].material = MatRed (setup = MatBlue)
  "Light" -> Locator.location = (2,0,3), LumiMat emission strength 5 (setup 1),
             EnvTex node.image = HDR_B (setup HDR_A)
  "Morph" -> Lumigon key_blocks["Circle"].value = 1.0, scale = (2,0.5,1)
- scene: CYCLES, 32x32, samples 1, frame 1. Save blend to argv path.
`tests/run_tests.py` (orchestrator): loads blend, asserts lifecycle + batch outputs.

## AMENDMENT v1.1 (orchestrator — supersedes conflicting parts above)
1. **Broad entry snapshot.** `enter_pass` snapshots `walk_channels(id)` for EVERY ID in
   VARY_COLLECTIONS = (objects, meshes, materials, lights, cameras, worlds, node_groups,
   collections, images) PLUS the current scene — taken AFTER applying the pass overrides.
   This guarantees a pre-edit baseline for every existing channel (fixes setup_json for
   newly captured channels). `snapshot_json` and `pending_json` get options={'SKIP_SAVE'}.
2. **apply_edits = pure snapshot diff.** Iterate snapshot channels only (no walking, no
   depsgraph dependency): current = get_rna_value(target, path); if it differs from the
   snapshot value -> upsert override. NEW override: setup_json = snapshot value (pre-edit),
   value_json = current. EXISTING override: update value_json only, never setup_json.
   Then set snapshot[channel] = current for captured channels (incremental re-snapshot).
   Channels absent from the snapshot are NEVER captured (MODO parity: passes hold
   channels, not items; newly created items live at Scene level).
3. **discard_edits**: for every snapshot channel whose current value differs, write the
   snapshot value back.
4. **load_post handler** (@persistent, engine.register): if the stack (or the legacy
   active_pass_name) is non-empty after file load, re-apply every stacked pass in order
   and rebuild the broad snapshot (the file may have been saved mid-pass; snapshot is
   not persisted).
5. **Walker**: skip dynamic arrays (array_length == 0, e.g. Image.pixels); fixed arrays
   (Vector/Color/Euler) recorded as lists.
6. **Blender 5.3 ShaderNodeEmission inputs: 0=Color, 1=Strength, 2=Weight.** Walker still
   records all inputs by index; tests/builder use name lookup.
7. The depsgraph pending list is kept for future live display only; capture correctness
   must NOT depend on it.

## Rules
- Blender 5.3 API only (4.x-style node interface API: node_group.interface.new_socket).
- No prints except errors; use self.report in operators.
- Guard all RNA access; a broken override must never crash a render batch.
- Syntax-check your files: `& "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe" -b --python-expr "import ast; ast.parse(open(r'<file>', encoding='utf-8').read())"`
- Do NOT run full add-on registration (other agents' files may not exist yet).
  Agent M may smoke-test properties+engine standalone in background Blender.

## AMENDMENT v1.2 (orchestrator — integration findings, verified 32/32 headless)
1. **ID anchors on MPOverride.** `value_id` / `setup_id` PointerProperty(bpy.types.ID):
   JSON-only ID references have no user count, so referenced datablocks (e.g. a second
   HDRI) are orphaned and dropped on save. `_upsert_override`, `override_restore` and
   `override_push_setup` keep the anchors in sync with the JSON. `engine.override_value(ov,
   setup=False)` deserializes and falls back to the anchor when an "id"-tagged value no
   longer resolves by name (rename-proof). ID-valued overrides resolving to None are
   skipped with a warning — never applied as None (no silent channel clearing).
2. **Blender 5.3: `Object.shape_keys` was removed.** Shape-key channels are walked at Mesh
   level: `shape_keys.key_blocks["Name"].value` under the Mesh ID. The walker's generic
   POINTER recursion handles this; no Object-level special case is needed.
3. **Blender 5.3: `shape_key_add()` creates keys with value 1.0.** Test rigs must normalize
   key values to 0 explicitly after creation (builder does).
4. **Beauty output guarantee.** `ensure_output_group` wires Render Layers Image -> Group
   Output when the compositor tree has no connected output node (otherwise enabling
   use_nodes for the File Output side branch renders the beauty pass blank). Existing
   composite chains are never disturbed.
5. Integration status: full suite `tests/run_tests.py` passes 32/32 on Blender 5.3.0
   (build via `tests/build_test_scene.py`, run with `--factory-startup` + explicit
   `addon_enable` in the runner). Add-on enabled in the user's real preferences.

## AMENDMENT v1.3 — COMBINED GROUPS (A × B × C batch)
User workflow: catalogue renders = backplates × handles × finishes, each a pass group;
per-group "combine" toggle selects participating groups; the existing per-pass
`render_enabled` camera toggle selects participating passes within each group.
Batch renders the Cartesian product of enabled passes across combined groups.

### properties.py (agent M)
- `MPPassGroup.mix_enabled`: BoolProperty(default=False, name="Combine").
- `MPSceneProps.combo_json`: StringProperty(options={'SKIP_SAVE'}) — runtime state:
  JSON list of [group_name, pass_name] pairs currently applied as a combo.
- Helpers (pure data, no RNA writes):
  - `mix_groups(scene)` -> [group, ...] with mix_enabled, in collection order.
  - `mix_combos(scene)` -> list of combos; combo = tuple of (group_name, pass_name)
    pairs, one per combined group, itertools.product of each group's render_enabled
    passes in collection order. Empty list if no combined groups or any combined
    group has zero enabled passes.
  - `mix_count(scene)` -> len(mix_combos(scene)).

### engine.py (agent M)
- Extract `_apply_pass_overrides(scene, pass_item)` from enter_pass's override loop
  (identical guards: None target -> _warn skip; id-tagged None value -> _warn skip;
  set failure -> _warn). enter_pass calls it; behavior unchanged.
- `enter_combo(scene, combo)` -> bool. combo = iterable of (group_name, pass_name).
  Exit the active stack first (apply=True); exit any active combo first.
  Resolve pairs (missing -> _warn, skip), apply overrides IN ORDER via
  _apply_pass_overrides (later groups win shared channels). Set combo_json to the
  resolved pairs, snapshot_json = capture_snapshot(scene), pending_json = "[]".
  Does NOT set active_group_name/active_pass_name (no single active pass).
  True if >= 1 pass applied.
- `exit_combo(scene)`: restore Setup for the union of the combo passes' override
  channels, dedup by (id_key(target), path) — first occurrence wins (setup values
  are identical by construction). Same None/id-None guards as exit_pass. Clear
  combo_json, snapshot_json, pending_json.
- `combo_active(scene)` -> bool (combo_json parses to a non-empty list).
- `combo_conflicts(scene, combo)` -> int: channels (id_key, path) claimed by >= 2
  passes of the combo (None targets skipped).

### render.py (agent M)
- Naming: combo kw = _name_kwargs(scene, None, None) with
  pass_name = "_".join(pattern.sanitize(p) for each pass name),
  group_name = "_".join(pattern.sanitize(g) for each group name, unique, in order).
  Extract `_configure_with_kwargs(scene, kw)` from configure_paths (dir, main path,
  File Output directory + slot rebuild); configure_paths(scene, group, pass_item)
  keeps its exact signature/behavior and delegates to it.
  New `configure_paths_combo(scene, combo)` (combo = resolved pairs) uses combo kw.
- Job-based batch refactor (solo behavior must stay identical — tests depend on it):
  job = list of (group_name, pass_name) pairs; solo job has length 1.
  Shared base `_MP_OT_batch` (NOT registered) holds execute/invoke/modal/_start_next;
  state keys: scene, jobs, index, prev, rendered, done, cancelled, error, timer
  (replaces group_name/names). Subclasses implement build_jobs(self, scene) ->
  (jobs, error_msg|None).
  _start_next: len(job)==1 -> enter_pass + sync_output_slots + configure_paths;
  else -> engine.enter_combo + sync_output_slots + configure_paths_combo.
  Post-render exit (modal done branch AND execute loop AND _batch_cleanup):
  if engine.combo_active(scene): engine.exit_combo(scene)
  elif active_pass_name: engine.exit_pass(scene, apply=False).
  execute/modal accumulate engine.combo_conflicts over multi-pass jobs; append
  "N channel conflicts (later group wins)" to the final report when N > 0.
- `MP_OT_render_passes` (bl_idname "mp.render_passes"): unchanged API; build_jobs
  from self.group_name exactly as today's enabled-pass list.
- `MP_OT_render_mix` (bl_idname "mp.render_mix", bl_label "Render Mix"):
  build_jobs = properties.mix_combos(scene); empty -> error
  "No groups marked for combine (or no enabled passes in them)".
  invoke: if len(jobs) > 100 -> context.window_manager.invoke_confirm(self, event).
- classes = (MP_OT_render_passes, MP_OT_render_mix).

### ui.py (agent F)
- Add a "Combine Groups" box immediately before the existing batch-render button:
  one row per group: row.prop(group, "mix_enabled",
  text=f"{group.name} ({n_enabled}/{len(group.passes)})", toggle=True).
  Then row.operator("mp.render_mix", text=f"Render Mix ({properties.mix_count(scene)})",
  icon='RENDER_STILL'); row.enabled = mix_count > 0. Skip the box when no groups.
- Nothing else changes. Per-pass camera toggles already govern mix participation.

### tests (orchestrator)
run_tests.py gains t_mix (second group, product naming/count, Setup restore) and
t_mix_conflict (shared channel: later group wins + conflict count). Builder unchanged.
Status: integrated, 51/51 checks passed on Blender 5.3.0.

## AMENDMENT v1.4 — RENAMING GROUPS AND PASSES (agent F, ui.py only)
Names are plain StringProperties; overrides live inside passes, so renaming only
needs reference fix-ups. No properties/engine/render changes.

### operators
- `mp.group_rename` (MP_OT_group_rename): StringProperty `new_name`.
  poll: a group is selected (_selected_group). invoke: invoke_props_dialog with
  new_name prefilled = current name. execute (must work headless via EXEC_DEFAULT):
  strip; empty -> ERROR report; uniquify via _unique_name against OTHER group names;
  set group.name; then engine.rename_group_reference(scene, old, new) (keeps the
  stack and focused names in step); THEN _sync_group_enum(scene). _undo("Rename group").
- `mp.pass_rename` (MP_OT_pass_rename): StringProperty `new_name`, StringProperty
  `new_code` (production code, may be empty), StringProperty
  `pass_name` (default "" -> target = group.passes[group.pass_index] of
  _selected_group; explicit name targets that pass instead — used by tests).
  poll: selected group has passes. invoke: dialog prefilled with target name/code
  (draw shows only Name and Code). execute: strip/empty check; uniquify against OTHER
  pass names in the group; set pass_item.name; set pass_item.code when it changed;
  engine.rename_pass_reference(scene, group.name, old, new) keeps `stack_json` and
  the focused names in step. _undo("Rename pass").
- Both: bl_options matching existing operators, self.report INFO with the new name,
  register in `classes`.

### panel
- Group row: rename icon button (icon='GREASEPENCIL', text="") between the dropdown
  and ADD, enabled only when a group exists.
- Pass button row: "Rename" (icon='GREASEPENCIL') next to Remove/Duplicate,
  enabled when the group has passes.

### tests (orchestrator)
t_rename: rename group + pass while a pass is active (references updated, deltas
still applied, exit restores Setup), re-enter by new names, collision uniquified
to .001, names restored afterwards.
Status: integrated, 59/59 checks passed on Blender 5.3.0.
