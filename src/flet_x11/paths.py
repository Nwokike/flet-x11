"""Android paths and context lookups for the embedded X11 display.

Everything here is lazy: importing this module on desktop is harmless, and the
jnius calls only run when a helper is actually used on Android.
"""

from __future__ import annotations

import os
from pathlib import Path


class X11UnavailableError(RuntimeError):
    """Raised when the embedded display is used outside a packaged Android app."""


def _activity():
    """The current Flet/serious_python Activity, or raise a clear error."""
    try:
        from jnius import autoclass
    except Exception as exc:  # desktop, or a runtime without pyjnius
        raise X11UnavailableError(
            "the embedded X11 display needs the Android app runtime (pyjnius is unavailable)"
        ) from exc
    try:
        activity = autoclass("com.flet.serious_python_android.PythonActivity").mActivity
    except Exception as exc:
        raise X11UnavailableError("the Flet Android Activity is not available") from exc
    if activity is None:
        raise X11UnavailableError("the Flet Android Activity is not ready yet")
    return activity


def host_package() -> str:
    """The host app's package name (e.g. ``ng.kiri.prootdistro``)."""
    return str(_activity().getPackageName())


def apk_path() -> str:
    """The host APK path, used as the app_process CLASSPATH."""
    activity = _activity()
    info = activity.getApplicationInfo()
    value = str(info.sourceDir)
    if not value:
        value = str(activity.getPackageCodePath())
    if not value:
        raise X11UnavailableError("could not determine the host APK path")
    return value


def native_library_dir() -> str:
    """The directory the app's native libraries were extracted into.

    proot-distro builds with legacy native-library packaging, so this is a real
    directory containing ``libXlorie.so``. ``ANDROID_NATIVE_LIBRARY_DIR`` is the
    same value exposed by serious_python and is checked first because it is
    available even when the ApplicationInfo field is empty on some images.
    """
    from_env = os.environ.get("ANDROID_NATIVE_LIBRARY_DIR", "")
    if from_env and Path(from_env).is_dir():
        return from_env
    info = _activity().getApplicationInfo()
    value = str(getattr(info, "nativeLibraryDir", "") or "")
    if not value or not Path(value).is_dir():
        raise X11UnavailableError(
            "the app's native-library directory is unavailable; is legacy packaging enabled?"
        )
    return value


def files_dir() -> Path:
    """The app's private files directory (shared by every app process)."""
    return Path(str(_activity().getFilesDir().getAbsolutePath()))
