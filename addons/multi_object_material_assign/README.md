# Multi-Object Material Assign

Blender's native **Assign** button only affects the active object, even when you
edit several meshes at once (multi-object Edit Mode). This add-on silently swaps
that button for a version that assigns the active material to the selected faces
of **all** objects in the edit session — adding the material slot to each object
that does not have it yet.

## Install

1. Download the add-on folder / zip (`multi_object_material_assign`).
2. Blender > **Edit > Preferences > Add-ons > Install from Disk...**
3. Pick the zip (or the folder) and enable **Multi-Object Material Assign**.

With a folder-based install, copy `multi_object_material_assign/` into your
Blender `scripts/addons` directory and enable it in Preferences.

## Usage

1. Select two or more mesh objects in the 3D Viewport.
2. Enter **Edit Mode** (Tab) with all of them selected — this is multi-object
   Edit Mode; every object is highlighted in the viewport.
3. Select the faces to receive the material.
4. Make sure the active object has the material in an active material slot.
5. Go to **Properties > Material** and press **Assign**. The same button is
   available in the Shader Editor's **Slot** popover.

The button only appears with its multi-object behaviour while at least two
meshes are edited together; with a single object the native Assign button is
used, so nothing changes for regular workflows.

## Hotkeys

| Key | Mode | Action |
| --- | --- | --- |
| — | — | No default hotkey; the add-on replaces the native Assign button. |

The operator can be bound manually in **Preferences > Keymap**:
`object.material_assign_to_all` (mesh Edit Mode).

## Compatibility

- Blender 5.0+ (tested on 5.3).
- No external requirements, no Python dependencies.
- Works with EEVEE, Workbench and Cycles material tabs.

## Known limitations

- Material selection is taken from the **active object**; other objects only
  receive that material, their own active slot is changed to match.
- The assign row is redrawn by the add-on, so a future Blender release that
  reshuffles the material panel may need a small update (the native panel is
  drawn unchanged as a fallback if that happens).
- Other add-ons that patch `EEVEE_MATERIAL_PT_context_material.draw`,
  `CYCLES_PT_context_material.draw` or `NODE_PT_material_slots.draw` may
  conflict; the last one registered wins and the other's button may disappear.
- Only faces are handled: vertex/edge-only selections fall back to the native
  Assign behaviour.
