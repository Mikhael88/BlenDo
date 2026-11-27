# Asset Optimizer (GLB / KTX2 / Draco)

Asset Optimizer is a single side-panel workflow for preparing game-ready assets: it can
downscale textures, decimate meshes, compress PNG textures, compress textures to KTX2
(Basis Universal) and export GLB files with Draco or Meshopt geometry compression — one
file per object or a single combined file. Everything runs from the 3D Viewport sidebar,
and the temporary modifiers/texture swaps it creates are reverted after the export
(or manually via *Restore Preview*).

## Install

1. Download or clone this repository and zip the `asset_optimizer` folder (so the zip
   contains `asset_optimizer/__init__.py` and `asset_optimizer/icons/icon.png`).
2. Blender > *Edit > Preferences > Add-ons > Install from Disk...* and pick the zip.
3. Enable **Asset Optimizer (GLB / KTX2 / Draco)**.

## Usage

The UI lives in the 3D Viewport sidebar: press `N` and open the **Optimize** tab.

1. **Decimate** — set the ratio (1.0 = untouched).
2. **Texture Resolution** — optionally cap texture size in pixels. This is destructive on
   the image datablocks; save the .blend afterwards if you want to keep it.
3. **KTX2 Textures** — enable to compress textures inside the exported GLB with
   `gltfpack` (UASTC or ETC1S, quality 1–10, optional power-of-two and Meshopt geometry).
4. **PNG Compression** — alternative to KTX2: compresses PNG textures into a staging
   folder and repoints materials at the compressed copies for the duration of the export
   (originals are never modified).
5. **Export Options** — selection only, Draco level (used only when KTX2 is off), one GLB
   per object, root-parents-only grouping, and the *Discard from GLB* toggles for
   animations, rigs, morph targets, cameras, lights and extras.
6. Click **Export GLB (Draco / KTX2)** and choose the output file. With *One .glb File per
   Object* enabled the chosen folder receives one file per object, named after the object.
7. **Test in Viewport** applies the Decimate modifier non-destructively and optionally
   links staged compressed PNGs; **Restore Preview** removes them again.

## Hotkeys

None. This add-on registers no keymaps; everything is a button in the **Optimize** sidebar
tab.

## Compatibility

- Blender 5.0+ (tested on Blender 5.3).
- No Python dependencies are bundled.

External tools (all optional, never hardcoded — configure them in
*Preferences > Add-ons > Asset Optimizer*):

| Tool | Needed for | Notes |
| --- | --- | --- |
| `gltfpack` (native build with Basis Universal) | KTX2 textures, Meshopt geometry | Required when *KTX2 Textures* is enabled. Without it the export reports an error and stops. Looked up in the configured path, then `bin/` next to the add-on, then `PATH`. |
| `pngquant` | Lossy PNG quantization | Optional; any one of the PNG tools is enough. |
| `oxipng` or `zopflipng` | Lossless PNG repack | Optional; used after `pngquant` when present. |

If no PNG optimizer is found, the GLB is exported with the original PNGs and a warning is
shown. If Pillow happens to be installed in the Blender Python environment it is used as a
last-resort PNG quantizer, but it is not required.

## Known limitations

- Texture resizing is destructive on the image datablocks (no automatic undo of image pixels).
- Draco and KTX2 are mutually exclusive: when KTX2 is enabled Draco is turned off because
  gltfpack post-processes the exported file.
- PNG compression only touches textures referenced by the exported meshes' materials and
  only files that exist on disk as `.png` (packed/generated images are skipped).
- `.cmd`/`.bat` wrappers around `gltfpack` are ignored: they do not ship Basis Universal.
- Materials are passed through Blender's glTF exporter, so unsupported node setups are
  simplified exactly as in Blender's own GLB export.
