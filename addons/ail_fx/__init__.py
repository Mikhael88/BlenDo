bl_info = {
    "name": "AIL FX",
    "author": "Michele Faccoli",
    "version": (0, 5, 0),
    "blender": (5, 0, 0),
    "location": "3D Viewport > N > AIL FX",
    "description": "Fast neon edge glow for architectural scenes, driven by Geometry Nodes.",
    "category": "Object",
}

import os

import bpy
import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed

GROUP_FX = "AIL_FX"
MOD_FX = "AIL_FX"

PRESETS = [
    ("Cyan", "🩵 Cyan", (0.0, 0.9, 1.0, 1.0), "MAT_AIL_Neon_0_Cyan"),
    ("Blue", "💙 Blue", (0.05, 0.25, 1.0, 1.0), "MAT_AIL_Neon_1_Blue"),
    ("Violet", "💜 Violet", (0.6, 0.05, 1.0, 1.0), "MAT_AIL_Neon_2_Violet"),
    ("Magenta", "💖 Magenta", (1.0, 0.05, 0.6, 1.0), "MAT_AIL_Neon_3_Magenta"),
    ("Coral", "🧡 Coral", (1.0, 0.35, 0.05, 1.0), "MAT_AIL_Neon_4_Coral"),
    ("Amber", "💛 Amber", (1.0, 0.75, 0.05, 1.0), "MAT_AIL_Neon_5_Amber"),
    ("Green", "💚 Green", (0.1, 1.0, 0.3, 1.0), "MAT_AIL_Neon_Green"),
    ("White", "🤍 White", (1.0, 0.98, 0.92, 1.0), "MAT_AIL_Neon_White"),
]


def _icon_set():
    """Icons available in this Blender build, to avoid crashes inside draw()."""
    try:
        params = bpy.types.UILayout.bl_rna.functions["operator"].parameters
        return {i.identifier for i in params["icon"].enum_items}
    except Exception:
        return set()


_ICONS = _icon_set()

_preview = None


def ic(name, fallback="NONE"):
    return name if name in _ICONS else fallback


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
    except Exception:
        return 0


def _icon_kw(fallback='NONE'):
    """Button icon kwargs: custom icon when loaded, builtin fallback otherwise."""
    icon_id = _icon()
    if icon_id:
        return {"icon_value": icon_id}
    return {"icon": ic(fallback)}


# =====================================================================
#  Geometry Nodes builder (edge glow only, no panel)
# =====================================================================

def _sock(tree, name, in_out, stype, default=None, mn=None, mx=None, hide_in_modifier=False):
    s = tree.interface.new_socket(name, in_out=in_out, socket_type=stype)
    if default is not None and hasattr(s, "default_value"):
        s.default_value = default
    if mn is not None and hasattr(s, "min_value"):
        s.min_value = mn
    if mx is not None and hasattr(s, "max_value"):
        s.max_value = mx
    if hide_in_modifier and hasattr(s, "hide_in_modifier"):
        s.hide_in_modifier = True
    return s


def build_fx():
    """Builds the AIL_FX node group: a clean, very fast edge glow."""
    old = bpy.data.node_groups.get(GROUP_FX)
    if old:
        bpy.data.node_groups.remove(old)
    ng = bpy.data.node_groups.new(GROUP_FX, 'GeometryNodeTree')

    ng.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    _sock(ng, "EG Abilita", 'INPUT', 'NodeSocketBool', True)
    _sock(ng, "EG Larghezza", 'INPUT', 'NodeSocketFloat', 0.12, 0.002, 2.0)
    _sock(ng, "EG Lati", 'INPUT', 'NodeSocketInt', 6, 3, 32)
    _sock(ng, "EG Soglia", 'INPUT', 'NodeSocketFloat', 30.0, 0.0, 179.0)
    _sock(ng, "EG Tappi", 'INPUT', 'NodeSocketBool', True)
    # hide_in_modifier=True keeps the socket from showing the popup with 4300 materials in the native Modifiers panel
    _sock(ng, "EG Materiale", 'INPUT', 'NodeSocketMaterial', hide_in_modifier=True)
    ng.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')

    g = ng.nodes.new("NodeGroupInput"); g.location = (-1200, 0)
    o = ng.nodes.new("NodeGroupOutput"); o.location = (600, 0)

    # ---------------- EDGE GLOW BRANCH ----------------
    ang = ng.nodes.new("GeometryNodeInputMeshEdgeAngle"); ang.location = (-1200, -300)
    # the threshold is in degrees: multiply by pi/180
    torad = ng.nodes.new("ShaderNodeMath"); torad.operation = 'MULTIPLY'; torad.location = (-1200, -450)
    torad.inputs[1].default_value = 0.017453292519943295
    ng.links.new(g.outputs["EG Soglia"], torad.inputs[0])

    cmp = ng.nodes.new("ShaderNodeMath"); cmp.operation = 'LESS_THAN'; cmp.location = (-1000, -300)
    ng.links.new(ang.outputs["Unsigned Angle"], cmp.inputs[0])
    ng.links.new(torad.outputs[0], cmp.inputs[1])

    dele = ng.nodes.new("GeometryNodeDeleteGeometry"); dele.location = (-800, -100)
    dele.domain = 'EDGE'
    ng.links.new(g.outputs["Geometry"], dele.inputs["Geometry"])
    ng.links.new(cmp.outputs[0], dele.inputs["Selection"])

    m2c = ng.nodes.new("GeometryNodeMeshToCurve"); m2c.location = (-600, -100)
    ng.links.new(dele.outputs["Geometry"], m2c.inputs["Mesh"])

    circ = ng.nodes.new("GeometryNodeCurvePrimitiveCircle"); circ.location = (-600, -350)
    ng.links.new(g.outputs["EG Lati"], circ.inputs["Resolution"])
    ng.links.new(g.outputs["EG Larghezza"], circ.inputs["Radius"])

    c2m = ng.nodes.new("GeometryNodeCurveToMesh"); c2m.location = (-400, -100)
    ng.links.new(m2c.outputs["Curve"], c2m.inputs["Curve"])
    ng.links.new(circ.outputs["Curve"], c2m.inputs["Profile Curve"])
    ng.links.new(g.outputs["EG Tappi"], c2m.inputs["Fill Caps"])

    setm_eg = ng.nodes.new("GeometryNodeSetMaterial"); setm_eg.location = (-180, -100)
    ng.links.new(c2m.outputs["Mesh"], setm_eg.inputs["Geometry"])
    ng.links.new(g.outputs["EG Materiale"], setm_eg.inputs["Material"])

    sw_eg = ng.nodes.new("GeometryNodeSwitch"); sw_eg.location = (60, -100)
    sw_eg.input_type = 'GEOMETRY'
    ng.links.new(g.outputs["EG Abilita"], sw_eg.inputs["Switch"])
    ng.links.new(setm_eg.outputs["Geometry"], sw_eg.inputs["True"])

    # Join with the original building geometry
    j = ng.nodes.new("GeometryNodeJoinGeometry"); j.location = (300, 0)
    ng.links.new(g.outputs["Geometry"], j.inputs["Geometry"])
    ng.links.new(sw_eg.outputs["Output"], j.inputs["Geometry"])
    ng.links.new(j.outputs["Geometry"], o.inputs["Geometry"])

    return ng


# =====================================================================
#  Helpers
# =====================================================================

def get_mod(ob, name=MOD_FX):
    if ob is None or not hasattr(ob, "modifiers"):
        return None
    for m in ob.modifiers:
        if m.type == 'NODES' and m.name == name:
            return m
    return None


def get_input_ident(ng, name):
    if ng is None or not hasattr(ng, "interface"):
        return None
    for s in ng.interface.items_tree:
        if getattr(s, "in_out", "") == 'INPUT' and s.name == name:
            return s.identifier
    return None


def get_input(mod, name):
    if mod is None or mod.node_group is None:
        return None
    ident = get_input_ident(mod.node_group, name)
    if ident is None:
        return None
    inp = getattr(mod.properties.inputs, ident, None)
    return getattr(inp, "value", None) if inp else None


def set_input(mod, name, value):
    if mod is None or mod.node_group is None:
        return
    ident = get_input_ident(mod.node_group, name)
    if ident is None:
        return
    inp = getattr(mod.properties.inputs, ident, None)
    if inp is not None:
        inp.value = value


def get_input_prop(mod, name):
    """Returns the input socket wrapper for layout.prop(prop, 'value')."""
    if mod is None or mod.node_group is None:
        return None
    ident = get_input_ident(mod.node_group, name)
    if ident is None:
        return None
    return getattr(mod.properties.inputs, ident, None)


def _schema_ok(ng):
    if ng is None or not hasattr(ng, "interface"):
        return False
    names = {getattr(s, "name", "") for s in ng.interface.items_tree}
    # A leftover socket from the old Lantern branch (LN) means the group needs a rebuild
    if any(n.startswith("LN") for n in names):
        return False
    return {"EG Lati", "EG Soglia", "EG Larghezza", "EG Materiale", "EG Abilita", "EG Tappi"} <= names


def relink_all():
    ng = bpy.data.node_groups.get(GROUP_FX)
    if ng is None:
        return
    for o in bpy.data.objects:
        for m in getattr(o, "modifiers", []):
            if m.type == 'NODES' and m.name == MOD_FX:
                if m.node_group is None or not _schema_ok(m.node_group):
                    m.node_group = ng


def ensure_mod(ob):
    m = get_mod(ob)
    if m is None:
        m = ob.modifiers.new(MOD_FX, 'NODES')
    ng = bpy.data.node_groups.get(GROUP_FX)
    if not _schema_ok(ng):
        ng = build_fx()
    m.node_group = ng
    relink_all()
    return m


# =====================================================================
#  Optimized neon material handling (avoids scanning 4000+ materials)
# =====================================================================

def get_neon_material_names():
    """Filters only neon/emission materials in the file to avoid freezes."""
    keywords = ("NEON", "EMIT", "GLOW")
    exclude = ("FACADE", "GROUND", "PARK", "ROOF", "TERRAIN", "ROAD")
    out = []
    for m in bpy.data.materials:
        n = m.name.upper()
        if (any(k in n for k in keywords) or n.startswith("AIL_FX_") or n.startswith("AIL_NEON") or n.startswith("MAT_AIL_NEON")) and not any(e in n for e in exclude):
            out.append(m.name)
    out.sort()
    if not out:
        out = ["AIL_FX_Neon"]
    return out


def get_material_emission_sockets(mat):
    """Returns (color socket, strength socket) from the material."""
    if not mat or not getattr(mat, "node_tree", None):
        return None, None
    for n in mat.node_tree.nodes:
        if n.type == 'EMISSION':
            return n.inputs.get("Color"), n.inputs.get("Strength")
    for n in mat.node_tree.nodes:
        if n.type == 'BSDF_PRINCIPLED':
            return n.inputs.get("Emission Color"), n.inputs.get("Emission Strength")
    return None, None


def get_or_create_neon_material(name="AIL_FX_Neon", color=(0.15, 0.85, 1.0, 1.0), strength=4.0):
    mat = bpy.data.materials.get(name)
    if mat:
        return mat
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = color
    em.inputs["Strength"].default_value = strength
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    return mat


def get_default_neon():
    for name in ("MAT_AIL_Neon_0_Cyan", "MAT_AIL_Neon_Cyan", "AIL_FX_Neon"):
        mat = bpy.data.materials.get(name)
        if mat:
            return mat
    return get_or_create_neon_material("MAT_AIL_Neon_0_Cyan", (0.0, 0.9, 1.0, 1.0), 3.5)


# =====================================================================
#  Object properties for instant material selection
# =====================================================================

def _neon_items(self, context):
    names = get_neon_material_names()
    return [(n, n, "") for n in names]


def _neon_get(self):
    m = get_mod(self)
    if not m:
        return 0
    mat = get_input(m, "EG Materiale")
    if not mat:
        return 0
    names = get_neon_material_names()
    try:
        return names.index(mat.name)
    except ValueError:
        return 0


def _neon_set(self, value):
    names = get_neon_material_names()
    if 0 <= value < len(names):
        mat_name = names[value]
        mat = bpy.data.materials.get(mat_name)
        if mat:
            m = ensure_mod(self)
            set_input(m, "EG Materiale", mat)


# =====================================================================
#  Operators
# =====================================================================

class AIL_OT_apply_edge_glow(bpy.types.Operator):
    bl_idname = "ail.apply_edge_glow"
    bl_label = "Apply Edge Glow"
    bl_description = "Outline the edges of the selected objects with neon tubes"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        ob = getattr(context, "active_object", None)
        sel = getattr(context, "selected_objects", [])
        return (ob is not None and ob.type == 'MESH') or any(o.type == 'MESH' for o in sel)

    def execute(self, context):
        targets = [o for o in getattr(context, "selected_objects", []) if o.type == 'MESH']
        act = getattr(context, "active_object", None)
        if act and act.type == 'MESH' and act not in targets:
            targets.append(act)

        if not targets:
            self.report({'WARNING'}, "No mesh object selected")
            return {'CANCELLED'}

        default_mat = get_default_neon()
        count = 0
        for ob in targets:
            m = ensure_mod(ob)
            cur_mat = get_input(m, "EG Materiale")
            if cur_mat is None:
                set_input(m, "EG Materiale", default_mat)
            set_input(m, "EG Abilita", True)
            count += 1

        self.report({'INFO'}, f"Edge Glow enabled on {count} object(s)")
        return {'FINISHED'}


class AIL_OT_remove_fx(bpy.types.Operator):
    bl_idname = "ail.remove_fx"
    bl_label = "Remove Edge Glow"
    bl_description = "Remove the AIL FX modifier from the selected objects"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        ob = getattr(context, "active_object", None)
        sel = getattr(context, "selected_objects", [])
        return (ob is not None and ob.type == 'MESH') or any(o.type == 'MESH' for o in sel)

    def execute(self, context):
        targets = [o for o in getattr(context, "selected_objects", []) if o.type == 'MESH']
        act = getattr(context, "active_object", None)
        if act and act.type == 'MESH' and act not in targets:
            targets.append(act)

        count = 0
        for ob in targets:
            m = get_mod(ob)
            if m:
                ob.modifiers.remove(m)
                count += 1

        self.report({'INFO'}, f"Edge Glow removed from {count} object(s)")
        return {'FINISHED'}


class AIL_OT_set_neon_preset(bpy.types.Operator):
    bl_idname = "ail.set_neon_preset"
    bl_label = "Set Neon Color Preset"
    bl_description = "Apply this neon color preset to the active object and the other selected objects"
    bl_options = {'REGISTER', 'UNDO'}

    preset_name: bpy.props.StringProperty(name="Preset Name", default="Cyan")

    @classmethod
    def poll(cls, context):
        ob = getattr(context, "active_object", None)
        sel = getattr(context, "selected_objects", [])
        return (ob is not None and ob.type == 'MESH') or any(o.type == 'MESH' for o in sel)

    def execute(self, context):
        target_preset = next((p for p in PRESETS if p[0] == self.preset_name), None)
        if not target_preset:
            self.report({'WARNING'}, "Preset not found")
            return {'CANCELLED'}

        _, label, col, mat_name = target_preset
        mat = bpy.data.materials.get(mat_name)
        if mat is None:
            mat = get_or_create_neon_material(mat_name, color=col, strength=3.5)

        targets = [o for o in getattr(context, "selected_objects", []) if o.type == 'MESH']
        act = getattr(context, "active_object", None)
        if act and act.type == 'MESH' and act not in targets:
            targets.append(act)

        for ob in targets:
            m = ensure_mod(ob)
            set_input(m, "EG Materiale", mat)

        self.report({'INFO'}, f"Applied preset {label}")
        return {'FINISHED'}


class AIL_OT_make_neon_unique(bpy.types.Operator):
    bl_idname = "ail.make_neon_unique"
    bl_label = "Make Neon Material Unique"
    bl_description = "Create an independent copy of the neon material so you can change its color without affecting other objects"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        ob = getattr(context, "active_object", None)
        return ob is not None and ob.type == 'MESH' and get_mod(ob) is not None

    def execute(self, context):
        ob = context.active_object
        m = get_mod(ob)
        cur_mat = get_input(m, "EG Materiale")
        if cur_mat is None:
            cur_mat = get_default_neon()

        new_mat = cur_mat.copy()
        clean_ob_name = ob.name.replace(".", "_")
        new_mat.name = f"MAT_AIL_Neon_{clean_ob_name}"
        set_input(m, "EG Materiale", new_mat)

        self.report({'INFO'}, f"Created dedicated material: {new_mat.name}")
        return {'FINISHED'}


class AIL_OT_copy_to_selected(bpy.types.Operator):
    bl_idname = "ail.copy_to_selected"
    bl_label = "Copy to All Selected"
    bl_description = "Copy the neon material and all Edge Glow settings from the active object to the other selected objects"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        ob = getattr(context, "active_object", None)
        return ob is not None and ob.type == 'MESH' and get_mod(ob) is not None

    def execute(self, context):
        src_ob = context.active_object
        src_mod = get_mod(src_ob)
        mat = get_input(src_mod, "EG Materiale")
        w = get_input(src_mod, "EG Larghezza")
        lati = get_input(src_mod, "EG Lati")
        soglia = get_input(src_mod, "EG Soglia")
        tappi = get_input(src_mod, "EG Tappi")

        targets = [o for o in getattr(context, "selected_objects", []) if o != src_ob and o.type == 'MESH']
        if not targets:
            self.report({'INFO'}, "Select at least one more mesh object to copy the settings")
            return {'CANCELLED'}

        count = 0
        for ob in targets:
            m = ensure_mod(ob)
            if mat:
                set_input(m, "EG Materiale", mat)
            if w is not None:
                set_input(m, "EG Larghezza", w)
            if lati is not None:
                set_input(m, "EG Lati", lati)
            if soglia is not None:
                set_input(m, "EG Soglia", soglia)
            if tappi is not None:
                set_input(m, "EG Tappi", tappi)
            set_input(m, "EG Abilita", True)
            count += 1

        self.report({'INFO'}, f"Settings copied to {count} selected object(s)")
        return {'FINISHED'}


# =====================================================================
#  User interface (N-Panel in 3D Viewport)
# =====================================================================

class AIL_PT_panel(bpy.types.Panel):
    bl_label = "AIL FX — Edge Glow"
    bl_idname = "AIL_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "AIL FX"

    def draw_header(self, context):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, context):
        lay = self.layout
        ob = getattr(context, "active_object", None)

        if ob is None or ob.type != 'MESH':
            box = lay.box()
            box.label(text="Select a mesh object", icon=ic('OBJECT_DATA'))
            return

        m = get_mod(ob)

        # Active-state bar
        header = lay.row(align=True)
        header.label(text=f"Object: {ob.name}", icon=ic('OBJECT_DATA'))
        if m:
            header.label(text="FX Active", icon=ic('CHECKMARK'))
        else:
            header.label(text="No FX", icon=ic('DOT'))

        if m is None:
            # Large activation button
            lay.separator()
            row = lay.row()
            row.scale_y = 1.4
            row.operator("ail.apply_edge_glow", text="Apply Edge Glow", **_icon_kw('LIGHT'))
            return

        # ---------------- SECTION 1: MATERIAL & COLOR ----------------
        box_mat = lay.box()
        box_mat.label(text="Neon Material & Color (Object)", icon=ic('MATERIAL'))

        # Dropdown listing neon materials only (no freeze)
        row_enum = box_mat.row(align=True)
        row_enum.prop(ob, "ail_neon_mat", text="")
        row_enum.operator("ail.make_neon_unique", text="", icon=ic('DUPLICATE'),
                          help="Make the material unique to this object to change its color independently")

        cur_mat = get_input(m, "EG Materiale")
        if cur_mat:
            col_sock, str_sock = get_material_emission_sockets(cur_mat)
            if col_sock:
                box_mat.prop(col_sock, "default_value", text="Color")
            if str_sock:
                box_mat.prop(str_sock, "default_value", text="Intensity")
        else:
            box_mat.label(text="No material assigned", icon=ic('ERROR'))

        # Quick color palette
        box_mat.separator()
        box_mat.label(text="Color Presets", icon=ic('COLOR'))
        grid = box_mat.grid_flow(columns=4, align=True)
        for p_id, p_label, _, _ in PRESETS:
            op = grid.operator("ail.set_neon_preset", text=p_label)
            op.preset_name = p_id

        # ---------------- SECTION 2: TUBE PARAMETERS ----------------
        box_par = lay.box()
        box_par.label(text="Neon Tube Settings", icon=ic('MOD_WIREFRAME'))

        prop_w = get_input_prop(m, "EG Larghezza")
        if prop_w:
            box_par.prop(prop_w, "value", text="Width")

        prop_lati = get_input_prop(m, "EG Lati")
        if prop_lati:
            box_par.prop(prop_lati, "value", text="Tube Sides")

        prop_soglia = get_input_prop(m, "EG Soglia")
        if prop_soglia:
            box_par.prop(prop_soglia, "value", text="Angle Threshold (°)")

        prop_tappi = get_input_prop(m, "EG Tappi")
        if prop_tappi:
            box_par.prop(prop_tappi, "value", text="Fill Caps")

        # ---------------- SECTION 3: COPY & CLEANUP ----------------
        lay.separator()
        sel = getattr(context, "selected_objects", [])
        if len(sel) > 1:
            row_copy = lay.row()
            row_copy.operator("ail.copy_to_selected", text=f"Copy FX to {len(sel)-1} Selected", icon=ic('COPYDOWN'))

        lay.operator("ail.remove_fx", text="Remove Edge Glow", icon=ic('TRASH'))


classes = (
    AIL_OT_apply_edge_glow,
    AIL_OT_remove_fx,
    AIL_OT_set_neon_preset,
    AIL_OT_make_neon_unique,
    AIL_OT_copy_to_selected,
    AIL_PT_panel,
)


def register():
    for c in classes:
        try:
            bpy.utils.register_class(c)
        except ValueError:
            pass
    if hasattr(bpy.types.Object, "ail_neon_mat"):
        del bpy.types.Object.ail_neon_mat
    bpy.types.Object.ail_neon_mat = bpy.props.EnumProperty(
        name="Neon Material",
        description="Neon material applied to this object",
        items=_neon_items,
        get=_neon_get,
        set=_neon_set,
    )
    _icon()


def unregister():
    global _preview
    if _preview is not None:
        try:
            bpy.utils.previews.remove(_preview)
        except Exception:
            pass
        _preview = None
    for c in reversed(classes):
        try:
            bpy.utils.unregister_class(c)
        except Exception:
            pass
    if hasattr(bpy.types.Object, "ail_neon_mat"):
        try:
            del bpy.types.Object.ail_neon_mat
        except Exception:
            pass


if __name__ == "__main__":
    register()
