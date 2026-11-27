# RizomUV Bridge

Round-trip UV maps between Blender and RizomUV. The add-on exports the selected meshes to a
temporary OBJ in the RizomUV-friendly Y-up orientation, launches RizomUV on that file, and later
reads the saved OBJ back and transfers its UVs onto the same meshes in Blender. Positions are used
to match faces, so topology must stay unchanged while the file is open in RizomUV.

## Install

1. Download the `rizomuv_bridge` folder (or its zip).
2. In Blender: **Preferences > Add-ons > Install from Disk**, pick the zip / `__init__.py`.
3. Enable the checkbox next to **RizomUV Bridge**.

## Setup: RizomUV path

RizomUV is **external software** and is not bundled. The add-on needs the path to `rizomuv.exe`:

1. **Preferences > Add-ons > RizomUV Bridge**.
2. Set **RizomUV Executable** to your `rizomuv.exe`
   (typically `C:\Program Files\Rizom Lab\RizomUV <version>\rizomuv.exe`).
3. Leave the field empty to let the add-on look the path up in the Windows registry.

If no path is found, **Send to RizomUV** stops with an error telling you to set it in the add-on
preferences.

## Usage

1. Open the 3D Viewport sidebar (`N`) and switch to the **RizomUV** tab.
2. Select one or more mesh objects.
3. Click **Send to RizomUV** (step 1). The meshes are written to
   `<temp>/rizomuv_bridge/bridge.obj` and RizomUV opens it.
4. Unwrap / pack the UVs in RizomUV, then save the file (`Ctrl+S`) and close it if you like.
5. Back in Blender click **Get from RizomUV** (step 3). The UVs of the exported meshes are
   overwritten with the UVs in the saved OBJ.

The OBJ keeps the object names, so several meshes can be round-tripped in one go.

## Hotkeys

None. Every action is a panel button.

## Compatibility

- Blender 5.0+ (tested on 5.3).
- RizomUV VS RS 2022 and newer (path configured in the add-on preferences).
- No Python dependencies beyond Blender's bundled modules.

## Known limitations

- Face matching is positional: do not add, delete or move geometry in Blender between **Send** and
  **Get**, or those faces are skipped.
- Only the active UV map of each mesh is exported and updated.
- Communication happens through a single shared temporary file; export a new set of objects before
  importing a different one.
- Windows registry auto-detection is the only automatic path lookup (no macOS/Linux discovery).
