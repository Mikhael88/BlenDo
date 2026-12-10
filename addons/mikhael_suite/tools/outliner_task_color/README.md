# Outliner Task Color

Assign one of eight workflow colors to objects from the Outliner context menu. Colors are saved in each object's `outliner_task_color` custom property, survive `.blend` save/reload, and never change viewport `Object.color` or collection tags. This MVP paints the selected active object and its tagged ancestors using Blender's native active-row highlight and hierarchy lines; it never guesses rows from object names.

## Install

Install the **BlenDo** extension zip from `dist/` (or use the auto-updating repository described in the main README), enable it, then flag **Outliner Task Color** in BlenDo Preferences. No custom Blender build is required.

## Usage

1. In the **Outliner**, right-click an object.
2. Under **Task Color**, click one of the eight swatches.
3. Click **X / None** to clear the color for the selected objects.
4. Save the `.blend` to preserve the task colors with the objects.

Multiple selected objects can be colored at once. The active object is used if no selection is available. Select an object to display its assigned row color; tagged parent rows are also shown when their hierarchy can be verified. Non-overridden linked objects are left unchanged.

## Hotkeys

| Key | Mode | Action |
|---|---|---|
| None | — | Use the Outliner object context menu; no hotkeys are installed or replaced. |

## Compatibility

- Blender **5.3+** (tested on 5.3.0), using the stock Python/GPU add-on API.
- No external requirements, custom Blender executable, or source patch.
- Property and operator IDs match the earlier prototype: `outliner_task_color`, `outliner.task_color_set`.

## Known limitations

- This MVP paints only the selected active object and its tagged ancestors, in **View Layer** and **Scenes** display modes. Inactive unrelated objects retain their saved task properties but are intentionally not painted yet.
- Row identity comes from Blender's native active-row highlight and hierarchy lines, not labels. If filtering, collapsing, scrolling, an unusual theme, or an atypical layout prevents reliable detection, rows are skipped.
- This is not equivalent to a native Outliner renderer; multiple Outliner layouts and themes still require GUI verification.
- Outliner Parent Focus may draw over task colors when both tools are enabled; disable **Red highlight** if overlapping tints are undesirable.
