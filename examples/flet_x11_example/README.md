# flet-x11 example

A minimal Android smoke test for the embedded Termux:X11 display.

The example starts the Xlorie X server as an `app_process` child, waits for the
Unix socket, and opens the native `:x11` Activity. There is no guest app in this
example, so the display is empty; the point is to verify that the AAR, manifest,
server process and Activity work on a device. The full desktop/app test lives in
`Nwokike/proot-distro`.

Build a sideloadable APK from the repo root:

```sh
uv build --wheel --out-dir wheels/ .
cd examples/flet_x11_example
PIP_FIND_LINKS=../../wheels uv run flet build apk --split-per-abi
```

GitHub Actions runs the same steps on every tag.
