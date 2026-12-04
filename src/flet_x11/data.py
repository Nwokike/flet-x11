"""Stage the xkb/font data the X server and guest apps need.

The data is package data inside this wheel (``flet_x11/data/...``). The copy
uses ``importlib.resources`` because the Android runtime imports pip packages
from a ZIP, where a ``__file__``-relative path does not exist.
"""

from __future__ import annotations

import logging
import shutil
from importlib import resources
from pathlib import Path

logger = logging.getLogger(__name__)

_X11_DATA = "flet_x11"


def _copy_tree(node, target: Path) -> None:
    for entry in node.iterdir():
        out = target / entry.name
        if entry.is_dir():
            out.mkdir(exist_ok=True)
            _copy_tree(entry, out)
        else:
            out.write_bytes(entry.read_bytes())


def _stage(package: str, resource: str, dest: Path, version: str) -> bool:
    try:
        root = resources.files(package) / resource
        if not root.is_dir():
            return False
    except Exception as exc:  # package missing on desktop/dev
        logger.debug("%s/%s unavailable: %s", package, resource, exc)
        return False
    marker = dest / ".version"
    if marker.is_file() and marker.read_text(encoding="utf-8").strip() == version:
        return True
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True, exist_ok=True)
    _copy_tree(root, dest)
    marker.write_text(version, encoding="utf-8")
    logger.info("staged %s/%s at %s", package, resource, dest)
    return True


def _version() -> str:
    try:
        from . import __version__

        return str(__version__)
    except Exception:
        return ""


def _stage_first(resource: str, dest: Path) -> Path | None:
    version = _version()
    if _stage(_X11_DATA, resource, dest, version):
        return dest
    return None


def ensure_xkb_dir(runtime_root: str | Path) -> Path | None:
    """Stage xkeyboard-config for ``XKB_CONFIG_ROOT``."""
    return _stage_first("data/xkb", Path(runtime_root) / "xkb")


def ensure_core_fonts_dir(runtime_root: str | Path) -> Path | None:
    """Stage the bundled X bitmap fonts for the server's ``-fp``."""
    return _stage_first("data/fonts/misc", Path(runtime_root) / "fonts")


def ensure_ttf_dir(runtime_root: str | Path) -> Path | None:
    """Stage the bundled DejaVu TrueType fonts for guest Xft/fontconfig."""
    return _stage_first("data/fonts/ttf", Path(runtime_root) / "ttf")


__all__ = [
    "ensure_core_fonts_dir",
    "ensure_ttf_dir",
    "ensure_xkb_dir",
]
