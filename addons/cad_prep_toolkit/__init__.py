bl_info = {
    "name": "CAD & Hard Surface Prep Toolkit",
    "author": "Michele Faccoli",
    "version": (1, 1, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Sidebar (N-panel) > CAD Prep",
    "description": "CAD cleanup kit: merge doubles, origin to geometry, clear custom normals, n-gons to quads, UV scale alignment.",
    "category": "Mesh",
}

import bpy
import bpy.utils.previews
import bmesh
import math
import os
from mathutils import Vector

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
# 1. GEOMETRY CLEANUP & PIVOT OPERATORS
# ==============================================================================

class CADPREP_OT_merge_by_distance(bpy.types.Operator):
    """Merge coincident duplicate vertices on every selected mesh object"""
    bl_idname = "cadprep.merge_by_distance"
    bl_label = "Merge by Distance"
    bl_options = {'REGISTER', 'UNDO'}

    threshold: bpy.props.FloatProperty(
        name="Threshold Distance",
        description="Maximum distance below which vertices are merged (0.0001 = 0.1 mm)",
        default=0.0001,
        min=0.000001,
        max=0.01,
        precision=6,
        unit='LENGTH'
    )

    def execute(self, context):
        objs = [o for o in context.selected_objects if o.type == 'MESH']
        if not objs:
            self.report({'WARNING'}, "No mesh object selected.")
            return {'CANCELLED'}

        is_edit_mode = context.object and context.object.mode == 'EDIT'
        total_removed = 0
        processed_objects = 0

        if is_edit_mode:
            # Edit Mode: operate on every mesh object in edit mode
            edit_objs = [o for o in objs if o.mode == 'EDIT']
            for o in edit_objs:
                bm = bmesh.from_edit_mesh(o.data)
                initial_count = len(bm.verts)
                # Select all vertices before merging
                for v in bm.verts:
                    v.select = True
                bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=self.threshold)
                total_removed += (initial_count - len(bm.verts))
                bmesh.update_edit_mesh(o.data)
                processed_objects += 1
        else:
            # Object Mode: iterate over all selected objects through BMesh
            for o in objs:
                bm = bmesh.new()
                bm.from_mesh(o.data)
                initial_count = len(bm.verts)
                bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=self.threshold)
                removed = initial_count - len(bm.verts)
                if removed > 0:
                    total_removed += removed
                    bm.to_mesh(o.data)
                    o.data.update()
                bm.free()
                processed_objects += 1

        self.report({'INFO'}, f"Merge done: {total_removed} doubles merged on {processed_objects} objects.")
        return {'FINISHED'}


class CADPREP_OT_origin_to_geometry(bpy.types.Operator):
    """Move the object origin onto its geometry (selected objects only)"""
    bl_idname = "cadprep.origin_to_geometry"
    bl_label = "Origin to Geometry"
    bl_options = {'REGISTER', 'UNDO'}

    center_type: bpy.props.EnumProperty(
        name="Center Type",
        items=[
            ('MEDIAN', "Median (Center of Mass)", "Median point of the mesh vertices"),
            ('BOUNDS', "Bounding Box (Bounds)", "Geometric center of the bounding box"),
        ],
        default='MEDIAN'
    )

    def execute(self, context):
        objs = [o for o in context.selected_objects if o.type == 'MESH']
        if not objs:
            self.report({'WARNING'}, "No mesh selected.")
            return {'CANCELLED'}

        prev_mode = context.object.mode if context.object else 'OBJECT'
        if prev_mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        for o in objs:
            context.view_layer.objects.active = o
            bpy.ops.object.origin_set(type='ORIGIN_GEOMETRY', center=self.center_type)

        if prev_mode != 'OBJECT':
            bpy.ops.object.mode_set(mode=prev_mode)

        self.report({'INFO'}, f"Origin centered on {len(objs)} objects.")
        return {'FINISHED'}


class CADPREP_OT_clear_custom_normals(bpy.types.Operator):
    """Remove Custom Split Normals Data imported from CAD and recalculate outside normals"""
    bl_idname = "cadprep.clear_custom_normals"
    bl_label = "Clear Custom Normals"
    bl_options = {'REGISTER', 'UNDO'}

    recalc_outside: bpy.props.BoolProperty(
        name="Recalculate Outside",
        description="Recalculate normals pointing outward",
        default=True
    )
    apply_smooth_by_angle: bpy.props.BoolProperty(
        name="Add Smooth by Angle",
        description="Add a Smooth by Angle modifier at 30 degrees",
        default=True
    )

    def execute(self, context):
        objs = [o for o in context.selected_objects if o.type == 'MESH']
        if not objs:
            self.report({'WARNING'}, "No mesh selected.")
            return {'CANCELLED'}

        prev_mode = context.object.mode if context.object else 'OBJECT'
        if prev_mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        cleared_count = 0
        for o in objs:
            context.view_layer.objects.active = o
            has_cn = getattr(o.data, "has_custom_normals", False)
            if has_cn:
                try:
                    bpy.ops.mesh.customdata_custom_split_normals_clear()
                    cleared_count += 1
                except Exception:
                    pass

            if self.recalc_outside:
                bpy.ops.object.mode_set(mode='EDIT')
                bpy.ops.mesh.select_all(action='SELECT')
                bpy.ops.mesh.normals_make_consistent(inside=False)
                bpy.ops.object.mode_set(mode='OBJECT')

            if self.apply_smooth_by_angle:
                has_sba = any(m.type == 'NODES' and "Smooth by Angle" in m.name for m in o.modifiers)
                if not has_sba:
                    try:
                        bpy.ops.object.modifier_add_node_group(
                            asset_library_type='ESSENTIALS',
                            asset_library_identifier="",
                            relative_asset_identifier=r"geometry_nodes\smooth_by_angle.blend\NodeTree\Smooth by Angle"
                        )
                    except Exception:
                        pass

        if prev_mode != 'OBJECT':
            bpy.ops.object.mode_set(mode=prev_mode)

        self.report({'INFO'}, f"Custom normals cleared on {cleared_count}/{len(objs)} objects.")
        return {'FINISHED'}


# ==============================================================================
# 2. TOPOLOGY: N-GONS TO QUADS
# ==============================================================================

class CADPREP_OT_select_ngons(bpy.types.Operator):
    """Select N-gons in Edit Mode (with optional even-side filter for cylinders)"""
    bl_idname = "cadprep.select_ngons"
    bl_label = "Select N-gons"
    bl_options = {'REGISTER', 'UNDO'}

    only_even: bpy.props.BoolProperty(
        name="Even Sides Only (Cylinders/Strips)",
        description="Keep only N-gons with an even vertex count, ideal for becoming quads",
        default=True
    )

    def execute(self, context):
        obj = context.active_object
        if not obj or obj.type != 'MESH':
            self.report({'WARNING'}, "No active mesh object.")
            return {'CANCELLED'}

        if context.object.mode != 'EDIT':
            bpy.ops.object.mode_set(mode='EDIT')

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

        bmesh.update_edit_mesh(obj.data)
        self.report({'INFO'}, f"Selected {count} N-gon{'s with even sides' if self.only_even else 's'}.")
        return {'FINISHED'}


class CADPREP_OT_ngons_to_quads(bpy.types.Operator):
    """Convert the selected N-gons to optimal triangles, then to clean quads"""
    bl_idname = "cadprep.ngons_to_quads"
    bl_label = "Convert Selected N-gons to Quads"
    bl_options = {'REGISTER', 'UNDO'}

    max_angle: bpy.props.FloatProperty(
        name="Max Quad Angle",
        description="Maximum angle between vertices when merging triangles into quads",
        default=math.radians(65.0),
        subtype='ANGLE'
    )
    compare_sharp: bpy.props.BoolProperty(
        name="Respect Sharp",
        description="Do not merge faces across sharp edges",
        default=True
    )
    compare_uvs: bpy.props.BoolProperty(
        name="Respect Seam/UV",
        description="Do not merge faces across seams or UV islands",
        default=True
    )

    def execute(self, context):
        if context.object.mode != 'EDIT':
            self.report({'WARNING'}, "You must be in Edit Mode with the N-gons selected.")
            return {'CANCELLED'}

        # 1. Triangulate selected faces with the Beauty method
        bpy.ops.mesh.quads_convert_to_tris(quad_method='BEAUTY', ngon_method='BEAUTY')

        # 2. Convert triangles back to quads
        bpy.ops.mesh.tris_convert_to_quads(
            face_threshold=self.max_angle,
            shape_threshold=self.max_angle,
            compare_sharp=self.compare_sharp,
            compare_uvs=self.compare_uvs
        )

        self.report({'INFO'}, "N-gons converted to quads.")
        return {'FINISHED'}


# ==============================================================================
# 3. UV TOOLS & SCALE ALIGNMENT
# ==============================================================================

class CADPREP_OT_smart_unwrap(bpy.types.Operator):
    """Fast auto-unwrap tuned for hard-surface / CAD surfaces"""
    bl_idname = "cadprep.smart_unwrap"
    bl_label = "Smart Unwrap (Hard Surface)"
    bl_options = {'REGISTER', 'UNDO'}

    angle_limit: bpy.props.FloatProperty(
        name="Angle Limit",
        description="Angle above which seams are created between UV islands",
        default=math.radians(66.0),
        subtype='ANGLE'
    )
    island_margin: bpy.props.FloatProperty(
        name="Island Margin",
        description="Space left between UV islands",
        default=0.002, min=0.0, max=0.1
    )

    def execute(self, context):
        objs = [o for o in context.selected_objects if o.type == 'MESH']
        if not objs:
            self.report({'WARNING'}, "No mesh selected.")
            return {'CANCELLED'}

        prev_mode = context.object.mode if context.object else 'OBJECT'
        for o in objs:
            context.view_layer.objects.active = o
            bpy.ops.object.mode_set(mode='EDIT')
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.uv.smart_project(
                angle_limit=self.angle_limit,
                island_margin=self.island_margin,
                correct_aspect=True,
                scale_to_bounds=False
            )
            bpy.ops.object.mode_set(mode='OBJECT')

        if prev_mode != 'OBJECT':
            bpy.ops.object.mode_set(mode=prev_mode)

        self.report({'INFO'}, f"Smart Unwrap applied to {len(objs)} objects.")
        return {'FINISHED'}


class CADPREP_OT_align_uv_scale(bpy.types.Operator):
    """Uniformly align UV scale across all selected objects (excluding decals/logos)"""
    bl_idname = "cadprep.align_uv_scale"
    bl_label = "Align UV Scale (Proportional)"
    bl_options = {'REGISTER', 'UNDO'}

    exclude_tags: bpy.props.StringProperty(
        name="Exclude Keywords",
        description="Comma-separated keywords to exclude decals/logos (their UVs must not change)",
        default="padprint, rpet, rpert, antibacterial, postconsumo, logo"
    )

    def execute(self, context):
        objs = [o for o in context.selected_objects if o.type == 'MESH']
        if not objs:
            self.report({'WARNING'}, "No mesh object selected.")
            return {'CANCELLED'}

        tags = [t.strip().lower() for t in self.exclude_tags.split(",") if t.strip()]
        targets = []
        excluded = []
        for o in objs:
            nl = o.name.lower()
            if any(t in nl for t in tags):
                excluded.append(o.name)
            elif o.data.uv_layers:
                targets.append(o)

        if not targets:
            self.report({'WARNING'}, "No eligible object found (all excluded or without UVs).")
            return {'CANCELLED'}

        prev_mode = context.object.mode if context.object else 'OBJECT'
        if prev_mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')

        bpy.ops.object.select_all(action='DESELECT')
        for o in targets:
            o.select_set(True)
        context.view_layer.objects.active = targets[0]

        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.uv.average_islands_scale()
        bpy.ops.object.mode_set(mode='OBJECT')

        bpy.ops.object.select_all(action='DESELECT')
        for o in objs:
            o.select_set(True)

        self.report({'INFO'}, f"UV scale aligned on {len(targets)} objects ({len(excluded)} logos excluded).")
        return {'FINISHED'}


# ==============================================================================
# 4. MATERIALS SETUP
# ==============================================================================

class CADPREP_OT_assign_mats(bpy.types.Operator):
    """Assign one unique material per mesh (<mesh-name>-MATS) and set a neutral white PBR"""
    bl_idname = "cadprep.assign_mats"
    bl_label = "Assign <Name>-MATS"
    bl_options = {'REGISTER', 'UNDO'}

    suffix: bpy.props.StringProperty(
        name="Material Suffix",
        description="Suffix appended to the mesh name to build the material name",
        default="-mats"
    )
    clean_pbr_white: bpy.props.BoolProperty(
        name="Standard White PBR (0.5 Roughness, 0 Metallic)",
        description="Reset the shader to a plain white Principled BSDF, no textures and no metallic reflections",
        default=True
    )

    def execute(self, context):
        objs = [o for o in context.selected_objects if o.type == 'MESH']
        if not objs:
            self.report({'WARNING'}, "No mesh selected.")
            return {'CANCELLED'}

        for o in objs:
            mat_name = f"{o.name}{self.suffix}"
            mat = bpy.data.materials.get(mat_name)
            if not mat:
                mat = bpy.data.materials.new(name=mat_name)
            if mat.users > 1:
                mat = mat.copy()
                mat.name = mat_name

            mat.use_nodes = True
            o.data.materials.clear()
            o.data.materials.append(mat)

            if self.clean_pbr_white and mat.node_tree:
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
                for t in ["Transmission", "Transmission Weight"]:
                    if t in bsdf.inputs:
                        bsdf.inputs[t].default_value = 0.0

                surf_in = out_node.inputs.get("Surface", out_node.inputs[0])
                bsdf_out = bsdf.outputs.get("BSDF", bsdf.outputs[0])
                if not any(l.from_socket == bsdf_out and l.to_socket == surf_in for l in links):
                    links.new(bsdf_out, surf_in)

        self.report({'INFO'}, f"Materials assigned and configured on {len(objs)} objects.")
        return {'FINISHED'}


# ==============================================================================
# UI PANEL (N-PANEL)
# ==============================================================================

class CADPREP_PT_main_panel(bpy.types.Panel):
    bl_label = "CAD & Hard Surface Prep"
    bl_idname = "CADPREP_PT_main_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'CAD Prep'

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        layout = self.layout

        # STEP 1: geometry cleanup & pivot
        box = layout.box()
        box.label(text="1. Cleanup & Pivot", icon='MOD_SOLIDIFY')
        col = box.column(align=True)
        col.operator("cadprep.merge_by_distance", text="Merge by Distance (0.1 mm)", icon_value=_icon())
        col.operator("cadprep.origin_to_geometry", text="Origin to Geometry", icon='SNAP_VOLUME')
        col.operator("cadprep.clear_custom_normals", text="Clear Custom Normals", icon='NORMALS_FACE')
        box.label(text="Object or Edit Mode (selected meshes)", icon='INFO')

        # STEP 2: N-gons to quads
        box = layout.box()
        box.label(text="2. N-gons to Quads", icon='MESH_DATA')
        col = box.column(align=True)
        row = col.row(align=True)
        row.operator("cadprep.select_ngons", text="Select Cylinder N-gons", icon='RESTRICT_SELECT_OFF').only_even = True
        row.operator("cadprep.select_ngons", text="All N-gons", icon='SELECT_SET').only_even = False
        col.operator("cadprep.ngons_to_quads", text="Convert Selected to Quads", icon_value=_icon())
        box.label(text="Edit Mode: select faces, then convert", icon='INFO')

        # STEP 3: UV unwrap & scale alignment
        box = layout.box()
        box.label(text="3. UV Unwrap & Alignment", icon='UV')
        col = box.column(align=True)
        col.operator("cadprep.smart_unwrap", text="Auto Smart Unwrap", icon='DRIVER_DISTANCE')
        col.separator()
        col.label(text="Texel Density Alignment:")
        col.operator("cadprep.align_uv_scale", text="Align UV Scale (Proportional)", icon_value=_icon())
        box.label(text="Object Mode (selected meshes with UVs)", icon='INFO')

        # STEP 4: materials
        box = layout.box()
        box.label(text="4. Materials (<Name>-MATS)", icon='MATERIAL')
        col = box.column(align=True)
        col.operator("cadprep.assign_mats", text="Assign Clean <Name>-MATS", icon='NODE_MATERIAL')

        # STEP 5: extra modeling tools, only when available
        if hasattr(bpy.ops.mesh, "auto_bridge"):
            box = layout.box()
            box.label(text="Extra Modeling Tools", icon='SNAP_EDGE')
            col = box.column(align=True)
            col.operator("mesh.auto_bridge", text="Auto Bridge (Auto-Connection)", icon='EDGESEL')


# ==============================================================================
# REGISTRATION
# ==============================================================================

classes = (
    CADPREP_OT_merge_by_distance,
    CADPREP_OT_origin_to_geometry,
    CADPREP_OT_clear_custom_normals,
    CADPREP_OT_select_ngons,
    CADPREP_OT_ngons_to_quads,
    CADPREP_OT_smart_unwrap,
    CADPREP_OT_align_uv_scale,
    CADPREP_OT_assign_mats,
    CADPREP_PT_main_panel,
)

def register():
    global _preview
    for cls in classes:
        bpy.utils.register_class(cls)
    # Load the icon preview; never fail registration in background/no-GPU contexts
    try:
        _icon()
    except Exception:
        _preview = None

def unregister():
    global _preview
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    if _preview is not None:
        try:
            bpy.utils.previews.remove(_preview)
        except Exception:
            pass
        _preview = None

if __name__ == "__main__":
    register()
