# SPDX-License-Identifier: GPL-2.0-or-later
"""Search index + fuzzy scoring for the QS Command Palette.

The index is built once per invocation (cached module-level, invalidated
when addons change) and covers:
- operators  (registered, non-INTERNAL, non-dev/debug, labeled)
- addons     (addon_utils.modules(): legacy scripts/addons + bl_ext.*)
- panels     (unique N-sidebar tab categories of the 3D viewport)

The AddonPreferences toggles limit which sources are indexed.
"""

import time

import bpy

from .ui import ROWS_N

SELF_MODULE = __package__ or "qs_command_palette"

# Dev/debug operators excluded from the index.
BLACKLIST_PREFIXES = (
    "wm.debug", "wm.doc_", "wm.test", "console.", "info.",
)

# Candidate pool poll-evaluated before slicing to the visible rows,
# so poll-failing operators don't crowd out context-valid ones.
POLL_POOL = 30

_index_cache = None


def invalidate():
    """Drop the cached index (call after addons/operators change)."""
    global _index_cache
    _index_cache = None


def _addon_prefs():
    try:
        return bpy.context.preferences.addons[SELF_MODULE].preferences
    except (AttributeError, KeyError):
        return None


def build_index():
    """(Re)build and cache the command index, honoring the prefs toggles."""
    global _index_cache
    if _index_cache is not None:
        return _index_cache
    prefs = _addon_prefs()
    entries = []
    if prefs is None or getattr(prefs, "search_ops", True):
        entries += _operator_entries()
    if prefs is None or getattr(prefs, "search_addons", True):
        entries += _addon_entries()
    if prefs is None or getattr(prefs, "search_panels", True):
        entries += _panel_entries()
    _index_cache = entries
    return entries


# ---------- history ranking --------------------------------------------------
def _hist_boost(h, now=None):
    """Modest usage boost for non-empty queries (capped below tier gaps)."""
    if now is None:
        now = time.time()
    age_h = max(0.0, (now - h.get("last", 0.0)) / 3600.0)
    fresh = max(0.0, 1.0 - age_h / 168.0)    # decays over a week
    return min(9.0, 2.0 * h.get("count", 1)) + 3.0 * fresh


def _home_score(h, now=None):
    """Empty-query score: recency first, frequency breaks ties."""
    if now is None:
        now = time.time()
    age_h = max(0.0, (now - h.get("last", 0.0)) / 3600.0)
    fresh = max(0.0, 1.0 - age_h / 168.0)
    return 100.0 * fresh + min(20.0, float(h.get("count", 1)))


# ---------- fuzzy scoring ---------------------------------------------------
def score_label(label, q):
    """Score a lowercased label against a lowercased query.

    exact > prefix > word-boundary > substring > subsequence; None = miss.
    """
    if not q:
        return 0
    if label == q:
        return 100
    if label.startswith(q):
        return 90
    if any(w.startswith(q) for w in label.split()):
        return 75
    if q in label:
        return 60
    it = iter(label)
    if all(c in it for c in q):
        return 30
    return None


def home_entries(index, limit=ROWS_N, hist=None):
    """Empty-query view: history first (recency + frequency, kept only
    if still present in the index), backfilled with N-panel tabs +
    enabled addons, alphabetical."""
    out = []
    used = set()
    if hist:
        by_key = {(e["kind"], e["payload"]): e for e in index}
        now = time.time()
        ranked = []
        for key, h in hist.items():
            e = by_key.get(key)
            if e is None:
                continue        # entry no longer in the index
            ranked.append((-_home_score(h, now), -h.get("last", 0.0), e))
        ranked.sort(key=lambda t: t[:2])
        for _, _, e in ranked[:limit]:
            out.append(dict(e))
            used.add((e["kind"], e["payload"]))
    home = [e for e in index
            if e["kind"] == "panel"
            or (e["kind"] == "addon" and e.get("enabled"))]
    home.sort(key=lambda e: (0 if e["kind"] == "panel" else 1,
                             e["label"].lower()))
    for e in home:
        if len(out) >= limit:
            break
        if (e["kind"], e["payload"]) in used:
            continue
        out.append(dict(e))
    return out[:limit]


def search_index(index, query, poll_fn=None, limit=ROWS_N, hist=None):
    """Fuzzy-search the index; returns up to `limit` entry dicts.

    If poll_fn is given it is called (payload -> bool) for the top op
    results of a POLL_POOL-wide candidate pool; ops failing poll are
    dimmed and ranked last, so they don't crowd out context-valid ops.
    hist (from history.load()) boosts frequently/recently used entries.
    """
    q = query.strip().lower()
    if not q:
        return home_entries(index, limit, hist=hist)

    now = time.time()
    scored = []
    for i, e in enumerate(index):
        s = score_label(e["label"].lower(), q)
        if s is None:
            continue
        if hist:
            h = hist.get((e["kind"], e["payload"]))
            if h:
                s += _hist_boost(h, now)
        # i keeps the sort total and stable, dicts never compared
        scored.append((i, -s, len(e["label"]), e))
    scored.sort(key=lambda t: t[1:3])

    pool = [t[3] for t in scored[:max(POLL_POOL, limit)]]
    if poll_fn is not None:
        for j, e in enumerate(pool):
            if e["kind"] != "op":
                continue
            e = dict(e)
            e["poll"] = bool(poll_fn(e["payload"]))
            pool[j] = e
        # context-valid ops rank ahead within the pool
        pool.sort(key=lambda e: 1 if e.get("poll") is False else 0)
    return pool[:limit]


# ---------- index sources ---------------------------------------------------
def _operator_entries():
    """All registered, non-INTERNAL operators, alphabetical by label."""
    out = []
    for cat_name in dir(bpy.ops):
        if cat_name.startswith("_"):
            continue
        cat = getattr(bpy.ops, cat_name, None)
        if cat is None:
            continue
        for name in dir(cat):
            if name.startswith("_"):
                continue
            fn = getattr(cat, name, None)
            if fn is None:
                continue
            try:
                if "INTERNAL" in fn.bl_options:
                    continue
                payload = fn.idname_py()
                if payload.startswith(BLACKLIST_PREFIXES):
                    continue
                # 5.3: the label lives on the RNA type's (translated) name
                label = fn.get_rna_type().name
            except Exception:
                continue
            if not label:
                continue    # unlabeled dev/internal ops
            out.append({
                "label": label,
                "badge": "OP",
                "kind": "op",
                "payload": payload,
            })
    out.sort(key=lambda e: e["label"].lower())
    return out


def _addon_entries():
    """Legacy addons + extensions via addon_utils.modules()."""
    import addon_utils
    out = []
    for mod in addon_utils.modules():
        module_name = mod.__name__
        if module_name in (SELF_MODULE, "qs_command_palette"):
            continue
        info = getattr(mod, "bl_info", None) or {}
        label = (info.get("name")
                 or module_name.rpartition(".")[2].replace("_", " ").title())
        if not label:
            continue
        enabled = module_name in bpy.context.preferences.addons
        out.append({
            "label": label,
            "badge": "ADDON" if enabled else "ADDON (OFF)",
            "kind": "addon",
            "payload": module_name,
            "enabled": enabled,
        })
    out.sort(key=lambda e: e["label"].lower())
    return out


def panel_categories():
    """Unique bl_category values of VIEW_3D N-sidebar (UI region) panels."""
    cats = set()
    stack = list(bpy.types.Panel.__subclasses__())
    seen = set()
    while stack:
        cls = stack.pop()
        if cls in seen:
            continue
        seen.add(cls)
        stack.extend(cls.__subclasses__())
        if (getattr(cls, "bl_space_type", None) == 'VIEW_3D'
                and getattr(cls, "bl_region_type", None) == 'UI'
                and getattr(cls, "bl_category", None)):
            cats.add(cls.bl_category)
    return sorted(cats)


def _panel_entries():
    return [{
        "label": cat,
        "badge": "PANEL",
        "kind": "panel",
        "payload": cat,
    } for cat in panel_categories()]
