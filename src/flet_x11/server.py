"""Start the embedded Xlorie X server as an ``app_process`` child.

Termux:X11's server is normally started by its own app through a tiny loader
APK. Here the host app *is* the APK: the server's classes and ``libXlorie.so``
ship inside it, so ``CLASSPATH=<host.apk>`` plus
``com.termux.x11.CmdEntryPoint`` is enough. The server creates the X Unix
socket at ``$TMPDIR/.X11-unix/X<N>``; guest processes connect with
``DISPLAY=:N`` (no xauth, the socket is app-private and local UID based).
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import time
from collections.abc import Sequence
from pathlib import Path

APP_PROCESS = "/system/bin/app_process"
MAIN_CLASS = "com.termux.x11.CmdEntryPoint"
DEFAULT_SOCKET_TIMEOUT = 20.0
DEFAULT_POLL_INTERVAL = 0.25


class X11ServerError(RuntimeError):
    """The X server could not be started or did not create its socket."""


def socket_path(tmpdir: str | Path, display: int) -> Path:
    """The X Unix socket for ``display`` inside ``tmpdir``."""
    return Path(tmpdir) / ".X11-unix" / f"X{int(display)}"


def lock_paths(tmpdir: str | Path, display: int) -> list[Path]:
    """Lock files Xorg/Xvnc may leave behind for this display."""
    base = Path(tmpdir)
    n = int(display)
    return [base / f".X{n}-lock", base / f".tX{n}-lock"]


def clean_display_files(tmpdir: str | Path, display: int) -> None:
    """Remove a stale socket/lock. Call only for a display the app owns."""
    for path in [socket_path(tmpdir, display), *lock_paths(tmpdir, display)]:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            # A stale socket that cannot be removed is reported by the server;
            # do not turn a missing/stale lock into a startup crash here.
            pass


def server_env(
    *,
    apk: str,
    native_dir: str,
    host: str,
    tmpdir: str | Path,
    xkb_root: str | Path,
    base_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """The environment for ``app_process``.

    ``LD_LIBRARY_PATH``/``LD_PRELOAD`` are dropped: the server loads Android
    system libraries and must not inherit proot's payload paths. ``CLASSPATH``
    is the host APK so ``CmdEntryPoint`` resolves from the app's dex.
    """
    env = dict(os.environ if base_env is None else base_env)
    env.pop("LD_LIBRARY_PATH", None)
    env.pop("LD_PRELOAD", None)
    env["CLASSPATH"] = str(apk)
    env["TERMUX_X11_NATIVE_LIBRARY_DIR"] = str(native_dir)
    env["TERMUX_X11_HOST_PACKAGE"] = str(host)
    env["TMPDIR"] = str(tmpdir)
    env["XKB_CONFIG_ROOT"] = str(xkb_root)
    return env


def server_argv(
    display: int,
    tag: str,
    *,
    host: str,
    extra_args: Sequence[str] = (),
) -> list[str]:
    """The app_process command line for one display."""
    if not tag:
        raise ValueError("tag must not be empty")
    n = int(display)
    if not 0 <= n <= 99:
        raise ValueError(f"display must be 0-99, got {display!r}")
    return [
        APP_PROCESS,
        "-Xnoimage-dex2oat",
        "/",
        f"--nice-name=x11 {host} :{n}",
        MAIN_CLASS,
        f":{n}",
        "-ac",
        "-tag",
        str(tag),
        *[str(arg) for arg in extra_args],
    ]


def start_server(
    argv: Sequence[str],
    env: dict[str, str],
    *,
    cwd: str = "/",
) -> subprocess.Popen:
    """Spawn the server in its own process group so it can be torn down cleanly."""
    return subprocess.Popen(  # our own pinned argv
        [str(arg) for arg in argv],
        env=env,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        close_fds=True,
        start_new_session=True,
    )


def wait_for_socket(
    path: str | Path,
    *,
    process: subprocess.Popen | None = None,
    timeout: float = DEFAULT_SOCKET_TIMEOUT,
    interval: float = DEFAULT_POLL_INTERVAL,
) -> None:
    """Wait until the X socket exists, or fail with the server's exit code."""
    deadline = time.monotonic() + timeout
    target = Path(path)
    while time.monotonic() < deadline:
        if target.exists():
            return
        if process is not None and process.poll() is not None:
            raise X11ServerError(
                f"the X server exited with code {process.returncode} before creating {target}"
            )
        time.sleep(interval)
    raise X11ServerError(f"timed out waiting for the X socket {target}")


def stop_process(process: subprocess.Popen | None, *, timeout: float = 3.0) -> None:
    """SIGTERM the server's process group, then SIGKILL if it lingers."""
    if process is None or process.poll() is not None:
        return
    with contextlib.suppress(OSError):
        os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=timeout)
        return
    except subprocess.TimeoutExpired:
        pass
    with contextlib.suppress(OSError):
        os.killpg(process.pid, signal.SIGKILL)
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(timeout=timeout)
