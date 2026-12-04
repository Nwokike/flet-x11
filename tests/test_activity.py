from __future__ import annotations

from flet_x11 import activity


def test_safe_tag_replaces_unsafe_characters() -> None:
    assert activity.safe_tag("ubuntu:0/x") == "ubuntu_0_x"
    assert activity.safe_tag("") == ""


def test_closed_marker_roundtrip(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(activity, "files_dir", lambda: tmp_path)
    path = activity.closed_marker_path("ubuntu:0")
    assert path == tmp_path / "x11-closed" / "ubuntu_0"
    assert activity.consume_closed_marker("ubuntu:0") is False
    path.parent.mkdir(parents=True)
    path.write_text("", encoding="utf-8")
    assert activity.consume_closed_marker("ubuntu:0") is True
    assert not path.exists()


def test_clear_closed_markers(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(activity, "files_dir", lambda: tmp_path)
    directory = tmp_path / "x11-closed"
    directory.mkdir(parents=True)
    (directory / "a").write_text("", encoding="utf-8")
    (directory / "b").write_text("", encoding="utf-8")
    activity.clear_closed_markers()
    assert not any(directory.iterdir())
