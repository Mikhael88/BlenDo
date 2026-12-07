# MODO UV Transform

MODO-style UV Transform workflow for Blender: builds a flat 3D UV Guide Plate (0..1 XY +
UDIM tiles) from a Target mesh's UV layout, then projects source 3D meshes onto the Target's
3D surface via Geometry Nodes with live dual preview, transform controls, and destructive or
non-destructive baking.

## Install

Included in the **Mikhael Addons Suite** (recommended), or install standalone:

1. Download this folder (or `modo_uv_transform.zip`).
2. In Blender: `Edit > Preferences > Add-ons > Install from Disk...` and pick the zip.
3. Enable **MODO UV Transform**.

## Usage

1. Open `View3D > Sidebar (N) > MODO > UV Transform` (or right-click a mesh in Object Mode).
2. Pick a **Target** mesh (with a valid UV map) and optionally filter by Material or Vertex Group.
3. Click **Generate UV Guide (0..1)** to create the 3D UV reference plate and grid overlay.
4. Select source mesh objects and click **Project Selected -> Target** (or **Start UV Transform from Target** to create a flat copy ready to bend/sculpt back onto the Target).
5. Adjust U/V offset, scale, rotation, depth offset, and normal smoothing live in the panel, then click **Bake (Keep Flat)** or **Bake & Replace**.

## Hotkeys

No default hotkey. Accessible from `View3D > Sidebar (N) > MODO > UV Transform` and the
Object Mode context menu (`MODO: ...`).

## Compatibility

- Blender 5.0+ (tested on Blender 5.3).
- No external dependencies (uses Blender's built-in `numpy`).

## Known limitations

- Overlapping UVs on the Target mesh can produce ambiguous projections; isolate a single UV layer using the Material or Vertex Group filter.
- Baking applies the Geometry Nodes projection modifier at the current evaluated state.
