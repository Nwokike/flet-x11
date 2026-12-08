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
import shlex
import signal
import subprocess
import threading
import time
from collections.abc import Sequence
from pathlib import Path

APP_PROCESS = "/system/bin/app_process"
MAIN_CLASS = "com.termux.x11.CmdEntryPoint"
DEFAULT_SOCKET_TIMEOUT = 20.0
DEFAULT_POLL_INTERVAL = 0.25
_PREFIX_LOCK = threading.Lock()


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


def _default_app_root() -> Path:
    """The host app's private root (``<files>/..``), resolved lazily."""
    from .paths import files_dir

    return files_dir().parent


def prepare_server_prefix(native_dir: str | Path, app_root: str | Path) -> Path:
    """Give Xlorie the Termux-prefix layout it invokes by absolute path.

    Xorg runs ``<PREFIX>/bin/sh -c "<PREFIX>/bin/xkbcomp ..."``. ``sh`` is a
    symlink to the platform shell. ``xkbcomp`` is a tiny launcher: the X server
    process itself must keep Android's default linker path, because the APK
    native directory also contains Termux's libcrypto and loading it for
    app_process breaks the system libsqlite ("cannot locate symbol
    OpenSSL_add_all_algorithms"). The launcher exports the native directory
    only for the xkbcomp child, whose closure lives beside libXlorie.so.
    """
    app_root = Path(app_root)
    native_dir = Path(native_dir)
    xkbcomp = native_dir / "libxkbcomp.so"
    if not xkbcomp.is_file():
        raise X11ServerError(
            f"{xkbcomp} is missing; the flet-x11 wheel must ship the xkbcomp "
            "closure next to libXlorie.so"
        )
    bin_dir = app_root / "bin"
    with _PREFIX_LOCK:
        bin_dir.mkdir(parents=True, exist_ok=True)
        sh_link = bin_dir / "sh"
        if not (sh_link.is_symlink() and Path(os.readlink(sh_link)) == Path("/system/bin/sh")):
            with contextlib.suppress(FileNotFoundError):
                sh_link.unlink()
            os.symlink("/system/bin/sh", sh_link)

        launcher = bin_dir / "xkbcomp"
        script = (
            "#!/system/bin/sh\n"
            f"export LD_LIBRARY_PATH={shlex.quote(str(native_dir))}\n"
            f'exec {shlex.quote(str(xkbcomp))} "$@"\n'
        )
        if not launcher.is_file() or launcher.read_text(encoding="utf-8") != script:
            # Remove a stale symlink first: write_text would follow it and
            # overwrite libxkbcomp.so itself.
            with contextlib.suppress(FileNotFoundError):
                launcher.unlink()
            launcher.write_text(script, encoding="utf-8")
            launcher.chmod(0o755)
    return app_root


def server_env(
    *,
    apk: str,
    native_dir: str,
    host: str,
    tmpdir: str | Path,
    xkb_root: str | Path,
    app_root: str | Path | None = None,
    base_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """The environment for ``app_process``.

    Both ``LD_LIBRARY_PATH`` and ``LD_PRELOAD`` are dropped: the server must
    load Android's platform libraries (the APK native directory also contains
    Termux's libcrypto, which breaks system libsqlite for app_process).
    xkbcomp gets its pinned closure from the launcher script that
    :func:`prepare_server_prefix` writes. ``PREFIX``/``HOME`` are the
    app-private root that launcher lives under.
    """
    app_root = Path(app_root) if app_root is not None else _default_app_root()
    prepare_server_prefix(native_dir, app_root)

    env = dict(os.environ if base_env is None else base_env)
    env.pop("LD_PRELOAD", None)
    env.pop("LD_LIBRARY_PATH", None)
    env["CLASSPATH"] = str(apk)
    env["TERMUX_X11_NATIVE_LIBRARY_DIR"] = str(native_dir)
    env["TERMUX_X11_HOST_PACKAGE"] = str(host)
    runtime_dir = app_root / "runtime"
    runtime_dir.mkdir(mode=0o700, exist_ok=True)
    env["PREFIX"] = str(app_root)
    env["HOME"] = str(app_root)
    env["PATH"] = f"{app_root / 'bin'}:/system/bin:/system/xbin"
    env["TMPDIR"] = str(tmpdir)
    env["XDG_RUNTIME_DIR"] = str(runtime_dir)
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
