"""Properties-editor UI and operators for modo_passes.

Owns the panel, the two UI lists, the group dropdown (a dynamic enum stored in
``scene.mp_group_select``) and every operator whose ``bl_idname`` starts with
``mp.`` except ``mp.render_passes`` (that one lives in render.py).
"""

import os

import bpy
import bpy.utils.previews  # not auto-exposed on Blender 5.x

from . import engine, properties, render

_NONE_ID = "__none__"
_PASSES_LIST_ID = "MP_PASSES"
_OVERRIDES_LIST_ID = "MP_OVERRIDES"

# ---------------------------------------------------------------------------
# custom icon (loaded lazily: no GPU context at register time in background)
# ---------------------------------------------------------------------------

_preview = None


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
    try:
        return _preview["main"].icon_id
    except Exception:
        return 0


def _icon_kwargs(fallback):
    """``icon_value`` for our icon, or the fallback built-in icon."""
    value = _icon()
    return {"icon_value": value} if value else {"icon": fallback}


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def _props(context):
    scene = getattr(context, "scene", None)
    return getattr(scene, "mp_passes", None) if scene is not None else None


def _undo(message):
    try:
        bpy.ops.ed.undo_push(message="Modo Passes: " + message)
    except Exception:
        pass


def _active_props(context):
    """``(group, pass)`` of the active pass, or ``None``."""
    scene = getattr(context, "scene", None)
    if scene is None or not hasattr(scene, "mp_passes"):
        return None
    return properties.active_pass(scene)


def _unique_name(base, existing):
    taken = set(existing)
    if base not in taken:
        return base
    index = 1
    while True:
        candidate = "%s.%03d" % (base, index)
        if candidate not in taken:
            return candidate
        index += 1


def _index_of(collection, item):
    for index, entry in enumerate(collection):
        if entry == item:
            return index
    return 0


def _selected_group(scene):
    """Group whose passes are shown in the panel (independent from the pass
    stack: browsing a group never drops the active passes)."""
    props = scene.mp_passes
    if not len(props.groups):
        return None
    index = min(max(props.group_index, 0), len(props.groups) - 1)
    return props.groups[index]


def _sync_group_enum(scene):
    """Keep the dropdown in step with the engine's active group."""
    props = scene.mp_passes
    selector = getattr(scene, "mp_group_select", None)
    if selector is None:
        return
    group = _selected_group(scene)
    wanted = group.name if group is not None else _NONE_ID
    if selector.group_id == wanted:
        return
    try:
        selector.group_id = wanted
    except (TypeError, ValueError):
        pass


def _group_items(self, context):
    scene = getattr(context, "scene", None)
    props = getattr(scene, "mp_passes", None) if scene is not None else None
    items = []
    if props is not None:
        for index, group in enumerate(props.groups):
            label = group.name or "(unnamed)"
            items.append((group.name, label, "Activate pass group '%s'" % label, index))
    return items or [(_NONE_ID, "(none)", "No pass groups yet", 0)]


def _on_group_select(self, context):
    """The dropdown only picks which group the panel shows; active passes of the
    other groups keep their overrides applied."""
    props = _props(context)
    if props is None:
        return
    scene = context.scene
    group = properties.get_group(scene, self.group_id) if self.group_id != _NONE_ID else None
    props.group_index = _index_of(props.groups, group) if group is not None else 0


# ---------------------------------------------------------------------------
# property group for the dynamic enum
# ---------------------------------------------------------------------------


class MPGroupSelect(bpy.types.PropertyGroup):
    group_id: bpy.props.EnumProperty(
        name="Group",
        description="Active pass group",
        items=_group_items,
        update=_on_group_select,
        options={'SKIP_SAVE'},
    )


# ---------------------------------------------------------------------------
# UI lists
# ---------------------------------------------------------------------------


class MP_UL_passes(bpy.types.UIList):
    bl_idname = "MP_UL_passes"

    def draw_item(self, context, layout, data, item, icon, active_data,
                  active_propname, index):
        props = _props(context)
        focused_name = props.active_pass_name if props is not None else ""
        focused_group = props.active_group_name if props is not None else ""
        group_name = getattr(data, "name", "")
        is_focused = bool(item.name) and item.name == focused_name and group_name == focused_group
        is_pinned = (not is_focused and bool(item.name)
                     and (group_name, item.name) in set(engine.stack_pairs(context.scene)))

        row = layout.row(align=True)
        columns = row.split(factor=0.62)
        left = columns.row(align=True)
        op = left.operator(
            "mp.pass_activate",
            text=item.name or "(unnamed)",
            emboss=False,
            icon='RADIOBUT_ON' if is_focused else ('PINNED' if is_pinned else 'RADIOBUT_OFF'),
        )
        op.name = item.name

        right = columns.row(align=True)
        right.alignment = 'RIGHT'
        code = properties.pass_code(item)
        if code and code != item.name:
            right.label(text=code)
        toggle = right.row(align=True)
        toggle.alignment = 'RIGHT'
        toggle.prop(
            item, "render_enabled", text="", emboss=False,
            icon='RESTRICT_RENDER_OFF' if item.render_enabled else 'RESTRICT_RENDER_ON',
        )


class MP_UL_overrides(bpy.types.UIList):
    bl_idname = "MP_UL_overrides"

    def draw_item(self, context, layout, data, item, icon, active_data,
                  active_propname, index):
        try:
            target, path, value = engine.override_display(item)
        except Exception:
            target, path, value = "?", "?", "?"

        split = layout.split(factor=0.34)
        split.label(text=target or "-", icon='DOT')
        rest = split.split(factor=0.55)
        rest.label(text=path or "-")
        rest.label(text=value or "-")


# ---------------------------------------------------------------------------
# group operators
# ---------------------------------------------------------------------------


class MP_OT_group_add(bpy.types.Operator):
    bl_idname = "mp.group_add"
    bl_label = "Add Pass Group"
    bl_description = "Create a new, empty pass group"

    @classmethod
    def poll(cls, context):
        return _props(context) is not None

    def execute(self, context):
        scene = context.scene
        props = scene.mp_passes
        name = _unique_name("Group", [group.name for group in props.groups])
        group = props.groups.add()
        group.name = name
        props.group_index = len(props.groups) - 1
        _sync_group_enum(scene)
        _undo("add group")
        return {'FINISHED'}


class MP_OT_group_remove(bpy.types.Operator):
    bl_idname = "mp.group_remove"
    bl_label = "Remove Pass Group"
    bl_description = "Delete the selected pass group and all of its passes"

    @classmethod
    def poll(cls, context):
        props = _props(context)
        return props is not None and len(props.groups) > 0

    def execute(self, context):
        scene = context.scene
        props = scene.mp_passes
        group = _selected_group(scene)
        if group is None:
            self.report({'WARNING'}, "No pass group selected")
            return {'CANCELLED'}
        for group_name, pass_name in engine.stack_pairs(scene):
            if group_name != group.name:
                continue
            try:
                engine.release_pass(scene, group_name, pass_name)
            except Exception as exc:
                self.report({'ERROR'}, "Could not release pass: %s" % exc)
                return {'CANCELLED'}
        index = _index_of(props.groups, group)
        props.groups.remove(index)
        if len(props.groups):
            props.group_index = min(index, len(props.groups) - 1)
        else:
            props.group_index = 0
            props.active_group_name = ""
        _sync_group_enum(scene)
        _undo("remove group")
        return {'FINISHED'}


class MP_OT_group_rename(bpy.types.Operator):
    bl_idname = "mp.group_rename"
    bl_label = "Rename Pass Group"
    bl_description = "Rename the selected pass group"

    new_name: bpy.props.StringProperty(
        name="Name",
        description="New group name",
        default="",
    )

    @classmethod
    def poll(cls, context):
        scene = getattr(context, "scene", None)
        if _props(context) is None or scene is None:
            return False
        return _selected_group(scene) is not None

    def invoke(self, context, event):
        group = _selected_group(context.scene)
        if group is not None:
            self.new_name = group.name
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        scene = context.scene
        props = scene.mp_passes
        group = _selected_group(scene)
        if group is None:
            self.report({'WARNING'}, "No pass group selected")
            return {'CANCELLED'}
        name = self.new_name.strip()
        if not name:
            self.report({'ERROR'}, "Group name cannot be empty")
            return {'CANCELLED'}
        old_name = group.name
        index = _index_of(props.groups, group)
        name = _unique_name(
            name,
            [entry.name for position, entry in enumerate(props.groups) if position != index],
        )
        if name != old_name:
            group.name = name
            engine.rename_group_reference(scene, old_name, name)
            _sync_group_enum(scene)
            _undo("rename group")
        self.report({'INFO'}, "Renamed group to '%s'" % name)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# pass operators
# ---------------------------------------------------------------------------


class MP_OT_pass_add(bpy.types.Operator):
    bl_idname = "mp.pass_add"
    bl_label = "New Pass"
    bl_description = "Create a pass in the active group and enter it"

    @classmethod
    def poll(cls, context):
        return _props(context) is not None

    def execute(self, context):
        scene = context.scene
        props = scene.mp_passes
        group = _selected_group(scene)
        if group is None:
            name = _unique_name("Group", [entry.name for entry in props.groups])
            group = props.groups.add()
            group.name = name
            props.group_index = len(props.groups) - 1
        pass_name = _unique_name("Pass", [entry.name for entry in group.passes])
        item = group.passes.add()
        item.name = pass_name
        item.render_enabled = True
        group.pass_index = len(group.passes) - 1
        try:
            engine.enter_pass(scene, group.name, item.name)
        except Exception as exc:
            self.report({'ERROR'}, "Could not enter new pass: %s" % exc)
            return {'CANCELLED'}
        _sync_group_enum(scene)
        _undo("add pass")
        self.report({'INFO'}, "Added pass '%s'" % item.name)
        return {'FINISHED'}


class MP_OT_pass_remove(bpy.types.Operator):
    bl_idname = "mp.pass_remove"
    bl_label = "Remove Pass"
    bl_description = "Delete the selected pass (Setup values are restored first)"

    @classmethod
    def poll(cls, context):
        props = _props(context)
        if props is None:
            return False
        group = _selected_group(context.scene)
        return group is not None and len(group.passes) > 0

    def execute(self, context):
        scene = context.scene
        props = scene.mp_passes
        group = _selected_group(scene)
        if group is None or not len(group.passes):
            self.report({'WARNING'}, "No pass to remove")
            return {'CANCELLED'}
        index = min(max(group.pass_index, 0), len(group.passes) - 1)
        item = group.passes[index]
        try:
            engine.release_pass(scene, group.name, item.name)
        except Exception as exc:
            self.report({'ERROR'}, "Could not release pass: %s" % exc)
            return {'CANCELLED'}
        name = item.name
        group.passes.remove(index)
        group.pass_index = min(index, max(0, len(group.passes) - 1))
        _undo("remove pass")
        self.report({'INFO'}, "Removed pass '%s'" % name)
        return {'FINISHED'}


class MP_OT_pass_duplicate(bpy.types.Operator):
    bl_idname = "mp.pass_duplicate"
    bl_label = "Duplicate Pass"
    bl_description = "Copy the selected pass and all of its overrides"

    @classmethod
    def poll(cls, context):
        props = _props(context)
        if props is None:
            return False
        group = _selected_group(context.scene)
        return group is not None and len(group.passes) > 0

    def execute(self, context):
        scene = context.scene
        group = _selected_group(scene)
        if group is None or not len(group.passes):
            self.report({'WARNING'}, "No pass to duplicate")
            return {'CANCELLED'}
        index = min(max(group.pass_index, 0), len(group.passes) - 1)
        source = group.passes[index]
        name = _unique_name(source.name or "Pass", [entry.name for entry in group.passes])
        duplicate = group.passes.add()
        duplicate.name = name
        duplicate.code = source.code
        duplicate.render_enabled = source.render_enabled
        for override in source.overrides:
            copied = duplicate.overrides.add()
            copied.target = override.target
            copied.path = override.path
            copied.value_json = override.value_json
            copied.setup_json = override.setup_json
        group.pass_index = len(group.passes) - 1
        _undo("duplicate pass")
        self.report({'INFO'}, "Duplicated pass as '%s'" % name)
        return {'FINISHED'}


class MP_OT_pass_rename(bpy.types.Operator):
    bl_idname = "mp.pass_rename"
    bl_label = "Rename Pass"
    bl_description = "Edit the commercial name and production code of a pass"

    new_name: bpy.props.StringProperty(
        name="Name",
        description="Commercial pass name",
        default="",
    )
    new_code: bpy.props.StringProperty(
        name="Code",
        description="Production code used for file naming; empty uses the name",
        default="",
    )
    pass_name: bpy.props.StringProperty(
        name="Pass",
        description="Pass to rename; empty renames the selected pass",
        default="",
    )

    @classmethod
    def poll(cls, context):
        scene = getattr(context, "scene", None)
        if _props(context) is None or scene is None:
            return False
        group = _selected_group(scene)
        return group is not None and len(group.passes) > 0

    def _target(self, group):
        if self.pass_name:
            for index, entry in enumerate(group.passes):
                if entry.name == self.pass_name:
                    return index, entry
            return None, None
        if not len(group.passes):
            return None, None
        index = min(max(group.pass_index, 0), len(group.passes) - 1)
        return index, group.passes[index]

    def invoke(self, context, event):
        group = _selected_group(context.scene)
        if group is None or not len(group.passes):
            self.report({'WARNING'}, "No pass to rename")
            return {'CANCELLED'}
        index, item = self._target(group)
        if item is None:
            self.report({'WARNING'}, "Pass '%s' not found" % self.pass_name)
            return {'CANCELLED'}
        self.new_name = item.name
        self.new_code = item.code
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        col = self.layout.column()
        col.prop(self, "new_name")
        col.prop(self, "new_code")

    def execute(self, context):
        scene = context.scene
        props = scene.mp_passes
        group = _selected_group(scene)
        if group is None or not len(group.passes):
            self.report({'WARNING'}, "No pass to rename")
            return {'CANCELLED'}
        index, item = self._target(group)
        if item is None:
            self.report({'WARNING'}, "Pass '%s' not found" % self.pass_name)
            return {'CANCELLED'}
        name = self.new_name.strip()
        if not name:
            self.report({'ERROR'}, "Pass name cannot be empty")
            return {'CANCELLED'}
        old_name = item.name
        code = self.new_code.strip()
        name = _unique_name(
            name,
            [entry.name for position, entry in enumerate(group.passes) if position != index],
        )
        if name != old_name:
            item.name = name
            engine.rename_pass_reference(scene, group.name, old_name, name)
            _undo("rename pass")
        if code != item.code:
            item.code = code
            _undo("edit pass code")
        self.report({'INFO'}, "Renamed pass to '%s'" % name)
        return {'FINISHED'}


class MP_OT_pass_activate(bpy.types.Operator):
    bl_idname = "mp.pass_activate"
    bl_label = "Activate Pass"
    bl_description = "Apply this pass and make it the edit target; passes of the other groups stay applied. An empty name exits to Setup"

    name: bpy.props.StringProperty(
        name="Pass",
        description="Pass to activate, empty to exit to Setup",
        default="",
    )

    @classmethod
    def poll(cls, context):
        return _props(context) is not None

    def execute(self, context):
        scene = context.scene
        props = scene.mp_passes
        if not self.name:
            if not props.active_pass_name:
                return {'FINISHED'}
            try:
                engine.exit_pass(scene, apply=True)
            except Exception as exc:
                self.report({'ERROR'}, "Could not exit pass: %s" % exc)
                return {'CANCELLED'}
            _undo("exit to setup")
            self.report({'INFO'}, "Returned to Setup")
            return {'FINISHED'}

        group = _selected_group(scene)
        if group is None:
            self.report({'WARNING'}, "No pass group selected")
            return {'CANCELLED'}
        item = properties.get_pass(group, self.name)
        if item is None:
            self.report({'WARNING'}, "Pass '%s' not found" % self.name)
            return {'CANCELLED'}
        if (props.active_group_name == group.name
                and props.active_pass_name == item.name):
            return {'FINISHED'}
        try:
            engine.enter_pass(scene, group.name, item.name)
        except Exception as exc:
            self.report({'ERROR'}, "Could not enter pass: %s" % exc)
            return {'CANCELLED'}
        group.pass_index = _index_of(group.passes, item)
        _sync_group_enum(scene)
        _undo("activate pass")
        self.report({'INFO'}, "Activated pass '%s'" % item.name)
        return {'FINISHED'}


class MP_OT_pass_release(bpy.types.Operator):
    bl_idname = "mp.pass_release"
    bl_label = "Release Pass"
    bl_description = "Drop this pass from the active stack; the other active passes stay applied"

    name: bpy.props.StringProperty(
        name="Pass",
        description="Pass to release; empty releases the selected pass",
        default="",
    )

    @classmethod
    def poll(cls, context):
        props = _props(context)
        if props is None:
            return False
        group = _selected_group(context.scene)
        return group is not None and len(group.passes) > 0

    def execute(self, context):
        scene = context.scene
        group = _selected_group(scene)
        if group is None:
            self.report({'WARNING'}, "No pass group selected")
            return {'CANCELLED'}
        index = min(max(group.pass_index, 0), len(group.passes) - 1)
        item = properties.get_pass(group, self.name) if self.name else group.passes[index]
        if item is None:
            self.report({'WARNING'}, "Pass '%s' not found" % self.name)
            return {'CANCELLED'}
        try:
            released = engine.release_pass(scene, group.name, item.name)
        except Exception as exc:
            self.report({'ERROR'}, "Could not release pass: %s" % exc)
            return {'CANCELLED'}
        if not released:
            self.report({'WARNING'}, "Pass '%s' is not active" % item.name)
            return {'CANCELLED'}
        _undo("release pass")
        self.report({'INFO'}, "Released pass '%s'" % item.name)
        return {'FINISHED'}


class MP_OT_apply(bpy.types.Operator):
    bl_idname = "mp.apply"
    bl_label = "Apply Edits"
    bl_description = "Store the scene edits as overrides of the active pass"

    @classmethod
    def poll(cls, context):
        return _active_props(context) is not None

    def execute(self, context):
        try:
            engine.apply_edits(context.scene)
        except Exception as exc:
            self.report({'ERROR'}, "Apply failed: %s" % exc)
            return {'CANCELLED'}
        _undo("apply edits")
        self.report({'INFO'}, "Applied edits to the active pass")
        return {'FINISHED'}


class MP_OT_discard(bpy.types.Operator):
    bl_idname = "mp.discard"
    bl_label = "Discard Edits"
    bl_description = "Throw away the pending edits and restore the pass baseline"

    @classmethod
    def poll(cls, context):
        return _active_props(context) is not None

    def execute(self, context):
        try:
            engine.discard_edits(context.scene)
        except Exception as exc:
            self.report({'ERROR'}, "Discard failed: %s" % exc)
            return {'CANCELLED'}
        _undo("discard edits")
        self.report({'INFO'}, "Discarded pending edits")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# override operators
# ---------------------------------------------------------------------------


class _OverrideOperator:
    @classmethod
    def poll(cls, context):
        active = _active_props(context)
        return active is not None and len(active[1].overrides) > 0

    def _current_override(self, context):
        active = _active_props(context)
        if active is None:
            return None
        item = active[1]
        if not len(item.overrides):
            return None
        index = min(max(item.override_index, 0), len(item.overrides) - 1)
        return item.overrides[index]


class MP_OT_override_remove(_OverrideOperator, bpy.types.Operator):
    bl_idname = "mp.override_remove"
    bl_label = "Remove Override"
    bl_description = "Delete this override and restore its Setup value"

    def execute(self, context):
        override = self._current_override(context)
        if override is None:
            self.report({'WARNING'}, "No override selected")
            return {'CANCELLED'}
        try:
            engine.override_remove(context.scene, override)
        except Exception as exc:
            self.report({'ERROR'}, "Could not remove override: %s" % exc)
            return {'CANCELLED'}
        _undo("remove override")
        return {'FINISHED'}


class MP_OT_override_restore(_OverrideOperator, bpy.types.Operator):
    bl_idname = "mp.override_restore"
    bl_label = "Restore to Setup"
    bl_description = "Reset this override back to its Setup value"

    def execute(self, context):
        override = self._current_override(context)
        if override is None:
            self.report({'WARNING'}, "No override selected")
            return {'CANCELLED'}
        try:
            engine.override_restore(context.scene, override)
        except Exception as exc:
            self.report({'ERROR'}, "Could not restore override: %s" % exc)
            return {'CANCELLED'}
        _undo("restore override")
        return {'FINISHED'}


class MP_OT_override_push_setup(_OverrideOperator, bpy.types.Operator):
    bl_idname = "mp.override_push_setup"
    bl_label = "Push to Setup"
    bl_description = "Make this override's pass value the new Setup value"

    def execute(self, context):
        override = self._current_override(context)
        if override is None:
            self.report({'WARNING'}, "No override selected")
            return {'CANCELLED'}
        try:
            engine.override_push_setup(context.scene, override)
        except Exception as exc:
            self.report({'ERROR'}, "Could not push override to Setup: %s" % exc)
            return {'CANCELLED'}
        _undo("push override to setup")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# render operator (single still; batch lives in render.py)
# ---------------------------------------------------------------------------


class MP_OT_render_active(bpy.types.Operator):
    bl_idname = "mp.render_active"
    bl_label = "Render Active Pass"
    bl_description = "Render a single still of the active pass"

    @classmethod
    def poll(cls, context):
        return _active_props(context) is not None

    def execute(self, context):
        scene = context.scene
        active = _active_props(context)
        if active is None:
            self.report({'WARNING'}, "No active pass")
            return {'CANCELLED'}
        group, item = active
        try:
            render.sync_output_slots(scene)
            render.configure_paths(scene, group, item)
        except Exception as exc:
            self.report({'WARNING'}, "Output paths not configured: %s" % exc)
        try:
            bpy.ops.render.render(write_still=True)
        except Exception as exc:
            self.report({'ERROR'}, "Render failed: %s" % exc)
            return {'CANCELLED'}
        self.report({'INFO'}, "Rendered pass '%s'" % item.name)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# panel
# ---------------------------------------------------------------------------


class MP_PT_passes(bpy.types.Panel):
    bl_idname = "MP_PT_passes"
    bl_label = "MODO Passes"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = "render"
    bl_order = -10

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        scene = context.scene
        props = scene.mp_passes
        _sync_group_enum(scene)

        layout = self.layout
        layout.use_property_split = False

        row = layout.row(align=True)
        group = _selected_group(scene)
        selector = getattr(scene, "mp_group_select", None)
        if selector is not None:
            row.prop(selector, "group_id", text="")
        else:
            row.label(text="No pass group", icon='INFO')
        row.separator()
        rename = row.row(align=True)
        rename.enabled = group is not None
        rename.operator("mp.group_rename", text="", icon='GREASEPENCIL')
        row.operator("mp.group_add", text="", icon='ADD')
        row.operator("mp.group_remove", text="", icon='REMOVE')

        active = _active_props(context)
        active_item = active[1] if active is not None else None

        box = layout.box()
        header = box.row(align=True)
        header.label(
            text="Passes (%d)" % (len(group.passes) if group is not None else 0),
            icon='RENDERLAYERS',
        )

        if group is not None and len(group.passes):
            box.template_list(
                "MP_UL_passes", _PASSES_LIST_ID,
                group, "passes",
                group, "pass_index",
                rows=4,
            )
        elif group is not None:
            box.label(text="No passes yet", icon='INFO')
        else:
            box.label(text="No pass group", icon='INFO')

        row = box.row(align=True)
        row.operator("mp.pass_add", text="New Pass", **_icon_kwargs('ADD'))
        sub = row.row(align=True)
        sub.enabled = group is not None and len(group.passes) > 0
        sub.operator("mp.pass_remove", text="Remove", icon='REMOVE')
        sub.operator("mp.pass_duplicate", text="Duplicate", icon='DUPLICATE')
        sub.operator("mp.pass_rename", text="Rename", icon='GREASEPENCIL')

        row = box.row(align=True)
        row.prop(props, "auto_add", text="Auto Add", toggle=True)
        sub = row.row(align=True)
        sub.enabled = bool(props.active_pass_name)
        sub.operator("mp.pass_activate", text="Exit to Setup", icon='LOOP_BACK').name = ""
        sub.operator("mp.pass_release", text="Release", icon='UNPINNED')

        split = box.split(factor=0.3)
        split.label(text="Active Passes")
        stack = engine.stack_pairs(scene)
        if stack:
            col = split.column(align=True)
            for group_name, pass_name in stack:
                pass_item = properties.get_pass(properties.get_group(scene, group_name), pass_name)
                focused = (group_name == props.active_group_name
                           and pass_name == props.active_pass_name)
                text = "%s: %s" % (group_name, pass_item.name if pass_item else pass_name)
                code = properties.pass_code(pass_item)
                if pass_item is not None and code and code != pass_item.name:
                    text = "%s: %s (%s)" % (group_name, pass_item.name, code)
                col.label(text=text, icon='RADIOBUT_ON' if focused else 'PINNED')
        else:
            split.label(text="Setup", icon='INFO')

        row = box.row(align=True)
        sub = row.row(align=True)
        sub.enabled = active_item is not None
        sub.operator("mp.apply", text="Apply", icon='CHECKMARK')
        sub.operator("mp.discard", text="Discard", icon='BACK')

        box = layout.box()
        header = box.row(align=True)
        header.label(text="Overrides", icon='PROPERTIES')
        if active_item is not None:
            header.label(text="%d" % len(active_item.overrides))
            if len(active_item.overrides):
                box.template_list(
                    "MP_UL_overrides", _OVERRIDES_LIST_ID,
                    active_item, "overrides",
                    active_item, "override_index",
                    rows=4,
                )
            else:
                box.label(text="No overrides recorded", icon='INFO')
            row = box.row(align=True)
            sub = row.row(align=True)
            sub.enabled = len(active_item.overrides) > 0
            sub.operator("mp.override_remove", text="Remove", icon='X')
            sub.operator("mp.override_restore", text="Restore", icon='BACK')
            sub.operator("mp.override_push_setup", text="Push to Setup", icon='IMPORT')
        else:
            box.label(text="Activate a pass to edit overrides", icon='INFO')

        box = layout.box()
        box.label(text="Output", icon='FILE_FOLDER')
        col = box.column(align=True)
        split = col.split(factor=0.3)
        split.label(text="Folder")
        split.prop(props, "output_dir", text="")
        split = col.split(factor=0.3)
        split.label(text="File Pattern")
        split.prop(props, "output_pattern", text="")

        if len(props.groups):
            box = layout.box()
            box.label(text="Combine Groups", icon='GROUP')
            col = box.column(align=True)
            for entry in props.groups:
                enabled = sum(1 for item in entry.passes if item.render_enabled)
                col.prop(
                    entry, "mix_enabled", toggle=True,
                    text="%s (%d/%d)" % (entry.name or "(unnamed)", enabled, len(entry.passes)),
                )
            mix_total = properties.mix_count(scene)
            row = box.row(align=True)
            row.enabled = mix_total > 0
            row.operator("mp.render_mix", text="Render Mix (%d)" % mix_total, icon='RENDER_STILL')

        row = layout.row(align=True)
        sub = row.row(align=True)
        sub.enabled = active_item is not None
        sub.operator("mp.render_active", text="Render Active Pass", icon='RENDER_STILL')
        op = row.operator("mp.render_passes", text="Render Passes", **_icon_kwargs('RENDER_ANIMATION'))
        op.group_name = props.active_group_name or (group.name if group is not None else "")


classes = (
    MPGroupSelect,
    MP_UL_passes,
    MP_UL_overrides,
    MP_OT_group_add,
    MP_OT_group_remove,
    MP_OT_group_rename,
    MP_OT_pass_add,
    MP_OT_pass_remove,
    MP_OT_pass_duplicate,
    MP_OT_pass_rename,
    MP_OT_pass_activate,
    MP_OT_pass_release,
    MP_OT_apply,
    MP_OT_discard,
    MP_OT_override_remove,
    MP_OT_override_restore,
    MP_OT_override_push_setup,
    MP_OT_render_active,
    MP_PT_passes,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.mp_group_select = bpy.props.PointerProperty(type=MPGroupSelect)


def unregister():
    global _preview
    if _preview is not None:
        try:
            bpy.utils.previews.remove(_preview)
        except Exception:
            pass
        _preview = None
    if hasattr(bpy.types.Scene, "mp_group_select"):
        del bpy.types.Scene.mp_group_select
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
