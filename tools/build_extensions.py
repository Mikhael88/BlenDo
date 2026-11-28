# Build a Blender extension repository: one zip per addon + index.json.
# Host the output folder anywhere static (GitHub Pages) and add its index.json
# as a remote repository in Blender -> Extensions.
#
# Usage:
#   python tools/build_extensions.py
#   python tools/build_extensions.py --version 1.0.42
#   python tools/build_extensions.py --blender "C:\Program Files\...\blender.exe"
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADDONS = os.path.join(WS, "addons")
OUT = os.path.join(WS, "docs", "extensions")
DEFAULT_BLENDER = r"C:\Program Files\Blender Foundation\Blender 5.3\blender.exe"

SKIP_DIRS = {"__pycache__", ".git", ".svn"}
SKIP_SUFFIX = (".pyc", ".pyo")


def addon_names():
    excluded = set()
    path = os.path.join(WS, "tools", "excluded.json")
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            excluded = set(json.load(f).get("names", []))
    names = []
    for name in sorted(os.listdir(ADDONS)):
        src = os.path.join(ADDONS, name)
        if (name not in excluded
                and os.path.isfile(os.path.join(src, "__init__.py"))
                and os.path.isfile(os.path.join(src, "blender_manifest.toml"))):
            names.append(name)
    return names


def copy_addon(src, dst, version=None):
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        rel = os.path.relpath(root, src)
        target = os.path.join(dst, rel) if rel != "." else dst
        os.makedirs(target, exist_ok=True)
        for f in files:
            if f.endswith(SKIP_SUFFIX):
                continue
            shutil.copy2(os.path.join(root, f), os.path.join(target, f))
    if version:
        manifest = os.path.join(dst, "blender_manifest.toml")
        lines = []
        with open(manifest, encoding="utf-8") as f:
            for line in f:
                if line.startswith("version = "):
                    line = f'version = "{version}"\n'
                lines.append(line)
        with open(manifest, "w", encoding="utf-8", newline="\n") as f:
            f.writelines(lines)
    # First-enable migration: drop a legacy copy installed under scripts/addons/.
    shutil.copy2(os.path.join(WS, "tools", "legacy_cleanup.py"),
                 os.path.join(dst, "_legacy_cleanup.py"))


def run_blender(blender, args):
    cmd = [blender, "--background", "--factory-startup", "--command", "extension"] + args
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout + proc.stderr)
        raise SystemExit(f"blender command failed: {' '.join(args)}")
    return proc.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--blender", default=os.environ.get("BLENDER_EXE", DEFAULT_BLENDER))
    ap.add_argument("--version", help="Override every addon version (auto-update builds)")
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()

    if not os.path.isfile(args.blender):
        raise SystemExit(f"Blender executable not found: {args.blender}\n"
                         "Pass --blender or set BLENDER_EXE.")

    names = addon_names()
    if not names:
        raise SystemExit("No addons with blender_manifest.toml found.")

    staging = tempfile.mkdtemp(prefix="bl_ext_repo_")
    try:
        for name in names:
            copy_addon(os.path.join(ADDONS, name), os.path.join(staging, name), args.version)
            run_blender(args.blender, ["build", "--source-dir", os.path.join(staging, name),
                                       "--output-dir", staging])
        run_blender(args.blender, ["server-generate", "--repo-dir", staging])

        os.makedirs(args.out, exist_ok=True)
        for f in os.listdir(args.out):
            if f.endswith(".zip") or f == "index.json":
                os.remove(os.path.join(args.out, f))
        for f in os.listdir(staging):
            if f.endswith(".zip") or f == "index.json":
                shutil.copy2(os.path.join(staging, f), os.path.join(args.out, f))
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    print(f"built {len(names)} extensions -> {os.path.relpath(args.out, WS)}")
    if args.version:
        print(f"version override: {args.version}")


if __name__ == "__main__":
    main()
