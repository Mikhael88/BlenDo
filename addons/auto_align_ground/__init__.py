bl_info = {
    "name": "Auto Align & Ground",
    "author": "Michele Faccoli",
    "version": (1, 0, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Sidebar > Align & Ground | Object > Transform",
    "description": "Set origin to geometry, center on X/Y, drop base to Z=0 and apply transforms in one click.",
    "category": "Object",
}

import os

import bpy
import bpy.utils.previews
from mathutils import Vector

SUPPORTED_GEOM_TYPES = {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META', 'POINTCLOUD', 'VOLUME', 'GPENCIL'}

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


# ==============================================================================
# Preferences
# ==============================================================================

class AutoAlignGroundAddonPreferences(bpy.types.AddonPreferences):
    bl_idname = __name__

    panel_category: bpy.props.StringProperty(
        name="Sidebar Tab Name",
        description="Name of the 3D Viewport Sidebar (N-panel) tab",
        default="Align & Ground",
        update=lambda self, context: update_panel_category(self, context)
    )

    def draw(self, context):
        layout = self.layout
        layout.label(text="Sidebar (N-panel) tab name in the 3D Viewport:")
        layout.prop(self, "panel_category")


def update_panel_category(self, context):
    try:
        bpy.utils.unregister_class(OBJECT_PT_AutoAlignGroundPanel)
        OBJECT_PT_AutoAlignGroundPanel.bl_category = self.panel_category
        bpy.utils.register_class(OBJECT_PT_AutoAlignGroundPanel)
    except Exception:
        pass


# ==============================================================================
# Geometry Utilities
# ==============================================================================

def get_world_bounds(obj):
    """Calculates min and max world coordinates of an object's bounding box."""
    if not hasattr(obj, "bound_box") or obj.bound_box is None:
        loc = obj.matrix_world.translation
        return loc.x, loc.x, loc.y, loc.y, loc.z, loc.z

    corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    min_x = min(c.x for c in corners)
    max_x = max(c.x for c in corners)
    min_y = min(c.y for c in corners)
    max_y = max(c.y for c in corners)
    min_z = min(c.z for c in corners)
    max_z = max(c.z for c in corners)
    return min_x, max_x, min_y, max_y, min_z, max_z


def get_collective_world_bounds(objects):
    """Calculates collective bounding box across all specified objects."""
    all_corners = []
    for obj in objects:
        if hasattr(obj, "bound_box") and obj.bound_box is not None:
            all_corners.extend([obj.matrix_world @ Vector(c) for c in obj.bound_box])
        else:
            all_corners.append(obj.matrix_world.translation)

    if not all_corners:
        return 0.0, 0.0, 0.0, 0.0, 0.0, 0.0

    min_x = min(c.x for c in all_corners)
    max_x = max(c.x for c in all_corners)
    min_y = min(c.y for c in all_corners)
    max_y = max(c.y for c in all_corners)
    min_z = min(c.z for c in all_corners)
    max_z = max(c.z for c in all_corners)
    return min_x, max_x, min_y, max_y, min_z, max_z


def get_root_objects(objects):
    """Finds root objects whose parent is not part of the selection."""
    obj_set = set(objects)
    return [o for o in objects if o.parent not in obj_set]


# ==============================================================================
# Operator
# ==============================================================================

class OBJECT_OT_AutoAlignGround(bpy.types.Operator):
    """Automatically set origin to geometry, align center on X/Y, ground base to Z=0, and apply all transformations"""
    bl_idname = "object.auto_align_ground"
    bl_label = "Auto Align & Ground"
    bl_options = {'REGISTER', 'UNDO'}

    align_xy: bpy.props.BoolProperty(
        name="Center on X & Y",
        description="Center the object on the X and Y axes (X=0, Y=0)",
        default=True
    )

    ground_z: bpy.props.BoolProperty(
        name="Ground Base to Floor (Z=0)",
        description="Place the lowest bounding point at the ground plane Z=0",
        default=True
    )

    apply_transforms: bpy.props.BoolProperty(
        name="Apply All Transforms",
        description="Apply Location, Rotation, and Scale",
        default=True
    )

    set_origin_first: bpy.props.BoolProperty(
        name="Origin to Geometry First",
        description="Set object origin to geometry center before alignment",
        default=True
    )

    origin_center_type: bpy.props.EnumProperty(
        name="Origin Center Method",
        description="Method used for origin_set",
        items=[
            ('BOUNDS', "Bounding Box", "Center of bounding box"),
            ('MEDIAN', "Median", "Center of vertex mass"),
        ],
        default='BOUNDS'
    )

    mode: bpy.props.EnumProperty(
        name="Processing Mode",
        description="Process objects individually or as a combined group",
        items=[
            ('INDIVIDUAL', "Individual (Each Object)", "Align each selected object independently to origin"),
            ('COLLECTIVE', "Collective (Keep Group)", "Treat selection as a single unit, preserving relative spacing"),
        ],
        default='INDIVIDUAL'
    )

    pivot_result: bpy.props.EnumProperty(
        name="Pivot Position",
        description="Where the final origin / pivot should reside",
        items=[
            ('BOTTOM', "Base Center (Floor)", "Origin is at bottom-center (0,0,0) on the floor"),
            ('GEOMETRY', "Geometry Center", "Re-center origin to the middle of the geometry"),
        ],
        default='BOTTOM'
    )

    make_single_user: bpy.props.BoolProperty(
        name="Auto Make Single User",
        description="Duplicate multi-user mesh data to prevent errors when applying transforms",
        default=True
    )

    @classmethod
    def poll(cls, context):
        return bool(context.selected_objects)

    def execute(self, context):
        selected_objs = list(context.selected_objects)
        if not selected_objs:
            self.report({'WARNING'}, "No objects selected.")
            return {'CANCELLED'}

        prev_active = context.view_layer.objects.active
        prev_selected = list(selected_objs)
        prev_mode = context.mode

        if prev_mode != 'OBJECT' and prev_active:
            try:
                bpy.ops.object.mode_set(mode='OBJECT')
            except Exception:
                pass

        processed_count = 0

        try:
            if self.mode == 'INDIVIDUAL':
                for obj in selected_objs:
                    # Select only this object
                    bpy.ops.object.select_all(action='DESELECT')
                    obj.select_set(True)
                    context.view_layer.objects.active = obj

                    # 1. Origin to Geometry
                    if self.set_origin_first and obj.type in SUPPORTED_GEOM_TYPES:
                        try:
                            bpy.ops.object.origin_set(type='ORIGIN_GEOMETRY', center=self.origin_center_type)
                        except Exception:
                            pass

                    context.view_layer.update()

                    # 2 & 3. Calculate World Bounding Box
                    min_x, max_x, min_y, max_y, min_z, max_z = get_world_bounds(obj)
                    center_x = (min_x + max_x) / 2.0
                    center_y = (min_y + max_y) / 2.0

                    offset_x = -center_x if self.align_xy else 0.0
                    offset_y = -center_y if self.align_xy else 0.0
                    offset_z = -min_z if self.ground_z else 0.0

                    obj.location.x += offset_x
                    obj.location.y += offset_y
                    obj.location.z += offset_z
                    context.view_layer.update()

                    # 4. Apply all transformations
                    if self.apply_transforms:
                        if self.make_single_user and obj.data and getattr(obj.data, "users", 1) > 1:
                            obj.data = obj.data.copy()

                        try:
                            bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
                        except Exception as e:
                            self.report({'WARNING'}, f"Could not apply transforms to {obj.name}: {e}")

                        context.view_layer.update()

                        # Re-center origin if user prefers Geometry Center
                        if self.pivot_result == 'GEOMETRY' and obj.type in SUPPORTED_GEOM_TYPES:
                            try:
                                bpy.ops.object.origin_set(type='ORIGIN_GEOMETRY', center=self.origin_center_type)
                            except Exception:
                                pass
                            context.view_layer.update()

                    processed_count += 1

            else:  # COLLECTIVE
                roots = get_root_objects(selected_objs)

                # 1. Origin to Geometry for each member
                if self.set_origin_first:
                    for obj in selected_objs:
                        if obj.type in SUPPORTED_GEOM_TYPES:
                            bpy.ops.object.select_all(action='DESELECT')
                            obj.select_set(True)
                            context.view_layer.objects.active = obj
                            try:
                                bpy.ops.object.origin_set(type='ORIGIN_GEOMETRY', center=self.origin_center_type)
                            except Exception:
                                pass

                context.view_layer.update()

                # 2 & 3. Calculate Collective Bounds
                min_x, max_x, min_y, max_y, min_z, max_z = get_collective_world_bounds(selected_objs)
                center_x = (min_x + max_x) / 2.0
                center_y = (min_y + max_y) / 2.0

                offset_x = -center_x if self.align_xy else 0.0
                offset_y = -center_y if self.align_xy else 0.0
                offset_z = -min_z if self.ground_z else 0.0

                # Shift root objects so children inherit offset cleanly
                for root in roots:
                    root.location.x += offset_x
                    root.location.y += offset_y
                    root.location.z += offset_z

                context.view_layer.update()

                # 4. Apply transformations to all selected
                if self.apply_transforms:
                    for obj in selected_objs:
                        if self.make_single_user and obj.data and getattr(obj.data, "users", 1) > 1:
                            obj.data = obj.data.copy()

                    bpy.ops.object.select_all(action='DESELECT')
                    for obj in selected_objs:
                        obj.select_set(True)
                    if roots:
                        context.view_layer.objects.active = roots[0]
                    else:
                        context.view_layer.objects.active = selected_objs[0]

                    try:
                        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
                    except Exception as e:
                        self.report({'WARNING'}, f"Could not apply transforms: {e}")

                    context.view_layer.update()

                    if self.pivot_result == 'GEOMETRY':
                        for obj in selected_objs:
                            if obj.type in SUPPORTED_GEOM_TYPES:
                                bpy.ops.object.select_all(action='DESELECT')
                                obj.select_set(True)
                                context.view_layer.objects.active = obj
                                try:
                                    bpy.ops.object.origin_set(type='ORIGIN_GEOMETRY', center=self.origin_center_type)
                                except Exception:
                                    pass

                processed_count = len(selected_objs)

        finally:
            # Restore selection & active
            bpy.ops.object.select_all(action='DESELECT')
            for o in prev_selected:
                try:
                    o.select_set(True)
                except Exception:
                    pass
            if prev_active:
                try:
                    context.view_layer.objects.active = prev_active
                except Exception:
                    pass

            if prev_mode != 'OBJECT' and prev_active:
                try:
                    bpy.ops.object.mode_set(mode=prev_mode)
                except Exception:
                    pass

        self.report({'INFO'}, f"Auto Align & Ground: Processed {processed_count} object(s) successfully.")
        return {'FINISHED'}


# ==============================================================================
# UI Panel
# ==============================================================================

class OBJECT_PT_AutoAlignGroundPanel(bpy.types.Panel):
    """Creates a Panel in the 3D View Sidebar"""
    bl_label = "Auto Align & Ground"
    bl_idname = "OBJECT_PT_auto_align_ground_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Align & Ground"

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        layout = self.layout
        scn = context.scene

        sel_count = len(context.selected_objects)

        row = layout.row(align=True)
        row.label(text=f"Selected objects: {sel_count}", icon='OBJECT_DATA')

        # Main action button
        col = layout.column(align=True)
        col.scale_y = 1.8
        op = col.operator("object.auto_align_ground", text="Align & Ground Selected", icon_value=_icon())
        op.align_xy = scn.aag_align_xy
        op.ground_z = scn.aag_ground_z
        op.apply_transforms = scn.aag_apply_transforms
        op.set_origin_first = scn.aag_set_origin_first
        op.origin_center_type = scn.aag_origin_center_type
        op.mode = scn.aag_mode
        op.pivot_result = scn.aag_pivot_result
        op.make_single_user = scn.aag_make_single_user

        # Steps
        box = layout.box()
        box.label(text="Steps", icon='PREFERENCES')
        steps = box.column(align=True)
        steps.prop(scn, "aag_set_origin_first")
        steps.prop(scn, "aag_align_xy")
        steps.prop(scn, "aag_ground_z")
        steps.prop(scn, "aag_apply_transforms")

        # Settings
        box = layout.box()
        box.label(text="Settings", icon='SETTINGS')
        box.prop(scn, "aag_mode")
        box.prop(scn, "aag_make_single_user")
        sub = box.column(align=True)
        sub.enabled = scn.aag_set_origin_first
        sub.prop(scn, "aag_origin_center_type")
        sub = box.column(align=True)
        sub.enabled = scn.aag_apply_transforms
        sub.prop(scn, "aag_pivot_result")


def menu_func(self, context):
    self.layout.separator()
    self.layout.operator(OBJECT_OT_AutoAlignGround.bl_idname, text="Auto Align & Ground (Floor Z=0)", icon_value=_icon())


# ==============================================================================
# Registration
# ==============================================================================

classes = (
    AutoAlignGroundAddonPreferences,
    OBJECT_OT_AutoAlignGround,
    OBJECT_PT_AutoAlignGroundPanel,
)

def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    for cls in classes:
        bpy.utils.register_class(cls)

    _icon()

    # Scene properties for persistent panel settings
    bpy.types.Scene.aag_align_xy = bpy.props.BoolProperty(
        name="Center on X & Y",
        description="Center object bounding box on X and Y axes (X=0, Y=0)",
        default=True
    )
    bpy.types.Scene.aag_ground_z = bpy.props.BoolProperty(
        name="Ground to Floor (Z=0)",
        description="Place lowest point of base on floor plane (Z=0)",
        default=True
    )
    bpy.types.Scene.aag_apply_transforms = bpy.props.BoolProperty(
        name="Apply All Transforms",
        description="Apply Location, Rotation, and Scale",
        default=True
    )
    bpy.types.Scene.aag_set_origin_first = bpy.props.BoolProperty(
        name="Origin to Geometry First",
        description="Set origin to geometry center before moving",
        default=True
    )
    bpy.types.Scene.aag_origin_center_type = bpy.props.EnumProperty(
        name="Origin Method",
        description="Bounding box center vs vertex median center",
        items=[
            ('BOUNDS', "Bounding Box", "Center of bounding box"),
            ('MEDIAN', "Median", "Center of vertex mass"),
        ],
        default='BOUNDS'
    )
    bpy.types.Scene.aag_mode = bpy.props.EnumProperty(
        name="Mode",
        description="Process objects individually or as a combined group",
        items=[
            ('INDIVIDUAL', "Individual (Each Object)", "Align each selected object separately to origin"),
            ('COLLECTIVE', "Collective (Keep Group)", "Treat selection as a single group, preserving relative spacing"),
        ],
        default='INDIVIDUAL'
    )
    bpy.types.Scene.aag_pivot_result = bpy.props.EnumProperty(
        name="Final Pivot",
        description="Where the final origin / pivot should reside",
        items=[
            ('BOTTOM', "Base Center (Floor)", "Origin at (0,0,0) bottom-center on floor"),
            ('GEOMETRY', "Geometry Center", "Origin re-centered to middle of geometry"),
        ],
        default='BOTTOM'
    )
    bpy.types.Scene.aag_make_single_user = bpy.props.BoolProperty(
        name="Make Single User",
        description="Automatically duplicate multi-user mesh data to prevent transform apply errors",
        default=True
    )

    if hasattr(bpy.types, "VIEW3D_MT_transform_object"):
        bpy.types.VIEW3D_MT_transform_object.append(menu_func)
    if hasattr(bpy.types, "VIEW3D_MT_object_context_menu"):
        bpy.types.VIEW3D_MT_object_context_menu.append(menu_func)


def unregister():
    if hasattr(bpy.types, "VIEW3D_MT_transform_object"):
        bpy.types.VIEW3D_MT_transform_object.remove(menu_func)
    if hasattr(bpy.types, "VIEW3D_MT_object_context_menu"):
        bpy.types.VIEW3D_MT_object_context_menu.remove(menu_func)

    del bpy.types.Scene.aag_align_xy
    del bpy.types.Scene.aag_ground_z
    del bpy.types.Scene.aag_apply_transforms
    del bpy.types.Scene.aag_set_origin_first
    del bpy.types.Scene.aag_origin_center_type
    del bpy.types.Scene.aag_mode
    del bpy.types.Scene.aag_pivot_result
    del bpy.types.Scene.aag_make_single_user

    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)

    global _preview
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None


if __name__ == "__main__":
    register()
