bl_info = {
    "name": "Serie R - Origin + Locator",
    "author": "Michele Faccoli",
    "version": (1, 1, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Sidebar > Locator, Object menu, Ctrl+Alt+Shift+O",
    "description": "Moves origins to the geometry center and creates a Plain Axes "
                   "locator named Locator-<name> for each selected mesh.",
    "category": "Object",
}

import os
import bpy
import bpy.utils.previews

LOC_PREFIX = "Locator-"

_preview = None


# --------------------------------------------------------------------------- #
def _icon():
    return _preview["main"].icon_id if _preview else 0


def _load_icon():
    global _preview
    path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
    if not os.path.isfile(path):
        return
    _preview = bpy.utils.previews.new()
    _preview.load("main", path, 'IMAGE')


def _locator_name(o, use_mesh):
    base = o.data.name if (use_mesh and o.data) else o.name
    return LOC_PREFIX + base


def _collection(o):
    if o.users_collection:
        return o.users_collection[0]
    return bpy.context.scene.collection


class SRG_OT_origin_locator(bpy.types.Operator):
    """Move origin to geometry center and create a Plain Axes locator for each selected mesh"""
    bl_idname = "srg.origin_locator"
    bl_label = "Origin to Geometry + Locator"
    bl_options = {'REGISTER', 'UNDO'}

    center: bpy.props.EnumProperty(
        name="Center",
        items=[('BOUNDS', "Bounding Box Center",
                "Center of the bounding box: stable and predictable"),
               ('MEDIAN', "Vertex Median",
                "Average of the vertices, same as Blender's default 'Origin to Geometry'"),
               ('VOLUME', "Volume Center",
                "Center of mass of the volume")],
        default='BOUNDS')
    name_source: bpy.props.EnumProperty(
        name="Locator Name",
        items=[('OBJECT', "Object Name", "Locator-<object name>"),
               ('MESH', "Mesh Data Name", "Locator-<mesh datablock name>")],
        default='OBJECT')
    parent_object: bpy.props.BoolProperty(
        name="Parent Object to Locator", default=False,
        description="Make the locator the parent of the object, so moving "
                    "the locator moves the piece")
    skip_existing: bpy.props.BoolProperty(
        name="Skip Existing Locators", default=False,
        description="Do not recreate a locator that already exists, useful "
                    "when running on the same selection again")

    @classmethod
    def poll(cls, context):
        return (context.mode == 'OBJECT'
                and any(o.type == 'MESH' for o in context.selected_objects))

    def execute(self, context):
        objs = [o for o in context.selected_objects
                if o.type == 'MESH' and o.data and o.parent is None]
        if not objs:
            self.report({'WARNING'}, "Select meshes without a parent")
            return {'CANCELLED'}

        vl = context.view_layer
        prev_selection = list(context.selected_objects)
        prev_active = vl.objects.active

        # 1) origin to geometry center (native operator, on the whole selection)
        for o in vl.objects:
            try:
                o.select_set(False)
            except Exception:
                pass
        for o in objs:
            o.select_set(True)
        vl.objects.active = objs[0]
        res = bpy.ops.object.origin_set(type='ORIGIN_GEOMETRY', center=self.center)
        if 'FINISHED' not in res:
            self.report({'ERROR'}, "Origin to Geometry failed")
            return {'CANCELLED'}

        # 2) one Plain Axes empty at the center, named after the piece
        created, skipped = [], []
        for o in objs:
            name = _locator_name(o, self.name_source == 'MESH')
            existing = bpy.data.objects.get(name)
            if existing is not None and existing.type == 'EMPTY':
                if self.skip_existing:
                    skipped.append(name)
                    continue
                emp = existing                      # reuse: just reposition it
            else:
                emp = bpy.data.objects.new(name, None)
                _collection(o).objects.link(emp)
            emp.empty_display_type = 'PLAIN_AXES'
            emp.empty_display_size = 0.15
            emp.matrix_world = o.matrix_world.copy()   # center + orientation of the piece
            emp["locator_for"] = o.name
            if self.parent_object:
                o.parent = emp
                o.matrix_parent_inverse = emp.matrix_world.inverted()
            created.append(name)

        # restore the original selection so the user keeps their working set
        for o in vl.objects:
            try:
                o.select_set(False)
            except Exception:
                pass
        for o in prev_selection:
            try:
                o.select_set(True)
            except Exception:
                pass
        vl.objects.active = prev_active

        msg = "%d locator(s) created" % len(created)
        if skipped:
            msg += " · %d already present" % len(skipped)
        self.report({'INFO'}, msg)
        return {'FINISHED'}


# --------------------------------------------------------------------------- #
class SRG_PT_locator(bpy.types.Panel):
    bl_label = "Origin + Locator"
    bl_idname = "SRG_PT_locator"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Locator"

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        lay = self.layout
        scene = context.scene
        lay.label(text="Ctrl+Alt+Shift+O", icon='KEYINGSET')
        col = lay.column()
        col.prop(scene, "srg_loc_center", text="Center")
        col.prop(scene, "srg_loc_name", text="Locator Name")
        col.prop(scene, "srg_loc_parent", text="Parent Object to Locator")
        col.prop(scene, "srg_loc_skip_existing", text="Skip Existing Locators")
        op = lay.operator("srg.origin_locator", text="Origin to Geometry + Locator",
                          icon_value=_icon())
        op.center = scene.srg_loc_center
        op.name_source = scene.srg_loc_name
        op.parent_object = scene.srg_loc_parent
        op.skip_existing = scene.srg_loc_skip_existing
        n = len([o for o in context.selected_objects if o.type == 'MESH'])
        lay.label(text="%d mesh object(s) selected" % n, icon='MESH_DATA')


# --------------------------------------------------------------------------- #
addon_keymaps = []

classes = (SRG_OT_origin_locator, SRG_PT_locator)

KEY_ID = "srg.origin_locator"
KEY_TYPE = 'O'          # letter O, not zero
KEY_MODS = dict(ctrl=True, alt=True, shift=True)


def _addon_keyconfig():
    wm = getattr(bpy.context, "window_manager", None)
    kc = getattr(wm, "keyconfigs", None)
    return getattr(kc, "addon", None)


def _purge_keymaps():
    """Remove leftover entries from a previous registration."""
    kc = _addon_keyconfig()
    if not kc:
        return
    for km in kc.keymaps:
        for kmi in list(km.keymap_items):
            if kmi.idname == KEY_ID:
                try:
                    km.keymap_items.remove(kmi)
                except Exception:
                    pass


def _install_keymap():
    kc = _addon_keyconfig()
    if not kc:
        return
    # Blender's native "Object Mode" keymap has space_type = EMPTY; a keymap
    # created with VIEW_3D is not merged with the viewport one, so the
    # shortcut would never fire.
    km = None
    for cand in kc.keymaps:
        if cand.name == "Object Mode" and cand.space_type == 'EMPTY':
            km = cand
            break
    if km is None:
        km = kc.keymaps.new(name="Object Mode", space_type='EMPTY')
    for kmi in list(km.keymap_items):
        if kmi.idname == KEY_ID:
            km.keymap_items.remove(kmi)
    addon_keymaps.append((km, km.keymap_items.new(KEY_ID, KEY_TYPE, 'PRESS', **KEY_MODS)))
    # fallback without Ctrl: on Windows Ctrl+Alt is read as AltGr and the
    # primary shortcut may never reach Blender
    addon_keymaps.append((km, km.keymap_items.new(KEY_ID, KEY_TYPE, 'PRESS',
                                                  alt=True, shift=True)))


def _menu_func(self, context):
    lay = self.layout
    lay.separator()
    lay.operator("srg.origin_locator", icon_value=_icon(),
                 text="Origin to Geometry + Locator")


def register():
    for c in classes:
        bpy.utils.register_class(c)
    try:
        bpy.types.VIEW3D_MT_object.append(_menu_func)
    except Exception:
        pass
    bpy.types.Scene.srg_loc_center = bpy.props.EnumProperty(
        name="Center",
        items=[('BOUNDS', "Bounding Box Center", ""),
               ('MEDIAN', "Vertex Median", ""),
               ('VOLUME', "Volume Center", "")],
        default='BOUNDS')
    bpy.types.Scene.srg_loc_name = bpy.props.EnumProperty(
        name="Locator Name",
        items=[('OBJECT', "Object Name", ""), ('MESH', "Mesh Data Name", "")],
        default='OBJECT')
    bpy.types.Scene.srg_loc_parent = bpy.props.BoolProperty(
        name="Parent Object to Locator", default=False)
    bpy.types.Scene.srg_loc_skip_existing = bpy.props.BoolProperty(
        name="Skip Existing Locators", default=False)

    _load_icon()
    _purge_keymaps()
    _install_keymap()


def unregister():
    global _preview
    for km, kmi in addon_keymaps:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    addon_keymaps.clear()
    try:
        bpy.types.VIEW3D_MT_object.remove(_menu_func)
    except Exception:
        pass
    for prop in ("srg_loc_center", "srg_loc_name",
                 "srg_loc_parent", "srg_loc_skip_existing"):
        try:
            delattr(bpy.types.Scene, prop)
        except Exception:
            pass
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None
    for c in reversed(classes):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()
