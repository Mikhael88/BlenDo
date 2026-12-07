# SPDX-License-Identifier: GPL-2.0-or-later
"""Persistent search history for the QS Command Palette.

A JSON file in Blender's user config dir records every successfully
executed command as (kind, payload) with a usage count and a
last-used timestamp:

    CONFIG/qs_command_palette/history.json
    {"op|mesh.primitive_cube_add": {"count": 2, "last": 1764580000.0}}
"""

import json
import os
import time

import bpy

_MAX_ITEMS = 100


def _path():
    """Full path of the history file (or None without a CONFIG dir)."""
    cfg = bpy.utils.user_resource('CONFIG',
                                  path='qs_command_palette', create=True)
    return os.path.join(cfg, "history.json") if cfg else None


def load():
    """History as {(kind, payload): {"count": int, "last": float}}."""
    path = _path()
    if not path or not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return {}
    hist = {}
    for key, h in raw.items():
        kind, _, payload = key.partition("|")
        try:
            hist[(kind, payload)] = {"count": int(h["count"]),
                                     "last": float(h["last"])}
        except (KeyError, TypeError, ValueError):
            continue
    return hist


def save(hist):
    """Write the history dict, capping to the most recent _MAX_ITEMS."""
    path = _path()
    if not path:
        return
    items = list(hist.items())
    if len(items) > _MAX_ITEMS:
        items.sort(key=lambda kv: kv[1].get("last", 0.0), reverse=True)
        items = items[:_MAX_ITEMS]
    raw = {f"{k[0]}|{k[1]}": {"count": h.get("count", 1),
                              "last": h.get("last", 0.0)}
           for k, h in items}
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(raw, fh)
    except OSError:
        pass


def record(kind, payload):
    """Count one successful execution of (kind, payload)."""
    hist = load()
    key = (str(kind), str(payload))
    h = hist.get(key, {"count": 0, "last": 0.0})
    h["count"] += 1
    h["last"] = time.time()
    hist[key] = h
    save(hist)


def clear():
    """Delete the history file (no-op if already gone)."""
    path = _path()
    if path and os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass
