# MODO UV Transform for Blender 5.3+
# Step 1: Target UV -> 3D Viewport UV Guide Plate (0..1 XY + UDIM)
# Step 2: Geometry Nodes 3D Mesh Projection, Start from Target, Dual Live View & Bake

bl_info = {
    "name": "MODO UV Transform",
    "author": "Michele Faccoli",
    "version": (0, 2, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Sidebar (N) > MODO > UV Transform | Object Context Menu",
    "description": "Project 3D meshes onto a Target mesh via its UV layout (MODO UV Transform workflow).",
    "category": "Mesh",
}

from collections import deque
from datetime import datetime
import json
import math
import os
import traceback

import bmesh
import blf
import bpy
import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed
from bpy_extras.view3d_utils import location_3d_to_region_2d
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix, Quaternion, Vector
import numpy as np


# ---------------------------------------------------------------------------
# Constants & Module State
# ---------------------------------------------------------------------------

GUIDE_COLLECTION_NAME = "MODO_UV_Guides"
LIVE_COLLECTION_NAME = "MODO_UV_LivePreview"
ROLE_KEY = "modo_uv_role"
ROLE_GUIDE = "GUIDE"
ROLE_LIVE = "LIVE_PREVIEW"
TARGET_KEY = "modo_uv_target"
SOURCE_KEY = "modo_uv_source"
UVMAP_KEY = "modo_uv_map"
UDIM_KEY = "modo_uv_udim_tiles"
STATS_KEY = "modo_uv_stats"

MODIFIER_NAME = "MODO_UV_Transform"
NODE_GROUP_NAME = "MODO_UV_Transform_GN"
GN_VERSION_KEY = "modo_uv_gn_version"
GN_VERSION = 1

ENUM_NONE_ID = "__NONE__"
MAX_DIAGNOSTICS = 50
QUANTIZE_SCALE = 1_000_000

_DIAGNOSTICS: list[dict] = []
_OVERLAY_ERROR: str | None = None
_ENUM_CACHE: dict[str, list[tuple[str, str, str]]] = {}
_DRAW_HANDLERS: list[tuple[object, str]] = []
_SYNC_LOCK = False
_preview = None


def _icon():
    global _preview
    if _preview is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        _preview = bpy.utils.previews.new()
        _preview.load("main", path, 'IMAGE')
    return _preview["main"].icon_id


# ---------------------------------------------------------------------------
# Strict Diagnostics / No-Silent-Fail Subsystem
# ---------------------------------------------------------------------------

class UVTransformError(Exception):
    """Expected validation or geometry error raised with an actionable message."""


def log_diag(level: str, source: str, message: str, print_console: bool = False) -> dict:
    """Append a structured diagnostic entry without spamming stdout."""
    entry = {
        "time": datetime.now().strftime("%H:%M:%S"),
        "level": level,
        "source": source,
        "message": str(message),
    }
    _DIAGNOSTICS.append(entry)
    if len(_DIAGNOSTICS) > MAX_DIAGNOSTICS:
        del _DIAGNOSTICS[: len(_DIAGNOSTICS) - MAX_DIAGNOSTICS]
    return entry


def get_diagnostics() -> list[dict]:
    return list(_DIAGNOSTICS)


def clear_diagnostics() -> None:
    global _OVERLAY_ERROR
    _DIAGNOSTICS.clear()
    _OVERLAY_ERROR = None


def _tag_redraw_view3d(_self=None, _context=None) -> None:
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    for window in wm.windows:
        screen = window.screen
        if screen is None:
            continue
        for area in screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


# ---------------------------------------------------------------------------
# Addon Preferences
# ---------------------------------------------------------------------------

def _update_panel_category(self, _context) -> None:
    new_cat = (self.panel_category or "MODO").strip() or "MODO"
    try:
        if MODO_UVT_PT_main.is_registered:
            bpy.utils.unregister_class(MODO_UVT_PT_main)
        MODO_UVT_PT_main.bl_category = new_cat
        bpy.utils.register_class(MODO_UVT_PT_main)
        log_diag("INFO", "Preferences", f"Sidebar tab updated to '{new_cat}'.", print_console=False)
    except Exception as exc:
        log_diag("ERROR", "Preferences", f"Failed to update Sidebar tab to '{new_cat}': {exc}")


class MODO_UVT_Preferences(bpy.types.AddonPreferences):
    bl_idname = __name__

    panel_category: bpy.props.StringProperty(
        name="Sidebar Tab",
        default="MODO",
        description="Category tab in the 3D Viewport Sidebar (N)",
        update=_update_panel_category,
    )
    overlay_grid_subdivisions: bpy.props.IntProperty(
        name="0..1 Sub-grid Divisions",
        default=10,
        min=1,
        max=20,
        description="Number of divisions drawn inside each UV tile",
        update=_tag_redraw_view3d,
    )
    overlay_border_color: bpy.props.FloatVectorProperty(
        name="Tile Border Color",
        subtype='COLOR',
        size=4,
        default=(0.25, 0.72, 1.0, 0.85),
        min=0.0,
        max=1.0,
        update=_tag_redraw_view3d,
    )

    def draw(self, _context):
        layout = self.layout
        col = layout.column()
        col.prop(self, "panel_category")
        col.prop(self, "overlay_grid_subdivisions")
        col.prop(self, "overlay_border_color")


def get_prefs(context=None):
    ctx = context or bpy.context
    prefs = getattr(ctx, "preferences", None)
    if prefs and __name__ in prefs.addons:
        return prefs.addons[__name__].preferences
    return None


def _get_overlay_subdivisions(context=None) -> int:
    prefs = get_prefs(context)
    return int(prefs.overlay_grid_subdivisions) if prefs is not None else 10


def _get_overlay_border_color(context=None) -> tuple[float, float, float, float]:
    prefs = get_prefs(context)
    if prefs is not None:
        c = prefs.overlay_border_color
        return (float(c[0]), float(c[1]), float(c[2]), float(c[3]))
    return (0.25, 0.72, 1.0, 0.85)


# ---------------------------------------------------------------------------
# Dynamic Enum Callbacks & Property Helpers
# ---------------------------------------------------------------------------

def _poll_target_object(_self, obj) -> bool:
    return (
        obj is not None
        and obj.type == 'MESH'
        and obj.get(ROLE_KEY) not in {ROLE_GUIDE, ROLE_LIVE}
    )


def _enum_uv_maps(self, _context):
    target = getattr(self, "target_object", None)
    items: list[tuple[str, str, str]] = []
    if target is not None and target.type == 'MESH' and target.data is not None:
        uv_layers = target.data.uv_layers
        active_name = uv_layers.active.name if uv_layers.active else ""
        # Put active UV map first if present
        ordered = []
        if active_name:
            ordered.append(uv_layers.active)
        for layer in uv_layers:
            if layer.name != active_name:
                ordered.append(layer)
        for layer in ordered:
            suffix = " (Active)" if layer.name == active_name else ""
            items.append((layer.name, f"{layer.name}{suffix}", f"Use UV map '{layer.name}'"))
    if not items:
        items = [(ENUM_NONE_ID, "<No UV Maps>", "Target mesh has no UV maps")]
    _ENUM_CACHE["uv_map_name"] = items
    return items


def _enum_materials(self, _context):
    target = getattr(self, "target_object", None)
    items: list[tuple[str, str, str]] = []
    if target is not None and target.type == 'MESH':
        for idx, slot in enumerate(target.material_slots):
            mat_name = slot.material.name if slot.material else "<Empty Slot>"
            items.append((str(idx), f"[{idx}] {mat_name}", f"Filter faces assigned to material slot {idx}"))
    if not items:
        items = [(ENUM_NONE_ID, "<No Material Slots>", "Target mesh has no material slots")]
    _ENUM_CACHE["material_index"] = items
    return items


def _enum_vgroups(self, _context):
    target = getattr(self, "target_object", None)
    items: list[tuple[str, str, str]] = []
    if target is not None and target.type == 'MESH':
        for vg in target.vertex_groups:
            items.append((vg.name, vg.name, f"Filter faces inside vertex group '{vg.name}'"))
    if not items:
        items = [(ENUM_NONE_ID, "<No Vertex Groups>", "Target mesh has no vertex groups")]
    _ENUM_CACHE["vgroup_name"] = items
    return items


def _sync_dynamic_enum_defaults(settings) -> None:
    """Keep dynamic EnumProperties pointing to a valid entry after target changes."""
    for prop_name, callback in (
        ("uv_map_name", _enum_uv_maps),
        ("material_index", _enum_materials),
        ("vgroup_name", _enum_vgroups),
    ):
        items = callback(settings, bpy.context)
        valid_ids = [item[0] for item in items]
        raw_idx = settings.get(prop_name, 0)
        if not isinstance(raw_idx, int) or raw_idx < 0 or raw_idx >= len(valid_ids):
            setattr(settings, prop_name, valid_ids[0])
            continue
        current = getattr(settings, prop_name)
        if current not in valid_ids:
            setattr(settings, prop_name, valid_ids[0])


def find_guide_for_target(target_obj) -> bpy.types.Object | None:
    if target_obj is None:
        return None
    for obj in bpy.data.objects:
        if obj.get(ROLE_KEY) == ROLE_GUIDE and obj.get(TARGET_KEY) == target_obj.name:
            return obj
    return None


def find_any_visible_guides(context) -> list[bpy.types.Object]:
    scene = getattr(context, "scene", None)
    if scene is None:
        return []
    guides = []
    for obj in scene.objects:
        if obj.get(ROLE_KEY) == ROLE_GUIDE and not obj.hide_viewport:
            guides.append(obj)
    return guides


def _apply_guide_display_props(guide_obj: bpy.types.Object, settings) -> None:
    guide_obj.hide_render = True
    guide_obj.hide_select = bool(settings.guide_locked)
    guide_obj.show_wire = True
    guide_obj.show_all_edges = True
    guide_obj.location = (0.0, 0.0, float(settings.guide_z_offset))
    guide_obj.rotation_euler = (0.0, 0.0, 0.0)
    guide_obj.scale = (1.0, 1.0, 1.0)
    if settings.guide_display_mode == 'WIRE':
        guide_obj.display_type = 'WIRE'
        guide_obj.color = (0.25, 0.72, 1.0, 0.85)
    else:
        guide_obj.display_type = 'SOLID'
        guide_obj.color = (0.18, 0.58, 0.95, 0.35)


def _on_target_changed(self, _context) -> None:
    _sync_dynamic_enum_defaults(self)
    _tag_redraw_view3d()


def _on_guide_display_changed(self, _context) -> None:
    guide = find_guide_for_target(self.target_object)
    if guide is not None:
        _apply_guide_display_props(guide, self)
    _tag_redraw_view3d()


def _on_guide_lock_changed(self, _context) -> None:
    guide = find_guide_for_target(self.target_object)
    if guide is not None:
        guide.hide_select = bool(self.guide_locked)
    _tag_redraw_view3d()


def _on_guide_z_changed(self, _context) -> None:
    guide = find_guide_for_target(self.target_object)
    if guide is not None:
        guide.location = (0.0, 0.0, float(self.guide_z_offset))
    _tag_redraw_view3d()


# ---------------------------------------------------------------------------
# Scene Settings PropertyGroup
# ---------------------------------------------------------------------------

class MODO_UVT_Settings(bpy.types.PropertyGroup):
    target_object: bpy.props.PointerProperty(
        name="Target Mesh",
        type=bpy.types.Object,
        poll=_poll_target_object,
        update=_on_target_changed,
    )
    uv_map_name: bpy.props.EnumProperty(
        name="UV Map",
        items=_enum_uv_maps,
        description="Target UV map to lay out onto the 0..1 XY guide plane",
    )
    filter_mode: bpy.props.EnumProperty(
        name="Filter",
        items=[
            ('NONE', "All Faces", "Include all polygons of the Target mesh"),
            ('MATERIAL', "Material Slot", "Include only polygons assigned to the chosen material slot"),
            ('VGROUP', "Vertex Group", "Include only polygons whose vertices belong to the chosen vertex group"),
        ],
        default='NONE',
    )
    material_index: bpy.props.EnumProperty(
        name="Material",
        items=_enum_materials,
        description="Material slot used to filter Target polygons",
    )
    vgroup_name: bpy.props.EnumProperty(
        name="Vertex Group",
        items=_enum_vgroups,
        description="Vertex group used to filter Target polygons",
    )
    use_evaluated_mesh: bpy.props.BoolProperty(
        name="Use Evaluated Modifiers",
        default=True,
        description="Extract UVs from the evaluated Target mesh (after Mirror, Subsurf, etc.)",
    )
    guide_display_mode: bpy.props.EnumProperty(
        name="Display",
        items=[
            ('WIRE', "Wireframe", "Display the UV Guide as wireframe only"),
            ('SOLID_WIRE', "Solid + Wire", "Display tinted solid faces with wireframe edges"),
        ],
        default='SOLID_WIRE',
        update=_on_guide_display_changed,
    )
    guide_locked: bpy.props.BoolProperty(
        name="Lock Selection",
        default=True,
        description="Prevent accidental viewport selection of the UV Guide (Snap remains active)",
        update=_on_guide_lock_changed,
    )
    guide_z_offset: bpy.props.FloatProperty(
        name="Guide Z Offset",
        default=-0.0005,
        soft_min=-0.05,
        soft_max=0.05,
        precision=4,
        unit='LENGTH',
        description="Small Z offset so the UV Guide sits slightly below flat Z=0 geometry without z-fighting",
        update=_on_guide_z_changed,
    )
    show_tile_overlay: bpy.props.BoolProperty(
        name="Show 0..1 / UDIM Grid",
        default=False,
        description="Draw optional GPU 0..1 and UDIM tile boundaries + U/V axes in the 3D Viewport",
        update=_tag_redraw_view3d,
    )
    show_diagnostics: bpy.props.BoolProperty(
        name="Diagnostics",
        default=False,
        description="Show detailed UV Transform logs and validation warnings",
    )


# ---------------------------------------------------------------------------
# Core UV Guide Builder
# ---------------------------------------------------------------------------

def _get_or_create_guide_collection(scene: bpy.types.Scene) -> bpy.types.Collection:
    col = bpy.data.collections.get(GUIDE_COLLECTION_NAME)
    if col is None:
        col = bpy.data.collections.new(GUIDE_COLLECTION_NAME)
        scene.collection.children.link(col)
    elif col.name not in scene.collection.children:
        scene.collection.children.link(col)
    return col


def _cleanup_empty_guide_collection(scene: bpy.types.Scene) -> None:
    col = bpy.data.collections.get(GUIDE_COLLECTION_NAME)
    if col is not None and len(col.objects) == 0 and len(col.children) == 0:
        if col.name in scene.collection.children:
            scene.collection.children.unlink(col)
        bpy.data.collections.remove(col)


def _poly_uv_area_2d(pts: list[tuple[float, float]]) -> float:
    """Signed 2D shoelace area for a polygon."""
    n = len(pts)
    if n < 3:
        return 0.0
    acc = 0.0
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        acc += x1 * y2 - x2 * y1
    return 0.5 * acc


def _detect_overlapping_uvs(
    poly_bboxes: list[tuple[float, float, float, float]],
    poly_centroids: list[tuple[float, float]],
    total_abs_area: float,
    tiles: list[tuple[int, int]],
) -> tuple[bool, str]:
    """O(N) heuristic check for stacked or overlapping UV islands."""
    if not poly_bboxes:
        return False, ""

    # 1. Exact/near-exact centroid collisions in 64x64 bins per tile (catches stacked faces like mirror/array UVs)
    grid_res = 64.0
    occupied_cells: dict[tuple[int, int], int] = {}
    collision_count = 0
    for cx, cy in poly_centroids:
        cell = (int(math.floor(cx * grid_res)), int(math.floor(cy * grid_res)))
        prev = occupied_cells.get(cell, 0)
        if prev > 0:
            collision_count += 1
        occupied_cells[cell] = prev + 1

    # 2. Total UV area exceeds total area of occupied UDIM tiles
    tile_capacity = max(len(tiles), 1) * 1.005
    if total_abs_area > tile_capacity:
        return (
            True,
            f"Overlapping UVs likely: total UV area ({total_abs_area:.3f}) exceeds {len(tiles)} tile(s). "
            "Use Material or Vertex Group filter if islands are stacked.",
        )

    # 3. High centroid density collision (>5% faces share the same fine UV cell)
    if len(poly_centroids) >= 2 and (collision_count >= 2 or collision_count / len(poly_centroids) > 0.05):
        return (
            True,
            f"Overlapping UVs suspected ({collision_count} face centroid collisions in UV space). "
            "Use Material or Vertex Group filter to isolate a single UV layer.",
        )

    return False, ""


def _resolve_uv_layer_name(mesh: bpy.types.Mesh, requested_name: str) -> str:
    if len(mesh.uv_layers) == 0:
        raise UVTransformError("Target mesh has no UV maps. Create/unwrap a UV map first.")
    if requested_name and requested_name != ENUM_NONE_ID:
        if requested_name in mesh.uv_layers:
            return requested_name
        raise UVTransformError(
            f"Requested UV map '{requested_name}' does not exist on Target mesh '{mesh.name}'."
        )
    if mesh.uv_layers.active is not None:
        return mesh.uv_layers.active.name
    return mesh.uv_layers[0].name


def _build_filtered_poly_mask(
    target_obj: bpy.types.Object,
    mesh: bpy.types.Mesh,
    settings,
) -> tuple[np.ndarray, str]:
    num_polys = len(mesh.polygons)
    if num_polys == 0:
        raise UVTransformError(f"Target mesh '{target_obj.name}' has 0 polygons.")

    mode = settings.filter_mode
    if mode == 'NONE':
        return np.ones(num_polys, dtype=bool), "All Faces"

    if mode == 'MATERIAL':
        raw_idx = settings.material_index
        if raw_idx == ENUM_NONE_ID or not raw_idx:
            raise UVTransformError(
                f"Material filter is active, but Target '{target_obj.name}' has no material slots."
            )
        try:
            mat_idx = int(raw_idx)
        except ValueError as exc:
            raise UVTransformError(f"Invalid material slot index '{raw_idx}': {exc}") from exc

        if mat_idx < 0 or mat_idx >= len(target_obj.material_slots):
            raise UVTransformError(f"Material slot index {mat_idx} is out of range on '{target_obj.name}'.")

        mat_indices = np.empty(num_polys, dtype=np.int32)
        mesh.polygons.foreach_get("material_index", mat_indices)
        mask = mat_indices == mat_idx
        if not np.any(mask):
            slot = target_obj.material_slots[mat_idx]
            slot_label = slot.material.name if slot.material else f"Slot {mat_idx}"
            raise UVTransformError(
                f"Material filter '{slot_label}' (slot {mat_idx}) matched 0 polygons on '{target_obj.name}'."
            )
        return mask, f"Material[{mat_idx}]"

    if mode == 'VGROUP':
        vg_name = settings.vgroup_name
        if vg_name == ENUM_NONE_ID or not vg_name:
            raise UVTransformError(
                f"Vertex Group filter is active, but Target '{target_obj.name}' has no vertex groups."
            )
        vg = target_obj.vertex_groups.get(vg_name)
        if vg is None:
            raise UVTransformError(f"Vertex Group '{vg_name}' not found on Target '{target_obj.name}'.")
        vg_index = vg.index

        # Note: use_evaluated_mesh may alter vertex topology; mesh.vertices carries vertex groups on both base and evaluated meshes.
        allowed_verts = {
            v.index
            for v in mesh.vertices
            if any(g.group == vg_index and g.weight > 0.0 for g in v.groups)
        }
        if not allowed_verts:
            raise UVTransformError(
                f"Vertex Group '{vg_name}' has 0 vertices with weight > 0 on '{target_obj.name}'."
            )

        mask = np.zeros(num_polys, dtype=bool)
        for p_idx, poly in enumerate(mesh.polygons):
            if all(v_idx in allowed_verts for v_idx in poly.vertices):
                mask[p_idx] = True
        if not np.any(mask):
            raise UVTransformError(
                f"Vertex Group '{vg_name}' matched 0 complete polygons on '{target_obj.name}'."
            )
        return mask, f"VGroup[{vg_name}]"

    raise UVTransformError(f"Unknown filter mode: '{mode}'")


def build_uv_guide_from_target(context: bpy.types.Context, settings) -> tuple[bpy.types.Object, dict]:
    """
    Build or refresh the 0..1 XY UV Guide Plate mesh for `settings.target_object`.
    Raises `UVTransformError` on invalid input or empty result. Never fails silently.
    """
    target = settings.target_object
    if target is None:
        raise UVTransformError("No Target Mesh selected.")
    if target.type != 'MESH':
        raise UVTransformError(f"Target '{target.name}' is type '{target.type}', expected 'MESH'.")
    if target.get(ROLE_KEY) == ROLE_GUIDE:
        raise UVTransformError(f"Object '{target.name}' is a UV Guide Plate and cannot be used as a Target.")

    eval_obj = None
    using_eval = bool(settings.use_evaluated_mesh)
    try:
        if using_eval:
            depsgraph = context.evaluated_depsgraph_get()
            eval_obj = target.evaluated_get(depsgraph)
            mesh = eval_obj.to_mesh()
            if mesh is None:
                raise UVTransformError(f"Failed to evaluate mesh datablock for '{target.name}'.")
        else:
            mesh = target.data
            if mesh is None:
                raise UVTransformError(f"Target '{target.name}' has no mesh datablock.")

        uv_name = _resolve_uv_layer_name(mesh, settings.uv_map_name)
        uv_layer = mesh.uv_layers[uv_name]
        num_loops = len(mesh.loops)
        if num_loops == 0:
            raise UVTransformError(f"Target mesh '{target.name}' has 0 mesh loops.")

        poly_mask, filter_label = _build_filtered_poly_mask(target, mesh, settings)

        uv_flat = np.empty(num_loops * 2, dtype=np.float32)
        uv_layer.uv.foreach_get("vector", uv_flat)
        uvs = uv_flat.reshape((-1, 2))

        loop_verts = np.empty(num_loops, dtype=np.int32)
        mesh.loops.foreach_get("vertex_index", loop_verts)

        vert_map: dict[tuple[int, int, int], int] = {}
        new_verts: list[tuple[float, float, float]] = []
        new_faces: list[list[int]] = []

        skipped_nan = 0
        skipped_degenerate = 0
        zero_area_count = 0
        total_abs_area = 0.0
        tile_set: set[tuple[int, int]] = set()
        poly_bboxes: list[tuple[float, float, float, float]] = []
        poly_centroids: list[tuple[float, float]] = []

        for p_idx, poly in enumerate(mesh.polygons):
            if not poly_mask[p_idx]:
                continue

            l_start = poly.loop_start
            l_total = poly.loop_total
            if l_total < 3:
                skipped_degenerate += 1
                continue

            poly_uv_slice = uvs[l_start : l_start + l_total]
            if not np.all(np.isfinite(poly_uv_slice)):
                skipped_nan += 1
                continue

            face_verts: list[int] = []
            pts_2d: list[tuple[float, float]] = []
            sum_u = 0.0
            sum_v = 0.0
            min_u = math.inf
            max_u = -math.inf
            min_v = math.inf
            max_v = -math.inf

            for offset in range(l_total):
                loop_idx = l_start + offset
                orig_v = int(loop_verts[loop_idx])
                u = float(poly_uv_slice[offset, 0])
                v = float(poly_uv_slice[offset, 1])

                key = (orig_v, int(round(u * QUANTIZE_SCALE)), int(round(v * QUANTIZE_SCALE)))
                new_v = vert_map.get(key)
                if new_v is None:
                    new_v = len(new_verts)
                    vert_map[key] = new_v
                    new_verts.append((u, v, 0.0))
                face_verts.append(new_v)
                pts_2d.append((u, v))

                sum_u += u
                sum_v += v
                if u < min_u:
                    min_u = u
                if u > max_u:
                    max_u = u
                if v < min_v:
                    min_v = v
                if v > max_v:
                    max_v = v

            # Reject collapsed / self-referencing faces in UV space
            if len(set(face_verts)) != len(face_verts):
                skipped_degenerate += 1
                continue

            area = _poly_uv_area_2d(pts_2d)
            abs_area = abs(area)
            if abs_area < 1e-10:
                zero_area_count += 1
            total_abs_area += abs_area

            cx = sum_u / l_total
            cy = sum_v / l_total
            tile_x = int(math.floor(cx))
            tile_y = int(math.floor(cy))
            tile_set.add((tile_x, tile_y))
            poly_bboxes.append((min_u, min_v, max_u, max_v))
            poly_centroids.append((cx, cy))
            new_faces.append(face_verts)

    finally:
        if eval_obj is not None:
            eval_obj.to_mesh_clear()

    if not new_faces:
        raise UVTransformError(
            f"0 valid UV polygons extracted from '{target.name}' "
            f"(skipped_nan={skipped_nan}, skipped_degenerate={skipped_degenerate})."
        )

    # Sort tiles and compute UDIM codes (1001 + tile_x + 10 * tile_y for positive grid, plus coords)
    sorted_tiles = sorted(tile_set, key=lambda t: (t[1], t[0]))
    udim_codes = [1001 + tx + 10 * ty for tx, ty in sorted_tiles]

    overlap_warning, overlap_msg = _detect_overlapping_uvs(
        poly_bboxes, poly_centroids, total_abs_area, sorted_tiles
    )

    # Create Mesh datablock, validate, mark boundary seams, add matching UVMap, count islands
    guide_mesh_name = f"UVGuide_{target.name}_Mesh"
    new_mesh = bpy.data.meshes.new(guide_mesh_name)
    new_mesh.from_pydata(new_verts, [], new_faces)
    had_invalid = new_mesh.validate(verbose=False)
    if had_invalid:
        log_diag(
            "WARNING",
            "MeshValidate",
            f"Blender mesh.validate() corrected invalid geometry elements on UV Guide for '{target.name}'.",
        )

    # BMesh pass: mark island boundary seams, write UVMap, and compute exact island count
    bm = bmesh.new()
    try:
        bm.from_mesh(new_mesh)
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()

        uv_layer_bm = bm.loops.layers.uv.new("UVMap")
        for edge in bm.edges:
            edge.seam = (len(edge.link_faces) <= 1)

        for face in bm.faces:
            for loop in face.loops:
                co = loop.vert.co
                loop[uv_layer_bm].uv = (co.x, co.y)

        # Connected components over vertices -> exact island count
        visited = [False] * len(bm.verts)
        island_count = 0
        for start_v in bm.verts:
            if visited[start_v.index]:
                continue
            island_count += 1
            queue = deque([start_v])
            visited[start_v.index] = True
            while queue:
                v = queue.popleft()
                for e in v.link_edges:
                    other = e.other_vert(v)
                    if not visited[other.index]:
                        visited[other.index] = True
                        queue.append(other)

        bm.to_mesh(new_mesh)
    finally:
        bm.free()

    new_mesh.update()

    # Create or update Guide Object in MODO_UV_Guides collection
    col = _get_or_create_guide_collection(context.scene)
    guide_obj = find_guide_for_target(target)
    if guide_obj is not None:
        old_mesh = guide_obj.data
        guide_obj.data = new_mesh
        if old_mesh is not None and old_mesh.users == 0:
            bpy.data.meshes.remove(old_mesh)
        if guide_obj.name not in col.objects:
            col.objects.link(guide_obj)
    else:
        guide_obj = bpy.data.objects.new(f"UVGuide_{target.name}", new_mesh)
        col.objects.link(guide_obj)

    _apply_guide_display_props(guide_obj, settings)

    stats = {
        "target": target.name,
        "uv_map": uv_name,
        "filter": filter_label,
        "evaluated": using_eval,
        "faces": len(new_mesh.polygons),
        "verts": len(new_mesh.vertices),
        "islands": island_count,
        "tiles": [list(t) for t in sorted_tiles],
        "udims": udim_codes,
        "total_uv_area": round(total_abs_area, 4),
        "skipped_nan": skipped_nan,
        "skipped_degenerate": skipped_degenerate,
        "zero_area_faces": zero_area_count,
        "had_invalid_geom": bool(had_invalid),
        "overlap_warning": overlap_warning,
        "overlap_message": overlap_msg,
    }

    guide_obj[ROLE_KEY] = ROLE_GUIDE
    guide_obj[TARGET_KEY] = target.name
    guide_obj[UVMAP_KEY] = uv_name
    guide_obj[UDIM_KEY] = json.dumps([list(t) for t in sorted_tiles])
    guide_obj[STATS_KEY] = json.dumps(stats)

    if skipped_nan or skipped_degenerate:
        log_diag(
            "WARNING",
            "GuideBuilder",
            f"'{target.name}': skipped {skipped_nan} NaN/Inf and {skipped_degenerate} degenerate UV polygons.",
        )
    if overlap_warning:
        log_diag("WARNING", "OverlapCheck", overlap_msg)

    log_diag(
        "INFO",
        "GuideBuilder",
        f"Built UV Guide '{guide_obj.name}' ({stats['faces']} faces, {stats['verts']} verts, "
        f"{stats['islands']} islands, UDIMs={udim_codes}).",
        print_console=False,
    )

    return guide_obj, stats


def get_guide_stats(guide_obj: bpy.types.Object | None) -> dict | None:
    if guide_obj is None:
        return None
    raw = guide_obj.get(STATS_KEY)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception as exc:
        log_diag("ERROR", "StatsParse", f"Failed to parse guide stats on '{guide_obj.name}': {exc}")
        return None


# ---------------------------------------------------------------------------
# Geometry Nodes Projection Engine (Step 2)
# ---------------------------------------------------------------------------

def _gn_link(nt: bpy.types.NodeTree, from_sock, to_sock) -> None:
    if from_sock is None or to_sock is None:
        raise UVTransformError(f"Geometry Nodes link failed: from={from_sock}, to={to_sock}")
    nt.links.new(from_sock, to_sock)


def _gn_socket_map(nt: bpy.types.NodeTree) -> dict[str, str]:
    return {
        item.name: item.identifier
        for item in nt.interface.items_tree
        if getattr(item, "item_type", "") == "SOCKET" and item.in_out == "INPUT"
    }


def _set_mod_input(mod, socket_map: dict[str, str], name: str, value) -> None:
    sock_id = socket_map.get(name)
    if not sock_id:
        raise UVTransformError(f"Modifier '{mod.name}' missing input socket '{name}'.")
    inputs = mod.properties.inputs
    if sock_id not in inputs:
        raise UVTransformError(f"Modifier '{mod.name}' missing property slot '{sock_id}' for '{name}'.")
    inputs[sock_id]["value"] = value


def get_or_create_projection_node_group(force_rebuild: bool = False) -> bpy.types.NodeTree:
    """Build or return the reusable Blender 5.3 Geometry Nodes tree for MODO UV Transform."""
    existing = bpy.data.node_groups.get(NODE_GROUP_NAME)
    if existing is not None and not force_rebuild:
        if existing.type == 'GEOMETRY' and existing.get(GN_VERSION_KEY) == GN_VERSION:
            return existing
        bpy.data.node_groups.remove(existing)

    if existing is not None and force_rebuild:
        bpy.data.node_groups.remove(existing)

    nt = bpy.data.node_groups.new(NODE_GROUP_NAME, 'GeometryNodeTree')
    nt[GN_VERSION_KEY] = GN_VERSION

    # Interface sockets
    nt.interface.new_socket(name="Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    nt.interface.new_socket(name="Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')

    def add_in(name, socket_type, default=None, min_val=None, max_val=None, subtype=None):
        sock = nt.interface.new_socket(name=name, in_out='INPUT', socket_type=socket_type)
        if default is not None and hasattr(sock, "default_value"):
            sock.default_value = default
        if min_val is not None and hasattr(sock, "min_value"):
            sock.min_value = min_val
        if max_val is not None and hasattr(sock, "max_value"):
            sock.max_value = max_val
        if subtype is not None and hasattr(sock, "subtype"):
            sock.subtype = subtype
        return sock

    add_in("Use Source Override", 'NodeSocketBool', default=False)
    add_in("Source Override", 'NodeSocketObject')
    add_in("Target Object", 'NodeSocketObject')
    add_in("UV Map", 'NodeSocketString', default="UVMap")
    add_in("Filter Mode", 'NodeSocketInt', default=0, min_val=0, max_val=2)
    add_in("Material Index", 'NodeSocketInt', default=0, min_val=0)
    add_in("Vertex Group", 'NodeSocketString', default="")
    add_in("U Offset", 'NodeSocketFloat', default=0.0)
    add_in("V Offset", 'NodeSocketFloat', default=0.0)
    add_in("UV Rotate", 'NodeSocketFloat', default=0.0, subtype='ANGLE')
    add_in("Pivot U", 'NodeSocketFloat', default=0.5)
    add_in("Pivot V", 'NodeSocketFloat', default=0.5)
    add_in("U Scale", 'NodeSocketFloat', default=1.0)
    add_in("V Scale", 'NodeSocketFloat', default=1.0)
    add_in("Wrap 0..1", 'NodeSocketBool', default=False)
    add_in("Outside Mode", 'NodeSocketInt', default=0, min_val=0, max_val=1)
    add_in("Z Mode", 'NodeSocketInt', default=0, min_val=0, max_val=1)
    add_in("Z Scale", 'NodeSocketFloat', default=1.0)
    add_in("Z Offset", 'NodeSocketFloat', default=0.0)
    add_in("Normal Smooth", 'NodeSocketInt', default=0, min_val=0, max_val=32)
    add_in("Pre-Subdivide", 'NodeSocketInt', default=0, min_val=0, max_val=4)

    gi = nt.nodes.new('NodeGroupInput')
    gi.location = (-1600, 0)
    go = nt.nodes.new('NodeGroupOutput')
    go.location = (1800, 0)

    # 1. Source selection (direct Geometry or Source Override for Dual Live View) + Pre-Subdivide
    oi_src = nt.nodes.new('GeometryNodeObjectInfo')
    oi_src.transform_space = 'ORIGINAL'
    oi_src.location = (-1300, 350)
    _gn_link(nt, gi.outputs["Source Override"], oi_src.inputs["Object"])

    sw_src = nt.nodes.new('GeometryNodeSwitch')
    sw_src.input_type = 'GEOMETRY'
    sw_src.location = (-1080, 350)
    _gn_link(nt, gi.outputs["Use Source Override"], sw_src.inputs["Switch"])
    _gn_link(nt, gi.outputs["Geometry"], sw_src.inputs["False"])
    _gn_link(nt, oi_src.outputs["Geometry"], sw_src.inputs["True"])

    subdiv = nt.nodes.new('GeometryNodeSubdivideMesh')
    subdiv.location = (-860, 350)
    _gn_link(nt, sw_src.outputs["Output"], subdiv.inputs["Mesh"])
    _gn_link(nt, gi.outputs["Pre-Subdivide"], subdiv.inputs["Level"])
    src_geo_out = subdiv.outputs["Mesh"]

    # 2. Target Acquisition + Material / Vertex Group Filtering
    oi_tgt = nt.nodes.new('GeometryNodeObjectInfo')
    oi_tgt.transform_space = 'RELATIVE'
    oi_tgt.location = (-1300, -350)
    _gn_link(nt, gi.outputs["Target Object"], oi_tgt.inputs["Object"])

    # Material filter branch
    mat_idx = nt.nodes.new('GeometryNodeInputMaterialIndex')
    mat_idx.location = (-1300, -620)
    cmp_mat = nt.nodes.new('FunctionNodeCompare')
    cmp_mat.data_type = 'INT'
    cmp_mat.operation = 'EQUAL'
    cmp_mat.location = (-1080, -620)
    _gn_link(nt, mat_idx.outputs["Material Index"], cmp_mat.inputs["A"])
    _gn_link(nt, gi.outputs["Material Index"], cmp_mat.inputs["B"])

    sep_mat = nt.nodes.new('GeometryNodeSeparateGeometry')
    sep_mat.domain = 'FACE'
    sep_mat.location = (-880, -560)
    _gn_link(nt, oi_tgt.outputs["Geometry"], sep_mat.inputs["Geometry"])
    _gn_link(nt, cmp_mat.outputs["Result"], sep_mat.inputs["Selection"])

    # Vertex group filter branch
    vg_attr = nt.nodes.new('GeometryNodeInputNamedAttribute')
    vg_attr.data_type = 'FLOAT'
    vg_attr.location = (-1300, -860)
    _gn_link(nt, gi.outputs["Vertex Group"], vg_attr.inputs["Name"])

    cmp_vg = nt.nodes.new('FunctionNodeCompare')
    cmp_vg.data_type = 'FLOAT'
    cmp_vg.operation = 'GREATER_THAN'
    cmp_vg.location = (-1080, -860)
    cmp_vg.inputs["B"].default_value = 0.0
    _gn_link(nt, vg_attr.outputs["Attribute"], cmp_vg.inputs["A"])

    vg_on_pt = nt.nodes.new('GeometryNodeFieldOnDomain')
    vg_on_pt.data_type = 'BOOLEAN'
    vg_on_pt.domain = 'POINT'
    vg_on_pt.location = (-900, -860)
    _gn_link(nt, cmp_vg.outputs["Result"], vg_on_pt.inputs["Value"])

    sep_vg = nt.nodes.new('GeometryNodeSeparateGeometry')
    sep_vg.domain = 'FACE'
    sep_vg.location = (-700, -800)
    _gn_link(nt, oi_tgt.outputs["Geometry"], sep_vg.inputs["Geometry"])
    _gn_link(nt, vg_on_pt.outputs["Value"], sep_vg.inputs["Selection"])

    # Switch between Filter Modes: 0=All, 1=Material, 2=Vertex Group
    cmp_f1 = nt.nodes.new('FunctionNodeCompare')
    cmp_f1.data_type = 'INT'
    cmp_f1.operation = 'EQUAL'
    cmp_f1.inputs["B"].default_value = 1
    cmp_f1.location = (-700, -340)
    _gn_link(nt, gi.outputs["Filter Mode"], cmp_f1.inputs["A"])

    sw_f1 = nt.nodes.new('GeometryNodeSwitch')
    sw_f1.input_type = 'GEOMETRY'
    sw_f1.location = (-500, -400)
    _gn_link(nt, cmp_f1.outputs["Result"], sw_f1.inputs["Switch"])
    _gn_link(nt, oi_tgt.outputs["Geometry"], sw_f1.inputs["False"])
    _gn_link(nt, sep_mat.outputs["Selection"], sw_f1.inputs["True"])

    cmp_f2 = nt.nodes.new('FunctionNodeCompare')
    cmp_f2.data_type = 'INT'
    cmp_f2.operation = 'EQUAL'
    cmp_f2.inputs["B"].default_value = 2
    cmp_f2.location = (-500, -580)
    _gn_link(nt, gi.outputs["Filter Mode"], cmp_f2.inputs["A"])

    sw_f2 = nt.nodes.new('GeometryNodeSwitch')
    sw_f2.input_type = 'GEOMETRY'
    sw_f2.location = (-300, -450)
    _gn_link(nt, cmp_f2.outputs["Result"], sw_f2.inputs["Switch"])
    _gn_link(nt, sw_f1.outputs["Output"], sw_f2.inputs["False"])
    _gn_link(nt, sep_vg.outputs["Selection"], sw_f2.inputs["True"])
    filtered_tgt_out = sw_f2.outputs["Output"]

    # 3. Target Attributes (_muv_pos3d, _muv_nrm, _muv_area3d) & Flat UV Proxy
    tgt_pos = nt.nodes.new('GeometryNodeInputPosition')
    tgt_pos.location = (-300, -700)

    tgt_nrm = nt.nodes.new('GeometryNodeInputNormal')
    tgt_nrm.location = (-300, -820)

    blur_nrm = nt.nodes.new('GeometryNodeBlurAttribute')
    blur_nrm.data_type = 'FLOAT_VECTOR'
    blur_nrm.location = (-100, -820)
    _gn_link(nt, tgt_nrm.outputs["Normal"], blur_nrm.inputs["Value"])
    _gn_link(nt, gi.outputs["Normal Smooth"], blur_nrm.inputs["Iterations"])

    norm_nrm = nt.nodes.new('ShaderNodeVectorMath')
    norm_nrm.operation = 'NORMALIZE'
    norm_nrm.location = (90, -820)
    _gn_link(nt, blur_nrm.outputs["Value"], norm_nrm.inputs[0])

    tgt_area = nt.nodes.new('GeometryNodeInputMeshFaceArea')
    tgt_area.location = (-100, -980)

    store_pos = nt.nodes.new('GeometryNodeStoreNamedAttribute')
    store_pos.data_type = 'FLOAT_VECTOR'
    store_pos.domain = 'POINT'
    store_pos.inputs["Name"].default_value = "_muv_pos3d"
    store_pos.location = (-60, -450)
    _gn_link(nt, filtered_tgt_out, store_pos.inputs["Geometry"])
    _gn_link(nt, tgt_pos.outputs["Position"], store_pos.inputs["Value"])

    store_nrm = nt.nodes.new('GeometryNodeStoreNamedAttribute')
    store_nrm.data_type = 'FLOAT_VECTOR'
    store_nrm.domain = 'POINT'
    store_nrm.inputs["Name"].default_value = "_muv_nrm"
    store_nrm.location = (140, -450)
    _gn_link(nt, store_pos.outputs["Geometry"], store_nrm.inputs["Geometry"])
    _gn_link(nt, norm_nrm.outputs["Vector"], store_nrm.inputs["Value"])

    store_area = nt.nodes.new('GeometryNodeStoreNamedAttribute')
    store_area.data_type = 'FLOAT'
    store_area.domain = 'FACE'
    store_area.inputs["Name"].default_value = "_muv_area3d"
    store_area.location = (340, -450)
    _gn_link(nt, store_nrm.outputs["Geometry"], store_area.inputs["Geometry"])
    _gn_link(nt, tgt_area.outputs["Area"], store_area.inputs["Value"])
    tgt_with_attrs_out = store_area.outputs["Geometry"]

    # UV Map attribute reader (shared for UVProxy and SampleUVSurface)
    uv_attr = nt.nodes.new('GeometryNodeInputNamedAttribute')
    uv_attr.data_type = 'FLOAT_VECTOR'
    uv_attr.location = (140, -680)
    _gn_link(nt, gi.outputs["UV Map"], uv_attr.inputs["Name"])

    uv_sep = nt.nodes.new('ShaderNodeSeparateXYZ')
    uv_sep.location = (340, -680)
    _gn_link(nt, uv_attr.outputs["Attribute"], uv_sep.inputs["Vector"])

    uv_flat_z0 = nt.nodes.new('ShaderNodeCombineXYZ')
    uv_flat_z0.location = (520, -680)
    _gn_link(nt, uv_sep.outputs["X"], uv_flat_z0.inputs["X"])
    _gn_link(nt, uv_sep.outputs["Y"], uv_flat_z0.inputs["Y"])
    uv_flat_z0.inputs["Z"].default_value = 0.0

    split_uv = nt.nodes.new('GeometryNodeSplitEdges')
    split_uv.location = (540, -450)
    _gn_link(nt, tgt_with_attrs_out, split_uv.inputs["Mesh"])

    set_uv_proxy = nt.nodes.new('GeometryNodeSetPosition')
    set_uv_proxy.location = (740, -450)
    _gn_link(nt, split_uv.outputs["Mesh"], set_uv_proxy.inputs["Geometry"])
    _gn_link(nt, uv_flat_z0.outputs["Vector"], set_uv_proxy.inputs["Position"])

    # Per-face linear 3D/UV scale factor on UVProxyGeo
    uv_face_area = nt.nodes.new('GeometryNodeInputMeshFaceArea')
    uv_face_area.location = (540, -860)

    area_safe = nt.nodes.new('ShaderNodeMath')
    area_safe.operation = 'MAXIMUM'
    area_safe.inputs[1].default_value = 1e-6
    area_safe.location = (720, -860)
    _gn_link(nt, uv_face_area.outputs["Area"], area_safe.inputs[0])

    read_area3d = nt.nodes.new('GeometryNodeInputNamedAttribute')
    read_area3d.data_type = 'FLOAT'
    read_area3d.inputs["Name"].default_value = "_muv_area3d"
    read_area3d.location = (720, -720)

    area_div = nt.nodes.new('ShaderNodeMath')
    area_div.operation = 'DIVIDE'
    area_div.location = (900, -780)
    _gn_link(nt, read_area3d.outputs["Attribute"], area_div.inputs[0])
    _gn_link(nt, area_safe.outputs["Value"], area_div.inputs[1])

    area_clamp = nt.nodes.new('ShaderNodeMath')
    area_clamp.operation = 'MAXIMUM'
    area_clamp.inputs[1].default_value = 1e-8
    area_clamp.location = (1060, -780)
    _gn_link(nt, area_div.outputs["Value"], area_clamp.inputs[0])

    scale_sqrt = nt.nodes.new('ShaderNodeMath')
    scale_sqrt.operation = 'SQRT'
    scale_sqrt.location = (1220, -780)
    _gn_link(nt, area_clamp.outputs["Value"], scale_sqrt.inputs[0])

    store_scale = nt.nodes.new('GeometryNodeStoreNamedAttribute')
    store_scale.data_type = 'FLOAT'
    store_scale.domain = 'FACE'
    store_scale.inputs["Name"].default_value = "_muv_scale"
    store_scale.location = (940, -450)
    _gn_link(nt, set_uv_proxy.outputs["Geometry"], store_scale.inputs["Geometry"])
    _gn_link(nt, scale_sqrt.outputs["Value"], store_scale.inputs["Value"])
    uv_proxy_out = store_scale.outputs["Geometry"]

    # 4. Source UV Transform (Scale around Pivot -> Rotate around Pivot -> Offset -> Wrap 0..1)
    src_pos = nt.nodes.new('GeometryNodeInputPosition')
    src_pos.location = (-860, 100)

    src_sep = nt.nodes.new('ShaderNodeSeparateXYZ')
    src_sep.location = (-680, 100)
    _gn_link(nt, src_pos.outputs["Position"], src_sep.inputs["Vector"])

    # u1 = (sx - PivotU) * U_Scale + PivotU
    u_sub = nt.nodes.new('ShaderNodeMath')
    u_sub.operation = 'SUBTRACT'
    u_sub.location = (-500, 180)
    _gn_link(nt, src_sep.outputs["X"], u_sub.inputs[0])
    _gn_link(nt, gi.outputs["Pivot U"], u_sub.inputs[1])

    u_mul = nt.nodes.new('ShaderNodeMath')
    u_mul.operation = 'MULTIPLY'
    u_mul.location = (-340, 180)
    _gn_link(nt, u_sub.outputs["Value"], u_mul.inputs[0])
    _gn_link(nt, gi.outputs["U Scale"], u_mul.inputs[1])

    u_add_piv = nt.nodes.new('ShaderNodeMath')
    u_add_piv.operation = 'ADD'
    u_add_piv.location = (-180, 180)
    _gn_link(nt, u_mul.outputs["Value"], u_add_piv.inputs[0])
    _gn_link(nt, gi.outputs["Pivot U"], u_add_piv.inputs[1])

    # v1 = (sy - PivotV) * V_Scale + PivotV
    v_sub = nt.nodes.new('ShaderNodeMath')
    v_sub.operation = 'SUBTRACT'
    v_sub.location = (-500, 20)
    _gn_link(nt, src_sep.outputs["Y"], v_sub.inputs[0])
    _gn_link(nt, gi.outputs["Pivot V"], v_sub.inputs[1])

    v_mul = nt.nodes.new('ShaderNodeMath')
    v_mul.operation = 'MULTIPLY'
    v_mul.location = (-340, 20)
    _gn_link(nt, v_sub.outputs["Value"], v_mul.inputs[0])
    _gn_link(nt, gi.outputs["V Scale"], v_mul.inputs[1])

    v_add_piv = nt.nodes.new('ShaderNodeMath')
    v_add_piv.operation = 'ADD'
    v_add_piv.location = (-180, 20)
    _gn_link(nt, v_mul.outputs["Value"], v_add_piv.inputs[0])
    _gn_link(nt, gi.outputs["Pivot V"], v_add_piv.inputs[1])

    comb_scaled = nt.nodes.new('ShaderNodeCombineXYZ')
    comb_scaled.location = (-20, 100)
    _gn_link(nt, u_add_piv.outputs["Value"], comb_scaled.inputs["X"])
    _gn_link(nt, v_add_piv.outputs["Value"], comb_scaled.inputs["Y"])
    comb_scaled.inputs["Z"].default_value = 0.0

    comb_pivot = nt.nodes.new('ShaderNodeCombineXYZ')
    comb_pivot.location = (-20, -60)
    _gn_link(nt, gi.outputs["Pivot U"], comb_pivot.inputs["X"])
    _gn_link(nt, gi.outputs["Pivot V"], comb_pivot.inputs["Y"])
    comb_pivot.inputs["Z"].default_value = 0.0

    rot_uv = nt.nodes.new('ShaderNodeVectorRotate')
    rot_uv.rotation_type = 'Z_AXIS'
    rot_uv.location = (160, 80)
    _gn_link(nt, comb_scaled.outputs["Vector"], rot_uv.inputs["Vector"])
    _gn_link(nt, comb_pivot.outputs["Vector"], rot_uv.inputs["Center"])
    _gn_link(nt, gi.outputs["UV Rotate"], rot_uv.inputs["Angle"])

    rot_sep = nt.nodes.new('ShaderNodeSeparateXYZ')
    rot_sep.location = (340, 80)
    _gn_link(nt, rot_uv.outputs["Vector"], rot_sep.inputs["Vector"])

    u_off = nt.nodes.new('ShaderNodeMath')
    u_off.operation = 'ADD'
    u_off.location = (500, 140)
    _gn_link(nt, rot_sep.outputs["X"], u_off.inputs[0])
    _gn_link(nt, gi.outputs["U Offset"], u_off.inputs[1])

    v_off = nt.nodes.new('ShaderNodeMath')
    v_off.operation = 'ADD'
    v_off.location = (500, -20)
    _gn_link(nt, rot_sep.outputs["Y"], v_off.inputs[0])
    _gn_link(nt, gi.outputs["V Offset"], v_off.inputs[1])

    u_mod = nt.nodes.new('ShaderNodeMath')
    u_mod.operation = 'FLOORED_MODULO'
    u_mod.inputs[1].default_value = 1.0
    u_mod.location = (660, 200)
    _gn_link(nt, u_off.outputs["Value"], u_mod.inputs[0])

    v_mod = nt.nodes.new('ShaderNodeMath')
    v_mod.operation = 'FLOORED_MODULO'
    v_mod.inputs[1].default_value = 1.0
    v_mod.location = (660, -80)
    _gn_link(nt, v_off.outputs["Value"], v_mod.inputs[0])

    sw_u_wrap = nt.nodes.new('GeometryNodeSwitch')
    sw_u_wrap.input_type = 'FLOAT'
    sw_u_wrap.location = (840, 140)
    _gn_link(nt, gi.outputs["Wrap 0..1"], sw_u_wrap.inputs["Switch"])
    _gn_link(nt, u_off.outputs["Value"], sw_u_wrap.inputs["False"])
    _gn_link(nt, u_mod.outputs["Value"], sw_u_wrap.inputs["True"])

    sw_v_wrap = nt.nodes.new('GeometryNodeSwitch')
    sw_v_wrap.input_type = 'FLOAT'
    sw_v_wrap.location = (840, -40)
    _gn_link(nt, gi.outputs["Wrap 0..1"], sw_v_wrap.inputs["Switch"])
    _gn_link(nt, v_off.outputs["Value"], sw_v_wrap.inputs["False"])
    _gn_link(nt, v_mod.outputs["Value"], sw_v_wrap.inputs["True"])

    sample_uv = nt.nodes.new('ShaderNodeCombineXYZ')
    sample_uv.location = (1020, 50)
    _gn_link(nt, sw_u_wrap.outputs["Output"], sample_uv.inputs["X"])
    _gn_link(nt, sw_v_wrap.outputs["Output"], sample_uv.inputs["Y"])
    sample_uv.inputs["Z"].default_value = 0.0

    # 5. Surface Sampling (Exact UV + Nearest UV Border Clamp)
    read_pos3d = nt.nodes.new('GeometryNodeInputNamedAttribute')
    read_pos3d.data_type = 'FLOAT_VECTOR'
    read_pos3d.inputs["Name"].default_value = "_muv_pos3d"
    read_pos3d.location = (880, -240)

    read_nrm = nt.nodes.new('GeometryNodeInputNamedAttribute')
    read_nrm.data_type = 'FLOAT_VECTOR'
    read_nrm.inputs["Name"].default_value = "_muv_nrm"
    read_nrm.location = (880, -340)

    read_scale = nt.nodes.new('GeometryNodeInputNamedAttribute')
    read_scale.data_type = 'FLOAT'
    read_scale.inputs["Name"].default_value = "_muv_scale"
    read_scale.location = (880, -600)

    suv_pos = nt.nodes.new('GeometryNodeSampleUVSurface')
    suv_pos.data_type = 'FLOAT_VECTOR'
    suv_pos.location = (1240, 200)
    _gn_link(nt, tgt_with_attrs_out, suv_pos.inputs["Mesh"])
    _gn_link(nt, tgt_pos.outputs["Position"], suv_pos.inputs["Value"])
    _gn_link(nt, uv_attr.outputs["Attribute"], suv_pos.inputs["Source UV Map"])
    _gn_link(nt, sample_uv.outputs["Vector"], suv_pos.inputs["Sample UV"])

    suv_nrm = nt.nodes.new('GeometryNodeSampleUVSurface')
    suv_nrm.data_type = 'FLOAT_VECTOR'
    suv_nrm.location = (1240, -20)
    _gn_link(nt, tgt_with_attrs_out, suv_nrm.inputs["Mesh"])
    _gn_link(nt, read_nrm.outputs["Attribute"], suv_nrm.inputs["Value"])
    _gn_link(nt, uv_attr.outputs["Attribute"], suv_nrm.inputs["Source UV Map"])
    _gn_link(nt, sample_uv.outputs["Vector"], suv_nrm.inputs["Sample UV"])

    sns_pos = nt.nodes.new('GeometryNodeSampleNearestSurface')
    sns_pos.data_type = 'FLOAT_VECTOR'
    sns_pos.location = (1240, -240)
    _gn_link(nt, uv_proxy_out, sns_pos.inputs["Mesh"])
    _gn_link(nt, read_pos3d.outputs["Attribute"], sns_pos.inputs["Value"])
    _gn_link(nt, sample_uv.outputs["Vector"], sns_pos.inputs["Sample Position"])

    sns_nrm = nt.nodes.new('GeometryNodeSampleNearestSurface')
    sns_nrm.data_type = 'FLOAT_VECTOR'
    sns_nrm.location = (1240, -440)
    _gn_link(nt, uv_proxy_out, sns_nrm.inputs["Mesh"])
    _gn_link(nt, read_nrm.outputs["Attribute"], sns_nrm.inputs["Value"])
    _gn_link(nt, sample_uv.outputs["Vector"], sns_nrm.inputs["Sample Position"])

    sns_scale = nt.nodes.new('GeometryNodeSampleNearestSurface')
    sns_scale.data_type = 'FLOAT'
    sns_scale.location = (1240, -640)
    _gn_link(nt, uv_proxy_out, sns_scale.inputs["Mesh"])
    _gn_link(nt, read_scale.outputs["Attribute"], sns_scale.inputs["Value"])
    _gn_link(nt, sample_uv.outputs["Vector"], sns_scale.inputs["Sample Position"])

    sw_pos = nt.nodes.new('GeometryNodeSwitch')
    sw_pos.input_type = 'VECTOR'
    sw_pos.location = (1480, 120)
    _gn_link(nt, suv_pos.outputs["Is Valid"], sw_pos.inputs["Switch"])
    _gn_link(nt, sns_pos.outputs["Value"], sw_pos.inputs["False"])
    _gn_link(nt, suv_pos.outputs["Value"], sw_pos.inputs["True"])

    sw_nrm = nt.nodes.new('GeometryNodeSwitch')
    sw_nrm.input_type = 'VECTOR'
    sw_nrm.location = (1480, -80)
    _gn_link(nt, suv_pos.outputs["Is Valid"], sw_nrm.inputs["Switch"])
    _gn_link(nt, sns_nrm.outputs["Value"], sw_nrm.inputs["False"])
    _gn_link(nt, suv_nrm.outputs["Value"], sw_nrm.inputs["True"])

    base_nrm = nt.nodes.new('ShaderNodeVectorMath')
    base_nrm.operation = 'NORMALIZE'
    base_nrm.location = (1660, -80)
    _gn_link(nt, sw_nrm.outputs["Output"], base_nrm.inputs[0])

    # 6. Z Height (Proportional vs Absolute) + Final Position + Outside Trim
    cmp_z_prop = nt.nodes.new('FunctionNodeCompare')
    cmp_z_prop.data_type = 'INT'
    cmp_z_prop.operation = 'EQUAL'
    cmp_z_prop.inputs["B"].default_value = 0
    cmp_z_prop.location = (1480, -480)
    _gn_link(nt, gi.outputs["Z Mode"], cmp_z_prop.inputs["A"])

    sw_z_mult = nt.nodes.new('GeometryNodeSwitch')
    sw_z_mult.input_type = 'FLOAT'
    sw_z_mult.inputs["False"].default_value = 1.0
    sw_z_mult.location = (1480, -640)
    _gn_link(nt, cmp_z_prop.outputs["Result"], sw_z_mult.inputs["Switch"])
    _gn_link(nt, sns_scale.outputs["Value"], sw_z_mult.inputs["True"])

    z_mul1 = nt.nodes.new('ShaderNodeMath')
    z_mul1.operation = 'MULTIPLY'
    z_mul1.location = (1660, -420)
    _gn_link(nt, src_sep.outputs["Z"], z_mul1.inputs[0])
    _gn_link(nt, gi.outputs["Z Scale"], z_mul1.inputs[1])

    z_mul2 = nt.nodes.new('ShaderNodeMath')
    z_mul2.operation = 'MULTIPLY'
    z_mul2.location = (1660, -560)
    _gn_link(nt, z_mul1.outputs["Value"], z_mul2.inputs[0])
    _gn_link(nt, sw_z_mult.outputs["Output"], z_mul2.inputs[1])

    z_dist = nt.nodes.new('ShaderNodeMath')
    z_dist.operation = 'ADD'
    z_dist.location = (1660, -700)
    _gn_link(nt, z_mul2.outputs["Value"], z_dist.inputs[0])
    _gn_link(nt, gi.outputs["Z Offset"], z_dist.inputs[1])

    nrm_scaled = nt.nodes.new('ShaderNodeVectorMath')
    nrm_scaled.operation = 'SCALE'
    nrm_scaled.location = (1820, -160)
    _gn_link(nt, base_nrm.outputs["Vector"], nrm_scaled.inputs["Vector"])
    _gn_link(nt, z_dist.outputs["Value"], nrm_scaled.inputs["Scale"])

    final_pos = nt.nodes.new('ShaderNodeVectorMath')
    final_pos.operation = 'ADD'
    final_pos.location = (1820, 60)
    _gn_link(nt, sw_pos.outputs["Output"], final_pos.inputs[0])
    _gn_link(nt, nrm_scaled.outputs["Vector"], final_pos.inputs[1])

    not_valid = nt.nodes.new('FunctionNodeBooleanMath')
    not_valid.operation = 'NOT'
    not_valid.location = (1480, 520)
    _gn_link(nt, suv_pos.outputs["Is Valid"], not_valid.inputs["Boolean"])

    # Delete outside points BEFORE SetPosition so InputPosition still holds flat 0..1 coordinates.
    del_outside = nt.nodes.new('GeometryNodeDeleteGeometry')
    del_outside.domain = 'POINT'
    del_outside.mode = 'ALL'
    del_outside.location = (1480, 350)
    _gn_link(nt, src_geo_out, del_outside.inputs["Geometry"])
    _gn_link(nt, not_valid.outputs["Boolean"], del_outside.inputs["Selection"])

    cmp_del = nt.nodes.new('FunctionNodeCompare')
    cmp_del.data_type = 'INT'
    cmp_del.operation = 'EQUAL'
    cmp_del.inputs["B"].default_value = 1
    cmp_del.location = (1640, 520)
    _gn_link(nt, gi.outputs["Outside Mode"], cmp_del.inputs["A"])

    sw_pre = nt.nodes.new('GeometryNodeSwitch')
    sw_pre.input_type = 'GEOMETRY'
    sw_pre.location = (1660, 350)
    _gn_link(nt, cmp_del.outputs["Result"], sw_pre.inputs["Switch"])
    _gn_link(nt, src_geo_out, sw_pre.inputs["False"])
    _gn_link(nt, del_outside.outputs["Geometry"], sw_pre.inputs["True"])

    set_final = nt.nodes.new('GeometryNodeSetPosition')
    set_final.location = (1840, 350)
    _gn_link(nt, sw_pre.outputs["Output"], set_final.inputs["Geometry"])
    _gn_link(nt, final_pos.outputs["Vector"], set_final.inputs["Position"])

    _gn_link(nt, set_final.outputs["Geometry"], go.inputs["Geometry"])
    return nt


# ---------------------------------------------------------------------------
# Per-Object Projection Settings & Dual Live View Sync
# ---------------------------------------------------------------------------

def _get_or_create_live_collection(scene: bpy.types.Scene) -> bpy.types.Collection:
    col = bpy.data.collections.get(LIVE_COLLECTION_NAME)
    if col is None:
        col = bpy.data.collections.new(LIVE_COLLECTION_NAME)
        scene.collection.children.link(col)
    elif col.name not in scene.collection.children:
        scene.collection.children.link(col)
    return col


def _cleanup_empty_live_collection(scene: bpy.types.Scene) -> None:
    col = bpy.data.collections.get(LIVE_COLLECTION_NAME)
    if col is not None and len(col.objects) == 0 and len(col.children) == 0:
        if col.name in scene.collection.children:
            scene.collection.children.unlink(col)
        bpy.data.collections.remove(col)


def find_live_preview_for_source(source_obj: bpy.types.Object | None) -> bpy.types.Object | None:
    if source_obj is None:
        return None
    for obj in bpy.data.objects:
        if obj.get(ROLE_KEY) == ROLE_LIVE and obj.get(SOURCE_KEY) == source_obj.name:
            return obj
    return None


def _remove_live_preview(source_obj: bpy.types.Object, scene: bpy.types.Scene | None = None) -> None:
    live_obj = find_live_preview_for_source(source_obj)
    if live_obj is None:
        return
    old_mesh = live_obj.data
    bpy.data.objects.remove(live_obj, do_unlink=True)
    if old_mesh is not None and old_mesh.users == 0:
        bpy.data.meshes.remove(old_mesh)
    sc = scene or getattr(bpy.context, "scene", None)
    if sc is not None:
        _cleanup_empty_live_collection(sc)


def _resolve_active_projected_source(context) -> bpy.types.Object | None:
    obj = getattr(context, "active_object", None)
    if obj is None:
        return None
    if obj.get(ROLE_KEY) == ROLE_LIVE:
        src_name = obj.get(SOURCE_KEY)
        src = bpy.data.objects.get(src_name) if src_name else None
        if src is not None and getattr(src.modo_uv_props, "is_projected", False):
            return src
        return None
    if obj.type == 'MESH' and getattr(obj.modo_uv_props, "is_projected", False):
        return obj
    return None


def _ensure_projection_modifier(obj: bpy.types.Object, node_group: bpy.types.NodeTree):
    mod = obj.modifiers.get(MODIFIER_NAME)
    if mod is None or mod.type != 'NODES':
        if mod is not None:
            obj.modifiers.remove(mod)
        mod = obj.modifiers.new(name=MODIFIER_NAME, type='NODES')
    mod.node_group = node_group
    return mod


def _apply_gn_params_to_modifier(
    mod,
    socket_map: dict[str, str],
    props,
    target_obj: bpy.types.Object | None,
    uv_name: str,
    use_override: bool,
    source_override: bpy.types.Object | None,
) -> None:
    filter_int = {'NONE': 0, 'MATERIAL': 1, 'VGROUP': 2}[props.filter_mode]
    outside_int = {'CLAMP': 0, 'DELETE': 1}[props.outside_mode]
    z_mode_int = {'PROPORTIONAL': 0, 'ABSOLUTE': 1}[props.z_mode]

    _set_mod_input(mod, socket_map, "Use Source Override", bool(use_override))
    _set_mod_input(mod, socket_map, "Source Override", source_override)
    _set_mod_input(mod, socket_map, "Target Object", target_obj)
    _set_mod_input(mod, socket_map, "UV Map", uv_name)
    _set_mod_input(mod, socket_map, "Filter Mode", filter_int)
    _set_mod_input(mod, socket_map, "Material Index", int(props.material_index))
    _set_mod_input(mod, socket_map, "Vertex Group", props.vgroup_name or "")
    _set_mod_input(mod, socket_map, "U Offset", float(props.u_offset))
    _set_mod_input(mod, socket_map, "V Offset", float(props.v_offset))
    _set_mod_input(mod, socket_map, "UV Rotate", float(props.uv_rotate))
    _set_mod_input(mod, socket_map, "Pivot U", float(props.pivot_u))
    _set_mod_input(mod, socket_map, "Pivot V", float(props.pivot_v))
    _set_mod_input(mod, socket_map, "U Scale", float(props.u_scale))
    _set_mod_input(mod, socket_map, "V Scale", float(props.v_scale))
    _set_mod_input(mod, socket_map, "Wrap 0..1", bool(props.wrap_uv))
    _set_mod_input(mod, socket_map, "Outside Mode", outside_int)
    _set_mod_input(mod, socket_map, "Z Mode", z_mode_int)
    _set_mod_input(mod, socket_map, "Z Scale", float(props.z_scale))
    _set_mod_input(mod, socket_map, "Z Offset", float(props.z_offset))
    _set_mod_input(mod, socket_map, "Normal Smooth", int(props.normal_smooth))
    _set_mod_input(mod, socket_map, "Pre-Subdivide", int(props.pre_subdivide))


def sync_projection_modifier(source_obj: bpy.types.Object, context=None) -> None:
    """Synchronize MODO_UV_Transform Geometry Nodes modifier and optional Dual Live View."""
    global _SYNC_LOCK
    if _SYNC_LOCK or source_obj is None:
        return

    _SYNC_LOCK = True
    try:
        props = source_obj.modo_uv_props
        if not props.is_projected:
            return

        ctx = context or bpy.context
        scene = getattr(ctx, "scene", None)
        target_obj = props.target_object
        if target_obj is None:
            log_diag("WARNING", "SyncProjection", f"'{source_obj.name}' has no Target Mesh assigned.")

        uv_name = props.uv_map_name.strip() if props.uv_map_name else ""
        if target_obj is not None and target_obj.type == 'MESH' and target_obj.data is not None:
            if not uv_name or uv_name not in target_obj.data.uv_layers:
                if target_obj.data.uv_layers.active is not None:
                    uv_name = target_obj.data.uv_layers.active.name
                elif len(target_obj.data.uv_layers) > 0:
                    uv_name = target_obj.data.uv_layers[0].name
                else:
                    uv_name = "UVMap"
                    log_diag("WARNING", "SyncProjection", f"Target '{target_obj.name}' has no UV maps.")
        elif not uv_name:
            uv_name = "UVMap"

        nt = get_or_create_projection_node_group()
        socket_map = _gn_socket_map(nt)

        mod = _ensure_projection_modifier(source_obj, nt)
        _apply_gn_params_to_modifier(
            mod,
            socket_map,
            props,
            target_obj,
            uv_name,
            use_override=False,
            source_override=None,
        )
        mod.show_in_editmode = bool(props.show_in_editmode)

        if props.dual_live_view:
            mod.show_viewport = False
            mod.show_render = False

            live_obj = find_live_preview_for_source(source_obj)
            if live_obj is None:
                placeholder_mesh = bpy.data.meshes.new(f"UVLive_{source_obj.name}_Mesh")
                live_obj = bpy.data.objects.new(f"UVLive_{source_obj.name}", placeholder_mesh)
                if scene is not None:
                    col = _get_or_create_live_collection(scene)
                    col.objects.link(live_obj)
                else:
                    log_diag("WARNING", "SyncProjection", "No active scene while creating Dual Live Preview.")

            live_obj.location = (0.0, 0.0, 0.0)
            live_obj.rotation_euler = (0.0, 0.0, 0.0)
            live_obj.scale = (1.0, 1.0, 1.0)
            live_obj.hide_select = True
            live_obj.hide_render = False
            live_obj[ROLE_KEY] = ROLE_LIVE
            live_obj[SOURCE_KEY] = source_obj.name

            live_mod = _ensure_projection_modifier(live_obj, nt)
            _apply_gn_params_to_modifier(
                live_mod,
                socket_map,
                props,
                target_obj,
                uv_name,
                use_override=True,
                source_override=source_obj,
            )
            live_mod.show_viewport = True
            live_mod.show_render = True
            live_obj.update_tag()
        else:
            mod.show_viewport = True
            mod.show_render = True
            _remove_live_preview(source_obj, scene)

        source_obj.update_tag()
        _tag_redraw_view3d()
    except Exception as exc:
        log_diag("ERROR", "SyncProjection", f"Failed to sync projection on '{source_obj.name}': {exc}")
    finally:
        _SYNC_LOCK = False


def _on_obj_proj_prop_changed(self, context) -> None:
    obj = getattr(self, "id_data", None)
    if isinstance(obj, bpy.types.Object):
        sync_projection_modifier(obj, context)


def _on_dual_live_view_changed(self, context) -> None:
    obj = getattr(self, "id_data", None)
    if isinstance(obj, bpy.types.Object):
        sync_projection_modifier(obj, context)


class MODO_UVT_ObjectProps(bpy.types.PropertyGroup):
    is_projected: bpy.props.BoolProperty(
        name="Is Projected",
        default=False,
    )
    target_object: bpy.props.PointerProperty(
        name="Target Mesh",
        type=bpy.types.Object,
        poll=_poll_target_object,
        update=_on_obj_proj_prop_changed,
    )
    uv_map_name: bpy.props.StringProperty(
        name="UV Map",
        default="",
        update=_on_obj_proj_prop_changed,
    )
    filter_mode: bpy.props.EnumProperty(
        name="Filter",
        items=[
            ('NONE', "All Faces", "Project onto all polygons of Target"),
            ('MATERIAL', "Material Slot", "Restrict projection to a Material Slot on Target"),
            ('VGROUP', "Vertex Group", "Restrict projection to a Vertex Group on Target"),
        ],
        default='NONE',
        update=_on_obj_proj_prop_changed,
    )
    material_index: bpy.props.IntProperty(
        name="Material Slot",
        default=0,
        min=0,
        update=_on_obj_proj_prop_changed,
    )
    vgroup_name: bpy.props.StringProperty(
        name="Vertex Group",
        default="",
        update=_on_obj_proj_prop_changed,
    )
    u_offset: bpy.props.FloatProperty(
        name="U Offset",
        default=0.0,
        soft_min=-2.0,
        soft_max=2.0,
        precision=4,
        update=_on_obj_proj_prop_changed,
    )
    v_offset: bpy.props.FloatProperty(
        name="V Offset",
        default=0.0,
        soft_min=-2.0,
        soft_max=2.0,
        precision=4,
        update=_on_obj_proj_prop_changed,
    )
    uv_rotate: bpy.props.FloatProperty(
        name="UV Rotate",
        default=0.0,
        subtype='ANGLE',
        soft_min=-math.pi * 2.0,
        soft_max=math.pi * 2.0,
        update=_on_obj_proj_prop_changed,
    )
    pivot_u: bpy.props.FloatProperty(
        name="Pivot U",
        default=0.5,
        soft_min=0.0,
        soft_max=1.0,
        precision=3,
        update=_on_obj_proj_prop_changed,
    )
    pivot_v: bpy.props.FloatProperty(
        name="Pivot V",
        default=0.5,
        soft_min=0.0,
        soft_max=1.0,
        precision=3,
        update=_on_obj_proj_prop_changed,
    )
    u_scale: bpy.props.FloatProperty(
        name="U Scale",
        default=1.0,
        soft_min=0.01,
        soft_max=5.0,
        precision=3,
        update=_on_obj_proj_prop_changed,
    )
    v_scale: bpy.props.FloatProperty(
        name="V Scale",
        default=1.0,
        soft_min=0.01,
        soft_max=5.0,
        precision=3,
        update=_on_obj_proj_prop_changed,
    )
    wrap_uv: bpy.props.BoolProperty(
        name="Wrap 0..1",
        default=False,
        description="Wrap U/V coordinates modulo 1.0 (ideal for cylinders, rings, and tires)",
        update=_on_obj_proj_prop_changed,
    )
    outside_mode: bpy.props.EnumProperty(
        name="Outside UV",
        items=[
            ('CLAMP', "Clamp to UV Border", "Clamp vertices outside UV islands to the nearest UV boundary"),
            ('DELETE', "Delete Outside Faces", "Delete geometry falling outside valid UV islands"),
        ],
        default='CLAMP',
        update=_on_obj_proj_prop_changed,
    )
    z_mode: bpy.props.EnumProperty(
        name="Z Height",
        items=[
            ('PROPORTIONAL', "Proportional to Target", "Scale Z thickness proportionally to local 3D/UV scale"),
            ('ABSOLUTE', "Absolute World (m)", "Use raw local Z coordinates in scene meters"),
        ],
        default='PROPORTIONAL',
        update=_on_obj_proj_prop_changed,
    )
    z_scale: bpy.props.FloatProperty(
        name="Z Scale",
        default=1.0,
        soft_min=-5.0,
        soft_max=5.0,
        precision=3,
        update=_on_obj_proj_prop_changed,
    )
    z_offset: bpy.props.FloatProperty(
        name="Z Offset",
        default=0.0,
        soft_min=-1.0,
        soft_max=1.0,
        precision=4,
        unit='LENGTH',
        update=_on_obj_proj_prop_changed,
    )
    normal_smooth: bpy.props.IntProperty(
        name="Smooth Normals",
        default=0,
        min=0,
        max=32,
        description="Blur Target normals before displacing Z to avoid cracks on low-poly surfaces",
        update=_on_obj_proj_prop_changed,
    )
    pre_subdivide: bpy.props.IntProperty(
        name="Pre-Subdivide",
        default=0,
        min=0,
        max=4,
        description="Subdivide the source mesh before projecting onto curved Target faces",
        update=_on_obj_proj_prop_changed,
    )
    show_in_editmode: bpy.props.BoolProperty(
        name="Deform in Edit Mode",
        default=False,
        description="Show deformed mesh on Target while in Edit Mode (when Dual Live View is off)",
        update=_on_obj_proj_prop_changed,
    )
    dual_live_view: bpy.props.BoolProperty(
        name="Dual Live View",
        default=False,
        description="Keep the source mesh flat in 0..1 XY while projecting a live preview onto Target",
        update=_on_dual_live_view_changed,
    )


# ---------------------------------------------------------------------------
# GPU Viewport Overlay (0..1 / UDIM Grid + U/V Axes)
# ---------------------------------------------------------------------------

def _collect_tiles_for_overlay(context) -> tuple[list[tuple[int, int]], float]:
    tiles: set[tuple[int, int]] = {(0, 0)}
    z_offset = -0.0005
    scene = getattr(context, "scene", None)
    settings = getattr(scene, "modo_uv_transform", None) if scene else None
    if settings is not None:
        z_offset = float(settings.guide_z_offset)

    for obj in find_any_visible_guides(context):
        raw_tiles = obj.get(UDIM_KEY)
        if raw_tiles:
            try:
                for tx, ty in json.loads(raw_tiles):
                    tiles.add((int(tx), int(ty)))
            except Exception as exc:
                log_diag("WARNING", "GPUOverlay", f"Malformed UDIM metadata on '{obj.name}': {exc}")
    return sorted(tiles, key=lambda t: (t[1], t[0])), z_offset


def _draw_uv_tile_overlay_3d() -> None:
    global _OVERLAY_ERROR
    if _OVERLAY_ERROR is not None:
        return
    try:
        ctx = bpy.context
        scene = getattr(ctx, "scene", None)
        if scene is None:
            return
        settings = getattr(scene, "modo_uv_transform", None)
        if settings is None or not settings.show_tile_overlay:
            return
        guides = find_any_visible_guides(ctx)
        if not guides:
            return

        tiles, z = _collect_tiles_for_overlay(ctx)
        subdivs = _get_overlay_subdivisions(ctx)
        border_col = _get_overlay_border_color(ctx)
        sub_col = (border_col[0], border_col[1], border_col[2], min(border_col[3] * 0.28, 0.35))

        shader = gpu.shader.from_builtin('UNIFORM_COLOR')
        prev_blend = gpu.state.blend_get()
        prev_depth = gpu.state.depth_test_get()
        prev_line_width = gpu.state.line_width_get()
        gpu.state.blend_set('ALPHA')
        gpu.state.depth_test_set('LESS_EQUAL')

        try:
            # 1. Sub-grid lines per occupied tile
            sub_coords: list[tuple[float, float, float]] = []
            border_coords: list[tuple[float, float, float]] = []

            for tx, ty in tiles:
                x0, y0 = float(tx), float(ty)
                x1, y1 = x0 + 1.0, y0 + 1.0

                border_coords.extend([
                    (x0, y0, z), (x1, y0, z),
                    (x1, y0, z), (x1, y1, z),
                    (x1, y1, z), (x0, y1, z),
                    (x0, y1, z), (x0, y0, z),
                ])

                for i in range(1, subdivs):
                    t = i / float(subdivs)
                    sub_coords.extend([
                        (x0 + t, y0, z), (x0 + t, y1, z),
                        (x0, y0 + t, z), (x1, y0 + t, z),
                    ])

            shader.bind()
            if sub_coords:
                gpu.state.line_width_set(1.0)
                shader.uniform_float("color", sub_col)
                batch_for_shader(shader, 'LINES', {"pos": sub_coords}).draw(shader)

            if border_coords:
                gpu.state.line_width_set(2.0)
                shader.uniform_float("color", border_col)
                batch_for_shader(shader, 'LINES', {"pos": border_coords}).draw(shader)

            # 2. U (Red) and V (Green) axes on primary 0..1 tile
            z_axis = z + 0.0002
            gpu.state.line_width_set(2.5)
            shader.uniform_float("color", (0.95, 0.25, 0.25, 0.95))
            batch_for_shader(
                shader, 'LINES', {"pos": [(0.0, 0.0, z_axis), (1.0, 0.0, z_axis)]}
            ).draw(shader)

            shader.uniform_float("color", (0.25, 0.92, 0.35, 0.95))
            batch_for_shader(
                shader, 'LINES', {"pos": [(0.0, 0.0, z_axis), (0.0, 1.0, z_axis)]}
            ).draw(shader)
        finally:
            gpu.state.line_width_set(prev_line_width)
            gpu.state.depth_test_set(prev_depth)
            gpu.state.blend_set(prev_blend)
    except Exception as exc:
        _OVERLAY_ERROR = f"3D Overlay error: {exc}"
        log_diag("ERROR", "GPUOverlay3D", str(exc))
        traceback.print_exc()


def _draw_uv_tile_overlay_2d() -> None:
    global _OVERLAY_ERROR
    if _OVERLAY_ERROR is not None:
        return
    try:
        ctx = bpy.context
        scene = getattr(ctx, "scene", None)
        region = getattr(ctx, "region", None)
        rv3d = getattr(ctx, "region_data", None)
        if scene is None or region is None or rv3d is None:
            return
        settings = getattr(scene, "modo_uv_transform", None)
        if settings is None or not settings.show_tile_overlay:
            return
        guides = find_any_visible_guides(ctx)
        if not guides:
            return

        tiles, z = _collect_tiles_for_overlay(ctx)
        font_id = 0
        blf.size(font_id, 13.0)

        def draw_label(world_co: Vector, text: str, rgba: tuple[float, float, float, float]) -> None:
            pt = location_3d_to_region_2d(region, rv3d, world_co)
            if pt is None:
                return
            blf.color(font_id, *rgba)
            blf.position(font_id, pt.x + 4.0, pt.y + 4.0, 0.0)
            blf.draw(font_id, text)

        draw_label(Vector((1.0, 0.0, z)), "U (1,0)", (0.98, 0.42, 0.42, 0.95))
        draw_label(Vector((0.0, 1.0, z)), "V (0,1)", (0.42, 0.95, 0.48, 0.95))

        for tx, ty in tiles:
            udim = 1001 + tx + 10 * ty
            draw_label(Vector((tx + 0.02, ty + 0.02, z)), f"{udim}", (0.75, 0.88, 1.0, 0.85))
    except Exception as exc:
        _OVERLAY_ERROR = f"2D Label Overlay error: {exc}"
        log_diag("ERROR", "GPUOverlay2D", str(exc))
        traceback.print_exc()


def _register_draw_handlers() -> None:
    _unregister_draw_handlers()
    h3d = bpy.types.SpaceView3D.draw_handler_add(_draw_uv_tile_overlay_3d, (), 'WINDOW', 'POST_VIEW')
    h2d = bpy.types.SpaceView3D.draw_handler_add(_draw_uv_tile_overlay_2d, (), 'WINDOW', 'POST_PIXEL')
    _DRAW_HANDLERS.append((h3d, 'POST_VIEW'))
    _DRAW_HANDLERS.append((h2d, 'POST_PIXEL'))


def _unregister_draw_handlers() -> None:
    for handle, _space in list(_DRAW_HANDLERS):
        try:
            bpy.types.SpaceView3D.draw_handler_remove(handle, 'WINDOW')
        except Exception as exc:
            log_diag("WARNING", "DrawHandlerRemove", f"Could not remove draw handler cleanly: {exc}")
    _DRAW_HANDLERS.clear()


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

class MODO_UVT_OT_set_active_as_target(bpy.types.Operator):
    bl_idname = "modo_uvt.set_active_as_target"
    bl_label = "Use Active Mesh"
    bl_description = "Set the currently active mesh object as the Target Mesh"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        obj = context.active_object
        if obj is None:
            msg = "No active object selected."
            log_diag("WARNING", "SetTarget", msg)
            self.report({'WARNING'}, msg)
            return {'CANCELLED'}
        if obj.type != 'MESH':
            msg = f"Active object '{obj.name}' is '{obj.type}', expected 'MESH'."
            log_diag("WARNING", "SetTarget", msg)
            self.report({'WARNING'}, msg)
            return {'CANCELLED'}
        if obj.get(ROLE_KEY) == ROLE_GUIDE:
            msg = f"'{obj.name}' is a UV Guide Plate, not a Target mesh."
            log_diag("WARNING", "SetTarget", msg)
            self.report({'WARNING'}, msg)
            return {'CANCELLED'}

        settings = context.scene.modo_uv_transform
        settings.target_object = obj
        _sync_dynamic_enum_defaults(settings)
        log_diag("INFO", "SetTarget", f"Target set to '{obj.name}'.", print_console=False)
        self.report({'INFO'}, f"Target Mesh: {obj.name}")
        return {'FINISHED'}


class MODO_UVT_OT_create_or_refresh_guide(bpy.types.Operator):
    bl_idname = "modo_uvt.create_or_refresh_guide"
    bl_label = "Generate / Refresh UV Guide"
    bl_description = "Convert Target UV layout into a snap-ready 0..1 XY Guide Plate in the 3D Viewport"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = context.scene.modo_uv_transform

        # Convenience: auto-pick active mesh if Target is unassigned
        if settings.target_object is None:
            active = context.active_object
            if active is not None and active.type == 'MESH' and active.get(ROLE_KEY) != ROLE_GUIDE:
                settings.target_object = active
                _sync_dynamic_enum_defaults(settings)
                log_diag(
                    "INFO",
                    "CreateGuide",
                    f"Target was empty; auto-selected active mesh '{active.name}'.",
                    print_console=False,
                )

        try:
            guide_obj, stats = build_uv_guide_from_target(context, settings)
        except UVTransformError as exc:
            log_diag("ERROR", "CreateGuide", str(exc))
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        except Exception as exc:
            msg = f"Unexpected error generating UV Guide: {exc}"
            log_diag("ERROR", "CreateGuide", msg)
            traceback.print_exc()
            self.report({'ERROR'}, msg)
            return {'CANCELLED'}

        _tag_redraw_view3d()

        if stats.get("overlap_warning"):
            self.report(
                {'WARNING'},
                f"UV Guide built ({stats['faces']} faces, {stats['islands']} islands), "
                "but overlapping UVs were detected — check Diagnostics.",
            )
        elif stats.get("skipped_nan") or stats.get("skipped_degenerate"):
            self.report(
                {'WARNING'},
                f"UV Guide '{guide_obj.name}' built ({stats['faces']} faces); "
                f"skipped {stats['skipped_nan'] + stats['skipped_degenerate']} invalid UV faces.",
            )
        else:
            self.report(
                {'INFO'},
                f"UV Guide '{guide_obj.name}': {stats['faces']} faces, "
                f"{stats['islands']} island(s), UDIM {stats['udims']}.",
            )
        return {'FINISHED'}


class MODO_UVT_OT_frame_uv_guide(bpy.types.Operator):
    bl_idname = "modo_uvt.frame_uv_guide"
    bl_label = "Frame Top (0..1)"
    bl_description = "Align the 3D Viewport to a Top Ortho view centered on the UV Guide"
    bl_options = {'REGISTER'}

    def execute(self, context):
        space = context.space_data
        region_3d = getattr(space, "region_3d", None) if space and space.type == 'VIEW_3D' else None

        if region_3d is None:
            # Try finding any VIEW_3D region_3d in current screen
            screen = getattr(context, "screen", None)
            if screen is not None:
                for area in screen.areas:
                    if area.type == 'VIEW_3D' and area.spaces.active:
                        region_3d = area.spaces.active.region_3d
                        break

        if region_3d is None:
            msg = "No VIEW_3D viewport available to frame the UV Guide."
            log_diag("WARNING", "FrameGuide", msg)
            self.report({'WARNING'}, msg)
            return {'CANCELLED'}

        settings = context.scene.modo_uv_transform
        guide = find_guide_for_target(settings.target_object)
        if guide is not None and len(guide.data.vertices) > 0:
            coords = [guide.matrix_world @ v.co for v in guide.data.vertices]
            min_x = min(c.x for c in coords)
            max_x = max(c.x for c in coords)
            min_y = min(c.y for c in coords)
            max_y = max(c.y for c in coords)
            center = Vector(((min_x + max_x) * 0.5, (min_y + max_y) * 0.5, float(settings.guide_z_offset)))
            span = max(max_x - min_x, max_y - min_y, 1.0)
        else:
            center = Vector((0.5, 0.5, 0.0))
            span = 1.0

        region_3d.view_perspective = 'ORTHO'
        region_3d.view_rotation = Quaternion((1.0, 0.0, 0.0, 0.0))
        region_3d.view_location = center
        region_3d.view_distance = max(span * 1.45, 1.45)

        _tag_redraw_view3d()
        self.report({'INFO'}, f"Framed UV Guide (Top Ortho) at ({center.x:.2f}, {center.y:.2f}).")
        return {'FINISHED'}


class MODO_UVT_OT_remove_guide(bpy.types.Operator):
    bl_idname = "modo_uvt.remove_guide"
    bl_label = "Remove UV Guide"
    bl_description = "Delete the UV Guide Plate for the current Target and clean up unused datablocks"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = context.scene.modo_uv_transform
        guide = find_guide_for_target(settings.target_object)
        if guide is None:
            # Fallback: if active object itself is a guide, remove it
            active = context.active_object
            if active is not None and active.get(ROLE_KEY) == ROLE_GUIDE:
                guide = active

        if guide is None:
            msg = "No UV Guide Plate found to remove."
            log_diag("WARNING", "RemoveGuide", msg)
            self.report({'WARNING'}, msg)
            return {'CANCELLED'}

        guide_name = guide.name
        mesh_data = guide.data
        bpy.data.objects.remove(guide, do_unlink=True)
        if mesh_data is not None and mesh_data.users == 0:
            bpy.data.meshes.remove(mesh_data)
        _cleanup_empty_guide_collection(context.scene)

        _tag_redraw_view3d()
        log_diag("INFO", "RemoveGuide", f"Removed UV Guide '{guide_name}'.", print_console=False)
        self.report({'INFO'}, f"Removed UV Guide '{guide_name}'.")
        return {'FINISHED'}


class MODO_UVT_OT_project_source_to_target(bpy.types.Operator):
    bl_idname = "modo_uvt.project_source_to_target"
    bl_label = "Project Selected -> Target"
    bl_description = (
        "Attach the live MODO UV Transform Geometry Nodes projection to selected mesh(es) "
        "onto the Active Target (or the panel's Target Mesh)"
    )
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = context.scene.modo_uv_transform
        selected_meshes = [
            o for o in context.selected_objects
            if o.type == 'MESH' and o.get(ROLE_KEY) not in {ROLE_GUIDE, ROLE_LIVE}
        ]
        active = context.active_object

        target = None
        sources = []

        if (
            len(selected_meshes) >= 2
            and active is not None
            and active in selected_meshes
        ):
            target = active
            sources = [o for o in selected_meshes if o != target]
            settings.target_object = target
            _sync_dynamic_enum_defaults(settings)
        elif settings.target_object is not None and selected_meshes:
            target = settings.target_object
            sources = [o for o in selected_meshes if o != target]
        else:
            msg = (
                "Select Source mesh(es) + Active Target (2+ objects), "
                "or assign a Target Mesh in the panel and select Source mesh(es)."
            )
            log_diag("ERROR", "ProjectSource", msg)
            self.report({'ERROR'}, msg)
            return {'CANCELLED'}

        if target is None or target.type != 'MESH' or target.get(ROLE_KEY) in {ROLE_GUIDE, ROLE_LIVE}:
            msg = "Invalid Target Mesh for projection."
            log_diag("ERROR", "ProjectSource", msg)
            self.report({'ERROR'}, msg)
            return {'CANCELLED'}

        if not sources:
            msg = "No valid Source mesh selected (cannot project Target onto itself)."
            log_diag("ERROR", "ProjectSource", msg)
            self.report({'ERROR'}, msg)
            return {'CANCELLED'}

        if target.data is None or len(target.data.uv_layers) == 0:
            msg = f"Target '{target.name}' has no UV maps. Unwrap it first."
            log_diag("ERROR", "ProjectSource", msg)
            self.report({'ERROR'}, msg)
            return {'CANCELLED'}

        uv_name = settings.uv_map_name
        if not uv_name or uv_name == ENUM_NONE_ID or uv_name not in target.data.uv_layers:
            uv_name = target.data.uv_layers.active.name if target.data.uv_layers.active else target.data.uv_layers[0].name

        mat_idx = 0
        if settings.filter_mode == 'MATERIAL' and settings.material_index not in {ENUM_NONE_ID, ""}:
            try:
                mat_idx = int(settings.material_index)
            except ValueError as exc:
                log_diag("WARNING", "ProjectSource", f"Invalid material slot '{settings.material_index}': {exc}")

        vg_name = ""
        if settings.filter_mode == 'VGROUP' and settings.vgroup_name != ENUM_NONE_ID:
            vg_name = settings.vgroup_name

        for src in sources:
            props = src.modo_uv_props
            props.is_projected = True
            props.target_object = target
            props.uv_map_name = uv_name
            props.filter_mode = settings.filter_mode
            props.material_index = mat_idx
            props.vgroup_name = vg_name
            sync_projection_modifier(src, context)

        # Select first source as active so the Active Projection panel appears immediately
        for o in context.selected_objects:
            o.select_set(False)
        for src in sources:
            src.select_set(True)
        context.view_layer.objects.active = sources[0]

        _tag_redraw_view3d()
        log_diag(
            "INFO",
            "ProjectSource",
            f"Projected {[s.name for s in sources]} onto '{target.name}' (UV='{uv_name}').",
            print_console=False,
        )
        self.report({'INFO'}, f"Projected {len(sources)} mesh(es) onto '{target.name}'.")
        return {'FINISHED'}


class MODO_UVT_OT_start_from_target(bpy.types.Operator):
    bl_idname = "modo_uvt.start_from_target"
    bl_label = "Start from Target (Guide + Live)"
    bl_description = (
        "Generate the 0..1 UV Guide Plate for Target, create a flat starter mesh on a UV island, "
        "and enable Dual Live View in Edit Mode"
    )
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = context.scene.modo_uv_transform
        if settings.target_object is None:
            active = context.active_object
            if active is not None and _poll_target_object(None, active):
                settings.target_object = active
                _sync_dynamic_enum_defaults(settings)

        target = settings.target_object
        if target is None:
            msg = "Select a Target Mesh first."
            log_diag("ERROR", "StartFromTarget", msg)
            self.report({'ERROR'}, msg)
            return {'CANCELLED'}

        try:
            guide_obj, stats = build_uv_guide_from_target(context, settings)
        except UVTransformError as exc:
            log_diag("ERROR", "StartFromTarget", str(exc))
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        except Exception as exc:
            msg = f"Failed to build UV Guide in Start from Target: {exc}"
            log_diag("ERROR", "StartFromTarget", msg)
            traceback.print_exc()
            self.report({'ERROR'}, msg)
            return {'CANCELLED'}

        # Compute centroid of first polygon on UV Guide so starter quad lands inside a valid UV island
        cx, cy = 0.5, 0.5
        if guide_obj.data is not None and len(guide_obj.data.polygons) > 0:
            poly0 = guide_obj.data.polygons[0]
            cx = float(poly0.center.x)
            cy = float(poly0.center.y)

        # Create 2x2 subdivided starter quad centered at (cx, cy, 0)
        mesh_name = f"UVMesh_{target.name}_Mesh"
        new_mesh = bpy.data.meshes.new(mesh_name)
        bm = bmesh.new()
        try:
            half = 0.075
            bmesh.ops.create_grid(
                bm,
                x_segments=2,
                y_segments=2,
                size=half,
                matrix=Matrix.Translation((cx, cy, 0.0)),
            )
            bm.to_mesh(new_mesh)
        finally:
            bm.free()
        new_mesh.update()

        src_obj = bpy.data.objects.new(f"UVMesh_{target.name}", new_mesh)
        col = context.collection if context.collection is not None else context.scene.collection
        col.objects.link(src_obj)
        src_obj.location = (0.0, 0.0, 0.0)

        uv_name = stats.get("uv_map") or "UVMap"
        mat_idx = 0
        if settings.filter_mode == 'MATERIAL' and settings.material_index not in {ENUM_NONE_ID, ""}:
            try:
                mat_idx = int(settings.material_index)
            except ValueError:
                mat_idx = 0
        vg_name = settings.vgroup_name if (settings.filter_mode == 'VGROUP' and settings.vgroup_name != ENUM_NONE_ID) else ""

        props = src_obj.modo_uv_props
        props.is_projected = True
        props.target_object = target
        props.uv_map_name = uv_name
        props.filter_mode = settings.filter_mode
        props.material_index = mat_idx
        props.vgroup_name = vg_name
        props.dual_live_view = True
        sync_projection_modifier(src_obj, context)

        if context.mode != 'OBJECT' and bpy.ops.object.mode_set.poll():
            bpy.ops.object.mode_set(mode='OBJECT')

        for o in context.selected_objects:
            o.select_set(False)
        src_obj.select_set(True)
        context.view_layer.objects.active = src_obj

        if bpy.ops.object.mode_set.poll():
            try:
                bpy.ops.object.mode_set(mode='EDIT')
            except Exception as exc:
                log_diag("WARNING", "StartFromTarget", f"Created starter mesh, could not switch to EDIT mode: {exc}")
        else:
            log_diag("INFO", "StartFromTarget", "Mode switch to EDIT skipped (headless/non-interactive context).", print_console=False)

        _tag_redraw_view3d()
        self.report({'INFO'}, f"Started '{src_obj.name}' on '{target.name}' (Dual Live View ON).")
        return {'FINISHED'}


class MODO_UVT_OT_bake_projection(bpy.types.Operator):
    bl_idname = "modo_uvt.bake_projection"
    bl_label = "Bake Projection"
    bl_description = "Apply the projected Geometry Nodes deformation into a real static mesh"
    bl_options = {'REGISTER', 'UNDO'}

    keep_flat_copy: bpy.props.BoolProperty(
        name="Keep Flat Source Copy",
        default=True,
        description="Create a new baked object and keep the flat editable Source mesh intact",
    )

    def execute(self, context):
        source_obj = _resolve_active_projected_source(context)
        if source_obj is None:
            msg = "Select a projected Source mesh (or its Live Preview) to bake."
            log_diag("ERROR", "BakeProjection", msg)
            self.report({'ERROR'}, msg)
            return {'CANCELLED'}

        props = source_obj.modo_uv_props
        use_live = bool(props.dual_live_view)
        eval_source = find_live_preview_for_source(source_obj) if use_live else source_obj
        if eval_source is None:
            msg = f"Dual Live View is enabled for '{source_obj.name}', but its preview object is missing."
            log_diag("ERROR", "BakeProjection", msg)
            self.report({'ERROR'}, msg)
            return {'CANCELLED'}

        mod = eval_source.modifiers.get(MODIFIER_NAME)
        prev_show_vp = mod.show_viewport if mod is not None else True
        try:
            if mod is not None and not prev_show_vp:
                mod.show_viewport = True
            depsgraph = context.evaluated_depsgraph_get()
            eval_obj = eval_source.evaluated_get(depsgraph)
            baked_mesh = bpy.data.meshes.new_from_object(
                eval_obj,
                preserve_all_data_layers=True,
                depsgraph=depsgraph,
            )
        finally:
            if mod is not None and mod.show_viewport != prev_show_vp:
                mod.show_viewport = prev_show_vp

        if baked_mesh is None:
            msg = f"Failed to bake evaluated mesh for '{source_obj.name}'."
            log_diag("ERROR", "BakeProjection", msg)
            self.report({'ERROR'}, msg)
            return {'CANCELLED'}

        baked_verts = len(baked_mesh.vertices)
        if baked_verts == 0:
            log_diag(
                "WARNING",
                "BakeProjection",
                f"Baked mesh for '{source_obj.name}' has 0 vertices (Outside Mode='Delete' may have trimmed all points).",
            )

        target_world = eval_source.matrix_world.copy()

        if self.keep_flat_copy:
            baked_mesh.name = f"{source_obj.name}_Baked_Mesh"
            baked_obj = bpy.data.objects.new(f"{source_obj.name}_Baked", baked_mesh)
            col = source_obj.users_collection[0] if source_obj.users_collection else context.scene.collection
            col.objects.link(baked_obj)
            baked_obj.matrix_world = target_world

            if context.mode != 'OBJECT' and bpy.ops.object.mode_set.poll():
                bpy.ops.object.mode_set(mode='OBJECT')
            for o in context.selected_objects:
                o.select_set(False)
            baked_obj.select_set(True)
            context.view_layer.objects.active = baked_obj
            out_name = baked_obj.name
        else:
            if props.dual_live_view:
                props.dual_live_view = False
            _remove_live_preview(source_obj, context.scene)
            src_mod = source_obj.modifiers.get(MODIFIER_NAME)
            if src_mod is not None:
                source_obj.modifiers.remove(src_mod)

            old_mesh = source_obj.data
            baked_mesh.name = f"{source_obj.name}_Mesh"
            source_obj.data = baked_mesh
            source_obj.matrix_world = target_world
            props.is_projected = False
            if old_mesh is not None and old_mesh.users == 0:
                bpy.data.meshes.remove(old_mesh)
            out_name = source_obj.name

        _tag_redraw_view3d()
        log_diag("INFO", "BakeProjection", f"Baked '{out_name}' ({baked_verts} verts).", print_console=False)
        if baked_verts == 0:
            self.report({'WARNING'}, f"Baked '{out_name}' with 0 vertices!")
        else:
            self.report({'INFO'}, f"Baked '{out_name}' ({baked_verts} verts).")
        return {'FINISHED'}


class MODO_UVT_OT_reset_transform_params(bpy.types.Operator):
    bl_idname = "modo_uvt.reset_transform_params"
    bl_label = "Reset UV Params"
    bl_description = "Reset U/V offset, rotation, scale, pivot and Z offsets to defaults"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        source_obj = _resolve_active_projected_source(context)
        if source_obj is None:
            msg = "No active projected object selected."
            log_diag("WARNING", "ResetParams", msg)
            self.report({'WARNING'}, msg)
            return {'CANCELLED'}

        props = source_obj.modo_uv_props
        global _SYNC_LOCK
        _SYNC_LOCK = True
        try:
            props.u_offset = 0.0
            props.v_offset = 0.0
            props.uv_rotate = 0.0
            props.pivot_u = 0.5
            props.pivot_v = 0.5
            props.u_scale = 1.0
            props.v_scale = 1.0
            props.z_scale = 1.0
            props.z_offset = 0.0
        finally:
            _SYNC_LOCK = False
        sync_projection_modifier(source_obj, context)
        self.report({'INFO'}, f"Reset UV Transform parameters on '{source_obj.name}'.")
        return {'FINISHED'}


class MODO_UVT_OT_clear_diagnostics(bpy.types.Operator):
    bl_idname = "modo_uvt.clear_diagnostics"
    bl_label = "Clear Log & Reset Overlay"
    bl_description = "Clear diagnostic messages and re-enable GPU overlay if an error paused it"
    bl_options = {'REGISTER'}

    def execute(self, _context):
        clear_diagnostics()
        _tag_redraw_view3d()
        self.report({'INFO'}, "Diagnostics cleared.")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# UI Panel & Context Menu
# ---------------------------------------------------------------------------

class MODO_UVT_PT_main(bpy.types.Panel):
    bl_label = "UV Transform"
    bl_idname = "MODO_UVT_PT_main"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "MODO"

    def draw_header(self, context):
        iv = _icon()
        if iv:
            self.layout.label(text="", icon_value=iv)

    def draw(self, context):
        layout = self.layout
        settings = getattr(context.scene, "modo_uv_transform", None)
        if settings is None:
            layout.label(text="Scene property missing!", icon='ERROR')
            return

        if _OVERLAY_ERROR is not None:
            err_box = layout.box()
            err_box.alert = True
            err_box.label(text=_OVERLAY_ERROR, icon='ERROR')
            err_box.operator(MODO_UVT_OT_clear_diagnostics.bl_idname, text="Reset Overlay", icon='FILE_REFRESH')

        # 1. Target & UV Selection
        box = layout.box()
        box.label(text="1. Target & UV Layout", icon='UV')
        row = box.row(align=True)
        row.prop(settings, "target_object", text="")
        row.operator(MODO_UVT_OT_set_active_as_target.bl_idname, text="Active", icon='EYEDROPPER')

        target = settings.target_object
        if target is not None:
            col = box.column(align=True)
            col.prop(settings, "uv_map_name")
            col.prop(settings, "filter_mode")
            if settings.filter_mode == 'MATERIAL':
                col.prop(settings, "material_index")
            elif settings.filter_mode == 'VGROUP':
                col.prop(settings, "vgroup_name")
            col.prop(settings, "use_evaluated_mesh")
        else:
            box.label(text="Select a Target mesh or click Active.", icon='INFO')

        guide = find_guide_for_target(target)
        btn_row = layout.row()
        btn_row.scale_y = 1.4
        btn_label = "Refresh UV Guide (0..1)" if guide is not None else "Generate UV Guide (0..1)"
        btn_row.operator(MODO_UVT_OT_create_or_refresh_guide.bl_idname, text=btn_label, icon='MOD_UVPROJECT')

        # 2. Guide Plate Controls & Stats
        if guide is not None:
            gbox = layout.box()
            header = gbox.row(align=True)
            header.label(text=f"2. Guide: {guide.name}", icon='MESH_GRID')

            act_row = gbox.row(align=True)
            act_row.operator(MODO_UVT_OT_frame_uv_guide.bl_idname, icon='VIEW_ORTHO')
            act_row.prop(settings, "guide_locked", text="", icon='LOCKED' if settings.guide_locked else 'UNLOCKED')
            act_row.operator(MODO_UVT_OT_remove_guide.bl_idname, text="", icon='TRASH')

            disp_col = gbox.column(align=True)
            disp_col.prop(settings, "guide_display_mode")
            disp_col.prop(settings, "show_tile_overlay")
            disp_col.prop(settings, "guide_z_offset")

            stats = get_guide_stats(guide)
            if stats is not None:
                sbox = gbox.box()
                s_col = sbox.column(align=True)
                s_col.label(
                    text=f"Faces: {stats.get('faces', 0)}  |  Verts: {stats.get('verts', 0)}  |  Islands: {stats.get('islands', 0)}"
                )
                s_col.label(text=f"UV Map: {stats.get('uv_map', '-')}  |  UDIMs: {stats.get('udims', [])}")

                if stats.get("overlap_warning"):
                    warn = sbox.row()
                    warn.alert = True
                    warn.label(text="Overlapping UVs detected (use filter)", icon='ERROR')

                skipped = stats.get("skipped_nan", 0) + stats.get("skipped_degenerate", 0)
                if skipped > 0:
                    warn = sbox.row()
                    warn.alert = True
                    warn.label(text=f"Skipped {skipped} invalid UV faces", icon='ERROR')

        # 3. Project 3D Mesh
        pbox = layout.box()
        pbox.label(text="3. Project 3D Mesh", icon='MOD_SHRINKWRAP')
        pcol = pbox.column(align=True)
        pcol.scale_y = 1.25
        pcol.operator(MODO_UVT_OT_project_source_to_target.bl_idname, icon='TRACKING_FORWARDS')
        pcol.operator(MODO_UVT_OT_start_from_target.bl_idname, icon='ADD')

        # 4. Active Projection Controls
        proj_src = _resolve_active_projected_source(context)
        if proj_src is not None:
            props = proj_src.modo_uv_props
            abox = layout.box()
            tgt_name = props.target_object.name if props.target_object else "<None>"
            abox.label(text=f"4. {proj_src.name} -> {tgt_name}", icon='MOD_DISPLACE')

            mode_row = abox.row(align=True)
            mode_row.prop(props, "dual_live_view", toggle=True, icon='UV_SYNC_SELECT')
            if not props.dual_live_view:
                mode_row.prop(props, "show_in_editmode", text="Edit Deform", toggle=True, icon='EDITMODE_HLT')

            uv_box = abox.box()
            uv_head = uv_box.row(align=True)
            uv_head.label(text="UV Space", icon='CON_TRANSLIKE')
            uv_head.operator(MODO_UVT_OT_reset_transform_params.bl_idname, text="Reset", icon='LOOP_BACK')
            uv_col = uv_box.column(align=True)
            r = uv_col.row(align=True)
            r.prop(props, "u_offset")
            r.prop(props, "v_offset")
            uv_col.prop(props, "uv_rotate")
            r = uv_col.row(align=True)
            r.prop(props, "u_scale")
            r.prop(props, "v_scale")
            r = uv_col.row(align=True)
            r.prop(props, "pivot_u")
            r.prop(props, "pivot_v")

            tile_box = abox.box()
            tile_box.label(text="Tiling & Borders", icon='GRID')
            tile_col = tile_box.column(align=True)
            tile_col.prop(props, "wrap_uv")
            tile_col.prop(props, "outside_mode")

            z_box = abox.box()
            z_box.label(text="Thickness & Quality", icon='NORMALS_FACE')
            z_col = z_box.column(align=True)
            z_col.prop(props, "z_mode")
            r = z_col.row(align=True)
            r.prop(props, "z_scale")
            r.prop(props, "z_offset")
            r = z_col.row(align=True)
            r.prop(props, "normal_smooth")
            r.prop(props, "pre_subdivide")

            tf_box = abox.box()
            tf_box.label(text="Target & Filter", icon='OBJECT_DATA')
            tf_col = tf_box.column(align=True)
            tf_col.prop(props, "target_object", text="Target")
            if props.target_object is not None and props.target_object.data is not None:
                tf_col.prop_search(props, "uv_map_name", props.target_object.data, "uv_layers", text="UV Map")
            else:
                tf_col.prop(props, "uv_map_name")
            tf_col.prop(props, "filter_mode")
            if props.filter_mode == 'MATERIAL':
                tf_col.prop(props, "material_index")
            elif props.filter_mode == 'VGROUP':
                if props.target_object is not None:
                    tf_col.prop_search(props, "vgroup_name", props.target_object, "vertex_groups", text="Vertex Group")
                else:
                    tf_col.prop(props, "vgroup_name")

            bake_row = abox.row(align=True)
            bake_row.scale_y = 1.25
            op_keep = bake_row.operator(MODO_UVT_OT_bake_projection.bl_idname, text="Bake (Keep Flat)", icon='DUPLICATE')
            op_keep.keep_flat_copy = True
            op_repl = bake_row.operator(MODO_UVT_OT_bake_projection.bl_idname, text="Bake & Replace", icon='CHECKMARK')
            op_repl.keep_flat_copy = False

        # 5. Diagnostics Drawer
        dbox = layout.box()
        d_head = dbox.row(align=True)
        err_count = sum(1 for d in _DIAGNOSTICS if d["level"] == "ERROR")
        warn_count = sum(1 for d in _DIAGNOSTICS if d["level"] == "WARNING")
        diag_label = f"Diagnostics ({len(_DIAGNOSTICS)})"
        if err_count or warn_count:
            diag_label += f" [E:{err_count} W:{warn_count}]"
        d_head.prop(
            settings,
            "show_diagnostics",
            text=diag_label,
            icon='TRIA_DOWN' if settings.show_diagnostics else 'TRIA_RIGHT',
            emboss=False,
        )
        d_head.operator(MODO_UVT_OT_clear_diagnostics.bl_idname, text="", icon='X')

        if settings.show_diagnostics:
            if not _DIAGNOSTICS:
                dbox.label(text="No diagnostic entries.", icon='CHECKMARK')
            else:
                log_col = dbox.column(align=True)
                for entry in reversed(_DIAGNOSTICS[-8:]):
                    row = log_col.row()
                    if entry["level"] == "ERROR":
                        row.alert = True
                        ico = 'ERROR'
                    elif entry["level"] == "WARNING":
                        ico = 'INFO'
                    else:
                        ico = 'DOT'
                    row.label(text=f"[{entry['time']}] {entry['source']}: {entry['message']}", icon=ico)


def _draw_object_context_menu(self, context) -> None:
    obj = context.active_object
    if obj is not None and obj.type == 'MESH' and obj.get(ROLE_KEY) not in {ROLE_GUIDE, ROLE_LIVE}:
        layout = self.layout
        layout.separator()
        layout.operator(
            MODO_UVT_OT_create_or_refresh_guide.bl_idname,
            text="MODO: Generate UV Guide (0..1)",
            icon='MOD_UVPROJECT',
        )
        layout.operator(
            MODO_UVT_OT_project_source_to_target.bl_idname,
            text="MODO: Project Selected -> Target",
            icon='TRACKING_FORWARDS',
        )
        layout.operator(
            MODO_UVT_OT_start_from_target.bl_idname,
            text="MODO: Start UV Transform from Target",
            icon='ADD',
        )


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

classes = (
    MODO_UVT_Preferences,
    MODO_UVT_Settings,
    MODO_UVT_ObjectProps,
    MODO_UVT_OT_set_active_as_target,
    MODO_UVT_OT_create_or_refresh_guide,
    MODO_UVT_OT_frame_uv_guide,
    MODO_UVT_OT_remove_guide,
    MODO_UVT_OT_project_source_to_target,
    MODO_UVT_OT_start_from_target,
    MODO_UVT_OT_bake_projection,
    MODO_UVT_OT_reset_transform_params,
    MODO_UVT_OT_clear_diagnostics,
    MODO_UVT_PT_main,
)


def register():
    _icon()
    for cls in classes:
        bpy.utils.register_class(cls)

    prefs = get_prefs()
    if prefs is not None:
        cat = (prefs.panel_category or "MODO").strip() or "MODO"
        if cat != MODO_UVT_PT_main.bl_category:
            bpy.utils.unregister_class(MODO_UVT_PT_main)
            MODO_UVT_PT_main.bl_category = cat
            bpy.utils.register_class(MODO_UVT_PT_main)

    bpy.types.Scene.modo_uv_transform = bpy.props.PointerProperty(type=MODO_UVT_Settings)
    bpy.types.Object.modo_uv_props = bpy.props.PointerProperty(type=MODO_UVT_ObjectProps)
    bpy.types.VIEW3D_MT_object_context_menu.append(_draw_object_context_menu)
    _register_draw_handlers()


def unregister():
    global _preview
    _unregister_draw_handlers()

    try:
        bpy.types.VIEW3D_MT_object_context_menu.remove(_draw_object_context_menu)
    except Exception as exc:
        log_diag("WARNING", "Unregister", f"Context menu removal notice: {exc}")

    if hasattr(bpy.types.Object, "modo_uv_props"):
        del bpy.types.Object.modo_uv_props
    if hasattr(bpy.types.Scene, "modo_uv_transform"):
        del bpy.types.Scene.modo_uv_transform

    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except Exception as exc:
            log_diag("WARNING", "Unregister", f"Failed to unregister {cls.__name__}: {exc}")

    _ENUM_CACHE.clear()
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None


if __name__ == "__main__":
    register()
