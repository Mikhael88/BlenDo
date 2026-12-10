bl_info = {
    "name": "Selection UX",
    "author": "Michele Faccoli",
    "version": (1, 0, 0),
    "blender": (5, 0, 0),
    "location": "3D Viewport > Sidebar > UX; Alt+LMB / Ctrl+Alt+LMB",
    "description": "Select-through via transient X-Ray and separate active/inactive viewport displays",
    "category": "3D View",
}

import os
import bpy
import bpy.utils.previews
from bpy.props import BoolProperty, EnumProperty

_DISPLAY_ITEMS = (
    ("TEXTURED", "Default", "Default shaded viewport display"),
    ("SOLID", "Solid", "Flat solid viewport display"),
    ("WIRE", "Wireframe", "Wireframe viewport display"),
    ("BOUNDS", "Bounds", "Bounds-box display"),
)

# per scene: {object_name: original display_type before first modification}
_STORE = {}
# per scene: last selection set already applied (to avoid re-applying every depsgraph update)
_LAST = {}
_addon_keymaps = []
_preview = None


def _icon():
    global _preview
    if _preview is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        _preview = bpy.utils.previews.new()
        try:
            _preview.load("main", path, "IMAGE")
        except Exception:
            pass
    return _preview["main"].icon_id if "main" in _preview else 0


def _mesh_objects(sc):
    return [ob for ob in sc.objects if ob.type == "MESH"]


def _selected_names(sc):
    return frozenset(ob.name for ob in sc.objects if ob.select_get())


def _apply_scene(sc):
    prefs = getattr(sc, "ux_display", None)
    if prefs is None:
        return
    if not prefs.use_active_different:
        stored = _STORE.get(sc.name)
        if stored:
            for ob in sc.objects:
                if ob.name in stored:
                    try:
                        ob.display_type = stored[ob.name]
                    except Exception:
                        pass
        return
    sel = _selected_names(sc)
    stored = _STORE.setdefault(sc.name, {})
    for ob in _mesh_objects(sc):
        try:
            current = ob.display_type
        except Exception:
            continue
        if ob.name not in stored:
            stored[ob.name] = current
        try:
            ob.display_type = prefs.ux_active_display if ob.name in sel else prefs.ux_inactive_display
        except Exception:
            pass


def _on_toggle_update(self, context):
    sc = context.scene
    if sc is None:
        return
    if self.use_active_different:
        _LAST[sc.name] = None
    else:
        _LAST[sc.name] = _selected_names(sc)
    _apply_scene(sc)


def _on_enum_update(self, context):
    sc = context.scene
    if sc is None or not self.use_active_different:
        return
    _LAST[sc.name] = _selected_names(sc)
    _apply_scene(sc)


class UXDisplayPrefs(bpy.types.PropertyGroup):
    use_active_different: BoolProperty(
        name="Make Active Different from Inactive",
        description="Selected and non-selected meshes use different viewport displays",
        default=False,
        update=_on_toggle_update,
    )
    ux_active_display: EnumProperty(
        name="Active",
        description="Viewport display used by selected meshes",
        items=_DISPLAY_ITEMS,
        default="TEXTURED",
        update=_on_enum_update,
    )
    ux_inactive_display: EnumProperty(
        name="Inactive",
        description="Viewport display used by non-selected meshes",
        items=_DISPLAY_ITEMS,
        default="WIRE",
        update=_on_enum_update,
    )


def _space_with_shading(context):
    area = context.area
    try:
        sp = area.spaces.active
        if sp is None:
            sp = area.spaces[0]
    except Exception:
        sp = area.spaces[0]
    return sp


def _pick_along_ray(context, origin, direction):
    """Farthest-hit pick along an explicit ray: deepest object (ignore objects in front)."""
    best = None
    best_d = -1.0
    for ob in context.scene.objects:
        if ob.type != "MESH":
            continue
        try:
            hit, loc = ob.ray_cast(origin, direction)[0:2]
        except Exception:
            continue
        if not hit:
            continue
        d = (loc - origin).length
        if d > best_d:
            best_d = d
            best = ob
    return best


def _viewport_ray(context, coord=None):
    """Ray from viewport through the mouse."""
    try:
        from bpy_extras import view3d_utils

        region = context.region
        if region is None or region.type != "WINDOW":
            return None
        sp = getattr(context, "space_data", None)
        r3d = sp.region_3d if sp is not None else None
        if r3d is None:
            return None
        if coord is None:
            try:
                coord = (context.mouse_region_x, context.mouse_region_y)
            except Exception:
                try:
                    coord = (region.mouse_location[0], region.mouse_location[1])
                except Exception:
                    try:
                        mp = context.mouse_position
                        coord = (
                            mp[0] - region.x,
                            region.height - 1 - (mp[1] - region.y),
                        )
                    except Exception:
                        coord = None
        if coord is None:
            return None
        direction = view3d_utils.region_2d_to_vector_3d(region, r3d, coord)
        try:
            origin = view3d_utils.region_2d_to_origin_3d(region, r3d, coord, clamp=1000.0)
        except TypeError:
            origin = view3d_utils.region_2d_to_origin_3d(region, r3d, coord)
        if direction is None or origin is None:
            return None
        return origin, direction
    except Exception:
        return None


def _through_pick(context, coord=None):
    """Mouse pick, farthest hit."""
    ray = _viewport_ray(context, coord=coord)
    if ray is None:
        return None
    origin, direction = ray
    return _pick_along_ray(context, origin, direction)


def _view3d_poll(cls, context):
    return (
        context.area is not None
        and context.area.type == "VIEW_3D"
        and context.mode == "OBJECT"
        and context.object is not None
    )


class UX_OT_select_through(bpy.types.Operator):
    bl_idname = "view3d.ux_select_through"
    bl_label = "Select Through (Alt+LMB)"
    bl_description = "Select the object under the cursor, ignoring objects in front (transient X-Ray)"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _view3d_poll(cls, context)

    def _run(self, context, coord=None):
        sp = _space_with_shading(context)
        shading = sp.shading
        previous_xray = bool(shading.show_xray)
        try:
            shading.show_xray = True
            if context.region is not None:
                context.region.tag_redraw()
            ob = _through_pick(context, coord=coord)
            if ob is not None:
                for other in context.scene.objects:
                    if other is not ob and other.select_get():
                        other.select_set(False)
                ob.select_set(True)
        finally:
            if not previous_xray:
                shading.show_xray = False
            if context.region is not None:
                context.region.tag_redraw()
        return {"FINISHED"}

    def invoke(self, context, event):
        return self._run(context, coord=(event.mouse_region_x, event.mouse_region_y))

    def execute(self, context):
        return self._run(context, coord=None)


class UX_OT_deselect_through(bpy.types.Operator):
    bl_idname = "view3d.ux_deselect_through"
    bl_label = "Deselect Through (Ctrl+Alt+LMB)"
    bl_description = "Deselect the object under the cursor, ignoring objects in front (transient X-Ray)"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return _view3d_poll(cls, context)

    def _run(self, context, coord=None):
        sp = _space_with_shading(context)
        shading = sp.shading
        previous_xray = bool(shading.show_xray)
        try:
            shading.show_xray = True
            if context.region is not None:
                context.region.tag_redraw()
            ob = _through_pick(context, coord=coord)
            if ob is not None:
                ob.select_set(False)
        finally:
            if not previous_xray:
                shading.show_xray = False
            if context.region is not None:
                context.region.tag_redraw()
        return {"FINISHED"}

    def invoke(self, context, event):
        return self._run(context, coord=(event.mouse_region_x, event.mouse_region_y))

    def execute(self, context):
        return self._run(context, coord=None)


class UX_OT_apply(bpy.types.Operator):
    bl_idname = "view3d.ux_apply"
    bl_label = "Apply Now"
    bl_description = "Apply active/inactive display to all meshes in the scene now"

    @classmethod
    def poll(cls, context):
        return context.scene is not None

    def execute(self, context):
        sc = context.scene
        _LAST[sc.name] = _selected_names(sc)
        _apply_scene(sc)
        return {"FINISHED"}


class UX_PT_display(bpy.types.Panel):
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "UX"
    bl_label = "Selection Display"
    bl_options = {"DEFAULT_CLOSED"}

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        layout = self.layout
        prefs = context.scene.ux_display
        layout.prop(prefs, "use_active_different", toggle=True)
        col = layout.column()
        col.active = True
        col.prop(prefs, "ux_active_display", text="Active")
        col.prop(prefs, "ux_inactive_display", text="Inactive")
        layout.separator()
        ov = context.space_data.overlay
        layout.prop(ov, "show_fade_inactive", text="Fade Inactive Geometry")
        row = layout.row()
        row.active = bool(ov.show_fade_inactive)
        row.prop(ov, "fade_inactive_alpha", text="Fade Alpha")
        layout.operator("view3d.ux_apply", icon_value=_icon())


def _on_depsgraph(_depsgraph):
    for sc in bpy.data.scenes:
        prefs = getattr(sc, "ux_display", None)
        if prefs is None or not prefs.use_active_different:
            continue
        sel = _selected_names(sc)
        if _LAST.get(sc.name) == sel:
            continue
        _LAST[sc.name] = sel
        _apply_scene(sc)


def _restore_all_displays():
    for sc_name, stored in list(_STORE.items()):
        sc = bpy.data.scenes.get(sc_name)
        if sc is None or not stored:
            continue
        for ob in sc.objects:
            if ob.name in stored:
                try:
                    ob.display_type = stored[ob.name]
                except Exception:
                    pass
    _STORE.clear()


def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    bpy.utils.register_class(UXDisplayPrefs)
    bpy.types.Scene.ux_display = bpy.props.PointerProperty(type=UXDisplayPrefs)
    bpy.utils.register_class(UX_OT_select_through)
    bpy.utils.register_class(UX_OT_deselect_through)
    bpy.utils.register_class(UX_OT_apply)
    bpy.utils.register_class(UX_PT_display)
    _icon()

    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)

    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon if wm else None
    if kc is not None:
        km = kc.keymaps.new(name="3D View", space_type="VIEW_3D", region_type="WINDOW")
        kmi = km.keymap_items.new(
            UX_OT_select_through.bl_idname,
            type="LEFTMOUSE",
            value="PRESS",
            alt=True,
        )
        kmi.active = True
        _addon_keymaps.append((km, kmi))

        kmi = km.keymap_items.new(
            UX_OT_deselect_through.bl_idname,
            type="LEFTMOUSE",
            value="PRESS",
            alt=True,
            ctrl=True,
        )
        kmi.active = True
        _addon_keymaps.append((km, kmi))


def unregister():
    global _preview
    _restore_all_displays()
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)

    for km, kmi in _addon_keymaps:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    _addon_keymaps.clear()

    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None

    bpy.utils.unregister_class(UX_PT_display)
    bpy.utils.unregister_class(UX_OT_apply)
    bpy.utils.unregister_class(UX_OT_deselect_through)
    bpy.utils.unregister_class(UX_OT_select_through)
    try:
        del bpy.types.Scene.ux_display
    except Exception:
        pass
    bpy.utils.unregister_class(UXDisplayPrefs)
    _LAST.clear()
    _STORE.clear()
