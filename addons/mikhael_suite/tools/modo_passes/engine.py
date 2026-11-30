"""Serialization, RNA access, property walker, snapshots, pass lifecycle,
override ops and the depsgraph handler for Modo Passes."""
import json

import bpy
from bpy.app.handlers import persistent

from . import properties

# ---------------------------------------------------------------- ID resolution

ID_COLLECTIONS = {
    "Object": "objects",
    "Material": "materials",
    "World": "worlds",
    "Camera": "cameras",
    "Light": "lights",
    "Mesh": "meshes",
    "Image": "images",
    "Scene": "scenes",
    "Collection": "collections",
    "NodeTree": "node_groups",
    "ShapeKey": "shape_keys",
    "Action": "actions",
    "Texture": "textures",
}

# Type names produced by type(id).__name__ for ID subclasses (Blender 5.x).
_ID_ALIASES = {
    "Key": "shape_keys",
    "ShaderNodeTree": "node_groups",
    "CompositorNodeTree": "node_groups",
    "GeometryNodeTree": "node_groups",
    "TextureNodeTree": "node_groups",
}


def id_key(id_):
    return f"{type(id_).__name__}:{id_.name}"


# Polymorphic ID bases: subtype names (PointLight, ImageTexture, ...) resolve
# through them (type(id).__name__ is the concrete subtype).
_BASE_ID_TYPES = (
    ("Light", "lights"),
    ("Texture", "textures"),
    ("NodeTree", "node_groups"),
    ("Key", "shape_keys"),
)


def _coll_for_type_name(type_name):
    coll = ID_COLLECTIONS.get(type_name) or _ID_ALIASES.get(type_name)
    if coll is not None:
        return coll
    try:
        cls = getattr(bpy.types, type_name, None)
        if not isinstance(cls, type):
            return None
        for base_name, base_coll in _BASE_ID_TYPES:
            base = getattr(bpy.types, base_name, None)
            if base is not None and issubclass(cls, base):
                return base_coll
    except Exception:
        pass
    return None


def resolve_id_key(key):
    try:
        type_name, name = key.split(":", 1)
    except ValueError:
        return None
    coll = _coll_for_type_name(type_name)
    if coll is None:
        return None
    try:
        return getattr(bpy.data, coll).get(name)
    except Exception:
        return None


# ---------------------------------------------------------------- serialization

def serialize_value(value, type_hint=None):
    """Tagged JSON: {"t": <tag>, "v": <payload>}."""
    if value is None:
        tag, payload = "none", None
    elif isinstance(value, bpy.types.ID):
        tag, payload = "id", [type(value).__name__, value.name]
    elif isinstance(value, bool):
        tag, payload = "bool", bool(value)
    elif isinstance(value, int):
        tag, payload = "int", int(value)
    elif isinstance(value, float):
        tag, payload = "float", float(value)
    elif isinstance(value, str):
        tag = "enum" if type_hint == "ENUM" else "str"
        payload = value
    else:
        try:
            payload = [float(x) for x in value]
        except Exception as exc:
            raise TypeError(f"unsupported value type: {type(value).__name__}") from exc
        tag = "vec"
    return json.dumps({"t": tag, "v": payload})


def deserialize_value(json_str):
    """Never raises; unknown/missing values resolve to None."""
    try:
        data = json.loads(json_str) if json_str else None
        if not isinstance(data, dict):
            return None
        tag, value = data.get("t"), data.get("v")
        if value is None or tag in ("none",):
            return None
        if tag == "id":
            if not (isinstance(value, list) and len(value) == 2):
                return None
            return resolve_id_key(f"{value[0]}:{value[1]}")
        if tag in ("str", "enum"):
            return str(value)
        if tag == "bool":
            return bool(value)
        if tag == "int":
            return int(value)
        if tag == "float":
            return float(value)
        if tag == "vec":
            return [float(x) for x in value]
    except Exception:
        return None
    return None


def _json_tag(json_str):
    try:
        data = json.loads(json_str) if json_str else None
        return data.get("t") if isinstance(data, dict) else None
    except Exception:
        return None


def override_value(ov, setup=False):
    """Deserialized pass/setup value; falls back to the anchor pointer when an
    ID-valued JSON no longer resolves by name (e.g. the datablock was renamed)."""
    js = ov.setup_json if setup else ov.value_json
    value = deserialize_value(js)
    if value is None and _json_tag(js) == "id":
        anchor = ov.setup_id if setup else ov.value_id
        if anchor is not None:
            return anchor
    return value


def _anchor(ser):
    value = deserialize_value(ser) if ser else None
    return value if isinstance(value, bpy.types.ID) else None


def _ids_same(a, b):
    """Pointer identity for bpy_structs (== is not reliable across wrappers)."""
    try:
        return (a is not None and b is not None
                and a.as_pointer() == b.as_pointer())
    except Exception:
        return False


def _vals_equal(a, b):
    if a is b:
        return True
    if isinstance(a, bpy.types.ID) or isinstance(b, bpy.types.ID):
        return _ids_same(a, b)
    if isinstance(a, (list, tuple)) or isinstance(b, (list, tuple)):
        try:
            return [float(x) for x in a] == [float(x) for x in b]
        except Exception:
            return False
    try:
        return a == b
    except Exception:
        return False


# ---------------------------------------------------------------- RNA access

def _try_get(target, path):
    try:
        return True, target.path_resolve(path)
    except Exception:
        return False, None


def get_rna_value(target, path):
    ok, value = _try_get(target, path)
    return value if ok else None


def _split_path(path):
    """Split at last '.' outside brackets and quotes -> (parent_path, attr)."""
    depth = 0
    in_str = False
    esc = False
    last_dot = -1
    for i, ch in enumerate(path):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in "[(":
            depth += 1
        elif ch in "])":
            depth -= 1
        elif ch == "." and depth == 0:
            last_dot = i
    if last_dot < 0:
        return "", path
    return path[:last_dot], path[last_dot + 1:]


def set_rna_value(target, path, value):
    try:
        parent_path, attr = _split_path(path)
        parent = target.path_resolve(parent_path) if parent_path else target
        if parent is None:
            return False
        setattr(parent, attr, value)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- property walker

_NODE_SKIP = {
    "location", "location_absolute", "width", "height", "color", "label", "mute",
    "hide", "select", "show_options", "show_preview", "show_texture", "parent",
    "internal_links",
}
_NAME_INDEXED = ("modifiers", "constraints", "key_blocks", "nodes")
_SKIP_ALWAYS = {"dimensions"}  # writable but derived (setter rewrites scale)
_DEPTH_MAX = 6


def _quote(name):
    return '"' + str(name).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _is_id_ptr(prop, value):
    """True if the pointer property targets a bpy.types.ID (incl. None values)."""
    if isinstance(value, bpy.types.ID):
        return True
    if value is not None:
        return False
    try:
        t = prop.fixed_type
        if isinstance(t, type):
            return issubclass(t, bpy.types.ID)
        # 5.3: fixed_type may be an RNA struct descriptor, not a class
        name = getattr(t, "__name__", None) or getattr(t, "identifier", None)
        cls = getattr(bpy.types, str(name), None) if name else None
        return isinstance(cls, type) and issubclass(cls, bpy.types.ID)
    except Exception:
        return False


def walk_channels(id_, prefix=""):
    """{path: raw_value} for every overridable channel of *id_*."""
    out = {}
    _walk_struct(id_, prefix, out, 0)
    return out


def _walk_struct(struct, prefix, out, depth):
    if depth > _DEPTH_MAX or struct is None:
        return
    try:
        props = struct.bl_rna.properties
    except Exception:
        return
    is_node = isinstance(struct, bpy.types.Node)
    is_id = isinstance(struct, bpy.types.ID)
    for prop in props:
        pid = prop.identifier
        try:
            if pid == "rna" or pid in _SKIP_ALWAYS or (is_node and pid in _NODE_SKIP):
                continue
            if getattr(prop, "is_array", False) and getattr(prop, "array_length", 0) == 0:
                continue  # dynamic arrays (Image.pixels, ...): never channels
            ptype = prop.type
            if ptype == "POINTER":
                value = getattr(struct, pid, None)
                if not _is_id_ptr(prop, value):
                    continue  # plain struct pointers: never recorded
                if pid == "node_tree":
                    if is_id:
                        if value is not None:
                            _walk_struct(value, prefix + "node_tree.", out, depth + 1)
                        else:
                            out[prefix + pid] = None
                    elif not prop.is_readonly:
                        out[prefix + pid] = value
                elif pid == "shape_keys":
                    if value is not None:
                        _walk_struct(value, prefix + "shape_keys.", out, depth + 1)
                elif not prop.is_readonly:
                    out[prefix + pid] = value
            elif ptype == "COLLECTION":
                if pid == "nodes" and isinstance(struct, bpy.types.NodeTree):
                    _walk_nodes(struct, prefix, out, depth)
                elif pid in ("modifiers", "constraints", "material_slots", "key_blocks"):
                    _walk_collection(struct, pid, prefix, out, depth)
            elif ptype in ("FLOAT", "INT", "BOOLEAN", "STRING", "ENUM"):
                if prop.is_readonly:
                    continue
                if ptype == "FLOAT" and prop.subtype == "MATRIX":
                    continue
                out[prefix + pid] = getattr(struct, pid)
        except Exception:
            continue


def _walk_collection(struct, pid, prefix, out, depth):
    try:
        coll = getattr(struct, pid)
    except Exception:
        return
    name_indexed = pid in _NAME_INDEXED
    for i, elem in enumerate(coll):
        try:
            key = _quote(elem.name) if name_indexed else str(i)
            _walk_struct(elem, f"{prefix}{pid}[{key}].", out, depth + 1)
        except Exception:
            continue


def _walk_nodes(node_tree, prefix, out, depth):
    try:
        nodes = node_tree.nodes
    except Exception:
        return
    for node in nodes:
        try:
            node_prefix = f"{prefix}nodes[{_quote(node.name)}]."
        except Exception:
            continue
        _walk_struct(node, node_prefix, out, depth + 1)
        # node inputs: index paths, values only
        try:
            inputs = node.inputs
        except Exception:
            continue
        for i, sock in enumerate(inputs):
            try:
                if hasattr(sock, "default_value"):
                    out[f"{node_prefix}inputs[{i}].default_value"] = sock.default_value
            except Exception:
                continue


# ---------------------------------------------------------------- warnings

_warn_count = 0


def _warn():
    global _warn_count
    _warn_count += 1


def warning_count():
    return _warn_count


def reset_warnings():
    global _warn_count
    _warn_count = 0


# ---------------------------------------------------------------- snapshots

def _pending_keys(scene):
    props = getattr(scene, "mp_passes", None)
    if props is None:
        return []
    try:
        keys = json.loads(props.pending_json or "[]")
    except Exception:
        return []
    return keys if isinstance(keys, list) else []


def _iter_pending_ids(scene):
    """Touched IDs; shape-key IDs are rebased onto their owner meshes."""
    seen = set()
    for key in _pending_keys(scene):
        id_ = resolve_id_key(key)
        if id_ is None:
            continue
        if isinstance(id_, bpy.types.Key):
            owners = [m for m in bpy.data.meshes if _ids_same(m.shape_keys, id_)]
            if owners:
                for mesh in owners:
                    k = id_key(mesh)
                    if k not in seen:
                        seen.add(k)
                        yield mesh
                continue
        k = id_key(id_)
        if k not in seen:
            seen.add(k)
            yield id_


def _is_plumbing(id_):
    # compositor trees are output plumbing, never pass overrides
    return type(id_).__name__ == "CompositorNodeTree"


def _snapshot_ids(scene, pass_item=None):
    ids = []
    seen = set()

    def add(id_):
        if id_ is None or not isinstance(id_, bpy.types.ID) or _is_plumbing(id_):
            return
        k = id_key(id_)
        if k not in seen:
            seen.add(k)
            ids.append(id_)

    for coll in set(ID_COLLECTIONS.values()):
        if coll == "shape_keys":
            continue
        for id_ in getattr(bpy.data, coll, ()):
            add(id_)
    if pass_item is not None:
        for ov in pass_item.overrides:
            add(ov.target)
    for id_ in _iter_pending_ids(scene):
        add(id_)
    return ids


def capture_snapshot(scene, pass_item=None):
    """Current values of all override channels -> JSON {id_key: {path: ser_value}}."""
    snap = {}
    for id_ in _snapshot_ids(scene, pass_item):
        try:
            chans = walk_channels(id_)
        except Exception:
            continue
        if not chans:
            continue
        entry = {}
        for path, value in chans.items():
            try:
                entry[path] = serialize_value(value)
            except Exception:
                continue
        snap[id_key(id_)] = entry
    return json.dumps(snap)


def _load_snapshot(props):
    try:
        snap = json.loads(props.snapshot_json or "{}")
    except Exception:
        return {}
    return snap if isinstance(snap, dict) else {}


# ---------------------------------------------------------------- active stack

def stack_pairs(scene):
    """Ordered [(group_name, pass_name)] of the active passes (last = focused)."""
    props = getattr(scene, "mp_passes", None)
    if props is None:
        return []
    return _stack_pairs(props)


def _stack_pairs(props):
    try:
        data = json.loads(props.stack_json or "[]")
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    pairs = []
    for pair in data:
        if isinstance(pair, (list, tuple)) and len(pair) == 2:
            pairs.append((str(pair[0]), str(pair[1])))
    return pairs


def _set_stack(props, pairs):
    """Store the stack and keep the focused-pass names in step (last pair)."""
    props.stack_json = json.dumps([[g, p] for g, p in pairs]) if pairs else ""
    if pairs:
        props.active_group_name, props.active_pass_name = pairs[-1]
    else:
        props.active_group_name = ""
        props.active_pass_name = ""


def _apply_pairs(scene, pairs):
    for group_name, pass_name in pairs:
        pass_item = properties.get_pass(properties.get_group(scene, group_name), pass_name)
        if pass_item is None:
            _warn()
            continue
        _apply_pass_overrides(scene, pass_item)


def _restore_pair_channels(scene, pairs):
    """Restore Setup for the union of these passes' channels (deduped by
    (id_key, path); first occurrence wins)."""
    seen = set()
    for group_name, pass_name in pairs:
        pass_item = properties.get_pass(properties.get_group(scene, group_name), pass_name)
        if pass_item is None:
            _warn()
            continue
        for ov in pass_item.overrides:
            target = ov.target
            if target is None:
                _warn()
                continue
            try:
                key = (id_key(target), ov.path)
            except Exception:
                _warn()
                continue
            if key in seen:
                continue
            seen.add(key)
            value = override_value(ov, setup=True)
            if value is None and _json_tag(ov.setup_json) == "id":
                _warn()  # missing datablock: never silently clear the channel
                continue
            if not set_rna_value(target, ov.path, value):
                _warn()


def _rebuild_stack(scene, new_pairs, old_pairs):
    """Restore every channel touched by old/new, re-apply *new_pairs* in order,
    then re-snapshot so pending edits keep tracking the focused pass."""
    props = scene.mp_passes
    _restore_pair_channels(scene, list(old_pairs) + list(new_pairs))
    _apply_pairs(scene, new_pairs)
    _set_stack(props, new_pairs)
    active = properties.active_pass(scene)
    if active is None:
        props.snapshot_json = ""
    else:
        props.snapshot_json = capture_snapshot(scene, active[1])
    props.pending_json = "[]"


# ---------------------------------------------------------------- pass lifecycle

def _apply_pass_overrides(scene, pass_item):
    for ov in pass_item.overrides:
        target = ov.target
        if target is None:
            _warn()
            continue
        value = override_value(ov)
        if value is None and _json_tag(ov.value_json) == "id":
            _warn()  # missing datablock: never silently clear the channel
            continue
        if not set_rna_value(target, ov.path, value):
            _warn()


def enter_pass(scene, group_name, pass_name):
    """Activate a pass. One pass per group stays applied ("pinned"); the last
    activated pass is focused and receives the edits."""
    props = getattr(scene, "mp_passes", None)
    if props is None:
        return False
    if properties.get_pass(properties.get_group(scene, group_name), pass_name) is None:
        return False
    if props.active_pass_name:
        apply_edits(scene)
    pair = (group_name, pass_name)
    old = _stack_pairs(props)
    if pair in old:
        # already applied: only move the focus, channels stay untouched
        _set_stack(props, [entry for entry in old if entry != pair] + [pair])
        props.pending_json = "[]"
        return True
    new = [entry for entry in old if entry[0] != group_name]
    new.append(pair)
    _rebuild_stack(scene, new, old)
    return True


def exit_pass(scene, apply=True):
    """Apply pending edits, restore Setup and empty the whole active stack."""
    props = getattr(scene, "mp_passes", None)
    if props is None:
        return
    pairs = _stack_pairs(props)
    if not pairs and props.active_pass_name:
        pairs = [(props.active_group_name, props.active_pass_name)]
    if apply:
        apply_edits(scene)
    if pairs:
        _restore_pair_channels(scene, pairs)
    _set_stack(props, [])
    props.snapshot_json = ""
    props.pending_json = "[]"


def release_pass(scene, group_name, pass_name):
    """Drop one pass from the stack (the others stay applied); the focused pass
    falls back to the previous stack entry, or Setup when the stack empties."""
    props = getattr(scene, "mp_passes", None)
    if props is None:
        return False
    old = _stack_pairs(props)
    pair = (group_name, pass_name)
    if pair not in old:
        return False
    if (props.active_group_name, props.active_pass_name) == pair:
        apply_edits(scene)
    _rebuild_stack(scene, [entry for entry in old if entry != pair], old)
    return True


def restore_stack(scene, pairs):
    """Re-enter a saved stack (batch render restore); pairs are (group, pass)."""
    props = getattr(scene, "mp_passes", None)
    if props is None:
        return False
    resolved = [(group_name, pass_name) for group_name, pass_name in pairs
                if properties.get_pass(properties.get_group(scene, group_name), pass_name) is not None]
    if not resolved:
        return False
    _rebuild_stack(scene, resolved, _stack_pairs(props))
    return True


def rename_pass_reference(scene, group_name, old_name, new_name):
    """Keep the stack pointing at a renamed pass."""
    props = getattr(scene, "mp_passes", None)
    if props is None:
        return
    pairs = _stack_pairs(props)
    updated = [(g, new_name if (g == group_name and p == old_name) else p)
               for g, p in pairs]
    if updated != pairs:
        _set_stack(props, updated)


def rename_group_reference(scene, old_name, new_name):
    """Keep the stack pointing at a renamed group."""
    props = getattr(scene, "mp_passes", None)
    if props is None:
        return
    pairs = _stack_pairs(props)
    updated = [(new_name if g == old_name else g, p) for g, p in pairs]
    if updated != pairs:
        _set_stack(props, updated)


# ---------------------------------------------------------------- combo lifecycle

def _combo_pairs(props):
    try:
        data = json.loads(props.combo_json or "[]")
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    return [(str(pair[0]), str(pair[1])) for pair in data
            if isinstance(pair, (list, tuple)) and len(pair) == 2]


def combo_active(scene):
    props = getattr(scene, "mp_passes", None)
    return props is not None and bool(_combo_pairs(props))


def enter_combo(scene, combo):
    """Apply several passes' overrides as one combo (later groups win shared
    channels). Returns True if >= 1 pass was applied."""
    props = getattr(scene, "mp_passes", None)
    if props is None:
        return False
    if props.active_pass_name:
        exit_pass(scene, apply=True)
    if combo_active(scene):
        exit_combo(scene)
    resolved = []
    for group_name, pass_name in combo:
        pass_item = properties.get_pass(properties.get_group(scene, group_name), pass_name)
        if pass_item is None:
            _warn()
            continue
        _apply_pass_overrides(scene, pass_item)
        resolved.append([group_name, pass_name])
    if not resolved:
        return False
    props.combo_json = json.dumps(resolved)
    props.snapshot_json = capture_snapshot(scene)
    props.pending_json = "[]"
    return True


def exit_combo(scene):
    """Restore Setup for the union of the combo's override channels."""
    props = getattr(scene, "mp_passes", None)
    if props is None:
        return
    _restore_pair_channels(scene, _combo_pairs(props))
    props.combo_json = ""
    props.snapshot_json = ""
    props.pending_json = "[]"


def combo_conflicts(scene, combo):
    """Channels (id_key, path) claimed by >= 2 passes of the combo."""
    counts = {}
    for group_name, pass_name in combo:
        pass_item = properties.get_pass(properties.get_group(scene, group_name), pass_name)
        if pass_item is None:
            continue
        claimed = set()
        for ov in pass_item.overrides:
            target = ov.target
            if target is None:
                continue
            try:
                claimed.add((id_key(target), ov.path))
            except Exception:
                continue
        for key in claimed:
            counts[key] = counts.get(key, 0) + 1
    return sum(1 for n in counts.values() if n >= 2)


def _upsert_override(pass_item, id_k, path, value_ser, setup_ser):
    for ov in pass_item.overrides:
        try:
            if ov.path == path and ov.target is not None and id_key(ov.target) == id_k:
                ov.value_json = value_ser
                ov.value_id = _anchor(value_ser)
                return
        except Exception:
            continue
    ov = pass_item.overrides.add()
    try:
        ov.target = resolve_id_key(id_k)
        ov.path = path
        ov.value_json = value_ser
        ov.setup_json = setup_ser if setup_ser is not None else value_ser
        ov.value_id = _anchor(value_ser)
        ov.setup_id = _anchor(ov.setup_json)
    except Exception:
        _warn()


def apply_edits(scene):
    """Upsert overrides for channels changed since the snapshot; re-snapshot."""
    props = getattr(scene, "mp_passes", None)
    if props is None:
        return 0
    active = properties.active_pass(scene)
    if active is None:
        return 0
    pass_item = active[1]
    snap = _load_snapshot(props)

    # candidates: every snapshot channel (deterministic, no depsgraph dependency)
    # plus existing override channels (stale ones may lack a snapshot entry)
    candidates = {}  # (id_key, path) -> (target, snap_ser|None)
    for id_k, chans in snap.items():
        target = resolve_id_key(id_k)
        if target is None:
            continue
        for path, snap_ser in chans.items():
            candidates[(id_k, path)] = (target, snap_ser)
    for ov in pass_item.overrides:
        target = ov.target
        if target is None:
            _warn()
            continue
        try:
            k = id_key(target)
        except Exception:
            _warn()
            continue
        candidates.setdefault((k, ov.path), (target, snap.get(k, {}).get(ov.path)))

    count = 0
    for (id_k, path), (target, snap_ser) in candidates.items():
        ok, cur = _try_get(target, path)
        if not ok:
            _warn()
            continue
        try:
            cur_ser = serialize_value(cur)
        except Exception:
            _warn()
            continue
        if snap_ser is not None:
            if _vals_equal(deserialize_value(snap_ser), cur):
                continue
        elif any(ov.path == path and ov.target is not None and id_key(ov.target) == id_k
                 and ov.value_json == cur_ser for ov in pass_item.overrides):
            continue  # unchanged existing override without snapshot entry
        _upsert_override(pass_item, id_k, path, cur_ser, snap_ser)
        snap.setdefault(id_k, {})[path] = cur_ser
        count += 1

    props.snapshot_json = json.dumps(snap)
    props.pending_json = "[]"
    return count


def discard_edits(scene):
    props = getattr(scene, "mp_passes", None)
    if props is None:
        return
    snap = _load_snapshot(props)
    for id_k, chans in snap.items():
        target = resolve_id_key(id_k)
        if target is None:
            continue
        for path, snap_ser in chans.items():
            ok, cur = _try_get(target, path)
            if not ok:
                continue
            want = deserialize_value(snap_ser)
            if not _vals_equal(want, cur):
                set_rna_value(target, path, want)
    props.pending_json = "[]"


# ---------------------------------------------------------------- override ops

def _find_override(scene, ov):
    """-> (pass_item, index) or None."""
    props = getattr(scene, "mp_passes", None)
    if props is None:
        return None
    try:
        needle = ov.as_pointer()
    except Exception:
        return None
    for group in props.groups:
        for pass_item in group.passes:
            for i, item in enumerate(pass_item.overrides):
                try:
                    if item.as_pointer() == needle:
                        return pass_item, i
                except Exception:
                    continue
    return None


def override_remove(scene, ov):
    loc = _find_override(scene, ov)
    if loc is None:
        return False
    pass_item, index = loc
    target = ov.target
    if target is None or not set_rna_value(target, ov.path, override_value(ov, setup=True)):
        _warn()
    pass_item.overrides.remove(index)
    return True


def override_restore(scene, ov):
    try:
        ov.value_json = ov.setup_json
        ov.value_id = ov.setup_id
        target = ov.target
        if target is None or not set_rna_value(target, ov.path, override_value(ov)):
            _warn()
            return False
        return True
    except Exception:
        _warn()
        return False


def override_push_setup(scene, ov):
    try:
        ov.setup_json = ov.value_json
        ov.setup_id = ov.value_id
        return True
    except Exception:
        _warn()
        return False


def override_display(override):
    """(target_str, path_str, value_str) short strings for UI."""
    try:
        target = override.target
        target_str = f"{type(target).__name__}:{target.name}" if target is not None else "<missing>"
    except Exception:
        target_str = "<missing>"
    try:
        path_str = override.path
        if len(path_str) > 48:
            path_str = "..." + path_str[-45:]
    except Exception:
        path_str = ""
    try:
        value = deserialize_value(override.value_json)
        if isinstance(value, bpy.types.ID):
            value_str = value.name
        elif isinstance(value, list):
            value_str = "(" + ", ".join(f"{x:g}" for x in value[:4]) + ")"
        else:
            value_str = str(value)
        if len(value_str) > 24:
            value_str = value_str[:21] + "..."
    except Exception:
        value_str = ""
    return target_str, path_str, value_str


# ---------------------------------------------------------------- depsgraph handler

def _find_tree_owner(tree):
    """Owner ID of an embedded node tree (material.node_tree / world.node_tree)."""
    try:
        for mat in bpy.data.materials:
            if mat.node_tree is not None and _ids_same(mat.node_tree, tree):
                return mat
    except Exception:
        pass
    try:
        for world in bpy.data.worlds:
            if world.node_tree is not None and _ids_same(world.node_tree, tree):
                return world
    except Exception:
        pass
    return None


def _tracked_key(id_):
    """Key to record for a touched ID; embedded node trees rebase to their owner
    (they are not resolvable via bpy.data.node_groups and would duplicate the
    owner's node_tree.* channels)."""
    try:
        if isinstance(id_, bpy.types.NodeTree) and not _is_plumbing(id_):
            try:
                in_groups = _ids_same(bpy.data.node_groups.get(id_.name), id_)
            except Exception:
                in_groups = False
            if not in_groups:
                owner = _find_tree_owner(id_)
                if owner is not None:
                    return id_key(owner)
    except Exception:
        pass
    return id_key(id_)


@persistent
def _on_depsgraph(scene, depsgraph=None):
    try:
        if scene is None or depsgraph is None:
            return
        props = getattr(scene, "mp_passes", None)
        if props is None or not props.active_pass_name or not props.auto_add:
            return
        keys = _pending_keys(scene)
        seen = set(keys)
        dirty = False
        for update in depsgraph.updates:
            try:
                id_ = update.id
                if id_ is None:
                    continue
                k = _tracked_key(id_)
                if k in seen:
                    continue
                seen.add(k)
                keys.append(k)
                dirty = True
                if len(keys) >= 500:
                    break
            except Exception:
                continue
        if dirty:
            props.pending_json = json.dumps(keys[:500])
    except Exception:
        pass


@persistent
def _on_load(scene, _=None):
    """Files saved mid-pass: re-apply every stacked pass and rebuild the
    snapshot (snapshot/pending are runtime state and are not persisted)."""
    try:
        props = getattr(scene, "mp_passes", None)
        if props is None:
            return
        pairs = _stack_pairs(props)
        if not pairs and props.active_pass_name:
            pairs = [(props.active_group_name, props.active_pass_name)]
        resolved = [(group_name, pass_name) for group_name, pass_name in pairs
                    if properties.get_pass(properties.get_group(scene, group_name), pass_name)]
        if not resolved:
            if pairs:
                _set_stack(props, [])
                props.active_group_name = ""
                props.active_pass_name = ""
            return
        _apply_pairs(scene, resolved)
        _set_stack(props, resolved)
        active = properties.active_pass(scene)
        props.snapshot_json = capture_snapshot(scene, active[1] if active else None)
        props.pending_json = "[]"
    except Exception:
        pass


classes = ()


def register():
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    if _on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load)


def unregister():
    handlers = bpy.app.handlers.depsgraph_update_post
    while _on_depsgraph in handlers:
        handlers.remove(_on_depsgraph)
    handlers = bpy.app.handlers.load_post
    while _on_load in handlers:
        handlers.remove(_on_load)
