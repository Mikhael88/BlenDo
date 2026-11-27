# Integration health check: register ALL repo plugins together, scan real keymap
# collisions, then unregister everything in reverse order.
# Usage: blender --background --factory-startup --python check_all.py
import sys, os, io, contextlib, traceback, importlib.util, json, collections

WS = r"C:\Users\morga\Documents\blender-addons"
ADDONS = os.path.join(WS, "addons")
import bpy

EXCLUDED = set()
_exp = os.path.join(WS, "tools", "excluded.json")
if os.path.isfile(_exp):
    with open(_exp, encoding="utf-8") as f:
        EXCLUDED = set(json.load(f)["names"])

names = sorted(d for d in os.listdir(ADDONS)
               if os.path.isfile(os.path.join(ADDONS, d, "__init__.py"))
               and d not in EXCLUDED)

loaded = []
failures = []
for name in names:
    pkg = os.path.join(ADDONS, name)
    buf = io.StringIO()
    try:
        with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(buf):
            spec = importlib.util.spec_from_file_location(
                name, os.path.join(pkg, "__init__.py"),
                submodule_search_locations=[pkg])
            mod = importlib.util.module_from_spec(spec)
            sys.modules[name] = mod
            spec.loader.exec_module(mod)
            mod.register()
        loaded.append((name, mod))
        noise = buf.getvalue().strip()
        if noise:
            print(f"NOISE {name}: {noise[:300]}")
    except Exception as e:
        failures.append((name, f"{type(e).__name__}: {e}"))
        print(f"FAIL {name}: {e}")

# real keymap collision scan on the addon keyconfig
kc = bpy.context.window_manager.keyconfigs.addon
seen = collections.defaultdict(list)
if kc:
    for km in kc.keymaps:
        for k in km.keymap_items:
            mods = tuple(m for m in ("shift", "ctrl", "alt", "oskey") if getattr(k, m))
            seen[(km.name, km.space_type, km.region_type, k.type, k.value, mods)].append(k.idname)
collisions = []
for key, ops in seen.items():
    uniq = set(ops)
    if len(uniq) > 1:
        collisions.append({"keymap": key[0], "space": str(key[1]), "key": key[3],
                           "value": key[4], "mods": list(key[5]), "ops": sorted(uniq)})

# unregister reverse
unreg_fail = []
for name, mod in reversed(loaded):
    try:
        mod.unregister()
    except Exception as e:
        unreg_fail.append((name, str(e)))

report = {"registered": len(loaded), "total": len(names),
          "failures": failures, "unregister_failures": unreg_fail,
          "keymap_collisions": collisions}
with open(os.path.join(WS, "tools", "integration_report.json"), "w", encoding="utf-8") as f:
    json.dump(report, f, indent=1)
print(f"INTEGRATION: {len(loaded)}/{len(names)} registered, "
      f"{len(failures)} register failures, {len(unreg_fail)} unregister failures, "
      f"{len(collisions)} keymap collisions")
for c in collisions:
    print("COLLISION", c)
