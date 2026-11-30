bl_info = {
    "name":        "Real World UV Scale",
    "author":      "Michele Faccoli",
    "version":     (1, 0, 1),
    "blender":     (5, 0, 0),
    "location":    "UV Editor > Sidebar > UV | 3D Viewport > Sidebar > UV",
    "description": "Scales UVs to real-world proportions, MODO-style, using a "
                   "reference area or a reference edge length.",
    "category":    "UV",
}

import math
import os

import bpy
import bmesh
import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed

# ── Custom icon ────────────────────────────────────────────────────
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


# ── Helpers ────────────────────────────────────────────────────────
def _face_3d_area(face, mat):
    ws   = [mat @ v.co for v in face.verts]
    area = 0.0
    v0   = ws[0]
    for i in range(1, len(ws) - 1):
        area += ((ws[i] - v0).cross(ws[i + 1] - v0)).length * 0.5
    return area


def _face_uv_area(face, uv_layer):
    uvs  = [loop[uv_layer].uv for loop in face.loops]
    n    = len(uvs)
    area = 0.0
    for i in range(n):
        u1, v1 = uvs[i]
        u2, v2 = uvs[(i + 1) % n]
        area   += u1 * v2 - u2 * v1
    return abs(area) * 0.5


# ── Operator: scale from face area ─────────────────────────────────
class UV_OT_real_world_scale(bpy.types.Operator):
    """Scale selected UVs so 1 UV unit equals the given real-world size"""
    bl_idname  = "uv.real_world_scale"
    bl_label   = "Real World UV Scale (Faces)"
    bl_description = (
        "Rescale the selected UVs to real-world proportions.\n"
        "1 UV unit becomes the given size in meters.\n"
        "Requires selected faces in Edit Mode."
    )
    bl_options = {'REGISTER', 'UNDO'}

    target_size: bpy.props.FloatProperty(
        name        = "1 UV Unit",
        description = "Real-world size in meters that 1 UV unit should represent",
        default     = 1.0,
        min         = 0.001,
        max         = 10000.0,
        precision   = 4,
        subtype     = 'DISTANCE',
        unit        = 'LENGTH',
    )
    use_all_faces: bpy.props.BoolProperty(
        name        = "All Faces",
        description = "Use every visible face instead of only the selected ones",
        default     = False,
    )
    pivot: bpy.props.EnumProperty(
        name  = "Pivot",
        items = [
            ('CENTER', 'UV Center',     'Scale around the UV centroid'),
            ('CURSOR', 'UV Cursor',     'Scale around the UV Editor cursor'),
            ('ORIGIN', 'UV Origin (0,0)', 'Scale around the UV origin'),
        ],
        default = 'CENTER',
    )

    def execute(self, ctx):
        obj = ctx.active_object
        if not obj or obj.type != 'MESH' or ctx.mode != 'EDIT_MESH':
            self.report({'ERROR'}, "Select a mesh object in Edit Mode")
            return {'CANCELLED'}

        bm = bmesh.from_edit_mesh(obj.data)
        uv = bm.loops.layers.uv.active
        if not uv:
            self.report({'ERROR'}, "No active UV map")
            return {'CANCELLED'}

        mat   = obj.matrix_world
        faces = ([f for f in bm.faces if not f.hide] if self.use_all_faces
                 else [f for f in bm.faces if f.select and not f.hide])
        if not faces:
            self.report({'ERROR'}, "No faces selected")
            return {'CANCELLED'}

        t3d = sum(_face_3d_area(f, mat) for f in faces)
        tuv = sum(_face_uv_area(f, uv)  for f in faces)

        if t3d < 1e-12:
            self.report({'ERROR'}, "3D area is zero - check the object scale")
            return {'CANCELLED'}
        if tuv < 1e-12:
            self.report({'ERROR'}, "UV area is zero - are the UVs collapsed?")
            return {'CANCELLED'}

        scale   = math.sqrt(t3d / tuv) / self.target_size
        all_uvs = [loop[uv].uv.copy() for f in faces for loop in f.loops]
        if not all_uvs:
            self.report({'ERROR'}, "No UV loops found on the selected faces")
            return {'CANCELLED'}

        if self.pivot == 'CENTER':
            px = sum(u.x for u in all_uvs) / len(all_uvs)
            py = sum(u.y for u in all_uvs) / len(all_uvs)
        elif self.pivot == 'CURSOR':
            try:
                px, py = ctx.space_data.cursor_location
            except Exception:
                px = sum(u.x for u in all_uvs) / len(all_uvs)
                py = sum(u.y for u in all_uvs) / len(all_uvs)
        else:
            px, py = 0.0, 0.0

        for f in faces:
            for loop in f.loops:
                loop[uv].uv.x = px + (loop[uv].uv.x - px) * scale
                loop[uv].uv.y = py + (loop[uv].uv.y - py) * scale

        bmesh.update_edit_mesh(obj.data)
        self.report({'INFO'}, f"Scale x{scale:.4f} | 3D area {t3d:.4f} m²")
        return {'FINISHED'}


# ── Operator: scale from selected edge ─────────────────────────────
class UV_OT_real_world_scale_edge(bpy.types.Operator):
    """Use the selected edge as a distance reference for all UVs"""
    bl_idname  = "uv.real_world_scale_edge"
    bl_label   = "Real World UV Scale (Edge)"
    bl_description = (
        "Use the selected 3D edge(s) as a distance reference.\n"
        "Rescale all UVs so that edge matches the given size in meters."
    )
    bl_options = {'REGISTER', 'UNDO'}

    target_size: bpy.props.FloatProperty(
        name        = "Selected Edge",
        description = "Real-world length in meters of the selected edge",
        default     = 1.0,
        min         = 0.001,
        max         = 10000.0,
        precision   = 4,
        subtype     = 'DISTANCE',
        unit        = 'LENGTH',
    )

    def execute(self, ctx):
        obj = ctx.active_object
        if not obj or obj.type != 'MESH' or ctx.mode != 'EDIT_MESH':
            self.report({'ERROR'}, "Select a mesh object in Edit Mode")
            return {'CANCELLED'}

        bm = bmesh.from_edit_mesh(obj.data)
        uv = bm.loops.layers.uv.active
        if not uv:
            self.report({'ERROR'}, "No active UV map")
            return {'CANCELLED'}

        mat       = obj.matrix_world
        sel_edges = [e for e in bm.edges if e.select]
        if not sel_edges:
            self.report({'ERROR'}, "Select at least one edge as reference")
            return {'CANCELLED'}

        avg_3d = (sum((mat @ e.verts[1].co - mat @ e.verts[0].co).length
                      for e in sel_edges) / len(sel_edges))
        if avg_3d < 1e-8:
            self.report({'ERROR'}, "Selected edge has zero length")
            return {'CANCELLED'}

        uv_len = 0.0
        for e in sel_edges:
            for f in e.link_faces:
                for loop in f.loops:
                    if loop.edge == e:
                        uv_len = (loop[uv].uv - loop.link_loop_next[uv].uv).length
                        break
                if uv_len > 1e-8:
                    break
            if uv_len > 1e-8:
                break

        if uv_len < 1e-8:
            self.report({'ERROR'}, "Could not read the UV length of that edge")
            return {'CANCELLED'}

        scale   = (avg_3d / self.target_size) / uv_len
        all_uvs = [loop[uv].uv.copy()
                   for f in bm.faces if not f.hide
                   for loop in f.loops]
        if not all_uvs:
            self.report({'ERROR'}, "No visible faces to scale")
            return {'CANCELLED'}
        px = sum(u.x for u in all_uvs) / len(all_uvs)
        py = sum(u.y for u in all_uvs) / len(all_uvs)

        for f in bm.faces:
            if f.hide:
                continue
            for loop in f.loops:
                loop[uv].uv.x = px + (loop[uv].uv.x - px) * scale
                loop[uv].uv.y = py + (loop[uv].uv.y - py) * scale

        bmesh.update_edit_mesh(obj.data)
        self.report({'INFO'}, f"Edge {avg_3d:.4f} m -> Scale x{scale:.4f}")
        return {'FINISHED'}


# ── Scene properties (persistent, exposed in the panels) ───────────
def _register_scene_props():
    bpy.types.Scene.rws_target_size = bpy.props.FloatProperty(
        name="1 UV Unit", default=1.0, min=0.001, max=10000.0, precision=4,
        subtype='DISTANCE', unit='LENGTH',
        description="Rescale UVs so that 1 UV unit equals this size in meters",
    )
    bpy.types.Scene.rws_pivot = bpy.props.EnumProperty(
        name="Pivot", default='CENTER',
        items=[
            ('CENTER', 'UV Center',      'Scale around the UV centroid'),
            ('CURSOR', 'UV Cursor',      'Scale around the UV Editor cursor'),
            ('ORIGIN', 'UV Origin (0,0)', 'Scale around the UV origin'),
        ],
    )
    bpy.types.Scene.rws_use_all = bpy.props.BoolProperty(
        name="All Faces", default=False,
        description="Use every visible face instead of only the selected ones",
    )
    bpy.types.Scene.rws_edge_ref = bpy.props.FloatProperty(
        name="Selected Edge", default=1.0, min=0.001, max=10000.0, precision=4,
        subtype='DISTANCE', unit='LENGTH',
        description="Real-world length in meters of the selected edge",
    )

def _unregister_scene_props():
    for k in ('rws_target_size', 'rws_pivot', 'rws_use_all', 'rws_edge_ref'):
        if hasattr(bpy.types.Scene, k):
            try: delattr(bpy.types.Scene, k)
            except Exception: pass


# ── Wrapper operators (read the scene properties) ──────────────────
class UV_OT_rws_apply(bpy.types.Operator):
    """Apply the real-world scale using the selected faces"""
    bl_idname  = "uv.rws_apply"
    bl_label   = "Apply Real World Scale"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, ctx):
        sc = ctx.scene
        return bpy.ops.uv.real_world_scale(
            target_size   = sc.rws_target_size,
            use_all_faces = sc.rws_use_all,
            pivot         = sc.rws_pivot,
        )


class UV_OT_rws_edge_apply(bpy.types.Operator):
    """Apply the real-world scale using the selected edge"""
    bl_idname  = "uv.rws_edge_apply"
    bl_label   = "Apply Edge Reference Scale"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, ctx):
        return bpy.ops.uv.real_world_scale_edge(target_size=ctx.scene.rws_edge_ref)


# ── UV Editor panel ────────────────────────────────────────────────
class IMAGE_PT_real_world_scale(bpy.types.Panel):
    bl_label       = "Real World Scale"
    bl_idname      = "IMAGE_PT_real_world_scale"
    bl_space_type  = 'IMAGE_EDITOR'
    bl_region_type = 'UI'
    bl_category    = 'UV'

    @classmethod
    def poll(cls, ctx):
        return ctx.mode == 'EDIT_MESH'

    def draw_header(self, ctx):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, ctx):
        sc     = ctx.scene
        layout = self.layout

        box = layout.box()
        box.label(text="Reference: Selected Faces", icon='FACESEL')
        col = box.column(align=True)
        col.prop(sc, 'rws_target_size', text="1 UV Unit")
        col.prop(sc, 'rws_pivot')
        col.prop(sc, 'rws_use_all')
        col.separator()
        col.operator("uv.rws_apply", text="Apply", icon_value=_icon())

        layout.separator()

        box = layout.box()
        box.label(text="Reference: Selected Edge", icon='EDGESEL')
        col = box.column(align=True)
        col.prop(sc, 'rws_edge_ref', text="Edge Length")
        col.separator()
        col.operator("uv.rws_edge_apply", text="Apply Edge Scale", icon_value=_icon())


# ── 3D Viewport panel ──────────────────────────────────────────────
class VIEW3D_PT_real_world_scale(bpy.types.Panel):
    bl_label       = "Real World UV Scale"
    bl_idname      = "VIEW3D_PT_real_world_scale"
    bl_space_type  = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category    = 'UV'

    @classmethod
    def poll(cls, ctx):
        return ctx.mode == 'EDIT_MESH'

    def draw_header(self, ctx):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, ctx):
        sc     = ctx.scene
        layout = self.layout

        box = layout.box()
        box.label(text="Reference: Selected Faces", icon='FACESEL')
        col = box.column(align=True)
        col.prop(sc, 'rws_target_size', text="1 UV Unit")
        col.prop(sc, 'rws_pivot')
        col.prop(sc, 'rws_use_all')
        col.separator()
        col.operator("uv.rws_apply", text="Apply Real World Scale",
                     icon_value=_icon())

        layout.separator()

        box = layout.box()
        box.label(text="Reference: Selected Edge", icon='EDGESEL')
        col = box.column(align=True)
        col.prop(sc, 'rws_edge_ref', text="Edge Length")
        col.separator()
        col.operator("uv.rws_edge_apply", text="Apply Edge Reference Scale",
                     icon_value=_icon())


# ── Register / Unregister ──────────────────────────────────────────
classes = [
    UV_OT_real_world_scale,
    UV_OT_real_world_scale_edge,
    UV_OT_rws_apply,
    UV_OT_rws_edge_apply,
    IMAGE_PT_real_world_scale,
    VIEW3D_PT_real_world_scale,
]

def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    _register_scene_props()
    for cls in classes:
        bpy.utils.register_class(cls)
    try:
        _icon()
    except Exception:
        pass  # no GPU context in background: icon is optional

def unregister():
    for cls in reversed(classes):
        try: bpy.utils.unregister_class(cls)
        except Exception: pass
    _unregister_scene_props()
    global _preview
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None
