bl_info = {
    "name": "Mesh Cleaner Plus",
    "author": "Michele Faccoli, Andrea",
    "version": (1, 2, 0),
    "blender": (5, 0, 0),
    "location": "3D Viewport > Sidebar (N) > Mesh Cleaner",
    "description": "MODO-style mesh cleanup: tris to quads, merge, holes, normals and material slot cleanup.",
    "category": "Mesh",
}

import os
import bpy
import bmesh
import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed
from math import radians
from bpy.types import Operator, Panel, AddonPreferences
from bpy.props import FloatProperty, IntProperty, BoolProperty

# -------------------------
# Icon
# -------------------------

_preview = None

def _icon():
    """Return the addon icon id (0 when unavailable, e.g. --background)."""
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
    return _preview["main"].icon_id

# -------------------------
# Utilities
# -------------------------

def _active_mesh_obj_or_raise():
    obj = bpy.context.view_layer.objects.active
    if not obj or obj.type != 'MESH':
        raise RuntimeError("Active object must be a Mesh")
    return obj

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

def _bm(obj):
    return bmesh.from_edit_mesh(obj.data)

def _count_state(obj):
    """Return a dict with mesh counts & flags for stats."""
    me = obj.data
    verts = len(me.vertices)
    edges = len(me.edges)
    faces = len(me.polygons)
    tris = 0
    quads = 0
    for p in me.polygons:
        if p.loop_total == 3: tris += 1
        elif p.loop_total == 4: quads += 1
    mats = len(me.materials)
    has_custom = getattr(me, "has_custom_normals", False)
    # Count likely normal attributes
    normal_attrs = 0
    if hasattr(me, "attributes"):
        for attr in me.attributes:
            if attr.is_internal:  # skip internals
                continue
            n = attr.name.lower()
            if ("normal" in n or "normals" in n or n.endswith("_nrm")) and attr.data_type == 'FLOAT_VECTOR' and attr.domain in {'POINT', 'CORNER'}:
                normal_attrs += 1
    # boundary edges (for holes)
    boundary = 0
    # Need bmesh to count boundary edges
    _ensure_edit(obj)
    bm = _bm(obj)
    boundary = sum(1 for e in bm.edges if e.is_boundary)
    bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)
    _ensure_object(obj)
    return {
        "verts": verts,
        "edges": edges,
        "faces": faces,
        "tris": tris,
        "quads": quads,
        "mats": mats,
        "has_custom": has_custom,
        "normal_attrs": normal_attrs,
        "boundary": boundary,
    }

def _merge_exact_doubles(obj):
    _ensure_edit(obj)
    bm = _bm(obj)
    if len(bm.verts):
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.0)  # exact same XYZ
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)

def _merge_by_distance(obj, dist: float):
    _ensure_edit(obj)
    bm = _bm(obj)
    if len(bm.verts):
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=dist)
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)

def _delete_loose(obj):
    _ensure_edit(obj)
    try:
        bpy.ops.mesh.delete_loose()
    except Exception:
        pass

def _convert_tris_to_quads(obj, max_angle_deg: float):
    """Robust Tri→Quad using BMesh join_triangles; falls back to Blender operator if needed."""
    _ensure_edit(obj)
    bm = _bm(obj)
    tri_faces = [f for f in bm.faces if len(f.verts) == 3]
    did_join = False
    if tri_faces:
        try:
            bmesh.ops.join_triangles(
                bm,
                faces=tri_faces,
                limit=radians(max_angle_deg),
                compare_uvs=True,
                compare_sharp=True,
                compare_materials=True
            )
            bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
            did_join = True
        except Exception:
            pass
    if not did_join:
        try:
            bpy.ops.mesh.tris_convert_to_quads(
                face_threshold=radians(max_angle_deg),
                uvs=True, vcols=True, sharp=True
            )
        except Exception:
            pass

def _fill_holes(obj, max_sides: int = 0):
    _ensure_edit(obj)
    bm = _bm(obj)
    boundary = [e for e in bm.edges if e.is_boundary]
    if boundary:
        try:
            bmesh.ops.holes_fill(bm, edges=boundary, sides=max_sides)
            bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
        except Exception:
            pass

def _fix_normals(obj, inside=False):
    _ensure_edit(obj)
    try:
        bpy.ops.mesh.normals_make_consistent(inside=inside)
    except Exception:
        pass
    bm = _bm(obj)
    try:
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
    except Exception:
        pass

def _remove_empty_material_slots(obj):
    """Pure data API removal to avoid context errors. Keeps only materials actually used by polygons.
       Compacts material_index on polygons accordingly.
    """
    _ensure_object(obj)
    me = obj.data
    if not len(me.polygons):
        if len(me.materials):
            me.materials.clear()
        return 0

    used_indices = set(p.material_index for p in me.polygons)
    new_mats = [me.materials[i] for i in sorted(used_indices) if i < len(me.materials)]
    removed = len(me.materials) - len(new_mats)

    if not new_mats and len(me.materials):
        new_mats = [me.materials[0]]
        for p in me.polygons:
            p.material_index = 0
        me.materials.clear()
        for m in new_mats:
            me.materials.append(m)
        return removed

    remap = {old_i: new_i for new_i, old_i in enumerate(sorted(used_indices))}
    for p in me.polygons:
        p.material_index = remap.get(p.material_index, 0)

    me.materials.clear()
    for m in new_mats:
        me.materials.append(m)

    return removed

def _clear_custom_normals(obj):
    """Clear stored split custom normals (vertex normal maps) and disable auto smooth. Returns (cleared_split, attrs_removed)."""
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

    # remove attributes that look like normals
    removed_attrs = 0
    if hasattr(me, "attributes"):
        to_delete = []
        for attr in me.attributes:
            if attr.is_internal:  # skip internals
                continue
            n = attr.name.lower()
            if ("normal" in n or "normals" in n or n.endswith("_nrm")) and attr.data_type == 'FLOAT_VECTOR' and attr.domain in {'POINT', 'CORNER'}:
                to_delete.append(attr.name)
        for name in to_delete:
            try:
                me.attributes.remove(me.attributes[name])
                removed_attrs += 1
            except Exception:
                pass

    return cleared_split, removed_attrs

# -------------------------
# Preferences
# -------------------------

class _Defaults:
    """Fallback values used when the addon preferences are not reachable."""
    merge_distance = 0.0001
    tri_to_quad_angle = 40.0
    fill_holes_sides = 0
    force_inside_normals = False
    clear_custom_normals = True

def _prefs(context):
    addon = context.preferences.addons.get(__name__)
    if addon and addon.preferences:
        return addon.preferences
    return _Defaults

class MC45_Prefs(AddonPreferences):
    bl_idname = __name__

    merge_distance: FloatProperty(
        name="Merge Distance",
        description="Distance for Merge by Distance (same as the merge operator's threshold)",
        default=0.0001, min=0.0, soft_max=0.1, precision=6
    )
    tri_to_quad_angle: FloatProperty(
        name="Tri to Quad Max Angle",
        description="Maximum angle between two triangles still merged into a quad",
        default=40.0, min=0.0, max=180.0
    )
    fill_holes_sides: IntProperty(
        name="Fill Holes Max Sides",
        description="Maximum number of sides of a hole to fill (0 = no limit)",
        default=0, min=0, max=64
    )
    force_inside_normals: BoolProperty(
        name="Force Inside Normals",
        description="Recalculate normals pointing inward instead of outward",
        default=False
    )
    clear_custom_normals: BoolProperty(
        name="Clear Stored Vertex Normals",
        description="Clear split custom normals and normal-like attributes during Quick Clean",
        default=True
    )

    def draw(self, context):
        col = self.layout.column(align=True)
        col.label(text="Defaults")
        col.prop(self, "merge_distance")
        col.prop(self, "tri_to_quad_angle")
        col.prop(self, "fill_holes_sides")
        col.prop(self, "force_inside_normals")
        col.prop(self, "clear_custom_normals")

# -------------------------
# Operators (Object-level)
# -------------------------

class MC45_OT_remove_doubles_exact(Operator):
    bl_idname = "mc45.remove_doubles_exact"
    bl_label = "Merge Exact Doubles"
    bl_description = "Merge vertices sharing the exact same position (distance 0)"
    bl_options = {'REGISTER', 'UNDO'}
    def execute(self, context):
        obj = _active_mesh_obj_or_raise()
        _merge_exact_doubles(obj)
        self.report({'INFO'}, "Merged exact doubles (dist=0)")
        return {'FINISHED'}

class MC45_OT_remove_doubles_dist(Operator):
    bl_idname = "mc45.remove_doubles_distance"
    bl_label = "Merge by Distance"
    bl_description = "Merge vertices closer than the merge distance"
    bl_options = {'REGISTER', 'UNDO'}
    distance: FloatProperty(default=0.0001, min=0.0, soft_max=0.1, precision=6)
    def invoke(self, context, event):
        prefs = _prefs(context)
        self.distance = prefs.merge_distance
        return self.execute(context)
    def execute(self, context):
        obj = _active_mesh_obj_or_raise()
        _merge_by_distance(obj, self.distance)
        self.report({'INFO'}, f"Merged doubles (≤ {self.distance})")
        return {'FINISHED'}

class MC45_OT_delete_loose(Operator):
    bl_idname = "mc45.delete_loose"
    bl_label = "Delete Loose"
    bl_description = "Delete loose vertices and edges not connected to any face"
    bl_options = {'REGISTER', 'UNDO'}
    def execute(self, context):
        obj = _active_mesh_obj_or_raise()
        _delete_loose(obj)
        self.report({'INFO'}, "Deleted loose geometry")
        return {'FINISHED'}

class MC45_OT_tris_to_quads(Operator):
    bl_idname = "mc45.tris_to_quads"
    bl_label = "Tris to Quads"
    bl_description = "Join adjacent triangles into quads within the maximum angle"
    bl_options = {'REGISTER', 'UNDO'}
    max_angle: FloatProperty(default=40.0, min=0.0, max=180.0)
    def invoke(self, context, event):
        prefs = _prefs(context)
        self.max_angle = prefs.tri_to_quad_angle
        return self.execute(context)
    def execute(self, context):
        obj = _active_mesh_obj_or_raise()
        _convert_tris_to_quads(obj, self.max_angle)
        self.report({'INFO'}, "Tri→Quad pass completed")
        return {'FINISHED'}

class MC45_OT_fill_holes(Operator):
    bl_idname = "mc45.fill_holes"
    bl_label = "Fill Holes"
    bl_description = "Fill open boundary loops, optionally limited by maximum sides"
    bl_options = {'REGISTER', 'UNDO'}
    max_sides: IntProperty(default=0, min=0, max=64)
    def invoke(self, context, event):
        prefs = _prefs(context)
        self.max_sides = prefs.fill_holes_sides
        return self.execute(context)
    def execute(self, context):
        obj = _active_mesh_obj_or_raise()
        _fill_holes(obj, self.max_sides)
        self.report({'INFO'}, "Filled boundary holes")
        return {'FINISHED'}

class MC45_OT_fix_normals(Operator):
    bl_idname = "mc45.fix_normals"
    bl_label = "Fix Normals"
    bl_description = "Recalculate face normals so they point consistently outward"
    bl_options = {'REGISTER', 'UNDO'}
    inside: BoolProperty(default=False)
    def invoke(self, context, event):
        prefs = _prefs(context)
        self.inside = prefs.force_inside_normals
        return self.execute(context)
    def execute(self, context):
        obj = _active_mesh_obj_or_raise()
        _fix_normals(obj, inside=self.inside)
        self.report({'INFO'}, "Normals made consistent")
        return {'FINISHED'}

class MC45_OT_remove_empty_materials(Operator):
    bl_idname = "mc45.remove_empty_material_slots"
    bl_label = "Remove Empty Material Slots"
    bl_description = "Remove unused material slots and compact face material indices"
    bl_options = {'REGISTER', 'UNDO'}
    def execute(self, context):
        obj = _active_mesh_obj_or_raise()
        removed = _remove_empty_material_slots(obj)
        self.report({'INFO'}, f"Removed {removed} empty/unassigned material slot(s)")
        return {'FINISHED'}

class MC45_OT_clear_custom_normals(Operator):
    bl_idname = "mc45.clear_custom_normals"
    bl_label = "Clear Stored Vertex Normals"
    bl_description = "Clear split custom normals so shading follows the geometric normals"
    bl_options = {'REGISTER', 'UNDO'}
    also_remove_attributes: BoolProperty(
        name="Also Remove Normal Attributes",
        default=True,
        description="Delete vector attributes that look like stored normal maps"
    )
    def execute(self, context):
        obj = _active_mesh_obj_or_raise()
        cleared, removed_attrs = _clear_custom_normals(obj)
        msg = "Cleared split normals" if cleared else "No split normals to clear"
        if self.also_remove_attributes and removed_attrs:
            msg += f"; removed {removed_attrs} normal attribute layer(s)"
        self.report({'INFO'}, msg)
        return {'FINISHED'}

# -------------------------
# Quick Clean (Object) & Scene Quick Clean + Stats
# -------------------------

def _object_quick_clean(obj, prefs):
    """Run the full chain on an object and return per-step deltas for recap."""
    stats = {"name": obj.name}

    # Baselines
    s0 = _count_state(obj)

    # merge by distance
    _merge_by_distance(obj, prefs.merge_distance)
    s1 = _count_state(obj)
    stats["merged_by_distance"] = s0["verts"] - s1["verts"]

    # exact merge
    _merge_exact_doubles(obj)
    s2 = _count_state(obj)
    stats["merged_exact"] = s1["verts"] - s2["verts"]

    # delete loose
    _delete_loose(obj)
    s3 = _count_state(obj)
    stats["loose_verts_removed"] = s2["verts"] - s3["verts"]
    stats["loose_edges_removed"] = s2["edges"] - s3["edges"]

    # tris → quads
    q_before, t_before = s3["quads"], s3["tris"]
    _convert_tris_to_quads(obj, prefs.tri_to_quad_angle)
    s4 = _count_state(obj)
    stats["quads_added"] = s4["quads"] - q_before
    stats["tris_removed"] = t_before - s4["tris"]

    # fill holes
    faces_before = s4["faces"]
    _fill_holes(obj, prefs.fill_holes_sides)
    s5 = _count_state(obj)
    stats["faces_added_by_fill"] = s5["faces"] - faces_before
    stats["boundary_reduction"] = s4["boundary"] - s5["boundary"]

    # normals
    _fix_normals(obj, inside=prefs.force_inside_normals)

    # split normals & normal attributes
    cleared_split = False
    removed_attrs = 0
    if prefs.clear_custom_normals:
        cleared_split, removed_attrs = _clear_custom_normals(obj)
    stats["cleared_custom_normals"] = bool(cleared_split)
    stats["normal_attrs_removed"] = int(removed_attrs)

    # empty material slots
    mats_before = s5["mats"]
    removed_slots = _remove_empty_material_slots(obj)
    s6 = _count_state(obj)
    stats["material_slots_removed"] = removed_slots if removed_slots is not None else (mats_before - s6["mats"])

    # final
    stats["final_faces"] = s6["faces"]
    stats["final_verts"] = s6["verts"]
    return stats

def _format_scene_report(per_object_stats):
    totals = {
        "merged": 0,
        "loose_verts": 0,
        "loose_edges": 0,
        "quads_added": 0,
        "tris_removed": 0,
        "faces_added_by_fill": 0,
        "boundary_reduction": 0,
        "cleared_normals": 0,
        "normal_attrs_removed": 0,
        "material_slots_removed": 0,
    }
    lines = []
    lines.append("Scene Quick Clean Recap")
    lines.append("")
    for s in per_object_stats:
        merged_total = s["merged_by_distance"] + s["merged_exact"]
        totals["merged"] += max(0, merged_total)
        totals["loose_verts"] += max(0, s["loose_verts_removed"])
        totals["loose_edges"] += max(0, s["loose_edges_removed"])
        totals["quads_added"] += max(0, s["quads_added"])
        totals["tris_removed"] += max(0, s["tris_removed"])
        totals["faces_added_by_fill"] += max(0, s["faces_added_by_fill"])
        totals["boundary_reduction"] += max(0, s["boundary_reduction"])
        totals["cleared_normals"] += 1 if s["cleared_custom_normals"] else 0
        totals["normal_attrs_removed"] += max(0, s["normal_attrs_removed"])
        totals["material_slots_removed"] += max(0, s["material_slots_removed"])

        line = f"• {s['name']}: merged {merged_total}, loose V/E {s['loose_verts_removed']}/{s['loose_edges_removed']}, +quads {s['quads_added']}, -tris {s['tris_removed']}, +faces(fill) {s['faces_added_by_fill']}, -boundary {s['boundary_reduction']}, clearedNormals {s['cleared_custom_normals']}, removed normal attrs {s['normal_attrs_removed']}, removed mat slots {s['material_slots_removed']}"
        lines.append(line)

    lines.append("")
    lines.append("Totals")
    lines.append(f"• Merged vertices: {totals['merged']}")
    lines.append(f"• Loose removed (verts/edges): {totals['loose_verts']}/{totals['loose_edges']}")
    lines.append(f"• Quads added / Tris removed: {totals['quads_added']} / {totals['tris_removed']}")
    lines.append(f"• Faces added by fill: {totals['faces_added_by_fill']}")
    lines.append(f"• Boundary edges reduced: {totals['boundary_reduction']}")
    lines.append(f"• Objects cleared custom normals: {totals['cleared_normals']}")
    lines.append(f"• Normal attributes removed: {totals['normal_attrs_removed']}")
    lines.append(f"• Empty material slots removed: {totals['material_slots_removed']}")

    return lines

def _popup_lines(lines, title="Scene Quick Clean Recap"):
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

class MC45_OT_show_report(Operator):
    """Display a Quick Clean recap report in a popup"""
    bl_idname = "mc45.show_recap_popup"
    bl_label = "Show Recap"
    bl_options = {'INTERNAL'}
    report_text: bpy.props.StringProperty(default="")
    def execute(self, context):
        lines = self.report_text.split("\n")
        _popup_lines(lines, title="Scene Quick Clean Recap")
        return {'FINISHED'}

# -------------------------
# Quick Clean (Object) & Scene Quick Clean
# -------------------------

def _object_quick_clean_entry(obj, prefs):
    return _object_quick_clean(obj, prefs)

class MC45_OT_quick_clean(Operator):
    bl_idname = "mc45.quick_clean_object"
    bl_label = "Quick Clean (Object)"
    bl_options = {'REGISTER', 'UNDO'}
    def execute(self, context):
        obj = _active_mesh_obj_or_raise()
        prefs = _prefs(context)
        _object_quick_clean_entry(obj, prefs)
        self.report({'INFO'}, f"Quick Clean completed on {obj.name}")
        return {'FINISHED'}

class MC45_OT_scene_quick_clean(Operator):
    """Run Quick Clean across the scene (or only selected mesh objects) and show a recap popup."""
    bl_idname = "mc45.quick_clean_scene"
    bl_label = "Scene Quick Clean"
    bl_options = {'REGISTER', 'UNDO'}
    only_selected: BoolProperty(
        name="Only Selected Objects",
        default=False
    )
    def execute(self, context):
        prefs = _prefs(context)
        all_objs = list(context.view_layer.objects)
        targets = [o for o in all_objs if o.type == 'MESH' and (o.select_get() if self.only_selected else True)]
        if not targets:
            self.report({'WARNING'}, "No mesh objects found to clean.")
            return {'CANCELLED'}

        prev_active = context.view_layer.objects.active
        per_object_stats = []
        cleaned = 0
        for obj in targets:
            try:
                bpy.context.view_layer.objects.active = obj
                _ensure_object(obj)
                s = _object_quick_clean_entry(obj, prefs)
                per_object_stats.append(s)
                cleaned += 1
            except Exception as e:
                self.report({'WARNING'}, f"Skipped {obj.name}: {e}")
                continue

        # Restore
        if prev_active and prev_active.name in context.view_layer.objects:
            bpy.context.view_layer.objects.active = prev_active
            if bpy.context.mode != 'OBJECT':
                bpy.ops.object.mode_set(mode='OBJECT')

        # Build and show popup
        lines = _format_scene_report(per_object_stats)
        _popup_lines(lines, title="Scene Quick Clean Recap")

        self.report({'INFO'}, f"Scene Quick Clean finished. Cleaned {cleaned} object(s).")
        return {'FINISHED'}

# -------------------------
# UI
# -------------------------

class MC45_PT_panel(Panel):
    bl_label = "Mesh Cleaner Plus"
    bl_idname = "MC45_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Mesh Cleaner"

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        layout = self.layout

        obj = context.view_layer.objects.active
        is_mesh = bool(obj and obj.type == 'MESH')
        col = layout.column()
        col.enabled = is_mesh
        col.label(text=obj.name if is_mesh else "Active object must be a mesh",
                  icon='MESH_DATA' if is_mesh else 'INFO')

        box = col.box()
        box.label(text="Merge & Loose", icon='SNAP_INCREMENT')
        row = box.row(align=True)
        row.operator("mc45.remove_doubles_exact", text="Merge Exact Doubles", icon='SNAP_INCREMENT')
        row = box.row(align=True)
        row.operator("mc45.remove_doubles_distance", text="Merge by Distance", icon='PIVOT_ACTIVE')
        row = box.row(align=True)
        row.operator("mc45.delete_loose", text="Delete Loose", icon='TRASH')

        box = col.box()
        box.label(text="Topology", icon='MESH_GRID')
        row = box.row(align=True)
        row.operator("mc45.tris_to_quads", text="Tris to Quads", icon='MESH_GRID')
        row = box.row(align=True)
        row.operator("mc45.fill_holes", text="Fill Holes", icon='MOD_SOLIDIFY')

        box = col.box()
        box.label(text="Normals & Materials", icon='NORMALS_FACE')
        row = box.row(align=True)
        row.operator("mc45.fix_normals", text="Fix Normals", icon='ORIENTATION_NORMAL')
        row = box.row(align=True)
        row.operator("mc45.clear_custom_normals", text="Clear Stored Vertex Normals", icon='NORMALS_VERTEX')
        row = box.row(align=True)
        row.operator("mc45.remove_empty_material_slots", text="Remove Empty Material Slots", icon='MATERIAL')

        col.separator()
        box = layout.box()
        box.label(text="Quick Clean (Active Object)", icon='SHADERFX')
        box.enabled = is_mesh
        box.operator("mc45.quick_clean_object", text="Run Quick Clean", icon='PLAY')

        col.separator()
        box = layout.box()
        box.label(text="Scene", icon='SCENE_DATA')
        box.operator("mc45.quick_clean_scene", text="Quick Clean All Meshes", icon_value=_icon())
        box.operator("mc45.quick_clean_scene", text="Quick Clean Selected Meshes",
                     icon='RESTRICT_SELECT_OFF').only_selected = True

# -------------------------
# Registration
# -------------------------

classes = (
    MC45_Prefs,
    MC45_OT_remove_doubles_exact,
    MC45_OT_remove_doubles_dist,
    MC45_OT_delete_loose,
    MC45_OT_tris_to_quads,
    MC45_OT_fill_holes,
    MC45_OT_fix_normals,
    MC45_OT_remove_empty_materials,
    MC45_OT_clear_custom_normals,
    MC45_OT_quick_clean,
    MC45_OT_scene_quick_clean,
    MC45_PT_panel,
    MC45_OT_show_report,
)

def register():
    for c in classes:
        bpy.utils.register_class(c)
    _icon()

def unregister():
    global _preview
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None
    for c in reversed(classes):
        bpy.utils.unregister_class(c)

if __name__ == "__main__":
    register()
