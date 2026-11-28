# SPDX-License-Identifier: GPL-3.0-or-later

bl_info = {
    "name": "Cycles Fixed-Res IPR",
    "author": "Michele Faccoli",
    "version": (1, 3, 0),
    "blender": (5, 0, 0),
    "location": "View3D Header > IPR | View3D > Sidebar (N) > Cycles IPR | Image Editor Header",
    "description": (
        "Locked-resolution Cycles interactive preview on GPU (CUDA/OptiX) with fast "
        "denoise, zero per-frame scene mutation and 1%-800% zoom without re-rendering."
    ),
    "category": "Render",
}

import os
import tempfile
import time
import numpy as np
import bpy
import bpy.utils.previews
from bpy.app.handlers import persistent
from bpy.props import (
    BoolProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)
from bpy.types import Operator, Panel, PropertyGroup

# ---------------------------------------------------------------------------
# Costanti & Stato runtime del modulo
# ---------------------------------------------------------------------------
_DISPLAY_IMAGE_NAME = "Cycles_IPR_Display"
_TEMP_EXR_PATH = os.path.join(tempfile.gettempdir(), f"cycles_ipr_buf_{os.getpid()}.exr")

_INTERACTIVE_MODAL_PREFIXES = (
    "TRANSFORM_OT_",
    "VIEW3D_OT_rotate",
    "VIEW3D_OT_move",
    "VIEW3D_OT_zoom",
    "VIEW3D_OT_dolly",
    "VIEW3D_OT_pan",
    "VIEW3D_OT_walk",
    "VIEW3D_OT_fly",
    "VIEW3D_OT_ndof",
    "IMAGE_OT_pan",
    "IMAGE_OT_zoom",
)

_INTERNAL_MUTATION = False
_IGNORE_NEXT_CONFIG_FLUSH = False
_NEEDS_RENDER = False
_PENDING_IMMEDIATE = False
_LAST_DIRTY_TIME = 0.0
_IPR_AREA_PTR = 0
_IPR_RENDER_RUNNING = False
_SAVED_SESSION_SETTINGS = {}
_LAST_SCENE_FINGERPRINT = None

_preview = None


def _icon():
    """icon_id of icons/icon.png; returns 0 when unavailable (e.g. --background)."""
    global _preview
    if _preview is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        try:
            _preview = bpy.utils.previews.new()
            _preview.load("main", path, 'IMAGE')
        except Exception:
            if _preview is not None:
                try:
                    bpy.utils.previews.remove(_preview)
                except Exception:
                    pass
            _preview = None
            return 0
    return _preview["main"].icon_id


def _op(layout, idname, text="", fallback_icon='NONE', **kwargs):
    """Operator button using the add-on icon, falling back to a built-in icon."""
    icon_id = _icon()
    if icon_id:
        return layout.operator(idname, text=text, icon_value=icon_id, **kwargs)
    return layout.operator(idname, text=text, icon=fallback_icon, **kwargs)


def _label(layout, text, fallback_icon='NONE'):
    """Label using the add-on icon, falling back to a built-in icon."""
    icon_id = _icon()
    if icon_id:
        return layout.label(text=text, icon_value=icon_id)
    return layout.label(text=text, icon=fallback_icon)


def _get_wm_ipr():
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None and bpy.data.window_managers:
        wm = bpy.data.window_managers[0]
    return getattr(wm, "cycles_ipr", None) if wm else None


def _get_or_create_display_image(width=1920, height=1080):
    """
    Mantiene SEMPRE la stessa Image 'GENERATED' Float32 in memoria GPU:
    non usando mai source='FILE' né reload(), Blender/Vulkan non libera mai
    la GPUTexture a NULL e non può mai disegnare un frame nero intermedio!
    """
    global _INTERNAL_MUTATION
    img = bpy.data.images.get(_DISPLAY_IMAGE_NAME)
    if img is not None and img.source == 'GENERATED':
        return img

    _INTERNAL_MUTATION = True
    try:
        if img is not None:
            bpy.data.images.remove(img)
        img = bpy.data.images.new(
            _DISPLAY_IMAGE_NAME,
            width=max(1, width),
            height=max(1, height),
            alpha=True,
            float_buffer=True,
        )
        img.use_view_as_render = True
        img.alpha_mode = 'PREMUL'
        img.use_fake_user = False
        return img
    finally:
        _INTERNAL_MUTATION = False


def _swap_render_result_to_display_buffer(scene):
    """
    Aggiorna i pixel Float32 di 'Cycles_IPR_Display' direttamente in-place tramite numpy
    (`foreach_set` + `update()`), senza toccare alcuna proprietà di `scene`!
    """
    global _INTERNAL_MUTATION
    rr = bpy.data.images.get("Render Result")
    if rr is None or scene is None:
        return

    _INTERNAL_MUTATION = True
    tmp_im = None
    try:
        rr.save_render(_TEMP_EXR_PATH, scene=scene)
        tmp_im = bpy.data.images.load(_TEMP_EXR_PATH, check_existing=False)
        w, h = tmp_im.size[0], tmp_im.size[1]
        if w > 0 and h > 0:
            disp = _get_or_create_display_image(w, h)
            if disp.size[0] != w or disp.size[1] != h:
                disp.scale(w, h)
            buf = np.empty(w * h * 4, dtype=np.float32)
            tmp_im.pixels.foreach_get(buf)
            disp.pixels.foreach_set(buf)
            disp.use_view_as_render = True
            disp.alpha_mode = 'PREMUL'
            disp.update()
    except Exception:
        pass
    finally:
        if tmp_im is not None:
            try:
                bpy.data.images.remove(tmp_im)
            except Exception:
                pass
        _INTERNAL_MUTATION = False


def _cleanup_display_buffer():
    global _INTERNAL_MUTATION
    _INTERNAL_MUTATION = True
    try:
        disp = bpy.data.images.get(_DISPLAY_IMAGE_NAME)
        if disp is not None:
            bpy.data.images.remove(disp)
    except Exception:
        pass
    finally:
        _INTERNAL_MUTATION = False

    if os.path.exists(_TEMP_EXR_PATH):
        try:
            os.remove(_TEMP_EXR_PATH)
        except OSError:
            pass


def _find_ipr_area_and_space():
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None and bpy.data.window_managers:
        wm = bpy.data.window_managers[0]
    if wm is None:
        return None, None, None, None

    if _IPR_AREA_PTR:
        for win in wm.windows:
            scr = win.screen
            if not scr:
                continue
            for area in scr.areas:
                if area.as_pointer() == _IPR_AREA_PTR and area.type == 'IMAGE_EDITOR':
                    return win, scr, area, area.spaces.active

    disp = bpy.data.images.get(_DISPLAY_IMAGE_NAME)
    rr = bpy.data.images.get("Render Result")
    for win in wm.windows:
        scr = win.screen
        if not scr:
            continue
        for area in scr.areas:
            if area.type == 'IMAGE_EDITOR':
                space = area.spaces.active
                if (
                    (disp is not None and space.image == disp)
                    or (rr is not None and space.image == rr)
                    or (disp is None and space.image is None)
                ):
                    return win, scr, area, space

    return None, None, None, None


def _bind_display_buffer_to_ipr():
    _win, _scr, area, space = _find_ipr_area_and_space()
    if space is None:
        return
    disp = bpy.data.images.get(_DISPLAY_IMAGE_NAME)
    if disp is not None and space.image != disp:
        space.image = disp
    if space.mode != 'VIEW':
        space.mode = 'VIEW'
    if area is not None:
        area.tag_redraw()


def _tag_redraw_ipr_only():
    _win, _scr, area, _space = _find_ipr_area_and_space()
    if area is not None:
        area.tag_redraw()


def _scene_fingerprint(scene):
    vis_objs = tuple((o.name, o.hide_get(), o.hide_render) for o in scene.objects)
    vis_cols = tuple(
        (c.name, c.hide_viewport, c.hide_render) for c in bpy.data.collections
    )
    vl_cols = []
    for vl in scene.view_layers:
        stack = [vl.layer_collection]
        while stack:
            lc = stack.pop()
            vl_cols.append((lc.name, lc.exclude, lc.holdout, lc.indirect_only, lc.hide_viewport))
            stack.extend(lc.children)

    cam_name = scene.camera.name if scene.camera else ""
    world_name = scene.world.name if scene.world else ""
    return (
        vis_objs,
        vis_cols,
        tuple(vl_cols),
        cam_name,
        world_name,
        scene.frame_current,
        scene.render.resolution_x,
        scene.render.resolution_y,
        scene.render.film_transparent,
    )


def _has_active_modal_operator():
    wm = getattr(bpy.context, "window_manager", None)
    if not wm:
        return False
    for win in wm.windows:
        if hasattr(win, "modal_operators"):
            for op in win.modal_operators:
                op_id = getattr(op, "bl_idname", "") or ""
                if op_id.startswith(_INTERACTIVE_MODAL_PREFIXES):
                    return True
    return False


# ---------------------------------------------------------------------------
# Configurazione Sessione IPR Unificata (ZERO mutazioni scena ad ogni frame!)
# Applicare le impostazioni UNA SOLA VOLTA all'avvio dell'IPR e ripristinarle
# alla chiusura mantiene Persistent Data caldo al 100% ed elimina i rebuild/flash
# della 3D Viewport su Vulkan!
# ---------------------------------------------------------------------------
def _get_cycles_prefs():
    prefs = getattr(bpy.context, "preferences", None)
    if prefs is None:
        return None
    addon = prefs.addons.get("cycles")
    return addon.preferences if addon is not None else None


def _apply_ipr_session_config(scene, ipr):
    """
    Salva lo stato originale della scena (solo al primo ingresso in IPR) e applica
    le impostazioni GPU/Turbo/EXR stabili per tutta la durata della sessione IPR.
    """
    global _INTERNAL_MUTATION, _LAST_SCENE_FINGERPRINT, _IGNORE_NEXT_CONFIG_FLUSH
    if scene is None or ipr is None:
        return

    prefs = bpy.context.preferences
    cprefs = _get_cycles_prefs()
    cycles = getattr(scene, "cycles", None)
    img_settings = scene.render.image_settings

    _INTERNAL_MUTATION = True
    try:
        # 1. Snapshot iniziale (una sola volta per sessione IPR)
        if not _SAVED_SESSION_SETTINGS.get("initialized"):
            _SAVED_SESSION_SETTINGS["initialized"] = True
            _SAVED_SESSION_SETTINGS["render_display_type"] = prefs.view.render_display_type
            _SAVED_SESSION_SETTINGS["render"] = {
                "engine": scene.render.engine,
                "resolution_percentage": scene.render.resolution_percentage,
                "use_lock_interface": scene.render.use_lock_interface,
                "use_persistent_data": scene.render.use_persistent_data,
                "use_compositing": scene.render.use_compositing,
                "use_sequencer": scene.render.use_sequencer,
            }
            _SAVED_SESSION_SETTINGS["image_settings"] = {
                "file_format": img_settings.file_format,
                "color_mode": img_settings.color_mode,
                "color_depth": img_settings.color_depth,
                "exr_codec": getattr(img_settings, "exr_codec", 'ZIP'),
            }
            if cycles is not None:
                cyc_snap = {}
                for attr in (
                    "device",
                    "samples",
                    "use_auto_tile",
                    "use_denoising",
                    "denoiser",
                    "denoising_use_gpu",
                    "denoising_prefilter",
                    "denoising_quality",
                    "use_adaptive_sampling",
                    "adaptive_threshold",
                    "adaptive_min_samples",
                    "max_bounces",
                    "dicing_rate",
                ):
                    if hasattr(cycles, attr):
                        cyc_snap[attr] = getattr(cycles, attr)
                _SAVED_SESSION_SETTINGS["cycles"] = cyc_snap

            if cprefs is not None:
                _SAVED_SESSION_SETTINGS["compute_device_type"] = cprefs.compute_device_type
                dev_map = {}
                for dt in ('CUDA', 'OPTIX'):
                    try:
                        devs = cprefs.get_devices_for_type(dt)
                        dev_map[dt] = [(d.name, d.type, bool(d.use)) for d in devs]
                    except Exception:
                        pass
                _SAVED_SESSION_SETTINGS["device_states"] = dev_map

        # 2. Configura GPU dedicata pura (CPU = OFF)
        has_gpu = False
        if cprefs is not None:
            try:
                cprefs.compute_device_type = ipr.gpu_backend
                devs = cprefs.get_devices_for_type(ipr.gpu_backend)
                if any(d.type != 'CPU' for d in devs):
                    has_gpu = True
                    for d in devs:
                        d.use = (d.type != 'CPU')
            except Exception:
                has_gpu = False

        # 3. Configura Render & Output EXR16 per scambio veloce senza mutazioni per-frame
        prefs.view.render_display_type = 'NONE'
        scene.render.engine = 'CYCLES'
        scene.render.use_lock_interface = False
        scene.render.use_persistent_data = True
        scene.render.resolution_percentage = ipr.resolution_scale
        scene.render.use_sequencer = False
        orig_comp = _SAVED_SESSION_SETTINGS["render"]["use_compositing"]
        scene.render.use_compositing = orig_comp if ipr.use_compositor else False

        img_settings.file_format = 'OPEN_EXR'
        img_settings.color_mode = 'RGBA'
        img_settings.color_depth = '16'
        if hasattr(img_settings, "exr_codec"):
            img_settings.exr_codec = 'NONE'

        # 4. Configura Cycles IPR + GPU Fast Denoise + Turbo
        if cycles is not None:
            orig_cyc = _SAVED_SESSION_SETTINGS.get("cycles", {})
            if has_gpu:
                cycles.device = 'GPU'
            cycles.samples = ipr.ipr_samples
            cycles.use_auto_tile = False
            cycles.use_denoising = ipr.use_denoiser

            if ipr.use_denoiser:
                try:
                    cycles.denoiser = ipr.denoiser_type
                except Exception:
                    pass
                if hasattr(cycles, "denoising_use_gpu"):
                    cycles.denoising_use_gpu = True
                if hasattr(cycles, "denoising_prefilter"):
                    cycles.denoising_prefilter = 'FAST'
                if hasattr(cycles, "denoising_quality"):
                    cycles.denoising_quality = 'FAST'

            if ipr.turbo_mode:
                if hasattr(cycles, "use_adaptive_sampling"):
                    cycles.use_adaptive_sampling = True
                if hasattr(cycles, "adaptive_threshold"):
                    cycles.adaptive_threshold = max(
                        orig_cyc.get("adaptive_threshold", 0.01), 0.05
                    )
                if hasattr(cycles, "adaptive_min_samples"):
                    cycles.adaptive_min_samples = min(ipr.ipr_samples, 4)
                if hasattr(cycles, "max_bounces"):
                    cycles.max_bounces = min(
                        orig_cyc.get("max_bounces", 12), ipr.turbo_max_bounces
                    )
                if hasattr(cycles, "dicing_rate"):
                    cycles.dicing_rate = max(orig_cyc.get("dicing_rate", 1.0), 4.0)
            else:
                for k in (
                    "use_adaptive_sampling",
                    "adaptive_threshold",
                    "adaptive_min_samples",
                    "max_bounces",
                    "dicing_rate",
                ):
                    if k in orig_cyc and hasattr(cycles, k):
                        setattr(cycles, k, orig_cyc[k])

        # Flush immediato del depsgraph sotto _INTERNAL_MUTATION = True così non restano update latenti!
        try:
            bpy.context.evaluated_depsgraph_get()
        except Exception:
            pass
        _LAST_SCENE_FINGERPRINT = _scene_fingerprint(scene)
        _IGNORE_NEXT_CONFIG_FLUSH = True
    finally:
        _INTERNAL_MUTATION = False


def _restore_ipr_session_config(scene=None):
    """Ripristina integralmente tutte le impostazioni originali alla chiusura dell'IPR."""
    global _INTERNAL_MUTATION, _IPR_RENDER_RUNNING
    _IPR_RENDER_RUNNING = False
    if not _SAVED_SESSION_SETTINGS.get("initialized"):
        _SAVED_SESSION_SETTINGS.clear()
        return

    if scene is None:
        scene = getattr(bpy.context, "scene", None)
        if scene is None and bpy.data.scenes:
            scene = bpy.data.scenes[0]

    prefs = getattr(bpy.context, "preferences", None)
    cprefs = _get_cycles_prefs()

    _INTERNAL_MUTATION = True
    try:
        if prefs is not None and "render_display_type" in _SAVED_SESSION_SETTINGS:
            prefs.view.render_display_type = _SAVED_SESSION_SETTINGS["render_display_type"]

        if cprefs is not None:
            dev_map = _SAVED_SESSION_SETTINGS.get("device_states", {})
            for dt, saved_list in dev_map.items():
                try:
                    cprefs.compute_device_type = dt
                    devs = cprefs.get_devices_for_type(dt)
                    lookup = {(name, dtype): use_val for name, dtype, use_val in saved_list}
                    for d in devs:
                        key = (d.name, d.type)
                        if key in lookup:
                            d.use = lookup[key]
                except Exception:
                    pass
            if "compute_device_type" in _SAVED_SESSION_SETTINGS:
                try:
                    cprefs.compute_device_type = _SAVED_SESSION_SETTINGS["compute_device_type"]
                except Exception:
                    pass

        if scene is not None:
            for k, v in _SAVED_SESSION_SETTINGS.get("render", {}).items():
                if hasattr(scene.render, k):
                    setattr(scene.render, k, v)

            img_settings = scene.render.image_settings
            for k, v in _SAVED_SESSION_SETTINGS.get("image_settings", {}).items():
                if hasattr(img_settings, k):
                    try:
                        setattr(img_settings, k, v)
                    except Exception:
                        pass

            cycles = getattr(scene, "cycles", None)
            if cycles is not None:
                for k, v in _SAVED_SESSION_SETTINGS.get("cycles", {}).items():
                    if hasattr(cycles, k):
                        try:
                            setattr(cycles, k, v)
                        except Exception:
                            pass
    finally:
        _INTERNAL_MUTATION = False
        _SAVED_SESSION_SETTINGS.clear()


def _cancel_running_render_if_any():
    if not hasattr(bpy.app, "is_job_running") or not bpy.app.is_job_running('RENDER'):
        return False
    win, scr, area, _space = _find_ipr_area_and_space()
    if win and scr and area:
        win_region = next((r for r in area.regions if r.type == 'WINDOW'), None)
        try:
            override_kwargs = {"window": win, "screen": scr, "area": area}
            if win_region:
                override_kwargs["region"] = win_region
            with bpy.context.temp_override(**override_kwargs):
                bpy.ops.render.view_cancel()
            if area.type != 'IMAGE_EDITOR':
                area.type = 'IMAGE_EDITOR'
            return True
        except Exception:
            pass
    return False


def _ensure_scene_camera(context, v3d_area=None):
    global _INTERNAL_MUTATION
    scene = context.scene
    if scene.camera is not None:
        return scene.camera

    for obj in scene.objects:
        if obj.type == 'CAMERA':
            _INTERNAL_MUTATION = True
            try:
                scene.camera = obj
            finally:
                _INTERNAL_MUTATION = False
            return obj

    cam_data = bpy.data.cameras.new(name="IPR_Camera")
    cam_obj = bpy.data.objects.new(name="IPR_Camera", object_data=cam_data)
    _INTERNAL_MUTATION = True
    try:
        scene.collection.objects.link(cam_obj)
        if v3d_area is not None and v3d_area.type == 'VIEW_3D':
            rv3d = v3d_area.spaces.active.region_3d
            if rv3d is not None:
                cam_obj.matrix_world = rv3d.view_matrix.inverted()
        scene.camera = cam_obj
    finally:
        _INTERNAL_MUTATION = False
    return cam_obj


def request_ipr_refresh(immediate=False):
    global _NEEDS_RENDER, _PENDING_IMMEDIATE, _LAST_DIRTY_TIME
    _NEEDS_RENDER = True
    _LAST_DIRTY_TIME = time.monotonic()
    if immediate:
        _PENDING_IMMEDIATE = True
    ipr = _get_wm_ipr()
    if ipr is not None:
        ipr.status_text = "Refresh queued..."
    _tag_redraw_ipr_only()


def _start_ipr_render_pass():
    """
    Avvia il render Cycles GPU senza toccare alcuna proprietà di `scene`!
    Zero invalidazioni del Depsgraph, zero rebuild Vulkan, Persistent Data 100% caldo.
    """
    global _NEEDS_RENDER, _PENDING_IMMEDIATE, _IPR_RENDER_RUNNING, _LAST_SCENE_FINGERPRINT
    ipr = _get_wm_ipr()
    if ipr is None or not ipr.is_active:
        return

    win, scr, area, _space = _find_ipr_area_and_space()
    if not bpy.app.background and (win is None or scr is None or area is None):
        return

    scene = win.scene if win is not None else getattr(bpy.context, "scene", None)
    if scene is None or scene.camera is None:
        ipr.status_text = "No active camera"
        _NEEDS_RENDER = False
        _PENDING_IMMEDIATE = False
        return

    _NEEDS_RENDER = False
    _PENDING_IMMEDIATE = False
    _IPR_RENDER_RUNNING = True

    eff_x = max(1, int(scene.render.resolution_x * ipr.resolution_scale / 100.0))
    eff_y = max(1, int(scene.render.resolution_y * ipr.resolution_scale / 100.0))
    _get_or_create_display_image(eff_x, eff_y)
    ipr.status_text = f"Rendering {ipr.gpu_backend} ({eff_x}x{eff_y})..."

    try:
        if bpy.app.background:
            bpy.ops.render.render()
            _swap_render_result_to_display_buffer(scene)
            _bind_display_buffer_to_ipr()
            _IPR_RENDER_RUNNING = False
            ipr.status_text = f"Ready {ipr.gpu_backend} ({eff_x}x{eff_y})"
        else:
            _bind_display_buffer_to_ipr()
            win_region = next((r for r in area.regions if r.type == 'WINDOW'), None)
            override = {"window": win, "screen": scr, "area": area, "scene": scene}
            if win_region is not None:
                override["region"] = win_region
            with bpy.context.temp_override(**override):
                res = bpy.ops.render.render('INVOKE_DEFAULT')
            if 'RUNNING_MODAL' not in res and 'FINISHED' not in res:
                _IPR_RENDER_RUNNING = False
                ipr.status_text = "Render not started"
    except Exception as exc:
        _IPR_RENDER_RUNNING = False
        ipr.status_text = f"Error: {exc}"

    _LAST_SCENE_FINGERPRINT = _scene_fingerprint(scene)
    _tag_redraw_ipr_only()


# ---------------------------------------------------------------------------
# Handlers & Timer di coordinamento IPR
# ---------------------------------------------------------------------------
@persistent
def _on_depsgraph_update(scene, depsgraph):
    global _NEEDS_RENDER, _LAST_DIRTY_TIME, _LAST_SCENE_FINGERPRINT, _IGNORE_NEXT_CONFIG_FLUSH
    if _INTERNAL_MUTATION or (bpy.app.background and _IPR_RENDER_RUNNING):
        return
    if _IGNORE_NEXT_CONFIG_FLUSH:
        _IGNORE_NEXT_CONFIG_FLUSH = False
        _LAST_SCENE_FINGERPRINT = _scene_fingerprint(scene)
        return

    ipr = _get_wm_ipr()
    if ipr is None or not ipr.is_active:
        return

    visual_change = False
    for upd in depsgraph.updates:
        uid = upd.id
        if isinstance(uid, bpy.types.Scene):
            continue
        if isinstance(uid, bpy.types.Image) and (
            uid.name in {_DISPLAY_IMAGE_NAME, "Render Result"}
            or uid.name.startswith("cycles_ipr_buf_")
        ):
            continue
        if upd.is_updated_transform or upd.is_updated_geometry or upd.is_updated_shading:
            visual_change = True
            break
        if isinstance(
            uid,
            (
                bpy.types.Material,
                bpy.types.NodeTree,
                bpy.types.Light,
                bpy.types.Camera,
                bpy.types.World,
            ),
        ):
            visual_change = True
            break

    fp = _scene_fingerprint(scene)
    if not visual_change:
        if _LAST_SCENE_FINGERPRINT is not None and fp != _LAST_SCENE_FINGERPRINT:
            visual_change = True
    _LAST_SCENE_FINGERPRINT = fp

    if not visual_change:
        return

    if ipr.is_locked:
        ipr.status_text = "Locked (changes pending)"
        _tag_redraw_ipr_only()
        return

    if ipr.auto_refresh:
        _NEEDS_RENDER = True
        _LAST_DIRTY_TIME = time.monotonic()
        ipr.status_text = "Change detected..."


@persistent
def _on_render_init(_scene):
    pass


@persistent
def _on_render_complete(scene):
    global _IPR_RENDER_RUNNING
    if not _IPR_RENDER_RUNNING:
        return
    _IPR_RENDER_RUNNING = False

    ipr = _get_wm_ipr()
    scale = ipr.resolution_scale if ipr else 100
    backend = ipr.gpu_backend if ipr else "GPU"
    eff_x = max(1, int(scene.render.resolution_x * scale / 100.0))
    eff_y = max(1, int(scene.render.resolution_y * scale / 100.0))

    _swap_render_result_to_display_buffer(scene)
    _bind_display_buffer_to_ipr()

    if ipr is not None:
        if _NEEDS_RENDER and not ipr.is_locked:
            ipr.status_text = "Refresh queued..."
        else:
            ipr.status_text = f"Ready {backend} ({eff_x}x{eff_y})"
    _tag_redraw_ipr_only()


@persistent
def _on_render_cancel(_scene):
    global _IPR_RENDER_RUNNING
    if not _IPR_RENDER_RUNNING:
        return
    _IPR_RENDER_RUNNING = False
    ipr = _get_wm_ipr()
    if ipr is not None and not _NEEDS_RENDER:
        ipr.status_text = "Paused / Cancelled"
    _tag_redraw_ipr_only()


def _ipr_timer_callback():
    global _IPR_AREA_PTR, _NEEDS_RENDER, _PENDING_IMMEDIATE, _LAST_DIRTY_TIME, _LAST_SCENE_FINGERPRINT
    try:
        ipr = _get_wm_ipr()
        if ipr is None or not ipr.is_active:
            return None

        win, _scr, area, _space = _find_ipr_area_and_space()
        if area is None:
            ipr.is_active = False
            _IPR_AREA_PTR = 0
            _NEEDS_RENDER = False
            _PENDING_IMMEDIATE = False
            _restore_ipr_session_config(getattr(bpy.context, "scene", None))
            _cleanup_display_buffer()
            return None

        _bind_display_buffer_to_ipr()

        if not _PENDING_IMMEDIATE and _has_active_modal_operator():
            if _NEEDS_RENDER:
                _LAST_DIRTY_TIME = time.monotonic()
            return 0.06

        scene = win.scene if win is not None else getattr(bpy.context, "scene", None)
        if scene is not None and not _INTERNAL_MUTATION and not _IPR_RENDER_RUNNING:
            fp = _scene_fingerprint(scene)
            if _LAST_SCENE_FINGERPRINT is not None and fp != _LAST_SCENE_FINGERPRINT:
                _LAST_SCENE_FINGERPRINT = fp
                if ipr.is_locked:
                    ipr.status_text = "Locked (changes pending)"
                    _tag_redraw_ipr_only()
                elif ipr.auto_refresh:
                    _NEEDS_RENDER = True
                    _LAST_DIRTY_TIME = time.monotonic()
                    ipr.status_text = "Change detected..."
            elif _LAST_SCENE_FINGERPRINT is None:
                _LAST_SCENE_FINGERPRINT = fp

        if not _NEEDS_RENDER:
            return 0.08

        if ipr.is_locked and not _PENDING_IMMEDIATE:
            return 0.15

        now = time.monotonic()
        elapsed = now - _LAST_DIRTY_TIME
        if not _PENDING_IMMEDIATE and elapsed < ipr.debounce_sec:
            return 0.05

        if hasattr(bpy.app, "is_job_running") and bpy.app.is_job_running('RENDER'):
            _cancel_running_render_if_any()
            return 0.05

        _start_ipr_render_pass()
        return 0.08
    except Exception:
        return 0.15


def _ensure_timer_running():
    if not bpy.app.timers.is_registered(_ipr_timer_callback):
        bpy.app.timers.register(_ipr_timer_callback, first_interval=0.04)


# ---------------------------------------------------------------------------
# PropertyGroup
# ---------------------------------------------------------------------------
def _get_view_scale_pct(self):
    _win, _scr, _area, space = _find_ipr_area_and_space()
    if space is not None:
        return float(space.zoom_percentage)
    return 100.0


def _set_view_scale_pct(self, value):
    _win, _scr, area, space = _find_ipr_area_and_space()
    if space is not None:
        space.zoom_percentage = max(1.0, float(value))
        if area is not None:
            area.tag_redraw()


def _on_ipr_config_update(self, context):
    if _INTERNAL_MUTATION or not self.is_active:
        return
    scene = getattr(context, "scene", None)
    if scene is not None:
        _apply_ipr_session_config(scene, self)
    if not self.is_locked and self.auto_refresh:
        request_ipr_refresh(immediate=False)


def _on_lock_update(self, _context):
    if not self.is_active:
        return
    if self.is_locked:
        _cancel_running_render_if_any()
        self.status_text = "Locked (free 2D zoom)"
    else:
        self.status_text = "Unlocked"
        if _NEEDS_RENDER and self.auto_refresh:
            request_ipr_refresh(immediate=True)
    _tag_redraw_ipr_only()


class CYCLES_IPR_PG_settings(PropertyGroup):
    is_active: BoolProperty(
        name="IPR Active",
        description="Cycles Fixed-Res IPR session is running",
        default=False,
    )
    is_locked: BoolProperty(
        name="Lock Buffer",
        description="Freeze the current buffer: scene changes no longer trigger a re-render (zoom stays free)",
        default=False,
        update=_on_lock_update,
    )
    auto_refresh: BoolProperty(
        name="Auto-Refresh",
        description="Re-render automatically when objects, lights, camera, holdouts or materials change",
        default=True,
    )
    debounce_sec: FloatProperty(
        name="Debounce",
        description="Delay after releasing the mouse or a slider before the refresh starts",
        default=0.25,
        min=0.05,
        max=3.0,
        step=5,
        precision=2,
        subtype='TIME',
    )
    gpu_backend: EnumProperty(
        name="GPU Backend",
        description="Dedicated GPU backend; the CPU is excluded during IPR to keep the machine responsive",
        items=[
            ('CUDA', "CUDA (GPU Only)", "NVIDIA CUDA on the GPU only, leaving the CPU completely free"),
            ('OPTIX', "OptiX (RT Cores)", "NVIDIA OptiX RT Cores on the GPU only"),
        ],
        default='CUDA',
        update=_on_ipr_config_update,
    )
    denoiser_type: EnumProperty(
        name="GPU Denoiser",
        description="Denoiser executed entirely on the GPU in fast mode",
        items=[
            (
                'OPENIMAGEDENOISE',
                "OIDN GPU (Fast)",
                "OpenImageDenoise accelerated on the GPU; no context switch, fastest with CUDA",
            ),
            (
                'OPTIX',
                "OptiX AI Denoiser",
                "NVIDIA OptiX AI Denoiser on Tensor Cores",
            ),
        ],
        default='OPENIMAGEDENOISE',
        update=_on_ipr_config_update,
    )
    use_denoiser: BoolProperty(
        name="GPU Denoise",
        description="Run the denoiser on the GPU in fast mode at the end of each pass",
        default=True,
        update=_on_ipr_config_update,
    )
    turbo_mode: BoolProperty(
        name="Turbo IPR",
        description=(
            "Optimize adaptive sampling (0.05), dicing (4x) and max bounces for instant feedback "
            "while keeping holdouts, lights and materials faithful"
        ),
        default=True,
        update=_on_ipr_config_update,
    )
    turbo_max_bounces: IntProperty(
        name="Turbo Max Bounces",
        description="Light path bounce limit while Turbo IPR is enabled",
        default=4,
        min=1,
        max=32,
        update=_on_ipr_config_update,
    )
    use_compositor: BoolProperty(
        name="Run Compositor",
        description=(
            "Off by default in IPR: it prevents the Vulkan GPU compositor from flashing the 3D Viewport. "
            "Enable only if Compositor effects are essential in the preview"
        ),
        default=False,
        update=_on_ipr_config_update,
    )
    view_scale_pct: FloatProperty(
        name="View Scale",
        description="2D display scale (1% - 800%) that never triggers a re-render",
        min=1.0,
        soft_min=1.0,
        soft_max=200.0,
        max=800.0,
        step=100,
        precision=0,
        subtype='PERCENTAGE',
        get=_get_view_scale_pct,
        set=_set_view_scale_pct,
    )
    resolution_scale: IntProperty(
        name="Buffer Resolution",
        description="Locked percentage of the camera resolution (100% = full output resolution)",
        default=100,
        min=10,
        soft_min=25,
        soft_max=200,
        max=200,
        subtype='PERCENTAGE',
        update=_on_ipr_config_update,
    )
    ipr_samples: IntProperty(
        name="IPR Samples",
        description="Maximum samples per IPR preview pass (the F12 sample count is saved and restored on exit)",
        default=24,
        min=1,
        soft_max=512,
        max=4096,
        update=_on_ipr_config_update,
    )
    status_text: StringProperty(
        name="Status",
        default="Inactive",
    )


# ---------------------------------------------------------------------------
# Operatori
# ---------------------------------------------------------------------------
class CYCLES_IPR_OT_toggle(Operator):
    bl_idname = "cycles_ipr.toggle"
    bl_label = "Toggle Cycles IPR"
    bl_description = (
        "Open or close the fixed-resolution GPU Cycles IPR preview (split ON/OFF) "
        "in a dedicated Image Editor area"
    )

    def execute(self, context):
        global _IPR_AREA_PTR, _NEEDS_RENDER, _PENDING_IMMEDIATE
        ipr = context.window_manager.cycles_ipr

        if not ipr.is_active:
            win = context.window
            scr = context.screen
            v3d_area = context.area if (context.area and context.area.type == 'VIEW_3D') else None
            if v3d_area is None and scr is not None:
                v3d_area = next((a for a in scr.areas if a.type == 'VIEW_3D'), None)

            if v3d_area is not None and v3d_area.type == 'VIEW_3D':
                v3d_space = v3d_area.spaces.active
                if v3d_space.shading.type in {'RENDERED', 'MATERIAL'}:
                    _SAVED_SESSION_SETTINGS["v3d_shading_type"] = v3d_space.shading.type
                    v3d_space.shading.type = 'SOLID'

            _ensure_scene_camera(context, v3d_area)
            _apply_ipr_session_config(context.scene, ipr)

            eff_x = max(1, int(context.scene.render.resolution_x * ipr.resolution_scale / 100.0))
            eff_y = max(1, int(context.scene.render.resolution_y * ipr.resolution_scale / 100.0))
            disp_img = _get_or_create_display_image(eff_x, eff_y)

            if win is not None and scr is not None and v3d_area is not None and not bpy.app.background:
                before_ptrs = {a.as_pointer() for a in scr.areas}
                v3d_region = next((r for r in v3d_area.regions if r.type == 'WINDOW'), None)
                override = {"window": win, "screen": scr, "area": v3d_area}
                if v3d_region is not None:
                    override["region"] = v3d_region
                with context.temp_override(**override):
                    bpy.ops.screen.area_split(direction='VERTICAL', factor=0.5)

                added = [a for a in scr.areas if a.as_pointer() not in before_ptrs]
                if added:
                    new_ipr_area = added[0]
                    new_ipr_area.type = 'IMAGE_EDITOR'
                    _IPR_AREA_PTR = new_ipr_area.as_pointer()
                    space = new_ipr_area.spaces.active
                    space.mode = 'VIEW'
                    space.show_region_tool_header = False
                    space.show_region_hud = False
                    space.image = disp_img

            ipr.is_active = True
            ipr.is_locked = False

            if bpy.app.background:
                _start_ipr_render_pass()
            else:
                request_ipr_refresh(immediate=True)
                _ensure_timer_running()

            return {'FINISHED'}

        # --- CHIUSURA IPR + RIPRISTINO INTEGRALE IMPOSTAZIONI F12 ---
        ipr.is_active = False
        _NEEDS_RENDER = False
        _PENDING_IMMEDIATE = False

        _cancel_running_render_if_any()
        saved_shading = _SAVED_SESSION_SETTINGS.pop("v3d_shading_type", None)
        _restore_ipr_session_config(context.scene)

        if bpy.app.timers.is_registered(_ipr_timer_callback):
            bpy.app.timers.unregister(_ipr_timer_callback)

        win, scr, ipr_area, _space = _find_ipr_area_and_space()
        if (
            not bpy.app.background
            and win is not None
            and scr is not None
            and ipr_area is not None
            and _IPR_AREA_PTR != 0
            and ipr_area.as_pointer() == _IPR_AREA_PTR
            and len(scr.areas) > 1
        ):
            try:
                with context.temp_override(window=win, screen=scr, area=ipr_area):
                    bpy.ops.screen.area_close()
            except Exception:
                pass

        if saved_shading and context.screen:
            v3d_area = next((a for a in context.screen.areas if a.type == 'VIEW_3D'), None)
            if v3d_area is not None:
                v3d_area.spaces.active.shading.type = saved_shading

        _cleanup_display_buffer()
        _IPR_AREA_PTR = 0
        ipr.status_text = "Inactive"
        return {'FINISHED'}


class CYCLES_IPR_OT_refresh(Operator):
    bl_idname = "cycles_ipr.refresh"
    bl_label = "Refresh IPR Now"
    bl_description = "Force an immediate GPU Cycles IPR re-render (also while the buffer is locked)"

    def execute(self, context):
        ipr = context.window_manager.cycles_ipr
        if not ipr.is_active:
            bpy.ops.cycles_ipr.toggle()
            return {'FINISHED'}

        if bpy.app.background:
            _start_ipr_render_pass()
        else:
            request_ipr_refresh(immediate=True)
            _ensure_timer_running()
        return {'FINISHED'}


class CYCLES_IPR_OT_set_zoom(Operator):
    bl_idname = "cycles_ipr.set_zoom"
    bl_label = "Set IPR Zoom Scale"
    bl_description = "Change the 2D zoom of the IPR buffer without re-rendering"

    fit: BoolProperty(default=False)
    percent: FloatProperty(default=100.0, min=1.0, max=800.0)

    def execute(self, _context):
        win, scr, area, space = _find_ipr_area_and_space()
        if space is None or area is None:
            self.report({'WARNING'}, "No active Cycles IPR panel found.")
            return {'CANCELLED'}

        if self.fit and win is not None and scr is not None and not bpy.app.background:
            win_region = next((r for r in area.regions if r.type == 'WINDOW'), None)
            if win_region is not None:
                with bpy.context.temp_override(window=win, screen=scr, area=area, region=win_region):
                    bpy.ops.image.view_all(fit_view=True)
                area.tag_redraw()
                return {'FINISHED'}

        space.zoom_percentage = max(1.0, float(self.percent))
        area.tag_redraw()
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Interfaccia Utente
# ---------------------------------------------------------------------------
def _draw_view3d_header(self, context):
    ipr = getattr(context.window_manager, "cycles_ipr", None)
    if ipr is None:
        return
    layout = self.layout
    row = layout.row(align=True)
    _op(
        row,
        "cycles_ipr.toggle",
        text="IPR",
        fallback_icon='SHADING_RENDERED',
        depress=ipr.is_active,
    )
    if ipr.is_active:
        row.prop(
            ipr,
            "is_locked",
            text="",
            icon='LOCKED' if ipr.is_locked else 'UNLOCKED',
            toggle=True,
        )
        row.operator("cycles_ipr.refresh", text="", icon='FILE_REFRESH')


def _draw_image_header(self, context):
    ipr = getattr(context.window_manager, "cycles_ipr", None)
    if ipr is None or not ipr.is_active:
        return
    space = context.space_data
    area = context.area
    disp = bpy.data.images.get(_DISPLAY_IMAGE_NAME)
    rr = bpy.data.images.get("Render Result")
    is_our_area = (area is not None and area.as_pointer() == _IPR_AREA_PTR) or (
        space is not None and space.image in {disp, rr} and space.image is not None
    )
    if not is_our_area:
        return

    layout = self.layout
    layout.separator_spacer()

    ctrl = layout.row(align=True)
    ctrl.alert = ipr.is_locked
    ctrl.prop(
        ipr,
        "is_locked",
        text="Locked" if ipr.is_locked else "Live",
        icon='LOCKED' if ipr.is_locked else 'UNLOCKED',
        toggle=True,
    )
    ctrl.alert = False
    ctrl.prop(ipr, "turbo_mode", text="", icon='AUTO', toggle=True)
    ctrl.operator("cycles_ipr.refresh", text="", icon='FILE_REFRESH')

    zoom_row = layout.row(align=True)
    op_fit = zoom_row.operator("cycles_ipr.set_zoom", text="Fit")
    op_fit.fit = True

    for pct in (50, 100, 200):
        op_z = zoom_row.operator("cycles_ipr.set_zoom", text=f"{pct}%")
        op_z.fit = False
        op_z.percent = float(pct)

    sub_slider = zoom_row.row(align=True)
    sub_slider.ui_units_x = 5.5
    sub_slider.prop(ipr, "view_scale_pct", text="Zoom", slider=True)

    cfg = layout.row(align=True)
    cfg.ui_units_x = 4.2
    cfg.prop(ipr, "ipr_samples", text="Samples")
    cfg.prop(ipr, "use_denoiser", text="", icon='SPARKLES', toggle=True)

    close_row = layout.row(align=True)
    close_row.operator("cycles_ipr.toggle", text="", icon='PANEL_CLOSE', depress=True)


class VIEW3D_PT_cycles_fixed_ipr(Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Cycles IPR"
    bl_label = "Cycles Fixed-Res IPR"

    def draw_header(self, context):
        _label(self.layout, "", fallback_icon='SHADING_RENDERED')

    def draw(self, context):
        layout = self.layout
        ipr = context.window_manager.cycles_ipr
        scene = context.scene

        col_top = layout.column(align=True)
        row_main = col_top.row(align=True)
        row_main.scale_y = 1.4
        _op(
            row_main,
            "cycles_ipr.toggle",
            text="Close Cycles IPR" if ipr.is_active else "Start Cycles IPR (Split)",
            fallback_icon='PANEL_CLOSE' if ipr.is_active else 'SHADING_RENDERED',
            depress=ipr.is_active,
        )

        eff_x = max(1, int(scene.render.resolution_x * ipr.resolution_scale / 100.0))
        eff_y = max(1, int(scene.render.resolution_y * ipr.resolution_scale / 100.0))

        box_status = layout.box()
        box_status.label(
            text=f"Status: {ipr.status_text}",
            icon='LOCKED' if ipr.is_locked else ('RENDER_STILL' if ipr.is_active else 'INFO'),
        )
        box_status.label(text=f"In-Place GPU Buffer: {eff_x} x {eff_y} px")

        box_zoom = layout.box()
        box_zoom.enabled = ipr.is_active
        box_zoom.label(text="2D View Scale (No Re-Render):", icon='VIEWZOOM')
        box_zoom.prop(ipr, "view_scale_pct", text="View Scale", slider=True)

        row_presets = box_zoom.row(align=True)
        op_fit = row_presets.operator("cycles_ipr.set_zoom", text="Fit")
        op_fit.fit = True
        for pct in (25, 50, 100, 200):
            op = row_presets.operator("cycles_ipr.set_zoom", text=f"{pct}%")
            op.fit = False
            op.percent = float(pct)

        box_gpu = layout.box()
        box_gpu.label(text="GPU & Responsiveness:", icon='PREFERENCES')
        box_gpu.prop(ipr, "gpu_backend", text="Engine")

        row_den = box_gpu.row(align=True)
        row_den.prop(ipr, "use_denoiser", text="GPU Denoise", toggle=True)
        sub_den = row_den.row(align=True)
        sub_den.enabled = ipr.use_denoiser
        sub_den.prop(ipr, "denoiser_type", text="")

        row_turbo = box_gpu.row(align=True)
        row_turbo.prop(ipr, "turbo_mode", text="Turbo IPR", icon='AUTO', toggle=True)
        sub_tb = row_turbo.row(align=True)
        sub_tb.enabled = ipr.turbo_mode
        sub_tb.prop(ipr, "turbo_max_bounces", text="Bounces")

        box_gpu.prop(ipr, "use_compositor", text="Run Compositor (Vulkan)")

        box_rnd = layout.box()
        box_rnd.label(text="IPR Render Controls:", icon='SCENE')

        row_lock = box_rnd.row(align=True)
        row_lock.prop(
            ipr,
            "is_locked",
            text="Lock Buffer" if ipr.is_locked else "Lock / Pause",
            icon='LOCKED' if ipr.is_locked else 'UNLOCKED',
            toggle=True,
        )
        row_lock.operator("cycles_ipr.refresh", text="Refresh Now", icon='FILE_REFRESH')

        col_auto = box_rnd.column(align=True)
        col_auto.prop(ipr, "auto_refresh", text="Auto-Refresh on Changes")
        sub_deb = col_auto.row(align=True)
        sub_deb.enabled = ipr.auto_refresh
        sub_deb.prop(ipr, "debounce_sec", text="Release Delay")

        col_qual = box_rnd.column(align=True)
        col_qual.prop(ipr, "resolution_scale", text="Camera Resolution", slider=True)
        col_qual.prop(ipr, "ipr_samples", text="IPR Samples")


# ---------------------------------------------------------------------------
# Registrazione Add-on
# ---------------------------------------------------------------------------
CLASSES = (
    CYCLES_IPR_PG_settings,
    CYCLES_IPR_OT_toggle,
    CYCLES_IPR_OT_refresh,
    CYCLES_IPR_OT_set_zoom,
    VIEW3D_PT_cycles_fixed_ipr,
)

_HANDLERS = (
    (bpy.app.handlers.depsgraph_update_post, _on_depsgraph_update),
    (bpy.app.handlers.render_init, _on_render_init),
    (bpy.app.handlers.render_complete, _on_render_complete),
    (bpy.app.handlers.render_cancel, _on_render_cancel),
)


def _resume_after_reload():
    ipr = _get_wm_ipr()
    if ipr is not None and ipr.is_active:
        scene = getattr(bpy.context, "scene", None)
        if scene is not None:
            _apply_ipr_session_config(scene, ipr)
            eff_x = max(1, int(scene.render.resolution_x * ipr.resolution_scale / 100.0))
            eff_y = max(1, int(scene.render.resolution_y * ipr.resolution_scale / 100.0))
            _get_or_create_display_image(eff_x, eff_y)
            _bind_display_buffer_to_ipr()
            request_ipr_refresh(immediate=True)
        _ensure_timer_running()
    return None


def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    for cls in CLASSES:
        bpy.utils.register_class(cls)

    bpy.types.WindowManager.cycles_ipr = PointerProperty(type=CYCLES_IPR_PG_settings)

    VIEW3D_HT = getattr(bpy.types, "VIEW3D_HT_header", None)
    if VIEW3D_HT is not None:
        VIEW3D_HT.append(_draw_view3d_header)

    IMAGE_HT = getattr(bpy.types, "IMAGE_HT_header", None)
    if IMAGE_HT is not None:
        IMAGE_HT.append(_draw_image_header)

    for handler_list, fn in _HANDLERS:
        if fn not in handler_list:
            handler_list.append(fn)

    if not bpy.app.timers.is_registered(_resume_after_reload):
        bpy.app.timers.register(_resume_after_reload, first_interval=0.1)

    _icon()  # load the custom preview outside draw callbacks


def unregister():
    global _preview
    if bpy.app.timers.is_registered(_resume_after_reload):
        bpy.app.timers.unregister(_resume_after_reload)

    if bpy.app.timers.is_registered(_ipr_timer_callback):
        bpy.app.timers.unregister(_ipr_timer_callback)

    _restore_ipr_session_config(getattr(bpy.context, "scene", None))
    _cleanup_display_buffer()

    for handler_list, fn in _HANDLERS:
        while fn in handler_list:
            handler_list.remove(fn)

    IMAGE_HT = getattr(bpy.types, "IMAGE_HT_header", None)
    if IMAGE_HT is not None:
        try:
            IMAGE_HT.remove(_draw_image_header)
        except ValueError:
            pass

    VIEW3D_HT = getattr(bpy.types, "VIEW3D_HT_header", None)
    if VIEW3D_HT is not None:
        try:
            VIEW3D_HT.remove(_draw_view3d_header)
        except ValueError:
            pass

    if hasattr(bpy.types.WindowManager, "cycles_ipr"):
        del bpy.types.WindowManager.cycles_ipr

    if _preview is not None:
        try:
            bpy.utils.previews.remove(_preview)
        except Exception:
            pass
        _preview = None

    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
