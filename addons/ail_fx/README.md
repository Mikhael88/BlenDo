# AIL FX

AIL FX adds a fast neon edge glow to architectural scenes. One click adds a Geometry Nodes modifier to every selected mesh: it keeps only the sharp edges (above an angle threshold), turns them into curves and sweeps a small round profile along them, then joins the resulting tubes to the original geometry with an emissive material. Everything stays procedural and non-destructive, so the glow follows edits, and the node group is built to stay cheap on large building sets (no per-face modelling, no material scans on every redraw).

## Install

1. Download or zip the `ail_fx` folder (the zip must contain the folder with `__init__.py` and `icons/icon.png`).
2. In Blender: **Edit > Preferences > Add-ons > Install from Disk**, pick the zip.
3. Enable **AIL FX** in the add-on list.

## Usage

The panel lives in the 3D Viewport sidebar: press **N** and open the **AIL FX** tab (Object Mode).

1. Select one or more mesh objects (buildings, facades, slabs).
2. Press **Apply Edge Glow** — a Geometry Nodes modifier named `AIL_FX` is added to each object and the cyan neon material is assigned.
3. Pick the glow color from the neon material dropdown, or click one of the **Color Presets** (Cyan, Blue, Violet, Magenta, Coral, Amber, Green, White).
4. Tune the tube in **Neon Tube Settings**:
   - **Width** — tube radius.
   - **Tube Sides** — profile resolution (3–32, keep low for speed).
   - **Angle Threshold (°)** — edges sharper than this value glow; raise it to affect only the big corners.
   - **Fill Caps** — close the tube ends.
5. Optional: **Make Neon Material Unique** copies the material for the active object so you can change its color alone, and **Copy FX to N Selected** pushes the active object's material and settings to the other selected meshes.
6. **Remove Edge Glow** deletes the modifier from the selected objects.

Color and intensity of the assigned emission material can be edited directly in the panel (**Color**, **Intensity**).

## Hotkeys

None. AIL FX does not register any keymap; everything is driven from the N-panel buttons.

## Compatibility

- Blender 5.0 or newer (tested on Blender 5.3).
- No external dependencies, no additional Python packages.
- Works in background mode; the custom icon is simply not drawn there.

## Known limitations

- Tube width is in object space, so it must be tuned per scene scale.
- The material dropdown only lists materials whose name contains `NEON`, `EMIT`, `GLOW` or starts with `AIL_NEON` / `MAT_AIL_NEON` / `AIL_FX_` (a deliberate filter to avoid freezing on files with thousands of materials). Other emissive materials can be assigned from the native Modifiers panel.
- Every object gets its own modifier and its own node-group link; there is no multi-object driver.
- The glow is geometry-based, so it is not free: very dense meshes still cost more than a flat shader trick.
