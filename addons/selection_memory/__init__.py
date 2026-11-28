bl_info = {
    "name":        "Selection Memory",
    "author":      "Michele Faccoli",
    "version":     (1, 0, 1),
    "blender":     (5, 0, 0),
    "location":    "3D Viewport > Sidebar > SelMem",
    "description": "Keeps a separate selection per Vertex / Edge / Face mode, MODO-style. "
                   "Binds 1/2/3 in Mesh Edit Mode to switch mode and restore that mode's selection.",
    "category":    "Mesh",
}

import os

import bpy
import bmesh
import bpy.utils.previews

# ── Custom icon ────────────────────────────────────────────────────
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


# ── Storage in driver_namespace ────────────────────────────────────
def _ns():
    ns = bpy.app.driver_namespace
    ns.setdefault('_selm_store',   {})
    ns.setdefault('_selm_prev',    [None])
    ns.setdefault('_selm_enabled', [True])
    ns.setdefault('_selm_running', [False])
    if '_selm_owner' not in ns:
        ns['_selm_owner'] = object()
    return ns

def _key():
    v, e, f = bpy.context.tool_settings.mesh_select_mode
    return 'FACE' if f else ('EDGE' if e else 'VERT')

def _clear_selection(bm):
    for v in bm.verts: v.select = False
    for e in bm.edges: e.select = False
    for f in bm.faces: f.select = False
    bm.select_flush(False)

def _save(obj, k):
    ns = _ns()
    s  = ns['_selm_store'].setdefault(obj.name, {'VERT': set(), 'EDGE': set(), 'FACE': set()})
    bm = bmesh.from_edit_mesh(obj.data)
    if   k == 'VERT': s['VERT'] = {v.index for v in bm.verts if v.select}
    elif k == 'EDGE': s['EDGE'] = {e.index for e in bm.edges if e.select}
    else:             s['FACE'] = {f.index for f in bm.faces if f.select}

def _restore(obj, k):
    ns    = _ns()
    saved = ns['_selm_store'].get(obj.name, {}).get(k, set())
    if not saved:
        return
    bm = bmesh.from_edit_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    _clear_selection(bm)
    if   k == 'VERT':
        for i in saved:
            if i < len(bm.verts): bm.verts[i].select = True
    elif k == 'EDGE':
        for i in saved:
            if i < len(bm.edges): bm.edges[i].select = True
    else:
        for i in saved:
            if i < len(bm.faces): bm.faces[i].select = True
    bm.select_flush_mode()
    bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)


# ── Main operator: 1 / 2 / 3 with per-mode memory ─────────────────
class MESH_OT_switch_mode_mem(bpy.types.Operator):
    bl_idname  = "mesh.switch_mode_mem"
    bl_label   = "Switch Component Mode (with Memory)"
    bl_description = "Switch select mode and restore the selection remembered for that mode"
    bl_options = {'INTERNAL'}

    mode: bpy.props.EnumProperty(
        name="Mode",
        items=[
            ('VERT', 'Vertex', 'Vertex select mode'),
            ('EDGE', 'Edge',   'Edge select mode'),
            ('FACE', 'Face',   'Face select mode'),
        ],
    )

    def execute(self, ctx):
        obj = ctx.active_object
        if ctx.mode != 'EDIT_MESH' or obj is None or obj.type != 'MESH':
            # Safe no-op outside Mesh Edit Mode.
            self.report({'WARNING'}, "Selection Memory works in Mesh Edit Mode only")
            return {'CANCELLED'}

        ns = _ns()
        if not ns['_selm_enabled'][0]:
            bpy.ops.mesh.select_mode(type=self.mode)
            return {'FINISHED'}

        cur = _key()
        new = self.mode
        if cur == new:
            return {'CANCELLED'}

        _save(obj, cur)
        bpy.ops.mesh.select_mode(type=new)

        # Drop the selection Blender auto-converted for the new mode.
        bm = bmesh.from_edit_mesh(obj.data)
        _clear_selection(bm)
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)

        _restore(obj, new)
        ns['_selm_prev'][0] = new
        return {'FINISHED'}


# ── Daemon: fallback for header buttons and Ctrl+Tab ──────────────
class MESH_OT_sel_memory_start(bpy.types.Operator):
    bl_idname = "mesh.sel_memory_start"
    bl_label  = "SelMem Daemon (internal)"
    bl_options = {'INTERNAL'}
    _timer    = None

    def modal(self, ctx, event):
        ns = _ns()
        if not ns['_selm_running'][0]:
            ctx.window_manager.event_timer_remove(self._timer)
            return {'FINISHED'}
        if event.type != 'TIMER':
            return {'PASS_THROUGH'}
        if not ns['_selm_enabled'][0]:
            return {'PASS_THROUGH'}
        if ctx.mode != 'EDIT_MESH':
            ns['_selm_prev'][0] = None
            return {'PASS_THROUGH'}
        obj = ctx.active_object
        if not obj or obj.type != 'MESH':
            return {'PASS_THROUGH'}

        new_k = _key()
        prev  = ns['_selm_prev']
        if new_k != prev[0]:
            if prev[0] is not None:
                _save(obj, prev[0])
            bm = bmesh.from_edit_mesh(obj.data)
            _clear_selection(bm)
            bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
            _restore(obj, new_k)
            prev[0] = new_k
        return {'PASS_THROUGH'}

    def execute(self, ctx):
        ns = _ns()
        win = ctx.window
        if win is None:
            self.report({'WARNING'}, "No window available")
            return {'CANCELLED'}
        ns['_selm_running'][0] = True
        self._timer = ctx.window_manager.event_timer_add(0.08, window=win)
        ctx.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}


# ── Toggle ─────────────────────────────────────────────────────────
class MESH_OT_sel_memory_toggle(bpy.types.Operator):
    bl_idname  = "mesh.sel_memory_toggle"
    bl_label   = "Toggle Selection Memory"
    bl_description = "Enable or disable per-mode selection memory"

    def execute(self, ctx):
        ns = _ns()
        ns['_selm_enabled'][0] = not ns['_selm_enabled'][0]
        ns['_selm_prev'][0]    = None
        state = "ON" if ns['_selm_enabled'][0] else "OFF"
        self.report({'INFO'}, f"Selection Memory {state}")
        return {'FINISHED'}


# ── Reset ──────────────────────────────────────────────────────────
class MESH_OT_sel_memory_reset(bpy.types.Operator):
    bl_idname  = "mesh.sel_memory_reset"
    bl_label   = "Reset Selection Memory"
    bl_description = "Forget the stored vertex/edge/face selections of the active object"

    def execute(self, ctx):
        ns  = _ns()
        obj = ctx.active_object
        if obj:
            ns['_selm_store'].pop(obj.name, None)
        ns['_selm_prev'][0] = None
        self.report({'INFO'}, "Selection memory cleared")
        return {'FINISHED'}


# ── Panel ──────────────────────────────────────────────────────────
class VIEW3D_PT_sel_memory(bpy.types.Panel):
    bl_label       = "Selection Memory"
    bl_idname      = "VIEW3D_PT_sel_memory"
    bl_space_type  = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category    = 'SelMem'

    @classmethod
    def poll(cls, ctx):
        return ctx.mode == 'EDIT_MESH'

    def draw_header(self, ctx):
        self.layout.label(text="", icon_value=_icon())

    def draw(self, ctx):
        ns      = _ns()
        layout  = self.layout
        enabled = ns['_selm_enabled'][0]
        obj     = ctx.active_object
        store   = ns['_selm_store'].get(obj.name if obj else '', {})

        icon_id = _icon()
        op = layout.operator(
            "mesh.sel_memory_toggle",
            text    = "Memory Enabled" if enabled else "Memory Disabled",
            depress = enabled,
        )
        if icon_id:
            op.icon_value = icon_id
        else:
            op.icon = 'CHECKBOX_HLT' if enabled else 'CHECKBOX_DEHLT'
        layout.separator()
        col = layout.column(align=True)
        col.label(text="Stored selection")
        col.enabled = enabled
        col.label(text=f"Vertices: {len(store.get('VERT', set()))}")
        col.label(text=f"Edges: {len(store.get('EDGE', set()))}")
        col.label(text=f"Faces: {len(store.get('FACE', set()))}")
        layout.separator()
        layout.operator("mesh.sel_memory_reset", icon='X', text="Reset Selection Memory")


# ── Keymaps ────────────────────────────────────────────────────────
_keymaps = []

def _add_keymaps():
    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon
    if not kc:
        return
    km = kc.keymaps.new(name='Mesh', space_type='EMPTY')
    for key, mode in [('ONE', 'VERT'), ('TWO', 'EDGE'), ('THREE', 'FACE')]:
        kmi = km.keymap_items.new('mesh.switch_mode_mem', key, 'PRESS')
        kmi.properties.mode = mode
        _keymaps.append((km, kmi))

def _remove_keymaps():
    for km, kmi in _keymaps:
        try: km.keymap_items.remove(kmi)
        except Exception: pass
    _keymaps.clear()


# ── Register / Unregister ──────────────────────────────────────────
classes = [
    MESH_OT_switch_mode_mem,
    MESH_OT_sel_memory_start,
    MESH_OT_sel_memory_toggle,
    MESH_OT_sel_memory_reset,
    VIEW3D_PT_sel_memory,
]

def _start_daemon():
    # Deferred one-shot: needs a real window, so it is a no-op in background.
    if bpy.context.window is not None and _ns()['_selm_enabled'][0]:
        try: bpy.ops.mesh.sel_memory_start()
        except Exception: pass
    return None

def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    for cls in classes:
        bpy.utils.register_class(cls)
    _add_keymaps()
    bpy.app.timers.register(_start_daemon, first_interval=0.5)

def unregister():
    if bpy.app.timers.is_registered(_start_daemon):
        bpy.app.timers.unregister(_start_daemon)
    _remove_keymaps()
    ns = bpy.app.driver_namespace
    ns['_selm_running'] = [False]
    for cls in reversed(classes):
        try: bpy.utils.unregister_class(cls)
        except Exception: pass
    global _preview
    if _preview is not None:
        bpy.utils.previews.remove(_preview)
        _preview = None
    for k in ['_selm_store','_selm_prev','_selm_enabled','_selm_running','_selm_owner']:
        ns.pop(k, None)
