# MODO Passes

MODO-style render passes for Blender: a **pass** is a named scene-state variant — a
set of property overrides (materials, lights, camera, visibility, samples, resolution…)
layered on top of your base scene, the **Setup**. You switch passes to see the scene
in that state, edit it, and apply the deltas back into the pass, exactly like MODO's
Setup/Edit/Pass channel workflow. Passes can be grouped and batch-rendered with
pattern-based file names.

## Passes vs. Blender's native render passes

These are two different things that this add-on keeps separate:

| | MODO Passes (this add-on) | Blender render passes (AOVs) |
|---|---|---|
| What it is | A **snapshot of scene state**: which material, light energy, camera, object visibility, resolution, samples… | Channels produced by **one render**: Combined, Diffuse, Glossy, Depth, Cryptomatte, AOVs |
| Stored as | Per-pass property deltas (overrides) relative to Setup | Pixels next to the beauty image |
| Switching | Apply/discard overrides on the scene | Toggle sockets/File Output slots |
| Purpose | Many variants of the same shot (looks, lighting, products) | One shot, many image layers for compositing |

They complement each other: Blender's image passes are handled as **outputs** here, the
same role MODO's Render Outputs play, and each one is written to its own file through
the `{output}` token.

## Install

1. Download/clone this repository and zip the `addons/modo_passes` folder (the zip must
   contain `__init__.py` at its root).
2. In Blender: **Edit > Preferences > Add-ons > Install from Disk…**, pick the zip.
3. Enable **MODO Passes**. The panel appears in **Render Properties > MODO Passes**.

## Usage

1. **Add a group** (`+` beside the group dropdown). Groups are batch units; the
   pencil button renames the current one.
2. **New Pass** creates a pass in the shown group and enters it. It starts identical
   to Setup.
3. **Edit the scene** while the pass is active: lights, materials, camera, visibility,
   constraints, shape keys, render settings…
4. **Apply** stores the edits as overrides of the active pass. **Discard** throws the
   unapplied edits away and restores the pass baseline. With **Auto Add** on, new
   channels are captured automatically when you apply.
5. **Work with several passes at once**: activate one pass per group and they stay
   applied together. The last activated pass (filled radio icon) receives edits; the
   others show a pin and keep their deltas. The group dropdown only changes which
   group is displayed. **Release** drops the selected pass from the stack,
   **Exit to Setup** restores every base value.
6. **Overrides** lists every captured channel. **Remove** deletes it and restores its
   Setup value, **Restore** resets the pass value to Setup, **Push to Setup** makes the
   pass value the new base.
7. **Render Active Pass** renders a single still of the current pass.
8. **Render Passes** batch-renders every pass whose camera toggle is enabled, writing
   pattern-named files to the output folder.

## Combining groups (A × B × C)

For catalogue work (e.g. backplates × handles × finishes):

1. One group per dimension, one pass per variant.
2. In **Combine Groups**, enable the groups to mix. The per-pass camera toggles decide
   which variants participate.
3. **Render Mix (N)** renders the Cartesian product — every enabled combination, with
   N updated live. Batches over 100 ask for confirmation first.

Each combination stacks one pass per group. If two groups touch the same channel the
later group in the list wins and the batch report counts the conflicts. Files join the
pass names in group order: `Backplate04_Handle12_Finish03_Combined_0001.exr`. Setup is
restored afterwards.

## Output naming

`Output > Pattern` accepts `{token}` and MODO-style `<token>` syntax:

| Token | Meaning |
|---|---|
| `{pass}` / `<pass>` | pass name (joined `A_B_C` names in a mix) |
| `{group}` / `<group>` | group name (joined group names in a mix) |
| `{output}` / `<output>` | output name (Combined, DiffDir, GlossCol, AOV name…) |
| `{scene}` `{camera}` | scene / camera name |
| `{frame:04d}` / `<FFFF>` | frame, zero-padded (F count = width) |
| `[...]` | optional section, dropped when a token inside is empty (e.g. `[<LR>]`) |

The default `{pass}_{output}_{frame:04d}` gives `BG_Combined_0001.exr`. The main still
uses the scene's image format; every enabled Cycles pass/AOV is written as a separate
EXR through an auto-managed compositor File Output node group (`MP_Outputs`, a side
branch — your existing compositing is untouched). Enable extra outputs in
**View Layer Properties > Passes** as usual.

## Hotkeys

| Key | Mode | Action |
|---|---|---|
| — | — | This add-on registers no keyboard shortcuts. |

All actions are buttons in the **Render Properties > MODO Passes** panel.

## Lumigon recipe (MODO emissive polygons)

Mesh plane + Emission shader (Cycles treats it as a light). Rectangle→circle morph =
shape key; per-side bend = shape keys or Simple Deform; locator snapping = Child Of
constraint to an Empty; X/Y size = object scale; **per-light HDR** = Environment
Texture node inside each lumigon's emission material — swap its Image per pass. All of
these are ordinary properties, so passes capture them automatically.

## Compatibility

- Blender 5.0+ (developed and tested on Blender 5.3), Cycles renderer.
- No external dependencies, no network access.
- Pass data is saved in the `.blend` file.

## Known limitations

- Passes capture property deltas, not structure: adding/removing nodes, modifiers or
  objects is not recorded (MODO had the same channel-only rule). New items belong to
  Setup and appear in all passes.
- Static overrides only; for keyframed channels the pass value wins while active.
- Entering a pass snapshots the scene's editable channels once, so large scenes take a
  moment on the first entry.
- Output files rely on the scene image format; the extra output branch needs the
  compositor enabled.

## Tests

```
blender.exe -b --factory-startup --python tests/build_test_scene.py -- %TEMP%\mp_test.blend
blender.exe -b --factory-startup %TEMP%\mp_test.blend --python tests/run_tests.py
```
