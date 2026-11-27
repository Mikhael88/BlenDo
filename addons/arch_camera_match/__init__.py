bl_info = {
    "name": "Arch Camera Match",
    "author": "Michele Faccoli",
    "version": (1, 4, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Sidebar > Arch Match",
    "description": "Match a camera to a photo with ground pins, vanishing lines, tilt-shift and volume blockout",
    "category": "Camera",
}

import os

import bpy
import bpy.utils.previews
import blf
import gpu
import math
import numpy as np
from gpu_extras.batch import batch_for_shader
from mathutils import Vector, Matrix, Euler
from bpy_extras.view3d_utils import location_3d_to_region_2d

_preview = None


def _icon():
    """Lazy custom icon id (0 in background mode, which is expected)."""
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


# ------------------------------------------------------------------------
# Scene Settings & Properties
# ------------------------------------------------------------------------

def on_settings_update(self, context):
    try:
        if context and context.scene and context.scene.camera and getattr(self, "solved_focal", 0) > 0:
            sol = solve_architectural_camera(self, context.scene)
            if sol:
                cam_obj = context.scene.camera
                cam = cam_obj.data
                cam.lens = sol["focal_mm"]
                cam.shift_x = sol["shift_x"]
                cam.shift_y = sol["shift_y"]
                cam_obj.rotation_euler = sol["euler"]
                cam_obj.location = sol["position"]
                self.solved_shift_x = sol["shift_x"]
                self.solved_shift_y = sol["shift_y"]
                self.solved_focal = sol["focal_mm"]
                if context.area:
                    context.area.tag_redraw()
    except Exception:
        pass


class ArchCameraMatchSettings(bpy.types.PropertyGroup):
    solve_mode: bpy.props.EnumProperty(
        name="Perspective Type",
        description="Select the geometry of the scene",
        items=[
            ('COURTYARD', "Courtyard / 1-Point (Frontal)", "Both building wings run parallel towards the back of the courtyard"),
            ('CORNER', "Corner / 2-Point (Angular)", "Building seen on an external corner"),
        ],
        default='COURTYARD'
    )

    camera_height: bpy.props.FloatProperty(
        name="Camera Height (Z)",
        description="Camera height above the floor (typical eye level: 1.50 m - 1.70 m)",
        default=1.60,
        min=0.1,
        max=50.0,
        unit='LENGTH',
        update=on_settings_update
    )

    manual_focal: bpy.props.FloatProperty(
        name="Lens Focal Length (mm)",
        description="Adjust the focal length to compress or extend perceived depth live",
        default=16.0,
        min=8.0,
        max=150.0,
        update=on_settings_update
    )
    
    # Ground Pins (UV coordinates on ground plane Z = 0)
    origin_u: bpy.props.FloatProperty(name="Origin U", default=0.19, min=-2.0, max=2.0)
    origin_v: bpy.props.FloatProperty(name="Origin V", default=0.26, min=-2.0, max=2.0)

    pin_back_u: bpy.props.FloatProperty(name="Back Wall U", default=0.38, min=-2.0, max=2.0)
    pin_back_v: bpy.props.FloatProperty(name="Back Wall V", default=0.37, min=-2.0, max=2.0)

    pin_planter_u: bpy.props.FloatProperty(name="Planter U", default=0.40, min=-2.0, max=2.0)
    pin_planter_v: bpy.props.FloatProperty(name="Planter V", default=0.23, min=-2.0, max=2.0)

    pin_right_u: bpy.props.FloatProperty(name="Right Window U", default=0.68, min=-2.0, max=2.0)
    pin_right_v: bpy.props.FloatProperty(name="Right Window V", default=0.36, min=-2.0, max=2.0)

    show_extra_pins: bpy.props.BoolProperty(
        name="Show Extra Ground Points",
        description="Show the ground points for the back wall, the planter and the right window",
        default=True
    )

    # Reference wall length
    ref_wall_length: bpy.props.FloatProperty(
        name="Left Wall Length (m)",
        description="Estimated length of the left wall (between Origin and Back Wall)",
        default=10.5,
        min=2.0,
        max=50.0,
        unit='LENGTH'
    )

    # Vanishing lines
    x1_p1: bpy.props.FloatVectorProperty(name="X1 P1", size=2, default=(0.08, 0.68))
    x1_p2: bpy.props.FloatVectorProperty(name="X1 P2", size=2, default=(0.38, 0.49))
    x2_p1: bpy.props.FloatVectorProperty(name="X2 P1", size=2, default=(0.08, 0.17))
    x2_p2: bpy.props.FloatVectorProperty(name="X2 P2", size=2, default=(0.37, 0.35))

    y1_p1: bpy.props.FloatVectorProperty(name="Y1 P1", size=2, default=(0.79, 1.00))
    y1_p2: bpy.props.FloatVectorProperty(name="Y1 P2", size=2, default=(0.64, 0.69))
    y2_p1: bpy.props.FloatVectorProperty(name="Y2 P1", size=2, default=(0.93, 0.18))
    y2_p2: bpy.props.FloatVectorProperty(name="Y2 P2", size=2, default=(0.68, 0.36))

    lock_verticals: bpy.props.BoolProperty(
        name="Lock Horizon (Tilt-Shift)",
        description="Force the horizon flat at 0.0° and compensate with Camera Shift Y",
        default=True
    )

    box_x: bpy.props.FloatProperty(name="Width X (m)", default=4.0, min=0.1, max=100.0)
    box_y: bpy.props.FloatProperty(name="Depth Y (m)", default=10.5, min=0.1, max=100.0)
    box_z: bpy.props.FloatProperty(name="Height Z (m)", default=3.2, min=0.1, max=50.0)

    solved_focal: bpy.props.FloatProperty(name="Focal Length (mm)", default=0.0)
    solved_shift_x: bpy.props.FloatProperty(name="Shift X", default=0.0)
    solved_shift_y: bpy.props.FloatProperty(name="Shift Y", default=0.0)
    solved_yaw: bpy.props.FloatProperty(name="Rotation Z (°)", default=0.0)


# ------------------------------------------------------------------------
# Geometric Solvers & Helpers
# ------------------------------------------------------------------------

def get_camera_corners_in_viewport(context):
    scene = context.scene
    cam_obj = scene.camera
    if not cam_obj or cam_obj.type != 'CAMERA':
        return None

    region = context.region
    rv3d = context.region_data
    if not rv3d or rv3d.view_perspective != 'CAMERA':
        return None

    frame = cam_obj.data.view_frame(scene=scene)
    pts = [location_3d_to_region_2d(region, rv3d, cam_obj.matrix_world @ pt) for pt in frame]
    if any(p is None for p in pts):
        return None

    return pts[2], pts[1], pts[0], pts[3]  # bl, br, tr, tl

def uv_to_screen(u, v, corners):
    bl, br, tr, tl = corners
    p_bot = bl + u * (br - bl)
    p_top = tl + u * (tr - tl)
    return p_bot + v * (p_top - p_bot)

def screen_to_uv(sx, sy, corners):
    bl, br, tr, tl = corners
    w = (br.x - bl.x)
    h = (tl.y - bl.y)
    if abs(w) < 1e-4 or abs(h) < 1e-4:
        return 0.5, 0.5
    return (sx - bl.x) / w, (sy - bl.y) / h

def line_coeff_2d(p1, p2):
    a = p1[1] - p2[1]
    b = p2[0] - p1[0]
    c = p1[0]*p2[1] - p2[0]*p1[1]
    norm = math.hypot(a, b)
    if norm < 1e-9:
        return None
    return np.array([a/norm, b/norm, c/norm])

def line_intersection_2d(p1, p2, p3, p4):
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    x4, y4 = p4
    denom = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(denom) < 1e-9:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / denom
    return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))

def solve_unified_vanishing_point(lines_pts):
    A_rows, b_rows = [], []
    for p1, p2 in lines_pts:
        coeff = line_coeff_2d(p1, p2)
        if coeff is not None:
            A_rows.append(coeff[:2])
            b_rows.append(-coeff[2])
    if len(A_rows) < 2:
        return None
    vp, _, _, _ = np.linalg.lstsq(np.vstack(A_rows), np.array(b_rows), rcond=None)
    return float(vp[0]), float(vp[1])

def solve_architectural_camera(settings, scene):
    cam_obj = scene.camera
    if not cam_obj or cam_obj.type != 'CAMERA':
        return None

    res_x = scene.render.resolution_x
    res_y = scene.render.resolution_y
    if res_x == 0 or res_y == 0:
        return None
    aspect = res_x / res_y
    sensor_w = cam_obj.data.sensor_width

    if settings.solve_mode == 'COURTYARD':
        all_lines = [
            (settings.x1_p1, settings.x1_p2),
            (settings.x2_p1, settings.x2_p2),
            (settings.y1_p1, settings.y1_p2),
            (settings.y2_p1, settings.y2_p2)
        ]
        vp = solve_unified_vanishing_point(all_lines)
        if not vp:
            return None

        u_vp, v_vp = vp
        v_horizon = v_vp

        shift_x = u_vp - 0.5
        shift_y = v_horizon - 0.5
        focal_mm = settings.manual_focal

        cam_euler = Euler((math.radians(90.0), 0.0, 0.0), 'XYZ')

        h_cam = settings.camera_height
        u0, v0 = settings.origin_u, settings.origin_v

        x_cam = (u0 - u_vp) * (sensor_w / focal_mm)
        y_cam = (v0 - v_vp) * ((sensor_w / aspect) / focal_mm)

        if abs(y_cam) > 1e-5 and y_cam < 0:
            t = h_cam / (-y_cam)
            cam_pos = Vector((-t * x_cam, -t, h_cam))
        else:
            cam_pos = Vector((0.0, -8.0, h_cam))

        return {
            "mode": "COURTYARD",
            "focal_mm": focal_mm,
            "shift_x": shift_x,
            "shift_y": shift_y,
            "euler": cam_euler,
            "position": cam_pos,
            "v_horizon": v_horizon,
            "u_vp": u_vp,
            "v_vp": v_vp,
            "yaw_deg": 0.0
        }
    else:
        vpx = line_intersection_2d(settings.x1_p1, settings.x1_p2, settings.x2_p1, settings.x2_p2)
        vpy = line_intersection_2d(settings.y1_p1, settings.y1_p2, settings.y2_p1, settings.y2_p2)
        if not vpx or not vpy:
            return None

        if settings.lock_verticals:
            v_horizon = (vpx[1] + vpy[1]) / 2.0
            shift_y = v_horizon - 0.5
            shift_x = 0.0
            roll = 0.0
        else:
            du = vpy[0] - vpx[0]
            slope = (vpy[1] - vpx[1]) / du if abs(du) > 1e-6 else 0.0
            v_horizon = vpx[1] + slope * (0.5 - vpx[0])
            shift_y = v_horizon - 0.5
            shift_x = 0.0
            roll = math.atan(slope / aspect)

        dx_left = max(0.05, 0.5 - vpx[0])
        dx_right = max(0.05, vpy[0] - 0.5)
        f_norm = math.sqrt(dx_left * dx_right)
        focal_mm = f_norm * sensor_w

        theta_x = math.atan(dx_left / f_norm)
        theta_y = math.atan(dx_right / f_norm)
        yaw = math.atan2(math.sin(theta_x), -math.cos(theta_x))
        cam_euler = Euler((math.radians(90.0), roll, yaw + math.radians(90.0) + theta_y), 'XYZ')

        uo = settings.origin_u - 0.5
        vo = (settings.origin_v - v_horizon) / aspect
        rot_mat = cam_euler.to_matrix()
        ray_cam = Vector((uo, vo, -f_norm)).normalized()
        ray_world = rot_mat @ ray_cam

        h_cam = settings.camera_height
        if abs(ray_world.z) > 1e-5 and ray_world.z < 0:
            t = -h_cam / ray_world.z
            cam_pos = - t * ray_world
            cam_pos.z = h_cam
        else:
            cam_pos = Vector((5.0, -8.0, h_cam))

        return {
            "mode": "CORNER",
            "focal_mm": focal_mm,
            "shift_x": shift_x,
            "shift_y": shift_y,
            "euler": cam_euler,
            "position": cam_pos,
            "v_horizon": v_horizon,
            "yaw_deg": math.degrees(cam_euler.z)
        }

def project_uv_to_ground_3d(u, v, settings, scene):
    """Computes the 3D world coordinate (X, Y, 0) on the ground plane from a UV point."""
    sol = solve_architectural_camera(settings, scene)
    if not sol:
        return None

    res_x = scene.render.resolution_x
    res_y = scene.render.resolution_y
    aspect = res_x / res_y
    sensor_w = scene.camera.data.sensor_width
    focal_mm = sol["focal_mm"]
    h_cam = settings.camera_height

    u_vp = sol.get("u_vp", 0.5 + sol["shift_x"])
    v_vp = sol["v_horizon"]

    xc = (u - u_vp) * (sensor_w / focal_mm)
    yc = (v - v_vp) * ((sensor_w / aspect) / focal_mm)

    if abs(yc) < 1e-6 or yc >= 0:
        return None

    t = h_cam / (-yc)
    cam_pos = sol["position"]

    if sol["mode"] == "COURTYARD":
        return Vector((cam_pos.x + t * xc, cam_pos.y + t, 0.0))
    else:
        rot_mat = sol["euler"].to_matrix()
        ray_world = rot_mat @ Vector((xc, yc, -1.0)).normalized()
        scale = -h_cam / ray_world.z
        return cam_pos + scale * ray_world


# ------------------------------------------------------------------------
# GPU Drawing / Overlay
# ------------------------------------------------------------------------

def get_shader_2d():
    for name in ('2D_UNIFORM_COLOR', 'UNIFORM_COLOR', 'POLYLINE_UNIFORM_COLOR'):
        try:
            return gpu.shader.from_builtin(name)
        except Exception:
            continue
    return None

def draw_circle_2d(shader, center, radius, color, segments=16):
    coords = []
    for i in range(segments):
        a1 = 2 * math.pi * i / segments
        a2 = 2 * math.pi * (i + 1) / segments
        coords.append((center[0] + radius * math.cos(a1), center[1] + radius * math.sin(a1)))
        coords.append((center[0] + radius * math.cos(a2), center[1] + radius * math.sin(a2)))
    batch = batch_for_shader(shader, 'LINES', {"pos": coords})
    shader.uniform_float("color", color)
    batch.draw(shader)

def draw_crosshair_2d(shader, center, size, color):
    b = batch_for_shader(shader, 'LINES', {"pos": [
        (center[0] - size, center[1]), (center[0] + size, center[1]),
        (center[0], center[1] - size), (center[0], center[1] + size)
    ]})
    shader.uniform_float("color", color)
    b.draw(shader)

def draw_callback_px(self, context):
    corners = get_camera_corners_in_viewport(context)
    if not corners:
        return

    settings = context.scene.arch_camera_match
    shader = get_shader_2d()
    if not shader:
        return

    gpu.state.blend_set('ALPHA')
    gpu.state.line_width_set(2.5)

    c_red = (1.0, 0.25, 0.25, 0.95)
    c_green = (0.25, 1.0, 0.35, 0.95)
    c_yellow = (1.0, 0.85, 0.15, 1.0)
    c_orange = (1.0, 0.55, 0.1, 1.0)
    c_purple = (0.85, 0.35, 1.0, 1.0)
    c_cyan = (0.1, 0.9, 1.0, 0.85)
    c_hover = (1.0, 1.0, 1.0, 1.0)

    handles_to_draw = []

    def draw_segment(p1, p2, col, k1, k2):
        s1 = uv_to_screen(p1[0], p1[1], corners)
        s2 = uv_to_screen(p2[0], p2[1], corners)
        batch = batch_for_shader(shader, 'LINES', {"pos": [(s1.x, s1.y), (s2.x, s2.y)]})
        shader.uniform_float("color", col)
        batch.draw(shader)
        handles_to_draw.append((s1, col, k1))
        handles_to_draw.append((s2, col, k2))

    # Vanishing lines
    draw_segment(settings.x1_p1, settings.x1_p2, c_red, "x1_p1", "x1_p2")
    draw_segment(settings.x2_p1, settings.x2_p2, c_red, "x2_p1", "x2_p2")
    draw_segment(settings.y1_p1, settings.y1_p2, c_green, "y1_p1", "y1_p2")
    draw_segment(settings.y2_p1, settings.y2_p2, c_green, "y2_p1", "y2_p2")

    # Horizon Line
    sol = solve_architectural_camera(settings, context.scene)
    if sol:
        v_h = sol["v_horizon"]
        h_left = uv_to_screen(-0.3, v_h, corners)
        h_right = uv_to_screen(1.3, v_h, corners)
        gpu.state.line_width_set(2.0)
        b_horiz = batch_for_shader(shader, 'LINES', {"pos": [(h_left.x, h_left.y), (h_right.x, h_right.y)]})
        shader.uniform_float("color", c_cyan)
        b_horiz.draw(shader)

        if sol["mode"] == "COURTYARD":
            vp_s = uv_to_screen(sol["u_vp"], sol["v_vp"], corners)
            draw_circle_2d(shader, (vp_s.x, vp_s.y), 8.0, c_cyan, 16)

        # 1. Ground Pin: Origin (yellow)
    orig_s = uv_to_screen(settings.origin_u, settings.origin_v, corners)
    draw_circle_2d(shader, (orig_s.x, orig_s.y), 11.0, c_yellow, 16)
    draw_crosshair_2d(shader, (orig_s.x, orig_s.y), 15.0, c_yellow)

    # Extra Ground Pins
    if settings.show_extra_pins:
        # 2. Ground Pin: Back wall left (orange)
        p_back = uv_to_screen(settings.pin_back_u, settings.pin_back_v, corners)
        draw_circle_2d(shader, (p_back.x, p_back.y), 9.0, c_orange, 16)
        draw_crosshair_2d(shader, (p_back.x, p_back.y), 12.0, c_orange)

        # 3. Ground Pin: Planter (purple)
        p_planter = uv_to_screen(settings.pin_planter_u, settings.pin_planter_v, corners)
        draw_circle_2d(shader, (p_planter.x, p_planter.y), 9.0, c_purple, 16)
        draw_crosshair_2d(shader, (p_planter.x, p_planter.y), 12.0, c_purple)

        # 4. Ground Pin: Right window base (light green)
        p_right = uv_to_screen(settings.pin_right_u, settings.pin_right_v, corners)
        draw_circle_2d(shader, (p_right.x, p_right.y), 9.0, c_green, 16)
        draw_crosshair_2d(shader, (p_right.x, p_right.y), 12.0, c_green)

        # Line connecting Origin to Back Wall (Wall length guide)
        batch_wall = batch_for_shader(shader, 'LINES', {"pos": [(orig_s.x, orig_s.y), (p_back.x, p_back.y)]})
        shader.uniform_float("color", (1.0, 0.7, 0.2, 0.6))
        batch_wall.draw(shader)

    # Draw Handles
    active_k = getattr(self, "active_handle", None)
    hover_k = getattr(self, "hover_handle", None)

    for pt, col, k in handles_to_draw:
        is_sel = (k == active_k or k == hover_k)
        draw_circle_2d(shader, (pt.x, pt.y), 8.5 if is_sel else 6.0, c_hover if is_sel else col, 12)

    gpu.state.blend_set('NONE')

    # HUD Text
    font_id = 0
    blf.size(font_id, 14)
    blf.color(font_id, 1.0, 1.0, 1.0, 0.95)
    hud_y = context.region.height - 35
    blf.position(font_id, 25, hud_y, 0)
    blf.draw(font_id, f"ARCH CAMERA MATCH | Yellow: Origin | Orange: Back L | Purple: Planter | Green: Right Window")

    if sol:
        hud_txt = f"Focal: {sol['focal_mm']:.1f} mm | Shift Y: {sol['shift_y']:.3f} | Height Z: {settings.camera_height:.2f} m"
        blf.color(font_id, 0.1, 0.9, 1.0, 1.0)
        blf.position(font_id, 25, hud_y - 24, 0)
        blf.draw(font_id, hud_txt)


# ------------------------------------------------------------------------
# Modal Calibration Operator
# ------------------------------------------------------------------------

class ARCH_OT_calibrate_modal(bpy.types.Operator):
    bl_idname = "arch_camera.calibrate_modal"
    bl_label = "Calibrate 2D Guides"
    bl_description = "Interactive on-screen mode to place vanishing lines and ground reference points"

    draw_handle = None
    active_handle = None
    hover_handle = None
    drag_start_mouse = None
    drag_start_val = None

    def get_handles_dict(self, context, corners):
        settings = context.scene.arch_camera_match
        res = {}
        for k in ["x1_p1", "x1_p2", "x2_p1", "x2_p2", "y1_p1", "y1_p2", "y2_p1", "y2_p2"]:
            val = getattr(settings, k)
            res[k] = uv_to_screen(val[0], val[1], corners)
        res["origin"] = uv_to_screen(settings.origin_u, settings.origin_v, corners)

        if settings.show_extra_pins:
            res["pin_back"] = uv_to_screen(settings.pin_back_u, settings.pin_back_v, corners)
            res["pin_planter"] = uv_to_screen(settings.pin_planter_u, settings.pin_planter_v, corners)
            res["pin_right"] = uv_to_screen(settings.pin_right_u, settings.pin_right_v, corners)

        return res

    def modal(self, context, event):
        context.area.tag_redraw()
        corners = get_camera_corners_in_viewport(context)
        if not corners:
            self.report({'WARNING'}, "Switch to the active Camera view first (Numpad 0)")
            self.cleanup(context)
            return {'CANCELLED'}

        settings = context.scene.arch_camera_match
        mouse_pos = Vector((event.mouse_region_x, event.mouse_region_y))
        handles = self.get_handles_dict(context, corners)

        # 1. Hover
        if not self.active_handle:
            self.hover_handle = None
            closest = 20.0
            for k, pt in handles.items():
                d = (pt - mouse_pos).length
                if d < closest:
                    closest = d
                    self.hover_handle = k

        # 2. Press
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            if self.hover_handle:
                self.active_handle = self.hover_handle
                self.drag_start_mouse = mouse_pos.copy()
                if self.active_handle == "origin":
                    self.drag_start_val = Vector((settings.origin_u, settings.origin_v))
                elif self.active_handle == "pin_back":
                    self.drag_start_val = Vector((settings.pin_back_u, settings.pin_back_v))
                elif self.active_handle == "pin_planter":
                    self.drag_start_val = Vector((settings.pin_planter_u, settings.pin_planter_v))
                elif self.active_handle == "pin_right":
                    self.drag_start_val = Vector((settings.pin_right_u, settings.pin_right_v))
                else:
                    self.drag_start_val = Vector(getattr(settings, self.active_handle))
                return {'RUNNING_MODAL'}

        # 3. Drag
        elif event.type == 'MOUSEMOVE' and self.active_handle:
            u, v = screen_to_uv(mouse_pos.x, mouse_pos.y, corners)
            if event.shift:
                start_u, start_v = screen_to_uv(self.drag_start_mouse.x, self.drag_start_mouse.y, corners)
                u = self.drag_start_val[0] + (u - start_u) * 0.15
                v = self.drag_start_val[1] + (v - start_v) * 0.15

            if self.active_handle == "origin":
                settings.origin_u, settings.origin_v = u, v
            elif self.active_handle == "pin_back":
                settings.pin_back_u, settings.pin_back_v = u, v
            elif self.active_handle == "pin_planter":
                settings.pin_planter_u, settings.pin_planter_v = u, v
            elif self.active_handle == "pin_right":
                settings.pin_right_u, settings.pin_right_v = u, v
            else:
                setattr(settings, self.active_handle, (u, v))
            return {'RUNNING_MODAL'}

        # 4. Release
        elif event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            self.active_handle = None
            return {'RUNNING_MODAL'}

        # 5. Confirm
        elif event.type in {'RET', 'NUMPAD_ENTER', 'SPACE'}:
            self.cleanup(context)
            bpy.ops.arch_camera.apply_solve()
            return {'FINISHED'}

        # 6. Cancel
        elif event.type in {'ESC', 'RIGHTMOUSE'}:
            self.cleanup(context)
            return {'CANCELLED'}

        return {'PASS_THROUGH'}

    def invoke(self, context, event):
        self.draw_handle = None
        self.active_handle = None
        self.hover_handle = None
        self.drag_start_mouse = None
        self.drag_start_val = None

        if context.area.type != 'VIEW_3D':
            self.report({'WARNING'}, "Run this operator from the 3D Viewport")
            return {'CANCELLED'}

        corners = get_camera_corners_in_viewport(context)
        if not corners:
            bpy.ops.view3d.view_camera()
            corners = get_camera_corners_in_viewport(context)
            if not corners:
                self.report({'WARNING'}, "Activate the Camera view first (Numpad 0)")
                return {'CANCELLED'}

        self.draw_handle = bpy.types.SpaceView3D.draw_handler_add(
            draw_callback_px, (self, context), 'WINDOW', 'POST_PIXEL'
        )
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def cleanup(self, context):
        if self.draw_handle:
            bpy.types.SpaceView3D.draw_handler_remove(self.draw_handle, 'WINDOW')
            self.draw_handle = None
        context.area.tag_redraw()


# ------------------------------------------------------------------------
# Operators: Solve, Depth-Lock & Ground Footprint
# ------------------------------------------------------------------------

class ARCH_OT_apply_solve(bpy.types.Operator):
    bl_idname = "arch_camera.apply_solve"
    bl_label = "Apply Match to Camera"
    bl_description = "Solve and apply focal length, shift Y and orientation, then place the camera in 3D space"

    def execute(self, context):
        settings = context.scene.arch_camera_match
        sol = solve_architectural_camera(settings, context.scene)
        if not sol:
            self.report({'ERROR'}, "Cannot solve: check that the guide lines converge")
            return {'CANCELLED'}

        cam_obj = context.scene.camera
        if not cam_obj:
            bpy.ops.object.camera_add()
            cam_obj = context.active_object
            context.scene.camera = cam_obj

        cam = cam_obj.data
        cam.lens = sol["focal_mm"]
        cam.shift_x = sol["shift_x"]
        cam.shift_y = sol["shift_y"]

        cam_obj.rotation_euler = sol["euler"]
        cam_obj.location = sol["position"]

        settings.solved_focal = sol["focal_mm"]
        settings.solved_shift_x = sol["shift_x"]
        settings.solved_shift_y = sol["shift_y"]
        settings.solved_yaw = sol["yaw_deg"]

        self.report({'INFO'}, f"Camera matched! Focal: {sol['focal_mm']:.1f} mm | Shift Y: {sol['shift_y']:.3f} | Z: {cam_obj.location.z:.2f} m")
        return {'FINISHED'}


class ARCH_OT_solve_focal_from_wall(bpy.types.Operator):
    bl_idname = "arch_camera.solve_focal_from_wall"
    bl_label = "Compute Focal from Left Wall"
    bl_description = "Compute the exact focal length so the left wall matches the entered length"

    def execute(self, context):
        settings = context.scene.arch_camera_match
        scene = context.scene
        res_x = scene.render.resolution_x
        res_y = scene.render.resolution_y
        aspect = res_x / res_y
        sensor_w = scene.camera.data.sensor_width
        h_cam = settings.camera_height

        # Solve unified VP
        all_lines = [
            (settings.x1_p1, settings.x1_p2),
            (settings.x2_p1, settings.x2_p2),
            (settings.y1_p1, settings.y1_p2),
            (settings.y2_p1, settings.y2_p2)
        ]
        vp = solve_unified_vanishing_point(all_lines)
        if not vp:
            self.report({'ERROR'}, "Cannot compute the vanishing point")
            return {'CANCELLED'}

        u_vp, v_vp = vp
        v0 = settings.origin_v
        v_back = settings.pin_back_v

        if v_back >= v_vp or v0 >= v_vp or v_back <= v0:
            self.report({'ERROR'}, "The back point must lie between the origin and the horizon")
            return {'CANCELLED'}

        # Depth formula: delta_Y = h_cam * (f_norm * aspect) * [ 1/(v_vp - v_back) - 1/(v_vp - v0) ]
        denom = h_cam * aspect * ((1.0 / (v_vp - v_back)) - (1.0 / (v_vp - v0)))
        f_norm = settings.ref_wall_length / denom
        f_mm = f_norm * sensor_w

        if f_mm < 8.0 or f_mm > 150.0:
            self.report({'WARNING'}, f"Unusual computed focal length: {f_mm:.1f} mm")

        settings.manual_focal = f_mm
        bpy.ops.arch_camera.apply_solve()

        self.report({'INFO'}, f"Focal length computed: {f_mm:.1f} mm")
        return {'FINISHED'}


class ARCH_OT_generate_ground_footprint(bpy.types.Operator):
    bl_idname = "arch_camera.generate_ground_footprint"
    bl_label = "Generate 3D Footprint & Ground Points"
    bl_description = "Project the ground points into 3D space at Z = 0, creating Empties and the walkable courtyard outline"

    def execute(self, context):
        settings = context.scene.arch_camera_match
        scene = context.scene

        # Compute 3D points on ground Z = 0
        p_origin = project_uv_to_ground_3d(settings.origin_u, settings.origin_v, settings, scene)
        p_back = project_uv_to_ground_3d(settings.pin_back_u, settings.pin_back_v, settings, scene)
        p_planter = project_uv_to_ground_3d(settings.pin_planter_u, settings.pin_planter_v, settings, scene)
        p_right = project_uv_to_ground_3d(settings.pin_right_u, settings.pin_right_v, settings, scene)

        if not p_origin:
            self.report({'ERROR'}, "Cannot compute ground points: check the camera calibration")
            return {'CANCELLED'}

        # Collection
        col_name = "Arch_Punti_Terra"
        if col_name in bpy.data.collections:
            col = bpy.data.collections[col_name]
        else:
            col = bpy.data.collections.new(col_name)
            scene.collection.children.link(col)

        def make_empty(name, loc):
            if name in bpy.data.objects:
                obj = bpy.data.objects[name]
                obj.location = loc
            else:
                obj = bpy.data.objects.new(name, None)
                obj.empty_display_type = 'SINGLE_ARROW'
                obj.empty_display_size = 0.6
                obj.location = loc
                col.objects.link(obj)
            return obj

        make_empty("PIN_Origine_SX", p_origin)
        if p_back: make_empty("PIN_Fondo_SX", p_back)
        if p_planter: make_empty("PIN_Aiuola", p_planter)
        if p_right: make_empty("PIN_Vetrata_DX", p_right)

        # Create Ground Perimetro Mesh
        pts_list = [p for p in [p_origin, p_back, p_right] if p is not None]
        if len(pts_list) >= 3:
            mesh_name = "Impronta_Cortile_Terra"
            if mesh_name in bpy.data.objects:
                mesh_obj = bpy.data.objects[mesh_name]
                mesh = mesh_obj.data
            else:
                mesh = bpy.data.meshes.new(mesh_name)
                mesh_obj = bpy.data.objects.new(mesh_name, mesh)
                col.objects.link(mesh_obj)

            verts = [(p.x, p.y, 0.0) for p in pts_list]
            edges = [(i, (i+1)%len(verts)) for i in range(len(verts))]
            mesh.clear_geometry()
            mesh.from_pydata(verts, edges, [])
            mesh_obj.display_type = 'WIRE'

        self.report({'INFO'}, "Ground points and 3D footprint generated")
        return {'FINISHED'}


class ARCH_OT_create_blockout(bpy.types.Operator):
    bl_idname = "arch_camera.create_blockout"
    bl_label = "Create Box & Ground Plane"
    bl_description = "Create the ground plane and a parametric volume box aligned to the building origin"

    def execute(self, context):
        settings = context.scene.arch_camera_match
        sx, sy, sz = settings.box_x, settings.box_y, settings.box_z

        if "Ground_Plane" not in bpy.data.objects:
            bpy.ops.mesh.primitive_plane_add(size=40.0, location=(0, 0, 0))
            gp = context.active_object
            gp.name = "Ground_Plane"
            gp.display_type = 'WIRE'

        box_name = "Building_Volume"
        if box_name in bpy.data.objects:
            box = bpy.data.objects[box_name]
        else:
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=(sx/2.0, sy/2.0, sz/2.0))
            box = context.active_object
            box.name = box_name
            box.scale = (sx, sy, sz)
            bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
            box.display_type = 'SOLID'
            box.show_wire = True

        context.view_layer.objects.active = box
        box.select_set(True)

        self.report({'INFO'}, f"Created volume ({sx:.1f} x {sy:.1f} x {sz:.1f} m) and ground plane")
        return {'FINISHED'}


class ARCH_OT_setup_image(bpy.types.Operator):
    bl_idname = "arch_camera.setup_image"
    bl_label = "Load Background Photo..."
    bl_description = "Load the reference photo as camera background and set the render resolution to match"
    filepath: bpy.props.StringProperty(subtype="FILE_PATH")

    def execute(self, context):
        if not self.filepath:
            return {'CANCELLED'}

        img = bpy.data.images.load(self.filepath, check_existing=True)
        w, h = img.size[0], img.size[1]
        if w == 0 or h == 0:
            self.report({'ERROR'}, "Invalid image file")
            return {'CANCELLED'}

        context.scene.render.resolution_x = w
        context.scene.render.resolution_y = h
        context.scene.render.resolution_percentage = 100

        cam_obj = context.scene.camera
        if not cam_obj:
            bpy.ops.object.camera_add()
            cam_obj = context.active_object
            context.scene.camera = cam_obj

        cam = cam_obj.data
        cam.show_background_images = True
        cam.background_images.clear()
        bg = cam.background_images.new()
        bg.image = img
        bg.alpha = 0.85
        bg.display_depth = 'BACK'

        for area in context.screen.areas:
            if area.type == 'VIEW_3D':
                for space in area.spaces:
                    if space.type == 'VIEW_3D':
                        space.region_3d.view_perspective = 'CAMERA'

        self.report({'INFO'}, f"Background photo loaded: {w} x {h} px")
        return {'FINISHED'}

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}


# ------------------------------------------------------------------------
# UI Panel
# ------------------------------------------------------------------------

class ARCH_PT_main_panel(bpy.types.Panel):
    bl_label = "Arch Camera Match"
    bl_idname = "ARCH_PT_main_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Arch Match"

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        layout = self.layout
        settings = context.scene.arch_camera_match

        # Perspective type
        box_mode = layout.box()
        box_mode.label(text="Shot Type:", icon='RESTRICT_VIEW_OFF')
        box_mode.prop(settings, "solve_mode", text="")

        # 1. Setup
        box = layout.box()
        box.label(text="1. Image & Camera Setup", icon='IMAGE_DATA')
        box.operator("arch_camera.setup_image", text="Load Background Photo...", icon='FILE_IMAGE')

        # 2. Interactive guide calibration
        box = layout.box()
        box.label(text="2. Align Guides & Ground Points", icon='GREASEPENCIL')
        col = box.column(align=True)
        col.scale_y = 1.3
        col.operator("arch_camera.calibrate_modal", text="Calibrate Guides On Screen",
                     icon_value=_icon())
        box.prop(settings, "show_extra_pins", text="Show Extra Ground Points")

        # 3. Reference depth & focal solve
        box_depth = layout.box()
        box_depth.label(text="3. Depth Constraint & Focal Length", icon='CON_DISTLIMIT')
        box_depth.prop(settings, "ref_wall_length")
        col_wf = box_depth.column(align=True)
        col_wf.scale_y = 1.2
        col_wf.operator("arch_camera.solve_focal_from_wall", text="Auto-Compute Focal from Wall", icon='AUTO')

        box_depth.prop(settings, "manual_focal")
        box_depth.prop(settings, "camera_height")

        col_apply = box_depth.column(align=True)
        col_apply.scale_y = 1.3
        col_apply.operator("arch_camera.apply_solve", text="Apply Match to Camera",
                           icon_value=_icon())

        if settings.solved_focal > 0:
            res_box = box_depth.box()
            res_box.label(text=f"Focal: {settings.solved_focal:.1f} mm")
            res_box.label(text=f"Shift Y: {settings.solved_shift_y:.3f} | Shift X: {settings.solved_shift_x:.3f}")

        # 4. Modeling blockout & ground footprint
        box_mod = layout.box()
        box_mod.label(text="4. Volume Blockout & Footprint", icon='SNAP_VOLUME')
        col_foot = box_mod.column(align=True)
        col_foot.scale_y = 1.2
        col_foot.operator("arch_camera.generate_ground_footprint", text="Generate 3D Ground Footprint", icon='SNAP_FACE')

        col_box = box_mod.column(align=True)
        col_box.prop(settings, "box_x")
        col_box.prop(settings, "box_y")
        col_box.prop(settings, "box_z")
        
        col_btn = box_mod.column(align=True)
        col_btn.scale_y = 1.2
        col_btn.operator("arch_camera.create_blockout", text="Create Initial Box", icon='CUBE')


# ------------------------------------------------------------------------
# Registration
# ------------------------------------------------------------------------

classes = (
    ArchCameraMatchSettings,
    ARCH_OT_setup_image,
    ARCH_OT_calibrate_modal,
    ARCH_OT_apply_solve,
    ARCH_OT_solve_focal_from_wall,
    ARCH_OT_generate_ground_footprint,
    ARCH_OT_create_blockout,
    ARCH_PT_main_panel,
)

def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.arch_camera_match = bpy.props.PointerProperty(type=ArchCameraMatchSettings)
    _icon()  # load preview once; icon_id stays 0 without a GPU context

def unregister():
    global _preview
    del bpy.types.Scene.arch_camera_match
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None

if __name__ == "__main__":
    register()
