# Serie R — Origin + Locator

Sets the origin of every selected mesh to the center of its geometry and creates a
**Plain Axes** empty named `Locator-<name>` at the same position and orientation, so
each piece gets a visible handle you can snap, move or parent to. Optionally the
locator becomes the parent of the mesh, turning it into a lightweight pivot.

## Install

1. Download the `srg_locator` folder (or the packaged zip).
2. Blender > **Edit > Preferences > Add-ons > Install from Disk** (or the drop-down
   arrow > *Install from Disk*) and pick the zip.
3. Enable **Serie R - Origin + Locator**.

## Usage

1. Go to the 3D Viewport, press `N` to open the sidebar and pick the **Locator** tab
   (the entry also exists in **Object > Origin to Geometry + Locator**).
2. Choose the **Center** mode: *Bounding Box Center*, *Vertex Median* or *Volume Center*.
3. Choose the **Locator Name** source: object name or mesh data name.
4. Optional: enable *Parent Object to Locator* to make the locator the mesh parent,
   and *Skip Existing Locators* to keep locators that already exist instead of moving them.
5. Click **Origin to Geometry + Locator** (or press the hotkey). One locator is created
   per selected mesh; the selection is restored when the operator finishes.

Meshes that are already parented are skipped, since moving their origin would fight the
parent transform.

## Hotkeys

| Key | Mode | Action |
| --- | --- | --- |
| `Ctrl+Alt+Shift+O` | Object Mode | Origin to Geometry + Locator |
| `Alt+Shift+O` | Object Mode | Same operator — fallback for Windows keyboards where `Ctrl+Alt` is read as AltGr |

Both bindings live in the add-on keymap ("Object Mode", 3D View window region) and can be
inspected/changed in **Preferences > Keymap > search `srg.origin_locator`**.

## Compatibility

- Blender 5.0+ (tested on 5.3).
- No external dependencies; only `bpy` and the standard library.

## Known limitations

- Only mesh objects in Object Mode are processed; curves, empties and parented meshes are ignored.
- The locator is placed in the mesh's first collection and is always scaled at a fixed
  display size (0.15), independent of the piece size.
- Running on the same selection again reuses and repositions the existing locator unless
  *Skip Existing Locators* is enabled.
