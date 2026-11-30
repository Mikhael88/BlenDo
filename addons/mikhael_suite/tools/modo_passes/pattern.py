"""Output-filename pattern resolver for modo_passes.

Pure Python on purpose (no ``bpy`` import) so the resolver can be unit tested
outside Blender.

Python-style tokens (``str.format`` syntax; ``frame`` accepts any int format
spec)::

    {pass} {group} {output} {scene} {camera} {frame} {frame:04d}

MODO-style tokens (case insensitive)::

    <pass> <group> <output> <scene> <camera> <none> <F...>

``<FFFF>`` zero-pads the frame to the number of ``F`` characters. ``<none>``
expands to an empty string.

``[...]`` marks an optional section. The whole section (and one duplicated
separator at the junction) is dropped when any token inside it resolves empty.
A MODO token that this resolver does not know (e.g. ``<LR>``) counts as empty
inside an optional section, which is how MODO's stereo placeholders behave when
stereo is off; outside ``[...]`` unknown tokens are left untouched.
"""

import re

classes = ()


def register():
    """No bpy classes: nothing to register."""


def unregister():
    """No bpy classes: nothing to unregister."""


_MODULE_TOKENS = ("pass", "group", "output", "scene", "camera")
_JOIN_SEPARATORS = "_-."

_HASHES = "####"

_MODO_ANY = re.compile(r"<([A-Za-z][A-Za-z0-9_]*)>")
_MODO_FRAME = re.compile(r"<(F+)>", re.IGNORECASE)
_PY_TOKEN = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)(?::([^{}]*))?\}")
_DIGIT_RUN = re.compile(r"\d+")
_SPACE_RUN = re.compile(r"\s+")
_INVALID_CHARS = re.compile(r"""[\\/:*?"<>|]""")

# Placeholders for escaped ``{{`` / ``}}`` so they survive token substitution.
_LBRACE = "\x00mp-lbrace\x00"
_RBRACE = "\x00mp-rbrace\x00"


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------


def resolve(pattern, *, pass_name="", group_name="", output="", scene_name="",
            camera_name="", frame=1):
    """Expand a filename pattern into a concrete string."""
    values = _values(pass_name, group_name, output, scene_name, camera_name)
    return _resolve(pattern, values, _to_int(frame), False)


def sanitize(name):
    """Replace path-hostile characters and whitespace runs with ``_``."""
    text = _text(name)
    text = _SPACE_RUN.sub("_", text)
    return _INVALID_CHARS.sub("_", text)


def frame_to_hashes(resolved):
    """Replace the frame's digit run in an already resolved name with ``####``."""
    text = _text(resolved)
    runs = [m for m in _DIGIT_RUN.finditer(text) if len(m.group(0)) > 1]
    if not runs:
        runs = list(_DIGIT_RUN.finditer(text))
    if not runs:
        return text
    match = runs[-1]
    return text[: match.start()] + _HASHES + text[match.end():]


def for_file_output(pattern, **kw):
    """Resolve ``pattern`` with ``####`` where the frame number would go."""
    frame = _to_int(kw.get("frame", 1))
    values = _values(
        kw.get("pass_name", ""), kw.get("group_name", ""), kw.get("output", ""),
        kw.get("scene_name", ""), kw.get("camera_name", ""),
    )
    return _resolve(pattern, values, frame, True)


# ---------------------------------------------------------------------------
# internals
# ---------------------------------------------------------------------------


def _text(value):
    return "" if value is None else str(value)


def _to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return 1


def _values(pass_name, group_name, output, scene_name, camera_name):
    return {
        "pass": _text(pass_name),
        "group": _text(group_name),
        "output": _text(output),
        "scene": _text(scene_name),
        "camera": _text(camera_name),
    }


def _resolve(pattern, values, frame, hashes):
    text = _text(pattern).replace("{{", _LBRACE).replace("}}", _RBRACE)
    text = _resolve_optional(text, values, frame)
    text = _resolve_modo(text, values, frame, hashes)
    text = _resolve_python(text, values, frame, hashes)
    return text.replace(_LBRACE, "{").replace(_RBRACE, "}")


def _resolve_optional(text, values, frame):
    """Collapse the innermost ``[...]`` section, then repeat."""
    for _ in range(256):
        end = text.find("]")
        if end < 0:
            break
        start = text.rfind("[", 0, end)
        if start < 0:
            break
        inner = text[start + 1:end]
        before, after = text[:start], text[end + 1:]
        if _section_is_empty(inner, values):
            if (before and after and before[-1] in _JOIN_SEPARATORS
                    and before[-1] == after[0]):
                text = before[:-1] + after
            else:
                text = before + after
        else:
            text = before + _resolve_plain(inner, values, frame) + after
    return text


def _resolve_plain(text, values, frame):
    return _resolve_python(_resolve_modo(text, values, frame, False),
                           values, frame, False)


def _section_is_empty(inner, values):
    for match in _MODO_ANY.finditer(inner):
        if _MODO_FRAME.fullmatch(match.group(0)):
            continue
        key = match.group(1).lower()
        if key == "none":
            return True
        if key in _MODULE_TOKENS:
            if not values.get(key):
                return True
        else:
            # Unknown MODO token (e.g. <LR>) resolves empty.
            return True
    for match in _PY_TOKEN.finditer(inner):
        key = match.group(1).lower()
        if key == "frame":
            continue
        if key in values and not values[key]:
            return True
    return False


def _resolve_modo(text, values, frame, hashes):
    def _frame_sub(match):
        width = len(match.group(1))
        return "#" * width if hashes else str(frame).zfill(width)

    text = _MODO_FRAME.sub(_frame_sub, text)

    def _token_sub(match):
        key = match.group(1).lower()
        if key == "none":
            return ""
        if key in _MODULE_TOKENS:
            return values.get(key, "")
        return match.group(0)

    return _MODO_ANY.sub(_token_sub, text)


def _resolve_python(text, values, frame, hashes):
    def _sub(match):
        key = match.group(1).lower()
        spec = match.group(2)
        if key == "frame":
            if hashes:
                return "#" * (_spec_width(spec) or len(_HASHES))
            return _format_frame(frame, spec)
        if key not in values:
            return match.group(0)
        value = values[key]
        if not spec:
            return value
        try:
            return format(value, spec)
        except (TypeError, ValueError):
            return value

    return _PY_TOKEN.sub(_sub, text)


def _format_frame(frame, spec):
    if not spec:
        return str(frame)
    try:
        return format(frame, spec)
    except (TypeError, ValueError):
        return str(frame).zfill(_spec_width(spec) or 1)


def _spec_width(spec):
    if not spec:
        return 0
    match = re.search(r"(\d+)", spec)
    return int(match.group(1)) if match else 0
