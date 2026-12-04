#!/usr/bin/env python3
"""Keep the Flutter package version in sync with pyproject.toml.

Usage:
    python .github/scripts/sync_versions.py          # rewrite pubspec.yaml
    python .github/scripts/sync_versions.py --check  # fail on drift
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PYPROJECT = ROOT / "pyproject.toml"
PUBSPEC = ROOT / "src" / "flutter" / "flet_x11" / "pubspec.yaml"


def pyproject_version() -> str:
    text = PYPROJECT.read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise SystemExit("could not find version in pyproject.toml")
    return match.group(1)


INIT = ROOT / "src" / "flet_x11" / "__init__.py"


def main() -> int:
    check = "--check" in sys.argv[1:]
    version = pyproject_version()

    def _sync(path: Path, pattern: str, repl: str) -> bool:
        text = path.read_text(encoding="utf-8")
        new = re.sub(pattern, repl, text, count=1, flags=re.MULTILINE)
        if new == text:
            return True
        if check:
            print(f"{path} does not match pyproject.toml ({version})")
            return False
        path.write_text(new, encoding="utf-8")
        print(f"updated {path} to {version}")
        return True

    ok = _sync(PUBSPEC, r"^version:\s*.*$", f"version: {version}")
    ok = _sync(INIT, r'^__version__\s*=\s*.*$', f"__version__ = \"{version}\"") and ok
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
