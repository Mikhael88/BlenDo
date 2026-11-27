bl_info = {
    "name": "Geo Clipper",
    "author": "Michele Faccoli",
    "version": (2, 1, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Sidebar > Geo Clipper",
    "description": "Clip mesh volumes for Cycles with per-object camera-ray toggles",
    "category": "Render",
    "warning": "Renderer visibility toggles are Cycles only",
}

import os

import bpy
import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed
from bpy.props import (
    BoolProperty, CollectionProperty,
    PointerProperty, IntProperty, StringProperty
)
from bpy.types import PropertyGroup, Panel, Operator, UIList

BOOL_MOD_NAME = "GC_BooleanClip"

_preview = None


def _icon():
    """Lazy custom-icon lookup; returns 0 when the image is unavailable."""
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
    try:
        return _preview["main"].icon_id
    except KeyError:
        return 0


# ─────────────────────────────────────────────────────────────────────────────
#  PROPERTY GROUPS
# ─────────────────────────────────────────────────────────────────────────────

class GC_ObjectCameraRayItem(PropertyGroup):
    obj: PointerProperty(name="Object", type=bpy.types.Object)
    camera_rays: BoolProperty(
        name="Camera Rays Only",
        description=(
            "ON: cut is visible to the camera only, lighting stays unchanged "
            "(no real hole).\n"
            "OFF: real hole, global light enters through the cut"
        ),
        default=True,
    )


class GC_ExcludedItem(PropertyGroup):
    obj: PointerProperty(name="Object", type=bpy.types.Object)


class GC_Settings(PropertyGroup):
    clip_object: PointerProperty(
        name="Clip Volume",
        type=bpy.types.Object,
        description="Mesh that defines the clipping volume",
    )
    affected_objects: CollectionProperty(type=GC_ObjectCameraRayItem)
    affected_active_idx: IntProperty(default=0)
    excluded_objects: CollectionProperty(type=GC_ExcludedItem)
    excluded_active_idx: IntProperty(default=0)
    default_camera_rays: BoolProperty(
        name="Camera Rays Only (default)",
        description="Default value used for newly added objects",
        default=True,
    )


# ─────────────────────────────────────────────────────────────────────────────
#  HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def get_settings(context):
    return context.scene.gc_settings


def excluded_names(settings):
    return {e.obj.name for e in settings.excluded_objects if e.obj}


def affected_entry(settings, obj):
    for item in settings.affected_objects:
        if item.obj == obj:
            return item
    return None


def _make_clip_invisible(clip_obj):
    clip_obj.hide_render            = True
    clip_obj.display_type           = 'WIRE'
    clip_obj.visible_camera         = False
    clip_obj.visible_diffuse        = False
    clip_obj.visible_glossy         = False
    clip_obj.visible_transmission   = False
    clip_obj.visible_volume_scatter = False
    clip_obj.visible_shadow         = False


def _restore_clip_visibility(clip_obj):
    clip_obj.hide_render            = False
    clip_obj.display_type           = 'SOLID'
    clip_obj.visible_camera         = True
    clip_obj.visible_diffuse        = True
    clip_obj.visible_glossy         = True
    clip_obj.visible_transmission   = True
    clip_obj.visible_volume_scatter = True
    clip_obj.visible_shadow         = True


def _remove_boolean(obj):
    """Drop the Geo Clipper boolean modifier from an object, if present."""
    mod = obj.modifiers.get(BOOL_MOD_NAME)
    if mod is not None:
        obj.modifiers.remove(mod)


def _apply_boolean(obj, clip_obj, camera_rays: bool):
    """
    camera_rays=True  (Camera Only):
        Boolean FLOAT — the cut removes camera visibility only.
        Light rays (diffuse/glossy/shadow) do not pass through because the
        geometry still exists for Cycles on those paths.
        The object's original material shows on the cut section.

    camera_rays=False (Full Cut):
        Boolean EXACT — real geometric hole.
        Cycles sees the hole on every ray: global light enters.
    """
    clip_obj.visible_shadow = False

    mod_name = BOOL_MOD_NAME
    if mod_name in obj.modifiers:
        mod = obj.modifiers[mod_name]
        if mod.object != clip_obj:
            obj.modifiers.remove(mod)
            mod = obj.modifiers.new(name=mod_name, type='BOOLEAN')
    else:
        mod = obj.modifiers.new(name=mod_name, type='BOOLEAN')

    mod.operation = 'DIFFERENCE'
    mod.object    = clip_obj
    mod.solver    = 'FLOAT' if camera_rays else 'EXACT'


def _sync_all(settings):
    """Re-apply the clip boolean to every affected object."""
    clip = settings.clip_object
    if not clip:
        return
    for item in settings.affected_objects:
        if item.obj:
            _apply_boolean(item.obj, clip, item.camera_rays)


# ─────────────────────────────────────────────────────────────────────────────
#  OPERATORS
# ─────────────────────────────────────────────────────────────────────────────

class GC_OT_MakeClipper(Operator):
    """Use the selected mesh as clip volume and apply it to the scene"""
    bl_idname  = "gc.make_clipper"
    bl_label   = "Make Selected Clip Volume"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = get_settings(context)
        obj = context.active_object
        if not obj or obj.type != 'MESH':
            self.report({'ERROR'}, "Select a mesh to use as clip volume.")
            return {'CANCELLED'}
        settings.clip_object = obj
        bpy.ops.gc.apply_clip()
        return {'FINISHED'}


class GC_OT_ApplyClip(Operator):
    """Apply or refresh the Boolean on all non-excluded objects"""
    bl_idname  = "gc.apply_clip"
    bl_label   = "Apply / Refresh Clip"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = get_settings(context)
        clip = settings.clip_object

        if not clip:
            self.report({'ERROR'}, "No clip volume set.")
            return {'CANCELLED'}
        if clip.type != 'MESH':
            self.report({'ERROR'}, "The clip volume must be a mesh.")
            return {'CANCELLED'}

        _make_clip_invisible(clip)
        exc = excluded_names(settings)
        existing_names = {item.obj.name for item in settings.affected_objects if item.obj}
        count_new = 0

        for obj in context.scene.objects:
            if obj.type != 'MESH':
                continue
            if obj.name == clip.name:
                continue
            if obj.name in exc:
                continue

            if obj.name not in existing_names:
                entry = settings.affected_objects.add()
                entry.obj         = obj
                entry.camera_rays = settings.default_camera_rays
                count_new += 1

            item = affected_entry(settings, obj)
            if item:
                _apply_boolean(obj, clip, item.camera_rays)

        self.report({'INFO'}, f"Geo Clipper applied. {count_new} object(s) added.")
        return {'FINISHED'}


class GC_OT_RemoveClip(Operator):
    """Remove all Geo Clipper Boolean modifiers"""
    bl_idname  = "gc.remove_clip"
    bl_label   = "Remove All Clip"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = get_settings(context)
        if settings.clip_object:
            _restore_clip_visibility(settings.clip_object)
        count = 0
        for obj in context.scene.objects:
            if obj.type == 'MESH' and BOOL_MOD_NAME in obj.modifiers:
                _remove_boolean(obj)
                count += 1
        settings.affected_objects.clear()
        self.report({'INFO'}, f"Geo Clipper removed from {count} object(s).")
        return {'FINISHED'}


class GC_OT_SetAllCameraRays(Operator):
    """Set camera-rays-only ON or OFF for every affected object"""
    bl_idname  = "gc.set_all_camera_rays"
    bl_label   = "Set All Camera Rays"
    bl_options = {'REGISTER', 'UNDO'}

    value: BoolProperty(default=True)

    def execute(self, context):
        settings = get_settings(context)
        for item in settings.affected_objects:
            item.camera_rays = self.value
        _sync_all(settings)
        stato = "Camera Only (lighting unchanged)" if self.value else "Full Cut (light enters)"
        self.report({'INFO'}, f"All objects: {stato}")
        return {'FINISHED'}


class GC_OT_ToggleCameraRaysItem(Operator):
    """Invert the ray mode of a single object"""
    bl_idname  = "gc.toggle_camera_rays_item"
    bl_label   = "Toggle Camera Rays"
    bl_options = {'REGISTER', 'UNDO'}

    obj_name: StringProperty()

    def execute(self, context):
        settings = get_settings(context)
        for item in settings.affected_objects:
            if item.obj and item.obj.name == self.obj_name:
                item.camera_rays = not item.camera_rays
                if settings.clip_object:
                    _apply_boolean(item.obj, settings.clip_object, item.camera_rays)
                stato = "Camera Only" if item.camera_rays else "Full Cut"
                self.report({'INFO'}, f"'{self.obj_name}': {stato}")
                return {'FINISHED'}
        return {'CANCELLED'}


class GC_OT_AddExcluded(Operator):
    """Add the active object to the exclusion list (removes its Boolean)"""
    bl_idname  = "gc.add_excluded"
    bl_label   = "Exclude Active Object"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = get_settings(context)
        obj = context.active_object
        if not obj:
            self.report({'WARNING'}, "No active object.")
            return {'CANCELLED'}
        if obj == settings.clip_object:
            self.report({'WARNING'}, "The clip volume itself cannot be excluded.")
            return {'CANCELLED'}
        for e in settings.excluded_objects:
            if e.obj == obj:
                self.report({'WARNING'}, f"'{obj.name}' is already excluded.")
                return {'CANCELLED'}
        for i, item in enumerate(settings.affected_objects):
            if item.obj == obj:
                settings.affected_objects.remove(i)
                break
        _remove_boolean(obj)
        entry = settings.excluded_objects.add()
        entry.obj = obj
        self.report({'INFO'}, f"'{obj.name}' excluded from clipping.")
        return {'FINISHED'}


class GC_OT_RemoveExcluded(Operator):
    """Remove the selected entry from the exclusion list"""
    bl_idname  = "gc.remove_excluded"
    bl_label   = "Include Object Again"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        settings = get_settings(context)
        idx = settings.excluded_active_idx
        if idx < len(settings.excluded_objects):
            settings.excluded_objects.remove(idx)
            settings.excluded_active_idx = max(0, idx - 1)
        return {'FINISHED'}


# ─────────────────────────────────────────────────────────────────────────────
#  UI LISTS
# ─────────────────────────────────────────────────────────────────────────────

class GC_UL_AffectedObjects(UIList):
    bl_idname = "GC_UL_affected_objects"

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname):
        if not item.obj:
            layout.label(text="(deleted)", icon='ERROR')
            return
        row = layout.row(align=True)
        row.label(text=item.obj.name, icon='OBJECT_DATA')
        icon_id = 'RESTRICT_RENDER_OFF' if item.camera_rays else 'RESTRICT_RENDER_ON'
        label   = "Cam Only" if item.camera_rays else "Full Cut"
        op = row.operator("gc.toggle_camera_rays_item", text=label, icon=icon_id, emboss=True)
        op.obj_name = item.obj.name


class GC_UL_ExcludedObjects(UIList):
    bl_idname = "GC_UL_excluded_objects"

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname):
        if item.obj:
            layout.prop(item, "obj", text="", emboss=False, icon='OBJECT_DATA')
        else:
            layout.label(text="(deleted)", icon='ERROR')


# ─────────────────────────────────────────────────────────────────────────────
#  PANEL
# ─────────────────────────────────────────────────────────────────────────────

class GC_PT_Main(Panel):
    bl_label       = "Geo Clipper"
    bl_idname      = "GC_PT_main"
    bl_space_type  = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category    = "Geo Clipper"

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        layout   = self.layout
        settings = get_settings(context)
        scene    = context.scene

        # Cycles-only warning
        if scene.render.engine != 'CYCLES':
            box = layout.box()
            box.label(text="Switch to Cycles: this effect is Cycles only", icon='ERROR')
            layout.separator()

        # ── Clip Volume ───────────────────────────────────────────────────────
        box = layout.box()
        col = box.column(align=True)
        col.label(text="Clip Volume", icon_value=_icon())
        col.operator("gc.make_clipper", text="Make Selected Clip Volume", icon='RADIOBUT_ON')
        col.separator(factor=0.4)
        col.prop(settings, "clip_object", text="Mesh")
        col.separator(factor=0.4)
        col.prop(settings, "default_camera_rays")
        col.separator(factor=0.6)
        row = col.row(align=True)
        row.scale_y = 1.3
        row.operator("gc.apply_clip",  text="Apply / Refresh", icon='CHECKMARK')
        row.operator("gc.remove_clip", text="Remove All",      icon='X')

        layout.separator()

        # ── Per-object ray mode ───────────────────────────────────────────────
        box = layout.box()
        box.label(text="Ray Mode per Object", icon='RESTRICT_RENDER_OFF')

        leg = box.column(align=True)
        leg.scale_y = 0.75
        leg.label(text="Cam Only: lighting unchanged, no real hole", icon='RESTRICT_RENDER_OFF')
        leg.label(text="Full Cut: light enters through the cut",      icon='RESTRICT_RENDER_ON')
        box.separator(factor=0.3)

        row_all = box.row(align=True)
        op_on  = row_all.operator("gc.set_all_camera_rays", text="All: Cam Only", icon='RESTRICT_RENDER_OFF')
        op_on.value = True
        op_off = row_all.operator("gc.set_all_camera_rays", text="All: Full Cut",  icon='RESTRICT_RENDER_ON')
        op_off.value = False
        box.separator(factor=0.3)

        box.template_list(
            "GC_UL_affected_objects", "",
            settings, "affected_objects",
            settings, "affected_active_idx",
            rows=5,
        )

        layout.separator()

        # ── Exclusions ────────────────────────────────────────────────────────
        box = layout.box()
        box.label(text="Exclude from Clipping", icon='RESTRICT_SELECT_OFF')
        row3 = box.row()
        row3.template_list(
            "GC_UL_excluded_objects", "",
            settings, "excluded_objects",
            settings, "excluded_active_idx",
            rows=3,
        )
        col3 = row3.column(align=True)
        col3.operator("gc.add_excluded",    text="", icon='ADD')
        col3.operator("gc.remove_excluded", text="", icon='REMOVE')
        box.label(text="Select an object, then + to exclude it", icon='INFO')


# ─────────────────────────────────────────────────────────────────────────────
#  REGISTRATION
# ─────────────────────────────────────────────────────────────────────────────

classes = (
    GC_ObjectCameraRayItem,
    GC_ExcludedItem,
    GC_Settings,
    GC_UL_AffectedObjects,
    GC_UL_ExcludedObjects,
    GC_OT_MakeClipper,
    GC_OT_ApplyClip,
    GC_OT_RemoveClip,
    GC_OT_SetAllCameraRays,
    GC_OT_ToggleCameraRaysItem,
    GC_OT_AddExcluded,
    GC_OT_RemoveExcluded,
    GC_PT_Main,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.gc_settings = PointerProperty(type=GC_Settings)
    _icon()


def unregister():
    global _preview
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None
    del bpy.types.Scene.gc_settings
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
