"""Start the embedded Xlorie server and open the native X11 Activity.

Android only. On desktop the buttons report the unavailable-runtime error
instead of crashing, so the example can still be imported and packaged.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading

import flet as ft

from flet_x11 import activity, data, paths, server


class X11Example:
    def __init__(self, page: ft.Page) -> None:
        self.page = page
        self.process = None
        self.tag = "example-0"
        self.display = 0
        self.status = ft.Text("Ready", size=12)
        self.log = ft.TextField(
            label="Server log",
            multiline=True,
            min_lines=6,
            max_lines=12,
            read_only=True,
            expand=True,
        )

    def _append(self, line: str) -> None:
        async def _do() -> None:
            self.log.value = (self.log.value or "") + line + "\n"
            self.page.update()

        # run_task needs a coroutine function — a sync handler raises TypeError.
        self.page.run_task(_do)

    def _pump(self, process) -> None:
        if process.stdout is None:
            return
        for raw in process.stdout:
            self._append(raw.decode("utf-8", "replace").rstrip())

    async def start(self, _e=None) -> None:
        try:
            self.status.value = "Starting…"
            self.page.update()
            runtime = paths.files_dir() / "x11-example"
            tmp = runtime / "tmp"
            tmp.mkdir(parents=True, exist_ok=True)
            xkb = data.ensure_xkb_dir(runtime)
            if xkb is None:
                raise RuntimeError("xkb data is missing from the wheel")
            server.clean_display_files(tmp, self.display)
            env = server.server_env(
                apk=paths.apk_path(),
                native_dir=paths.native_library_dir(),
                host=paths.host_package(),
                tmpdir=tmp,
                xkb_root=xkb,
            )
            argv = server.server_argv(self.display, self.tag, host=paths.host_package())
            self.process = server.start_server(argv, env)
            threading.Thread(target=self._pump, args=(self.process,), daemon=True).start()
            server.wait_for_socket(server.socket_path(tmp, self.display), process=self.process)
            activity.start_activity(self.tag)
            self.status.value = f"Running :{self.display} (tag {self.tag})"
            self.page.run_task(self._watch_activity)
        except Exception as exc:  # show the real reason on screen
            self.status.value = f"Failed: {exc}"
            self._append(str(exc))
            await self.stop()
        finally:
            self.page.update()

    async def stop(self, _e=None) -> None:
        with contextlib.suppress(Exception):
            activity.stop_activity(self.tag)
        server.stop_process(self.process)
        self.process = None
        self.status.value = "Stopped"
        self.page.update()

    async def _watch_activity(self) -> None:
        while self.process is not None:
            if activity.consume_closed_marker(self.tag):
                self._append("the native display was closed")
                await self.stop()
                return
            await asyncio.sleep(0.5)

    def preferences(self, _e=None) -> None:
        try:
            activity.open_preferences()
        except Exception as exc:
            self.status.value = f"Preferences unavailable: {exc}"
            self.page.update()


def main(page: ft.Page) -> None:
    page.title = "Flet X11 Example"
    example = X11Example(page)
    page.add(
        ft.Column(
            controls=[
                ft.Text("Embedded Termux:X11 display", size=18, weight=ft.FontWeight.BOLD),
                ft.Text(
                    "Starts the Xlorie server in an app_process child, waits for "
                    "the Unix socket, and opens the native :x11 Activity.",
                    size=12,
                ),
                example.status,
                ft.Row(
                    controls=[
                        ft.FilledButton("Start display", on_click=example.start),
                        ft.OutlinedButton("Stop", on_click=example.stop),
                        ft.OutlinedButton("X11 settings", on_click=example.preferences),
                    ],
                    wrap=True,
                ),
                example.log,
            ],
            spacing=10,
            expand=True,
        )
    )


ft.run(main)
