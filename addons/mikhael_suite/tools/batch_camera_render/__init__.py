bl_info = {
    "name": "Batch Camera Render",
    "author": "Michele Faccoli",
    "version": (1, 0, 0),
    "blender": (5, 0, 0),
    "location": "Properties > Render > Batch Camera Render",
    "description": "Queue cameras and render them one after another in a background Blender process",
    "category": "Render",
}

import json
import os
import subprocess
import tempfile

import bpy
import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed

_preview = None


def _icon():
    """Return the addon icon id, loading the preview collection on first use."""
    global _preview
    if _preview is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        _preview = bpy.utils.previews.new()
        _preview.load("main", path, 'IMAGE')
    return _preview["main"].icon_id


# --- DATA ---

class SimpleBatchJob(bpy.types.PropertyGroup):
    is_enabled: bpy.props.BoolProperty(
        name="Enabled",
        description="Include this camera in the batch render",
        default=True
    )
    camera: bpy.props.PointerProperty(
        name="Camera",
        type=bpy.types.Object,
        description="Camera to render",
        poll=lambda self, obj: obj.type == 'CAMERA'
    )
    frame_start: bpy.props.IntProperty(
        name="Start",
        description="First frame rendered for this camera",
        default=1, min=1
    )
    frame_end: bpy.props.IntProperty(
        name="End",
        description="Last frame rendered for this camera",
        default=250, min=1
    )


def _collect_jobs(scene):
    """Valid, enabled queue entries as (camera_name, frame_start, frame_end)."""
    return [
        (item.camera.name, item.frame_start, item.frame_end)
        for item in scene.batch_jobs
        if item.is_enabled and item.camera and item.camera.type == 'CAMERA'
    ]


def _output_pattern(scene):
    """Preview of the per-camera file name, mirroring the background worker logic."""
    raw = bpy.path.abspath(scene.render.filepath)
    if not raw or raw.endswith(("/", "\\")):
        return "<camera>_render####"
    name = os.path.basename(os.path.normpath(raw))
    return "<camera>_" + name if name else "<camera>_render####"


# --- UILIST ---

class RENDER_UL_batch_jobs(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {'DEFAULT', 'COMPACT'}:
            row = layout.row(align=True)
            row.prop(item, "is_enabled", text="")

            sub = row.row(align=True)
            sub.enabled = item.is_enabled
            sub.prop(item, "camera", text="", icon='CAMERA_DATA')
            sub = row.row(align=True)
            sub.enabled = item.is_enabled
            sub.prop(item, "frame_start", text="")
            sub.label(text="-")
            sub.prop(item, "frame_end", text="")
        elif self.layout_type == 'GRID':
            layout.alignment = 'CENTER'
            layout.label(text="", icon_value=icon)


# --- OPERATORS ---

WORKER_TEMPLATE = '''
import json
import os
import shutil

import bpy

TEMP_DIR = __TEMP_DIR__
JSON_PATH = __JSON_PATH__
PLAYBLAST = __PLAYBLAST__

with open(JSON_PATH, "r", encoding="utf-8") as f:
    jobs = json.load(f)

scene = bpy.context.scene
raw_output = bpy.path.abspath(scene.render.filepath)
if raw_output.endswith(("/", "\\\\")):
    # Output path is a folder: keep it, frames are named "<camera>_####".
    base_dir, filename = raw_output.rstrip("/\\\\"), "render"
else:
    abs_output = os.path.normpath(raw_output)
    base_dir = os.path.dirname(abs_output) or os.path.dirname(bpy.data.filepath)
    filename = os.path.basename(abs_output) or "render"

if PLAYBLAST:
    scene.render.engine = 'BLENDER_WORKBENCH'
    print("\\n[PLAYBLAST: Workbench engine]\\n")
    # Workbench shading: object colors + wireframe
    shading = scene.display.shading
    shading.color_type = 'OBJECT'
    shading.light = 'STUDIO'
    shading.show_shadows = True
    shading.shadow_intensity = 0.3
    shading.show_object_outline = True
    shading.show_xray_wireframe = True
    shading.xray_alpha_wireframe = 1.0
    shading.wireframe_color_type = 'OBJECT'


for job in jobs:
    cam_name = job["camera"]
    start = job["start"]
    end = job["end"]

    cam_obj = bpy.data.objects.get(cam_name)
    if cam_obj is None:
        print("\\n[SKIPPED] camera not found: " + cam_name + "\\n")
        continue

    scene.camera = cam_obj
    scene.frame_start = start
    scene.frame_end = end
    scene.render.filepath = os.path.join(base_dir, cam_name + "_" + filename)

    print("\\n--- RENDER START: " + cam_name + " (frames " + str(start) + "-" + str(end) + ") ---\\n")
    bpy.ops.render.render(animation=True)

shutil.rmtree(TEMP_DIR, ignore_errors=True)
'''


class RENDER_OT_start_background_batch(bpy.types.Operator):
    bl_idname = "render.start_background_batch"
    bl_label = "Start Background Batch"
    bl_description = (
        "Render every enabled camera in a separate Blender process. "
        "Each camera writes <camera>_<render filepath> next to the current output path"
    )

    @classmethod
    def poll(cls, context):
        return bool(_collect_jobs(context.scene))

    def execute(self, context):
        if not bpy.data.filepath or bpy.data.is_dirty:
            self.report({'ERROR'}, "Save the .blend file before starting the batch")
            return {'CANCELLED'}

        scene = context.scene
        jobs_data = _collect_jobs(scene)
        if not jobs_data:
            self.report({'ERROR'}, "No enabled and valid camera in the queue")
            return {'CANCELLED'}

        temp_dir = tempfile.mkdtemp(prefix="batch_camera_render_")
        json_path = os.path.join(temp_dir, "jobs.json")
        script_path = os.path.join(temp_dir, "worker.py")

        try:
            with open(json_path, 'w', encoding="utf-8") as f:
                json.dump(
                    [{"camera": c, "start": s, "end": e} for c, s, e in jobs_data], f
                )
            worker_code = (
                WORKER_TEMPLATE
                .replace("__TEMP_DIR__", repr(temp_dir))
                .replace("__JSON_PATH__", repr(json_path))
                .replace("__PLAYBLAST__", repr(scene.batch_render_type == 'PLAYBLAST'))
            )
            with open(script_path, 'w', encoding="utf-8") as f:
                f.write(worker_code)
        except OSError as ex:
            self.report({'ERROR'}, "Cannot write temporary files: %s" % ex)
            return {'CANCELLED'}

        # Same Blender build, same .blend, worker script in a temp folder.
        cmd = [bpy.app.binary_path, "-b", bpy.data.filepath, "-P", script_path]

        try:
            if os.name == 'nt':
                subprocess.Popen(cmd, creationflags=subprocess.CREATE_NEW_CONSOLE)
            else:
                subprocess.Popen(cmd)
        except OSError as ex:
            self.report({'ERROR'}, "Cannot start background Blender: %s" % ex)
            return {'CANCELLED'}

        self.report({'INFO'}, "Batch started (%d cameras). Watch the new console window." % len(jobs_data))
        return {'FINISHED'}


# --- QUEUE MANAGEMENT ---

class RENDER_OT_add_job(bpy.types.Operator):
    bl_idname = "render.add_job"
    bl_label = "Add Camera"
    bl_description = "Append the active scene camera (or an empty entry) to the queue"

    def execute(self, context):
        scene = context.scene
        item = scene.batch_jobs.add()
        cam = scene.camera
        if cam is not None and cam.type == 'CAMERA':
            item.camera = cam
            item.frame_start = scene.frame_start
            item.frame_end = scene.frame_end
        scene.batch_job_index = len(scene.batch_jobs) - 1
        return {'FINISHED'}


class RENDER_OT_remove_job(bpy.types.Operator):
    bl_idname = "render.remove_job"
    bl_label = "Remove Camera"
    bl_description = "Remove the selected entry from the queue"

    @classmethod
    def poll(cls, context):
        scene = context.scene
        return 0 <= scene.batch_job_index < len(scene.batch_jobs)

    def execute(self, context):
        scene = context.scene
        idx = scene.batch_job_index
        scene.batch_jobs.remove(idx)
        scene.batch_job_index = max(0, min(idx, len(scene.batch_jobs) - 1))
        return {'FINISHED'}


class RENDER_OT_move_job(bpy.types.Operator):
    bl_idname = "render.move_job"
    bl_label = "Move Camera"
    bl_description = "Move the selected entry up or down in the render order"

    direction: bpy.props.EnumProperty(items=[('UP', "Up", ""), ('DOWN', "Down", "")])

    @classmethod
    def poll(cls, context):
        return len(context.scene.batch_jobs) > 1

    def execute(self, context):
        scene = context.scene
        idx = scene.batch_job_index
        list_len = len(scene.batch_jobs)

        if self.direction == 'UP' and idx > 0:
            scene.batch_jobs.move(idx, idx - 1)
            scene.batch_job_index -= 1
        elif self.direction == 'DOWN' and idx < list_len - 1:
            scene.batch_jobs.move(idx, idx + 1)
            scene.batch_job_index += 1

        return {'FINISHED'}


class RENDER_OT_clear_jobs(bpy.types.Operator):
    bl_idname = "render.clear_jobs"
    bl_label = "Clear Queue"
    bl_description = "Remove every entry from the queue"

    @classmethod
    def poll(cls, context):
        return bool(context.scene.batch_jobs)

    def execute(self, context):
        context.scene.batch_jobs.clear()
        context.scene.batch_job_index = 0
        return {'FINISHED'}


# --- PANEL ---

class RENDER_PT_background_batch_panel(bpy.types.Panel):
    bl_label = "Batch Camera Render"
    bl_idname = "RENDER_PT_background_batch_panel"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = "render"
    bl_description = (
        "Queue cameras and render them in a background Blender process. "
        "Each camera writes <camera>_<output filename> next to the scene output path"
    )

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        jobs = scene.batch_jobs

        layout.prop(scene, "batch_render_type", expand=True)
        layout.separator()

        # Queue list with side controls
        row = layout.row()
        row.template_list(
            "RENDER_UL_batch_jobs", "", scene, "batch_jobs", scene, "batch_job_index",
            rows=4
        )

        col = row.column(align=True)
        col.operator("render.add_job", icon='ADD', text="")
        col.operator("render.remove_job", icon='REMOVE', text="")
        col.separator()
        col.operator("render.move_job", icon='TRIA_UP', text="").direction = 'UP'
        col.operator("render.move_job", icon='TRIA_DOWN', text="").direction = 'DOWN'
        col.separator()
        col.operator("render.clear_jobs", icon='TRASH', text="")

        if not jobs:
            layout.label(text="Add at least one camera to the queue", icon='INFO')
        else:
            enabled = len(_collect_jobs(scene))
            layout.label(
                text="%d of %d cameras enabled" % (enabled, len(jobs)),
                icon='CAMERA_DATA' if enabled else 'ERROR'
            )

        # Resulting output pattern for the current scene output path
        layout.label(text="Output name: " + _output_pattern(scene), icon='FILE_IMAGE')

        layout.separator()
        col = layout.column()
        col.scale_y = 1.3
        col.operator("render.start_background_batch", text="Start Background Batch",
                     icon_value=_icon())

        if not bpy.data.filepath or bpy.data.is_dirty:
            layout.label(text="Save the .blend before starting", icon='ERROR')
        else:
            layout.label(text="Runs in a new console window - close it to cancel", icon='CONSOLE')


# --- REGISTRATION ---

classes = (
    SimpleBatchJob,
    RENDER_UL_batch_jobs,
    RENDER_OT_add_job,
    RENDER_OT_remove_job,
    RENDER_OT_move_job,
    RENDER_OT_clear_jobs,
    RENDER_OT_start_background_batch,
    RENDER_PT_background_batch_panel,
)


def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    for cls in classes:
        bpy.utils.register_class(cls)

    bpy.types.Scene.batch_jobs = bpy.props.CollectionProperty(type=SimpleBatchJob)
    bpy.types.Scene.batch_job_index = bpy.props.IntProperty(name="Queue Index", default=0)

    bpy.types.Scene.batch_render_type = bpy.props.EnumProperty(
        name="Render Type",
        items=[
            ('FULL', "Full Render", "Render with the current scene render settings"),
            ('PLAYBLAST', "Playblast", "Fast preview with the Workbench engine (object colors, shadows, outlines)"),
        ],
        default='FULL'
    )


def unregister():
    global _preview

    del bpy.types.Scene.batch_render_type
    del bpy.types.Scene.batch_job_index
    del bpy.types.Scene.batch_jobs

    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)

    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None


if __name__ == "__main__":
    register()
