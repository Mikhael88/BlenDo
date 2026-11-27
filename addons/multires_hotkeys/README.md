# Multires Hotkeys

Adds keyboard shortcuts to the Sculpt mode 3D View for stepping through the
Multires modifier's Sculpt levels (D / Shift+D) and for subdividing the Multires
mesh in place (Ctrl+D), plus a small "Multires" sidebar panel with the same
three actions.

## Install

1. Download the `multires_hotkeys` folder as a zip.
2. Blender > Edit > Preferences > Add-ons > Install from Disk, pick the zip.
3. Enable "Multires Hotkeys".

## Usage

1. Select a mesh with a **Multires** modifier.
2. Enter Sculpt mode.
3. Use the hotkeys below, or open the 3D View sidebar (`N`) > **Multires** tab.

## Hotkeys

| Key | Mode | Action |
| --- | --- | --- |
| `D` | Sculpt | One Multires Sculpt level up (`multires.level_up`) |
| `Shift+D` | Sculpt | One Multires Sculpt level down (`multires.level_down`) |
| `Ctrl+D` | Sculpt | Subdivide the Multires mesh, keeping the current mode (`object.multires_ctx_subdivide`) |

The bindings are registered in the addon keyconfig only. While the addon is
enabled they naturally take priority in Sculpt mode over Blender's default
Annotate `D` / `Shift+D` shortcuts, so annotating with those keys stops working
in Sculpt mode until the addon is disabled. The default keymaps are never
modified.

## Compatibility

Blender 5.0+ (tested on 5.3). No external dependencies.

## Known limitations

- `Ctrl+D` uses Blender's `multires_subdivide` operator, which subdivides with
  the modifier's current subdivision type; objects without a Multires modifier
  report a warning instead.
- The panel shows the active object only, and only while it has a Multires
  modifier.
