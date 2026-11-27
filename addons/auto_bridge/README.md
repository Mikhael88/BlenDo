# Auto Bridge (MODO Auto-Connection)

MODO-style **Auto Bridge** for Blender: select two opposite boundary loops in Edit Mode and the
add-on fills the gap with all-quad faces. When the two loops are the two sides of an opening in
the same surface, it detects the adjacent boundary edges (the "flanks"), interpolates them with a
Coons patch and welds the new grid straight to them — no leftover open edges, no manual vertex
welding. When the loops are two separate rings or cylinders floating in space, it falls back to a
direct bridge and picks the twist automatically so the result is never crossed. If the two sides
have different vertex counts, the longest edges are split until the counts match, so the output is
always quads.

## Install

1. Download the `auto_bridge` folder as a `.zip` (the zip must contain `__init__.py` and `icons/`).
2. Blender > **Edit > Preferences > Add-ons > Install from Disk…**
3. Pick the zip, then enable the checkbox next to **Auto Bridge (MODO Auto-Connection)**.

## Usage

1. Enter **Edit Mode** on a mesh (`Tab`).
2. Select the two boundary loops you want to bridge (edge selection; both loops must be open
   boundaries, i.e. edges with a single face). Hold `Shift`/`Alt` to extend the selection.
3. Run the bridge with one of:
   - `Ctrl+Shift+B`
   - **Edge menu > Auto Bridge**
   - right-click **context menu > Auto Bridge**
   - **3D Viewport > Sidebar (`N`) > Edit tab > Auto Bridge**
4. Optional: press **F9** right after running to change **Segments (Isolated Loops)** or disable
   **Auto-Connect Flanks** in the operator panel. **Segments** only affects isolated loops (it adds
   intermediate rows); with flanks the grid size comes from the boundary/flank vertex counts.

The add-on reports how many quads were created in the status bar.

## Hotkeys

| Key | Mode | Action |
| --- | --- | --- |
| `Ctrl+Shift+B` | Edit Mode (Mesh) | Run **Auto Bridge** (`mesh.auto_bridge`) |

## Compatibility

- Blender **5.0+** (tested on 5.3).
- No external dependencies; standard Blender Python API only.
- Registers in the add-on keymap only (`Mesh`, space type `EMPTY`), so it never touches the
  default or user keymaps. The same `Ctrl+Shift+B` combination is used by other add-ons in
  **Object Mode**, which is a different keymap and therefore does not conflict.

## Known limitations

- Works on exactly **two** selected boundary chains; three or more chains are rejected, and closed
  loops only take the direct-bridge path.
- Edge counts are equalized by splitting the **longest** edges, which adds vertices to the mesh;
  existing geometry is not re-topologized.
- Auto-connection assumes the opening is bounded by at most two flank paths between the loops. Very
  irregular openings (branches, holes inside holes) fall back to the direct bridge.
- No interactive preview: run, then undo (`Ctrl+Z`) and retry if the result is not what you want.
- The custom icon may render as a blank slot in `--background`/headless runs; that is expected.
