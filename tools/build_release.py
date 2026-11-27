# Build release artifacts: per-plugin zips + GitHub Pages assets.
# Run with any Python 3: python tools/build_release.py
import os, json, shutil, zipfile

WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADDONS = os.path.join(WS, "addons")
DIST = os.path.join(WS, "dist")
DOCS = os.path.join(WS, "docs")

os.makedirs(DIST, exist_ok=True)
os.makedirs(os.path.join(DOCS, "icons"), exist_ok=True)
os.makedirs(os.path.join(DOCS, "dist"), exist_ok=True)

EXCLUDED = set()
_exp = os.path.join(WS, "tools", "excluded.json")
if os.path.isfile(_exp):
    with open(_exp, encoding="utf-8") as f:
        EXCLUDED = set(json.load(f)["names"])

names = sorted(d for d in os.listdir(ADDONS)
               if os.path.isfile(os.path.join(ADDONS, d, "__init__.py"))
               and d not in EXCLUDED)
# drop stale artifacts of excluded plugins
for name in EXCLUDED:
    for p in (os.path.join(DIST, name + ".zip"),
              os.path.join(DOCS, "dist", name + ".zip"),
              os.path.join(DOCS, "icons", name + ".png")):
        if os.path.isfile(p):
            os.remove(p)
for name in names:
    src = os.path.join(ADDONS, name)
    zpath = os.path.join(DIST, name + ".zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for root, dirs, files in os.walk(src):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for f in files:
                if f.endswith(".pyc"):
                    continue
                full = os.path.join(root, f)
                arc = os.path.join(name, os.path.relpath(full, src))
                z.write(full, arc)
    shutil.copyfile(zpath, os.path.join(DOCS, "dist", name + ".zip"))
    icon = os.path.join(src, "icons", "icon.png")
    if os.path.isfile(icon):
        shutil.copyfile(icon, os.path.join(DOCS, "icons", name + ".png"))

shutil.copyfile(os.path.join(WS, "tools", "catalog.json"),
                os.path.join(DOCS, "catalog.json"))
print("built", len(names), "zips + pages assets")
