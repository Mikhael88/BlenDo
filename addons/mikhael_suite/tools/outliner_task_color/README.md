# Outliner Task Color

Assign one of eight workflow colors to objects from the Outliner context menu. Colors are saved in each object's `outliner_task_color` custom property, survive `.blend` save/reload, and never change viewport `Object.color` or collection tags. The normal Blender 5.3 add-on uses a conservative row overlay; ambiguous rows are skipped instead of receiving a potentially wrong color.

## Install

Install the **BlenDo** extension zip from `dist/` (or use the auto-updating repository described in the main README), enable it, then flag **Outliner Task Color** in BlenDo Preferences. No custom Blender build is required.

## Usage

1. In the **Outliner**, right-click an object.
2. Under **Task Color**, click one of the eight swatches.
3. Click **X / None** to clear the color for the selected objects.
4. Save the `.blend` to preserve the task colors with the objects.

Multiple selected objects can be colored at once. The active object is used if no selection is available. Non-overridden linked objects are left unchanged.

## Hotkeys

| Key | Mode | Action |
|---|---|---|
| None | — | Use the Outliner object context menu; no hotkeys are installed or replaced. |

## Compatibility

- Blender **5.3+** (tested on 5.3.0), using the stock Python/GPU add-on API.
- No external requirements, custom Blender executable, or source patch.
- Property and operator IDs match the earlier prototype: `outliner_task_color`, `outliner.task_color_set`.

## Known limitations

- Stock Blender does not expose Outliner tree rows to add-ons. This tool identifies visible rows from framebuffer content and label widths, **View Layer** and **Scenes** display modes only.
- Collapsing, filtering, scrolling, and sorting are supported only when visible labels remain unambiguous. Ambiguous label widths, clipped names, expanded object-data subrows, unusual UI scaling, and atypical Outliner layouts may cause rows to be skipped. Object-data subrows with the same visible label can inherit their object's tint.
- This is not equivalent to a native Outliner renderer; selected/hover/drag themes and multiple Outliner layouts require GUI verification.
- Outliner Parent Focus may draw over task colors when both tools are enabled; disable **Red highlight** if overlapping tints are undesirable.
