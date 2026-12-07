# MODO Wall Mode (Pen)

Replicates MODO's Pen **Wall** mode in Blender: click a footprint on the ground plane and a
live vertical wall grows along the curve via a Geometry Nodes modifier plus optional
Solidify thickness. The footprint stays an editable Blender curve so height, thickness,
flip, shading, and smooth/poly splines remain non-destructive.

## Install

Included in the **Mikhael Addons Suite** (recommended), or install standalone:

1. Download this folder (or `modo_wall_mode.zip`).
2. In Blender: `Edit > Preferences > Add-ons > Install from Disk...` and pick the zip.
3. Enable **MODO Wall Mode (Pen)**.

## Usage

1. Open `View3D > Sidebar (N) > MODO > Wall Mode` (or press `Shift+A` > **Wall (Pen)**).
2. Set default Height, Thickness, Ground Z, and Smooth Curve if desired, then click **Draw Wall**.
3. Click points on the ground plane to draw the footprint (`C` toggles closed loop, `Backspace` undoes the last point, `Enter` or double-click finishes, `Esc` / `RMB` cancels).
4. Select any existing curve and click **Wall from Active Curve** to convert it into a live wall.

## Hotkeys

No global hotkey; accessible from `View3D > Sidebar (N) > MODO > Wall Mode` and `Shift+A` (`VIEW3D_MT_add`).

| Key | Context | Action |
|---|---|---|
| `LMB` | Modal (`modo_wall.draw`) | Add footprint vertex (click near start to close) |
| `C` | Modal | Toggle closed / open loop |
| `Backspace` | Modal | Remove last point |
| `Enter` / Double-click | Modal | Finish and create live wall |
| `Esc` / `RMB` | Modal | Cancel |

## Compatibility

- Blender 5.0+ (tested on Blender 5.3).
- No external dependencies.

## Known limitations

- Drawing projects onto a horizontal plane at `Ground Z`.
