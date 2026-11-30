bl_info = {
    "name": "Mesh Prep Kit",
    "author": "Michele Faccoli, Andrea",
    "version": (2, 0, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Sidebar (N) > Mesh Prep",
    "description": "Cleanup and CAD prep in one panel: merge, loose/holes, tris and n-gons to quads, normals, materials, origin, UV scale.",
    "category": "Mesh",
}

import math
import os

import bpy
import bmesh
import mathutils
import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed
from bpy.types import Operator, Panel, AddonPreferences
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty

# ==============================================================================
# 0. CUSTOM ICON
# ==============================================================================

_ICON_PATH = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
_preview = None


def _icon():
    """Return the custom icon id, or 0 when the icon is unavailable (background mode)."""
    global _preview
    if _preview is None:
        if not os.path.isfile(_ICON_PATH):
            return 0
        try:
            _preview = bpy.utils.previews.new()
            _preview.load("main", _ICON_PATH, 'IMAGE')
        except Exception:
            _preview = None
            return 0
    return _preview["main"].icon_id if "main" in _preview else 0


# ==============================================================================
# 1. MODE / SELECTION HELPERS
# ==============================================================================

def _active_mesh(context=None):
    context = context or bpy.context
    obj = context.view_layer.objects.active
    return obj if obj and obj.type == 'MESH' else None


def _selected_meshes(context):
    return [o for o in context.selected_objects if o.type == 'MESH']


def _ensure_edit(obj):
    if bpy.context.object != obj:
        bpy.context.view_layer.objects.active = obj
    if obj.mode != 'EDIT':
        bpy.ops.object.mode_set(mode='EDIT')


def _ensure_object(obj=None):
    if obj and bpy.context.object != obj:
        bpy.context.view_layer.objects.active = obj
    if bpy.context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')


def _restore_mode(prev_mode):
    """Return to the caller's mode after a cleanup pass (works from Object and Edit Mode)."""
    if not prev_mode or bpy.context.mode == prev_mode:
        return
    target = 'EDIT' if prev_mode.startswith('EDIT') else 'OBJECT'
    try:
        bpy.ops.object.mode_set(mode=target)
    except Exception:
        pass


class _ModeGuard:
    """Restore the original active object and mode when the block exits."""

    def __init__(self, context):
        self.prev_mode = context.mode
        self.prev_active = context.view_layer.objects.active

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.prev_active and self.prev_active.name in bpy.context.view_layer.objects:
            bpy.context.view_layer.objects.active = self.prev_active
        _restore_mode(self.prev_mode)
        return False


def _objects_for_scope(context, scope, include_hidden=False):
    if scope == 'ACTIVE':
        obj = _active_mesh(context)
        return [obj] if obj else []
    if scope == 'SELECTED':
        objs = list(context.selected_objects)
    else:
        objs = list(context.view_layer.objects)
    out = []
    for o in objs:
        if o.type != 'MESH':
            continue
        if not include_hidden:
            try:
                if not o.visible_get():
                    continue
            except Exception:
                pass
        out.append(o)
    return out


# ==============================================================================
# 2. BMESH / DATA HELPERS (single implementation, no mode churn when avoidable)
# ==============================================================================

def _count_state(obj):
    """Return mesh counts & flags. Uses BMesh so boundary edges are counted without entering Edit Mode."""
    me = obj.data
    editing = obj.mode == 'EDIT'
    if editing:
        bm = bmesh.from_edit_mesh(me)
    else:
        bm = bmesh.new()
        bm.from_mesh(me)
    tris = quads = 0
    for f in bm.faces:
        n = len(f.verts)
        if n == 3:
            tris += 1
        elif n == 4:
            quads += 1
    boundary = sum(1 for e in bm.edges if e.is_boundary)
    counts = {
        "verts": len(bm.verts),
        "edges": len(bm.edges),
        "faces": len(bm.faces),
        "tris": tris,
        "quads": quads,
        "boundary": boundary,
    }
    if not editing:
        bm.free()

    counts["mats"] = len(me.materials)
    counts["has_custom"] = bool(getattr(me, "has_custom_normals", False))
    counts["normal_attrs"] = len(_normal_attribute_names(me))
    return counts


def _normal_attribute_names(me):
    names = []
    if not hasattr(me, "attributes"):
        return names
    for attr in me.attributes:
        if attr.is_internal:
            continue
        n = attr.name.lower()
        if ("normal" in n or n.endswith("_nrm")) and attr.data_type == 'FLOAT_VECTOR' \
                and attr.domain in {'POINT', 'CORNER'}:
            names.append(attr.name)
    return names


def _merge_by_distance(obj, dist):
    """Merge vertices closer than dist. Returns the number of removed vertices."""
    _ensure_edit(obj)
    bm = bmesh.from_edit_mesh(obj.data)
    before = len(bm.verts)
    if before:
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=dist)
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
    return before - len(bm.verts)


def _merge_exact_doubles(obj):
    return _merge_by_distance(obj, 0.0)


def _delete_loose(obj):
    """Delete loose vertices/edges via BMesh (selection independent). Returns (edges, verts)."""
    _ensure_edit(obj)
    bm = bmesh.from_edit_mesh(obj.data)
    loose_edges = [e for e in bm.edges if not e.link_faces]
    if loose_edges:
        bmesh.ops.delete(bm, geom=loose_edges, context='EDGES')
    loose_verts = [v for v in bm.verts if not v.link_faces]
    if loose_verts:
        bmesh.ops.delete(bm, geom=loose_verts, context='VERTS')
    if loose_edges or loose_verts:
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
    return len(loose_edges), len(loose_verts)


def _convert_tris_to_quads(obj, max_angle_deg=40.0, only_selected=False, decompose_ngons=False,
                           ngon_angle_deg=65.0, cmp_sharp=True, cmp_uvs=True, cmp_materials=True):
    """Tri→Quad pass (fixed BMesh kwargs for 5.x). Returns (quads_added, tris_removed)."""
    _ensure_edit(obj)
    bm = bmesh.from_edit_mesh(obj.data)
    q0 = sum(1 for f in bm.faces if len(f.verts) == 4)
    t0 = sum(1 for f in bm.faces if len(f.verts) == 3)

    def _scope():
        return [f for f in bm.faces if (f.select if only_selected else True)]

    scope = _scope()
    if not scope:
        return 0, 0

    if decompose_ngons:
        ngons = [f for f in scope if len(f.verts) > 4]
        if ngons:
            bmesh.ops.triangulate(bm, faces=ngons, quad_method='BEAUTY', ngon_method='BEAUTY')
            scope = _scope()

    angle = math.radians(ngon_angle_deg if decompose_ngons else max_angle_deg)
    tris = [f for f in scope if len(f.verts) == 3]
    if tris:
        try:
            bmesh.ops.join_triangles(
                bm, faces=tris,
                angle_face_threshold=angle,
                angle_shape_threshold=angle,
                topology_influence=0.0,
                cmp_seam=False,
                cmp_sharp=bool(cmp_sharp),
                cmp_uvs=bool(cmp_uvs),
                cmp_vcols=False,
                cmp_materials=bool(cmp_materials),
            )
            bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
        except Exception:
            # Fallback to the Blender operator with the real 5.x keyword names.
            try:
                bpy.ops.mesh.tris_convert_to_quads(
                    face_threshold=angle,
                    shape_threshold=angle,
                    topology_influence=0.0,
                    uvs=bool(cmp_uvs),
                    vcols=False,
                    seam=False,
                    sharp=bool(cmp_sharp),
                    materials=bool(cmp_materials),
                    deselect_joined=False,
                )
            except Exception:
                pass

    bm = bmesh.from_edit_mesh(obj.data)
    q1 = sum(1 for f in bm.faces if len(f.verts) == 4)
    t1 = sum(1 for f in bm.faces if len(f.verts) == 3)
    return q1 - q0, t0 - t1


def _fill_boundary_loops(bm, remaining, max_sides):
    """Create an n-gon face per boundary loop that holes_fill skipped (5.x quirk)."""
    visited = set()
    vert_edges = {}
    for e in remaining:
        for v in e.verts:
            vert_edges.setdefault(v, []).append(e)
    for start in remaining:
        if start in visited:
            continue
        loop = [start]
        visited.add(start)
        v = start.verts[1]
        while True:
            nxt = next((e for e in vert_edges.get(v, ()) if e not in visited), None)
            if nxt is None:
                break
            visited.add(nxt)
            loop.append(nxt)
            v = nxt.other_vert(v)
        if max_sides and len(loop) > max_sides:
            continue
        try:
            bmesh.ops.contextual_create(bm, geom=loop)
        except Exception:
            pass


def _fill_holes(obj, max_sides=0, quad_angle_deg=40.0):
    """Fill every boundary loop as a single command: fill -> triangulate -> join to quads.

    holes_fill first (respects max_sides); loops it leaves open get a polygon fill,
    then filled n-gons are triangulated and re-joined into quads. Returns faces added.
    """
    _ensure_edit(obj)
    bm = bmesh.from_edit_mesh(obj.data)
    faces_before = len(bm.faces)
    boundary = [e for e in bm.edges if e.is_boundary]
    if not boundary:
        return 0

    pre_faces = set(bm.faces)
    try:
        bmesh.ops.holes_fill(bm, edges=boundary, sides=max_sides)
    except Exception:
        pass
    remaining = [e for e in bm.edges if e.is_boundary]
    if remaining:
        _fill_boundary_loops(bm, remaining, max_sides)
    new_faces = [f for f in bm.faces if f not in pre_faces]

    if new_faces:
        # holes_fill can fill a loop with flipped winding: re-orient new faces
        # against the summed normals of their existing neighbours.
        try:
            bm.normal_update()
            new_set = set(new_faces)
            for f in new_faces:
                ref = mathutils.Vector((0.0, 0.0, 0.0))
                n = 0
                for e in f.edges:
                    for g in e.link_faces:
                        if g is not f and g not in new_set:
                            ref += g.normal
                            n += 1
                if n and f.normal.dot(ref) < 0.0:
                    f.normal_flip()
        except Exception:
            pass

    # Fan-triangulate filled n-gons (bmesh triangulate only offers
    # BEAUTY/EAR_CLIP, which split a regular hexagon into 1 big triangle +
    # 3 corners that cannot fully pair). A fan chains the triangles so
    # adjacent pairs share one edge; dissolving that edge yields quads
    # deterministically (join_triangles pairing is unreliable here).
    angle_cos = math.cos(math.radians(quad_angle_deg))
    for f in [f for f in new_faces if len(f.verts) > 4]:
        vs = list(f.verts)
        try:
            # fan from the vertex nearest the centroid for better shapes
            cx = sum(v.co.x for v in vs) / len(vs)
            cy = sum(v.co.y for v in vs) / len(vs)
            cz = sum(v.co.z for v in vs) / len(vs)
            v0 = min(vs, key=lambda v: (v.co.x - cx) ** 2 + (v.co.y - cy) ** 2 + (v.co.z - cz) ** 2)
            i0 = vs.index(v0)
            vs = vs[i0:] + vs[:i0]
        except Exception:
            pass
        bm.faces.remove(f)
        fan = []
        for i in range(1, len(vs) - 1):
            try:
                fan.append(bm.faces.new((vs[0], vs[i], vs[i + 1])))
            except Exception:
                pass
        for k in range(0, len(fan) - 1, 2):
            t1, t2 = fan[k], fan[k + 1]
            try:
                shared = set(t1.edges) & set(t2.edges)
                if len(shared) != 1:
                    continue
                e = next(iter(shared))
                if len(e.link_faces) != 2:
                    continue
                a, b = e.link_faces
                bm.normal_update()
                if a.normal.dot(b.normal) >= angle_cos:
                    bmesh.ops.dissolve_edges(bm, edges=[e], use_verts=False)
            except Exception:
                pass
    bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
    return len(bm.faces) - faces_before


def _fix_normals(obj, inside=False):
    """Recalculate consistent (outward by default) face normals."""
    _ensure_edit(obj)
    try:
        bpy.ops.mesh.normals_make_consistent(inside=inside)
    except Exception:
        pass
    bm = bmesh.from_edit_mesh(obj.data)
    try:
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
    except Exception:
        pass


def _remove_empty_material_slots(obj):
    """Pure data-API slot compaction with material_index remap."""
    _ensure_object(obj)
    me = obj.data
    if not len(me.polygons):
        if len(me.materials):
            me.materials.clear()
        return 0

    used_indices = sorted(i for i in set(p.material_index for p in me.polygons) if i < len(me.materials))
    new_mats = [me.materials[i] for i in used_indices]
    removed = len(me.materials) - len(new_mats)

    if not new_mats and len(me.materials):
        new_mats = [me.materials[0]]
        for p in me.polygons:
            p.material_index = 0
        me.materials.clear()
        for m in new_mats:
            me.materials.append(m)
        return max(0, removed - 1)

    remap = {old_i: new_i for new_i, old_i in enumerate(used_indices)}
    # Slots must be rebuilt BEFORE writing indices: clear() resets every index to 0.
    new_indices = [remap.get(p.material_index, 0) for p in me.polygons]

    me.materials.clear()
    for m in new_mats:
        me.materials.append(m)
    for p, idx in zip(me.polygons, new_indices):
        p.material_index = idx

    return removed


def _clear_custom_normals(obj, remove_attributes=True):
    """Clear stored split normals via the data API (+ optional normal-like attribute strip)."""
    _ensure_object(obj)
    me = obj.data
    cleared_split = False
    try:
        if me.has_custom_normals:
            me.normals_split_custom_set(None)
            cleared_split = True
    except Exception:
        _ensure_edit(obj)
        try:
            bpy.ops.mesh.customdata_custom_splitnormals_clear()
            cleared_split = True
        except Exception:
            pass
        _ensure_object(obj)

    if hasattr(me, "use_auto_smooth"):
        me.use_auto_smooth = False

    removed_attrs = 0
    if remove_attributes:
        for name in _normal_attribute_names(me):
            try:
                me.attributes.remove(me.attributes[name])
                removed_attrs += 1
            except Exception:
                pass

    return cleared_split, removed_attrs


def _add_smooth_by_angle(obj):
    """Add the 30° Smooth by Angle geometry-nodes modifier (fails silently headless)."""
    if any(m.type == 'NODES' and "Smooth by Angle" in m.name for m in obj.modifiers):
        return False
    try:
        _ensure_object(obj)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.modifier_add_node_group(
            asset_library_type='ESSENTIALS',
            asset_library_identifier="",
            relative_asset_identifier=r"geometry_nodes\smooth_by_angle.blend\NodeTree\Smooth by Angle",
        )
        return True
    except Exception:
        return False


def _origin_to_geometry(obj, center_type='MEDIAN'):
    prev_selected = list(bpy.context.selected_objects)
    try:
        _ensure_object(obj)
        for o in bpy.context.view_layer.objects:
            if o.select_get():
                o.select_set(False)
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.origin_set(type='ORIGIN_GEOMETRY', center=center_type)
    finally:
        for o in bpy.context.view_layer.objects:
            if o.select_get() and o not in prev_selected:
                o.select_set(False)
        for o in prev_selected:
            if o.name in bpy.context.view_layer.objects:
                o.select_set(True)


def _smart_unwrap(obj, angle_limit, island_margin, overwrite=False):
    if obj.data.uv_layers and not overwrite:
        return False
    _ensure_edit(obj)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.smart_project(
        angle_limit=angle_limit,
        island_margin=island_margin,
        correct_aspect=True,
        scale_to_bounds=False,
    )
    return True


def _align_uv_scale_targets(context, objs, exclude_tags):
    """Stage 11: average island scale across >= 2 eligible meshes. Returns (aligned, excluded)."""
    tags = [t.strip().lower() for t in exclude_tags.split(",") if t.strip()]
    targets, excluded = [], 0
    for o in objs:
        if any(t in o.name.lower() for t in tags):
            excluded += 1
        elif o.data.uv_layers:
            targets.append(o)
    if len(targets) < 2:
        return 0, excluded

    prev_mode = context.mode
    prev_active = context.view_layer.objects.active
    prev_selected = list(context.selected_objects)
    try:
        _ensure_object(prev_active)
        for o in context.view_layer.objects:
            o.select_set(False)
        for o in targets:
            o.select_set(True)
        context.view_layer.objects.active = targets[0]
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.uv.average_islands_scale()
        bpy.ops.object.mode_set(mode='OBJECT')
    except Exception:
        pass
    finally:
        for o in context.view_layer.objects:
            o.select_set(False)
        for o in prev_selected:
            if o.name in context.view_layer.objects:
                o.select_set(True)
        if prev_active and prev_active.name in context.view_layer.objects:
            context.view_layer.objects.active = prev_active
        _restore_mode(prev_mode)
    return len(targets), excluded


def _reset_material_pbr(mat):
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links

    out_node = next((n for n in nodes if n.type == 'OUTPUT_MATERIAL'), None)
    if not out_node:
        out_node = nodes.new(type='ShaderNodeOutputMaterial')

    bsdf = next((n for n in nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if not bsdf:
        bsdf = nodes.new(type='ShaderNodeBsdfPrincipled')

    for n in list(nodes):
        if n not in (out_node, bsdf):
            nodes.remove(n)

    for inp in bsdf.inputs:
        for link in list(inp.links):
            links.remove(link)

    if "Base Color" in bsdf.inputs:
        bsdf.inputs["Base Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    if "Metallic" in bsdf.inputs:
        bsdf.inputs["Metallic"].default_value = 0.0
    if "Roughness" in bsdf.inputs:
        bsdf.inputs["Roughness"].default_value = 0.5
    if "Alpha" in bsdf.inputs:
        bsdf.inputs["Alpha"].default_value = 1.0
    for t in ("Transmission", "Transmission Weight"):
        if t in bsdf.inputs:
            bsdf.inputs[t].default_value = 0.0

    surf_in = out_node.inputs.get("Surface", out_node.inputs[0])
    bsdf_out = bsdf.outputs.get("BSDF", bsdf.outputs[0])
    if not any(link.from_socket == bsdf_out and link.to_socket == surf_in for link in links):
        links.new(bsdf_out, surf_in)


def _assign_clean_material(obj, suffix, reset_pbr, targets=None):
    """Assign one <Name><suffix> material, reusing an existing one instead of piling up .001 copies."""
    targets = targets or [obj]
    name = f"{obj.name}{suffix}"
    mat = bpy.data.materials.get(name)
    if mat is not None:
        used_elsewhere = [
            o for o in bpy.data.objects
            if o.type == 'MESH' and o not in targets
            and any(s.material is mat for s in o.material_slots)
        ]
        if used_elsewhere:
            mat = mat.copy()
            mat.name = name
    if mat is None:
        mat = bpy.data.materials.new(name=name)

    mat.use_nodes = True
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    if reset_pbr and mat.node_tree:
        _reset_material_pbr(mat)
    return mat


# ==============================================================================
# 3. PREFERENCES
# ==============================================================================

class _Defaults:
    """Fallback values used when the addon preferences are not reachable."""

    merge_distance = 0.0001
    merge_use_exact = False
    tri_to_quad_angle = 40.0
    ngon_quad_angle = 65.0
    fill_holes_sides = 0
    force_inside_normals = False
    clear_custom_normals = True
    clear_normal_attributes = True
    add_smooth_by_angle = True
    recalc_outside_normals = True
    unwrap_angle_limit = math.radians(66.0)
    unwrap_island_margin = 0.002
    unwrap_overwrite_uvs = False
    uv_exclude_tags = "padprint, rpet, rpert, antibacterial, postconsumo, logo"
    material_suffix = "-mats"
    material_reset_pbr = True
    origin_center_type = 'MEDIAN'
    quick_include_cad_extras = False
    quick_scope = 'ACTIVE'
    show_recap = True
    tris_only_selected = False
    tris_decompose_ngons = False


def _prefs(context):
    addon = context.preferences.addons.get(__name__)
    if addon and addon.preferences:
        return addon.preferences
    return _Defaults


class MESHPREP_Prefs(AddonPreferences):
    bl_idname = __name__

    merge_distance: FloatProperty(
        name="Merge Distance",
        description="Distance for Merge by Distance (same as the merge operator's threshold)",
        default=0.0001, min=0.0, soft_max=0.1, precision=6, unit='LENGTH',
    )
    merge_use_exact: BoolProperty(
        name="Default to Exact Doubles",
        description="Pre-fill Merge by Distance with exact (distance 0) merging",
        default=False,
    )
    tri_to_quad_angle: FloatProperty(
        name="Tri to Quad Max Angle",
        description="Maximum angle between two triangles still merged into a quad",
        default=40.0, min=0.0, max=180.0,
    )
    ngon_quad_angle: FloatProperty(
        name="N-gon Decompose Angle",
        description="Angle used when N-gons are decomposed before the quad pass (65 degrees)",
        default=65.0, min=0.0, max=180.0,
    )
    fill_holes_sides: IntProperty(
        name="Fill Holes Max Sides",
        description="Maximum number of sides of a hole to fill (0 = no limit)",
        default=0, min=0, max=64,
    )
    force_inside_normals: BoolProperty(
        name="Force Inside Normals",
        description="Recalculate normals pointing inward instead of outward",
        default=False,
    )
    clear_custom_normals: BoolProperty(
        name="Clear Stored Vertex Normals",
        description="Clear split custom normals during Quick Clean",
        default=True,
    )
    clear_normal_attributes: BoolProperty(
        name="Also Remove Normal Attributes",
        description="Delete vector attributes that look like stored normal maps",
        default=True,
    )
    add_smooth_by_angle: BoolProperty(
        name="Add Smooth by Angle",
        description="Add a 30 degrees Smooth by Angle modifier after clearing stored normals",
        default=True,
    )
    recalc_outside_normals: BoolProperty(
        name="Recalculate Outside",
        description="Recalculate normals outward when clearing stored vertex normals",
        default=True,
    )
    unwrap_angle_limit: FloatProperty(
        name="Unwrap Angle Limit",
        description="Angle above which seams are created between UV islands",
        default=math.radians(66.0), subtype='ANGLE',
    )
    unwrap_island_margin: FloatProperty(
        name="Unwrap Island Margin",
        description="Space left between UV islands",
        default=0.002, min=0.0, max=0.1,
    )
    unwrap_overwrite_uvs: BoolProperty(
        name="Overwrite Existing UVs",
        description="Re-unwrap objects that already have UV maps during Quick Clean",
        default=False,
    )
    uv_exclude_tags: StringProperty(
        name="UV Exclude Keywords",
        description="Comma-separated keywords: objects whose name contains one are excluded from UV scale alignment",
        default="padprint, rpet, rpert, antibacterial, postconsumo, logo",
    )
    material_suffix: StringProperty(
        name="Material Suffix",
        description="Suffix appended to the mesh name to build the material name",
        default="-mats",
    )
    material_reset_pbr: BoolProperty(
        name="Standard White PBR",
        description="Reset the shader to a plain white Principled BSDF (0.5 roughness, 0 metallic)",
        default=True,
    )
    origin_center_type: EnumProperty(
        name="Origin Center",
        items=[
            ('MEDIAN', "Median (Center of Mass)", "Median point of the mesh vertices"),
            ('BOUNDS', "Bounding Box (Bounds)", "Geometric center of the bounding box"),
        ],
        default='MEDIAN',
    )
    quick_include_cad_extras: BoolProperty(
        name="Include CAD Extras",
        description="Also run origin to geometry, smart unwrap, UV scale alignment and material assignment",
        default=False,
    )
    quick_scope: EnumProperty(
        name="Quick Clean Scope",
        items=[
            ('ACTIVE', "Active", "Clean the active mesh only"),
            ('SELECTED', "Selected", "Clean every selected mesh"),
            ('SCENE', "Scene", "Clean every mesh in the view layer"),
        ],
        default='ACTIVE',
    )
    show_recap: BoolProperty(
        name="Show Recap",
        description="Show the Quick Clean recap popup when the run finishes",
        default=True,
    )
    tris_only_selected: BoolProperty(
        name="Only Selection",
        description="Restrict the tri to quad conversion to the selected faces (Edit Mode)",
        default=False,
    )
    tris_decompose_ngons: BoolProperty(
        name="Decompose N-gons",
        description="Triangulate N-gons before the quad pass",
        default=False,
    )
    legacy_migrated: BoolProperty(
        name="Legacy Preferences Migrated",
        description="Internal flag: mesh_cleaner_plus values were already imported once",
        default=False,
        options={'HIDDEN'},
    )

    def draw(self, context):
        layout = self.layout

        col = layout.column(align=True)
        col.label(text="Defaults", icon='PREFERENCES')
        col.prop(self, "merge_distance")
        col.prop(self, "merge_use_exact")
        col.prop(self, "tri_to_quad_angle")
        col.prop(self, "ngon_quad_angle")
        col.prop(self, "fill_holes_sides")

        col = layout.column(align=True)
        col.label(text="Normals", icon='NORMALS_FACE')
        col.prop(self, "force_inside_normals")
        col.prop(self, "clear_custom_normals")
        col.prop(self, "clear_normal_attributes")
        col.prop(self, "add_smooth_by_angle")
        col.prop(self, "recalc_outside_normals")

        col = layout.column(align=True)
        col.label(text="CAD Prep (UV / Materials / Origin)", icon='UV')
        col.prop(self, "unwrap_angle_limit")
        col.prop(self, "unwrap_island_margin")
        col.prop(self, "unwrap_overwrite_uvs")
        col.prop(self, "uv_exclude_tags")
        col.prop(self, "material_suffix")
        col.prop(self, "material_reset_pbr")
        col.prop(self, "origin_center_type")

        col = layout.column(align=True)
        col.label(text="Quick Clean", icon='SHADERFX')
        col.prop(self, "quick_scope")
        col.prop(self, "quick_include_cad_extras")
        col.prop(self, "show_recap")


def _migrate_legacy_prefs():
    """One-shot, silent copy of mesh_cleaner_plus stored values into this addon's defaults."""
    try:
        addon = bpy.context.preferences.addons.get(__name__)
        prefs = addon.preferences if addon else None
        if prefs is None or prefs.legacy_migrated:
            return
        legacy = bpy.context.preferences.addons.get("mesh_cleaner_plus")
        src = legacy.preferences if legacy else None
        if src is not None:
            for key in ("merge_distance", "tri_to_quad_angle", "fill_holes_sides",
                        "force_inside_normals", "clear_custom_normals"):
                if hasattr(src, key):
                    try:
                        setattr(prefs, key, getattr(src, key))
                    except Exception:
                        pass
        prefs.legacy_migrated = True
    except Exception:
        pass


# ==============================================================================
# 4. QUICK CLEAN PIPELINE (canonical order — see README)
# ==============================================================================

def _clean_chain(obj, prefs, cad_extras=False):
    """Per-object stages 1-8 (+ 9 origin and 10 unwrap when cad_extras is set).

    Order is fixed: merge → exact merge → loose → tris→quads → holes → normals →
    clear stored normals → empty material slots. Material assignment and UV scale
    alignment run afterwards at operator level (stages 11-12) so assign_mats is last.
    """
    stats = {"name": obj.name}
    _ensure_object(obj)
    context = bpy.context
    context.view_layer.objects.active = obj

    stats["merged_by_distance"] = _merge_by_distance(obj, prefs.merge_distance)
    stats["merged_exact"] = _merge_exact_doubles(obj)
    lv, le = _delete_loose(obj)
    stats["loose_verts_removed"] = lv
    stats["loose_edges_removed"] = le

    stats["quads_added"], stats["tris_removed"] = _convert_tris_to_quads(
        obj, prefs.tri_to_quad_angle,
        cmp_sharp=True, cmp_uvs=True, cmp_materials=True,
    )

    stats["faces_added_by_fill"] = _fill_holes(obj, prefs.fill_holes_sides, prefs.tri_to_quad_angle)

    _fix_normals(obj, inside=prefs.force_inside_normals)

    cleared_split = False
    removed_attrs = 0
    smooth_added = False
    if prefs.clear_custom_normals:
        cleared_split, removed_attrs = _clear_custom_normals(obj, prefs.clear_normal_attributes)
        if prefs.add_smooth_by_angle:
            smooth_added = _add_smooth_by_angle(obj)
    stats["cleared_custom_normals"] = bool(cleared_split)
    stats["normal_attrs_removed"] = int(removed_attrs)
    stats["smooth_by_angle_added"] = bool(smooth_added)

    stats["material_slots_removed"] = _remove_empty_material_slots(obj)

    if cad_extras:
        try:
            _origin_to_geometry(obj, prefs.origin_center_type)
            stats["origin_moved"] = True
        except Exception:
            stats["origin_moved"] = False
        try:
            stats["unwrapped"] = bool(_smart_unwrap(
                obj, prefs.unwrap_angle_limit, prefs.unwrap_island_margin,
                prefs.unwrap_overwrite_uvs))
        except Exception:
            stats["unwrapped"] = False

    _ensure_object(obj)
    final = _count_state(obj)
    stats["final_faces"] = final["faces"]
    stats["final_verts"] = final["verts"]
    return stats


def _format_report(per_object_stats):
    totals = {
        "merged": 0, "loose_verts": 0, "loose_edges": 0, "quads_added": 0,
        "tris_removed": 0, "faces_added_by_fill": 0, "cleared_normals": 0,
        "normal_attrs_removed": 0, "material_slots_removed": 0,
    }
    lines = ["Quick Clean Recap", ""]
    for s in per_object_stats:
        merged_total = max(0, s.get("merged_by_distance", 0)) + max(0, s.get("merged_exact", 0))
        totals["merged"] += merged_total
        totals["loose_verts"] += max(0, s.get("loose_verts_removed", 0))
        totals["loose_edges"] += max(0, s.get("loose_edges_removed", 0))
        totals["quads_added"] += max(0, s.get("quads_added", 0))
        totals["tris_removed"] += max(0, s.get("tris_removed", 0))
        totals["faces_added_by_fill"] += max(0, s.get("faces_added_by_fill", 0))
        totals["cleared_normals"] += 1 if s.get("cleared_custom_normals") else 0
        totals["normal_attrs_removed"] += max(0, s.get("normal_attrs_removed", 0))
        totals["material_slots_removed"] += max(0, s.get("material_slots_removed", 0))
        lines.append(
            f"- {s['name']}: merged {merged_total}, loose V/E "
            f"{s.get('loose_verts_removed', 0)}/{s.get('loose_edges_removed', 0)}, "
            f"+quads {s.get('quads_added', 0)}, -tris {s.get('tris_removed', 0)}, "
            f"+faces(fill) {s.get('faces_added_by_fill', 0)}, "
            f"removed normal attrs {s.get('normal_attrs_removed', 0)}, "
            f"removed mat slots {s.get('material_slots_removed', 0)}"
        )
    lines.append("")
    lines.append("Totals")
    lines.append(f"- Merged vertices: {totals['merged']}")
    lines.append(f"- Loose removed (verts/edges): {totals['loose_verts']}/{totals['loose_edges']}")
    lines.append(f"- Quads added / Tris removed: {totals['quads_added']} / {totals['tris_removed']}")
    lines.append(f"- Faces added by fill: {totals['faces_added_by_fill']}")
    lines.append(f"- Objects cleared custom normals: {totals['cleared_normals']}")
    lines.append(f"- Normal attributes removed: {totals['normal_attrs_removed']}")
    lines.append(f"- Empty material slots removed: {totals['material_slots_removed']}")
    return lines


_last_recap = ""


def _store_recap(lines, title="Quick Clean Recap"):
    global _last_recap
    _last_recap = "\n".join(lines)
    return title


def _popup_lines(lines, title="Quick Clean Recap"):
    def draw(self, context):
        col = self.layout.column(align=False)
        for ln in lines:
            if ln.strip() == "":
                col.separator()
            else:
                col.label(text=ln)

    # popup_menu needs a real window; it hard-crashes Blender in --background.
    if bpy.app.background or bpy.context.window is None:
        return False
    try:
        bpy.context.window_manager.popup_menu(draw, title=title, icon='INFO')
        return True
    except Exception:
        return False


def _run_quick_clean(operator, context, scope, include_cad_extras, recap, include_hidden=False):
    """Full 12-stage pipeline: per object 1-10, then 11 (UV scale), then 12 (materials)."""
    targets = _objects_for_scope(context, scope, include_hidden)
    if not targets:
        operator.report({'WARNING'}, "No mesh object to clean.")
        return {'CANCELLED'}

    prefs = _prefs(context)
    prev_mode = context.mode
    prev_active = context.view_layer.objects.active
    per_object = []
    cleaned = 0

    for obj in targets:
        try:
            _ensure_object(obj)
            context.view_layer.objects.active = obj
            per_object.append(_clean_chain(obj, prefs, cad_extras=include_cad_extras))
            cleaned += 1
        except Exception as e:
            operator.report({'WARNING'}, f"Skipped {obj.name}: {e}")

    if include_cad_extras and per_object:
        try:
            _align_uv_scale_targets(context, targets, prefs.uv_exclude_tags)
        except Exception:
            pass
        for obj in targets:
            try:
                _ensure_object(obj)
                _assign_clean_material(obj, prefs.material_suffix, prefs.material_reset_pbr, targets)
            except Exception as e:
                operator.report({'WARNING'}, f"Material skipped on {obj.name}: {e}")

    if prev_active and prev_active.name in context.view_layer.objects:
        context.view_layer.objects.active = prev_active
    _restore_mode(prev_mode)

    lines = _format_report(per_object)
    if recap:
        _store_recap(lines)
        _popup_lines(lines)

    operator.report({'INFO'}, f"Quick Clean finished: {cleaned}/{len(targets)} object(s).")
    return {'FINISHED'}


# ==============================================================================
# 5. CANONICAL OPERATORS
# ==============================================================================

class MESHPREP_OT_quick_clean(Operator):
    bl_idname = "mc45.quick_clean_object"
    bl_label = "Quick Clean"
    bl_description = "Run the full cleanup chain on the active mesh, the selection or the whole scene"
    bl_options = {'REGISTER', 'UNDO'}

    scope: EnumProperty(
        name="Scope",
        items=[
            ('ACTIVE', "Active", "Clean the active mesh only"),
            ('SELECTED', "Selected", "Clean every selected mesh"),
            ('SCENE', "Scene", "Clean every mesh in the view layer"),
        ],
        default='ACTIVE',
    )
    include_cad_extras: BoolProperty(
        name="Include CAD Extras",
        description="Also run origin to geometry, smart unwrap, UV scale alignment and material assignment",
        default=False,
    )
    recap: BoolProperty(
        name="Show Recap",
        description="Show the recap popup when the run finishes",
        default=True,
    )
    include_hidden: BoolProperty(
        name="Include Hidden",
        description="Scene scope only: also clean hidden objects",
        default=False,
    )

    def invoke(self, context, event):
        prefs = _prefs(context)
        try:
            props = self.properties
            if not props.is_property_set("scope"):
                self.scope = prefs.quick_scope
            if not props.is_property_set("include_cad_extras"):
                self.include_cad_extras = prefs.quick_include_cad_extras
            if not props.is_property_set("recap"):
                self.recap = prefs.show_recap
        except Exception:
            pass
        return self.execute(context)

    def execute(self, context):
        with _ModeGuard(context):
            return _run_quick_clean(self, context, self.scope,
                                    self.include_cad_extras, self.recap,
                                    self.include_hidden)


class MESHPREP_OT_merge_by_distance(Operator):
    bl_idname = "mc45.remove_doubles_distance"
    bl_label = "Merge by Distance"
    bl_description = "Merge vertices closer than the threshold on every selected mesh"
    bl_options = {'REGISTER', 'UNDO'}

    threshold: FloatProperty(
        name="Threshold Distance",
        description="Maximum distance below which vertices are merged (0.0001 = 0.1 mm)",
        default=0.0001, min=0.0, soft_max=0.1, precision=6, unit='LENGTH',
    )
    distance: FloatProperty(
        name="Threshold Distance (legacy name)",
        description="Deprecated alias of Threshold Distance, kept for mesh_cleaner_plus scripts; "
                    "used only when passed explicitly",
        default=0.0, min=0.0, soft_max=0.1, precision=6, unit='LENGTH',
        options={'HIDDEN'},
    )
    exact: BoolProperty(
        name="Exact Doubles Only",
        description="Merge vertices sharing the exact same position (distance 0)",
        default=False,
    )

    def invoke(self, context, event):
        prefs = _prefs(context)
        try:
            props = self.properties
            if not props.is_property_set("threshold"):
                self.threshold = prefs.merge_distance
            if not props.is_property_set("exact"):
                self.exact = prefs.merge_use_exact
        except Exception:
            pass
        return self.execute(context)

    def execute(self, context):
        objs = _selected_meshes(context) or ([_active_mesh(context)] if _active_mesh(context) else [])
        if not objs:
            self.report({'WARNING'}, "No mesh object selected.")
            return {'CANCELLED'}

        prev_mode = context.mode
        prev_active = context.view_layer.objects.active
        try:
            if self.properties.is_property_set("distance"):
                self.threshold = self.distance
        except Exception:
            pass
        dist = 0.0 if self.exact else self.threshold
        total = 0
        for obj in objs:
            try:
                total += _merge_by_distance(obj, dist)
            except Exception as e:
                self.report({'WARNING'}, f"Skipped {obj.name}: {e}")
        if prev_active and prev_active.name in context.view_layer.objects:
            context.view_layer.objects.active = prev_active
        _restore_mode(prev_mode)

        self.report({'INFO'}, f"Merged {total} vertices below {dist} on {len(objs)} object(s).")
        return {'FINISHED'}


class MESHPREP_OT_delete_loose(Operator):
    bl_idname = "mc45.delete_loose"
    bl_label = "Delete Loose"
    bl_description = "Delete loose vertices and edges not connected to any face"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        objs = _selected_meshes(context) or ([_active_mesh(context)] if _active_mesh(context) else [])
        if not objs:
            self.report({'WARNING'}, "No mesh object selected.")
            return {'CANCELLED'}

        prev_mode = context.mode
        prev_active = context.view_layer.objects.active
        verts = edges = 0
        for obj in objs:
            try:
                le, lv = _delete_loose(obj)
                edges += le
                verts += lv
            except Exception as e:
                self.report({'WARNING'}, f"Skipped {obj.name}: {e}")
        if prev_active and prev_active.name in context.view_layer.objects:
            context.view_layer.objects.active = prev_active
        _restore_mode(prev_mode)

        self.report({'INFO'}, f"Deleted {verts} loose vert(s) and {edges} loose edge(s).")
        return {'FINISHED'}


class MESHPREP_OT_tris_to_quads(Operator):
    bl_idname = "mc45.tris_to_quads"
    bl_label = "Tris to Quads"
    bl_description = "Join adjacent triangles into quads, optionally decomposing N-gons first"
    bl_options = {'REGISTER', 'UNDO'}

    max_angle: FloatProperty(
        name="Max Quad Angle",
        description="Maximum angle between two triangles still merged into a quad",
        default=40.0, min=0.0, max=180.0,
    )
    ngon_angle: FloatProperty(
        name="N-gon Angle",
        description="Angle used for the quad pass after N-gon decomposition (65 degrees)",
        default=65.0, min=0.0, max=180.0,
    )
    only_selected: BoolProperty(
        name="Only Selection",
        description="Convert only the selected faces (requires Edit Mode)",
        default=False,
    )
    decompose_ngons: BoolProperty(
        name="Decompose N-gons",
        description="Triangulate N-gons before the quad pass",
        default=False,
    )
    compare_sharp: BoolProperty(name="Respect Sharp", default=True)
    compare_uvs: BoolProperty(name="Respect UVs/Seams", default=True)
    compare_materials: BoolProperty(name="Respect Materials", default=True)

    def invoke(self, context, event):
        prefs = _prefs(context)
        try:
            props = self.properties
            if not props.is_property_set("max_angle"):
                self.max_angle = prefs.tri_to_quad_angle
            if not props.is_property_set("ngon_angle"):
                self.ngon_angle = prefs.ngon_quad_angle
        except Exception:
            pass
        return self.execute(context)

    def execute(self, context):
        if self.only_selected:
            obj = _active_mesh(context)
            if not obj or context.mode != 'EDIT_MESH':
                self.report({'WARNING'}, "Edit Mode with a face selection is required.")
                return {'CANCELLED'}
            targets = [obj]
        else:
            targets = _selected_meshes(context) or ([_active_mesh(context)] if _active_mesh(context) else [])
        if not targets:
            self.report({'WARNING'}, "No mesh object selected.")
            return {'CANCELLED'}

        prev_mode = context.mode
        prev_active = context.view_layer.objects.active
        quads = tris = 0
        for obj in targets:
            try:
                q, t = _convert_tris_to_quads(
                    obj, self.max_angle,
                    only_selected=self.only_selected,
                    decompose_ngons=self.decompose_ngons,
                    ngon_angle_deg=self.ngon_angle,
                    cmp_sharp=self.compare_sharp,
                    cmp_uvs=self.compare_uvs,
                    cmp_materials=self.compare_materials,
                )
                quads += q
                tris += t
            except Exception as e:
                self.report({'WARNING'}, f"Skipped {obj.name}: {e}")
        if prev_active and prev_active.name in context.view_layer.objects:
            context.view_layer.objects.active = prev_active
        _restore_mode(prev_mode)

        self.report({'INFO'}, f"Tri→Quad: +{quads} quads, -{tris} tris.")
        return {'FINISHED'}


class MESHPREP_OT_fill_holes(Operator):
    bl_idname = "mc45.fill_holes"
    bl_label = "Fill Holes"
    bl_description = "Fill boundary loops (fill, triangulate, join to quads), limited by maximum sides"
    bl_options = {'REGISTER', 'UNDO'}

    max_sides: IntProperty(
        name="Max Sides",
        description="Maximum number of sides of a hole to fill (0 = no limit)",
        default=0, min=0, max=64,
    )

    def invoke(self, context, event):
        prefs = _prefs(context)
        try:
            if not self.properties.is_property_set("max_sides"):
                self.max_sides = prefs.fill_holes_sides
        except Exception:
            pass
        return self.execute(context)

    def execute(self, context):
        objs = _selected_meshes(context) or ([_active_mesh(context)] if _active_mesh(context) else [])
        if not objs:
            self.report({'WARNING'}, "No mesh object selected.")
            return {'CANCELLED'}

        prev_mode = context.mode
        prev_active = context.view_layer.objects.active
        quad_angle = _prefs(context).tri_to_quad_angle
        added = 0
        for obj in objs:
            try:
                added += _fill_holes(obj, self.max_sides, quad_angle)
            except Exception as e:
                self.report({'WARNING'}, f"Skipped {obj.name}: {e}")
        if prev_active and prev_active.name in context.view_layer.objects:
            context.view_layer.objects.active = prev_active
        _restore_mode(prev_mode)

        self.report({'INFO'}, f"Filled {added} face(s) from boundary loops.")
        return {'FINISHED'}


class MESHPREP_OT_fix_normals(Operator):
    bl_idname = "mc45.fix_normals"
    bl_label = "Fix Normals"
    bl_description = "Recalculate face normals so they point consistently outward"
    bl_options = {'REGISTER', 'UNDO'}

    inside: BoolProperty(
        name="Inside",
        description="Recalculate normals pointing inward instead of outward",
        default=False,
    )

    def invoke(self, context, event):
        prefs = _prefs(context)
        try:
            if not self.properties.is_property_set("inside"):
                self.inside = prefs.force_inside_normals
        except Exception:
            pass
        return self.execute(context)

    def execute(self, context):
        objs = _selected_meshes(context) or ([_active_mesh(context)] if _active_mesh(context) else [])
        if not objs:
            self.report({'WARNING'}, "No mesh object selected.")
            return {'CANCELLED'}

        prev_mode = context.mode
        prev_active = context.view_layer.objects.active
        ok = 0
        for obj in objs:
            try:
                _fix_normals(obj, inside=self.inside)
                ok += 1
            except Exception as e:
                self.report({'WARNING'}, f"Skipped {obj.name}: {e}")
        if prev_active and prev_active.name in context.view_layer.objects:
            context.view_layer.objects.active = prev_active
        _restore_mode(prev_mode)

        self.report({'INFO'}, f"Normals made consistent on {ok} object(s).")
        return {'FINISHED'}


class MESHPREP_OT_clear_custom_normals(Operator):
    bl_idname = "mc45.clear_custom_normals"
    bl_label = "Clear Stored Vertex Normals"
    bl_description = "Clear split custom normals and normal-like attributes so shading follows the geometry"
    bl_options = {'REGISTER', 'UNDO'}

    also_remove_attributes: BoolProperty(
        name="Also Remove Normal Attributes",
        description="Delete vector attributes that look like stored normal maps",
        default=True,
    )
    recalc_outside: BoolProperty(
        name="Recalculate Outside",
        description="Recalculate normals pointing outward after clearing",
        default=True,
    )
    add_smooth_by_angle: BoolProperty(
        name="Add Smooth by Angle",
        description="Add a 30 degrees Smooth by Angle modifier",
        default=True,
    )

    def execute(self, context):
        objs = _selected_meshes(context) or ([_active_mesh(context)] if _active_mesh(context) else [])
        if not objs:
            self.report({'WARNING'}, "No mesh object selected.")
            return {'CANCELLED'}

        prev_mode = context.mode
        prev_active = context.view_layer.objects.active
        cleared = attrs = 0
        for obj in objs:
            try:
                if self.recalc_outside:
                    _fix_normals(obj, inside=False)
                ok, removed = _clear_custom_normals(obj, self.also_remove_attributes)
                cleared += 1 if ok else 0
                attrs += removed
                if self.add_smooth_by_angle:
                    _add_smooth_by_angle(obj)
            except Exception as e:
                self.report({'WARNING'}, f"Skipped {obj.name}: {e}")
        if prev_active and prev_active.name in context.view_layer.objects:
            context.view_layer.objects.active = prev_active
        _restore_mode(prev_mode)

        msg = f"Cleared split normals on {cleared}/{len(objs)} object(s)"
        if attrs:
            msg += f"; removed {attrs} normal attribute layer(s)"
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class MESHPREP_OT_remove_empty_material_slots(Operator):
    bl_idname = "mc45.remove_empty_material_slots"
    bl_label = "Remove Empty Material Slots"
    bl_description = "Remove unused material slots and compact face material indices"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        objs = _selected_meshes(context) or ([_active_mesh(context)] if _active_mesh(context) else [])
        if not objs:
            self.report({'WARNING'}, "No mesh object selected.")
            return {'CANCELLED'}

        prev_mode = context.mode
        prev_active = context.view_layer.objects.active
        removed = 0
        for obj in objs:
            try:
                removed += _remove_empty_material_slots(obj)
            except Exception as e:
                self.report({'WARNING'}, f"Skipped {obj.name}: {e}")
        if prev_active and prev_active.name in context.view_layer.objects:
            context.view_layer.objects.active = prev_active
        _restore_mode(prev_mode)

        self.report({'INFO'}, f"Removed {removed} empty/unassigned material slot(s).")
        return {'FINISHED'}


class MESHPREP_OT_show_recap(Operator):
    """Display the last Quick Clean recap in a popup"""

    bl_idname = "mc45.show_recap_popup"
    bl_label = "Show Recap"
    bl_options = {'INTERNAL'}

    report_text: StringProperty(default="")

    def execute(self, context):
        text = self.report_text or _last_recap
        if not text:
            self.report({'INFO'}, "No recap available yet. Run Quick Clean first.")
            return {'FINISHED'}
        _popup_lines(text.split("\n"))
        return {'FINISHED'}


class MESHPREP_OT_origin_to_geometry(Operator):
    bl_idname = "cadprep.origin_to_geometry"
    bl_label = "Origin to Geometry"
    bl_description = "Move the object origin onto its geometry (selected meshes)"
    bl_options = {'REGISTER', 'UNDO'}

    center_type: EnumProperty(
        name="Center Type",
        items=[
            ('MEDIAN', "Median (Center of Mass)", "Median point of the mesh vertices"),
            ('BOUNDS', "Bounding Box (Bounds)", "Geometric center of the bounding box"),
        ],
        default='MEDIAN',
    )

    def execute(self, context):
        objs = _selected_meshes(context) or ([_active_mesh(context)] if _active_mesh(context) else [])
        if not objs:
            self.report({'WARNING'}, "No mesh object selected.")
            return {'CANCELLED'}

        prev_mode = context.mode
        prev_active = context.view_layer.objects.active
        moved = 0
        for obj in objs:
            try:
                _origin_to_geometry(obj, self.center_type)
                moved += 1
            except Exception as e:
                self.report({'WARNING'}, f"Skipped {obj.name}: {e}")
        if prev_active and prev_active.name in context.view_layer.objects:
            context.view_layer.objects.active = prev_active
        _restore_mode(prev_mode)

        self.report({'INFO'}, f"Origin centered on {moved} object(s).")
        return {'FINISHED'}


class MESHPREP_OT_select_ngons(Operator):
    bl_idname = "cadprep.select_ngons"
    bl_label = "Select N-gons"
    bl_description = "Select N-gon faces in Edit Mode (optional even-side filter for cylinders)"
    bl_options = {'REGISTER', 'UNDO'}

    only_even: BoolProperty(
        name="Even Sides Only (Cylinders/Strips)",
        description="Keep only N-gons with an even vertex count, ideal for becoming quads",
        default=True,
    )

    def execute(self, context):
        obj = _active_mesh(context)
        if not obj:
            self.report({'WARNING'}, "No active mesh object.")
            return {'CANCELLED'}

        _ensure_edit(obj)
        bm = bmesh.from_edit_mesh(obj.data)
        bpy.ops.mesh.select_all(action='DESELECT')

        count = 0
        for f in bm.faces:
            n_verts = len(f.verts)
            if n_verts > 4:
                if self.only_even and (n_verts % 2 != 0):
                    continue
                f.select = True
                count += 1

        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
        self.report({'INFO'}, f"Selected {count} N-gon(s).")
        return {'FINISHED'}


class MESHPREP_OT_smart_unwrap(Operator):
    bl_idname = "cadprep.smart_unwrap"
    bl_label = "Smart Unwrap (Hard Surface)"
    bl_description = "Fast auto-unwrap tuned for hard-surface / CAD surfaces"
    bl_options = {'REGISTER', 'UNDO'}

    angle_limit: FloatProperty(
        name="Angle Limit",
        description="Angle above which seams are created between UV islands",
        default=math.radians(66.0), subtype='ANGLE',
    )
    island_margin: FloatProperty(
        name="Island Margin",
        description="Space left between UV islands",
        default=0.002, min=0.0, max=0.1,
    )
    overwrite_existing_uvs: BoolProperty(
        name="Overwrite Existing UVs",
        description="Re-unwrap objects that already have a UV map",
        default=False,
    )

    def execute(self, context):
        objs = _selected_meshes(context) or ([_active_mesh(context)] if _active_mesh(context) else [])
        if not objs:
            self.report({'WARNING'}, "No mesh object selected.")
            return {'CANCELLED'}

        prev_mode = context.mode
        prev_active = context.view_layer.objects.active
        done = skipped = 0
        for obj in objs:
            try:
                if _smart_unwrap(obj, self.angle_limit, self.island_margin,
                                 self.overwrite_existing_uvs):
                    done += 1
                else:
                    skipped += 1
            except Exception as e:
                self.report({'WARNING'}, f"Skipped {obj.name}: {e}")
        if prev_active and prev_active.name in context.view_layer.objects:
            context.view_layer.objects.active = prev_active
        _restore_mode(prev_mode)

        self.report({'INFO'}, f"Smart Unwrap applied to {done} object(s), {skipped} kept existing UVs.")
        return {'FINISHED'}


class MESHPREP_OT_align_uv_scale(Operator):
    bl_idname = "cadprep.align_uv_scale"
    bl_label = "Align UV Scale (Proportional)"
    bl_description = "Uniformly align UV scale across the selected objects (excluding decals/logos)"
    bl_options = {'REGISTER', 'UNDO'}

    exclude_tags: StringProperty(
        name="Exclude Keywords",
        description="Comma-separated keywords to exclude decals/logos (their UVs must not change)",
        default="padprint, rpet, rpert, antibacterial, postconsumo, logo",
    )

    def execute(self, context):
        objs = _selected_meshes(context) or ([_active_mesh(context)] if _active_mesh(context) else [])
        if not objs:
            self.report({'WARNING'}, "No mesh object selected.")
            return {'CANCELLED'}

        aligned, excluded = _align_uv_scale_targets(context, objs, self.exclude_tags)
        if not aligned:
            self.report({'WARNING'}, "No eligible object found (all excluded, without UVs, or fewer than 2 targets).")
            return {'CANCELLED'}

        self.report({'INFO'}, f"UV scale aligned on {aligned} object(s) ({excluded} logo(s) excluded).")
        return {'FINISHED'}


class MESHPREP_OT_assign_mats(Operator):
    bl_idname = "cadprep.assign_mats"
    bl_label = "Assign <Name>-MATS"
    bl_description = "Assign one unique material per mesh (<mesh-name>-MATS) and set a neutral white PBR"
    bl_options = {'REGISTER', 'UNDO'}

    suffix: StringProperty(
        name="Material Suffix",
        description="Suffix appended to the mesh name to build the material name",
        default="-mats",
    )
    clean_pbr_white: BoolProperty(
        name="Standard White PBR (0.5 Roughness, 0 Metallic)",
        description="Reset the shader to a plain white Principled BSDF, no textures and no metallic reflections",
        default=True,
    )

    def execute(self, context):
        objs = _selected_meshes(context) or ([_active_mesh(context)] if _active_mesh(context) else [])
        if not objs:
            self.report({'WARNING'}, "No mesh object selected.")
            return {'CANCELLED'}

        prev_mode = context.mode
        prev_active = context.view_layer.objects.active
        done = 0
        for obj in objs:
            try:
                _assign_clean_material(obj, self.suffix, self.clean_pbr_white, objs)
                done += 1
            except Exception as e:
                self.report({'WARNING'}, f"Skipped {obj.name}: {e}")
        if prev_active and prev_active.name in context.view_layer.objects:
            context.view_layer.objects.active = prev_active
        _restore_mode(prev_mode)

        self.report({'INFO'}, f"Materials assigned and configured on {done} object(s).")
        return {'FINISHED'}


# ==============================================================================
# 6. LEGACY ALIAS CLASSES (idname preservation, not drawn in the panel)
# ==============================================================================

class MESHPREP_OT_legacy_remove_doubles_exact(Operator):
    bl_idname = "mc45.remove_doubles_exact"
    bl_label = "Merge Exact Doubles (legacy)"
    bl_description = "Legacy alias: merge vertices sharing the exact same position (distance 0)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        return bpy.ops.mc45.remove_doubles_distance(threshold=0.0, exact=True)


class MESHPREP_OT_legacy_merge_by_distance(Operator):
    bl_idname = "cadprep.merge_by_distance"
    bl_label = "Merge by Distance (legacy)"
    bl_description = "Legacy alias: merge vertices closer than the threshold on every selected mesh"
    bl_options = {'REGISTER', 'UNDO'}

    threshold: FloatProperty(
        name="Threshold Distance",
        default=0.0001, min=0.0, soft_max=0.1, precision=6, unit='LENGTH',
    )

    def execute(self, context):
        return bpy.ops.mc45.remove_doubles_distance(threshold=self.threshold, exact=False)


class MESHPREP_OT_legacy_ngons_to_quads(Operator):
    bl_idname = "cadprep.ngons_to_quads"
    bl_label = "Convert Selected N-gons to Quads (legacy)"
    bl_description = "Legacy alias: triangulate the selected N-gons and convert them back to quads"
    bl_options = {'REGISTER', 'UNDO'}

    max_angle: FloatProperty(
        name="Max Quad Angle",
        default=65.0, min=0.0, max=180.0,
    )
    compare_sharp: BoolProperty(name="Respect Sharp", default=True)
    compare_uvs: BoolProperty(name="Respect Seam/UV", default=True)

    def execute(self, context):
        return bpy.ops.mc45.tris_to_quads(
            max_angle=self.max_angle,
            ngon_angle=self.max_angle,
            only_selected=True,
            decompose_ngons=True,
            compare_sharp=self.compare_sharp,
            compare_uvs=self.compare_uvs,
            compare_materials=True,
        )


class MESHPREP_OT_legacy_clear_custom_normals(Operator):
    bl_idname = "cadprep.clear_custom_normals"
    bl_label = "Clear Custom Normals (legacy)"
    bl_description = "Legacy alias: clear stored normals, recalculate outside, add Smooth by Angle"
    bl_options = {'REGISTER', 'UNDO'}

    recalc_outside: BoolProperty(name="Recalculate Outside", default=True)
    apply_smooth_by_angle: BoolProperty(name="Add Smooth by Angle", default=True)

    def execute(self, context):
        return bpy.ops.mc45.clear_custom_normals(
            also_remove_attributes=True,
            recalc_outside=self.recalc_outside,
            add_smooth_by_angle=self.apply_smooth_by_angle,
        )


class MESHPREP_OT_legacy_quick_clean_scene(Operator):
    bl_idname = "mc45.quick_clean_scene"
    bl_label = "Scene Quick Clean (legacy)"
    bl_description = "Legacy alias: Quick Clean over the scene (or only the selected meshes)"
    bl_options = {'REGISTER', 'UNDO'}

    only_selected: BoolProperty(
        name="Only Selected Objects",
        default=False,
    )

    def execute(self, context):
        return bpy.ops.mc45.quick_clean_object(
            scope='SELECTED' if self.only_selected else 'SCENE',
            include_cad_extras=False,
            recap=True,
        )


# ==============================================================================
# 7. UI PANEL
# ==============================================================================

class MESHPREP_PT_main_panel(Panel):
    bl_label = "Mesh Prep Kit"
    bl_idname = "MESHPREP_PT_main_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Mesh Prep'

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        layout = self.layout
        prefs = _prefs(context)
        obj = context.view_layer.objects.active
        is_mesh = bool(obj and obj.type == 'MESH')

        row = layout.row()
        row.label(text=obj.name if is_mesh else "Active object must be a mesh",
                  icon='MESH_DATA' if is_mesh else 'INFO')

        # Quick Clean
        box = layout.box()
        box.label(text="Quick Clean", icon='SHADERFX')
        col = box.column(align=True)
        col.prop(prefs, "quick_scope", text="")
        col.prop(prefs, "quick_include_cad_extras", text="Include CAD Extras (origin, UV, materials)")
        op = col.operator("mc45.quick_clean_object", text="Run Quick Clean", icon_value=_icon())
        op.scope = prefs.quick_scope
        op.include_cad_extras = prefs.quick_include_cad_extras
        op.recap = prefs.show_recap
        col.operator("mc45.show_recap_popup", text="Show Recap", icon='INFO')

        # 1. Cleanup & pivot
        box = layout.box()
        box.label(text="1. Cleanup & Pivot", icon='MOD_SOLIDIFY')
        col = box.column(align=True)
        col.enabled = is_mesh
        row = col.row(align=True)
        row.operator("mc45.remove_doubles_distance", text="Merge by Distance", icon='SNAP_INCREMENT')
        op = row.operator("mc45.remove_doubles_distance", text="Merge Exact Doubles", icon='PIVOT_ACTIVE')
        op.exact = True
        row = col.row(align=True)
        row.operator("mc45.delete_loose", text="Delete Loose", icon='TRASH')
        row.operator("cadprep.origin_to_geometry", text="Origin to Geometry", icon='SNAP_VOLUME')
        col.operator("mc45.clear_custom_normals", text="Clear Stored Normals", icon='NORMALS_VERTEX')
        box.label(text="Object or Edit Mode, selected meshes", icon='INFO')

        # 2. Topology
        box = layout.box()
        box.label(text="2. Topology", icon='MESH_DATA')
        col = box.column(align=True)
        col.enabled = is_mesh
        row = col.row(align=True)
        op = row.operator("cadprep.select_ngons", text="Select Cylinder N-gons", icon='RESTRICT_SELECT_OFF')
        op.only_even = True
        op = row.operator("cadprep.select_ngons", text="All N-gons", icon='SELECT_SET')
        op.only_even = False
        row = col.row(align=True)
        row.prop(prefs, "tris_only_selected", text="Only Selection")
        row.prop(prefs, "tris_decompose_ngons", text="Decompose N-gons")
        op = col.operator("mc45.tris_to_quads", text="Convert to Quads", icon='MESH_GRID')
        op.only_selected = prefs.tris_only_selected
        op.decompose_ngons = prefs.tris_decompose_ngons
        col.operator("mc45.fill_holes", text="Fill Holes", icon='MOD_SOLIDIFY')
        box.label(text="Edit Mode: select faces, then convert", icon='INFO')

        # 3. Normals & materials
        box = layout.box()
        box.label(text="3. Normals & Materials", icon='NORMALS_FACE')
        col = box.column(align=True)
        col.enabled = is_mesh
        row = col.row(align=True)
        row.operator("mc45.fix_normals", text="Fix Normals", icon='ORIENTATION_NORMAL')
        row.operator("mc45.remove_empty_material_slots", text="Remove Empty Slots", icon='MATERIAL')
        col.operator("cadprep.assign_mats", text="Assign <Name>-MATS", icon='NODE_MATERIAL')

        # 4. UV unwrap & alignment
        box = layout.box()
        box.label(text="4. UV Unwrap & Alignment", icon='UV')
        col = box.column(align=True)
        col.enabled = is_mesh
        col.operator("cadprep.smart_unwrap", text="Auto Smart Unwrap", icon='DRIVER_DISTANCE')
        col.operator("cadprep.align_uv_scale", text="Align UV Scale (Proportional)", icon_value=_icon())
        box.label(text="Object Mode, selected meshes with UVs", icon='INFO')


# ==============================================================================
# 8. REGISTRATION
# ==============================================================================

classes = (
    MESHPREP_Prefs,
    MESHPREP_OT_quick_clean,
    MESHPREP_OT_merge_by_distance,
    MESHPREP_OT_delete_loose,
    MESHPREP_OT_tris_to_quads,
    MESHPREP_OT_fill_holes,
    MESHPREP_OT_fix_normals,
    MESHPREP_OT_clear_custom_normals,
    MESHPREP_OT_remove_empty_material_slots,
    MESHPREP_OT_show_recap,
    MESHPREP_OT_origin_to_geometry,
    MESHPREP_OT_select_ngons,
    MESHPREP_OT_smart_unwrap,
    MESHPREP_OT_align_uv_scale,
    MESHPREP_OT_assign_mats,
    MESHPREP_OT_legacy_remove_doubles_exact,
    MESHPREP_OT_legacy_merge_by_distance,
    MESHPREP_OT_legacy_ngons_to_quads,
    MESHPREP_OT_legacy_clear_custom_normals,
    MESHPREP_OT_legacy_quick_clean_scene,
    MESHPREP_PT_main_panel,
)


def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    for cls in classes:
        bpy.utils.register_class(cls)
    try:
        _icon()
    except Exception:
        pass
    _migrate_legacy_prefs()


def unregister():
    global _preview
    try:
        for cls in reversed(classes):
            bpy.utils.unregister_class(cls)
    finally:
        if _preview is not None:
            try:
                bpy.utils.previews.remove(_preview)
            except Exception:
                pass
            _preview = None


if __name__ == "__main__":
    register()
