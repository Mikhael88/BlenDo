"""Smoothing Groups (MODO-style) for Blender 5.x

Blender has no smoothing groups: it expresses them as sharp edges. This addon
adds them as an operating concept:
  * assign the selected faces to a group (A-Z, a-z, 0-9)
  * borders between different groups automatically become sharp edges
  * shading inside a group stays smooth
  * a face belongs to ONE group only (no overlap: names are not shared
    between objects, each mesh has its own map)

Storage: FACE/INT attribute "smoothing_group" (-1 = no group).
Hard edges by angle (MODO: Hard Edge Smoothing 45.3°): uses the native
`set_sharpness_by_angle`.

No N-panel: popup available from the menus or Ctrl+Shift+G.
"""

bl_info = {
    "name": "Smoothing Groups (MODO-style)",
    "author": "Michele Faccoli",
    "version": (1, 0, 0),
    "blender": (5, 0, 0),
    "location": "Mesh > Faces | Ctrl+Shift+G (Edit Mode)",
    "description": "Per-face smoothing groups automatically converted to sharp edges",
    "category": "Mesh",
}

import os

import bpy
import bmesh
import bpy.utils.previews

ATTR = "smoothing_group"
SYMBOLS = [chr(c) for c in range(ord("A"), ord("Z") + 1)] + \
          [chr(c) for c in range(ord("a"), ord("z") + 1)] + \
          [str(d) for d in range(10)]

_preview = None


# ------------------------------------------------------------------- icons
def _icon():
    global _preview
    if _preview is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        _preview = bpy.utils.previews.new()
        _preview.load("main", path, 'IMAGE')
    return _preview["main"].icon_id


# ------------------------------------------------------------------ helpers
def _bm(context):
    ob = context.active_object
    if ob is None or ob.type != "MESH" or context.mode != "EDIT_MESH":
        return None, None
    return ob, bmesh.from_edit_mesh(ob.data)


def _layer(bm, create=True):
    lay = bm.faces.layers.int.get(ATTR)
    if lay is None and create:
        lay = bm.faces.layers.int.new(ATTR)
        # a new INT attribute is 0 on every face: without this -1
        # "group A" and "no group" would be the same value
        for f in bm.faces:
            f[lay] = -1
    return lay


def refresh_sharp(bm):
    """Recompute sharp edges from the group borders."""
    lay = _layer(bm, create=False)
    if lay is None:
        return 0, 0
    marked = cleared = 0
    for e in bm.edges:
        if len(e.link_faces) != 2:
            continue
        g1 = e.link_faces[0][lay]
        g2 = e.link_faces[1][lay]
        if g1 >= 0 or g2 >= 0:
            if g1 != g2:
                if e.smooth:
                    e.smooth = False
                    marked += 1
            else:
                if not e.smooth:
                    e.smooth = True
                    cleared += 1
    return marked, cleared


def counts(me):
    """How many faces per group, read from the mesh (object mode)."""
    a = me.attributes.get(ATTR)
    if a is None:
        return {}
    out = {}
    for d in a.data:
        out[d.value] = out.get(d.value, 0) + 1
    return out


def _label(i):
    return SYMBOLS[i] if 0 <= i < len(SYMBOLS) else "-"


# ---------------------------------------------------------------- operators
class MESH_OT_sgroup_assign(bpy.types.Operator):
    """Assign the selected faces to a smoothing group"""
    bl_idname = "mesh.sgroup_assign"
    bl_label = "Assign Group"
    bl_options = {'REGISTER', 'UNDO'}

    group: bpy.props.IntProperty(name="Group", default=0, min=-1, max=len(SYMBOLS) - 1)
    smooth_faces: bpy.props.BoolProperty(name="Force Smooth", default=True)

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH'

    def execute(self, context):
        ob, bm = _bm(context)
        if bm is None:
            return {'CANCELLED'}
        lay = _layer(bm)
        n = 0
        for f in bm.faces:
            if f.select:
                f[lay] = self.group
                n += 1
                if self.smooth_faces:
                    f.smooth = True
        marked, cleared = refresh_sharp(bm)
        bmesh.update_edit_mesh(ob.data)
        self.report({'INFO'}, "%d faces -> group %s | sharp +%d -%d" %
                    (n, _label(self.group), marked, cleared))
        return {'FINISHED'}


class MESH_OT_sgroup_select(bpy.types.Operator):
    """Select the faces that belong to a group"""
    bl_idname = "mesh.sgroup_select"
    bl_label = "Select Group"
    bl_options = {'REGISTER', 'UNDO'}

    group: bpy.props.IntProperty(name="Group", default=0, min=-1, max=len(SYMBOLS) - 1)

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH'

    def execute(self, context):
        ob, bm = _bm(context)
        lay = _layer(bm, create=False)
        if lay is None:
            self.report({'WARNING'}, "no groups on this mesh")
            return {'CANCELLED'}
        for f in bm.faces:
            f.select = (f[lay] == self.group)
        bmesh.update_edit_mesh(ob.data)
        return {'FINISHED'}


class MESH_OT_sgroup_by_angle(bpy.types.Operator):
    """Mark sharp edges beyond the angle (MODO Hard Edge Smoothing)"""
    bl_idname = "mesh.sgroup_by_angle"
    bl_label = "Hard Edge by Angle"
    bl_options = {'REGISTER', 'UNDO'}

    angle: bpy.props.FloatProperty(name="Angle", default=0.7907, min=0.0, max=3.1416,
                                   subtype='ANGLE', unit='ROTATION',
                                   description="45.3 degrees = 0.7907 rad")

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH'

    def execute(self, context):
        try:
            bpy.ops.mesh.set_sharpness_by_angle(angle=self.angle, extend=False)
        except Exception as e:
            self.report({'WARNING'}, "set_sharpness_by_angle: %s" % e)
            return {'CANCELLED'}
        self.report({'INFO'}, "sharp edges by angle applied")
        return {'FINISHED'}


class MESH_OT_sgroup_clear(bpy.types.Operator):
    """Remove the group assignment (does not touch normals)"""
    bl_idname = "mesh.sgroup_clear"
    bl_label = "Clear Groups"
    bl_options = {'REGISTER', 'UNDO'}

    also_sharp: bpy.props.BoolProperty(name="Remove Sharp Edges Too", default=False)

    def execute(self, context):
        ob = context.active_object
        if ob is None or ob.type != "MESH":
            return {'CANCELLED'}
        a = ob.data.attributes.get(ATTR)
        if a:
            ob.data.attributes.remove(a)
        if self.also_sharp and context.mode == 'EDIT_MESH':
            bm = bmesh.from_edit_mesh(ob.data)
            for e in bm.edges:
                e.smooth = True
            bmesh.update_edit_mesh(ob.data)
        self.report({'INFO'}, "groups cleared%s" % (" + sharp edges removed" if self.also_sharp else ""))
        return {'FINISHED'}


class MESH_OT_sgroup_manager(bpy.types.Operator):
    """Smoothing Groups: A-Z a-z 0-9 grid"""
    bl_idname = "mesh.sgroup_manager"
    bl_label = "Smoothing Groups"
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        # invoke_popup is not drawn by some layouts (custom toolbars): use a
        # classic dialog with OK/Cancel so it is always visible
        return context.window_manager.invoke_props_dialog(self, width=430)

    def execute(self, context):
        return {'FINISHED'}

    def draw(self, context):
        lay = self.layout
        ic = _icon()
        ob = context.active_object
        me = ob.data if ob and ob.type == "MESH" else None
        if me is None:
            lay.label(text="No active mesh", icon_value=ic)
            return
        cnt = counts(me)
        sel = 0
        active_g = None
        if context.mode == 'EDIT_MESH':
            bm = bmesh.from_edit_mesh(me)
            lay_ = _layer(bm, create=False)
            sel = sum(1 for f in bm.faces if f.select)
            if lay_ is not None:
                gs = [f[lay_] for f in bm.faces if f.select]
                if gs and len(set(gs)) == 1:
                    active_g = gs[0]
        lay.label(text="%d faces selected | active group: %s" %
                  (sel, _label(active_g) if active_g is not None and active_g >= 0 else "mixed/none"),
                  icon_value=ic)

        box = lay.box()
        for row in range(0, len(SYMBOLS), 10):
            r = box.row(align=True)
            for g in range(row, min(row + 10, len(SYMBOLS))):
                b = r.operator("mesh.sgroup_assign", text=SYMBOLS[g])
                b.group = g
                if g in cnt:
                    b.text = SYMBOLS[g] + "*"
        box = lay.box()
        r = box.row(align=True)
        b = r.operator("mesh.sgroup_select", text="Select")
        b.group = active_g if active_g is not None and active_g >= 0 else 0
        r.operator("mesh.sgroup_clear", text="Clear Groups")
        box = lay.box()
        box.operator("mesh.sgroup_by_angle", text="Hard Edge by Angle (45.3°)")
        lay.label(text="* = group used on this mesh")


_classes = (
    MESH_OT_sgroup_assign,
    MESH_OT_sgroup_select,
    MESH_OT_sgroup_by_angle,
    MESH_OT_sgroup_clear,
    MESH_OT_sgroup_manager,
)
_keymaps = []
_menus = []


def _menu_faces(self, context):
    self.layout.operator("mesh.sgroup_manager", text="Smoothing Groups…",
                         icon_value=_icon())


def _menu_mesh(self, context):
    self.layout.operator("mesh.sgroup_manager", text="Smoothing Groups…",
                         icon_value=_icon())


def _menu_ctx(self, context):
    self.layout.separator()
    self.layout.operator("mesh.sgroup_manager", text="Smoothing Groups…",
                         icon_value=_icon())


def _menu_edges(self, context):
    self.layout.operator("mesh.sgroup_by_angle", text="Hard Edge by Angle")


def _install_keymaps():
    """Register Ctrl+Shift+G in the addon keyconfig (Mesh / Edit Mode)."""
    wm = getattr(bpy.context, "window_manager", None)
    kc = wm.keyconfigs.addon if wm is not None else None
    if kc is None:
        return
    km = kc.keymaps.get("Mesh")
    if km is None:
        try:
            km = kc.keymaps.new(name="Mesh", space_type='EMPTY',
                                region_type='WINDOW')
        except Exception:
            return
    exists = any(k.idname == "mesh.sgroup_manager" and k.type == 'G'
                 and k.ctrl and k.shift for k in km.keymap_items)
    if exists:
        return
    try:
        kmi = km.keymap_items.new("mesh.sgroup_manager", 'G', 'PRESS',
                                  ctrl=True, shift=True)
        kmi.active = True
        _keymaps.append((km, kmi))
    except Exception:
        pass


def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    for c in _classes:
        bpy.utils.register_class(c)
    _menus.append((bpy.types.VIEW3D_MT_edit_mesh_faces, _menu_faces))
    _menus.append((bpy.types.VIEW3D_MT_edit_mesh_edges, _menu_edges))
    if hasattr(bpy.types, "VIEW3D_MT_edit_mesh"):
        _menus.append((bpy.types.VIEW3D_MT_edit_mesh, _menu_mesh))
    if hasattr(bpy.types, "VIEW3D_MT_edit_mesh_context_menu"):
        _menus.append((bpy.types.VIEW3D_MT_edit_mesh_context_menu, _menu_ctx))
    for typ, fn in _menus:
        try:
            if fn in (_menu_faces, _menu_mesh, _menu_ctx):
                typ.prepend(fn)
            else:
                typ.append(fn)
        except Exception:
            pass
    _icon()
    _install_keymaps()


def unregister():
    global _preview
    for km, kmi in _keymaps:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    _keymaps.clear()
    for typ, fn in _menus:
        try:
            typ.remove(fn)
        except Exception:
            pass
    _menus.clear()
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None


if __name__ == "__main__":
    register()
