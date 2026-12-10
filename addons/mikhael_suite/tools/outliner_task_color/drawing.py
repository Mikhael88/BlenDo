"""Conservative stock-Blender Outliner overlay.

Blender does not expose Outliner tree rows to Python. The overlay identifies
rows by their visible text width and only draws when every matching object has
the same task color. Unsupported or ambiguous rows are left untouched.
"""
import math

import blf
import bpy
import gpu
from gpu_extras.batch import batch_for_shader


_PROPERTY = "outliner_task_color"
_SUPPORTED_MODES = {'VIEW_LAYER', 'SCENES'}


def _bytes(buffer):
    return memoryview(buffer).cast('B').tobytes()


def _pixel(data, width, x, y):
    index = (y * width + x) * 4
    return tuple(value / 255.0 for value in data[index:index + 3])


def _distance(rgb, other):
    return max(abs(rgb[0] - other[0]), abs(rgb[1] - other[1]),
               abs(rgb[2] - other[2]))


def _ink_columns(data, width, y0, y1, background, x0, x1):
    result = []
    for x in range(max(0, x0), min(width, x1)):
        active = False
        for y in range(y0, y1):
            if _distance(_pixel(data, width, x, y), background) > 0.10:
                active = True
                break
        result.append(active)
    return result


def _runs(columns, start, gap):
    """Return inclusive runs, joining antialias gaps inside one icon."""
    runs = []
    run_start = None
    last_ink = 0
    for offset, active in enumerate(columns):
        x = start + offset
        if active:
            if run_start is None:
                run_start = x
            elif x - last_ink > gap + 1:
                runs.append((run_start, last_ink))
                run_start = x
            last_ink = x
    if run_start is not None:
        runs.append((run_start, last_ink))
    return runs


def _measure_label(data, width, y0, y1, background, expected_x):
    columns = _ink_columns(data, width, y0, y1, background,
                           expected_x - 2, width)
    first = None
    last = None
    blank = 0
    for offset, active in enumerate(columns):
        x = expected_x - 2 + offset
        if active:
            if first is None and x > expected_x + 5:
                break
            if first is None:
                first = x
            last = x
            blank = 0
        elif first is not None:
            blank += 1
            if blank >= 10:
                break
    return None if first is None else last - first + 1


def _row_height(region, scale):
    try:
        _, y0 = region.view2d.view_to_region(0, 0, clip=False)
        _, y1 = region.view2d.view_to_region(0, -20, clip=False)
        measured = abs(int(round(y0 - y1)))
        if 10 <= measured <= 80:
            origin = int(round(y0))
            return origin, measured
    except Exception:
        pass
    return region.height - int(round(26 * scale)), max(16, int(round(20 * scale)))


def _name_widths(scale):
    # Outliner tree labels use Blender's 11-point widget font.
    blf.size(0, max(8.0, 11.0 * scale))
    objects = [(obj, float(blf.dimensions(0, obj.name)[0]))
               for obj in bpy.data.objects]
    non_objects = [(item.name, float(blf.dimensions(0, item.name)[0]))
                   for item in bpy.data.collections]
    return objects, non_objects


def _row_color(measured_width, objects, non_objects):
    tolerance = max(4.0, measured_width * 0.055)
    matches = [obj for obj, width in objects
               if abs(width - measured_width) <= tolerance]
    if not matches:
        return None
    # Prefer errors on the safe side if a collection label is indistinguishable.
    if any(abs(width - measured_width) <= tolerance
           for _name, width in non_objects):
        return None
    tags = {obj.get(_PROPERTY, -1) for obj in matches}
    if len(tags) != 1:
        return None
    tag = tags.pop()
    return tag if isinstance(tag, int) and 0 <= tag <= 7 else None


def _visible_tag_rows(context, data, width, height, scale):
    region = context.region
    origin, row_h = _row_height(region, scale)
    if origin <= 0 or row_h <= 0:
        return []
    objects, non_objects = _name_widths(scale)
    results = []
    # View2D's origin tracks scrolling, retaining the tree's row alignment.
    first_index = math.floor((origin - height) / row_h) - 1
    last_index = math.ceil(origin / row_h) + 1
    icon_gap = max(1, int(round(2 * scale)))
    label_offset = max(12, int(round(20 * scale)))
    icon_end_offset = max(3, int(round(4 * scale)))
    for index in range(first_index, last_index + 1):
        top = origin - index * row_h
        bottom = top - row_h
        if bottom >= height or top <= 0:
            continue
        y0 = max(0, bottom + max(3, int(round(4 * scale))))
        y1 = min(height, top - max(2, int(round(3 * scale))))
        if y1 - y0 < 7:
            continue
        middle = min(height - 1, max(0, (top + bottom) // 2))
        background = _pixel(data, width, 0, middle)
        center_ink = _ink_columns(data, width, middle, middle + 1,
                                  background, 0, width)
        possible_offsets = set()
        for start, end in _runs(center_ink, 0, icon_gap):
            if end - start + 1 < max(5, int(round(5 * scale))):
                continue
            possible_offsets.add(start + label_offset)
            possible_offsets.add(end + icon_end_offset)
        tags = set()
        for label_x in sorted(possible_offsets):
            measured = _measure_label(data, width, y0, y1, background, label_x)
            if measured is None:
                continue
            tag = _row_color(measured, objects, non_objects)
            if tag is not None:
                tags.add(tag)
        if len(tags) == 1:
            results.append((bottom + 1, top, tags.pop()))
    return results


def draw_outliner_colors():
    context = bpy.context
    space = getattr(context, "space_data", None)
    region = getattr(context, "region", None)
    if space is None or region is None or region.type != 'WINDOW':
        return
    if space.display_mode not in _SUPPORTED_MODES:
        return
    if not any(isinstance(obj.get(_PROPERTY), int) and
               0 <= obj[_PROPERTY] <= 7 for obj in bpy.data.objects):
        return
    try:
        vx, vy, width, height = gpu.state.viewport_get()
        if width < 60 or height < 40:
            return
        framebuffer = gpu.state.active_framebuffer_get()
        raw = framebuffer.read_color(vx, vy, width, height, 4, 0, 'UBYTE')
        data = _bytes(raw)
        scale = context.preferences.system.ui_scale
        rows = _visible_tag_rows(context, data, width, height, scale)
        if not rows:
            return
        colors = context.preferences.themes[0].collection_color
        shader = gpu.shader.from_builtin('UNIFORM_COLOR')
        gpu.state.blend_set('ALPHA')
        for bottom, top, tag in rows:
            rgba = tuple(colors[tag].color[:3]) + (0.26,)
            x0 = 1.0
            x1 = float(width - max(2, int(round(2 * scale))))
            verts = ((x0, bottom), (x1, bottom), (x1, top), (x0, top))
            batch = batch_for_shader(shader, 'TRIS', {"pos": verts},
                                     indices=((0, 1, 2), (0, 2, 3)))
            shader.bind()
            shader.uniform_float("color", rgba)
            batch.draw(shader)
    except Exception:
        # Drawing must never make the Outliner unusable on an unrecognised layout.
        return
    finally:
        gpu.state.blend_set('NONE')
