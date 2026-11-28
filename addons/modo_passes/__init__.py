bl_info = {
    "name": "MODO Passes",
    "author": "Michele Faccoli",
    "version": (0, 1, 0),
    "blender": (5, 0, 0),
    "location": "Render Properties > MODO Passes",
    "description": "MODO-style render passes: scene-state variants with Auto Add, "
                   "Apply/Discard, pass groups and pattern-named batch rendering",
    "category": "Render",
}

from . import properties, engine, pattern, render, ui

_modules = (properties, engine, pattern, render, ui)


def register():
    try:
        from ._legacy_cleanup import cleanup_legacy
        cleanup_legacy(__name__.rpartition(".")[2] or __name__)
    except ImportError:
        pass

    for m in _modules:
        m.register()


def unregister():
    for m in reversed(_modules):
        m.unregister()
