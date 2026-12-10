"""Outliner colors anchored to Blender's native active-row highlight.

This MVP intentionally paints only the active object and its tagged ancestors.
It uses the same framebuffer/tree-line navigation as Outliner Parent Focus;
names and text measurements are never used to identify rows.
"""
import bpy
import gpu
from gpu_extras.batch import batch_for_shader


_PROPERTY = "outliner_task_color"
_SUPPORTED_MODES = {'VIEW_LAYER', 'SCENES'}


def _bytes(buffer):
    try:
        return memoryview(buffer).cast('B').tobytes()
    except Exception:
        return bytes(buffer)


def _l1_rgb(data, index, target):
    return (
        abs(data[index] / 255.0 - target[0])
        + abs(data[index + 1] / 255.0 - target[1])
        + abs(data[index + 2] / 255.0 - target[2])
    )


def _active_row_span(column, height, target, tolerance=0.14):
    best = None
    best_length = 0
    start = None
    for y in range(height):
        if _l1_rgb(column, y * 4, target) < tolerance:
            if start is None:
                start = y
        elif start is not None:
            if y - start > best_length:
                best_length = y - start
                best = (start, y - 1)
            start = None
    if start is not None and height - start > best_length:
        best_length = height - start
        best = (start, height - 1)
    return best if best is not None and best_length >= 6 else None


def _bar_x_bounds(row, width, target, tolerance=0.16):
    first = None
    last = None
    for x in range(width):
        if _l1_rgb(row, x * 4, target) < tolerance:
            if first is None:
                first = x
            last = x
    if first is None:
        return None
    return max(0, first - 1), min(width, last + 2)


def _row_height(region, scale):
    try:
        _, y0 = region.view2d.view_to_region(0, 0, clip=False)
        _, y1 = region.view2d.view_to_region(0, -20, clip=False)
        measured = abs(int(round(y0 - y1)))
        if 10 <= measured <= 80:
            return measured
    except Exception:
        pass
    return max(16, int(round(20 * scale)))


def _object_chain(active):
    chain = []
    visited = set()
    obj = active
    while obj is not None and obj not in visited:
        chain.append(obj)
        visited.add(obj)
        obj = obj.parent
    return chain


def _tag(obj):
    value = obj.get(_PROPERTY, -1)
    return value if isinstance(value, int) and 0 <= value <= 7 else None


def _tree_line_parents(
    strip, width, height, fill_bottom, fill_top, row_height, scale,
    bar_left, active_rgb, max_ancestors,
):
    """Return immediate-parent-first offsets using native hierarchy lines."""
    if width <= 20 or height <= row_height or row_height <= 4 or max_ancestors <= 0:
        return []
    y_middle = max(0, min(height - 1, (fill_bottom + fill_top) // 2))
    scan_start = min(width - 1, bar_left + max(6, int(round(8 * scale))))
    required = max(5, int(round(6 * scale)))
    non_active = 0
    content_start = width
    for x in range(scan_start, width):
        index = (y_middle * width + x) * 4
        if _l1_rgb(strip, index, active_rgb) >= 0.14:
            non_active += 1
            if non_active >= required:
                content_start = x - required + 1
                break
        else:
            non_active = 0

    line_max = max(scan_start, content_start - max(12, int(round(15 * scale))))
    min_hits = max(3, int(round(4 * scale)))
    raw_columns = []
    for x in range(scan_start, line_max):
        hits = 0
        for y in range(max(0, fill_bottom + 1), min(height, fill_top)):
            index = (y * width + x) * 4
            r = strip[index] / 255.0
            g = strip[index + 1] / 255.0
            b = strip[index + 2] / 255.0
            if abs(r - g) < 0.05 and abs(g - b) < 0.05 and r > 0.27:
                hits += 1
        if hits >= min_hits:
            raw_columns.append(x)
    if not raw_columns:
        return []

    lines = []
    group = [raw_columns[0]]
    for x in raw_columns[1:]:
        if x - group[-1] <= 2:
            group.append(x)
        else:
            lines.append(group[-1])
            group = [x]
    lines.append(group[-1])

    offsets = []
    row_start = 1
    negative_0 = max(2, int(round(4 * scale)))
    negative_1 = max(1, int(round(2 * scale)))
    positive_0 = max(1, int(round(2 * scale)))
    positive_1 = max(3, int(round(6 * scale)))
    icon_0 = max(7, int(round(11 * scale)))
    icon_1 = max(icon_0 + 4, int(round(17 * scale)))
    padding = max(2, int(round(3 * scale)))
    min_pixels = max(8, int(round(12 * scale)))
    background_x = min(width - 1, bar_left + max(3, int(round(4 * scale))))

    for line_x in reversed(lines):
        if len(offsets) >= max_ancestors:
            break
        probes = [
            x for x in (
                list(range(line_x - negative_0, line_x - negative_1 + 1))
                + list(range(line_x + positive_0, line_x + positive_1 + 1))
                + list(range(line_x + icon_0, line_x + icon_1 + 1))
            ) if 0 <= x < width
        ]
        if not probes:
            continue
        found = None
        offset = row_start
        while True:
            row_0 = offset * row_height
            row_1 = row_0 + row_height
            if row_1 > height:
                break
            middle = min(height - 1, (row_0 + row_1) // 2)
            index = (middle * width + background_x) * 4
            background = tuple(strip[index + channel] / 255.0 for channel in range(3))
            non_background = 0
            for y in range(row_0 + padding, max(row_0 + padding + 1, row_1 - padding)):
                for x in probes:
                    if _l1_rgb(strip, (y * width + x) * 4, background) > 0.16:
                        non_background += 1
            if non_background >= min_pixels:
                found = offset
                break
            offset += 1
        if found is None:
            break
        offsets.append(found)
        row_start = found + 1
    return offsets


def _visible_tag_rows(context, framebuffer, vx, vy, width, height, scale):
    active = context.view_layer.objects.active
    if active is None or active not in context.selected_objects:
        return []
    chain = _object_chain(active)
    if not any(_tag(obj) is not None for obj in chain):
        return []

    theme = context.preferences.themes[0].outliner
    x_column = min(width - 1, max(1, int(round(8 * scale))))
    column = _bytes(framebuffer.read_color(vx + x_column, vy, 1, height, 4, 0, 'UBYTE'))
    match_rgb = tuple(theme.active)
    span = _active_row_span(column, height, match_rgb)
    if span is None:
        match_rgb = tuple(theme.selected_highlight)
        span = _active_row_span(column, height, match_rgb)
    if span is None:
        return []

    fill_bottom, fill_top = span
    bottom = max(0, fill_bottom - 1)
    top = min(height - 1, fill_top + 1)
    middle = (fill_bottom + fill_top) // 2
    row = _bytes(framebuffer.read_color(vx, vy + middle, width, 1, 4, 0, 'UBYTE'))
    bounds = _bar_x_bounds(row, width, match_rgb)
    if bounds is None:
        return []
    bar_left, bar_right = bounds
    row_height = _row_height(context.region, scale)

    offsets = []
    if len(chain) > 1:
        strip_width = min(width, int(round(360 * scale)))
        strip_height = height - bottom
        if strip_height > row_height:
            strip = _bytes(framebuffer.read_color(
                vx, vy + bottom, strip_width, strip_height, 4, 0, 'UBYTE'))
            offsets = _tree_line_parents(
                strip, strip_width, strip_height,
                fill_bottom - bottom, fill_top - bottom,
                row_height, scale, bar_left, match_rgb, len(chain) - 1)

    rows = []
    if _tag(active) is not None:
        rows.append((bottom, top + 1, _tag(active), bar_left, bar_right))
    for obj, offset in zip(chain[1:], offsets):
        tag = _tag(obj)
        if tag is not None:
            rows.append((bottom + offset * row_height,
                         top + offset * row_height + 1,
                         tag, bar_left, bar_right))
    return rows


def draw_outliner_colors():
    context = bpy.context
    space = getattr(context, "space_data", None)
    region = getattr(context, "region", None)
    if space is None or region is None or region.type != 'WINDOW':
        return
    if space.display_mode not in _SUPPORTED_MODES:
        return
    try:
        vx, vy, width, height = gpu.state.viewport_get()
        if width < 60 or height < 40:
            return
        framebuffer = gpu.state.active_framebuffer_get()
        scale = context.preferences.system.ui_scale
        rows = _visible_tag_rows(
            context, framebuffer, vx, vy, width, height, scale)
        if not rows:
            return
        colors = context.preferences.themes[0].collection_color
        shader = gpu.shader.from_builtin('UNIFORM_COLOR')
        gpu.state.blend_set('ALPHA')
        for bottom, top, tag, left, right in rows:
            if bottom >= height or top <= 0:
                continue
            bottom = max(0, bottom)
            top = min(height, top)
            rgba = tuple(colors[tag].color[:3]) + (0.26,)
            vertices = ((left, bottom), (right, bottom),
                        (right, top), (left, top))
            batch = batch_for_shader(
                shader, 'TRIS', {"pos": vertices},
                indices=((0, 1, 2), (0, 2, 3)))
            shader.bind()
            shader.uniform_float("color", rgba)
            batch.draw(shader)
    except Exception:
        return
    finally:
        gpu.state.blend_set('NONE')
