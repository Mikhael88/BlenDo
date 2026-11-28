# Serie R - Hierarchy Select

Double-click an object in the 3D Viewport to select it together with its whole
hierarchy: every child, grandchild and deeper descendant in one click. For
rigged, CAD or kit-bashed scenes where parts are parented into deep trees, this
replaces the usual "select parent, then Shift+G > Children" dance with a single
gesture. A ray-cast picks the object actually under the cursor, so overlapping
and nested objects resolve the same way they do on screen. The same operator is
also available as an Alt+double-click inside the Outliner and as a button in the
sidebar (**N** > *Locator* > *Hierarchy*).

## Install

1. Download the `srg_hierarchy` folder (or zip it).
2. Blender > Preferences > Add-ons > Install from Disk and pick the zip
   (or copy the folder into your `scripts/addons` directory).
3. Enable **Serie R - Hierarchy Select** in the Add-ons list.

## Usage

1. Stay in **Object Mode** in the 3D Viewport.
2. Double-click the object you want (its body, not its origin dot). The object
   and every object below it in the outliner tree become selected, and the
   clicked object becomes the active object.
3. Optional, from the sidebar (**N** > *Locator* > **Hierarchy**):
   - **Include Parents** also selects the objects *above* the clicked one.
   - **Outliner: Bare Double-Click** makes a plain double-click in the Outliner
     run the operator (see limitations).
   - **Select Hierarchy** runs the same operator on the active object; the
     sidebar button respects the *Include Parents* checkbox.
4. Hidden children are made visible (`H` / eye icon) before being selected, so
   the resulting selection is always usable.

## Hotkeys

| Key | Context | Action |
| --- | --- | --- |
| `Left Mouse` double-click | Object Mode (3D Viewport) | `srg.select_hierarchy` |
| `Alt` + `Left Mouse` double-click | Outliner | `srg.select_hierarchy` |

Both are registered in the addon keymap only (`Object Mode` / `EMPTY` space and
`Outliner` / `OUTLINER` space, `WINDOW` region) and can be changed or removed in
Preferences > Keymap > Object Mode / Outliner.

**Deliberate override:** the viewport binding claims plain double-click, which
is not used by Blender's default Object Mode keymap. The Outliner binding
deliberately asks for `Alt` because a bare double-click there is rename; the
sidebar option trades rename for the selection shortcut if you prefer.

## Compatibility

- Blender 5.0+ (tested on 5.3).
- No external dependencies.

## Known limitations

- Object Mode only; the operator is disabled in Edit, Sculpt and other modes.
- The viewport double-click selects what is under the cursor via a scene
  ray-cast: clicking empty space does nothing and leaves the current selection
  untouched. Hidden objects are not hit by the ray-cast, so unhide them (or use
  the sidebar button on the active object) to select their tree.
- The Outliner variant works on the outliner's active object, which is the item
  clicked just before the double-click; with **Bare Double-Click** enabled you
  lose the outliner's double-click rename.
- Re-parenting or moving objects between collections does not change anything,
  but the addon never creates or repairs parenting itself.
