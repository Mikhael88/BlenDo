# SPDX-License-Identifier: GPL-2.0-or-later
"""Drawing + layout for the QS Command Palette (Nuke/Fusion style)."""

import bpy
import blf
import gpu
from gpu_extras.batch import batch_for_shader

# ---------- visual constants (base px; scaled by ui_scale) ----------------
BAR_W, BAR_H = 440.0, 36.0
ROW_H = 26.0
ROWS_N = 10
GAP = 4.0          # bar <-> dropdown
PAD_X, PAD_Y = 10.0, 6.0
FONT_SIZE = 15.0
BADGE_SIZE = 10.0
CARET_H = 18.0
BORDER_W = 1.0

COL_BAR_BG = (0.11, 0.11, 0.13, 0.98)
COL_PANEL_BG = (0.14, 0.14, 0.17, 0.98)
COL_BORDER = (0.30, 0.30, 0.34, 1.0)
COL_TEXT = (0.93, 0.93, 0.93, 1.0)
COL_TEXT_DIM = (0.45, 0.45, 0.50, 1.0)
COL_ACTIVE_BG = (0.20, 0.40, 0.72, 1.0)
COL_ACTIVE_TEXT = (1.00, 1.00, 1.00, 1.0)
COL_HOVER_BG = (0.24, 0.24, 0.28, 1.0)
COL_SEPARATOR = (0.22, 0.22, 0.25, 0.55)
COL_CARET = (0.95, 0.95, 0.95, 1.0)
COL_BADGE = {
    "OP": (0.55, 0.75, 1.00, 1.0),
    "ADDON": (0.65, 0.85, 0.55, 1.0),
    "ADDON (OFF)": (0.40, 0.40, 0.45, 1.0),
    "PANEL": (0.95, 0.80, 0.45, 1.0),
}
PLACEHOLDER = "Search operators, addons, panels..."


def compute_layout(mx, my, region_x, region_y, region_w, region_h,
                   ui_scale=1.0):
    """Window-space layout of bar + dropdown, clamped inside the region.

    If the cursor is near the bottom edge the whole palette shifts up so
    the dropdown never clips off-screen.
    """
    S = float(ui_scale)
    bar_w, bar_h = BAR_W * S, BAR_H * S
    row_h, gap = ROW_H * S, GAP * S
    pad_x, pad_y = PAD_X * S, PAD_Y * S
    panel_h = ROWS_N * row_h + 2.0 * pad_y
    total_h = bar_h + gap + panel_h

    x = mx - bar_w * 0.5
    y = my - bar_h * 0.5
    x = min(max(x, region_x + 4.0),
            region_x + max(4.0, region_w - bar_w - 4.0))
    # vertical: bar bottom-left y must keep the dropdown above the region
    # floor (y_lo) and the bar below the ceiling (y_hi)
    y_lo = region_y + 4.0 + gap + panel_h
    y_hi = region_y + region_h - 4.0 - bar_h
    y = min(max(y, y_lo), max(y_lo, y_hi))
    return {
        "S": S, "x": x, "y": y,   # bar bottom-left, window space
        "bar_w": bar_w, "bar_h": bar_h, "gap": gap,
        "panel_h": panel_h, "total_h": total_h,
        "row_h": row_h, "pad_x": pad_x, "pad_y": pad_y,
        "rows_n": ROWS_N,
    }


# ---------- low-level draw helpers ----------------------------------------
def _fill_rect(shader, x, y, w, h, color):
    batch = batch_for_shader(shader, 'TRIS', {"pos": [
        (x, y), (x + w, y), (x + w, y + h),
        (x, y), (x + w, y + h), (x, y + h),
    ]})
    shader.uniform_float("color", color)
    batch.draw(shader)


def _line_rect(shader, x, y, w, h, color, width):
    gpu.state.line_width_set(width)
    batch = batch_for_shader(shader, 'LINES', {"pos": [
        (x, y), (x + w, y), (x + w, y), (x + w, y + h),
        (x + w, y + h), (x, y + h), (x, y + h), (x, y),
    ]})
    shader.uniform_float("color", color)
    batch.draw(shader)


def _measure(size, txt):
    blf.size(0, int(round(size)))
    return blf.dimensions(0, txt)


def _text(size, x, y, color, txt):
    w, h = _measure(size, txt)
    blf.position(0, x, y, 0)
    blf.color(0, *color)
    blf.draw(0, txt)
    return w, h


def _fit_text(size, txt, max_w):
    """Truncate txt with an ellipsis so its rendered width fits max_w."""
    if max_w <= 0.0:
        return ""
    if _measure(size, txt)[0] <= max_w:
        return txt
    ell = "..."
    ell_w = _measure(size, ell)[0]
    lo, hi = 0, len(txt) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _measure(size, txt[:mid])[0] + ell_w <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return txt[:lo] + ell


def draw_palette(op):
    """POST_PIXEL overlay: bar + 10-row dropdown at the stored mouse position."""
    region = getattr(bpy.context, "region", None)
    if region is None or region.type != 'WINDOW':
        return
    # draw only in the region the palette was computed against
    if not (region.x <= op.mx < region.x + region.width
            and region.y <= op.my < region.y + region.height):
        return
    g = op.geo
    if not g:
        return

    ox, oy = region.x, region.y           # window -> region offset
    x, y = g["x"] - ox, g["y"] - oy
    bar_w, bar_h = g["bar_w"], g["bar_h"]
    panel_y = y - g["gap"] - g["panel_h"]  # panel bottom edge
    panel_top = y - g["gap"]
    row_h, pad_x, pad_y = g["row_h"], g["pad_x"], g["pad_y"]
    S = g["S"]

    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')

    # backgrounds
    _fill_rect(shader, x, panel_y, bar_w, g["panel_h"], COL_PANEL_BG)
    _fill_rect(shader, x, y, bar_w, bar_h, COL_BAR_BG)

    # row highlights + separators
    rows = op._visible
    n_visible = len(rows)
    for i in range(g["rows_n"]):
        r_top = panel_top - pad_y - i * row_h
        if i < n_visible:
            if i == op._active:
                _fill_rect(shader, x + 1.0, r_top - row_h, bar_w - 2.0,
                           row_h, COL_ACTIVE_BG)
            elif i == op._hover:
                _fill_rect(shader, x + 1.0, r_top - row_h, bar_w - 2.0,
                           row_h, COL_HOVER_BG)
            if 0 < i:
                _fill_rect(shader, x + pad_x, r_top, bar_w - 2.0 * pad_x,
                           1.0, COL_SEPARATOR)

    # row texts: label (ellipsis-clipped) + right-aligned badge
    for i, entry in enumerate(rows):
        label, badge = entry["label"], entry["badge"]
        r_top = panel_top - pad_y - i * row_h
        r_bot = r_top - row_h
        dim = entry.get("poll") is False
        col = (COL_ACTIVE_TEXT if i == op._active
               else COL_TEXT_DIM if dim else COL_TEXT)
        bw, bh = _measure(BADGE_SIZE * S, badge)
        fitted = _fit_text(FONT_SIZE * S, label,
                           bar_w - 2.0 * pad_x - bw - 8.0 * S)
        _, th = _measure(FONT_SIZE * S, fitted)
        _text(FONT_SIZE * S, x + pad_x, r_bot + (row_h - th) * 0.5,
              col, fitted)
        badge_col = COL_TEXT_DIM if dim else COL_BADGE.get(badge, COL_TEXT_DIM)
        _text(BADGE_SIZE * S, x + bar_w - pad_x - bw,
              r_bot + (row_h - bh) * 0.5, badge_col, badge)
    if not rows:
        _, th = _measure(FONT_SIZE * S, "No results")
        _text(FONT_SIZE * S, x + pad_x,
              panel_top - pad_y - row_h + (row_h - th) * 0.5,
              COL_TEXT_DIM, "No results")

    # bar text (ellipsis-clipped) + caret
    tx, ty = x + pad_x, y
    if op.query:
        fitted_q = _fit_text(FONT_SIZE * S, op.query,
                             bar_w - 2.0 * pad_x - 6.0 * S)
        _, th = _measure(FONT_SIZE * S, fitted_q)
        tw, _ = _text(FONT_SIZE * S, tx, ty + (bar_h - th) * 0.5,
                      COL_TEXT, fitted_q)
    else:
        _, th = _measure(FONT_SIZE * S, PLACEHOLDER)
        _text(FONT_SIZE * S, tx, ty + (bar_h - th) * 0.5,
              COL_TEXT_DIM, PLACEHOLDER)
        tw = 0.0
    caret_h = CARET_H * S
    _fill_rect(shader, tx + tw + 2.0 * S, ty + (bar_h - caret_h) * 0.5,
               2.0 * S, caret_h, COL_CARET)

    # borders
    bw = max(BORDER_W, S)
    _line_rect(shader, x, y, bar_w, bar_h, COL_BORDER, bw)
    _line_rect(shader, x, panel_y, bar_w, g["panel_h"], COL_BORDER, bw)

    gpu.state.blend_set('NONE')
