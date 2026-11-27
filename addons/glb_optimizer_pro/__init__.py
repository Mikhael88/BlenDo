"""
GLB Optimizer Pro - Blender add-on
==================================
Author: Michele Faccoli
Version: 1.3.0
Compatibility: Blender 5.0+
"""

bl_info = {
    "name": "GLB Optimizer Pro",
    "author": "Michele Faccoli",
    "version": (1, 3, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Sidebar > GLB Optimizer",
    "description": "Hierarchical GLB export with scale-aware decimation and WebP textures",
    "category": "Import-Export",
}

import bpy
import bpy.utils.previews
import os
import sys
import tempfile
import shutil
import math
import subprocess
from pathlib import Path
from bpy.props import IntProperty, EnumProperty, StringProperty, BoolProperty
from bpy.types import Panel, Operator, PropertyGroup

DECIMATE_MOD_NAME = "GLB_Optimizer_Decimate"

# Custom icon, loaded lazily so register() stays safe in background mode.
_preview = None

def _icon():
    global _preview
    if _preview is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        try:
            pcoll = bpy.utils.previews.new()
            pcoll.load("main", path, 'IMAGE')
        except Exception:
            return 0
        _preview = pcoll
    return _preview["main"].icon_id

# ─────────────────────────────────────────────────────────────────────────────
# UTILITY: Silent Pillow handling
# ─────────────────────────────────────────────────────────────────────────────

def _pillow_available():
    try:
        from PIL import Image
        return True
    except ImportError:
        return False

def ensure_pillow():
    """Try to install Pillow silently. Returns True when PIL is importable."""
    if _pillow_available():
        return True
    python_exe = sys.executable
    user_module_path = bpy.utils.user_resource('SCRIPTS', path="modules", create=True)
    try:
        subprocess.run([python_exe, "-m", "ensurepip"], capture_output=True)
        subprocess.run(
            [python_exe, "-m", "pip", "install", "Pillow", "--target", user_module_path],
            capture_output=True, text=True, timeout=30
        )
    except Exception:
        return False
    return _pillow_available()

# ─────────────────────────────────────────────────────────────────────────────
# UTILITY: Logarithmic density calculation
# ─────────────────────────────────────────────────────────────────────────────

def get_target_density_from_level(level):
    if level == 0:
        return 0.0
    return 100000 / (2.5 ** (level - 1))

def compute_smart_density(obj):
    if obj.type != 'MESH':
        return 0, 0.0

    mesh = obj.data
    if not mesh.polygons:
        return 0, 0.0

    num_faces = len(mesh.polygons)
    mat = obj.matrix_world
    
    total_area = 0.0
    for poly in mesh.polygons:
        verts_ws = [mat @ mesh.vertices[vi].co for vi in poly.vertices]
        if len(verts_ws) >= 3:
            v0 = verts_ws[0]
            area = 0.0
            for i in range(1, len(verts_ws) - 1):
                a = verts_ws[i] - v0
                b = verts_ws[i + 1] - v0
                area += a.cross(b).length * 0.5
            total_area += area

    if total_area < 1e-9:
        return num_faces, float('inf')

    base_density = num_faces / total_area
    diag = obj.dimensions.length
    perceived_density = base_density * math.log1p(max(0.1, diag))
    
    return num_faces, perceived_density

# ─────────────────────────────────────────────────────────────────────────────
# UTILITY: Staging modifiers
# ─────────────────────────────────────────────────────────────────────────────

def apply_staging_decimate(obj, target_level):
    if obj.type != 'MESH':
        return
        
    target_density = get_target_density_from_level(target_level)
    num_faces, density = compute_smart_density(obj)

    remove_staging_decimate(obj)

    if density <= target_density or target_density == 0:
        return

    ratio = min(target_density / density, 1.0)
    mod = obj.modifiers.new(name=DECIMATE_MOD_NAME, type='DECIMATE')
    mod.decimate_type = 'COLLAPSE'
    mod.ratio = ratio
    mod.show_viewport = True
    mod.show_render = True

def remove_staging_decimate(obj):
    if obj.type != 'MESH':
        return
    for mod in list(obj.modifiers):
        if mod.name == DECIMATE_MOD_NAME:
            obj.modifiers.remove(mod)

# ─────────────────────────────────────────────────────────────────────────────
# UTILITY: Texture Processing
# ─────────────────────────────────────────────────────────────────────────────

def process_texture(image, max_resolution, webp_quality, temp_dir):
    if image is None or image.size[0] == 0:
        return None, False

    img_name = Path(image.name).stem
    out_path = os.path.join(temp_dir, f"{img_name}.webp")
    use_pillow = _pillow_available()

    if use_pillow:
        from PIL import Image as PILImage
        tmp_png = os.path.join(temp_dir, f"_tmp_{img_name}.png")
        orig_filepath = image.filepath
        orig_format = image.file_format

        image.filepath_raw = tmp_png
        image.file_format = 'PNG'
        image.save()

        image.filepath_raw = orig_filepath
        image.file_format = orig_format

        pil_img = PILImage.open(tmp_png)
        w, h = pil_img.size
        if w > max_resolution or h > max_resolution:
            scale = max_resolution / max(w, h)
            new_size = (max(1, int(w * scale)), max(1, int(h * scale)))
            pil_img = pil_img.resize(new_size, PILImage.LANCZOS)

        pil_img.save(out_path, 'WEBP', quality=webp_quality, method=6)
        os.remove(tmp_png)
    else:
        orig_size = list(image.size)
        w, h = orig_size
        temp_img = image.copy()
        temp_img.name = "temp_export_webp"

        if w > max_resolution or h > max_resolution:
            scale = max_resolution / max(w, h)
            new_w = max(1, int(w * scale))
            new_h = max(1, int(h * scale))
            temp_img.scale(new_w, new_h)

        temp_img.filepath_raw = out_path
        temp_img.file_format = 'WEBP'
        
        try:
            temp_img.save()
        except Exception:
            bpy.data.images.remove(temp_img)
            return None, False

        bpy.data.images.remove(temp_img)

    return out_path, os.path.exists(out_path)

def remap_material_textures_to_webp(materials, max_resolution, webp_quality, temp_dir):
    remapped = {}
    for mat in materials:
        if mat is None or not mat.use_nodes:
            continue
        for node in mat.node_tree.nodes:
            if node.type == 'TEX_IMAGE' and node.image is not None:
                img = node.image
                if img.name in remapped:
                    continue

                webp_path, ok = process_texture(img, max_resolution, webp_quality, temp_dir)
                if ok:
                    remapped[img.name] = {
                        'image': img,
                        'orig_filepath': img.filepath_raw,
                        'orig_format': img.file_format,
                        'orig_source': img.source,
                    }
                    img.filepath_raw = webp_path
                    img.file_format = 'WEBP'
                    img.source = 'FILE'
                    img.reload()
    return remapped

def restore_material_textures(remapped):
    for img_name, state in remapped.items():
        img = state['image']
        img.filepath_raw = state['orig_filepath']
        img.file_format = state['orig_format']
        img.source = state['orig_source']
        try:
            img.reload()
        except Exception:
            pass

# ─────────────────────────────────────────────────────────────────────────────
# UTILITY: Export Engine
# ─────────────────────────────────────────────────────────────────────────────

def export_object_as_glb(obj, export_dir, apply_modifiers=True):
    filepath = os.path.join(export_dir, f"{obj.name}.glb")

    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)

    def select_children(o):
        for child in o.children:
            child.select_set(True)
            select_children(child)
    select_children(obj)

    bpy.context.view_layer.objects.active = obj

    bpy.ops.export_scene.gltf(
        filepath=filepath,
        export_format='GLB',
        use_selection=True,
        export_yup=True,
        export_apply=apply_modifiers,
        export_normals=True,
        export_tangents=True,
        export_texcoords=True,
        export_materials='EXPORT',
        export_image_format='AUTO',
        export_texture_dir="",
        export_cameras=False,
        export_lights=False,
        export_skins=False,
        export_morph=False,
        export_draco_mesh_compression_enable=True,
        export_draco_mesh_compression_level=6,
        export_draco_position_quantization=14,
        export_draco_normal_quantization=10,
        export_draco_texcoord_quantization=12,
        export_extras=False,
        export_hierarchy_flatten_objs=False,
    )
    return filepath

def export_individual_materials(materials, export_dir):
    valid_mats = [m for m in materials if m is not None]
    if not valid_mats:
        return []

    mat_dir = os.path.join(export_dir, "materials")
    os.makedirs(mat_dir, exist_ok=True)

    exported_paths = []
    for mat in valid_mats:
        bpy.ops.object.select_all(action='DESELECT')
        bpy.ops.mesh.primitive_plane_add(size=0.1, calc_uvs=True)
        dummy = bpy.context.active_object
        
        safe_name = "".join([c if c.isalnum() or c in (' ', '-', '_') else "_" for c in mat.name]).strip()
        dummy.name = f"{safe_name}"
        
        dummy.data.materials.clear()
        dummy.data.materials.append(mat)

        bpy.ops.object.select_all(action='DESELECT')
        dummy.select_set(True)
        bpy.context.view_layer.objects.active = dummy

        filepath = os.path.join(mat_dir, f"{safe_name}.glb")

        bpy.ops.export_scene.gltf(
            filepath=filepath,
            export_format='GLB',
            use_selection=True,
            export_yup=True,
            export_apply=True,
            export_normals=False,
            export_tangents=False,
            export_texcoords=True,
            export_materials='EXPORT',
            export_image_format='AUTO',
            export_cameras=False,
            export_lights=False,
            export_skins=False,
            export_morph=False,
        )

        bpy.data.objects.remove(dummy, do_unlink=True)
        exported_paths.append(filepath)

    for mesh in bpy.data.meshes:
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)

    return exported_paths

# ─────────────────────────────────────────────────────────────────────────────
# PROPERTIES GROUP
# ─────────────────────────────────────────────────────────────────────────────

class GLBOptimizerProperties(PropertyGroup):
    optimization_level: IntProperty(
        name="Optimization Level",
        description="0 = off, 1 = minimal, 10 = extreme (scale-aware density)",
        default=5,
        min=0,
        max=10,
    )

    max_texture_resolution: EnumProperty(
        name="Max Texture Resolution",
        items=[
            ('512',  "512px",  "Low resolution"),
            ('1024', "1024px", "Medium resolution"),
            ('2048', "2048px", "High resolution"),
        ],
        default='1024',
    )

    webp_quality: IntProperty(
        name="WebP Quality",
        description="WebP compression quality (0-100)",
        default=80,
        min=0,
        max=100,
        subtype='PERCENTAGE',
    )

    export_path: StringProperty(
        name="Export Path",
        description="Destination folder for the exported GLB files",
        default="//glb_export/",
        subtype='DIR_PATH',
    )

    export_mode: EnumProperty(
        name="Export Mode",
        description="Export one file per parent object or a single merged file",
        items=[
            ('SEPARATE', "Separate Objects", "One .glb per parent object plus a materials folder"),
            ('SINGLE', "Single File", "One .glb containing the whole selected hierarchy"),
        ],
        default='SEPARATE'
    )

    single_file_name: StringProperty(
        name="File Name",
        description="Output file name (without .glb)",
        default="Optimized_Scene"
    )

    staging_active: BoolProperty(default=False)

# ─────────────────────────────────────────────────────────────────────────────
# OPERATORS
# ─────────────────────────────────────────────────────────────────────────────

class GLB_OT_ApplyStaging(Operator):
    bl_idname = "glb_optimizer.apply_staging"
    bl_label = "Apply Preview"
    bl_description = "Add a temporary Decimate modifier preview to the selected meshes"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(context.selected_objects)

    def execute(self, context):
        props = context.scene.glb_optimizer
        level = props.optimization_level
        mesh_objects = [o for o in context.selected_objects if o.type == 'MESH']

        for obj in mesh_objects:
            apply_staging_decimate(obj, level)

        props.staging_active = True
        return {'FINISHED'}

class GLB_OT_ClearStaging(Operator):
    bl_idname = "glb_optimizer.clear_staging"
    bl_label = "Clear Preview"
    bl_description = "Remove the temporary Decimate preview from the selected meshes"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        props = context.scene.glb_optimizer
        mesh_objects = [o for o in context.selected_objects if o.type == 'MESH']
        for obj in mesh_objects:
            remove_staging_decimate(obj)
        props.staging_active = False
        return {'FINISHED'}

class GLB_OT_ExportSelected(Operator):
    bl_idname = "glb_optimizer.export_selected"
    bl_label = "Export Selection"
    bl_description = "Optimize and export the selected hierarchy as GLB with WebP textures"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return bool(context.selected_objects)

    def execute(self, context):
        props = context.scene.glb_optimizer
        level = props.optimization_level
        target_density = get_target_density_from_level(level)
        max_resolution = int(props.max_texture_resolution)
        webp_quality = props.webp_quality
        export_dir = bpy.path.abspath(props.export_path)

        if not export_dir:
            self.report({'ERROR'}, "Invalid export path.")
            return {'CANCELLED'}

        os.makedirs(export_dir, exist_ok=True)
        
        selected_objs = set(context.selected_objects)
        root_objects = [obj for obj in selected_objs if obj.parent not in selected_objs]

        if not root_objects:
            self.report({'WARNING'}, "No valid object selected.")
            return {'CANCELLED'}

        temp_dir = tempfile.mkdtemp(prefix="glb_optimizer_")
        remapped_textures = {}
        exported_files = []

        try:
            all_materials = []
            mat_names_seen = set()
            
            def gather_materials(obj):
                if obj.type == 'MESH':
                    for slot in obj.material_slots:
                        if slot.material and slot.material.name not in mat_names_seen:
                            all_materials.append(slot.material)
                            mat_names_seen.add(slot.material.name)
                for child in obj.children:
                    if child in selected_objs:
                        gather_materials(child)

            for root in root_objects:
                gather_materials(root)

            if not _pillow_available():
                ensure_pillow()

            remapped_textures = remap_material_textures_to_webp(
                all_materials, max_resolution, webp_quality, temp_dir
            )

            decimate_added = []
            
            for root in root_objects:
                hierarchy_meshes = []
                def get_mesh_children(o):
                    if o.type == 'MESH' and o in selected_objs:
                        hierarchy_meshes.append(o)
                    for child in o.children:
                        if child in selected_objs:
                            get_mesh_children(child)
                get_mesh_children(root)

                for mesh_obj in hierarchy_meshes:
                    num_faces, density = compute_smart_density(mesh_obj)
                    if density > target_density and target_density > 0:
                        ratio = min(target_density / density, 1.0)
                        remove_staging_decimate(mesh_obj)
                        mod = mesh_obj.modifiers.new(name=DECIMATE_MOD_NAME, type='DECIMATE')
                        mod.decimate_type = 'COLLAPSE'
                        mod.ratio = ratio
                        decimate_added.append(mesh_obj)

            if props.export_mode == 'SEPARATE':
                for root in root_objects:
                    glb_path = export_object_as_glb(root, export_dir, apply_modifiers=True)
                    exported_files.append(glb_path)
                
                mat_paths = export_individual_materials(all_materials, export_dir)
                exported_files.extend(mat_paths)

            elif props.export_mode == 'SINGLE':
                bpy.ops.object.select_all(action='DESELECT')
                for root in root_objects:
                    root.select_set(True)
                    def select_hier(o):
                        for child in o.children:
                            if child in selected_objs:
                                child.select_set(True)
                                select_hier(child)
                    select_hier(root)

                bpy.context.view_layer.objects.active = root_objects[0]
                safe_name = "".join([c if c.isalnum() or c in (' ', '-', '_') else "_" for c in props.single_file_name]).strip()
                if not safe_name: safe_name = "Optimized_Scene"
                single_path = os.path.join(export_dir, f"{safe_name}.glb")

                bpy.ops.export_scene.gltf(
                    filepath=single_path,
                    export_format='GLB',
                    use_selection=True,
                    export_yup=True,
                    export_apply=True,
                    export_normals=True,
                    export_tangents=True,
                    export_texcoords=True,
                    export_materials='EXPORT',
                    export_image_format='AUTO',
                    export_texture_dir="",
                    export_cameras=False,
                    export_lights=False,
                    export_skins=False,
                    export_morph=False,
                    export_draco_mesh_compression_enable=True,
                    export_draco_mesh_compression_level=6,
                    export_draco_position_quantization=14,
                    export_draco_normal_quantization=10,
                    export_draco_texcoord_quantization=12,
                    export_extras=False,
                    export_hierarchy_flatten_objs=False,
                )
                exported_files.append(single_path)

            for mesh_obj in decimate_added:
                remove_staging_decimate(mesh_obj)

        except Exception as e:
            self.report({'ERROR'}, f"Export failed: {e}")
            return {'CANCELLED'}

        finally:
            restore_material_textures(remapped_textures)
            try:
                shutil.rmtree(temp_dir, ignore_errors=True)
            except Exception:
                pass
            for obj in context.selected_objects:
                remove_staging_decimate(obj)

        self.report({'INFO'}, f"Export completed: {len(exported_files)} file(s) written.")
        return {'FINISHED'}

# ─────────────────────────────────────────────────────────────────────────────
# UI PANEL
# ─────────────────────────────────────────────────────────────────────────────

class GLB_PT_OptimizerPanel(Panel):
    bl_label = "GLB Optimizer Pro"
    bl_idname = "GLB_PT_optimizer_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "GLB Optimizer"

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        layout = self.layout
        props = context.scene.glb_optimizer

        box = layout.box()
        row = box.row()
        row.label(text="WebP engine:")
        if _pillow_available():
            row.label(text="Pillow", icon='CHECKMARK')
        else:
            row.label(text="Blender native", icon='INFO')

        col = layout.column(align=True)
        col.label(text="Optimization", icon='SETTINGS')
        col.prop(props, "optimization_level", slider=True)
        col.prop(props, "max_texture_resolution")
        col.prop(props, "webp_quality", slider=True)

        col = layout.column(align=True)
        col.label(text="Export destination", icon='FILE_FOLDER')
        col.prop(props, "export_path", text="")

        staging_box = layout.box()
        staging_box.label(text="1. Preview (non-destructive)", icon='HIDE_OFF')
        col = staging_box.column(align=True)

        row = col.row(align=True)
        row.operator("glb_optimizer.apply_staging", text="Apply Preview",
                     icon_value=_icon())

        clear_row = col.row(align=True)
        if props.staging_active:
            clear_row.alert = True
        clear_row.operator("glb_optimizer.clear_staging", text="Clear Preview",
                           icon='X')

        export_box = layout.box()
        export_box.label(text="2. Export GLB", icon='EXPORT')

        export_col = export_box.column(align=True)
        export_col.prop(props, "export_mode", text="")

        if props.export_mode == 'SINGLE':
            export_col.prop(props, "single_file_name", text="Name")

        export_col.separator()
        export_col.scale_y = 1.5
        export_col.operator("glb_optimizer.export_selected", text="Export Selection",
                            icon_value=_icon())

# ─────────────────────────────────────────────────────────────────────────────
# REGISTRATION
# ─────────────────────────────────────────────────────────────────────────────

CLASSES = [
    GLBOptimizerProperties,
    GLB_OT_ApplyStaging,
    GLB_OT_ClearStaging,
    GLB_OT_ExportSelected,
    GLB_PT_OptimizerPanel,
]

def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.glb_optimizer = bpy.props.PointerProperty(type=GLBOptimizerProperties)
    _icon()

def unregister():
    global _preview
    if hasattr(bpy.types.Scene, "glb_optimizer"):
        del bpy.types.Scene.glb_optimizer
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None

if __name__ == "__main__":
    register()