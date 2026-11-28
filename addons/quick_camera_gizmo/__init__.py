bl_info = {
    "name": "Quick Camera Gizmo",
    "author": "Michele Faccoli",
    "version": (1, 0, 0),
    "blender": (5, 0, 0),
    "location": "3D Viewport > Top-Left (Camera View)",
    "description": (
        "On-screen button in Camera View to select the active camera, "
        "open Camera Properties and switch cameras from a popup menu"
    ),
    "category": "3D View",
}

import os

import bpy
import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed
from bpy.props import BoolProperty, IntProperty, StringProperty
from bpy.types import AddonPreferences, GizmoGroup, Menu, Operator

_preview = None


def _icon():
    """Custom add-on icon id; 0 in background or when icons/icon.png is missing."""
    global _preview
    if bpy.app.background:
        return 0
    if _preview is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        _preview = bpy.utils.previews.new()
        _preview.load("main", path, 'IMAGE')
    return _preview["main"].icon_id


def get_active_camera(context):
    """Active viewport camera (local camera if set, otherwise scene.camera)."""
    space = getattr(context, "space_data", None)
    if space and space.type == 'VIEW_3D' and space.use_local_camera and space.camera:
        return space.camera
    scene = getattr(context, "scene", None)
    return scene.camera if scene else None


def activate_and_select_camera(context, cam_obj):
    """Select cam_obj, make it the active object and open the Camera Properties tab."""
    if cam_obj is None or cam_obj.type != 'CAMERA':
        return False

    view_layer = getattr(context, "view_layer", None)
    if view_layer is None or cam_obj.name not in view_layer.objects:
        return False

    # Leave Edit/Sculpt/... modes safely before touching selection.
    if context.mode != 'OBJECT':
        try:
            bpy.ops.object.mode_set(mode='OBJECT')
        except RuntimeError:
            pass

    for obj in list(context.selected_objects):
        try:
            obj.select_set(False)
        except RuntimeError:
            pass

    try:
        if not cam_obj.hide_viewport and not cam_obj.hide_get():
            cam_obj.select_set(True)
    except RuntimeError:
        pass

    view_layer.objects.active = cam_obj

    # Focus the Properties editor on the Camera data tab.
    screen = getattr(context, "screen", None)
    if screen:
        for area in screen.areas:
            if area.type == 'PROPERTIES':
                space = area.spaces.active
                if space:
                    try:
                        space.context = 'DATA'
                    except (TypeError, AttributeError):
                        pass
    return True


class QuickCameraGizmoPreferences(AddonPreferences):
    bl_idname = __name__

    offset_x: IntProperty(
        name="Offset X",
        description="Horizontal distance from the left edge (pixels at UI scale 1.0)",
        default=136,
        min=10,
        max=800,
    )
    offset_y: IntProperty(
        name="Offset Y",
        description="Vertical distance from the top edge (pixels at UI scale 1.0)",
        default=18,
        min=10,
        max=400,
    )
    only_in_camera_view: BoolProperty(
        name="Camera View Only",
        description="Show the button only while the 3D Viewport is in Camera View",
        default=True,
    )

    def draw(self, context):
        layout = self.layout
        layout.label(text="Button Position", icon_value=_icon())
        layout.prop(self, "only_in_camera_view")
        row = layout.row(align=True)
        row.prop(self, "offset_x")
        row.prop(self, "offset_y")


class VIEW3D_OT_quick_camera_switch(Operator):
    bl_idname = "view3d.quick_camera_switch"
    bl_label = "Switch Active Camera"
    bl_description = "Make this camera active, enter Camera View and show its properties"
    bl_options = {'REGISTER', 'UNDO'}

    camera_name: StringProperty(name="Camera Name")

    def execute(self, context):
        cam = bpy.data.objects.get(self.camera_name)
        if not cam or cam.type != 'CAMERA':
            self.report({'WARNING'}, f"Camera '{self.camera_name}' not found")
            return {'CANCELLED'}

        space = getattr(context, "space_data", None)
        if space and space.type == 'VIEW_3D' and space.use_local_camera:
            space.camera = cam
        else:
            context.scene.camera = cam

        r3d = getattr(context, "region_data", None)
        if r3d and r3d.view_perspective != 'CAMERA':
            r3d.view_perspective = 'CAMERA'

        activate_and_select_camera(context, cam)
        return {'FINISHED'}


class VIEW3D_MT_quick_camera_select(Menu):
    bl_idname = "VIEW3D_MT_quick_camera_select"
    bl_label = "Cameras"

    def draw(self, context):
        layout = self.layout
        scene = getattr(context, "scene", None)
        if scene is None:
            layout.label(text="No scene", icon='INFO')
            return

        active_cam = get_active_camera(context)
        cameras = sorted(
            (obj for obj in scene.objects if obj.type == 'CAMERA'),
            key=lambda o: o.name.lower(),
        )

        layout.label(text="Active Camera", icon_value=_icon())

        if not cameras:
            layout.label(text="No cameras in this scene", icon='INFO')
            return

        for cam in cameras:
            is_active = active_cam is not None and cam == active_cam
            icon = 'RADIOBUT_ON' if is_active else 'RADIOBUT_OFF'
            op = layout.operator(
                VIEW3D_OT_quick_camera_switch.bl_idname,
                text=cam.name,
                icon=icon,
            )
            op.camera_name = cam.name


class VIEW3D_OT_quick_camera_menu(Operator):
    bl_idname = "view3d.quick_camera_menu"
    bl_label = "Camera Properties & Menu"
    bl_description = (
        "Select the active camera, open Camera Properties and show the popup "
        "menu to switch camera"
    )

    def execute(self, context):
        active_cam = get_active_camera(context)
        if active_cam is not None:
            activate_and_select_camera(context, active_cam)

        bpy.ops.wm.call_menu(name=VIEW3D_MT_quick_camera_select.bl_idname)
        return {'FINISHED'}


class VIEW3D_GGT_quick_camera(GizmoGroup):
    bl_idname = "VIEW3D_GGT_quick_camera"
    bl_label = "Quick Camera Gizmo"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_options = {'PERSISTENT', 'SCALE'}

    @classmethod
    def poll(cls, context):
        space = context.space_data
        r3d = context.region_data
        if not space or space.type != 'VIEW_3D' or not r3d:
            return False
        if bpy.app.background:
            return False

        addon = context.preferences.addons.get(__name__)
        only_cam = addon.preferences.only_in_camera_view if addon else True
        if only_cam and r3d.view_perspective != 'CAMERA':
            return False
        return True

    def setup(self, context):
        gz = self.gizmos.new("GIZMO_GT_button_2d")
        gz.target_set_operator(VIEW3D_OT_quick_camera_menu.bl_idname)
        gz.draw_options = {'BACKDROP', 'OUTLINE'}
        gz.icon = 'CAMERA_DATA'
        gz.scale_basis = (80 * 0.35) / 2
        gz.show_drag = False
        gz.use_tooltip = True
        gz.line_width = 1.5

        gz.color = 0.15, 0.15, 0.15
        gz.alpha = 0.65
        gz.backdrop_fill_alpha = 0.55

        gz.color_highlight = 0.35, 0.55, 0.85
        gz.alpha_highlight = 0.95

        self.cam_gizmo = gz

    def draw_prepare(self, context):
        region = context.region
        area = context.area
        prefs = context.preferences
        ui_scale = prefs.system.ui_scale

        addon = prefs.addons.get(__name__)
        offset_x = addon.preferences.offset_x if addon else 136
        offset_y = addon.preferences.offset_y if addon else 18

        left_pad = 0
        top_pad = 0
        if prefs.system.use_region_overlap and area:
            for r in area.regions:
                if r.type == 'TOOLS' and r.width > 1:
                    left_pad += r.width
                elif (
                    r.type in {'HEADER', 'TOOL_HEADER'}
                    and r.height > 1
                    and r.alignment == 'TOP'
                ):
                    top_pad += r.height

        self.cam_gizmo.matrix_basis[0][3] = left_pad + offset_x * ui_scale
        self.cam_gizmo.matrix_basis[1][3] = region.height - top_pad - offset_y * ui_scale


CLASSES = (
    QuickCameraGizmoPreferences,
    VIEW3D_OT_quick_camera_switch,
    VIEW3D_MT_quick_camera_select,
    VIEW3D_OT_quick_camera_menu,
    VIEW3D_GGT_quick_camera,
)


def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    global _preview
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None


if __name__ == "__main__":
    register()
