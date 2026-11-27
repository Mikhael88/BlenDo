bl_info = {
    "name": "Pie Rename Children",
    "author": "Michele Faccoli",
    "version": (2, 0, 0),
    "blender": (5, 0, 0),
    "location": "3D Viewport > mouse forward button (BUTTON5MOUSE)",
    "description": "Pie menu that renames children after their parent's hierarchy (NxNxN size patterns), with a confirmation popup",
    "category": "3D View",
}

import os
import re

import bpy
import bpy.utils.previews
from bpy.props import IntProperty, StringProperty
from bpy.types import Menu, Operator

ID_PATTERN = r"\d+x\d+x\d+"
IGNORE_COLLECTIONS = ["modelli-finiti"]
STRIP_SUFFIX = True

MEAS = re.compile(ID_PATTERN)
SUFF = re.compile(r"^(.*?)\.\d+$")

_preview = None


def _icon():
    global _preview
    if _preview is None:
        path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
        if not os.path.isfile(path):
            return 0
        _preview = bpy.utils.previews.new()
        _preview.load("main", path, 'IMAGE')
    return _preview["main"].icon_id


def fullmatch_id(piece):
    return re.match(r"^(?:" + ID_PATTERN + r")$", piece) is not None


def depth(obj):
    d = 0
    p = obj.parent
    while p:
        d += 1
        p = p.parent
    return d


def collect_ignored():
    ignored = set()
    for coll_name in IGNORE_COLLECTIONS:
        if coll_name in bpy.data.collections:
            stack = [bpy.data.collections[coll_name]]
            while stack:
                c = stack.pop()
                for o in c.objects:
                    ignored.add(o.name)
                stack.extend(c.children)
    return ignored


def identity_pieces(pname):
    parts = pname.split("-")
    run = []
    for p in parts:
        if fullmatch_id(p):
            run.append(p)
        else:
            break
    return run if run else parts


def child_role(base_name, pname):
    parts = base_name.split("-")
    run = 0
    for p in parts:
        if fullmatch_id(p):
            run += 1
        else:
            break
    if run:
        return parts[run:]
    p_parts = pname.split("-")
    lcp = 0
    for a, b in zip(parts, p_parts):
        if a == b:
            lcp += 1
        else:
            break
    return parts[lcp:]


def target_name(obj, rename_map):
    base = obj.name
    if STRIP_SUFFIX:
        m = SUFF.match(base)
        if m:
            base = m.group(1)
    pname = rename_map.get(obj.parent.name, obj.parent.name)
    ident = identity_pieces(pname)
    role = child_role(base, pname)
    return "-".join(ident + role)


def collect_targets(roots):
    """Selected objects + all descendants (recursive), ignored collections excluded."""
    ignored = collect_ignored()
    targets = set()

    def walk(o):
        if o.name in ignored:
            return
        targets.add(o)
        for c in o.children:
            walk(c)

    for r in roots:
        if r.name not in ignored:
            walk(r)
    return targets


def build_plan(roots):
    """Rename plan for the given objects (selected + descendants).
    Returns (plan, conflicts, examined, ignored_count)."""
    targets = collect_targets(roots)
    objs = sorted(
        [o for o in targets if o.parent is not None],
        key=depth,
    )
    rename_map = {}
    plan = []
    for obj in objs:
        new = target_name(obj, rename_map)
        if new != obj.name:
            rename_map[obj.name] = new
            plan.append((obj.name, new, obj.parent.name))

    # conflicts: a new name must not collide with objects that are NOT renamed
    # (including objects outside the selection and inside ignored collections)
    renamed = set(rename_map.values())
    static = set()
    for o in bpy.data.objects:
        if o.name not in rename_map:
            static.add(o.name)
    conflicts = sorted(t for t in renamed if t in static)
    ignored_count = len(collect_ignored())
    return plan, conflicts, len(objs), ignored_count


def apply_plan(roots):
    """Apply top-down on the given objects. Returns (applied, conflicts)."""
    plan, conflicts, _, _ = build_plan(roots)
    if conflicts:
        return None, conflicts
    targets = collect_targets(roots)
    objs = sorted(
        [o for o in targets if o.parent is not None],
        key=depth,
    )
    applied = []
    for obj in objs:
        base = obj.name
        if STRIP_SUFFIX:
            m = SUFF.match(base)
            if m:
                base = m.group(1)
        pname = obj.parent.name
        ident = identity_pieces(pname)
        role = child_role(base, pname)
        new = "-".join(ident + role)
        if new != obj.name:
            old = obj.name
            obj.name = new
            status = "OK" if obj.name == new else "AUTO-SUFFIX -> {}".format(obj.name)
            applied.append("{} -> {} [{}]".format(old, new, status))
    return applied, []


# ---------------------------------------------------------------------------
# Main operator: renames ONLY the descendants of the selected objects
# ---------------------------------------------------------------------------

class RENAME_OT_children(Operator):
    bl_idname = "object.rename_children_hierarchy"
    bl_label = "Rename Children (from Selection)"
    bl_description = "Rename the children of the selected objects after their parent's hierarchy (with confirmation popup)"
    bl_options = {"REGISTER", "UNDO"}

    plan_text: StringProperty(default="")
    count: IntProperty(default=0)

    def invoke(self, context, event):
        roots = context.selected_objects
        if not roots:
            self.report({"ERROR"}, "Select the objects to rename first (sets or children)")
            return {"CANCELLED"}
        plan, conflicts, examined, ignored = build_plan(roots)
        if conflicts:
            self.report({"ERROR"}, "Conflicts with static names: {}".format(", ".join(conflicts)))
            return {"CANCELLED"}
        if not plan:
            self.report({"INFO"}, "Nothing to rename in the selection ({} examined)".format(examined))
            return {"CANCELLED"}
        self.count = len(plan)
        lines = ["{}  ->  {}".format(old, new) for old, new, _ in plan]
        if len(lines) > 24:
            lines = lines[:24] + ["... and {} more renames".format(len(plan) - 24)]
        self.plan_text = "\n".join(lines)
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        layout = self.layout
        col = layout.column(align=True)
        for line in self.plan_text.split("\n"):
            col.label(text=line)

    def execute(self, context):
        roots = context.selected_objects
        if not roots:
            self.report({"ERROR"}, "Empty selection")
            return {"CANCELLED"}
        applied, conflicts = apply_plan(roots)
        if conflicts:
            self.report({"ERROR"}, "Conflicts with static names: {}".format(", ".join(conflicts)))
            return {"CANCELLED"}
        if not applied:
            self.report({"INFO"}, "Nothing to rename")
            return {"CANCELLED"}
        self.report({"INFO"}, "Renamed {} objects".format(len(applied)))
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# Pie menu (rename + undo)
# ---------------------------------------------------------------------------

class VIEW3D_MT_PIE_RENAME(Menu):
    bl_idname = "VIEW3D_MT_PIE_RENAME"
    bl_label = "Pie Rename Children"

    def draw(self, context):
        layout = self.layout
        pie = layout.menu_pie()

        # NORTH: the rename (starts from the selected objects)
        pie.operator("object.rename_children_hierarchy",
                     text="Rename Children", icon_value=_icon())
        # SOUTH: undo
        pie.operator("ed.undo", text="Undo", icon="LOOP_BACK")
        # EAST: deselect all
        pie.operator("object.select_all", text="Deselect All", icon="X").action = "DESELECT"
        # WEST: frame the selection
        pie.operator("view3d.view_selected", text="Frame Selected", icon="VIEWZOOM")
        # diagonals: hints
        pie.label(text="Select the sets")
        pie.label(text="to rename")
        pie.label(text="Pie Rename")
        pie.label(text="Mouse forward button")


# ---------------------------------------------------------------------------
# Registration + keymap (BUTTON5MOUSE = mouse forward button)
# ---------------------------------------------------------------------------

classes = (
    RENAME_OT_children,
    VIEW3D_MT_PIE_RENAME,
)

addon_keymaps = []


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    try:
        _icon()
    except Exception:
        pass

    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        km = kc.keymaps.new(name="3D View", space_type="VIEW_3D")
        kmi = km.keymap_items.new("wm.call_menu_pie", type="BUTTON5MOUSE", value="PRESS")
        kmi.properties.name = "VIEW3D_MT_PIE_RENAME"
        addon_keymaps.append((km, kmi))


def unregister():
    global _preview
    for km, kmi in addon_keymaps:
        km.keymap_items.remove(kmi)
    addon_keymaps.clear()
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None


if __name__ == "__main__":
    register()
