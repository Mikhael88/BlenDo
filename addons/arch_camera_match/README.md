# Arch Camera Match

Match a Blender camera to a reference photo of a building. You draw vanishing
lines and ground points over the photo, the addon solves focal length, camera
height, shift (tilt-shift) and position, then helps you block out the volumes on
a 3D ground plane so the model lines up with the photo.

## Install

1. Download `arch_camera_match.zip` (or zip the `arch_camera_match` folder).
2. Blender > **Edit > Preferences > Add-ons > Install from Disk...**, pick the zip.
3. Enable **Camera: Arch Camera Match**.

## Usage

UI: **3D Viewport > Sidebar (N) > Arch Match** tab.

1. **Image & Camera Setup** - *Load Background Photo...* loads the reference
   photo as the camera background image and sets the render resolution to the
   photo size. The viewport switches to camera view.
2. **Align Guides & Ground Points** - press *Calibrate Guides On Screen*. The
   modal overlay draws the two vanishing-line pairs and the ground pins over the
   photo; drag the handles onto matching features of the photo:
   - yellow crosshair: ground origin (a corner at the foot of the building),
   - orange: back wall base on the left wall,
   - purple: planter base,
   - green: right window base.

   Optional: hold **Shift** while dragging for fine (0.15x) moves.
3. **Depth Constraint & Focal Length** - enter the estimated *Left Wall Length*
   and press *Auto-Compute Focal from Wall*, then *Apply Match to Camera* (or
   press Enter/Space in the modal). The camera gets the solved focal length,
   shift X/Y, rotation and location; the horizon is kept flat with a Y shift
   (tilt-shift) when *Lock Horizon* is on.
4. **Volume Blockout & Footprint** - *Generate 3D Ground Footprint* projects the
   pins onto Z = 0 and builds the walkable outline; *Create Initial Box* adds a
   parametric massing box (`Width X` / `Depth Y` / `Height Z`) on the ground
   plane so you can start modeling against the matched camera.

For angled shots, set **Shot Type** to *Corner / 2-Point (Angular)*; for a
courtyard seen frontally keep *Courtyard / 1-Point (Frontal)*, where the four
guides are solved together into one vanishing point.

## Hotkeys

| Key | Context | Action |
| --- | --- | --- |
| `N` | 3D Viewport | Toggle the sidebar (Arch Match tab) |
| `Numpad 0` | 3D Viewport | Enter/leave camera view (required for calibration) |
| `Left Mouse` drag | Calibrate Guides modal | Move the hovered pin/handle |
| `Shift` + drag | Calibrate Guides modal | Fine move |
| `Enter` / `Space` | Calibrate Guides modal | Confirm and apply the match |
| `Esc` / `Right Mouse` | Calibrate Guides modal | Cancel and keep current values |

No new keymap entries are registered; the addon only adds the sidebar panel and
its operators (`arch_camera.*`).

## Compatibility

- Blender 5.0+ (tested on 5.3), Windows/macOS/Linux.
- No external dependencies (uses bundled `numpy`).
- Background (`--background`) safe: registration never touches scene or window
  state, and the GPU overlay is only added while the calibration modal runs.

## Known limitations

- Calibration works only in the camera view; perspective/ortho viewport views
  are rejected.
- The solver assumes a level camera (no roll) and a flat ground plane at Z = 0.
- Focal length is derived from one measured wall length, so a wrong wall
  estimate scales the whole reconstruction.
- Generated objects keep fixed names (`Arch_Punti_Terra`, `PIN_*`,
  `Building_Volume`, `Ground_Plane`); re-running the operators updates them in
  place instead of creating duplicates.
