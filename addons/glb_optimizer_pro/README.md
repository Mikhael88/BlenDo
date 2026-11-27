# GLB Optimizer Pro

A Blender add-on that exports the selected object hierarchy to GLB with two compression
passes applied in one click: a scale-aware decimation level (dense meshes lose more faces
than small ones) and WebP texture downscaling, plus optional Draco mesh compression. It can
write one GLB per parent object (with a `materials` folder of single-material GLBs) or a
single merged GLB for the whole selection.

## Install

1. Download the repository zips or the `glb_optimizer_pro` folder.
2. Zip the `glb_optimizer_pro` folder so that `__init__.py` sits at its root.
3. Blender > Preferences > Add-ons > Install from Disk..., pick the zip, enable
   "GLB Optimizer Pro".

## Usage

1. Open the 3D Viewport, press `N`, and select the **GLB Optimizer** tab in the sidebar.
2. Set **Optimization Level** (0 = off, 10 = extreme). Decimation is density-based:
   face count divided by surface area, so large and small objects are reduced
   proportionally instead of by a flat ratio.
3. Choose **Max Texture Resolution** and **WebP Quality**, and set **Export Path**.
4. Optional preview: select meshes and press **Apply Preview** to add a temporary
   `GLB_Optimizer_Decimate` modifier. **Clear Preview** removes it. Nothing is applied
   destructively to the mesh data.
5. Pick the **Export Mode**:
   - *Separate Objects*: one `.glb` per selected parent object, plus a `materials`
     subfolder containing one GLB per unique material.
   - *Single File*: one `.glb` named after **File Name** holding the whole selection.
6. Press **Export Selection**. Decimation modifiers added for the export and the WebP
   texture remapping are rolled back afterwards.

## Hotkeys

None. The add-on only adds the sidebar panel; all actions are buttons.

## Compatibility

- Blender 5.0+ (tested on 5.3). GLTF exporter options used: `export_apply`,
  Draco compression, `export_image_format='AUTO'`, `export_hierarchy_flatten_objs`.
- Pillow is optional. If it is installed it is used for high-quality Lanczos resizing
  and precise WebP quality; otherwise Blender's built-in WebP writer is used. On the
  first export without Pillow the add-on attempts a silent `pip install` into the user
  scripts `modules` folder (needs network; skipped on failure).
- No other external dependencies.

## Known limitations

- WebP textures require the glTF `EXT_texture_webp` extension; viewers without it will
  not show the textures.
- Draco compression requires a decoder in the target viewer.
- Skinning, shape keys, animations, cameras and lights are not exported
  (`export_skins`, `export_morph`, `export_animations` disabled), so rigged characters
  lose their deformation.
- The WebP quality slider has no effect when Pillow is unavailable (native writer).
- Images are remapped and reloaded in place during export; a very large texture set can
  make the export take a while.
- Export requires Object Mode: the operator relies on selection and the glTF exporter.
