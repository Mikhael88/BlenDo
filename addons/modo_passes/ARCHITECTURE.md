# Modo Passes — Architecture

Blender 5.3 add-on porting MODO 17.x render-pass workflow: a **pass** is a named
container of property deltas over a base scene (**Setup**), not an image AOV.
Blender's image passes (Diffuse, Glossy, Cryptomatte, AOVs…) are **outputs**,
matching MODO's Render Outputs. Cycles only; stills-first.

```
MODO concept            modo_passes equivalent
----------------------  --------------------------------------------------
Scene / Setup layer     the .blend scene with no pass active
Edit layer              live scene values while a pass is active
Pass                    MPPass: collection of MPOverride deltas
Pass Group              MPPassGroup: batch unit (+ mix_enabled for A×B×C)
Auto Add                snapshot-diff capture on Apply (depsgraph-tracked)
Apply / Discard         engine.apply_edits / engine.discard_edits
Render Passes command   mp.render_passes (batch of one group's enabled passes)
Render Pass Group mix   mp.render_mix (Cartesian product across groups)
Output Pattern          pattern.py resolver ({pass}/{output}/{frame:04d}, <FFFF>…)
Render Outputs          compositor File Output slots, one per Cycles pass/AOV
```

## Module map

| File | Responsibility | Key symbols |
|---|---|---|
| `__init__.py` | bl_info, registration order: properties → engine → pattern → render → ui | register/unregister |
| `properties.py` | data model + pure lookup helpers | MPOverride, MPPass, MPPassGroup, MPSceneProps, get_group/get_pass/active_pass, mix_groups/mix_combos/mix_count |
| `engine.py` | serialization, RNA access, property walker, snapshots, pass/combo lifecycle, depsgraph + load handlers | serialize_value/deserialize_value, override_value, walk_channels, capture_snapshot, enter_pass/exit_pass, apply_edits/discard_edits, enter_combo/exit_combo/combo_active/combo_conflicts, override_remove/restore/push_setup/display |
| `pattern.py` | pure-Python output-name resolver (no bpy) | resolve, sanitize, frame_to_hashes, for_file_output |
| `render.py` | Cycles output collection, compositor File Output wiring, path configuration, batch operators | SOCKET_MAP, ensure_output_group, sync_output_slots, configure_paths(_combo), MP_OT_render_passes, MP_OT_render_mix, shared base _MP_OT_batch |
| `ui.py` | Render-properties panel, UILists, all `mp.*` operators, dynamic group enum | MP_PT_passes, MP_UL_passes, MP_UL_overrides, MPGroupSelect |
| `tests/` | headless scene builder + integration suite | build_test_scene.py, run_tests.py |

## Data model (saved in the .blend)

```
Scene.mp_passes : MPSceneProps
├─ groups : [MPPassGroup]
│  ├─ name, mix_enabled (combine toggle), pass_index
│  └─ passes : [MPPass]
│     ├─ name, render_enabled (camera toggle: solo batch + mix participation)
│     ├─ override_index
│     └─ overrides : [MPOverride]
│        ├─ target : Pointer(ID)      ── real pointer, keeps datablock alive
│        ├─ path : RNA path relative to target
│        ├─ value_json / setup_json   ── tagged-JSON pass value / Setup value
│        └─ value_id / setup_id : Pointer(ID)  ── anchors for ID-valued deltas
├─ group_index, active_group_name, active_pass_name   ("" = Setup)
├─ auto_add, output_dir ("//renders/"), output_pattern ("{pass}_{output}_{frame:04d}")
└─ snapshot_json, pending_json, combo_json   ── SKIP_SAVE runtime state
```

- **Setup is implicit**: the scene itself with no pass active. Passes store only
  deltas, so base-scene edits propagate to every pass (MODO semantics).
- **ID anchors**: JSON-only ID references have zero users and would be orphaned on
  save (e.g. a second HDRI). `value_id`/`setup_id` pointers keep them alive and act
  as rename-proof fallbacks when name resolution fails (`engine.override_value`).
- **Runtime state** (SKIP_SAVE): `snapshot_json` = Edit-layer baseline,
  `pending_json` = depsgraph-touched ID keys (display only), `combo_json` =
  currently stacked combo pairs. Rebuilt on load by the `load_post` handler.

## Serialization

Tagged JSON: `{"t": tag, "v": payload}` — tags `float/int/bool/str/enum/vec/id/none`.
`id` payload = `[type_name, name]`; resolution is subtype-aware (PointLight→lights,
ShaderNodeTree→node_groups, Key→shape_keys). RNA path conventions:
`nodes["Name"]`, `inputs[0]`, `modifiers["Name"]`, `material_slots[0]`,
`key_blocks["Name"]` (bracket/quote-aware splitting in `_split_path`).

## Property walker

`walk_channels(id)` enumerates writable scalar/vector/pointer channels:
- depth limit 6; POINTER recursion into structs, ID pointers recorded as values;
- name-indexed collections: modifiers, constraints, key_blocks, nodes;
- node inputs recorded as `nodes["Name"].inputs[i].default_value`; node layout
  props skipped; embedded node trees walked with `node_tree.` prefix;
- skips: read-only, matrices, `dimensions` (derived — setter rewrites scale),
  dynamic arrays (`array_length == 0`, e.g. Image.pixels), compositor plumbing;
- **Blender 5.3**: `Object.shape_keys` was removed — shape-key channels live on the
  Mesh (`shape_keys.key_blocks["Name"].value`), reached by generic POINTER recursion.

## Lifecycle state machine

```
Setup ──enter_pass──▶ Pass active (overrides applied, broad snapshot taken)
  ▲                     │  user edits freely (= MODO Edit layer)
  │                     ├─ apply_edits: snapshot-diff → upsert deltas, re-snapshot
  │                     ├─ discard_edits: restore snapshot values
  └────exit_pass────────┘  (apply=True stores edits first; setup_json restored)
```

- **enter_pass**: exits previous pass (apply=True), applies overrides (missing
  targets / missing ID datablocks → warn+skip, never silently cleared), then
  snapshots **all** editable IDs (broad universe) — post-apply baseline.
- **apply_edits**: pure snapshot diff (deterministic, no depsgraph dependence).
  New delta's `setup_json` = pre-edit snapshot value; existing deltas keep their
  setup value. Channels absent from the snapshot are never captured (MODO rule:
  passes hold channels, not items). Snapshot updated in place for changed channels.
- **Auto Add**: `@persistent depsgraph_update_post` records touched ID keys (cheap,
  capped); embedded ShaderNodeTree/Key IDs rebased onto owner Material/World/Mesh.
  Correctness never depends on it — Apply diffs the snapshot regardless.
- **Active stack**: one pass per group can stay applied (`stack_json`; last = focused,
  the only edit target). `enter_pass` swaps the group's entry and rebuilds the stack
  (restore union of old+new channels → re-apply in order), `release_pass` drops one,
  `exit_pass` restores Setup over the whole union. Renames fix the stack references.
- **load_post**: file saved mid-pass → re-apply every stacked pass, rebuild snapshot.
- **Combos** (mix batch only): `enter_combo` stacks one pass per group in order
  (later group wins shared channels), `exit_combo` restores Setup over the union of
  channels (dedup by target+path). `combo_conflicts` counts shared channels.
- Override provenance ops: Remove (restore Setup + delete), Restore (pass ← Setup),
  Push to Setup (Setup ← pass).

## Render pipeline

1. `_collect_outputs`: Combined always first, then enabled view-layer passes via
   `SOCKET_MAP` (+ `_SOCKET_ALIASES` for 5.3 display names), Cryptomatte levels, AOVs.
2. `ensure_output_group`: scene compositor tree (`scene.compositing_node_group`),
   Render Layers node + `MP_Outputs` node group containing one File Output node —
   a **side branch**; existing Composite chains untouched. If the tree has no
   connected output node, wires RL Image → Group Output (else beauty renders blank).
3. `sync_output_slots`: group interface inputs + RL→group links per enabled output.
4. `configure_paths`: `scene.render.filepath` = output_dir + resolved pattern
   (Combined); File Output `directory` + per-slot names from
   `pattern.for_file_output` (frame token → `####`). Mix: pass/group names joined
   with `_`, sanitized, in group order.
5. Batch operators: shared unregistered base `_MP_OT_batch`; job = list of
   (group, pass) pairs (solo length 1, mix = product). Synchronous `execute()`
   (headless) and modal `invoke()` (UI: render_complete/render_cancel handlers +
   0.2 s timer, ESC cancels). Cleanup on every exit path removes handlers/timer,
   exits pass/combo, restores the stack saved before the batch (`restore_stack`).
   Mix >100 jobs → invoke_confirm. Final report includes warning and conflict counts.

## UI map

Panel `MP_PT_passes` (Properties → Render, bl_order −10):
group dropdown (dynamic enum `scene.mp_group_select`, SKIP_SAVE; picks the group the
panel shows, the stack keeps running) + add/remove/rename · pass UIList (name button =
activate/focus, camera icon = render_enabled; radio = focused, pin = kept applied) +
New/Remove/Duplicate/Rename · Auto Add + Exit to Setup/Release · Active stack list
(group: name (code)) · Apply/Discard · overrides UIList + provenance
ops · Output path/pattern · Combine Groups toggles + Render Mix (live count) ·
Render Active Pass / Render Passes.
All mutating operators push one grouped undo step (`_undo`).

## Blender 5.3 API pitfalls (verified in integration)

- `Object.shape_keys` removed → mesh-level shape keys.
- `shape_key_add()` creates keys with value **1.0** (normalize explicitly).
- File Output: `directory` (not base_path), `file_output_items` (not file_slots),
  `exr_codec`, `use_file_extension`; **renaming items segfaults** — rebuild via
  clear()+new() instead.
- Compositor via `scene.compositing_node_group`; group sockets via
  `interface.new_socket`; beauty output = NodeGroupOutput.
- ShaderNodeEmission inputs: 0=Color, 1=Strength, 2=Weight (look up by name).
- `prop.fixed_type` is not a class → pointer detection via `_is_id_ptr`.
- bpy wrapper `==`/`is` unreliable → identity via `as_pointer()` (`_ids_same`).
- `type(id).__name__` gives subtypes (PointLight) → subtype-aware ID resolution.
- Legacy add-ons still supported; package lives in the user addons dir (no admin).

## Test harness

```
blender.exe -b --factory-startup --python tests/build_test_scene.py -- %TEMP%\mp_test.blend
blender.exe -b --factory-startup %TEMP%\mp_test.blend --python tests/run_tests.py
```
Builder: cube (MatBlue/MatRed), lumigon rig (EnvTex→Emission, Basis+Circle shape
keys, Child Of→Locator), HDR_A/HDR_B, group G1 (Red/Light/Morph), CYCLES 32×32 s1.
Suite (51+ checks): Setup state, enter/exit, discard/apply + setup preservation,
Auto Add, solo batch filenames, extra AOV slot, mix product/order/restore,
conflict last-wins, renaming. Headless runs must `addon_enable` explicitly
(the runner does); never save userpref from a --factory-startup session.

## Extension points

- **New output types**: SOCKET_MAP / _collect_outputs (light groups are the obvious
  next addition).
- **New pattern tokens**: pattern.resolve (pure Python, unit-testable).
- **Animation batch**: job model already abstracts enter→configure→render→exit;
  add frame loop + range/step props around it.
- **CLI / render farm**: execute() paths are headless-safe; a `__main__.py` could
  expose `blender -b file.blend --python -m modo_passes --mix`.
- **Lumigon preset**: one-click rig builder (plane + shape keys + Child Of +
  EnvTex emission) — pure operator, engine captures it unchanged.
- **Live pending display**: pending_json already tracked; surface it in the panel.