"""Move a legacy add-on copy (installed under scripts/addons/) to a backup folder.

The extension version of an add-on and a legacy copy share the same module name
and operator IDs, so enabling both breaks registration. When the extension is
enabled it calls ``cleanup_legacy()``: the legacy copy is disabled, removed from
the add-on preferences and moved to ``config/legacy_addon_backup/`` so it can be
restored manually.
"""
import os
import shutil
import time

_MARKER = "Michele Faccoli"


def _is_our_copy(path, addon_id):
    init_py = os.path.join(path, "__init__.py")
    if not os.path.isfile(init_py):
        return False
    manifest = os.path.join(path, "blender_manifest.toml")
    if os.path.isfile(manifest):
        try:
            with open(manifest, "r", encoding="utf-8") as fh:
                if 'id = "%s"' % addon_id in fh.read():
                    return True
        except OSError:
            pass
    try:
        with open(init_py, "r", encoding="utf-8", errors="replace") as fh:
            return _MARKER in fh.read()
    except OSError:
        return False


def _backup_dir():
    import bpy
    path = bpy.utils.user_resource("CONFIG", path="legacy_addon_backup", create=True)
    if path:
        return path
    import tempfile
    return os.path.join(tempfile.gettempdir(), "legacy_addon_backup")


def cleanup_legacy(addon_id):
    import bpy
    import addon_utils

    this_dir = os.path.realpath(os.path.dirname(os.path.abspath(__file__)))

    try:
        addon_roots = bpy.utils.script_paths(subdir="addons")
    except Exception:
        return

    for root in addon_roots:
        candidate = os.path.realpath(os.path.join(root, addon_id))
        if candidate == this_dir or not os.path.isdir(candidate):
            continue
        if not _is_our_copy(candidate, addon_id):
            continue

        # Unregister the old copy before this extension registers its classes.
        # `default_set=True` also drops the enabled entry from the preferences.
        try:
            addon_utils.disable(
                addon_id,
                default_set=True,
                refresh_handled=True,
                handle_error=lambda ex: print("legacy cleanup: unregister failed:", ex),
            )
        except Exception as ex:
            print("legacy cleanup: disable failed:", ex)

        dest = os.path.join(_backup_dir(), "%s-%s" % (addon_id, time.strftime("%Y%m%d-%H%M%S")))
        n = 1
        while os.path.exists(dest):
            n += 1
            dest = os.path.join(
                _backup_dir(), "%s-%s-%d" % (addon_id, time.strftime("%Y%m%d-%H%M%S"), n)
            )
        try:
            shutil.move(candidate, dest)
            print("legacy cleanup: moved", candidate, "->", dest)
        except Exception as ex:
            print("legacy cleanup: could not move", candidate, ":", ex)
