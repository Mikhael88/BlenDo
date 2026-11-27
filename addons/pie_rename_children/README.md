# Pie Rename Children

A 3D Viewport pie menu, opened with the mouse forward button, that batch-renames the
children of the selected objects by rebuilding each child name from its parent's
hierarchy. Parent names that end in size patterns such as `60x60x40` act as the
identity prefix: every renamed child keeps that prefix and re-applies its own role
suffix, so moving a set under a new parent size updates the whole branch consistently.
A confirmation popup lists every rename before anything is applied, and a single
`Ctrl+Z` reverts the whole batch.

## Install

1. Download the repository folder `pie_rename_children` and zip it (or grab a release zip).
2. Blender > `Edit` > `Preferences` > `Add-ons` > `Install from Disk...`
3. Pick the zip, enable **Pie Rename Children** if it is not already enabled.

## Usage

1. In the 3D Viewport (`Object Mode`), select the sets or parent objects whose
   children must be renamed.
2. Press the **mouse forward button** (button 5). The pie menu opens.
3. Choose **Rename Children** (top slice). The addon collects the selection plus all
   descendants and shows a popup with the `old -> new` plan.
4. Confirm with `OK` to apply, or cancel to leave everything untouched.

Pie slices: **North** rename children, **South** Undo, **East** Deselect All,
**West** Frame Selected. The diagonal labels are hints only.

### Renaming rules

- Names are split on `-`. Leading `NxNxN` tokens (for example `120x80x40`) form the
  identity prefix taken from the parent; the remaining tokens are the child's role.
- Blender's numeric suffix (`name.001`) is stripped before rebuilding the name.
- Rename is applied top-down, so grandchildren follow the already-renamed parent.
- Objects inside collections named `modelli-finiti` (and their sub-collections) are
  skipped entirely.
- If a computed name would collide with an object that is not being renamed, the
  operator reports the conflict and cancels instead of creating suffixed duplicates.

## Hotkeys

| Key | Mode / Editor | Action |
| --- | --- | --- |
| Mouse forward button (`BUTTON5MOUSE`) | 3D Viewport, Object Mode | Open the Pie Rename Children pie |
| `Ctrl+Z` | 3D Viewport, Object Mode | Undo a rename batch |

A 5-button mouse is required for the default binding. On a 3-button mouse, rebind
`wm.call_menu_pie` with menu name `VIEW3D_MT_PIE_RENAME` in
`Preferences > Keymap`, or map the same operator to any key you like.

## Compatibility

- Blender 5.0+ (tested on 5.3).
- No external dependencies, no Python packages, no network access.
- Pure Python addon; works with factory settings and in background/headless mode.

## Known limitations

- The `modelli-finiti` ignore list is hard-coded for now; edit `IGNORE_COLLECTIONS`
  in `__init__.py` to add your own collection names.
- Only objects (not collections, meshes or materials) are renamed.
- Names are rebuilt from `-` separated tokens: hierarchies that use spaces or dots
  as separators are handled as a single token.
- No preview of the final result beyond the popup list, and the batch is capped at
  24 listed lines (the remaining renames are still applied).
- The `count` property is informational; the plan itself is recomputed on confirm,
  so renames made between the popup and `OK` are taken into account.
