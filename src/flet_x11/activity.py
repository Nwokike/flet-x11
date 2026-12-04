"""Android Activity/Binder glue for the embedded X11 display.

The X11 Activity runs in a private ``:x11`` process and is private to the host
app, so the host can start it directly (same UID). A display is identified by
a tag carried in the Intent data (the same ``-tag`` the X server was started
with); Termux:X11 relaunches it as ``MainActivityTagged`` so several displays
can live side by side.
"""

from __future__ import annotations

import re
from pathlib import Path

from .paths import X11UnavailableError, files_dir

ACTIVITY_CLASS = "com.termux.x11.MainActivity"
PREFERENCES_CLASS = "com.termux.x11.LoriePreferences"
ACTION_STOP = "com.termux.x11.ACTION_STOP"
EXTRA_DOCUMENT_TAG = "document_tag"

_SAFE_TAG = re.compile(r"[^A-Za-z0-9._-]")


def safe_tag(tag: str) -> str:
    """The tag as MainActivity writes it into its closed-marker filename."""
    return _SAFE_TAG.sub("_", str(tag or ""))


def _activity():
    from .paths import _activity as get_activity

    return get_activity()


def _classes():
    """(Intent, ComponentName, Uri) from jnius, imported lazily."""
    from jnius import autoclass

    return (
        autoclass("android.content.Intent"),
        autoclass("android.content.ComponentName"),
        autoclass("android.net.Uri"),
    )


def start_activity(tag: str) -> None:
    """Open (or focus) the native X11 Activity for ``tag``."""
    if not tag:
        raise ValueError("tag must not be empty")
    activity = _activity()
    intent_cls, component_cls, uri_cls = _classes()
    intent = intent_cls()
    intent.setComponent(component_cls(str(activity.getPackageName()), ACTIVITY_CLASS))
    # A schemeless data URI is the documented "-d <tag>" form; MainActivity
    # relaunches itself as the tagged window and returns.
    intent.setData(uri_cls.parse(str(tag)))
    intent.addFlags(intent_cls.FLAG_ACTIVITY_NEW_TASK)
    activity.startActivity(intent)


def stop_activity(tag: str) -> None:
    """Ask the X11 Activity to finish (the server is stopped separately)."""
    if not tag:
        return
    activity = _activity()
    intent_cls, _component_cls, _uri_cls = _classes()
    intent = intent_cls()
    intent.setAction(ACTION_STOP)
    intent.setPackage(str(activity.getPackageName()))
    intent.putExtra(EXTRA_DOCUMENT_TAG, str(tag))
    activity.sendBroadcast(intent)


def open_preferences() -> None:
    """Open Termux:X11's own preferences screen (exported Activity)."""
    activity = _activity()
    intent_cls, component_cls, _uri_cls = _classes()
    intent = intent_cls()
    intent.setComponent(component_cls(str(activity.getPackageName()), PREFERENCES_CLASS))
    intent.setAction(intent_cls.ACTION_MAIN)
    intent.addFlags(intent_cls.FLAG_ACTIVITY_NEW_TASK)
    activity.startActivity(intent)


def closed_marker_path(tag: str) -> Path:
    return files_dir() / "x11-closed" / safe_tag(tag)


def consume_closed_marker(tag: str) -> bool:
    """True once the user closed the Activity for ``tag``.

    MainActivity writes the marker from ``onDestroy`` when ``isFinishing()``;
    the host polls this while the display is open.
    """
    path = closed_marker_path(tag)
    try:
        path.unlink()
    except OSError:
        return False
    return True


def clear_closed_markers() -> None:
    """Remove stale markers left by a previous process."""
    directory = files_dir() / "x11-closed"
    try:
        for path in directory.iterdir():
            if path.is_file():
                path.unlink()
    except OSError:
        return


__all__ = [
    "ACTION_STOP",
    "ACTIVITY_CLASS",
    "EXTRA_DOCUMENT_TAG",
    "PREFERENCES_CLASS",
    "X11UnavailableError",
    "clear_closed_markers",
    "closed_marker_path",
    "consume_closed_marker",
    "open_preferences",
    "safe_tag",
    "start_activity",
    "stop_activity",
]
