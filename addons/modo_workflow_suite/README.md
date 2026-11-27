# MODO Workflow Suite

MODO-style Action Centers for Blender: the transform pivot ("Center") and the gizmo orientation
("Axis") can be set independently, with a "MODO Selection" orientation built from the current
selection (perpendicular to skewed edges), a dynamic 3D Cursor that snaps and pins itself to objects
or mesh elements, a Shift+S pie menu for quick switching, and interactive primitives with 3-axis
drag locators.

## Install

1. Download the `modo_workflow_suite` folder (or a zip of it).
2. Blender > Preferences > Add-ons > Install from Disk, pick the zip.
3. Enable "MODO Workflow Suite".

## Usage

1. Open the 3D Viewport sidebar (N) and switch to the **MODO** tab.
2. Pick an **Action Center preset** (Automatic, Selection, Element, Local, Origin, Screen, Pivot),
   or decouple **Center** and **Axis** independently.
3. **Element** modes start the pick tool: hover a vertex, edge or face and click to place and pin the
   cursor; Ctrl snaps to the element center, Esc/RMB cancels.
4. **Dynamic 3D Cursor**: `Snap & Attach to Selection` pins the cursor to the selection,
   `Pick & Attach to Element` starts the picker, `Unpin Cursor` releases it. While pinned the cursor
   follows the target object/element as it is transformed.
5. **Primitives**: use the `Create MODO Geometry` box, or Shift+A > Mesh > *MODO Interactive
   Primitives*. With "Spawn at Cursor Immediately" off, drag on a plane to sketch the base, then drag
   the ±X / ±Y / ±Z locators (and the center diamond) to size it; Alt = symmetric, Ctrl = 0.1 m snap,
   Shift = precision, mouse wheel over an axis locator changes its segment count, Space/Enter confirms.
6. Preferences (Preferences > Add-ons > MODO Workflow Suite) let you disable the Shift+S pie, the
   Shift+Right-Mouse cursor drag, the automatic Selection axis update, the dynamic cursor attachment
   and the Shift+A mesh submenu.

## Hotkeys

| Key | Context | Action |
| --- | --- | --- |
| Shift+S | 3D Viewport | Open the MODO Action Center pie menu (`wm.call_menu_pie` → `VIEW3D_MT_modo_action_center_pie`) |
| Shift+Right Mouse (drag) | 3D Viewport | Snap the 3D Cursor to vertices/edges/faces while dragging; release attaches it (`modo.cursor_drag_attach`) |
| LMB / Ctrl / Esc / RMB | Pick tool (modal) | Confirm / element center / cancel / cancel |
| Space or Enter / Esc | Interactive primitive (modal) | Confirm / cancel |
| Alt / Ctrl / Shift / Wheel | Interactive primitive (modal) | Symmetric drag / 0.1 m snap / precision / segments on hovered axis |

**Note:** Shift+S intentionally overrides Blender's native Snap menu with the MODO pie (MODO habit).
Disable it in the add-on preferences to get the native menu back; Shift+Right Mouse is overridden in
the same way.

## Compatibility

- Blender 5.0+ (tested on Blender 5.3).
- No external dependencies.
- Keys are registered only in the add-on keymap (`3D View`, space `VIEW_3D`, region `WINDOW`).

## Known limitations

- The "MODO Selection" axis is derived from the active/selected edge or face normal; with no clear
  dominant element it falls back to the view/active element axis.
- Element attachment stores an index, so heavily edited topology can invalidate the pinned element;
  re-pick to refresh.
- Interactive primitives are modal tools: other modal operators cannot run at the same time.
