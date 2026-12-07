# MODO Slice

Interactive MODO-style viewport slice tool for Mesh Edit Mode: place or drag a 2D cut line
in the 3D Viewport, snap to vertices, edge midpoints or the 3D Cursor, preview the
resulting 3D cut in real time, and execute single or multi-slice cuts across selected
faces, selected edges, or the entire mesh.

## Install

Included in the **Mikhael Addons Suite** (recommended), or install standalone:

1. Download this folder (or `modo_slice.zip`).
2. In Blender: `Edit > Preferences > Add-ons > Install from Disk...` and pick the zip.
3. Enable **MODO Slice**.

## Usage

1. Enter **Edit Mode** on one or more mesh objects.
2. Press `Alt+K` or open `View3D > Sidebar (N) > MODO > MODO Slice` and click **Slice (Alt+K)**.
3. Click in the viewport to place a vertical slice line (or click-drag to draw at any angle).
4. Drag the endpoints or center diamond to adjust, press `V` / `H` / `F` for Vertical / Horizontal / Free orientation, or hold `Ctrl` while dragging to snap angles in 15° increments.
5. Press `Enter` to apply and exit, or `Space` to apply and continue with additional cuts.

## Hotkeys

| Key | Context | Action |
|---|---|---|
| `Alt+K` | Edit Mesh (`Mesh`, `EMPTY`) | Start MODO Slice (`modo.slice`) |
| Click / Drag | Modal | Place vertical line, draw free line, or move line/endpoints |
| `V` / `H` / `F` | Modal | Lock line Vertical / Horizontal / Free |
| `Ctrl` (drag) | Modal | Constrain angle to 15° increments |
| `S` / `M` | Modal | Toggle Vertex+Cursor Snap / Midpoint Snap |
| `G` | Modal | Grab & move slice line without holding LMB |
| `Enter` / `Space` | Modal | Confirm cut and exit / Cut and continue (multi-slice) |
| `Esc` / `RMB` | Modal | Cancel grab or exit tool |

## Compatibility

- Blender 5.0+ (tested on Blender 5.3).
- No external dependencies.

## Known limitations

- Works in Mesh Edit Mode in the 3D Viewport only.
- Background mesh vertex snapping is capped at 30,000 vertices for responsiveness.
