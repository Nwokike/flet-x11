from __future__ import annotations

import shlex
import subprocess
import time

import pytest

from flet_x11.server import (
    X11ServerError,
    clean_display_files,
    lock_paths,
    server_argv,
    server_env,
    socket_path,
    stop_process,
    wait_for_socket,
)


def test_server_argv_contains_display_ac_and_tag() -> None:
    argv = server_argv(7, "ubuntu-7", host="ng.kiri.prootdistro")
    assert argv[:4] == [
        "/system/bin/app_process",
        "-Xnoimage-dex2oat",
        "/",
        "--nice-name=x11 ng.kiri.prootdistro :7",
    ]
    assert argv[4] == "com.termux.x11.CmdEntryPoint"
    assert argv[5:8] == [":7", "-ac", "-tag"]
    assert argv[8] == "ubuntu-7"


def test_server_argv_appends_extra_args() -> None:
    argv = server_argv(0, "t", host="pkg", extra_args=["-dpi", "120"])
    assert argv[-2:] == ["-dpi", "120"]


def test_server_argv_rejects_bad_input() -> None:
    with pytest.raises(ValueError):
        server_argv(0, "", host="pkg")
    with pytest.raises(ValueError):
        server_argv(100, "t", host="pkg")


def test_server_env_sets_termux_prefix_and_keeps_platform_linker(tmp_path) -> None:
    native = tmp_path / "native"
    native.mkdir()
    (native / "libxkbcomp.so").write_bytes(b"x")
    app_root = tmp_path / "app"
    app_root.mkdir()

    env = server_env(
        apk="/data/app/base.apk",
        native_dir=str(native),
        host="ng.kiri.prootdistro",
        tmpdir="/tmp/rootfs",
        xkb_root="/tmp/xkb",
        app_root=app_root,
        base_env={
            "PATH": "/system/bin",
            "LD_LIBRARY_PATH": "/bad",
            "LD_PRELOAD": "/bad.so",
        },
    )
    assert env["CLASSPATH"] == "/data/app/base.apk"
    assert env["TERMUX_X11_NATIVE_LIBRARY_DIR"] == str(native)
    assert env["TERMUX_X11_HOST_PACKAGE"] == "ng.kiri.prootdistro"
    assert env["PREFIX"] == str(app_root)
    assert env["HOME"] == str(app_root)
    assert env["TMPDIR"] == "/tmp/rootfs"
    assert env["XDG_RUNTIME_DIR"] == str(app_root / "runtime")
    assert env["XKB_CONFIG_ROOT"] == "/tmp/xkb"
    # app_process must load Android's platform crypto/sqlite, not the Termux
    # libcrypto that sits in the APK native dir for QEMU/PulseAudio.
    assert "LD_LIBRARY_PATH" not in env
    assert "LD_PRELOAD" not in env
    assert env["PATH"] == f"{app_root}/bin:/system/bin:/system/xbin"
    assert (app_root / "bin" / "sh").is_symlink()
    launcher = app_root / "bin" / "xkbcomp"
    assert launcher.is_file() and not launcher.is_symlink()
    assert launcher.stat().st_mode & 0o111
    text = launcher.read_text(encoding="utf-8")
    assert f"export LD_LIBRARY_PATH={shlex.quote(str(native))}" in text
    assert f'exec {shlex.quote(str(native / "libxkbcomp.so"))} "$@"' in text


def test_server_env_requires_xkbcomp(tmp_path) -> None:
    with pytest.raises(X11ServerError, match="xkbcomp"):
        server_env(
            apk="/data/app/base.apk",
            native_dir=str(tmp_path / "native"),
            host="pkg",
            tmpdir=tmp_path / "rootfs",
            xkb_root=tmp_path / "xkb",
            app_root=tmp_path / "app",
        )


def test_socket_and_lock_paths(tmp_path) -> None:
    assert socket_path(tmp_path, 3) == tmp_path / ".X11-unix" / "X3"
    assert lock_paths(tmp_path, 3) == [tmp_path / ".X3-lock", tmp_path / ".tX3-lock"]


def test_clean_display_files_removes_socket_and_locks(tmp_path) -> None:
    sock = socket_path(tmp_path, 1)
    sock.parent.mkdir(parents=True)
    sock.write_bytes(b"")
    for lock in lock_paths(tmp_path, 1):
        lock.write_bytes(b"")
    clean_display_files(tmp_path, 1)
    assert not sock.exists()
    assert all(not lock.exists() for lock in lock_paths(tmp_path, 1))


def test_wait_for_socket_success(tmp_path) -> None:
    target = tmp_path / "X0"
    target.write_bytes(b"")
    wait_for_socket(target, timeout=0.2, interval=0.01)


def test_wait_for_socket_reports_server_exit(tmp_path) -> None:
    class Dead:
        returncode = 3

        def poll(self):
            return 3

    with pytest.raises(X11ServerError, match="code 3"):
        wait_for_socket(tmp_path / "X0", process=Dead(), timeout=0.2, interval=0.01)


def test_stop_process_terminates_a_real_process() -> None:
    process = subprocess.Popen(["sleep", "30"], start_new_session=True)
    stop_process(process, timeout=2.0)
    deadline = time.monotonic() + 2
    while process.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    assert process.poll() is not None
