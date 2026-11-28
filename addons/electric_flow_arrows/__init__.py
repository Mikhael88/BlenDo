"""
Electric Flow Arrows — Blender addon
Compatible with Blender 5.0+

Animated flow arrows distributed along a curve, with independent ease-in and
ease-out ramps and repetitions, for diagrams and motion graphics.
"""

import os

import bpy
import bmesh
import bpy.utils.previews
from mathutils import Vector, Matrix

bl_info = {
    "name": "Electric Flow Arrows",
    "author": "Michele Faccoli",
    "version": (2, 5, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Sidebar > Electric Flow",
    "description": "Animated flow arrows along a curve with separate ease-in/out",
    "category": "Animation",
}


# ─────────────────────────────────────────────────────────────────────────────
#  ICON
# ─────────────────────────────────────────────────────────────────────────────

_preview = None


def _icon_id():
    """Custom add-on icon id; returns 0 in background (no GPU context)."""
    global _preview
    if _preview is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        _preview = bpy.utils.previews.new()
        _preview.load("main", path, 'IMAGE')
    return _preview["main"].icon_id


# ─────────────────────────────────────────────────────────────────────────────
PLANE_AXES = {
    'FRONT_XZ': ('FORWARD_X', 'UP_Z'),
    'TOP_XY':   ('FORWARD_X', 'UP_Y'),
    'SIDE_YZ':  ('FORWARD_Y', 'UP_Z'),
}

def arrow_prefix(curve_obj):
    return f"ElecArrow_{curve_obj.name}_"

def tmpl_name(curve_obj):
    return f"_ElecTemplate_{curve_obj.name}"


# ─────────────────────────────────────────────────────────────────────────────
#  BUILT-IN SHAPES
# ─────────────────────────────────────────────────────────────────────────────

SHAPES_2D = {
    'CHEVRON': {
        'verts': [(1,0),(0,0.5),(0.35,0),(0,-0.5)],
        'faces': [[0,1,2],[0,2,3]],
    },
    'ARROW': {
        'verts': [(1,0),(0,0.45),(0.2,0.2),(-0.5,0.2),(-0.5,-0.2),(0.2,-0.2),(0,-0.45)],
        'faces': [[0,1,2],[0,2,5],[0,5,6],[2,3,4],[2,4,5]],
    },
    'TRIANGLE': {
        'verts': [(1,0),(-0.5,0.6),(-0.5,-0.6)],
        'faces': [[0,1,2]],
    },
    'DIAMOND': {
        'verts': [(1,0),(0,0.5),(-0.5,0),(0,-0.5)],
        'faces': [[0,1,2],[0,2,3]],
    },
    'SLASH': {
        'verts': [(0.6,0.45),(0.2,0.55),(-0.6,-0.45),(-0.2,-0.55)],
        'faces': [[0,1,2],[0,2,3]],
    },
}

SHAPE_ENUM_ITEMS = [
    ('CHEVRON',  'Chevron',   'Angled chevron (default)'),
    ('ARROW',    'Arrow',     'Arrow with a tail'),
    ('TRIANGLE', 'Triangle',  'Solid triangle'),
    ('DIAMOND',  'Diamond',   'Rhombus'),
    ('SLASH',    'Slash',     'Slanted stroke'),
    ('CUSTOM',   'Custom',    'Use the mesh of an object in the scene'),
]


def plane_verts(coords_2d, plane_key, size):
    out = []
    for fwd, lat in coords_2d:
        f, l = fwd * size, lat * size
        if plane_key == 'FRONT_XZ': out.append((f, 0.0, l))
        elif plane_key == 'TOP_XY': out.append((f, l, 0.0))
        else:                        out.append((0.0, f, l))
    return out


def rebuild_mesh_builtin(mesh, shape_key, plane_key, size):
    shape = SHAPES_2D[shape_key]
    verts = plane_verts(shape['verts'], plane_key, size)
    bm = bmesh.new()
    bv = [bm.verts.new(v) for v in verts]
    for fi in shape['faces']:
        try: bm.faces.new([bv[i] for i in fi])
        except Exception: pass
    bm.to_mesh(mesh); bm.free(); mesh.update()


def rebuild_mesh_custom(mesh, source_obj, size=1.0):
    bm = bmesh.new()
    bm.from_mesh(source_obj.data)
    if abs(size - 1.0) > 1e-6:
        bmesh.ops.scale(bm, vec=(size, size, size), verts=bm.verts, space=Matrix.Identity(4))
    bm.to_mesh(mesh); bm.free(); mesh.update()


def apply_shape_to_curve(curve_obj):
    tmpl = bpy.data.objects.get(tmpl_name(curve_obj))
    if not tmpl:
        return False, "Template not found: generate the arrows first."
    p = curve_obj.elec
    if p.shape_type == 'CUSTOM':
        src = bpy.data.objects.get(p.custom_shape_obj)
        if not src:      return False, f"Object '{p.custom_shape_obj}' not found."
        if src.type != 'MESH': return False, f"'{p.custom_shape_obj}' is not a MESH."
        rebuild_mesh_custom(tmpl.data, src, p.arrow_size)
    else:
        rebuild_mesh_builtin(tmpl.data, p.shape_type, p.plane, p.arrow_size)
    return True, ""


# ─────────────────────────────────────────────────────────────────────────────
#  CURVE LENGTH
# ─────────────────────────────────────────────────────────────────────────────

def get_curve_length(curve_obj):
    try:
        depsg = bpy.context.evaluated_depsgraph_get()
        ev    = curve_obj.evaluated_get(depsg)
        total = 0.0
        for spline in ev.data.splines:
            if spline.type == 'BEZIER':
                bps = spline.bezier_points; res = ev.data.resolution_u; prev = None
                for seg in range(len(bps) - 1):
                    p0, p1 = bps[seg], bps[seg+1]
                    for t in range(res):
                        u=t/res; v=1-u
                        co = v**3*p0.co+3*v**2*u*p0.handle_right+3*v*u**2*p1.handle_left+u**3*p1.co
                        if prev: total += (co-prev).length
                        prev = co
                if prev: total += (bps[-1].co-prev).length
            else:
                pts=list(spline.points)
                for i in range(len(pts)-1): total+=(pts[i+1].co.xyz-pts[i].co.xyz).length
        return total if total>0 else 1.0
    except Exception: return 1.0


def arrows_count(curve_obj, spacing):
    return max(1, round(get_curve_length(curve_obj) / max(spacing, 0.001)))


# ─────────────────────────────────────────────────────────────────────────────
#  DRIVER EXPRESSIONS  (arithmetic + ternaries only — no int/lambda)
#
#  "Virtual frame" approach: the fade-out slows TIME (VF), not the position.
#  No precomputed constants, no **2 on complex subexpressions.
#
#  VF(frame):
#    frame <  F_fo       -> VF = frame
#    F_fo <= frame < sf  -> VF = frame - (frame-F_fo)^2 / (2·fo)
#    frame >= sf         -> VF = sf - fo/2  [frozen]
#
#  LT = max(0, VF − t_i)
#  pos = (LT/loop) % 1.0    or with ramp-in: piecewise
# ─────────────────────────────────────────────────────────────────────────────

def motion_expr(t_i, loop_frames, fade_in_frames=0, fade_out_frames=0, stop_frame=0):
    """
    "Virtual frame" approach: the fade-out slows time (VF) instead of the
    position. It removes precomputed constants and uses inline arithmetic only.

    VF(frame):
      frame <  F_fo       -> VF = frame
      F_fo <= frame < sf  -> VF = frame - (frame-F_fo)*(frame-F_fo)/(2*fo)
                             speed = 1-(frame-F_fo)/fo  [da 1 a 0]
      frame >= sf         -> VF = sf - fo/2  (congelato)

    LT = max(0, VF - t_i)
    pos = f(LT)  con ramp-in opzionale
    """
    loop = float(loop_frames)
    fi   = float(fade_in_frames)
    fo   = float(fade_out_frames)
    sf   = float(stop_frame)

    # ── Virtual frame ────────────────────────────────────────────────────────
    if sf > 0 and fo > 0:
        F_fo   = sf - fo
        freeze = sf - fo / 2.0
        VF = (
            f"({freeze:.4f} if frame>={sf:.1f} else "
            f"(frame-(frame-{F_fo:.4f})*(frame-{F_fo:.4f})/(2*{fo:.4f}) "
            f"if frame>={F_fo:.4f} else frame))"
        )
    elif sf > 0:
        VF = f"(min(frame,{sf:.1f}))"
    else:
        VF = "frame"

    # ── Local time ───────────────────────────────────────────────────────────
    LT = f"max(0.0,{VF}-{t_i:.4f})"

    # ── Position ─────────────────────────────────────────────────────────────
    if fi > 0:
        ramp = f"({LT}**2/(2*{fi:.4f}*{loop:.4f}))"
        lp   = f"(({LT}-{fi:.4f})/{loop:.4f}+{fi:.4f}/(2*{loop:.4f}))%1.0"
        return f"({ramp} if {LT}<{fi:.4f} else {lp})"
    else:
        return f"(({LT}/{loop:.4f})%1.0)"


def scale_expr(t_i):
    return f"(0.0 if frame < {t_i:.4f} else 1.0)"


def set_visibility_drivers(obj, t_i):
    expr = scale_expr(t_i)
    for axis in range(3):
        try: obj.driver_remove('scale', axis)
        except Exception: pass
        fcu = obj.driver_add('scale', axis)
        drv = fcu.driver; drv.type = 'SCRIPTED'; drv.expression = expr


# ─────────────────────────────────────────────────────────────────────────────
#  ITERATORS
# ─────────────────────────────────────────────────────────────────────────────

def entry_time(i, num, f0, delay, loop_frames):
    return f0 + delay + i * (loop_frames / num)


def iter_arrows(curve_obj):
    pfx = arrow_prefix(curve_obj)
    for obj in bpy.data.objects:
        if not obj.name.startswith(pfx): continue
        suffix = obj.name[len(pfx):]
        if suffix.isdigit(): yield int(suffix), obj


# ─────────────────────────────────────────────────────────────────────────────
#  UPDATE DRIVERS
# ─────────────────────────────────────────────────────────────────────────────

def apply_timing_to_curve(curve_obj):
    tmpl = bpy.data.objects.get(tmpl_name(curve_obj))
    if not tmpl: return 0
    try:
        num = int(tmpl['elec_num'])
        f0  = int(tmpl['elec_f0'])
    except (KeyError, TypeError): return 0

    p = curve_obj.elec
    tmpl['elec_loop'] = float(p.loop_frames)
    sf = p.stop_frame if p.use_stop_frame else 0
    fo = p.fade_out_frames if p.use_stop_frame else 0
    updated = 0
    for i, obj in iter_arrows(curve_obj):
        t_i = entry_time(i, num, f0, p.delay_frames, p.loop_frames)
        if obj.animation_data and obj.animation_data.drivers:
            for fcu in obj.animation_data.drivers:
                if 'offset_factor' in fcu.data_path:
                    fcu.driver.expression = motion_expr(
                        t_i, p.loop_frames,
                        fade_in_frames=p.fade_in_frames,
                        fade_out_frames=fo,
                        stop_frame=sf,
                    )
                    updated += 1
        set_visibility_drivers(obj, t_i)
    return updated


# ─────────────────────────────────────────────────────────────────────────────
#  EMISSION MATERIAL
# ─────────────────────────────────────────────────────────────────────────────

def make_emission_material(name, rgb, strength):
    old = bpy.data.materials.get(name)
    if old: bpy.data.materials.remove(old)
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree; nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    em  = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Color'].default_value    = (*rgb, 1.0)
    em.inputs['Strength'].default_value = strength
    nt.links.new(em.outputs['Emission'], out.inputs['Surface'])
    return mat


# ─────────────────────────────────────────────────────────────────────────────
#  GENERATE ARROWS
# ─────────────────────────────────────────────────────────────────────────────

def add_arrows_to_curve(curve_obj):
    p = curve_obj.elec
    scene = bpy.context.scene
    f0    = scene.frame_start
    pfx   = arrow_prefix(curve_obj)
    tn    = tmpl_name(curve_obj)
    fwd, up = PLANE_AXES[p.plane]
    num   = arrows_count(curve_obj, p.arrow_spacing)

    for obj in list(bpy.data.objects):
        if obj.name.startswith(pfx) or obj.name == tn:
            bpy.data.objects.remove(obj, do_unlink=True)

    coll_name = f"⚡ {curve_obj.name}"
    if coll_name not in bpy.data.collections:
        coll = bpy.data.collections.new(coll_name)
        scene.collection.children.link(coll)
    else:
        coll = bpy.data.collections[coll_name]

    mesh_data = bpy.data.meshes.new(tn + "_mesh")
    tmpl = bpy.data.objects.new(tn, mesh_data)
    bpy.context.scene.collection.objects.link(tmpl)
    tmpl.hide_render = True; tmpl.display_type = 'WIRE'

    if p.shape_type == 'CUSTOM':
        src = bpy.data.objects.get(p.custom_shape_obj)
        rebuild_mesh_custom(tmpl.data, src, p.arrow_size) if src and src.type=='MESH' \
            else rebuild_mesh_builtin(tmpl.data, 'CHEVRON', p.plane, p.arrow_size)
    else:
        rebuild_mesh_builtin(tmpl.data, p.shape_type, p.plane, p.arrow_size)

    tmpl['elec_num'] = num; tmpl['elec_loop'] = float(p.loop_frames); tmpl['elec_f0'] = f0

    if tmpl.name in scene.collection.objects:
        scene.collection.objects.unlink(tmpl)
    coll.objects.link(tmpl)

    mat = make_emission_material(f"ElecMat_{curve_obj.name}", tuple(p.color), p.emit_strength)
    tmpl.data.materials.clear(); tmpl.data.materials.append(mat)

    for i in range(num):
        t_i  = entry_time(i, num, f0, p.delay_frames, p.loop_frames)
        inst = bpy.data.objects.new(f"{pfx}{i:04d}", tmpl.data)
        inst.display_type = 'SOLID'; coll.objects.link(inst)

        con = inst.constraints.new('FOLLOW_PATH')
        con.target=curve_obj; con.use_curve_follow=True
        con.use_fixed_location=True; con.forward_axis=fwd; con.up_axis=up

        fcu = inst.driver_add('constraints["Follow Path"].offset_factor')
        drv = fcu.driver; drv.type='SCRIPTED'
        sf  = p.stop_frame       if p.use_stop_frame else 0
        fo  = p.fade_out_frames  if p.use_stop_frame else 0
        drv.expression = motion_expr(
            t_i, p.loop_frames,
            fade_in_frames=p.fade_in_frames,
            fade_out_frames=fo,
            stop_frame=sf,
        )
        set_visibility_drivers(inst, t_i)

    return num


# ─────────────────────────────────────────────────────────────────────────────
#  CREATE CURVE
# ─────────────────────────────────────────────────────────────────────────────

def create_flow_curve(name, points):
    old = bpy.data.objects.get(name)
    if old: bpy.data.objects.remove(old, do_unlink=True)
    cd = bpy.data.curves.new(name, 'CURVE')
    cd.dimensions='3D'; cd.resolution_u=32; cd.bevel_depth=0.003; cd.bevel_resolution=2
    sp = cd.splines.new('BEZIER'); sp.bezier_points.add(len(points)-1)
    for bp, pt in zip(sp.bezier_points, points):
        bp.co=Vector(pt); bp.handle_left_type='AUTO'; bp.handle_right_type='AUTO'
    obj = bpy.data.objects.new(name, cd)
    bpy.context.scene.collection.objects.link(obj)
    return obj


# ─────────────────────────────────────────────────────────────────────────────
#  PROPERTIES
# ─────────────────────────────────────────────────────────────────────────────

class ELEC_CurveProps(bpy.types.PropertyGroup):

    # Shape
    shape_type: bpy.props.EnumProperty(name="Shape", items=SHAPE_ENUM_ITEMS, default='CHEVRON')
    custom_shape_obj: bpy.props.StringProperty(name="Shape object", default="")
    plane: bpy.props.EnumProperty(
        name="Plane",
        items=[('FRONT_XZ', "Front XZ (⊥ Y)", "Arrows lie in the XZ plane, facing -Y"),
               ('TOP_XY',   "Top XY (⊥ Z)", "Arrows lie in the XY plane, facing -Z"),
               ('SIDE_YZ',  "Side YZ (⊥ X)", "Arrows lie in the YZ plane, facing -X")],
        default='FRONT_XZ')

    # Parameters
    arrow_size: bpy.props.FloatProperty(
        name="Size",
        description="Arrow scale (for custom shapes: applied by 'Apply Shape')",
        default=0.06, min=0.005, max=0.5, step=1, precision=3)
    arrow_spacing: bpy.props.FloatProperty(
        name="Spacing",
        description="Distance between arrows along the curve",
        default=0.20, min=0.01, max=10.0, step=1, precision=3)
    color: bpy.props.FloatVectorProperty(
        name="Color", subtype='COLOR', size=3,
        default=(0.0,0.5,1.0), min=0.0, max=1.0)
    emit_strength: bpy.props.FloatProperty(
        name="Glow", description="Emission strength of the arrow material",
        default=5.0, min=0.0, max=20.0)

    # Base timing
    loop_frames: bpy.props.IntProperty(
        name="Speed (frames/loop)",
        description="Frames for one full loop. Lower = faster, higher = slower.",
        default=120, min=1, max=10000)
    delay_frames: bpy.props.IntProperty(
        name="Delay (frames)",
        description="Delay from the scene start before the arrows appear.",
        default=0, min=0, max=10000)

    # ── Ease in ───────────────────────────────────────────────────────────────
    fade_in_frames: bpy.props.IntProperty(
        name="Ease In (frames)",
        description=(
            "Length of the initial slow-down ramp.\n"
            "0 = instant start at full speed.\n"
            "Speed rises from 0 to the loop speed with a continuous blend."
        ),
        default=0, min=0, max=5000)

    # ── Stop ──────────────────────────────────────────────────────────────────
    use_stop_frame: bpy.props.BoolProperty(
        name="Stop at frame",
        description="Freeze the arrows at the given frame",
        default=False)
    stop_frame: bpy.props.IntProperty(
        name="Stop frame",
        description="Absolute frame where the arrows stop (they stay visible)",
        default=250, min=1, max=100000)
    fade_out_frames: bpy.props.IntProperty(
        name="Ease Out (frames)",
        description=(
            "How many frames before the stop the slow-down begins.\n"
            "0 = instant stop.\n"
            "Speed falls from full to 0 with a continuous blend."
        ),
        default=0, min=0, max=5000)


class ELEC_SceneProps(bpy.types.PropertyGroup):
    stage_num: bpy.props.IntProperty(
        name="Stage #", description="Stage index used to offset the generated curves",
        default=1, min=1, max=20)
    stage_spacing: bpy.props.FloatProperty(
        name="Stage spacing", description="Horizontal offset between stages",
        default=3.0, min=0.5, max=20.0)


# ─────────────────────────────────────────────────────────────────────────────
#  OPERATORS
# ─────────────────────────────────────────────────────────────────────────────

class ELEC_OT_apply_shape(bpy.types.Operator):
    bl_idname="elec.apply_shape"; bl_label="Apply Shape"; bl_options={'REGISTER','UNDO'}
    bl_description="Rebuild the template geometry in place – all instances update"
    def execute(self, context):
        obj=context.active_object
        if not obj or obj.type!='CURVE': self.report({'ERROR'},"Select a CURVE"); return {'CANCELLED'}
        ok, msg = apply_shape_to_curve(obj)
        if not ok: self.report({'ERROR'}, msg); return {'CANCELLED'}
        p=obj.elec; label=next((it[1] for it in SHAPE_ENUM_ITEMS if it[0]==p.shape_type), p.shape_type)
        self.report({'INFO'}, f"[{obj.name}] Shape: {label}  size: {p.arrow_size:.3f}")
        return {'FINISHED'}


class ELEC_OT_use_selected_mesh(bpy.types.Operator):
    bl_idname="elec.use_selected_mesh"; bl_label="Use Selected Mesh"; bl_options={'REGISTER','UNDO'}
    bl_description="Shift-click your mesh, then the curve as active object, then press this"
    def execute(self, context):
        curve=context.active_object
        if not curve or curve.type!='CURVE': self.report({'ERROR'},"Active object must be a CURVE"); return {'CANCELLED'}
        meshes=[o for o in context.selected_objects if o!=curve and o.type=='MESH']
        if not meshes: self.report({'ERROR'},"Also select a MESH (shift-click)"); return {'CANCELLED'}
        src=meshes[0]; curve.elec.custom_shape_obj=src.name; curve.elec.shape_type='CUSTOM'
        self.report({'INFO'}, f"Custom shape: '{src.name}'"); return {'FINISHED'}


class ELEC_OT_add_arrows(bpy.types.Operator):
    bl_idname="elec.add_arrows"; bl_label="Generate Arrows"; bl_options={'REGISTER','UNDO'}
    bl_description="Regenerate the instances (spacing, size, glow, color)"
    def execute(self, context):
        obj=context.active_object
        if not obj or obj.type!='CURVE': self.report({'ERROR'},"Select a CURVE first"); return {'CANCELLED'}
        num=add_arrows_to_curve(obj); p=obj.elec
        gap=round(p.loop_frames/num) if num>1 else p.loop_frames
        self.report({'INFO'}, f"[{obj.name}] {num} arrows — {p.loop_frames} fr/loop — gap: ~{gap} fr")
        return {'FINISHED'}


class ELEC_OT_apply_timing(bpy.types.Operator):
    bl_idname="elec.apply_timing"; bl_label="Apply Timing"
    bl_options={'REGISTER','UNDO'}
    bl_description="Update the drivers (speed, delay, ease in, stop) without regenerating instances"
    def execute(self, context):
        obj=context.active_object
        if not obj or obj.type!='CURVE': self.report({'ERROR'},"Select a CURVE"); return {'CANCELLED'}
        n=apply_timing_to_curve(obj)
        if n==0: self.report({'WARNING'},"No arrows – use 'Generate Arrows' first")
        else:
            p=obj.elec
            extra=""
            if p.fade_in_frames>0:  extra+=f" | ease-in: {p.fade_in_frames} fr"
            if p.use_stop_frame:
                extra+=f" | stop: fr {p.stop_frame}"
                if p.fade_out_frames>0: extra+=f" (ease-out: {p.fade_out_frames} fr)"
            self.report({'INFO'}, f"[{obj.name}] {n} drivers — {p.loop_frames} fr/loop{extra}")
        return {'FINISHED'}


class ELEC_OT_clear_arrows(bpy.types.Operator):
    bl_idname="elec.clear_arrows"; bl_label="Remove Arrows"
    bl_options={'REGISTER','UNDO'}
    bl_description="Delete the generated arrows and template of the active curve"
    def execute(self, context):
        obj=context.active_object
        if not obj or obj.type!='CURVE': self.report({'ERROR'},"Select a CURVE"); return {'CANCELLED'}
        pfx=arrow_prefix(obj); tn=tmpl_name(obj); removed=0
        for o in list(bpy.data.objects):
            if o.name.startswith(pfx) or o.name==tn: bpy.data.objects.remove(o,do_unlink=True); removed+=1
        self.report({'INFO'}, f"[{obj.name}] Removed {removed} objects"); return {'FINISHED'}


class ELEC_OT_apply_selection(bpy.types.Operator):
    bl_idname="elec.apply_selection"; bl_label="Generate on All Selected"
    bl_options={'REGISTER','UNDO'}
    bl_description="Generate arrows on every selected curve using its own settings"
    def execute(self, context):
        curves=[o for o in context.selected_objects if o.type=='CURVE']
        if not curves: self.report({'ERROR'},"Select at least one curve"); return {'CANCELLED'}
        total=sum(add_arrows_to_curve(c) for c in curves)
        self.report({'INFO'}, f"{total} arrows on {len(curves)} curves"); return {'FINISHED'}


class ELEC_OT_create_stage(bpy.types.Operator):
    bl_idname="elec.create_stage"; bl_label="Create Stage Curves"
    bl_options={'REGISTER','UNDO'}
    bl_description="Create an IN and an OUT curve next to the Cube (or at the origin)"
    def execute(self, context):
        sp=context.scene.elec_scene; n=sp.stage_num
        cube=bpy.data.objects.get("Cube")
        cx,cy,cz=tuple(cube.location) if cube else (0,0,0)
        hx=(cube.dimensions.x/2) if cube else 0.5; xs=(n-1)*sp.stage_spacing
        create_flow_curve(f"ElecPath_IN_{n}",[(cx-hx-1.8+xs,cy,cz),(cx-hx-0.9+xs,cy,cz),(cx-hx+xs,cy,cz)])
        create_flow_curve(f"ElecPath_OUT_{n}",[(cx+hx+xs,cy,cz),(cx+hx+0.9+xs,cy,cz),(cx+hx+1.8+xs,cy,cz)])
        self.report({'INFO'}, f"Created ElecPath_IN_{n} and ElecPath_OUT_{n}"); return {'FINISHED'}


# ─────────────────────────────────────────────────────────────────────────────
#  PANEL
# ─────────────────────────────────────────────────────────────────────────────

class ELEC_PT_panel(bpy.types.Panel):
    bl_label="Electric Flow"; bl_space_type='VIEW_3D'
    bl_region_type='UI'; bl_category="Electric Flow"

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon_id())

    def draw(self, context):
        layout=self.layout; obj=context.active_object; scene=context.scene

        box=layout.box()
        if obj and obj.type=='CURVE':
            box.label(text=f"Curve: {obj.name}", icon='CURVE_DATA')
            p=obj.elec; num=arrows_count(obj,p.arrow_spacing)
            gap=round(p.loop_frames/num) if num>1 else p.loop_frames
            box.label(text=f"{num} arrows  |  entry gap: ~{gap} frames")
        else:
            box.label(text="Select a curve to edit its arrows", icon='INFO')
            layout.separator(); self._draw_stage(layout,scene); return

        p=obj.elec

        # ── SHAPE ─────────────────────────────────────────────────────────────
        layout.separator()
        box_s=layout.box(); box_s.label(text="Shape", icon='MESH_DATA')
        box_s.prop(p,"plane",text="Plane"); box_s.prop(p,"shape_type",text="Type")
        if p.shape_type=='CUSTOM':
            box_s.prop_search(p,"custom_shape_obj",bpy.data,"objects",text="Object")
            box_s.operator("elec.use_selected_mesh",icon='EYEDROPPER')
            if p.custom_shape_obj:
                src=bpy.data.objects.get(p.custom_shape_obj)
                if not src: box_s.label(text="Object not found",icon='ERROR')
                elif src.type!='MESH': box_s.label(text="Must be a MESH",icon='ERROR')
        box_s.operator("elec.apply_shape",icon='FILE_REFRESH')

        # ── PARAMETERS ────────────────────────────────────────────────────────
        layout.separator()
        box_p=layout.box(); box_p.label(text="Arrow settings", icon='SETTINGS')
        col=box_p.column(align=True)
        col.prop(p,"arrow_size"); col.prop(p,"arrow_spacing"); col.prop(p,"emit_strength",slider=True)
        box_p.prop(p,"color")

        # ── TIMING ────────────────────────────────────────────────────────────
        layout.separator()
        box_t=layout.box(); box_t.label(text="Timing", icon='TIME')
        col2=box_t.column(align=True)
        col2.prop(p,"loop_frames"); col2.prop(p,"delay_frames")
        if p.delay_frames>0:
            f_first = scene.frame_start + p.delay_frames
            box_t.label(text=f"First arrow at frame {f_first}", icon='PLAY')

        box_t.separator()
        box_t.prop(p,"fade_in_frames")
        if p.fade_in_frames > 0:
            box_t.label(
                text=f"Ease in: {p.fade_in_frames} fr — covers "
                     f"{p.fade_in_frames/(2*p.loop_frames)*100:.0f}% of the curve",
                icon='INFO')

        box_t.separator()
        row_stop=box_t.row(align=True)
        row_stop.prop(p,"use_stop_frame", text="Stop at frame")
        if p.use_stop_frame:
            row_stop.prop(p,"stop_frame", text="")
            col_fo=box_t.column(align=True)
            col_fo.prop(p,"fade_out_frames")
            if p.fade_out_frames > 0:
                pct = p.fade_out_frames/(2*p.loop_frames)*100
                col_fo.label(
                    text=f"Ease out: {p.fade_out_frames} fr — covers {pct:.0f}% of the curve",
                    icon='INFO')

        box_t.separator()
        box_t.operator("elec.apply_timing", icon='DRIVER')

        # ── ACTIONS ───────────────────────────────────────────────────────────
        layout.separator()
        col3=layout.column(align=True)
        col3.operator("elec.add_arrows",      icon='PLAY', icon_value=_icon_id())
        col3.separator()
        col3.operator("elec.apply_selection", icon='BORDERMOVE')
        col3.operator("elec.clear_arrows",    icon='TRASH')

        layout.separator(); self._draw_stage(layout,scene)

    def _draw_stage(self, layout, scene):
        sp=scene.elec_scene; box3=layout.box()
        box3.label(text="Quick stage", icon='SEQUENCE')
        row=box3.row(align=True)
        row.prop(sp,"stage_num",text="Stage"); row.prop(sp,"stage_spacing",text="Spacing")
        box3.operator("elec.create_stage",icon='ADD')


# ─────────────────────────────────────────────────────────────────────────────
#  REGISTER
# ─────────────────────────────────────────────────────────────────────────────

classes = [
    ELEC_CurveProps, ELEC_SceneProps,
    ELEC_OT_apply_shape, ELEC_OT_use_selected_mesh,
    ELEC_OT_add_arrows, ELEC_OT_apply_timing,
    ELEC_OT_clear_arrows, ELEC_OT_apply_selection,
    ELEC_OT_create_stage, ELEC_PT_panel,
]

def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    for cls in classes:
        try: bpy.utils.unregister_class(cls)
        except Exception: pass
        bpy.utils.register_class(cls)
    bpy.types.Object.elec      = bpy.props.PointerProperty(type=ELEC_CurveProps)
    bpy.types.Scene.elec_scene = bpy.props.PointerProperty(type=ELEC_SceneProps)
    _icon_id()

def unregister():
    global _preview
    for cls in reversed(classes):
        try: bpy.utils.unregister_class(cls)
        except Exception: pass
    if hasattr(bpy.types.Object,'elec'): del bpy.types.Object.elec
    if hasattr(bpy.types.Scene,'elec_scene'): del bpy.types.Scene.elec_scene
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None

if __name__ == "__main__":
    register()
