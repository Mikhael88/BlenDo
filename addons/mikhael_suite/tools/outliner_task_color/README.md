# Outliner Task Color

Assign one of eight workflow colors to objects from the Outliner context menu. Colors are saved in each object's `outliner_task_color` custom property, survive `.blend` save/reload, and never change viewport `Object.color` or collection tags. Every tagged visible object row stays tinted in the Outliner whether selected or deselected, using Blender's live Outliner tree layout.

## Install

Install the **BlenDo** extension zip from `dist/` (or use the auto-updating repository described in the main README), enable it, then flag **Outliner Task Color** in BlenDo Preferences. No custom Blender build is required.

## Usage

1. In the **Outliner**, right-click one or more objects.
2. Under **Task Color**, click one of the eight swatches.
3. Click **X / None** to clear the color for the selected objects.
4. Save the `.blend` to preserve the task colors with the objects.

Multiple selected objects can be colored at once. All tagged objects keep their row tint and left accent strip even when deselected. Non-overridden linked objects are left unchanged.

## Hotkeys

| Key | Mode | Action |
|---|---|---|
| None | — | Use the Outliner object context menu; no hotkeys are installed or replaced. |

## Compatibility

- Blender **5.3** (tested on 5.3.0), using the stock Python/GPU add-on API and read-only `SpaceOutliner` tree inspection.
- No external requirements, custom Blender executable, or source patch.
- Property and operator IDs match the earlier prototype: `outliner_task_color`, `outliner.task_color_set`.

## Known limitations

- Supported Outliner display modes are **View Layer**, **Scenes**, **Orphan Data**, and **Blender File** (`Libraries`).
- Tree layout offsets are tied to Blender 5.3; on other major/minor Blender versions the overlay safely disables drawing rather than risking memory reads.
- Outliner Parent Focus may draw over task colors when both tools are enabled; disable **Red highlight** if overlapping tints are undesirable.
