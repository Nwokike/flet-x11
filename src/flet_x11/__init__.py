"""Embedded Termux:X11 (Xlorie) display for Flet Android apps.

The native display is an Android Activity shipped by the ``lorie`` AAR; the X
server is started as an ``app_process`` child by :mod:`flet_x11.server`. This
package contains only the host-side helpers (paths, argv/env, Activity intents,
data staging). It does not import jnius at module import time so it can be
imported on desktop for tests and tooling.
"""

from __future__ import annotations

__version__ = "0.1.1"

__all__ = ["__version__"]
