bl_info = {
    "name": "Boolean Bulk Toggle",
    "author": "Michele Faccoli",
    "version": (1, 1, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Sidebar (N) > Booleans",
    "description": "Toggle every Boolean modifier on the selected objects at once",
    "category": "Object",
}

import os

import bpy
import bpy.utils.previews  # Blender 5.x: not exposed on bpy.utils until imported

PANEL_CATEGORY = "Booleans"
STORE = "bbt_prev"  # object custom property: {modifier_name: [viewport, render]}

_preview = None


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


def _store_get(ob):
    d = ob.get(STORE)
    if d is None:
        return {}
    try:
        return d.to_dict()
    except AttributeError:
        return dict(d)


def iter_boolean_groups(context):
    scn = context.scene
    objs = context.selected_objects if scn.bbt_scope == 'SELECTED' else scn.objects
    for ob in objs:
        mods = getattr(ob, "modifiers", None)
        if not mods:
            continue
        b = [m for m in mods if m.type == 'BOOLEAN']
        if b:
            yield ob, b


def count_state(context):
    on = total = 0
    for _ob, mods in iter_boolean_groups(context):
        for md in mods:
            total += 1
            if md.show_viewport:
                on += 1
    return on, total


class OBJECT_OT_boolean_bulk_toggle(bpy.types.Operator):
    bl_idname = "object.boolean_bulk_toggle"
    bl_label = "Boolean Bulk Toggle"
    bl_description = "Disable or re-enable all Boolean modifiers at once"
    bl_options = {'REGISTER', 'UNDO'}

    action: bpy.props.EnumProperty(
        name="Action",
        items=[
            ('TOGGLE', "Toggle", "Disable all Booleans, or restore them if none is active"),
            ('DISABLE', "Disable All", "Disable all Boolean modifiers"),
            ('ENABLE', "Enable All", "Restore the previous state of the Boolean modifiers"),
        ],
        default='TOGGLE',
        options={'SKIP_SAVE'},
    )

    def execute(self, context):
        scn = context.scene
        affect_render = scn.bbt_affect_render
        force = scn.bbt_force_enable

        groups = list(iter_boolean_groups(context))
        total = sum(len(m) for _o, m in groups)
        if not total:
            self.report({'WARNING'}, "No Boolean modifiers found in the current scope")
            return {'CANCELLED'}

        action = self.action
        if action == 'TOGGLE':
            any_on = any(md.show_viewport for _o, mods in groups for md in mods)
            action = 'DISABLE' if any_on else 'ENABLE'

        changed = 0
        for ob, mods in groups:
            snap = _store_get(ob)

            if action == 'DISABLE':
                for md in mods:
                    # never overwrite a good snapshot with an already-disabled state
                    if not (md.name in snap and not md.show_viewport and not md.show_render):
                        snap[md.name] = [int(md.show_viewport), int(md.show_render)]
                    before = (md.show_viewport, md.show_render)
                    md.show_viewport = False
                    if affect_render:
                        md.show_render = False
                    if before != (md.show_viewport, md.show_render):
                        changed += 1
                ob[STORE] = snap
            else:
                for md in mods:
                    prev = snap.get(md.name)
                    if prev is None and not force:
                        continue  # never touched by the addon: leave it alone
                    vp, rd = (bool(prev[0]), bool(prev[1])) if prev is not None else (True, True)
                    before = (md.show_viewport, md.show_render)
                    md.show_viewport = vp
                    if affect_render:
                        md.show_render = rd
                    if before != (md.show_viewport, md.show_render):
                        changed += 1

        verb = "disabled" if action == 'DISABLE' else "enabled"
        self.report({'INFO'}, "Booleans %s: %d (of %d found)" % (verb, changed, total))
        return {'FINISHED'}


class VIEW3D_PT_boolean_bulk_toggle(bpy.types.Panel):
    bl_label = "Boolean Bulk Toggle"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = PANEL_CATEGORY

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        layout = self.layout
        scn = context.scene
        on, total = count_state(context)

        box = layout.box()
        box.label(text="Scope")
        col = box.column(align=True)
        col.prop(scn, "bbt_scope", expand=True)

        col = layout.column(align=True)
        col.prop(scn, "bbt_affect_render")
        col.prop(scn, "bbt_force_enable")

        row = layout.row()
        row.alignment = 'CENTER'
        row.label(text="Active: %d / %d" % (on, total), icon='MOD_BOOLEAN')

        col = layout.column(align=True)
        col.enabled = total > 0

        row = col.row(align=True)
        row.scale_y = 1.6
        op = row.operator(
            OBJECT_OT_boolean_bulk_toggle.bl_idname,
            text="Disable All" if on else "Enable All",
            icon_value=_icon(),
            depress=(total > 0 and on == 0),
        )
        op.action = 'TOGGLE'

        row = col.row(align=True)
        row.operator(
            OBJECT_OT_boolean_bulk_toggle.bl_idname,
            text="Disable",
            icon='HIDE_ON',
        ).action = 'DISABLE'
        row.operator(
            OBJECT_OT_boolean_bulk_toggle.bl_idname,
            text="Enable",
            icon='HIDE_OFF',
        ).action = 'ENABLE'


addon_keymaps = []

classes = (
    OBJECT_OT_boolean_bulk_toggle,
    VIEW3D_PT_boolean_bulk_toggle,
)


def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    bpy.types.Scene.bbt_scope = bpy.props.EnumProperty(
        name="Scope",
        items=[
            ('SELECTED', "Selected", "Only the selected objects"),
            ('SCENE', "Whole Scene", "Every object in the scene"),
        ],
        default='SELECTED',
    )
    bpy.types.Scene.bbt_affect_render = bpy.props.BoolProperty(
        name="Also Affect Render",
        description="Switch render visibility together with the viewport",
        default=False,
    )
    bpy.types.Scene.bbt_force_enable = bpy.props.BoolProperty(
        name="Include Untouched Booleans",
        description="Re-enable every Boolean, not only the ones disabled by this addon",
        default=False,
    )

    for cls in classes:
        bpy.utils.register_class(cls)

    _icon()  # load the preview collection up front

    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        km = kc.keymaps.new(name="Object Mode", space_type='EMPTY', region_type='WINDOW')
        kmi = km.keymap_items.new(
            OBJECT_OT_boolean_bulk_toggle.bl_idname, 'B', 'PRESS', ctrl=True, shift=True
        )
        kmi.properties.action = 'TOGGLE'
        addon_keymaps.append((km, kmi))


def unregister():
    for km, kmi in addon_keymaps:
        km.keymap_items.remove(kmi)
    addon_keymaps.clear()

    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)

    del bpy.types.Scene.bbt_scope
    del bpy.types.Scene.bbt_affect_render
    del bpy.types.Scene.bbt_force_enable

    global _preview
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None
