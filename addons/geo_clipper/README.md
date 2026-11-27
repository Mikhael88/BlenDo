# Geo Clipper

Geo Clipper cuts mesh volumes in Blender using a clip mesh plus Boolean modifiers,
and — the point of the addon — gives each affected object a *camera-ray only* mode.
With `Camera Only` the cut is visible to the camera while light rays (diffuse,
glossy, shadow, transmission, volume) still see the untouched geometry, so the
lighting of the scene stays unchanged and no light leaks into the cut. Switch an
object to `Full Cut` and the hole becomes real: global light enters the section.

The effect relies on Cycles per-object ray visibility toggles, so it is
**Cycles only** — in EEVEE the clip mesh is simply hidden and the cut does not
behave as described.

## Install

1. Download or zip the `geo_clipper` folder (the zip must contain the folder with
   `__init__.py` and `icons/icon.png`).
2. In Blender: `Edit > Preferences > Add-ons > Install from Disk...`, pick the zip.
3. Enable **Geo Clipper** in the add-on list.

## Usage

The UI lives in the 3D Viewport sidebar: press `N`, open the **Geo Clipper** tab.

1. Set the render engine to **Cycles** (the panel warns if you are not on Cycles).
2. Create the mesh that defines the cut volume and make it the active object.
3. Click **Make Selected Clip Volume** — it stores the mesh as clip volume, hides
   it from render and applies the Boolean to every mesh of the scene.
   You can also drop a mesh into the **Mesh** field manually and press
   **Apply / Refresh**.
4. In **Ray Mode per Object**, click the `Cam Only` / `Full Cut` button on a row to
   flip that object; use **All: Cam Only** / **All: Full Cut** for the whole list.
5. In **Exclude from Clipping**, select an object in the viewport and press `+`
   to keep it out of the clipping (its Boolean is removed). Select a row and press
   `-` to allow it again — run **Apply / Refresh** to re-add it.
6. **Apply / Refresh** re-scans the scene after you add objects;
   **Remove All** deletes every Geo Clipper Boolean and restores the clip mesh
   visibility.

Objects are matched by name, so renaming a clipped object drops it from the list
on the next refresh.

## Hotkeys

None. The addon registers no keymaps; everything is driven from the sidebar panel.

## Compatibility

- Blender 5.0+ (tested on Blender 5.3).
- Cycles renderer required for the clipping behaviour.
- No external dependencies, no Python packages.

## Known limitations

- Cycles only: EEVEE and Workbench do not support the per-ray visibility trick.
- The cut is a Boolean modifier: it needs manifold, reasonably clean meshes; a
  non-manifold clip volume gives unstable results.
- Objects are tracked by name; renames and deleted objects leave stale list rows.
- `Camera Only` shows the object's own material on the cut section — there is no
  cap/section material option.
- One clip volume per scene (stored in the scene property `gc_settings`).
