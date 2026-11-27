bl_info = {
    "name": "Serie R - Instance on Locator",
    "author": "Michele Faccoli",
    "version": (1, 0, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Sidebar > Locator > Instance on Locator",
    "description": "Places the selected mesh as a shared-mesh instance on the "
                   "selected locator, aligning their centers.",
    "category": "Object",
}

import os

import bpy
import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed
import numpy as np
from mathutils import Matrix, Vector

OP_ID = "srg.instance_on_locator"
PREFISSO = "Locator-"
TOL_COINCIDE = 0.001          # 1 mm

_preview = None
_kp = []


def _icon():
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


# --------------------------------------------------------------------------- #
def centro_locale(o):
    """Bounding-box center in local space, computed from the vertices.
    `o.bound_box` can be stale right after an edit, vertex data is not."""
    if o.type == 'MESH' and o.data and len(o.data.vertices):
        co = np.empty(len(o.data.vertices) * 3, dtype=np.float64)
        o.data.vertices.foreach_get("co", co)
        v = co.reshape(-1, 3)
        return Vector(((v.min(0) + v.max(0)) / 2.0).tolist())
    return sum((Vector(c) for c in o.bound_box), Vector()) / 8.0


def centro_world(o):
    return o.matrix_world @ centro_locale(o)


def matrice_istanza(src, loc, usa_rotazione):
    c = centro_locale(src)
    R = (loc.matrix_world if usa_rotazione else src.matrix_world).to_3x3()
    R = R.normalized().to_4x4()
    S = Matrix.Diagonal(src.matrix_world.to_scale().to_4d())
    return Matrix.Translation(loc.matrix_world.translation) @ R @ S @ Matrix.Translation(-c)


def nome_istanza(loc, src):
    n = loc.name
    if n.startswith(PREFISSO) and len(n) > len(PREFISSO):
        return n[len(PREFISSO):]
    return "%s@%s" % (src.name, n)


class SRG_OT_instance_on_locator(bpy.types.Operator):
    """Instance the selected mesh on the selected locator (centers aligned).
Select the mesh first, then shift-select the locator (an Empty), then run"""
    bl_idname = OP_ID
    bl_label = "Instance on Locator"
    bl_options = {'REGISTER', 'UNDO'}

    istanzia: bpy.props.BoolProperty(
        name="Create Instance", default=True,
        description="Linked duplicate: shares the mesh with the original. "
                    "When off, the original mesh is moved instead "
                    "(requires exactly 1 mesh + 1 locator)")
    usa_rotazione: bpy.props.BoolProperty(
        name="Align Rotation to Locator", default=True,
        description="The instance takes the locator's rotation, otherwise the original's")
    aggancia: bpy.props.BoolProperty(
        name="Parent to Locator", default=True,
        description="The locator becomes the instance's parent: moving it moves the part")
    salta_coincidenti: bpy.props.BoolProperty(
        name="Skip Occupied Locators", default=True,
        description="Ignore locators that already hold an instance of this mesh "
                    "(within 1 mm), so the command can be repeated without duplicates")

    @classmethod
    def poll(cls, context):
        if context.mode != 'OBJECT':
            return False
        return any(o.type == 'MESH' for o in context.selected_objects)

    def invoke(self, context, event):
        return self.execute(context)

    def execute(self, context):
        mesh = [o for o in context.selected_objects if o.type == 'MESH' and o.data]
        locs = [o for o in context.selected_objects if o.type == 'EMPTY']
        if not mesh:
            self.report({'WARNING'}, "Select at least one mesh")
            return {'CANCELLED'}
        if not locs:
            self.report({'WARNING'}, "Select at least one locator (Empty)")
            return {'CANCELLED'}

        if not self.istanzia:
            if len(mesh) != 1 or len(locs) != 1:
                self.report({'WARNING'},
                            "Moving the mesh requires 1 mesh + 1 locator")
                return {'CANCELLED'}
            src, loc = mesh[0], locs[0]
            src.parent = None
            src.matrix_world = matrice_istanza(src, loc, self.usa_rotazione)
            if self.aggancia:
                src.parent = loc
                src.matrix_parent_inverse = loc.matrix_world.inverted()
            self.report({'INFO'}, "%s moved onto locator %s" % (src.name, loc.name))
            return {'FINISHED'}

        creati, saltati, errori = 0, 0, []
        for src in mesh:
            c = centro_locale(src)
            # positions already taken by this mesh (original included):
            # keeps the command repeatable without generating duplicates
            occupate = [o.matrix_world @ c for o in bpy.data.objects
                        if o.type == 'MESH' and o.data is src.data]
            for loc in locs:
                if self.salta_coincidenti:
                    bersaglio = loc.matrix_world.translation
                    if any((p - bersaglio).length < TOL_COINCIDE for p in occupate):
                        saltati += 1
                        continue
                try:
                    nuovo = src.copy()              # like Alt+D: shared data
                    nuovo.data = src.data
                    nuovo.parent = None
                    nuovo.name = nome_istanza(loc, src)
                    (loc.users_collection[0] if loc.users_collection
                     else context.scene.collection).objects.link(nuovo)
                    nuovo.matrix_world = matrice_istanza(src, loc, self.usa_rotazione)
                    try:
                        nuovo.select_set(False)   # copy() inherits the selection
                    except Exception:
                        pass
                    nuovo["istanza_di"] = src.name
                    nuovo["locatore"] = loc.name
                    if self.aggancia:
                        nuovo.parent = loc
                        nuovo.matrix_parent_inverse = loc.matrix_world.inverted()
                    creati += 1
                except Exception as e:
                    errori.append("%s: %s" % (loc.name, e))

        msg = "%d instance(s) · shared mesh" % creati
        if saltati:
            msg += " · %d already in place" % saltati
        if errori:
            msg += " · %d error(s)" % len(errori)
        self.report({'WARNING' if errori else 'INFO'}, msg)
        for e in errori[:3]:
            self.report({'WARNING'}, e)
        return {'FINISHED'}


# --------------------------------------------------------------------------- #
class SRG_PT_instance(bpy.types.Panel):
    bl_label = "Instance on Locator"
    bl_idname = "SRG_PT_instance"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Locator"

    def draw_header(self, context):
        ico = _icon()
        if ico:
            self.layout.label(text="", icon_value=ico)
        else:
            self.layout.label(text="", icon='DUPLICATE')

    def draw(self, context):
        lay = self.layout
        p = context.scene
        sel = context.selected_objects
        n_mesh = len([o for o in sel if o.type == 'MESH'])
        n_loc = len([o for o in sel if o.type == 'EMPTY'])

        box = lay.box()
        box.label(text="1. Select the mesh(es) to instance", icon='MESH_DATA')
        box.label(text="2. Shift-select the locator(s) — Empty objects",
                  icon='EMPTY_DATA')

        col = lay.column()
        col.prop(p, "srg_ist_istanzia", text="Create Instance")
        col.prop(p, "srg_ist_ruota", text="Align Rotation to Locator")
        col.prop(p, "srg_ist_aggancia", text="Parent to Locator")
        col.prop(p, "srg_ist_salta", text="Skip Occupied Locators")

        ico = _icon()
        if ico:
            op = lay.operator(OP_ID, text="Instance on Locator", icon_value=ico)
        else:
            op = lay.operator(OP_ID, text="Instance on Locator", icon='DUPLICATE')
        op.istanzia = p.srg_ist_istanzia
        op.usa_rotazione = p.srg_ist_ruota
        op.aggancia = p.srg_ist_aggancia
        op.salta_coincidenti = p.srg_ist_salta

        lay.label(text="Hotkey: Alt+Shift+I", icon='KEYINGSET')
        lay.label(text="Selected: %d mesh · %d locator(s)" % (n_mesh, n_loc),
                  icon='INFO' if (n_mesh and n_loc) else 'ERROR')
        if not (n_mesh and n_loc):
            lay.label(text="A mesh and a locator are required", icon='BLANK1')


# --------------------------------------------------------------------------- #
def _km(kc, nome, space):
    for cand in kc.keymaps:
        if (cand.name == nome and cand.space_type == space
                and cand.region_type == 'WINDOW'):
            return cand
    return kc.keymaps.new(name=nome, space_type=space, region_type='WINDOW')


classes = (SRG_OT_instance_on_locator, SRG_PT_instance)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.srg_ist_istanzia = bpy.props.BoolProperty(default=True)
    bpy.types.Scene.srg_ist_ruota = bpy.props.BoolProperty(default=True)
    bpy.types.Scene.srg_ist_aggancia = bpy.props.BoolProperty(default=True)
    bpy.types.Scene.srg_ist_salta = bpy.props.BoolProperty(default=True)
    kc = bpy.context.window_manager.keyconfigs.addon if bpy.context.window_manager else None
    if kc:
        for km in kc.keymaps:                 # drop stale items after a reload
            for kmi in list(km.keymap_items):
                if kmi.idname == OP_ID:
                    try:
                        km.keymap_items.remove(kmi)
                    except Exception:
                        pass
        km = _km(kc, "Object Mode", 'EMPTY')
        kmi = km.keymap_items.new(OP_ID, 'I', 'PRESS', alt=True, shift=True)
        _kp.append((km, kmi))
    _icon()


def unregister():
    while _kp:
        km, kmi = _kp.pop()
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    global _preview
    if _preview is not None:
        try:
            bpy.utils.previews.remove(_preview)
        except Exception:
            pass
        _preview = None
    for prop in ("srg_ist_istanzia", "srg_ist_ruota", "srg_ist_aggancia", "srg_ist_salta"):
        try:
            delattr(bpy.types.Scene, prop)
        except Exception:
            pass
    for c in reversed(classes):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()
