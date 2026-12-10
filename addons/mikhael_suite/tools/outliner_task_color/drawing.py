"""Outliner task color overlay using Blender's live Outliner tree layout.

Reads Blender 5.3's SpaceOutliner runtime TreeElement list safely via guarded
read-only ctypes access so every visible tagged object row stays tinted whether
selected or deselected, across scrolling, collapsing, filtering, and UI scales.
"""
import ctypes
import sys

import bpy
import gpu
from gpu_extras.batch import batch_for_shader


_PROPERTY = "outliner_task_color"
_SUPPORTED_MODES = {'VIEW_LAYER', 'SCENES', 'ORPHAN_DATA', 'LIBRARIES'}

# Verified against Blender 5.3.0 SDNA & source/blender/editors/space_outliner/
_SPACE_SEARCH_FLAGS_OFFSET = 272
_SPACE_RUNTIME_OFFSET = 296
_SO_SEARCH_RECURSIVE = 1 << 2
_TSE_SOME_ID = 0
_TSE_CLOSED = 1 << 0
_TSE_CHILDSEARCH = 1 << 3
_TE_ICONROW = 1 << 1
_ID_OB = ord('O') | (ord('B') << 8)  # 0x424F
_OL_Y_OFFSET = 2
_MAX_NODES = 25000

_MIN_VALID_ADDR = 0x10000
_MEM_COMMIT = 0x1000
_PAGE_READABLE_MASK = 0xEE
_PAGE_BLOCKED_MASK = 0x101


class _ListBase(ctypes.Structure):
    _fields_ = [
        ("first", ctypes.c_void_p),
        ("last", ctypes.c_void_p),
    ]


class _TreeStoreElem(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_short),
        ("nr", ctypes.c_short),
        ("flag", ctypes.c_short),
        ("used", ctypes.c_short),
        ("id", ctypes.c_void_p),
    ]


class _TreeElement(ctypes.Structure):
    _fields_ = [
        ("next", ctypes.c_void_p),
        ("prev", ctypes.c_void_p),
        ("parent", ctypes.c_void_p),
        ("abstract_element", ctypes.c_void_p),
        ("subtree", _ListBase),
        ("xs", ctypes.c_int),
        ("ys", ctypes.c_int),
        ("store_elem", ctypes.c_void_p),
        ("flag", ctypes.c_int),
        ("index", ctypes.c_short),
        ("idcode", ctypes.c_short),
        ("xend", ctypes.c_short),
        ("name", ctypes.c_char_p),
        ("directdata", ctypes.c_void_p),
    ]


class _SpaceOutlinerRuntime(ctypes.Structure):
    _fields_ = [
        ("tree_display", ctypes.c_void_p),
        ("tree_hash", ctypes.c_void_p),
        ("tree", _ListBase),
    ]


if sys.platform == "win32" and ctypes.sizeof(ctypes.c_void_p) == 8:
    class _MEMORY_BASIC_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BaseAddress", ctypes.c_void_p),
            ("AllocationBase", ctypes.c_void_p),
            ("AllocationProtect", ctypes.c_uint32),
            ("PartitionId", ctypes.c_uint16),
            ("RegionSize", ctypes.c_size_t),
            ("State", ctypes.c_uint32),
            ("Protect", ctypes.c_uint32),
            ("Type", ctypes.c_uint32),
        ]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _VirtualQuery = _kernel32.VirtualQuery
    _VirtualQuery.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_MEMORY_BASIC_INFORMATION),
        ctypes.c_size_t,
    ]
    _VirtualQuery.restype = ctypes.c_size_t
else:
    _MEMORY_BASIC_INFORMATION = None
    _VirtualQuery = None


class _MemoryGuard:
    """Per-frame Win32 VirtualQuery guard with readable-range caching."""

    def __init__(self):
        self._segments = []

    def is_readable(self, addr, size):
        if not addr or addr < _MIN_VALID_ADDR:
            return False
        if size >= 8 and (addr & 7) != 0:
            return False
        end = addr + size
        for seg_start, seg_end in self._segments:
            if seg_start <= addr and end <= seg_end:
                return True
        if _VirtualQuery is None:
            return True
        mbi = _MEMORY_BASIC_INFORMATION()
        if _VirtualQuery(ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)) == 0:
            return False
        if mbi.State != _MEM_COMMIT:
            return False
        if (mbi.Protect & _PAGE_READABLE_MASK) == 0:
            return False
        if (mbi.Protect & _PAGE_BLOCKED_MASK) != 0:
            return False
        base = mbi.BaseAddress or 0
        seg_end = base + mbi.RegionSize
        if end > seg_end:
            return False
        self._segments.append((base, seg_end))
        return True

    def read_struct(self, addr, cls):
        if not self.is_readable(addr, ctypes.sizeof(cls)):
            return None
        return cls.from_address(addr)

    def read_u8(self, addr):
        if not self.is_readable(addr, 1):
            return None
        return ctypes.c_ubyte.from_address(addr).value

    def read_ptr(self, addr):
        if not self.is_readable(addr, ctypes.sizeof(ctypes.c_void_p)):
            return None
        return ctypes.c_void_p.from_address(addr).value or 0


def _tag(obj):
    value = obj.get(_PROPERTY, -1)
    if isinstance(value, bool):
        return None
    return value if isinstance(value, int) and 0 <= value <= 7 else None


def _read_tree_rows(context, space, region, height, tagged_ptrs, scale):
    if bpy.app.version[:2] != (5, 3):
        return [], 0, 0
    guard = _MemoryGuard()
    space_ptr = space.as_pointer()
    search_flags = guard.read_u8(space_ptr + _SPACE_SEARCH_FLAGS_OFFSET)
    rt_ptr = guard.read_ptr(space_ptr + _SPACE_RUNTIME_OFFSET)
    if search_flags is None or not rt_ptr:
        return [], 0, 0

    rt = guard.read_struct(rt_ptr, _SpaceOutlinerRuntime)
    if rt is None or not rt.tree.first:
        return [], 0, 0

    first_te = guard.read_struct(rt.tree.first, _TreeElement)
    last_te = guard.read_struct(rt.tree.last, _TreeElement) if rt.tree.last else None
    if first_te is None or last_te is None:
        return [], 0, 0
    if (first_te.prev or 0) != 0 or (last_te.next or 0) != 0:
        return [], 0, 0

    searching = (search_flags & _SO_SEARCH_RECURSIVE) != 0
    est_row_h = max(10.0, 20.0 * scale)
    try:
        _, view_ymin = region.view2d.region_to_view(0, 0)
        _, view_ymax = region.view2d.region_to_view(0, height)
    except Exception:
        return [], 0, 0

    stack = [rt.tree.first]
    seen = set()
    row_idx = 0
    tagged_rows = []
    onscreen_samples = []
    row_h = None
    top_y = None
    prev_sample = None

    while stack and len(seen) < _MAX_NODES:
        ptr = stack.pop()
        if not ptr or ptr in seen:
            continue
        seen.add(ptr)

        te = guard.read_struct(ptr, _TreeElement)
        if te is None or not te.store_elem:
            continue
        tse = guard.read_struct(te.store_elem, _TreeStoreElem)
        if tse is None:
            continue

        if (te.flag & _TE_ICONROW) == 0:
            if (
                te.ys != 0
                and (view_ymin - 2.0 * est_row_h) <= te.ys <= (view_ymax + est_row_h)
            ):
                sample = (row_idx, te.ys)
                onscreen_samples.append(sample)
                if row_h is None and prev_sample is not None and prev_sample[0] + 1 == row_idx:
                    diff = prev_sample[1] - te.ys
                    if 10 <= diff <= 80:
                        row_h = diff
                        top_y = te.ys + (row_idx + 1) * row_h
                prev_sample = sample

            if (
                tse.type == _TSE_SOME_ID
                and te.idcode == _ID_OB
                and tse.id
                and tse.id in tagged_ptrs
            ):
                tagged_rows.append((row_idx, tagged_ptrs[tse.id]))

            row_idx += 1

        if te.next:
            stack.append(te.next)

        is_open = (
            (tse.flag & _TSE_CLOSED) == 0
            or (searching and (tse.flag & _TSE_CHILDSEARCH) != 0)
        )
        if is_open and te.subtree.first:
            stack.append(te.subtree.first)

    if not tagged_rows:
        return [], 0, 0

    if row_h is None:
        if onscreen_samples and onscreen_samples[0][0] == 0:
            candidate = -onscreen_samples[0][1] - _OL_Y_OFFSET
            if 10 <= candidate <= 80:
                row_h = candidate
        if row_h is None:
            row_h = max(10, int(round(20.0 * scale)))

    if top_y is None:
        if onscreen_samples:
            s_idx, s_ys = onscreen_samples[0]
            top_y = s_ys + (s_idx + 1) * row_h
        else:
            top_y = -_OL_Y_OFFSET

    return tagged_rows, row_h, top_y


def _visible_tag_rows(context, width, height):
    space = getattr(context, "space_data", None)
    region = getattr(context, "region", None)
    if space is None or region is None:
        return []

    tagged_ptrs = {}
    for obj in bpy.data.objects:
        tag = _tag(obj)
        if tag is not None:
            tagged_ptrs[obj.as_pointer()] = tag
    if not tagged_ptrs:
        return []

    prefs = context.preferences.system
    scale = float(prefs.ui_scale) * float(getattr(prefs, "pixel_size", 1.0))
    tagged_rows, row_h, top_y = _read_tree_rows(
        context, space, region, height, tagged_ptrs, scale)
    if not tagged_rows or row_h <= 0:
        return []

    ufac = max(1.0, row_h / 20.0)
    pad_x = max(2.0, round(3.0 * scale))
    x0 = pad_x
    x1 = float(width) - pad_x
    if x1 <= x0:
        return []

    rows = []
    for row_idx, tag in tagged_rows:
        row_y = top_y - (row_idx + 1) * row_h
        try:
            _, py0 = region.view2d.view_to_region(0.0, row_y + ufac, clip=False)
            _, py1 = region.view2d.view_to_region(0.0, row_y + row_h - ufac, clip=False)
        except Exception:
            continue
        if py1 <= 0.0 or py0 >= float(height):
            continue
        bottom = max(0.0, float(py0))
        top = min(float(height), float(py1))
        if top <= bottom:
            continue
        rows.append((bottom, top, tag, x0, x1))
    return rows


def _draw_rect(shader, left, bottom, right, top, rgba):
    vertices = ((left, bottom), (right, bottom), (right, top), (left, top))
    batch = batch_for_shader(
        shader, 'TRIS', {"pos": vertices},
        indices=((0, 1, 2), (0, 2, 3)),
    )
    shader.uniform_float("color", rgba)
    batch.draw(shader)


def draw_outliner_colors():
    context = bpy.context
    space = getattr(context, "space_data", None)
    region = getattr(context, "region", None)
    if space is None or region is None or region.type != 'WINDOW':
        return
    if space.display_mode not in _SUPPORTED_MODES:
        return
    try:
        _vx, _vy, width, height = gpu.state.viewport_get()
        if width < 60 or height < 40:
            return
        rows = _visible_tag_rows(context, width, height)
        if not rows:
            return
        prefs = context.preferences
        colors = prefs.themes[0].collection_color
        scale = float(prefs.system.ui_scale) * float(getattr(prefs.system, "pixel_size", 1.0))
        accent_w = max(3.0, round(3.0 * scale))
        shader = gpu.shader.from_builtin('UNIFORM_COLOR')
        shader.bind()
        gpu.state.blend_set('ALPHA')
        for bottom, top, tag, left, right in rows:
            rgb = tuple(colors[tag].color[:3])
            _draw_rect(shader, left, bottom, right, top, rgb + (0.24,))
            accent_right = min(right, left + accent_w)
            _draw_rect(shader, left, bottom, accent_right, top, rgb + (0.90,))
    except Exception:
        return
    finally:
        gpu.state.blend_set('NONE')
