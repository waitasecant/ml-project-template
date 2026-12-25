"""Turn the template into a project: rename the package and distribution name.

Usage: uv run python scripts/init_project.py text2sql-agent [--package text2sql]
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLD_PACKAGE = "template_pkg"
OLD_DIST = "template-pkg"
TEXT_FILES = [
    "pyproject.toml",
    "README.md",
    "Makefile",
    "Dockerfile",
    "docker-compose.yml",
    ".github/workflows/ci.yml",
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="distribution name, e.g. text2sql-agent")
    parser.add_argument("--package", help="import name (default: name with '-' -> '_')")
    args = parser.parse_args()

    dist: str = args.name
    package: str = args.package or dist.replace("-", "_")
    if not re.fullmatch(r"[a-z][a-z0-9-]*", dist):
        parser.error(f"invalid distribution name {dist!r}")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", package):
        parser.error(f"invalid package name {package!r}")

    src = ROOT / "src" / OLD_PACKAGE
    if not src.is_dir():
        print("Already initialised (src/template_pkg not found).", file=sys.stderr)
        return 1

    paths = [ROOT / f for f in TEXT_FILES]
    paths += sorted(src.rglob("*.py")) + sorted((ROOT / "tests").rglob("*.py"))
    for path in paths:
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        new = text.replace(OLD_PACKAGE, package).replace(OLD_DIST, dist)
        if new != text:
            path.write_text(new, encoding="utf-8")
            print(f"updated {path.relative_to(ROOT)}")

    src.rename(src.with_name(package))
    print(f"renamed src/{OLD_PACKAGE} -> src/{package}")

    if package != dist.replace("-", "_"):
        # uv_build derives the module from the distribution name unless told otherwise.
        pyproject = ROOT / "pyproject.toml"
        text = pyproject.read_text(encoding="utf-8")
        marker = 'build-backend = "uv_build"\n'
        section = f'\n[tool.uv.build-backend]\nmodule-name = "{package}"\n'
        pyproject.write_text(text.replace(marker, marker + section, 1), encoding="utf-8")
        print(f"set [tool.uv.build-backend] module-name = {package!r}")

    print("Next: uv lock && make check, then fill in README.md and pyproject description.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
