# RizomUV Bridge
bl_info = {
    "name": "RizomUV Bridge",
    "author": "Michele Faccoli",
    "version": (7, 0, 0),
    "blender": (5, 0, 0),
    "location": "View3D > Sidebar > RizomUV",
    "description": "Round-trip UVs between Blender and RizomUV (OBJ export, external unwrap, UV reimport)",
    "category": "UV",
}

import bpy
import bpy.utils.previews  # REQUIRED on Blender 5.x, not auto-exposed
import os
import subprocess
import tempfile

DIR = os.path.join(tempfile.gettempdir(), "rizomuv_bridge")
OBJ = os.path.join(DIR, "bridge.obj")

_preview = None


def _load_icon():
    global _preview
    if _preview is not None:
        return _preview
    path = os.path.join(os.path.dirname(__file__), "icons", "icon.png")
    if not os.path.isfile(path):
        return None
    try:
        pcoll = bpy.utils.previews.new()
        pcoll.load("main", path, 'IMAGE')
        _preview = pcoll
    except Exception:
        _preview = None
    return _preview


def _icon():
    pcoll = _load_icon()
    return pcoll["main"].icon_id if pcoll else 0


def _prefs(ctx=None):
    ctx = ctx or bpy.context
    addon = ctx.preferences.addons.get(__name__)
    return addon.preferences if addon else None


def _autodetect():
    """Look up the installed RizomUV executable in the Windows registry."""
    try:
        import winreg
    except ImportError:
        return None
    for i in range(9, 1, -1):
        for j in range(10, -1, -1):
            if i == 2 and j < 2:
                continue
            key = f"SOFTWARE\\Rizom Lab\\RizomUV VS RS 202{i}.{j}"
            try:
                k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key)
                try:
                    exe, _ = winreg.QueryValue(k, "rizomuv.exe")
                finally:
                    winreg.CloseKey(k)
                if os.path.isfile(exe):
                    return exe
            except OSError:
                pass
    return None


def _find(ctx=None):
    """Return the configured executable, or fall back to registry detection."""
    prefs = _prefs(ctx)
    exe = prefs.executable.strip().strip('"') if prefs else ""
    if exe and os.path.isfile(exe):
        return exe
    return _autodetect()


def _write_obj(path, objs):
    """Write OBJ identical to Blender's manual export format."""
    vo = 0
    with open(path, "w") as f:
        f.write(f"# Blender {bpy.app.version_string}\n# www.blender.org\nmtllib bridge.mtl\n")
        for ob in objs:
            m = ob.data
            mt = ob.matrix_world
            f.write(f"o {ob.name}\n")
            # Vertices
            for v in m.vertices:
                c = mt @ v.co
                f.write(f"v {c.x:.6f} {c.z:.6f} {-c.y:.6f}\n")
            # Normals (one per vert, sequential)
            for v in m.vertices:
                n = (mt.to_3x3() @ v.normal).normalized()
                f.write(f"vn {n.x:.6f} {n.z:.6f} {-n.y:.6f}\n")
            # UVs (shared: same UV pos = same vt index)
            uv = m.uv_layers.active or (m.uv_layers[0] if m.uv_layers else None)
            uvmap = {}
            uvn = 1
            luvs = []
            if uv:
                for lp in m.loops:
                    u = uv.data[lp.index].uv
                    k = (round(u.x, 6), round(u.y, 6))
                    if k not in uvmap:
                        uvmap[k] = uvn
                        f.write(f"vt {u.x:.6f} {u.y:.6f}\n")
                        uvn += 1
                    luvs.append(uvmap[k])
            else:
                f.write("vt 0 0\n")
                luvs = [1] * len(m.loops)
            f.write("usemtl Material\ns 1\n")
            li = 0
            for p in m.polygons:
                pts = []
                for li_ in p.loop_indices:
                    l = m.loops[li_]
                    pts.append(f"{vo + l.vertex_index + 1}/{luvs[li]}/{l.vertex_index + 1}")
                    li += 1
                f.write("f " + " ".join(pts) + "\n")
            vo += len(m.vertices)


def _read_obj(path):
    """Read OBJ. Returns verts, uvs, faces (all 0-based)."""
    vs, us, fs = [], [], []
    with open(path, "r") as f:
        for ln in f:
            ln = ln.strip()
            if not ln or ln[0] in "#osu":
                continue
            p = ln.split()
            if not p:
                continue
            if p[0] == "v" and len(p) >= 4:
                vs.append((float(p[1]), float(p[2]), float(p[3])))
            elif p[0] == "vt":
                us.append((float(p[1]), float(p[2])))
            elif p[0] == "f":
                face = []
                for t in p[1:]:
                    ix = t.split("/")
                    vi = int(ix[0]) - 1
                    ti = int(ix[1]) - 1 if len(ix) > 1 and ix[1] else -1
                    face.append((vi, ti))
                fs.append(face)
    return vs, us, fs


def _from_obj(co, up_y):
    """Map OBJ coordinates back to Blender space (_write_obj exports Y-up)."""
    return (co[0], -co[2], co[1]) if up_y else co


def _score(vs, fs, objs, up_y):
    """Count Blender faces whose first vertex matches an OBJ face under one axis mapping."""
    if not fs:
        return 0
    keys = {(round(c[0], 4), round(c[1], 4), round(c[2], 4))
            for c in (_from_obj(vs[rf[0][0]], up_y) for rf in fs)}
    hits = 0
    for ob in objs:
        mesh = ob.data
        mat = ob.matrix_world
        for poly in mesh.polygons[:2000]:
            co = mat @ mesh.vertices[mesh.loops[poly.loop_indices[0]].vertex_index].co
            if (round(co.x, 4), round(co.y, 4), round(co.z, 4)) in keys:
                hits += 1
    return hits


class RIZOM_AddonPreferences(bpy.types.AddonPreferences):
    bl_idname = __name__

    executable: bpy.props.StringProperty(
        name="RizomUV Executable",
        description="Full path to rizomuv.exe (RizomUV must be installed separately)",
        subtype='FILE_PATH',
        default="",
    )

    def draw(self, ctx):
        l = self.layout
        l.label(text="RizomUV is external software: point the bridge to rizomuv.exe.", icon='INFO')
        l.prop(self, "executable")
        exe = self.executable.strip().strip('"')
        if exe and not os.path.isfile(exe):
            l.label(text="No file found at this path.", icon='ERROR')
        elif not exe:
            l.label(text="Leave empty to auto-detect from the Windows registry.", icon='NONE')


class RIZOM_OT_send(bpy.types.Operator):
    bl_idname = "rizom.send"
    bl_label = "Send to RizomUV"
    bl_description = "Export the selected meshes to a temporary OBJ and open it in RizomUV"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, ctx):
        exe = _find(ctx)
        if not exe:
            self.report({'ERROR'},
                        "RizomUV executable not set. Set it in Preferences > Add-ons > RizomUV Bridge")
            return {'CANCELLED'}
        sel = [o for o in ctx.selected_objects if o.type == 'MESH']
        if not sel:
            self.report({'WARNING'}, "No mesh selected")
            return {'CANCELLED'}
        os.makedirs(DIR, exist_ok=True)
        try:
            _write_obj(OBJ, sel)
            subprocess.Popen([exe, OBJ])
        except OSError as e:
            self.report({'ERROR'}, f"Could not start RizomUV: {e}")
            return {'CANCELLED'}
        ctx.window_manager["rizom_names"] = ",".join(o.name for o in sel)
        ctx.window_manager["rizom_path"] = OBJ
        self.report({'INFO'}, f"Exported {len(sel)} object(s) to RizomUV")
        return {'FINISHED'}


class RIZOM_OT_get(bpy.types.Operator):
    bl_idname = "rizom.get"
    bl_label = "Get from RizomUV"
    bl_description = "Read the saved OBJ back and apply its UVs to the exported meshes"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, ctx):
        wm = ctx.window_manager
        p = wm.get("rizom_path", "")
        if not p or not os.path.isfile(p):
            self.report({'ERROR'}, "No OBJ found. Send meshes to RizomUV first")
            return {'CANCELLED'}
        names = wm.get("rizom_names", "")
        if not names:
            self.report({'ERROR'}, "No meshes recorded. Send meshes to RizomUV first")
            return {'CANCELLED'}
        try:
            vs, us, fs = _read_obj(p)
        except (OSError, ValueError) as e:
            self.report({'ERROR'}, f"Could not read OBJ: {e}")
            return {'CANCELLED'}
        if not vs or not fs:
            self.report({'ERROR'}, "Empty OBJ")
            return {'CANCELLED'}
        # Build per-face UV data from OBJ
        fuv = []
        for face in fs:
            fu = []
            for _, ti in face:
                fu.append(us[ti] if 0 <= ti < len(us) else (0, 0))
            fuv.append(fu)
        # Hash map: first vert pos -> [face_idx]
        objs = [ob for ob in (bpy.data.objects.get(n.strip())
                              for n in names.split(",") if n.strip())
                if ob and ob.type == 'MESH']
        # RizomUV may save Y-up (default) or Z-up OBJs: pick the mapping that matches most faces.
        up_y = _score(vs, fs, objs, True) >= _score(vs, fs, objs, False)
        fidx = {}
        for ri, rf in enumerate(fs):
            rv = _from_obj(vs[rf[0][0]], up_y)
            k = (round(rv[0], 4), round(rv[1], 4), round(rv[2], 4))
            fidx.setdefault(k, []).append(ri)
        matched = 0
        fail = []
        for name in [n.strip() for n in names.split(",") if n.strip()]:
            ob = bpy.data.objects.get(name)
            if not ob or ob.type != 'MESH':
                fail.append(name)
                continue
            mesh = ob.data
            mat = ob.matrix_world
            if not mesh.uv_layers:
                uvl = mesh.uv_layers.new(name="UVMap")
            else:
                uvl = mesh.uv_layers.active or mesh.uv_layers[0]
            used = set()
            assigned = 0
            for poly in mesh.polygons:
                fk = []
                fk0 = None
                for li in poly.loop_indices:
                    v = mesh.vertices[mesh.loops[li].vertex_index]
                    co = mat @ v.co
                    k = (round(co.x, 4), round(co.y, 4), round(co.z, 4))
                    fk.append(k)
                    if fk0 is None:
                        fk0 = k
                found = None
                for ri in fidx.get(fk0, []):
                    if ri in used:
                        continue
                    rf = fs[ri]
                    if len(rf) != len(fk):
                        continue
                    rk = [(round(c[0], 4), round(c[1], 4), round(c[2], 4))
                          for c in (_from_obj(vs[fvi], up_y) for fvi, _ in rf)]
                    if rk == fk:
                        found = ri
                        break
                if found is None:
                    continue
                used.add(found)
                for li_local, li in enumerate(poly.loop_indices):
                    if li_local < len(fuv[found]):
                        uvl.data[li].uv = fuv[found][li_local]
                        assigned += 1
            if assigned > 0:
                matched += 1
                mesh.update()
            else:
                fail.append(f"{name} (0 UVs)")
        if fail:
            self.report({'WARNING'}, f"Matched {matched}, issues: {'; '.join(fail)}")
        else:
            self.report({'INFO'}, f"UVs applied to {matched} object(s)")
        return {'FINISHED' if matched else 'CANCELLED'}


class RIZOM_PT(bpy.types.Panel):
    bl_label = "RizomUV Bridge"
    bl_idname = "RIZOM_PT_bridge"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "RizomUV"

    def draw_header(self, ctx):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, ctx):
        l = self.layout
        l.label(text="Round-trip UVs with RizomUV.", icon='UV')
        l.separator()

        box = l.box()
        col = box.column(align=True)
        col.label(text="1. Send selected meshes", icon='EXPORT')
        col.operator("rizom.send", text="Send to RizomUV", icon_value=_icon())

        box = l.box()
        col = box.column(align=True)
        col.label(text="2. Unwrap in RizomUV", icon='MOD_UVPROJECT')
        col.label(text="Save the file (Ctrl+S).")

        box = l.box()
        col = box.column(align=True)
        col.label(text="3. Apply UVs back", icon='IMPORT')
        col.operator("rizom.get", text="Get from RizomUV", icon='IMPORT')

        prefs = _prefs(ctx)
        if not prefs or not prefs.executable.strip():
            warn = l.box()
            warn.label(text="RizomUV path not set.", icon='ERROR')
            warn.label(text="Preferences > Add-ons > RizomUV Bridge")


_cls = (RIZOM_AddonPreferences, RIZOM_OT_send, RIZOM_OT_get, RIZOM_PT)


def register():
    _load_icon()
    for c in _cls:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(_cls):
        bpy.utils.unregister_class(c)
    global _preview
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None
