# Headless register/unregister check for one plugin of this repo.
# Usage: blender --background --factory-startup --python check_addon.py -- <name>
import sys, os, io, contextlib, traceback, importlib.util

WS = r"C:\Users\morga\Documents\blender-addons"
argv = sys.argv
name = argv[argv.index("--") + 1] if "--" in argv else None
if not name:
    print("USAGE: -- <name>")
    sys.exit(2)

import bpy

pkg = os.path.join(WS, "addons", name)
init = os.path.join(pkg, "__init__.py")
if not os.path.isfile(init):
    print(f"FAIL {name}: missing {init}")
    sys.exit(1)

buf = io.StringIO()
err = None
try:
    with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(buf):
        spec = importlib.util.spec_from_file_location(
            name, init, submodule_search_locations=[pkg])
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        for cycle in range(2):  # register/unregister twice: catch leaks & dup keymaps
            mod.register()
            mod.unregister()
except Exception as e:
    err = f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=8)}"

noise = buf.getvalue().strip()
if err is None and not noise:
    print(f"PASS {name}")
elif err is None:
    print(f"PASS {name} (with console noise)")
    print(noise[:1500])
else:
    print(f"FAIL {name}: {err}")
    print(noise[:1500])
sys.exit(0 if err is None else 1)
