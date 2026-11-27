# Real World UV Scale

Rescales UVs so texel density matches real-world size, MODO-style. Pick a
reference — either the total 3D area of the selected faces or the length of a
selected 3D edge — give it a real-world size in meters, and every UV on the
mesh is scaled so that 1 UV unit (or that edge) equals the size you typed. Use
it to get consistent texel density across objects, e.g. a 1 m fabric tile that
must stay 1 m on every prop.

## Install

1. Download or zip this folder (`real_world_uv_scale`).
2. Blender > Preferences > Add-ons > Install from Disk > pick the zip.
3. Enable "Real World UV Scale".

## Usage

The panel lives in two places, both only available on a mesh in Edit Mode:

- UV Editor > Sidebar (`N`) > tab **UV** > *Real World Scale*
- 3D Viewport > Sidebar (`N`) > tab **UV** > *Real World UV Scale*

**Reference: selected faces (area)**

1. Enter Edit Mode on a mesh, select the faces you want to scale
   (or enable *All Faces* to use every visible face).
2. Set *1 UV Unit* — the real-world length in meters that one UV unit should
   represent (default `1 m`).
3. Optionally choose the *Pivot*: UV Center, UV Cursor (UV Editor) or UV
   Origin (0,0).
4. Click **Apply**.

**Reference: selected edge (distance)**

1. In Edit Mode, select one or more edges whose real length you know.
2. Set *Edge Length* to that real length in meters (the average of the selected
   edges is used).
3. Click **Apply Edge Scale**.

Both operators are undoable (`Ctrl+Z`) and report the computed scale factor and
measured 3D area / edge length in the status bar.

## Hotkeys

None. This add-on only adds panels and buttons; no keymaps are registered, so
nothing collides with other add-ons.

## Compatibility

- Blender 5.0+ (tested on 5.3).
- No external dependencies, pure `bpy` / `bmesh`.
- Works with any mesh that has an active UV map.

## Known limitations

- Sizes are in meters relative to the object's world transform; a non-uniformly
  scaled object will not give a per-face-exact result (an averaged area is used).
- The area mode measures polygon area from the face vertices, so strongly
  non-planar ngons give an approximation.
- The edge mode reads the UV length of the first selected edge that has a UV,
  not a per-edge match; use it with edges of similar UV length.
- The UV Cursor pivot only works from the UV Editor; elsewhere it falls back to
  the UV center.
- The panel category changed from `SelMem` (previous internal build) to `UV`
  so it is no longer mixed with the Selection Memory add-on.
