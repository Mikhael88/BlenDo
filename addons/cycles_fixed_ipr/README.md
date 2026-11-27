# Cycles Fixed-Res IPR

Locked-resolution interactive Cycles preview in a dedicated Image Editor split, rendered
on the GPU with a fast GPU denoiser. The preview buffer keeps a fixed resolution while you
work, so panning and zooming (1%–800%) never re-render and editing the scene never mutates
render settings per frame. Everything the add-on changes for the session — render engine,
resolution percentage, samples, denoiser, device states and image format — is snapshotted
on start and restored exactly when you close the IPR.

## Install

1. Zip the `cycles_fixed_ipr` folder (or download the release zip).
2. In Blender: **Edit > Preferences > Add-ons > Install from Disk…**, pick the zip.
3. Enable **Cycles Fixed-Res IPR** in the add-on list.

## Usage

1. Open a 3D Viewport and press the **IPR** button in the viewport header, or open the
   **N** sidebar > **Cycles IPR** tab and click **Start Cycles IPR (Split)**.
2. The viewport splits and the new area becomes an Image Editor showing the live buffer.
3. Keep editing. With **Auto-Refresh** on, changes to geometry, lights, camera, world,
   holdouts or materials queue a new pass after the **Release Delay** (debounce).
4. Click **Lock / Pause** (header or sidebar) to freeze the current buffer; zoom stays free.
   Click again to resume — pending changes render immediately.
5. Use **Refresh Now** to force a pass even while the buffer is locked.
6. Set **Camera Resolution** to the percentage of the output resolution you want to
   preview (100% = full output size), and **IPR Samples** to the per-pass sample limit.
7. Choose the **GPU Backend** (CUDA or OptiX), the **GPU Denoiser** (OIDN GPU or OptiX AI)
   and optionally **Turbo IPR** for a faster, slightly simplified bounce/dicing setup.
8. Click **Close Cycles IPR** (or the panel-close button in the Image Editor header) to
   close the split and restore your original render settings.

UI locations: 3D Viewport header (`IPR`, lock, refresh), 3D Viewport sidebar tab
**Cycles IPR**, and the header of the IPR Image Editor (lock/live toggle, Turbo, refresh,
Fit, 50/100/200% presets, zoom slider, samples).

## Hotkeys

This add-on registers no default shortcuts — every action is a button, so no existing
user keymap is touched.

| Key | Mode | Action |
| --- | --- | --- |
| none | 3D Viewport | Start/close IPR — use the header `IPR` button |
| none | 3D Viewport | Refresh — use the header refresh button or **Refresh Now** |
| none | Image Editor (IPR) | Fit / zoom — buttons and zoom slider in the header |

Operators are available for custom shortcuts in **Preferences > Keymap**:
`cycles_ipr.toggle`, `cycles_ipr.refresh`, `cycles_ipr.set_zoom`.

## Compatibility

- Blender 5.0 or newer (developed and tested on 5.3).
- Cycles must be enabled (it ships with Blender).
- **Requires an NVIDIA GPU** with CUDA or OptiX; the CPU is deliberately excluded during
  IPR so the machine stays responsive. GPU denoising needs a recent NVIDIA driver.
- GPU Compositor on Vulkan is disabled during IPR by default (it can flash the viewport);
  enable **Run Compositor** only if you need it.

## Known limitations

- NVIDIA-only backends (CUDA/OptiX); no CPU or AMD/Metal IPR path.
- One IPR session at a time, tied to one Image Editor area and the active scene/camera.
- While IPR is active, the scene's render settings are temporarily changed for the session
  and restored on close; if Blender crashes mid-session they stay modified.
- The buffer is exchanged through a temporary 16-bit EXR in the system temp folder.
- Zooming scales the existing buffer on screen — it does not add detail, and changing
  **Buffer Resolution** or **IPR Samples** triggers a new pass.
- Not intended for animation playback: it is a change-driven preview, not a render farm.
