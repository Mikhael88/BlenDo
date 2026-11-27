"""Compositor File Output wiring and batch rendering for Modo Passes."""
import os

import bpy
from bpy.props import StringProperty

from . import engine, pattern, properties

# view-layer flag -> Render Layers socket / output name
SOCKET_MAP = {
    "use_pass_diffuse_direct": "DiffDir",
    "use_pass_diffuse_indirect": "DiffInd",
    "use_pass_diffuse_color": "DiffCol",
    "use_pass_glossy_direct": "GlossDir",
    "use_pass_glossy_indirect": "GlossInd",
    "use_pass_glossy_color": "GlossCol",
    "use_pass_transmission_direct": "TransDir",
    "use_pass_transmission_indirect": "TransInd",
    "use_pass_transmission_color": "TransCol",
    "use_pass_shadow": "Shadow",
    "use_pass_ambient_occlusion": "AO",
    "use_pass_mist": "Mist",
    "use_pass_normal": "Normal",
    "use_pass_position": "Position",
    "use_pass_vector": "Vector",
    "use_pass_z": "Depth",
    "use_pass_object_index": "IndexOB",
    "use_pass_material_index": "IndexMA",
}

# canonical name -> Blender 5.3 Render Layers socket name
_SOCKET_ALIASES = {
    "DiffDir": "Diffuse Direct",
    "DiffInd": "Diffuse Indirect",
    "DiffCol": "Diffuse Color",
    "GlossDir": "Glossy Direct",
    "GlossInd": "Glossy Indirect",
    "GlossCol": "Glossy Color",
    "TransDir": "Transmission Direct",
    "TransInd": "Transmission Indirect",
    "TransCol": "Transmission Color",
    "AO": "Ambient Occlusion",
    "IndexOB": "Object Index",
    "IndexMA": "Material Index",
}

_CRYPTO_FLAGS = {
    "use_pass_cryptomatte_object": "CryptoObject",
    "use_pass_cryptomatte_material": "CryptoMaterial",
    "use_pass_cryptomatte_asset": "CryptoAsset",
}


# ---------------------------------------------------------------- helpers

def _view_layer(scene):
    try:
        vl = bpy.context.view_layer
        if vl is not None and engine._ids_same(scene.view_layers.get(vl.name), vl):
            return vl
    except Exception:
        pass
    return scene.view_layers[0] if len(scene.view_layers) else None


def _find_socket(node, name):
    for candidate in (name, _SOCKET_ALIASES.get(name)):
        if not candidate:
            continue
        try:
            return node.outputs[candidate]
        except Exception:
            continue
    return None


def _collect_outputs(scene, view_layer):
    """[(output_name, socket_name), ...]; always 'Combined' first."""
    outputs = [("Combined", "Image")]
    for flag, sock_name in SOCKET_MAP.items():
        try:
            if getattr(view_layer, flag, False):
                outputs.append((sock_name, sock_name))
        except Exception:
            continue
    for flag, base in _CRYPTO_FLAGS.items():
        try:
            if not getattr(view_layer, flag, False):
                continue
            levels = int(getattr(view_layer, "pass_cryptomatte_depth", 0)) // 2
        except Exception:
            continue
        for i in range(levels):
            outputs.append((f"{base}{i:02d}", f"{base}{i:02d}"))
    try:
        for aov in view_layer.aovs:
            outputs.append((aov.name, aov.name))
    except Exception:
        pass
    return outputs


def _name_kwargs(scene, group, pass_item):
    camera = getattr(scene, "camera", None)
    return {
        "pass_name": properties.pass_code(pass_item),
        "group_name": group.name if group else "",
        "scene_name": scene.name,
        "camera_name": camera.name if camera else "",
        "frame": scene.frame_current,
    }


def _slot_names_for(scene, kw, outputs):
    names = []
    for output_name, _sock in outputs:
        try:
            names.append(pattern.sanitize(
                pattern.for_file_output(scene.mp_passes.output_pattern, output=output_name, **kw)))
        except Exception:
            names.append(pattern.sanitize(output_name))
    return names


def _slot_names(scene, group, pass_item, outputs):
    return _slot_names_for(scene, _name_kwargs(scene, group, pass_item), outputs)


def _file_output_node(group_tree):
    for node in group_tree.nodes:
        if node.bl_idname == "CompositorNodeOutputFile":
            return node
    return group_tree.nodes.new("CompositorNodeOutputFile")


def _group_input_node(group_tree):
    for node in group_tree.nodes:
        if node.bl_idname == "NodeGroupInput":
            return node
    return group_tree.nodes.new("NodeGroupInput")


def _rebuild_items(group_tree, fo, names):
    """Rebuild file output items (never rename: renaming items crashes Blender)."""
    fo.file_output_items.clear()
    for name in names:
        fo.file_output_items.new('RGBA', name)
    gin = _group_input_node(group_tree)
    for link in list(group_tree.links):
        group_tree.links.remove(link)
    for i, name in enumerate(names):
        try:
            group_tree.links.new(gin.outputs[i], fo.inputs[i])
        except Exception:
            engine._warn()


# ---------------------------------------------------------------- compositor setup

def ensure_output_group(scene):
    """Find/create the compositor tree, Render Layers node and MP_Outputs group.
    MP_Outputs is a side branch: existing composite links are never touched.
    Returns the MP_Outputs node group (or None)."""
    try:
        if getattr(scene, "use_nodes", None) is False:
            scene.use_nodes = True
    except Exception:
        pass
    tree = getattr(scene, "compositing_node_group", None)
    if tree is None:
        tree = bpy.data.node_groups.new("Compositor", 'CompositorNodeTree')
        scene.compositing_node_group = tree
    rl = None
    for node in tree.nodes:
        if node.bl_idname == "CompositorNodeRLayers":
            rl = node
            break
    if rl is None:
        rl = tree.nodes.new("CompositorNodeRLayers")
    group_tree = bpy.data.node_groups.get("MP_Outputs")
    if group_tree is None or group_tree.bl_idname != "CompositorNodeTree":
        group_tree = bpy.data.node_groups.new("MP_Outputs", 'CompositorNodeTree')
        _file_output_node(group_tree)
    gnode = None
    for node in tree.nodes:
        if node.bl_idname == "CompositorNodeGroup" and engine._ids_same(node.node_tree, group_tree):
            gnode = node
            break
    if gnode is None:
        gnode = tree.nodes.new("CompositorNodeGroup")
        gnode.node_tree = group_tree
    # guarantee a beauty output: if the tree has no connected output node, wire
    # Render Layers Image -> Group Output (existing composite chains untouched)
    out_ids = {'NodeGroupOutput', 'CompositorNodeComposite'}
    connected = any(
        n.bl_idname in out_ids
        and any(engine._ids_same(l.to_node, n) for l in tree.links)
        for n in tree.nodes)
    if not connected:
        gout = next((n for n in tree.nodes if n.bl_idname == 'NodeGroupOutput'), None)
        if gout is None:
            has_out_socket = any(
                getattr(it, "item_type", "") == 'SOCKET'
                and getattr(it, "in_out", "") == 'OUTPUT'
                for it in tree.interface.items_tree)
            if not has_out_socket:
                tree.interface.new_socket(name="Image", in_out='OUTPUT',
                                          socket_type='NodeSocketColor')
            gout = tree.nodes.new('NodeGroupOutput')
        img = _find_socket(rl, "Image")
        if img is not None and len(gout.inputs):
            try:
                tree.links.new(img, gout.inputs[0])
            except Exception:
                engine._warn()
    return group_tree


def sync_output_slots(scene):
    """Rebuild group inputs + file output slots for the enabled passes."""
    group_tree = ensure_output_group(scene)
    if group_tree is None:
        return
    view_layer = _view_layer(scene)
    if view_layer is None:
        return
    outputs = _collect_outputs(scene, view_layer)
    active = properties.active_pass(scene)
    names = _slot_names(scene, active[0] if active else None,
                        active[1] if active else None, outputs)

    # group interface inputs: rebuild (sockets are order-stable, names cosmetic)
    interface = group_tree.interface
    for item in list(interface.items_tree):
        try:
            if getattr(item, "item_type", "") == 'SOCKET' and getattr(item, "in_out", "") == 'INPUT':
                interface.remove(item)
        except Exception:
            continue
    for output_name, _sock in outputs:
        try:
            interface.new_socket(name=output_name, in_out='INPUT',
                                 socket_type='NodeSocketColor')
        except Exception:
            engine._warn()

    fo = _file_output_node(group_tree)
    fo.file_name = ""
    _rebuild_items(group_tree, fo, names)
    try:
        fo.format.media_type = 'IMAGE'
        fo.format.file_format = 'OPEN_EXR'
        fo.format.color_depth = '16'
        fo.format.exr_codec = 'ZIP'
        fo.use_file_extension = True
    except Exception:
        engine._warn()

    # side branch links: Render Layers -> group, nothing else disturbed
    tree = getattr(scene, "compositing_node_group", None)
    gnode = None
    if tree is not None:
        for node in tree.nodes:
            if node.bl_idname == "CompositorNodeGroup" and engine._ids_same(node.node_tree, group_tree):
                gnode = node
                break
    if gnode is None:
        return
    rl = None
    for node in tree.nodes:
        if node.bl_idname == "CompositorNodeRLayers":
            rl = node
            break
    if rl is None:
        return
    for link in list(tree.links):
        if link.to_node == gnode:
            tree.links.remove(link)
    for i, (_output_name, sock_name) in enumerate(outputs):
        socket = _find_socket(rl, sock_name)
        if socket is None:
            engine._warn()  # pass enabled but no socket (engine-dependent)
            continue
        try:
            tree.links.new(socket, gnode.inputs[i])
        except Exception:
            engine._warn()


def _configure_with_kwargs(scene, kw):
    """Main render path + File Output directory and slot names from name kwargs."""
    props = scene.mp_passes
    dirpath = bpy.path.abspath(props.output_dir)
    try:
        os.makedirs(dirpath, exist_ok=True)
    except Exception:
        pass
    try:
        main = pattern.resolve(props.output_pattern, output="Combined", **kw)
    except Exception:
        main = "Combined"
    scene.render.filepath = os.path.join(dirpath, main)

    group_tree = bpy.data.node_groups.get("MP_Outputs")
    if group_tree is not None:
        fo = _file_output_node(group_tree)
        fo.directory = dirpath
        outputs = []
        view_layer = _view_layer(scene)
        if view_layer is not None:
            outputs = _collect_outputs(scene, view_layer)
        _rebuild_items(group_tree, fo, _slot_names_for(scene, kw, outputs))


def configure_paths(scene, group, pass_item):
    """Main render path + File Output directory and slot names for one pass."""
    _configure_with_kwargs(scene, _name_kwargs(scene, group, pass_item))


def _combo_kwargs(scene, combo):
    kw = _name_kwargs(scene, None, None)
    kw["pass_name"] = "_".join(
        pattern.sanitize(properties.pass_code(properties.get_pass(properties.get_group(scene, g), p)) or p)
        for g, p in combo
    )
    groups = []
    for g, _p in combo:
        if g not in groups:
            groups.append(g)
    kw["group_name"] = "_".join(pattern.sanitize(g) for g in groups)
    return kw


def configure_paths_combo(scene, combo):
    """Main render path + File Output directory and slot names for a combo."""
    _configure_with_kwargs(scene, _combo_kwargs(scene, combo))


# ---------------------------------------------------------------- batch render

_batch_state = {}
_BATCH_TIMER_STEP = 0.2


def _on_render_complete(*args):
    try:
        if _batch_state:
            _batch_state["done"] = True
    except Exception:
        pass


def _on_render_cancel(*args):
    try:
        if _batch_state:
            _batch_state["cancelled"] = True
    except Exception:
        pass


def _exit_active(scene, apply=False):
    """Combo-aware exit back to Setup; never raises."""
    try:
        if engine.combo_active(scene):
            engine.exit_combo(scene)
        elif getattr(scene.mp_passes, "active_pass_name", ""):
            engine.exit_pass(scene, apply=apply)
    except Exception:
        pass


def _final_msg(state):
    msg = f"Rendered {state.get('rendered', 0)} passes"
    if engine.warning_count():
        msg += f" ({engine.warning_count()} warnings)"
    n = state.get("conflicts", 0)
    if n:
        msg += f"; {n} channel conflicts (later group wins)"
    return msg


def _batch_cleanup(context, state):
    """Remove handlers/timers and restore scene state; never raises."""
    for handler, func in ((bpy.app.handlers.render_complete, _on_render_complete),
                          (bpy.app.handlers.render_cancel, _on_render_cancel)):
        try:
            while func in handler:
                handler.remove(func)
        except Exception:
            pass
    try:
        timer = state.get("timer")
        if timer is not None:
            context.window_manager.event_timer_remove(timer)
    except Exception:
        pass
    try:
        scene = state.get("scene")
        if scene is not None and getattr(scene, "mp_passes", None) is not None:
            _exit_active(scene)
            prev = state.get("prev") or []
            if prev:
                engine.restore_stack(scene, prev)
    except Exception:
        pass
    _batch_state.clear()


class _MP_OT_batch(bpy.types.Operator):
    """Shared job-based batch runner (not registered).
    Subclasses implement build_jobs(scene) -> (jobs, error_msg|None);
    job = list of (group_name, pass_name) pairs (solo job has length 1)."""

    def build_jobs(self, scene):
        raise NotImplementedError

    def _enter_job(self, scene, job):
        """Enter a job's state and configure outputs; False when nothing entered."""
        if len(job) == 1:
            group_name, pass_name = job[0]
            if not engine.enter_pass(scene, group_name, pass_name):
                return False
            group = properties.get_group(scene, group_name)
            pass_item = properties.get_pass(group, pass_name)
            sync_output_slots(scene)
            configure_paths(scene, group, pass_item)
            return True
        if not engine.enter_combo(scene, job):
            return False
        sync_output_slots(scene)
        configure_paths_combo(scene, job)
        return True

    def execute(self, context):
        scene = context.scene
        jobs, error_msg = self.build_jobs(scene)
        if error_msg is not None:
            self.report({'ERROR'}, error_msg)
            return {'CANCELLED'}
        engine.reset_warnings()
        state = {
            "scene": scene,
            "jobs": jobs,
            "index": -1,
            "prev": engine.stack_pairs(scene),
            "rendered": 0,
            "conflicts": 0,
            "done": False,
            "cancelled": False,
            "error": None,
            "timer": None,
        }
        _exit_active(scene, apply=True)
        error = None
        try:
            for job in jobs:
                if not self._enter_job(scene, job):
                    continue
                if len(job) > 1:
                    state["conflicts"] += engine.combo_conflicts(scene, job)
                bpy.ops.render.render(write_still=True)
                _exit_active(scene)
                state["rendered"] += 1
        except Exception as exc:
            error = exc
        finally:
            _batch_cleanup(context, state)
        msg = _final_msg(state)
        if error is not None:
            self.report({'ERROR'}, f"{msg}; failed: {error}")
            return {'CANCELLED'}
        self.report({'INFO'}, msg)
        return {'FINISHED'}

    def invoke(self, context, event):
        scene = context.scene
        jobs, error_msg = self.build_jobs(scene)
        if error_msg is not None:
            self.report({'ERROR'}, error_msg)
            return {'CANCELLED'}
        engine.reset_warnings()
        _batch_state.clear()
        _batch_state.update({
            "scene": scene,
            "jobs": jobs,
            "index": -1,
            "prev": engine.stack_pairs(scene),
            "rendered": 0,
            "conflicts": 0,
            "done": False,
            "cancelled": False,
            "error": None,
        })
        _exit_active(scene, apply=True)
        bpy.app.handlers.render_complete.append(_on_render_complete)
        bpy.app.handlers.render_cancel.append(_on_render_cancel)
        _batch_state["timer"] = context.window_manager.event_timer_add(
            _BATCH_TIMER_STEP, window=context.window)
        context.window_manager.modal_handler_add(self)
        if not self._start_next(context):
            msg = _final_msg(_batch_state)
            _batch_cleanup(context, _batch_state)
            self.report({'INFO'}, msg)
            return {'FINISHED'}
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        state = _batch_state
        if not state:
            return {'CANCELLED'}
        if event.type == 'ESC':
            rendered = state.get("rendered", 0)
            _batch_cleanup(context, state)
            self.report({'INFO'}, f"Cancelled after {rendered} passes")
            return {'CANCELLED'}
        if event.type != 'TIMER':
            return {'PASS_THROUGH'}
        if state.get("error"):
            error = state["error"]
            rendered = state.get("rendered", 0)
            _batch_cleanup(context, state)
            self.report({'ERROR'}, f"Batch failed after {rendered} passes: {error}")
            return {'CANCELLED'}
        if state.get("cancelled"):
            rendered = state.get("rendered", 0)
            _batch_cleanup(context, state)
            self.report({'INFO'}, f"Cancelled after {rendered} passes")
            return {'CANCELLED'}
        if state.get("done"):
            state["done"] = False
            try:
                _exit_active(state["scene"])
            except Exception as exc:
                state["error"] = exc
                return {'RUNNING_MODAL'}
            if not self._start_next(context):
                msg = _final_msg(state)
                _batch_cleanup(context, state)
                self.report({'INFO'}, msg)
                return {'FINISHED'}
        return {'RUNNING_MODAL'}

    def _start_next(self, context):
        """Start the next render; False when the queue is exhausted."""
        state = _batch_state
        scene = state["scene"]
        while True:
            state["index"] += 1
            if state["index"] >= len(state["jobs"]):
                return False
            job = state["jobs"][state["index"]]
            try:
                if not self._enter_job(scene, job):
                    continue
                if len(job) > 1:
                    state["conflicts"] += engine.combo_conflicts(scene, job)
                result = bpy.ops.render.render('INVOKE_DEFAULT', write_still=True)
                if 'RUNNING_MODAL' not in result:
                    state["error"] = RuntimeError(f"render did not start: {result}")
                    return False
                state["rendered"] += 1
                return True
            except Exception as exc:
                state["error"] = exc
                return False


class MP_OT_render_passes(_MP_OT_batch):
    """Render all enabled passes of a pass group as a batch"""
    bl_idname = "mp.render_passes"
    bl_label = "Render Passes"

    group_name: StringProperty()

    def build_jobs(self, scene):
        group = properties.get_group(scene, self.group_name)
        if group is None:
            return [], f"Pass group '{self.group_name}' not found"
        return ([[(group.name, p.name)] for p in group.passes if p.render_enabled], None)


class MP_OT_render_mix(_MP_OT_batch):
    """Render the Cartesian product of enabled passes across combined groups"""
    bl_idname = "mp.render_mix"
    bl_label = "Render Mix"

    def build_jobs(self, scene):
        jobs = [list(combo) for combo in properties.mix_combos(scene)]
        if not jobs:
            return [], "No groups marked for combine (or no enabled passes in them)"
        return jobs, None

    def invoke(self, context, event):
        jobs, error_msg = self.build_jobs(context.scene)
        if error_msg is None and len(jobs) > 100:
            return context.window_manager.invoke_confirm(self, event)
        return _MP_OT_batch.invoke(self, context, event)


classes = (MP_OT_render_passes, MP_OT_render_mix)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
