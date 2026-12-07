bl_info = {
    "name": "Outliner Parent Focus",
    "author": "Michele Faccoli",
    "version": (0, 2, 1),
    "blender": (5, 0, 0),
    "location": "Outliner > Header",
    "description": (
        "Auto-expands parent hierarchies in the Outliner, optionally isolates "
        "all selected objects inside their parents, and tints the parent row "
        "red directly inside the Outliner."
    ),
    "category": "Interface",
}

import bpy
import gpu
from bpy.app.handlers import persistent
from gpu_extras.batch import batch_for_shader


_SUPPORTED_DISPLAY_MODES = {'VIEW_LAYER', 'SCENES'}
_DEFAULT_OPACITY = 1.0
_DEFAULT_CUSTOM_COLOR = (0.65, 0.16, 0.16)

_STATE = {
    "saved_expand": {},
    "saved_filter": {},
    "last_applied_filter": {},
    "last_applied_state": {},
    "last_sig": None,
    "timer_pending": False,
    "draw_handle": None,
}


# --------------------------------------------------------------------------- #
# Preferences
# --------------------------------------------------------------------------- #
class OUTLINER_PF_Preferences(bpy.types.AddonPreferences):
    """Preferences for Outliner Parent Focus."""

    bl_idname = __name__

    highlight_opacity: bpy.props.FloatProperty(
        name="Highlight Intensity",
        description="Intensity of the red highlight on the parent row in the Outliner",
        default=_DEFAULT_OPACITY,
        min=0.2,
        max=1.0,
        subtype='FACTOR',
    )
    use_custom_color: bpy.props.BoolProperty(
        name="Custom Red Color",
        description="Use a custom color instead of the theme-derived intensity",
        default=False,
    )
    custom_color: bpy.props.FloatVectorProperty(
        name="Red Color",
        subtype='COLOR',
        size=3,
        min=0.0,
        max=1.0,
        default=_DEFAULT_CUSTOM_COLOR,
    )

    def draw(self, _context):
        layout = self.layout
        layout.prop(self, "highlight_opacity")
        layout.prop(self, "use_custom_color")
        if self.use_custom_color:
            layout.prop(self, "custom_color")


# --------------------------------------------------------------------------- #
# Pure Selection & Color Helpers
# --------------------------------------------------------------------------- #
def _get_addon_prefs(context):
    """Return addon preferences if available, else None."""
    if context is None or not getattr(context, "preferences", None):
        return None
    addon = context.preferences.addons.get(__name__)
    return addon.preferences if addon is not None else None


def _get_selected_target(context):
    """Return (target_obj, selected_objects) checking real selection first."""
    if context is None:
        return (None, [])
    sel = list(getattr(context, "selected_objects", ()) or ())
    if not sel:
        return (None, [])

    view_layer = getattr(context, "view_layer", None)
    active = view_layer.objects.active if view_layer is not None else None
    if active is not None:
        try:
            if active.select_get():
                return (active, sel)
        except Exception:
            pass
    return (sel[0], sel)


def _get_ancestor_chain(obj):
    """Return [root, ..., immediate_parent] for obj with cycle protection."""
    if obj is None:
        return []
    chain = []
    visited = {obj}
    cur = getattr(obj, "parent", None)
    while cur is not None and cur not in visited:
        visited.add(cur)
        chain.append(cur)
        cur = getattr(cur, "parent", None)
    chain.reverse()
    return chain


def _compute_parent_target_rgb(context):
    """Compute theme-matched red RGB (same S/V as theme active) and opacity."""
    prefs = _get_addon_prefs(context)
    opacity = prefs.highlight_opacity if prefs is not None else _DEFAULT_OPACITY
    use_custom = prefs.use_custom_color if prefs is not None else False

    if use_custom and prefs is not None:
        r, g, b = tuple(prefs.custom_color)
    else:
        r, g, b = _DEFAULT_CUSTOM_COLOR
        if context is not None and getattr(context, "preferences", None):
            themes = context.preferences.themes
            if themes:
                theme_col = themes[0].outliner.active.copy()
                # Shift hue to red while keeping the theme's active saturation & value.
                theme_col.h = 0.0
                r, g, b = theme_col.r, theme_col.g, theme_col.b

    return ((float(r), float(g), float(b)), float(opacity))


def _compute_parent_highlight_rgba(context):
    """Compute (fill_rgba, border_rgba) for theme-matched red highlight."""
    (r, g, b), opacity = _compute_parent_target_rgb(context)
    fill_rgba = (r, g, b, opacity)
    border_rgba = (
        min(1.0, r * 1.4 + 0.1),
        min(1.0, g * 1.15),
        min(1.0, b * 1.15),
        min(1.0, opacity),
    )
    return (fill_rgba, border_rgba)


# --------------------------------------------------------------------------- #
# Pure Framebuffer Row & Hierarchy Detection Helpers
# --------------------------------------------------------------------------- #
def _buffer_to_bytes(buf):
    """Convert a GPU UBYTE Buffer to raw bytes safely."""
    try:
        return memoryview(buf).cast('B').tobytes()
    except Exception:
        return bytes(buf)


def _l1_rgb(buf_bytes, idx, target_rgb):
    """Normalized L1 RGB distance between pixel at byte index and target_rgb."""
    r = buf_bytes[idx] / 255.0
    g = buf_bytes[idx + 1] / 255.0
    b = buf_bytes[idx + 2] / 255.0
    return abs(r - target_rgb[0]) + abs(g - target_rgb[1]) + abs(b - target_rgb[2])


def _find_active_row_span(col_bytes, height, target_rgb, tol=0.14):
    """Find longest contiguous vertical pixel span (y_bot, y_top) matching target_rgb."""
    best = None
    best_len = 0
    cur_start = None
    for y in range(height):
        if _l1_rgb(col_bytes, y * 4, target_rgb) < tol:
            if cur_start is None:
                cur_start = y
        else:
            if cur_start is not None:
                span_len = y - cur_start
                if span_len > best_len:
                    best_len = span_len
                    best = (cur_start, y - 1)
                cur_start = None
    if cur_start is not None:
        span_len = height - cur_start
        if span_len > best_len:
            best = (cur_start, height - 1)
    return best if (best is not None and best_len >= 6) else None


def _find_bar_x_bounds(row_bytes, width, target_rgb, tol=0.16):
    """Find (x_left, x_right) of Blender's native highlight bar from a fill row."""
    x_first = None
    x_last = None
    for x in range(width):
        if _l1_rgb(row_bytes, x * 4, target_rgb) < tol:
            if x_first is None:
                x_first = x
            x_last = x
    if x_first is None or x_last is None:
        return (0, width)
    return (max(0, x_first - 1), min(width, x_last + 2))


def _find_tree_lines_and_parents(
    strip_bytes,
    strip_w,
    strip_h,
    y_fill_bot_rel,
    y_fill_top_rel,
    row_h,
    ui_scale,
    x_bar_left,
    active_rgb,
    max_ancestors,
):
    """Trace hierarchy dashed lines upward from active row to locate parent row offsets."""
    if strip_w <= 20 or strip_h <= row_h or row_h <= 4 or max_ancestors <= 0:
        return []

    y_mid_rel = max(0, min(strip_h - 1, (y_fill_bot_rel + y_fill_top_rel) // 2))
    x_scan_start = min(strip_w - 1, x_bar_left + max(6, int(round(8 * ui_scale))))

    # Locate where active child's disclosure triangle / icon / label begins.
    run_req = max(5, int(round(6 * ui_scale)))
    non_active_run = 0
    x_content_start = strip_w
    for x in range(x_scan_start, strip_w):
        idx = (y_mid_rel * strip_w + x) * 4
        if _l1_rgb(strip_bytes, idx, active_rgb) >= 0.14:
            non_active_run += 1
            if non_active_run >= run_req:
                x_content_start = x - run_req + 1
                break
        else:
            non_active_run = 0

    # Find vertical neutral-grey tree line columns left of the child's chevron/icon.
    x_line_max = max(x_scan_start, x_content_start - max(12, int(round(15 * ui_scale))))
    min_hits = max(3, int(round(4 * ui_scale)))
    raw_cols = []
    for x in range(x_scan_start, x_line_max):
        hits = 0
        for y in range(max(0, y_fill_bot_rel + 1), min(strip_h, y_fill_top_rel)):
            idx = (y * strip_w + x) * 4
            r = strip_bytes[idx] / 255.0
            g = strip_bytes[idx + 1] / 255.0
            b = strip_bytes[idx + 2] / 255.0
            if abs(r - g) < 0.05 and abs(g - b) < 0.05 and r > 0.27:
                hits += 1
        if hits >= min_hits:
            raw_cols.append(x)

    if not raw_cols:
        return []

    # Collapse 1-2px adjacent columns belonging to the same vertical dashed line.
    tree_lines = []
    group = [raw_cols[0]]
    for x in raw_cols[1:]:
        if x - group[-1] <= 2:
            group.append(x)
        else:
            tree_lines.append(group[-1])
            group = [x]
    tree_lines.append(group[-1])

    # Walk upward row by row; each tree line from right to left matches one ancestor level.
    # On child/sibling rows, x_line only has the 1px vertical dashed line and any child
    # chevron starts at ~+20*ui_scale. The parent's own 'v' chevron wings ([-4..-2], [+2..+6])
    # and left icon ([+11..+17]) sit strictly inside this band, so child rows score ~0.
    offsets = []
    row_start = 1
    w_neg0 = max(2, int(round(4 * ui_scale)))
    w_neg1 = max(1, int(round(2 * ui_scale)))
    w_pos0 = max(1, int(round(2 * ui_scale)))
    w_pos1 = max(3, int(round(6 * ui_scale)))
    icon_dx0 = max(7, int(round(11 * ui_scale)))
    icon_dx1 = max(icon_dx0 + 4, int(round(17 * ui_scale)))
    y_pad = max(2, int(round(3 * ui_scale)))
    min_parent_px = max(8, int(round(12 * ui_scale)))
    bg_sample_x = min(strip_w - 1, x_bar_left + max(3, int(round(4 * ui_scale))))

    for line_idx in range(len(tree_lines) - 1, -1, -1):
        if len(offsets) >= max_ancestors:
            break
        x_line = tree_lines[line_idx]
        probe_xs = [
            x
            for x in (
                list(range(x_line - w_neg0, x_line - w_neg1 + 1))
                + list(range(x_line + w_pos0, x_line + w_pos1 + 1))
                + list(range(x_line + icon_dx0, x_line + icon_dx1 + 1))
            )
            if 0 <= x < strip_w
        ]
        if not probe_xs:
            continue

        found_r = None
        r_offset = row_start
        while True:
            ry0 = r_offset * row_h
            ry1 = ry0 + row_h
            if ry1 > strip_h:
                break
            ry_mid = min(strip_h - 1, (ry0 + ry1) // 2)
            bg_idx = (ry_mid * strip_w + bg_sample_x) * 4
            row_bg = (
                strip_bytes[bg_idx] / 255.0,
                strip_bytes[bg_idx + 1] / 255.0,
                strip_bytes[bg_idx + 2] / 255.0,
            )
            non_bg = 0
            for y in range(ry0 + y_pad, max(ry0 + y_pad + 1, ry1 - y_pad)):
                row_base = y * strip_w
                for x in probe_xs:
                    if _l1_rgb(strip_bytes, (row_base + x) * 4, row_bg) > 0.16:
                        non_bg += 1
            if non_bg >= min_parent_px:
                found_r = r_offset
                break
            r_offset += 1

        if found_r is None:
            break
        offsets.append(found_r)
        row_start = found_r + 1

    return offsets


# --------------------------------------------------------------------------- #
# Outliner Sync
# --------------------------------------------------------------------------- #
def _iter_outliner_spaces():
    """Yield (area, space) for all View Layer / Scenes Outliners across windows."""
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    for window in wm.windows:
        screen = window.screen
        if screen is None:
            continue
        for area in screen.areas:
            if area.type != 'OUTLINER':
                continue
            space = area.spaces.active
            if space is not None and space.display_mode in _SUPPORTED_DISPLAY_MODES:
                yield (area, space)


def _restore_expand_for_space(space, ptr):
    """Restore saved auto-expand settings for an Outliner space if present."""
    saved = _STATE["saved_expand"].pop(ptr, None)
    if saved is not None:
        space.use_sync_select, space.scroll_to_active, space.expand_on_focus = saved


def _restore_filter_for_space(space, ptr):
    """Restore saved search filter settings for an Outliner space if present."""
    saved = _STATE["saved_filter"].pop(ptr, None)
    last_applied = _STATE["last_applied_filter"].pop(ptr, None)
    last_state = _STATE["last_applied_state"].pop(ptr, None)
    if saved is not None:
        (
            space.filter_text,
            space.use_filter_complete,
            space.use_filter_case_sensitive,
            space.filter_state,
        ) = saved
    else:
        if last_applied is not None and space.filter_text == last_applied:
            space.filter_text = ""
        if last_state is not None and space.filter_state == 'SELECTED':
            space.filter_state = 'ALL'


def _sync_outliners(force=False):
    """Apply or restore Outliner auto-expand and isolation settings."""
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return

    auto_expand = bool(getattr(wm, "opf_auto_expand", False))
    isolate = bool(getattr(wm, "opf_isolate_selected", False))
    target, sel = _get_selected_target(bpy.context)

    for area, space in _iter_outliner_spaces():
        ptr = space.as_pointer()

        if auto_expand:
            if ptr not in _STATE["saved_expand"]:
                _STATE["saved_expand"][ptr] = (
                    space.use_sync_select,
                    space.scroll_to_active,
                    space.expand_on_focus,
                )
            space.use_sync_select = True
            space.scroll_to_active = True
            space.expand_on_focus = True
        else:
            _restore_expand_for_space(space, ptr)

        if isolate:
            if target is not None:
                multi = len(sel) >= 2
                last_applied = _STATE["last_applied_filter"].get(ptr)
                user_modified = (
                    last_applied is not None
                    and space.filter_text != last_applied
                    and space.filter_text != ""
                )
                if not (user_modified and not force):
                    if ptr not in _STATE["saved_filter"]:
                        _STATE["saved_filter"][ptr] = (
                            space.filter_text,
                            space.use_filter_complete,
                            space.use_filter_case_sensitive,
                            space.filter_state,
                        )
                    if multi:
                        # Remove our exact-name filter (if we applied it) and
                        # show ALL selected objects via the state filter.
                        if last_applied is not None and space.filter_text == last_applied:
                            space.filter_text = ""
                            _STATE["last_applied_filter"].pop(ptr, None)
                        space.filter_state = 'SELECTED'
                        _STATE["last_applied_state"][ptr] = True
                    else:
                        if (
                            _STATE["last_applied_state"].pop(ptr, None)
                            and space.filter_state == 'SELECTED'
                        ):
                            space.filter_state = _STATE["saved_filter"][ptr][3]
                        space.use_filter_complete = True
                        space.use_filter_case_sensitive = True
                        space.filter_text = target.name
                        _STATE["last_applied_filter"][ptr] = target.name
            else:
                _restore_filter_for_space(space, ptr)
        else:
            _restore_filter_for_space(space, ptr)

        area.tag_redraw()


def _on_toggle_change(_self, _context):
    """Immediately re-sync Outliners when header toggles change."""
    _sync_outliners(force=True)


def _deferred_sync():
    """One-shot timer callback coalescing depsgraph selection changes."""
    _STATE["timer_pending"] = False
    _sync_outliners(force=False)
    return None


def _depsgraph_handler(_scene, _depsgraph):
    """Detect selection/active changes and schedule a deferred Outliner sync."""
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    if not (
        getattr(wm, "opf_auto_expand", False)
        or getattr(wm, "opf_isolate_selected", False)
        or getattr(wm, "opf_parent_highlight", False)
    ):
        return

    target, sel = _get_selected_target(bpy.context)
    sig = (target.name if target is not None else None, tuple(o.name for o in sel))
    if sig == _STATE["last_sig"]:
        return

    _STATE["last_sig"] = sig
    if not _STATE["timer_pending"]:
        _STATE["timer_pending"] = True
        bpy.app.timers.register(_deferred_sync, first_interval=0.0)


@persistent
def _load_post_handler(_dummy):
    """Reset cached state on file load and schedule Outliner sync."""
    _STATE["saved_expand"].clear()
    _STATE["saved_filter"].clear()
    _STATE["last_applied_filter"].clear()
    _STATE["last_applied_state"].clear()
    _STATE["last_sig"] = None
    if not _STATE["timer_pending"]:
        _STATE["timer_pending"] = True
        bpy.app.timers.register(_deferred_sync, first_interval=0.0)


# --------------------------------------------------------------------------- #
# GPU In-Row Parent Highlight Draw Handler
# --------------------------------------------------------------------------- #
def _get_outliner_row_height(region, ui_scale):
    """Measure exact pixel row height via Outliner View2D."""
    try:
        _, y0 = region.view2d.view_to_region(0, 0, clip=False)
        _, y1 = region.view2d.view_to_region(0, -20, clip=False)
        measured = abs(int(round(y0 - y1)))
        if 10 <= measured <= 80:
            return measured
    except Exception:
        pass
    return max(16, int(round(20 * ui_scale)))


def _draw_quad_and_border(shader, x0, y0, x1, y1, bg_rgb, target_rgb, scale, is_dark):
    """Tint a native Outliner row red without hiding text/icons, plus a 1px border."""
    verts = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
    fill_batch = batch_for_shader(
        shader,
        'TRIS',
        {"pos": verts},
        indices=((0, 1, 2), (0, 2, 3)),
    )
    shader.bind()
    if is_dark:
        dr = max(0.0, target_rgb[0] - bg_rgb[0]) * scale
        dg = max(0.0, target_rgb[1] - bg_rgb[1]) * scale
        db = max(0.0, target_rgb[2] - bg_rgb[2]) * scale
        gpu.state.blend_set('ADDITIVE')
        shader.uniform_float("color", (dr, dg, db, 1.0))
    else:
        gpu.state.blend_set('ALPHA')
        shader.uniform_float("color", (target_rgb[0], target_rgb[1], target_rgb[2], 0.35 * scale))
    fill_batch.draw(shader)

    border_verts = (
        (x0 + 0.5, y0 + 0.5),
        (x1 - 0.5, y0 + 0.5),
        (x1 - 0.5, y1 - 0.5),
        (x0 + 0.5, y1 - 0.5),
    )
    border_batch = batch_for_shader(shader, 'LINE_LOOP', {"pos": border_verts})
    gpu.state.blend_set('ALPHA')
    border_rgba = (
        min(1.0, target_rgb[0] * 1.4 + 0.1),
        min(1.0, target_rgb[1] * 1.15),
        min(1.0, target_rgb[2] * 1.15),
        min(1.0, scale),
    )
    shader.uniform_float("color", border_rgba)
    border_batch.draw(shader)


def _draw_outliner_parent_highlight():
    """Paint Blender-style red highlight directly onto the parent row(s) in the Outliner."""
    context = bpy.context
    wm = getattr(context, "window_manager", None)
    if wm is None or not getattr(wm, "opf_parent_highlight", False):
        return

    space = getattr(context, "space_data", None)
    region = getattr(context, "region", None)
    if space is None or region is None:
        return
    if space.display_mode not in _SUPPORTED_DISPLAY_MODES:
        return
    if region.width <= 40 or region.height <= 30:
        return

    target, _sel = _get_selected_target(context)
    if target is None or target.parent is None:
        return

    chain = _get_ancestor_chain(target)
    if not chain:
        return

    ui_scale = context.preferences.system.ui_scale
    themes = context.preferences.themes
    if not themes:
        return
    theme_outliner = themes[0].outliner
    active_rgb = tuple(theme_outliner.active)
    selected_rgb = tuple(theme_outliner.selected_highlight)
    bg_col = theme_outliner.space.back
    bg_rgb = (bg_col.r, bg_col.g, bg_col.b)
    is_dark = (0.299 * bg_rgb[0] + 0.587 * bg_rgb[1] + 0.114 * bg_rgb[2]) < 0.5

    try:
        vp_x, vp_y, vp_w, vp_h = gpu.state.viewport_get()
        if vp_w <= 40 or vp_h <= 30:
            return
        fb = gpu.state.active_framebuffer_get()

        # 1. Sample 1px vertical strip inside the left margin to find the active row.
        x_col = min(vp_w - 1, max(1, int(round(8 * ui_scale))))
        col_bytes = _buffer_to_bytes(fb.read_color(vp_x + x_col, vp_y, 1, vp_h, 4, 0, 'UBYTE'))
        match_rgb = active_rgb
        span = _find_active_row_span(col_bytes, vp_h, active_rgb)
        if span is None:
            match_rgb = selected_rgb
            span = _find_active_row_span(col_bytes, vp_h, selected_rgb)
        if span is None:
            return

        y_fill_bot, y_fill_top = span
        row_h = _get_outliner_row_height(region, ui_scale)
        y_box_bot = max(0, y_fill_bot - 1)
        y_box_top = min(vp_h - 1, y_fill_top + 1)
        y_mid = (y_fill_bot + y_fill_top) // 2

        # 2. Match exact horizontal bounds of Blender's highlight bar.
        row_bytes = _buffer_to_bytes(fb.read_color(vp_x, vp_y + y_mid, vp_w, 1, 4, 0, 'UBYTE'))
        x_bar_left, x_bar_right = _find_bar_x_bounds(row_bytes, vp_w, match_rgb)

        # 3. Locate parent row offset(s) above the active row.
        is_solo_exact = bool(
            getattr(wm, "opf_isolate_selected", False)
            and space.filter_text == target.name
            and space.use_filter_complete
        )
        if is_solo_exact:
            parent_offsets = list(range(1, len(chain) + 1))
        else:
            strip_w = min(vp_w, int(round(360 * ui_scale)))
            strip_h = vp_h - y_box_bot
            if strip_h <= row_h:
                return
            strip_bytes = _buffer_to_bytes(
                fb.read_color(vp_x, vp_y + y_box_bot, strip_w, strip_h, 4, 0, 'UBYTE')
            )
            parent_offsets = _find_tree_lines_and_parents(
                strip_bytes=strip_bytes,
                strip_w=strip_w,
                strip_h=strip_h,
                y_fill_bot_rel=y_fill_bot - y_box_bot,
                y_fill_top_rel=y_fill_top - y_box_bot,
                row_h=row_h,
                ui_scale=ui_scale,
                x_bar_left=x_bar_left,
                active_rgb=match_rgb,
                max_ancestors=len(chain),
            )
    except Exception:
        return

    if not parent_offsets:
        return

    target_rgb, opacity = _compute_parent_target_rgb(context)
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    try:
        for depth_idx, r_offset in enumerate(parent_offsets):
            ry0 = y_box_bot + r_offset * row_h
            ry1 = y_box_top + r_offset * row_h + 1
            if ry1 <= 0 or ry0 >= vp_h:
                continue
            scale = opacity if depth_idx == 0 else opacity * 0.55
            _draw_quad_and_border(
                shader,
                float(x_bar_left),
                float(max(0, ry0)),
                float(x_bar_right),
                float(min(vp_h, ry1)),
                bg_rgb,
                target_rgb,
                scale,
                is_dark,
            )
    finally:
        gpu.state.blend_set('NONE')


# --------------------------------------------------------------------------- #
# Operator & Header UI
# --------------------------------------------------------------------------- #
class OUTLINER_OT_parent_focus_select_parent(bpy.types.Operator):
    """Select the direct parent of the active/selected object."""

    bl_idname = "outliner.parent_focus_select_parent"
    bl_label = "Select Parent"
    bl_options = {'REGISTER', 'UNDO'}

    keep_selection: bpy.props.BoolProperty(
        name="Keep Selection",
        description="Add the parent to the current selection instead of replacing it",
        default=False,
    )

    @classmethod
    def poll(cls, context):
        target, _sel = _get_selected_target(context)
        return target is not None and target.parent is not None

    def invoke(self, context, event):
        self.keep_selection = bool(event.shift)
        return self.execute(context)

    def execute(self, context):
        target, sel = _get_selected_target(context)
        if target is None or target.parent is None:
            return {'CANCELLED'}

        parent = target.parent
        if not self.keep_selection:
            for obj in sel:
                if obj is not parent:
                    try:
                        obj.select_set(False)
                    except Exception:
                        pass

        try:
            parent.hide_set(False)
        except Exception:
            pass
        try:
            parent.select_set(True)
        except Exception:
            return {'CANCELLED'}

        context.view_layer.objects.active = parent
        return {'FINISHED'}


def _draw_outliner_header(self, context):
    """Draw Auto, Solo, Red highlight toggles and red parent pill in the Outliner header."""
    space = getattr(context, "space_data", None)
    if space is None or space.display_mode not in _SUPPORTED_DISPLAY_MODES:
        return

    wm = context.window_manager
    layout = self.layout

    row = layout.row(align=True)
    row.prop(wm, "opf_auto_expand", text="Auto", toggle=True, icon='DISCLOSURE_TRI_DOWN')
    row.prop(wm, "opf_isolate_selected", text="Solo", toggle=True, icon='ZOOM_SELECTED')
    row.prop(wm, "opf_parent_highlight", text="", toggle=True, icon='COLOR_RED')

    target, _sel = _get_selected_target(context)
    if target is not None and target.parent is not None:
        sub = row.row(align=True)
        sub.alert = True
        sub.operator(
            "outliner.parent_focus_select_parent",
            text=target.parent.name,
            icon='OUTLINER_OB_EMPTY',
        )


# --------------------------------------------------------------------------- #
# Registration
# --------------------------------------------------------------------------- #
_CLASSES = (
    OUTLINER_PF_Preferences,
    OUTLINER_OT_parent_focus_select_parent,
)

_WM_PROPS = (
    (
        "opf_auto_expand",
        bpy.props.BoolProperty(
            name="Auto-Expand",
            description="Automatically expand the parent hierarchy and scroll to the active object",
            default=True,
            update=_on_toggle_change,
        ),
    ),
    (
        "opf_isolate_selected",
        bpy.props.BoolProperty(
            name="Solo Selected",
            description=(
                "Filter the Outliner to show all selected objects "
                "with their parent hierarchies expanded"
            ),
            default=True,
            update=_on_toggle_change,
        ),
    ),
    (
        "opf_parent_highlight",
        bpy.props.BoolProperty(
            name="Parent Highlight",
            description="Tint the parent row red directly inside the Outliner",
            default=True,
            update=_on_toggle_change,
        ),
    ),
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)

    for prop_name, prop_def in _WM_PROPS:
        setattr(bpy.types.WindowManager, prop_name, prop_def)

    bpy.types.OUTLINER_HT_header.append(_draw_outliner_header)

    if _depsgraph_handler not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_depsgraph_handler)
    if _load_post_handler not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_load_post_handler)

    if _STATE["draw_handle"] is None:
        _STATE["draw_handle"] = bpy.types.SpaceOutliner.draw_handler_add(
            _draw_outliner_parent_highlight,
            (),
            'WINDOW',
            'POST_PIXEL',
        )

    if not bpy.app.background and not _STATE["timer_pending"]:
        _STATE["timer_pending"] = True
        bpy.app.timers.register(_deferred_sync, first_interval=0.0)


def unregister():
    if bpy.app.timers.is_registered(_deferred_sync):
        try:
            bpy.app.timers.unregister(_deferred_sync)
        except Exception:
            pass

    try:
        for _area, space in _iter_outliner_spaces():
            ptr = space.as_pointer()
            _restore_filter_for_space(space, ptr)
            _restore_expand_for_space(space, ptr)
    except Exception:
        pass

    if _STATE["draw_handle"] is not None:
        try:
            bpy.types.SpaceOutliner.draw_handler_remove(_STATE["draw_handle"], 'WINDOW')
        except Exception:
            pass
        _STATE["draw_handle"] = None

    try:
        bpy.types.OUTLINER_HT_header.remove(_draw_outliner_header)
    except Exception:
        pass

    if _depsgraph_handler in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_depsgraph_handler)
    if _load_post_handler in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_load_post_handler)

    for prop_name, _prop_def in _WM_PROPS:
        if hasattr(bpy.types.WindowManager, prop_name):
            try:
                delattr(bpy.types.WindowManager, prop_name)
            except Exception:
                pass

    for cls in reversed(_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass

    _STATE["saved_expand"].clear()
    _STATE["saved_filter"].clear()
    _STATE["last_applied_filter"].clear()
    _STATE["last_applied_state"].clear()
    _STATE["last_sig"] = None
    _STATE["timer_pending"] = False


if __name__ == "__main__":
    register()
