
bl_info = {
    "name": "Asset Optimizer (GLB / KTX2 / Draco)",
    "author": "Michele Faccoli",
    "version": (1, 2, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Sidebar > Optimize",
    "description": "Resize textures, decimate, compress PNG/KTX2 and export GLB with Draco or Meshopt.",
    "category": "Import-Export",
}

import bpy
import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed
import os
import shutil
import math
import tempfile
import subprocess
from pathlib import Path

# =========================
#  Utilities & Globals
# =========================
OO_SWAPS = []          # [(image, original_path, staged_path), ...]
OO_STAGING_DIR = None  # Temporary folder used for compressed PNG staging

_PKG = __package__ or os.path.basename(os.path.dirname(os.path.abspath(__file__)))
_preview = None

def _icon():
    global _preview
    if _preview is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        try:
            _preview = bpy.utils.previews.new()
            _preview.load("main", path, 'IMAGE')
        except Exception:
            _preview = None
            return 0
    try:
        return _preview["main"].icon_id
    except Exception:
        return 0

def _prefs():
    addon = bpy.context.preferences.addons.get(_PKG)
    return getattr(addon, "preferences", None) if addon else None

def _tool_path(cmd: str):
    """Resolve an external tool: configured tools folder first, then PATH."""
    prefs = _prefs()
    folder = getattr(prefs, "tool_dir", "") if prefs else ""
    if folder:
        base = Path(bpy.path.abspath(folder))
        for cand in (cmd, cmd + ".exe"):
            p = base / cand
            if p.is_file():
                return str(p)
    return shutil.which(cmd)

def _have(cmd: str) -> bool:
    return _tool_path(cmd) is not None

def _run(cmd: list, check=True):
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=check)

def _find_gltfpack():
    # 1. User preference (Preferences > Add-ons > Asset Optimizer)
    prefs = _prefs()
    custom = getattr(prefs, "gltfpack_path", "") if prefs else ""
    if custom:
        p_custom = Path(bpy.path.abspath(custom))
        return str(p_custom) if p_custom.is_file() else None

    # 2. Local 'bin' folder next to this script (native build with BasisU)
    try:
        local_exe = Path(__file__).resolve().parent / "bin" / "gltfpack.exe"
        if local_exe.exists():
            return str(local_exe)
    except Exception:
        pass

    # 3. System PATH (native .exe only: .cmd/.bat wrappers lack BasisU)
    cmd = shutil.which("gltfpack.exe")
    if cmd:
        return cmd
    cmd = shutil.which("gltfpack")
    if cmd and not cmd.lower().endswith((".cmd", ".bat")):
        return cmd
    return None

def _have_gltfpack() -> bool:
    return _find_gltfpack() is not None

def _gltfpack_missing_hint() -> str:
    return ("gltfpack not found. Set its executable in Preferences > Add-ons > "
            "Asset Optimizer (external tools) or install it and add it to PATH.")

def _run_gltfpack(src_glb: Path, dest_glb: Path, mode='UASTC', quality=8, limit_tex=0, pow2=False, use_meshopt=False, no_quantize=True, keep_extras=True):
    pack_tool = _find_gltfpack()
    if not pack_tool:
        raise RuntimeError(_gltfpack_missing_hint())

    cmd = [pack_tool, "-i", str(src_glb), "-o", str(dest_glb)]

    # KTX2 mode: UASTC (-tu) or ETC1S (-tc)
    if mode == 'UASTC':
        cmd.append("-tu")
    else:
        cmd.append("-tc")

    # Texture quality 1-10
    cmd += ["-tq", str(max(1, min(10, int(quality))))]

    # Texture resolution limit
    if limit_tex and limit_tex > 0:
        cmd += ["-tl", str(int(limit_tex))]

    # Force power-of-two textures
    if pow2:
        cmd.append("-tp")

    # Keep node hierarchy and materials
    cmd += ["-kn", "-km"]
    if keep_extras:
        cmd.append("-ke")

    # Geometry / meshopt
    if use_meshopt:
        cmd.append("-c")
    elif no_quantize:
        cmd.append("-noq")

    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"gltfpack error: {res.stderr or res.stdout}")

def _process_glb_with_gltfpack(raw_glb_path: str, final_glb_path: str, mode, quality, limit_tex, pow2, use_meshopt, no_quantize, keep_extras):
    try:
        _run_gltfpack(
            src_glb=Path(raw_glb_path),
            dest_glb=Path(final_glb_path),
            mode=mode,
            quality=quality,
            limit_tex=limit_tex,
            pow2=pow2,
            use_meshopt=use_meshopt,
            no_quantize=no_quantize,
            keep_extras=keep_extras
        )
    finally:
        if os.path.exists(raw_glb_path) and os.path.abspath(raw_glb_path) != os.path.abspath(final_glb_path):
            try:
                os.remove(raw_glb_path)
            except Exception:
                pass

def _active_mode():
    obj = bpy.context.active_object
    return obj.mode if obj else "OBJECT"

def _set_mode(mode: str):
    try:
        bpy.ops.object.mode_set(mode=mode)
    except Exception:
        pass

def _collect_targets(use_selection: bool):
    if use_selection:
        return [o for o in bpy.context.selected_objects if o.type == 'MESH']
    return [o for o in bpy.context.view_layer.objects if o.type == 'MESH' and o.visible_get()]

def _get_root_parent(obj):
    root = obj
    while root.parent is not None:
        root = root.parent
    return root

def _collect_root_targets(use_selection: bool):
    if use_selection:
        seeds = list(bpy.context.selected_objects)
    else:
        seeds = [o for o in bpy.context.view_layer.objects if o.visible_get()]

    roots = []
    seen = set()
    for o in seeds:
        root = _get_root_parent(o)
        if root.name in seen:
            continue
        has_mesh = (root.type == 'MESH') or any(
            c.type == 'MESH' for c in getattr(root, "children_recursive", [])
        )
        if has_mesh:
            seen.add(root.name)
            roots.append(root)
    return roots

def _collect_meshes_in_hierarchies(roots):
    meshes = []
    seen = set()
    for r in roots:
        for o in [r] + list(getattr(r, "children_recursive", [])):
            if o.type == 'MESH' and o.name not in seen:
                seen.add(o.name)
                meshes.append(o)
    return meshes

def _select_hierarchy(root):
    bpy.ops.object.select_all(action='DESELECT')
    for o in [root] + list(getattr(root, "children_recursive", [])):
        try:
            o.select_set(True)
        except Exception:
            pass

def _collect_images_from_objects(objects):
    images = set()
    for obj in objects:
        for slot in obj.material_slots:
            mat = slot.material
            if not mat or not mat.use_nodes or not mat.node_tree:
                continue
            for n in mat.node_tree.nodes:
                if n.type == 'TEX_IMAGE' and getattr(n, "image", None):
                    img = n.image
                    if img is not None:
                        images.add(img)
    return images

def _purge_our_mods(objects):
    names = {"OO_TestDecimate"}
    for o in objects:
        if o.type != 'MESH':
            continue
        for m in list(o.modifiers):
            if m.name in names:
                try:
                    o.modifiers.remove(m)
                except Exception:
                    pass

def _to_rad(deg: float) -> float:
    return deg * math.pi / 180.0

def _safe_filename(name: str) -> str:
    """Make an object name safe to use as a file name on disk (Windows included)."""
    invalid = '<>:"/\\|?*'
    out = "".join((c if c not in invalid else "_") for c in name)
    out = out.strip().strip(".")
    return out or "object"

# =========================
#  Texture Resize (orig)
# =========================
def resize_scene_textures(max_size: int):
    """
    Downscale images that are too large (destructive on the datablock).
    """
    for image in bpy.data.images:
        try:
            w, h = image.size[0], image.size[1]
        except Exception:
            continue
        if max(w, h) > max_size:
            scale = max_size / max(w, h)
            new_w = max(1, int(w * scale))
            new_h = max(1, int(h * scale))
            try:
                image.scale(new_w, new_h)  # RAM only; save the .blend to persist
            except Exception:
                pass

# =========================
#  PNG Compress (staging)
# =========================
def _compress_png_file(src: Path, dest: Path, qmin=65, qmax=90, speed=1, keep_metadata=False):
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmpdir = Path(tempfile.mkdtemp(prefix="oo_png_"))
    work = tmpdir / src.name
    shutil.copy2(src, work)

    # pngquant (lossy perceptual) when available
    pngquant = _tool_path("pngquant")
    if pngquant:
        args = [
            pngquant,
            f"--quality={qmin}-{qmax}",
            f"--speed={speed}",
            "--force",
            "--skip-if-larger",
        ]
        if not keep_metadata:
            args += ["--strip"]
        args += ["--output", str(work), "--", str(work)]
        subprocess.run(args)

    # oxipng (lossless repack) or zopflipng
    oxipng = _tool_path("oxipng")
    zopflipng = _tool_path("zopflipng")
    if oxipng:
        strip = [] if keep_metadata else ["--strip", "all"]
        _run([oxipng, "-o", "4", "--nb", "--fix"] + strip + [str(work)], check=False)
    elif zopflipng:
        args = [zopflipng, "-m", "-y"]
        if not keep_metadata:
            args += ["--strip", "all"]
        tmp_out = tmpdir / ("z_" + src.name)
        _run(args + [str(work), str(tmp_out)], check=False)
        if tmp_out.exists():
            shutil.move(tmp_out, work)
    else:
        # minimal fallback: quantize via Pillow (only if the user already has it)
        try:
            from PIL import Image, PngImagePlugin
            im = Image.open(work).convert("RGBA")
            im = im.quantize(colors=256, method=Image.MEDIANCUT, dither=Image.FLOYDSTEINBERG)
            if keep_metadata:
                im.save(work, optimize=True)
            else:
                im.save(work, optimize=True, pnginfo=PngImagePlugin.PngInfo())
        except Exception:
            pass

    old = os.path.getsize(src)
    new = os.path.getsize(work)
    if new < old:
        shutil.move(work, dest)
    else:
        shutil.copy2(src, dest)
    shutil.rmtree(tmpdir, ignore_errors=True)

def stage_and_swap_png_images(images, staging_dir: Path, qmin, qmax, speed, keep_metadata):
    """
    Write compressed copies to staging and repoint Image nodes to them (originals untouched).
    Swaps are stored in OO_SWAPS for restore.
    """
    global OO_SWAPS
    OO_SWAPS.clear()
    swaps = []

    for img in images:
        if not img or not img.filepath:
            continue
        p = Path(bpy.path.abspath(img.filepath))
        if (not p.exists()) or p.suffix.lower() != ".png":
            continue

        staged = staging_dir / p.name
        try:
            _compress_png_file(p, staged, qmin=qmin, qmax=qmax, speed=speed, keep_metadata=keep_metadata)
            original = img.filepath
            img.filepath = str(staged)
            try:
                img.reload()
            except Exception:
                pass
            swaps.append((img, original, str(staged)))
        except Exception:
            pass

    OO_SWAPS = swaps
    return swaps

def restore_swapped_images():
    global OO_SWAPS
    for img, original, _staged in OO_SWAPS:
        try:
            img.filepath = original
            img.reload()
        except Exception:
            pass
    OO_SWAPS = []

# =========================
#  Operators
# =========================
class OO_OT_TestViewport(bpy.types.Operator):
    """
    Adds Decimate as a live MODIFIER (not applied) and optionally links staged compressed PNGs.
    Nothing is exported; resolution is not reduced here (to stay non-destructive).
    """
    bl_idname = "oo.test_viewport"
    bl_label = "Test in Viewport (Non-Destructive)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scn = context.scene
        prev_mode = _active_mode()
        _set_mode("OBJECT")

        # Always read from the Scene
        decimate_ratio = float(scn.oo_decimate_ratio)
        use_selection = bool(scn.oo_use_selection)
        use_tex_compress = bool(scn.oo_use_tex_compress)
        png_qmin = int(scn.oo_png_qmin)
        png_qmax = int(scn.oo_png_qmax)
        png_speed = int(scn.oo_png_speed)
        png_keep_meta = bool(scn.oo_png_keep_meta)
        export_roots_only = bool(getattr(scn, "oo_export_root_parents_only", False))

        if export_roots_only:
            root_targets = _collect_root_targets(use_selection)
            objs = _collect_meshes_in_hierarchies(root_targets)
        else:
            objs = _collect_targets(use_selection)
        if not objs:
            self.report({'WARNING'}, "No visible or selected mesh found.")
            _set_mode(prev_mode)
            return {'CANCELLED'}

        # Remove any of our previous test modifiers
        _purge_our_mods(objs)

        # Add Decimate as a preview (not applied)
        for o in objs:
            m = o.modifiers.new(name="OO_TestDecimate", type='DECIMATE')
            m.decimate_type = 'COLLAPSE'
            m.ratio = max(0.0, min(1.0, decimate_ratio))

        # Staged PNG compression (no resize, non-destructive)
        global OO_STAGING_DIR
        OO_STAGING_DIR = Path(bpy.path.abspath("//")) / "_oo_viewport_staging"
        if use_tex_compress:
            imgs = _collect_images_from_objects(objs)
            stage_and_swap_png_images(
                imgs, OO_STAGING_DIR,
                qmin=png_qmin, qmax=png_qmax, speed=png_speed, keep_metadata=png_keep_meta
            )

        _set_mode(prev_mode)
        self.report({'INFO'}, "Preview applied. Use 'Restore Preview' to revert.")
        return {'FINISHED'}


class OO_OT_RestorePreview(bpy.types.Operator):
    bl_idname = "oo.restore_preview"
    bl_label = "Restore Preview"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scn = context.scene
        prev_mode = _active_mode()
        _set_mode("OBJECT")

        objs = _collect_targets(bool(scn.oo_use_selection))
        _purge_our_mods(objs)
        restore_swapped_images()

        # Clean staging dir
        global OO_STAGING_DIR
        if OO_STAGING_DIR:
            try:
                shutil.rmtree(OO_STAGING_DIR, ignore_errors=True)
            except Exception:
                pass
        OO_STAGING_DIR = None

        _set_mode(prev_mode)
        self.report({'INFO'}, "Preview restored.")
        return {'FINISHED'}


class OO_OT_ExportGLB(bpy.types.Operator):
    """
    Full export pipeline:
      - (opt) Texture resolution reduction (destructive on the datablock)
      - (opt) PNG compression in staging, swapped into materials
      - (opt) KTX2 (Basis Universal) texture compression via gltfpack
      - GLB export with Draco or Meshopt, dropping the elements you disabled
      - (opt) One separate .glb file per target object
      - Texture restore and cleanup after export
    Decimation is applied at export time via export_apply=True (nothing permanent).
    """
    bl_idname = "oo.export_glb"
    bl_label = "Export GLB (Draco / KTX2)"
    bl_options = {'REGISTER', 'UNDO'}

    filepath: bpy.props.StringProperty(
        name="Output GLB",
        subtype='FILE_PATH',
        default="//optimized_model.glb"
    )

    def execute(self, context):
        scn = context.scene
        prev_mode = _active_mode()
        _set_mode("OBJECT")

        # --- Read scene properties
        decimate_ratio = float(scn.oo_decimate_ratio)
        reduce_tex = bool(scn.oo_reduce_texture_size)
        max_tex = int(scn.oo_max_texture_size)
        use_tex_compress = bool(scn.oo_use_tex_compress)
        png_qmin = int(scn.oo_png_qmin)
        png_qmax = int(scn.oo_png_qmax)
        png_speed = int(scn.oo_png_speed)
        png_keep_meta = bool(scn.oo_png_keep_meta)
        export_roots_only = bool(getattr(scn, "oo_export_root_parents_only", False))
        use_selection = bool(scn.oo_use_selection)
        clean_after = bool(scn.oo_clean_after)
        draco_level = int(scn.oo_draco_level)
        export_separate = bool(scn.oo_export_separate_files)

        # KTX2 props
        use_ktx2 = bool(scn.oo_use_ktx2)
        ktx2_mode = getattr(scn, "oo_ktx2_mode", 'UASTC')
        ktx2_quality = int(getattr(scn, "oo_ktx2_quality", 8))
        ktx2_meshopt = bool(getattr(scn, "oo_ktx2_meshopt", False))
        ktx2_pow2 = bool(getattr(scn, "oo_ktx2_pow2", False))

        if use_ktx2 and not _have_gltfpack():
            self.report({'ERROR'}, _gltfpack_missing_hint())
            _set_mode(prev_mode)
            return {'CANCELLED'}

        # discard flags (inverted for the export call)
        discard_anims = bool(scn.oo_discard_animations)
        discard_skins = bool(scn.oo_discard_rigs)
        discard_morphs = bool(scn.oo_discard_morphs)
        discard_cams = bool(scn.oo_discard_cameras)
        discard_lights = bool(scn.oo_discard_lights)
        discard_extras = bool(scn.oo_discard_extras)

        if export_roots_only:
            root_targets = _collect_root_targets(use_selection)
            objs = _collect_meshes_in_hierarchies(root_targets)
        else:
            root_targets = None
            objs = _collect_targets(use_selection)
        if not objs:
            self.report({'WARNING'}, "No visible or selected mesh found.")
            _set_mode(prev_mode)
            return {'CANCELLED'}

        # --- Remember the original selection for restore
        orig_selected = list(context.selected_objects)
        orig_active = context.view_layer.objects.active

        # --- Drop stale test modifiers, add a fresh Decimate for the export
        _purge_our_mods(objs)
        added_mods = []
        for o in objs:
            m = o.modifiers.new(name="OO_TestDecimate", type='DECIMATE')
            m.decimate_type = 'COLLAPSE'
            m.ratio = max(0.0, min(1.0, decimate_ratio))
            added_mods.append((o, m))

        # --- Reduce texture resolution (destructive)
        if reduce_tex and max_tex >= 300:
            resize_scene_textures(max_tex)

        # --- Staging + PNG swap (gltfpack handles textures directly when KTX2 is on)
        global OO_STAGING_DIR
        OO_STAGING_DIR = Path(bpy.path.abspath("//")) / "_oo_export_staging"
        if use_tex_compress and not use_ktx2:
            if not (_have("pngquant") or _have("oxipng") or _have("zopflipng")):
                self.report({'WARNING'},
                            "No PNG optimizer found (pngquant / oxipng). Configure it in "
                            "Preferences > Add-ons > Asset Optimizer; PNGs are exported unchanged.")
            imgs = _collect_images_from_objects(objs)
            stage_and_swap_png_images(
                imgs, OO_STAGING_DIR,
                qmin=png_qmin, qmax=png_qmax, speed=png_speed, keep_metadata=png_keep_meta
            )

        # With KTX2, Draco must stay off so gltfpack can process the file
        use_draco = (not use_ktx2)
        gltf_common_kwargs = dict(
            export_format='GLB',
            export_apply=True,  # apply modifiers on export
            # Draco (only when KTX2 is off)
            export_draco_mesh_compression_enable=use_draco,
            export_draco_mesh_compression_level=draco_level if use_draco else 0,
            # Include / discard
            export_animations=not discard_anims,
            export_skins=not discard_skins,
            export_morph=not discard_morphs,
            export_cameras=not discard_cams,
            export_lights=not discard_lights,
            export_extras=not discard_extras,
            # Typical cleanup settings
            export_image_format='AUTO',
            export_keep_originals=False,
        )

        exported = []
        failed = []

        try:
            if export_separate:
                # One .glb per target object, named after the scene object
                out_dir = os.path.dirname(bpy.path.abspath(self.filepath))
                os.makedirs(out_dir, exist_ok=True)
                if export_roots_only:
                    targets = root_targets
                else:
                    # Skip children whose parent is already in the list
                    targets = [o for o in objs if not (o.parent and o.parent in objs)]
                for o in targets:
                    obj_path = os.path.join(out_dir, _safe_filename(o.name) + ".glb")
                    try:
                        _select_hierarchy(o)
                        context.view_layer.objects.active = o
                        if use_ktx2:
                            raw_tmp = os.path.join(out_dir, _safe_filename(o.name) + ".raw.glb")
                            bpy.ops.export_scene.gltf(
                                filepath=raw_tmp,
                                use_selection=True,
                                **gltf_common_kwargs
                            )
                            _process_glb_with_gltfpack(
                                raw_glb_path=raw_tmp,
                                final_glb_path=obj_path,
                                mode=ktx2_mode,
                                quality=ktx2_quality,
                                limit_tex=max_tex if reduce_tex else 0,
                                pow2=ktx2_pow2,
                                use_meshopt=ktx2_meshopt,
                                no_quantize=not ktx2_meshopt,
                                keep_extras=not discard_extras,
                            )
                        else:
                            bpy.ops.export_scene.gltf(
                                filepath=obj_path,
                                use_selection=True,
                                **gltf_common_kwargs
                            )
                        exported.append(obj_path)
                    except Exception as e:
                        failed.append((o.name, str(e)))
            else:
                # Single file with all targets
                out_path = bpy.path.abspath(self.filepath)
                os.makedirs(os.path.dirname(out_path), exist_ok=True)
                if export_roots_only:
                    bpy.ops.object.select_all(action='DESELECT')
                    for r in root_targets:
                        for item in [r] + list(getattr(r, "children_recursive", [])):
                            try:
                                item.select_set(True)
                            except Exception:
                                pass
                    if root_targets:
                        context.view_layer.objects.active = root_targets[0]
                elif use_selection:
                    # Include every child (empties / snaps) of each selected object
                    for o in list(context.selected_objects):
                        for child in getattr(o, "children_recursive", []):
                            try:
                                child.select_set(True)
                            except Exception:
                                pass
                if use_ktx2:
                    raw_tmp = out_path + ".raw.glb"
                    bpy.ops.export_scene.gltf(
                        filepath=raw_tmp,
                        use_selection=(use_selection or export_roots_only),
                        **gltf_common_kwargs
                    )
                    _process_glb_with_gltfpack(
                        raw_glb_path=raw_tmp,
                        final_glb_path=out_path,
                        mode=ktx2_mode,
                        quality=ktx2_quality,
                        limit_tex=max_tex if reduce_tex else 0,
                        pow2=ktx2_pow2,
                        use_meshopt=ktx2_meshopt,
                        no_quantize=not ktx2_meshopt,
                        keep_extras=not discard_extras,
                    )
                else:
                    bpy.ops.export_scene.gltf(
                        filepath=out_path,
                        use_selection=(use_selection or export_roots_only),
                        **gltf_common_kwargs
                    )
                exported.append(out_path)
        except Exception as e:
            self.report({'ERROR'}, f"GLB export failed: {e}")
            restore_swapped_images()
            if clean_after:
                for o, m in added_mods:
                    try:
                        o.modifiers.remove(m)
                    except Exception:
                        pass
                try:
                    shutil.rmtree(OO_STAGING_DIR, ignore_errors=True)
                except Exception:
                    pass
            _set_mode(prev_mode)
            return {'CANCELLED'}

        # --- Restore
        restore_swapped_images()
        if clean_after:
            for o, m in added_mods:
                try:
                    o.modifiers.remove(m)
                except Exception:
                    pass
            try:
                shutil.rmtree(OO_STAGING_DIR, ignore_errors=True)
            except Exception:
                pass

        # --- Restore the original selection
        try:
            bpy.ops.object.select_all(action='DESELECT')
            for o in orig_selected:
                o.select_set(True)
            context.view_layer.objects.active = orig_active
        except Exception:
            pass

        _set_mode(prev_mode)

        if export_separate:
            out_dir = os.path.dirname(bpy.path.abspath(self.filepath))
            msg = f"Export finished: {len(exported)} .glb file(s) in {out_dir}"
            if failed:
                msg += f" | Failed: {len(failed)} ({', '.join(n for n, _ in failed)})"
                self.report({'WARNING'}, msg)
            else:
                self.report({'INFO'}, msg)
        else:
            self.report({'INFO'}, f"Export finished: {exported[0]}")

        return {'FINISHED'}

    def invoke(self, context, event):
        # open the file browser with the current values
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

# =========================
#  Add-on preferences
# =========================
class OO_AddonPreferences(bpy.types.AddonPreferences):
    bl_idname = _PKG

    gltfpack_path: bpy.props.StringProperty(
        name="gltfpack Executable",
        subtype='FILE_PATH',
        default="",
        description="Path to gltfpack (native build with BasisU). Leave empty to use the bundled "
                    "'bin' folder or the system PATH",
    )
    tool_dir: bpy.props.StringProperty(
        name="Extra Tools Folder",
        subtype='DIR_PATH',
        default="",
        description="Folder holding optional encoders (pngquant, oxipng, zopflipng); "
                    "the system PATH is used as fallback",
    )

    def draw(self, context):
        layout = self.layout
        col = layout.column()
        col.label(text="External tools (only needed for KTX2 / PNG compression):", icon='TOOL_SETTINGS')
        col.prop(self, "gltfpack_path")
        col.prop(self, "tool_dir")
        box = layout.box()
        box.label(text="Requirements", icon='INFO')
        box.label(text="KTX2 / Meshopt: gltfpack (native build with Basis Universal)")
        box.label(text="PNG compression: pngquant and/or oxipng (optional, any one works)")
        box.label(text="Leave paths empty to auto-detect from the add-on 'bin' folder or PATH.")

# =========================
#  UI Panel
# =========================
class OO_PT_OptimizePanel(bpy.types.Panel):
    bl_idname = "OO_PT_optimize_panel"
    bl_label = "Optimize"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Optimize"

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        scn = context.scene
        layout = self.layout

        # Quick actions
        col = layout.column(align=True)
        col.scale_y = 1.15
        col.operator("oo.test_viewport", text="Test in Viewport (Non-Destructive)", icon='MODIFIER')
        col.operator("oo.restore_preview", text="Restore Preview", icon='LOOP_BACK')

        col = layout.column(align=True)
        col.scale_y = 1.3
        col.operator("oo.export_glb", text="Export GLB (Draco / KTX2)", icon_value=_icon())

        # Decimation
        box = layout.box()
        box.label(text="Decimate", icon='MOD_DECIM')
        box.prop(scn, "oo_decimate_ratio", text="Ratio", slider=True)

        # Texture resolution
        box = layout.box()
        box.label(text="Texture Resolution", icon='IMAGE_DATA')
        box.prop(scn, "oo_reduce_texture_size", text="Reduce Size (Destructive)")
        col = box.column()
        col.enabled = scn.oo_reduce_texture_size
        col.prop(scn, "oo_max_texture_size", text="Max Size (px)")

        # KTX2 (Basis Universal)
        box_ktx = layout.box()
        box_ktx.label(text="KTX2 Textures (Basis Universal)", icon='TEXTURE_DATA')
        box_ktx.prop(scn, "oo_use_ktx2", text="Compress Textures to KTX2 in GLB")
        if scn.oo_use_ktx2:
            if not _have_gltfpack():
                box_ktx.label(text="gltfpack not found (set the path in Preferences)", icon='ERROR')
            else:
                box_ktx.label(text="gltfpack detected", icon='CHECKMARK')
            sub = box_ktx.column(align=True)
            sub.prop(scn, "oo_ktx2_mode", text="Format")
            sub.prop(scn, "oo_ktx2_quality", text="Quality (1-10)")
            sub = box_ktx.column(align=True)
            sub.prop(scn, "oo_ktx2_pow2", text="Power of Two (POT)")
            sub.prop(scn, "oo_ktx2_meshopt", text="Meshopt Geometry")

        # Standard PNG compression (used when KTX2 is off)
        box_png = layout.box()
        box_png.label(text="PNG Compression", icon='FILE_IMAGE')
        box_png.prop(scn, "oo_use_tex_compress", text="Compress PNG Textures (Staging)")
        if scn.oo_use_tex_compress:
            if scn.oo_use_ktx2:
                box_png.label(text="Note: KTX2 takes priority for the exported GLB", icon='INFO')
            if not _have("pngquant"):
                box_png.label(text="pngquant not found (optional, recommended)", icon='INFO')
            if not _have("oxipng") and not _have("zopflipng"):
                box_png.label(text="oxipng / zopflipng not found (optional)", icon='INFO')
            sub = box_png.column(align=True)
            row = sub.row(align=True)
            row.prop(scn, "oo_png_qmin", text="Q Min")
            row.prop(scn, "oo_png_qmax", text="Q Max")
            row = sub.row(align=True)
            row.prop(scn, "oo_png_speed", text="Speed")
            row.prop(scn, "oo_png_keep_meta", text="Keep Metadata")

        # Export options
        box = layout.box()
        box.label(text="Export Options", icon='EXPORT')
        row = box.row(align=True)
        row.prop(scn, "oo_use_selection", text="Selection Only")
        row.prop(scn, "oo_clean_after", text="Clean After Export")
        if not scn.oo_use_ktx2:
            box.prop(scn, "oo_draco_level", text="Draco Level", slider=True)
        else:
            box.label(text="Draco disabled (replaced by KTX2 / Meshopt)", icon='INFO')
        box.prop(scn, "oo_export_separate_files", text="One .glb File per Object")
        if scn.oo_export_separate_files:
            box.label(text="File name = object name, in the chosen folder", icon='INFO')
        box.prop(scn, "oo_export_root_parents_only", text="Root Parents Only (With Children)")
        if scn.oo_export_root_parents_only:
            box.label(text="Exports the root parent of each group plus all nested children", icon='INFO')

        # Discard toggles
        box = layout.box()
        box.label(text="Discard from GLB", icon='TRASH')
        col = box.column(align=True)
        row = col.row(align=True)
        row.prop(scn, "oo_discard_animations", text="Animations")
        row.prop(scn, "oo_discard_rigs", text="Rig / Skinning")
        row = col.row(align=True)
        row.prop(scn, "oo_discard_morphs", text="Morph Targets")
        row.prop(scn, "oo_discard_cameras", text="Cameras")
        row = col.row(align=True)
        row.prop(scn, "oo_discard_lights", text="Lights")
        row.prop(scn, "oo_discard_extras", text="Extras")

# =========================
#  Scene Props + Register
# =========================
def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    bpy.utils.register_class(OO_AddonPreferences)
    bpy.utils.register_class(OO_OT_TestViewport)
    bpy.utils.register_class(OO_OT_RestorePreview)
    bpy.utils.register_class(OO_OT_ExportGLB)
    bpy.utils.register_class(OO_PT_OptimizePanel)

    scn = bpy.types.Scene
    scn.oo_decimate_ratio = bpy.props.FloatProperty(
        name="Decimate Ratio",
        description="Collapse ratio applied by the Decimate modifier (1.0 = unchanged)",
        default=0.5, min=0.0, max=1.0,
    )
    scn.oo_reduce_texture_size = bpy.props.BoolProperty(
        name="Reduce Texture Size",
        description="Downscale images larger than the maximum size (destructive on the datablock)",
        default=False,
    )
    scn.oo_max_texture_size = bpy.props.IntProperty(
        name="Max Texture Size",
        description="Longest edge allowed for textures, in pixels",
        default=1024, min=300, max=8192,
    )

    # KTX2 props
    scn.oo_use_ktx2 = bpy.props.BoolProperty(
        name="Texture KTX2",
        description="Convert GLB textures to the compressed KTX2 format (KHR_texture_basisu) via gltfpack",
        default=True,
    )
    scn.oo_ktx2_mode = bpy.props.EnumProperty(
        name="KTX2 Format",
        description="UASTC for high fidelity and normal maps; ETC1S for the smallest files",
        items=[
            ('UASTC', "UASTC (High Quality)", "UASTC: best visual quality, ideal for normal maps and PBR"),
            ('ETC1S', "ETC1S (Small Files)", "ETC1S: aggressive compression, much lighter files"),
        ],
        default='UASTC',
    )
    scn.oo_ktx2_quality = bpy.props.IntProperty(
        name="KTX2 Quality",
        description="Basis Universal compression quality (1-10)",
        default=8,
        min=1,
        max=10,
    )
    scn.oo_ktx2_pow2 = bpy.props.BoolProperty(
        name="Force Power of Two",
        description="Resize textures to power-of-two dimensions (required by some legacy WebGL engines)",
        default=False,
    )
    scn.oo_ktx2_meshopt = bpy.props.BoolProperty(
        name="Meshopt Compression",
        description="Also compress vertex geometry with EXT_meshopt_compression",
        default=False,
    )

    # PNG compression
    scn.oo_use_tex_compress = bpy.props.BoolProperty(
        name="Compress PNG",
        description="Compress PNG textures in a staging folder before export",
        default=False,
    )
    scn.oo_png_qmin = bpy.props.IntProperty(
        name="Q Min", description="Minimum PNG quality (pngquant)", default=65, min=0, max=100)
    scn.oo_png_qmax = bpy.props.IntProperty(
        name="Q Max", description="Maximum PNG quality (pngquant)", default=90, min=0, max=100)
    scn.oo_png_speed = bpy.props.IntProperty(
        name="Speed", description="pngquant speed: 1 = slowest/best, 11 = fastest", default=1, min=1, max=11)
    scn.oo_png_keep_meta = bpy.props.BoolProperty(
        name="Keep Metadata", description="Keep PNG metadata (chunks) when compressing", default=False)

    # Export
    scn.oo_use_selection = bpy.props.BoolProperty(
        name="Use Selection Only", description="Export only selected objects", default=False)
    scn.oo_clean_after = bpy.props.BoolProperty(
        name="Clean After Export",
        description="Remove temporary modifiers and staging files after the export",
        default=True,
    )
    scn.oo_draco_level = bpy.props.IntProperty(
        name="Draco Level", description="Draco mesh compression level (0-10)", default=6, min=0, max=10)
    scn.oo_export_separate_files = bpy.props.BoolProperty(
        name="Export Separate Files",
        description="Export one .glb file per target object, named after the scene object",
        default=False,
    )
    scn.oo_export_root_parents_only = bpy.props.BoolProperty(
        name="Root Parents Only (With Children)",
        description="Walk up to the root parent of every group and export it with all nested children",
        default=False,
    )

    # Discard
    scn.oo_discard_animations = bpy.props.BoolProperty(
        name="Discard Animations", description="Drop animations from the GLB", default=True)
    scn.oo_discard_rigs = bpy.props.BoolProperty(
        name="Discard Rig", description="Drop skins and rigging from the GLB", default=True)
    scn.oo_discard_morphs = bpy.props.BoolProperty(
        name="Discard Morphs", description="Drop shape keys / morph targets from the GLB", default=True)
    scn.oo_discard_cameras = bpy.props.BoolProperty(
        name="Discard Cameras", description="Drop cameras from the GLB", default=True)
    scn.oo_discard_lights = bpy.props.BoolProperty(
        name="Discard Lights", description="Drop lights from the GLB", default=True)
    scn.oo_discard_extras = bpy.props.BoolProperty(
        name="Discard Extras", description="Drop custom properties and extras from the GLB", default=True)

def unregister():
    global _preview
    if _preview is not None:
        try:
            bpy.utils.previews.remove(_preview)
        except Exception:
            pass
    _preview = None

    del bpy.types.Scene.oo_decimate_ratio
    del bpy.types.Scene.oo_reduce_texture_size
    del bpy.types.Scene.oo_max_texture_size
    del bpy.types.Scene.oo_use_ktx2
    del bpy.types.Scene.oo_ktx2_mode
    del bpy.types.Scene.oo_ktx2_quality
    del bpy.types.Scene.oo_ktx2_pow2
    del bpy.types.Scene.oo_ktx2_meshopt
    del bpy.types.Scene.oo_use_tex_compress
    del bpy.types.Scene.oo_png_qmin
    del bpy.types.Scene.oo_png_qmax
    del bpy.types.Scene.oo_png_speed
    del bpy.types.Scene.oo_png_keep_meta
    del bpy.types.Scene.oo_use_selection
    del bpy.types.Scene.oo_clean_after
    del bpy.types.Scene.oo_draco_level
    del bpy.types.Scene.oo_export_separate_files
    del bpy.types.Scene.oo_export_root_parents_only
    del bpy.types.Scene.oo_discard_animations
    del bpy.types.Scene.oo_discard_rigs
    del bpy.types.Scene.oo_discard_morphs
    del bpy.types.Scene.oo_discard_cameras
    del bpy.types.Scene.oo_discard_lights
    del bpy.types.Scene.oo_discard_extras

    bpy.utils.unregister_class(OO_PT_OptimizePanel)
    bpy.utils.unregister_class(OO_OT_ExportGLB)
    bpy.utils.unregister_class(OO_OT_RestorePreview)
    bpy.utils.unregister_class(OO_OT_TestViewport)
    bpy.utils.unregister_class(OO_AddonPreferences)

if __name__ == "__main__":
    register()
