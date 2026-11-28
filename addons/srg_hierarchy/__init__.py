bl_info = {
    "name": "Serie R - Hierarchy Select",
    "author": "Michele Faccoli",
    "version": (1, 1, 0),
    "blender": (5, 0, 0),
    "location": "3D Viewport: double-click LMB | Outliner: Alt+double-click",
    "description": "Double-click an object to select it together with its whole "
                   "hierarchy (children, grandchildren, ...)",
    "category": "Object",
}

import os

import bpy
import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed
from bpy_extras import view3d_utils

OP_ID = "srg.select_hierarchy"
PANEL_CATEGORY = "Locator"

_preview = None
addon_keymaps = []  # [(keymap, keymap_item), ...]
# Mirror of the scene toggle, kept as a plain flag so register() never reads
# scene data (background-safe). Updated by the property callback.
_outliner_bare_click = False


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


# --------------------------------------------------------------------------- #
def _tree(ob, include_parents):
    """Object plus every recursive descendant (and its ancestors if asked)."""
    out = [ob]
    try:
        out += list(ob.children_recursive)
    except Exception:
        stack = [ob]
        while stack:
            cur = stack.pop()
            for child in cur.children:
                out.append(child)
                stack.append(child)
    if include_parents:
        parent = ob.parent
        while parent is not None:
            if parent not in out:
                out.append(parent)
            parent = parent.parent
    return out


def _object_under_mouse(context, co):
    """Ray-cast the object the mouse actually points at in the viewport.

    `co` is region space (event.mouse_region_x/y): Blender 5.2+ no longer
    exposes `context.region_2d` or `area.mouse`, so it must come from the
    keymap event."""
    area = context.area
    if co is None or not area or area.type != 'VIEW_3D':
        return None
    region = context.region
    if region is None or region.type != 'WINDOW':
        return None
    rv3d = context.space_data.region_3d if context.space_data else None
    if rv3d is None:
        return None
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, co)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, co)
    hit = context.scene.ray_cast(
        context.evaluated_depsgraph_get(), origin, direction)
    return hit[4] if hit and hit[0] else None


class SRG_OT_select_hierarchy(bpy.types.Operator):
    """Select the clicked object and its whole hierarchy"""
    bl_idname = OP_ID
    bl_label = "Select Hierarchy"
    bl_description = "Select the clicked object and every child below it"
    bl_options = {'REGISTER', 'UNDO'}

    include_parents: bpy.props.BoolProperty(
        name="Include Parents", default=False,
        description="Also select the objects above the clicked one")

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def invoke(self, context, event):
        # Mouse position is only available from the triggering event.
        self._co2d = (event.mouse_region_x, event.mouse_region_y)
        return self.execute(context)

    def execute(self, context):
        co = getattr(self, "_co2d", None)
        area = context.area

        if co is not None and area and area.type == 'VIEW_3D':
            # A viewport double-click must act on what is under the cursor:
            # clicking empty space leaves the selection untouched.
            target = _object_under_mouse(context, co)
            if target is None:
                return {'CANCELLED'}
        else:
            # Panel button or Outliner click: use the active object.
            target = context.active_object or (
                context.selected_objects[0] if context.selected_objects else None)
        if target is None:
            self.report({'WARNING'}, "No object under the mouse or active")
            return {'CANCELLED'}

        tree = _tree(target, self.include_parents)
        for ob in tree:
            try:
                ob.hide_set(False)
            except Exception:
                pass
            try:
                ob.select_set(True)
            except Exception:
                pass
        context.view_layer.objects.active = target

        if area and area.type == 'OUTLINER':
            for ob in tree:
                try:
                    ob.hide_viewport = False
                except Exception:
                    pass
        self.report({'INFO'}, "%s: %d objects" % (target.name, len(tree)))
        return {'FINISHED'}


# --------------------------------------------------------------------------- #
class SRG_PT_hierarchy(bpy.types.Panel):
    bl_label = "Hierarchy"
    bl_idname = "SRG_PT_hierarchy"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = PANEL_CATEGORY

    def draw_header(self, context):
        icon = _icon()
        if icon:
            self.layout.label(text="", icon_value=icon)

    def draw(self, context):
        layout = self.layout
        scn = context.scene

        box = layout.box()
        box.label(text="Double-click LMB in the viewport", icon='MOUSE_LMB')
        box.label(text="Alt+double-click in the Outliner", icon='OUTLINER_OB_GROUP_INSTANCE')

        col = layout.column(align=True)
        col.prop(scn, "srg_ger_include_parents", text="Include Parents")
        col.prop(scn, "srg_ger_outliner_click", text="Outliner: bare double-click")
        if scn.srg_ger_outliner_click:
            layout.label(text="Replaces double-click rename", icon='ERROR')

        row = layout.row()
        row.scale_y = 1.4
        icon = _icon()
        if icon:
            op = row.operator(OP_ID, text="Select Hierarchy", icon_value=icon)
        else:
            op = row.operator(OP_ID, text="Select Hierarchy", icon='SELECT_EXTEND')
        op.include_parents = scn.srg_ger_include_parents


# --------------------------------------------------------------------------- #
def _remove_keymaps():
    global addon_keymaps
    for km, kmi in addon_keymaps:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    addon_keymaps = []


def _keymap(kc, name, space_type):
    for km in kc.keymaps:
        if km.name == name and km.space_type == space_type:
            return km
    return kc.keymaps.new(name=name, space_type=space_type, region_type='WINDOW')


def _install_keymaps():
    wm = getattr(bpy.context, "window_manager", None)
    kc = wm.keyconfigs.addon if wm else None
    if not kc:
        return

    # Viewport: plain double-click, deliberately overriding the default.
    km = _keymap(kc, "Object Mode", 'EMPTY')
    kmi = km.keymap_items.new(OP_ID, 'LEFTMOUSE', 'DOUBLE_CLICK')
    addon_keymaps.append((km, kmi))

    # Outliner: Alt+double-click by default so double-click rename survives.
    km = _keymap(kc, "Outliner", 'OUTLINER')
    kmi = km.keymap_items.new(
        OP_ID, 'LEFTMOUSE', 'DOUBLE_CLICK', alt=not _outliner_bare_click)
    addon_keymaps.append((km, kmi))


def _on_outliner_click(self, context):
    global _outliner_bare_click
    _outliner_bare_click = bool(self.srg_ger_outliner_click)
    _remove_keymaps()
    _install_keymaps()


classes = (SRG_OT_select_hierarchy, SRG_PT_hierarchy)


def register():
    bpy.types.Scene.srg_ger_include_parents = bpy.props.BoolProperty(
        name="Include Parents", default=False,
        description="Also select the objects above the clicked one")
    bpy.types.Scene.srg_ger_outliner_click = bpy.props.BoolProperty(
        name="Outliner: Bare Double-Click", default=False,
        description="Use plain double-click in the Outliner instead of "
                    "Alt+double-click (this replaces double-click rename)",
        update=_on_outliner_click)

    for cls in classes:
        bpy.utils.register_class(cls)

    _icon()
    _remove_keymaps()
    _install_keymaps()


def unregister():
    _remove_keymaps()
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    for prop in ("srg_ger_include_parents", "srg_ger_outliner_click"):
        try:
            delattr(bpy.types.Scene, prop)
        except Exception:
            pass

    global _preview
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None


if __name__ == "__main__":
    register()
