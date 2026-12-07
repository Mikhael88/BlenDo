# Build release artifacts: suite zip, per-tool zips + GitHub Pages assets.
# Run with any Python 3: python tools/build_release.py
import os, json, shutil, zipfile

WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADDONS = os.path.join(WS, "addons")
SUITE = os.path.join(ADDONS, "mikhael_suite")
SUITE_TOOLS = os.path.join(SUITE, "tools")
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


def _zip_package(src, arc_root, zpath):
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for root, dirs, files in os.walk(src):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for f in files:
                if f.endswith(".pyc"):
                    continue
                full = os.path.join(root, f)
                arc = os.path.join(arc_root, os.path.relpath(full, src))
                z.write(full, arc)


# drop stale artifacts of excluded plugins
for name in EXCLUDED:
    for p in (os.path.join(DIST, name + ".zip"),
              os.path.join(DOCS, "dist", name + ".zip"),
              os.path.join(DOCS, "icons", name + ".png")):
        if os.path.isfile(p):
            os.remove(p)

# build suite zip
if os.path.isfile(os.path.join(SUITE, "__init__.py")):
    suite_zip = os.path.join(DIST, "mikhael_suite.zip")
    _zip_package(SUITE, "mikhael_suite", suite_zip)
    shutil.copyfile(suite_zip, os.path.join(DOCS, "dist", "mikhael_suite.zip"))

# build per-tool zips and copy icons for Pages catalog
names = sorted(d for d in os.listdir(SUITE_TOOLS)
               if os.path.isfile(os.path.join(SUITE_TOOLS, d, "__init__.py"))
               and d not in EXCLUDED)

for name in names:
    src = os.path.join(SUITE_TOOLS, name)
    zpath = os.path.join(DIST, name + ".zip")
    _zip_package(src, name, zpath)
    shutil.copyfile(zpath, os.path.join(DOCS, "dist", name + ".zip"))
    icon = os.path.join(src, "icons", "icon.png")
    if os.path.isfile(icon):
        shutil.copyfile(icon, os.path.join(DOCS, "icons", name + ".png"))

shutil.copyfile(os.path.join(WS, "tools", "catalog.json"),
                os.path.join(DOCS, "catalog.json"))
print("built", len(names), "tool zips + suite zip + pages assets")
