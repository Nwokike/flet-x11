from __future__ import annotations

import sys

from flet_x11 import data


def test_stage_copies_a_package_tree(tmp_path, monkeypatch) -> None:
    package = tmp_path / "fakepkg"
    (package / "data" / "xkb" / "symbols").mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "data" / "xkb" / "symbols" / "us").write_text("xkb_keymap { };\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    try:
        dest = tmp_path / "out"
        assert data._stage("fakepkg", "data/xkb", dest, "v1") is True
        assert (dest / "symbols" / "us").read_text(encoding="utf-8").startswith("xkb_keymap")
        # Same version: no recopy, still true.
        assert data._stage("fakepkg", "data/xkb", dest, "v1") is True
        # Different version: recopy.
        assert data._stage("fakepkg", "data/xkb", dest, "v2") is True
    finally:
        sys.path.remove(str(tmp_path))


def test_stage_missing_package_returns_false(tmp_path) -> None:
    assert data._stage("definitely_not_installed_pkg", "data/xkb", tmp_path / "out", "v1") is False
