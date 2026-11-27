"""Data model for Modo Passes: PropertyGroups + lookup helpers."""
import itertools

import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)
from bpy.types import PropertyGroup


class MPOverride(PropertyGroup):
    target: PointerProperty(type=bpy.types.ID)
    path: StringProperty()          # RNA path relative to target
    value_json: StringProperty()    # pass value (engine.serialize_value format)
    setup_json: StringProperty()    # Setup (base) value, same format
    # real pointers keep ID-valued overrides alive across save/load (JSON alone
    # has no user count) and act as rename-proof fallbacks
    value_id: PointerProperty(type=bpy.types.ID)
    setup_id: PointerProperty(type=bpy.types.ID)


class MPPass(PropertyGroup):
    name: StringProperty()          # commercial name ("Wide Shot")
    code: StringProperty()          # production code ("40"); used for file naming
    render_enabled: BoolProperty(default=True)
    overrides: CollectionProperty(type=MPOverride)
    override_index: IntProperty()


class MPPassGroup(PropertyGroup):
    name: StringProperty()
    passes: CollectionProperty(type=MPPass)
    pass_index: IntProperty()
    mix_enabled: BoolProperty(default=False, name="Combine")


class MPSceneProps(PropertyGroup):
    groups: CollectionProperty(type=MPPassGroup)
    group_index: IntProperty()
    active_group_name: StringProperty()   # "" = none
    active_pass_name: StringProperty()    # "" = Setup (no pass)
    # ordered [(group, pass)] applied together; the last pair is the focused
    # pass (the one receiving edits). Persisted like the active names above.
    stack_json: StringProperty()
    auto_add: BoolProperty(
        name="Auto Add",
        default=True,
        description="Capture new edits as overrides of the active pass when applying",
    )
    output_dir: StringProperty(
        name="Output Folder",
        subtype='DIR_PATH',
        default="//renders/",
        description="Folder for still and batch renders",
    )
    output_pattern: StringProperty(
        name="File Name Pattern",
        default="{pass}_{output}_{frame:04d}",
        description="File name template: {pass}, {group}, {output}, {scene}, "
                    "{camera}, {frame:04d} or MODO-style <pass>, <FFFF>",
    )
    snapshot_json: StringProperty(options={'SKIP_SAVE'})  # internal: Edit-layer baseline
    pending_json: StringProperty(options={'SKIP_SAVE'})   # internal: touched ID keys
    combo_json: StringProperty(options={'SKIP_SAVE'})     # internal: active combo pairs


def get_group(scene, name):
    props = getattr(scene, "mp_passes", None)
    if props is None or not name:
        return None
    for group in props.groups:
        if group.name == name:
            return group
    return None


def get_pass(group, name):
    if group is None or not name:
        return None
    for pass_item in group.passes:
        if pass_item.name == name:
            return pass_item
    return None


def pass_code(pass_item):
    """Production code of a pass, falling back to its name."""
    if pass_item is None:
        return ""
    return getattr(pass_item, "code", "") or pass_item.name


def active_pass(scene):
    """Resolve active names -> (group, pass) or None (Setup)."""
    props = getattr(scene, "mp_passes", None)
    if props is None or not props.active_pass_name:
        return None
    group = get_group(scene, props.active_group_name)
    pass_item = get_pass(group, props.active_pass_name)
    if pass_item is None:
        return None
    return group, pass_item


def mix_groups(scene):
    """Groups marked for combine, in collection order."""
    props = getattr(scene, "mp_passes", None)
    if props is None:
        return []
    return [group for group in props.groups if group.mix_enabled]


def mix_combos(scene):
    """Cartesian product of the enabled passes of every combined group.
    Combo = tuple of (group_name, pass_name) pairs, one per combined group.
    Empty list if no combined groups or any combined group has zero enabled passes."""
    groups = mix_groups(scene)
    if not groups:
        return []
    per_group = []
    for group in groups:
        names = [p.name for p in group.passes if p.render_enabled]
        if not names:
            return []
        per_group.append([(group.name, name) for name in names])
    return list(itertools.product(*per_group))


def mix_count(scene):
    return len(mix_combos(scene))


classes = (
    MPOverride,
    MPPass,
    MPPassGroup,
    MPSceneProps,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.mp_passes = PointerProperty(type=MPSceneProps)


def unregister():
    if hasattr(bpy.types.Scene, "mp_passes"):
        del bpy.types.Scene.mp_passes
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
