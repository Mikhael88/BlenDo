# Electric Flow Arrows

Electric Flow Arrows generates animated arrows that travel along any curve object,
with independent ease-in and ease-out ramps, adjustable spacing and an emissive
material. It is aimed at diagrams, explainer videos, technical illustrations and
motion graphics where a "flow" or "data stream" must read instantly. Arrows follow
the curve through a Follow Path constraint driven by a scripted driver, so timing
changes can be applied without rebuilding the geometry.

## Installation

1. Download this folder as a zip (`electric_flow_arrows.zip` containing
   `electric_flow_arrows/__init__.py` and the `icons/` folder).
2. In Blender: **Edit > Preferences > Add-ons > Install from Disk…** and pick the zip.
3. Enable the checkbox next to **Animation: Electric Flow Arrows**.

## Usage

1. Create a curve (for example a Bezier curve) that describes the path. The curve
   object must be the active object.
2. Open the 3D Viewport sidebar with `N` and switch to the **Electric Flow** tab.
3. Set **Shape** (Chevron, Arrow, Triangle, Diamond, Slash, or Custom mesh),
   **Plane**, **Size**, **Spacing**, **Color** and **Glow**.
4. Click **Generate Arrows**. A collection named `⚡ <curve name>` is created with
   one instance per arrow plus a hidden wire template.
5. Set **Speed (frames/loop)**, **Delay (frames)**, **Ease In** and optionally
   **Stop at frame** with **Ease Out**, then click **Apply Timing**. This updates
   the drivers only, leaving the instances untouched.
6. Press play to preview. Re-run **Apply Shape** after changing the shape type or
   the custom mesh; re-run **Generate Arrows** after changing size or spacing.

For a custom shape: select your mesh first, then `Shift`-click the curve so it is
the active object, pick **Custom** as shape type and press **Use Selected Mesh**.

**Quick stage** creates a pair of IN/OUT curves (`ElecPath_IN_n`,
`ElecPath_OUT_n`) around the default Cube, offset by **Spacing** per stage index.

## Hotkeys

None. The add-on adds no keymaps; everything runs from the sidebar panel.

## Compatibility

- Blender 5.0 and newer (tested on Blender 5.3).
- No external dependencies, no Python modules beyond Blender's own.
- Driver expressions are plain arithmetic and work without enabling Python
  auto-execution.

## Known limitations

- Arrows are separate objects sharing one mesh; very dense spacing on long curves
  can create many objects.
- **Apply Timing** only rewrites existing drivers: generate the arrows first.
- The arrow plane is fixed to the three presets (XZ, XY, YZ); arbitrary
  orientations require rotating the curve object.
- Removing the curve leaves the generated arrows behind; use **Remove Arrows**
  on the curve before deleting it.
- The custom icon may not appear immediately after enabling the add-on (Blender
  caches previews); restart Blender if needed.
