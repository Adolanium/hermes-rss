"""Build the catalog package from the standalone Desktop files.

Run with --check in CI to reject stale packaged files. Catalog packages use
Hermes updates so their Desktop copy cannot bypass a reviewed commit pin.
"""
import argparse
import json
import re
from pathlib import Path


# Hermes Desktop reads a package's name from a `name:` line at the start of a line
# (detectPluginComponents in apps/desktop/electron/desktop-plugin-install.ts). A JSON
# manifest has no such line, so Desktop named the desktop half after the `catalog/`
# folder, and every package built this way collided in `desktop-plugins/catalog`.
DESKTOP_NAME = re.compile(r"""^name:\s*['"]?([^'"\n]+)['"]?\s*$""", re.M)


def manifest_yaml(manifest):
    """Block-style YAML with JSON scalars: dependency-free, and readable by Desktop."""
    for key, value in manifest.items():
        if isinstance(value, dict) or (isinstance(value, list) and any(isinstance(v, (dict, list)) for v in value)):
            raise ValueError(f"manifest_yaml writes flat values only; {key} is nested")
    text = "".join(f"{key}: {json.dumps(value)}\n" for key, value in manifest.items())
    match = DESKTOP_NAME.search(text)
    if not match or match.group(1).strip() != manifest["name"]:
        raise ValueError("Hermes Desktop would not read the package name from catalog/plugin.yaml")
    return text

ROOT = Path(__file__).resolve().parent.parent

# Hermes installs and loads the package through this file. It declares no Agent tools or hooks.
ENTRY_POINT = '''"""Desktop package. Electron loads desktop/plugin.js."""

from hermes_sdk import Plugin

plugin = Plugin()
'''


def build(check=False):
    config = json.loads((ROOT / "catalog-package.json").read_text())
    name = config["name"]
    message = f"This package uses Hermes updates. Run hermes plugins update {name}, then rescan Desktop plugins."
    source = (ROOT / "plugin.js").read_text(encoding="utf-8")
    mode = config["updater"]
    if mode == "shared":
        start = "  async function run(action = 'check') {"
        end = "  function register(ctx) {"
        replacement = "  async function run() {\n    patch({ open: true, busy: false, offer: null, error: '', message: " + json.dumps(message) + " });\n  }\n"
    elif mode == "ssh":
        start = 'async function runUpdate(action = "check") {'
        end = 'const ROUTE = "/ssh-connections";'
        replacement = "async function runUpdate() {\n  updatePatch({ busy: false, available: null, restoreAvailable: null, error: '', message: " + json.dumps(message) + " });\n}\n"
    elif mode != "none":
        raise ValueError("Unknown updater mode: " + mode)
    if mode != "none":
        if source.count(start) != 1 or source.count(end) != 1:
            raise ValueError("Updater structure changed; review catalog update handling before releasing")
        first, last = source.index(start), source.index(end)
        if last <= first:
            raise ValueError("Unexpected updater function order")
        source = source[:first] + replacement + source[last:]

    manifest = {
        "name": name, "version": config["version"],
        "description": config["description"], "author": "Adolanium",
        "manifest_version": 1, "kind": "standalone",
        "requires_hermes": ">=1.1.0",
        "provides_tools": [], "provides_hooks": [],
        "provides_middleware": [], "requires_env": [],
    }
    outputs = {
        "catalog/plugin.yaml": manifest_yaml(manifest),
        "catalog/__init__.py": ENTRY_POINT,
        "catalog/desktop/plugin.js": source,
    }
    for companion in config["companions"]:
        outputs["catalog/desktop/" + companion] = (ROOT / companion).read_text(encoding="utf-8")
    stale = []
    for name, content in outputs.items():
        target = ROOT / name
        if check:
            if not target.is_file() or target.read_text(encoding="utf-8") != content:
                stale.append(name)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8", newline="\n")
    if stale:
        raise SystemExit("Run python scripts/build_catalog.py; stale files: " + ", ".join(stale))
    print("Catalog package verified" if check else "Catalog package built")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    build(parser.parse_args().check)
