#!/usr/bin/env python3
"""Check that the add-on, the integration and the changelog carry the same version.

    check_versions.py                      the three must agree
    check_versions.py v0.3.8               ...and match this tag
    check_versions.py v0.3.8 --notes FILE  ...and write that changelog section to FILE
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "technitium_dash" / "config.yaml"
MANIFEST = ROOT / "custom_components" / "technitium_dash" / "manifest.json"
CHANGELOG = ROOT / "technitium_dash" / "CHANGELOG.md"


def versions():
    config = re.search(r'^version:\s*"?([^"\s]+)"?\s*$', CONFIG.read_text(), re.M)
    changelog = re.search(r"^## (\S+)", CHANGELOG.read_text(), re.M)
    return {
        "technitium_dash/config.yaml": config.group(1) if config else None,
        "custom_components/technitium_dash/manifest.json": json.loads(MANIFEST.read_text()).get("version"),
        "technitium_dash/CHANGELOG.md (top section)": changelog.group(1) if changelog else None,
    }


def notes(version):
    """The changelog section for a version, without its heading."""
    out, inside = [], False
    for line in CHANGELOG.read_text().splitlines():
        if line.startswith("## "):
            if inside:
                break
            inside = line[3:].strip() == version
            continue
        if inside:
            out.append(line)
    return "\n".join(out).strip() + "\n"


def main(argv):
    args = [a for a in argv if a != "--notes"]
    notes_file = argv[argv.index("--notes") + 1] if "--notes" in argv else None
    if notes_file:
        args.remove(notes_file)
    found = versions()
    if args:
        found["tag"] = args[0].removeprefix("v")
    for where, version in found.items():
        print(f"{version or 'MISSING':10} {where}")
    if None in found.values() or len(set(found.values())) != 1:
        print("versions do not agree", file=sys.stderr)
        return 1
    if notes_file:
        Path(notes_file).write_text(notes(next(iter(found.values()))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
