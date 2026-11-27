# Batch Camera Render

Queue several cameras, give each one its own frame range, and render the whole
queue in a separate background Blender process so you keep working in the
current file. Every camera writes its own image sequence
(`<camera>_<output filename>`) next to the scene output path, so results never
overwrite each other. Order the queue with the up/down buttons; a "Playblast"
mode renders a fast Workbench preview instead of the final engine.

## Install

1. Download/clone this repository.
2. Zip the `batch_camera_render` folder (or use the release zip).
3. Blender > Preferences > Add-ons > Install from Disk, pick the zip, then
   enable "Batch Camera Render".

## Usage

1. Save the .blend file (the addon uses the saved file to launch the background
   process).
2. Open Properties > Render > **Batch Camera Render**.
3. Choose **Render Type**: *Full Render* (scene settings) or *Playblast*
   (Workbench preview).
4. Click **+** to add an entry. The active scene camera and the scene frame
   range are filled in; pick another camera in the list if needed and set the
   start/end frames per entry.
5. Uncheck an entry to skip it without deleting it.
6. Reorder with the arrow buttons, remove with **-**, clear everything with the
   trash button.
7. Click **Start Background Batch**. A new console window opens and renders each
   camera in queue order. Close that window to cancel the batch.

Output naming: each camera renders to `<camera>_<current output filename>`.
Set the destination folder/filename in Properties > Output.

## Hotkeys

None. The addon is operated from the Render properties panel only.

## Compatibility

- Blender 5.0+ (tested on 5.3).
- No external dependencies; uses the running Blender binary to launch the
  background process, so no Blender path has to be configured.

## Known limitations

- The .blend must be saved and free of unsaved changes before starting; the
  background process renders the saved file.
- There is no in-Blender cancel button: cancel by closing the spawned console
  window (or ending the background Blender process).
- Progress is printed in the console window of the background process only.
- ``#`` frame placeholders in the output filename are kept, so Blender appends
  the frame number as usual; the camera name is only a prefix.
- If the output path is a plain folder, files are named
  `<camera>_render####` (frame numbers added by Blender).
- Temporary job files go to the system temp folder and are deleted by the
  background process when it finishes.
