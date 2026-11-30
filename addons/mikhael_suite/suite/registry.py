"""Tool registry for the Mikhael Addons Suite.

Each tool is a self-contained package under ``tools/`` that keeps the
``blender_manifest.toml`` of its former standalone extension as metadata.
The registry discovers those packages, imports them on demand and calls
their ``register()`` / ``unregister()`` so tools can be toggled live from
the suite preferences.
"""
import importlib
import os
import tomllib

_PARENT = __package__.rsplit(".", 1)[0]  # the suite root package

_loaded = {}   # tool id -> imported module
_tools = None  # tool id -> metadata dict


def tools_dir():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(here), "tools")


def discover():
    """List tool metadata dicts (id, name, tagline), sorted by name."""
    global _tools
    if _tools is not None:
        return list(_tools.values())
    _tools = {}
    root = tools_dir()
    if not os.path.isdir(root):
        return []
    for name in sorted(os.listdir(root)):
        src = os.path.join(root, name)
        if (os.path.isfile(os.path.join(src, "__init__.py"))
                and os.path.isfile(os.path.join(src, "blender_manifest.toml"))):
            meta = {"id": name, "name": name.replace("_", " ").title(),
                    "tagline": ""}
            try:
                with open(os.path.join(src, "blender_manifest.toml"),
                          "rb") as fh:
                    data = tomllib.load(fh)
                meta["name"] = data.get("name", meta["name"])
                meta["tagline"] = data.get("tagline", "")
            except (OSError, tomllib.TOMLDecodeError):
                pass
            _tools[name] = meta
    return list(_tools.values())


def tool_ids():
    return [t["id"] for t in discover()]


def enable_tool(tool_id):
    """Import the tool package and register it (no-op if already loaded)."""
    if tool_id in _loaded:
        return
    mod = importlib.import_module(f"{_PARENT}.tools.{tool_id}")
    mod.register()
    _loaded[tool_id] = mod


def disable_tool(tool_id):
    mod = _loaded.pop(tool_id, None)
    if mod is not None:
        mod.unregister()


def disable_all():
    for tool_id in list(_loaded):
        disable_tool(tool_id)
