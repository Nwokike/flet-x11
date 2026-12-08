# flet-x11

**Embedded Termux:X11 (Xlorie) native display for Flet Android apps.**

`flet-x11` puts a real X11 display inside a Flet app: the X server
(`libXlorie.so`, from [Termux:X11](https://github.com/termux/termux-x11)) runs as
an `app_process` child, and a native Android Activity renders it with EGL. No
WebView, no noVNC, no RFB, no WebSocket.

- **Native rendering and input.** Termux:X11's `LorieView` renders into a
  `Surface`; touch/trackpad modes, pinch zoom, soft keyboard/IME, hardware
  keyboard scancodes, extra keys, clipboard and PiP are the upstream Android UI.
- **Single APK.** The Termux:X11 Java UI, resources, AIDL and `libXlorie.so` are
  packaged as a library AAR and merged into the app by Flutter's plugin loader.
- **Multiple displays.** Each display gets an X server, a Unix socket
  (`$TMPDIR/.X11-unix/X<N>`) and a tagged Activity.
- **GPLv3.** The extension is GPL-3.0-only because it vendors Termux:X11. The
  app embedding it must provide the corresponding source (this repository, the
  adaptation patch and the pinned upstream source).

## Status

Alpha. The packaging, data staging, server/Activity helpers and the example APK
are complete, but the Android side must be verified on a device: `app_process`
hidden-API access, the `:x11` process, the EGL surface and the Activity
lifecycle are device behaviours that CI cannot exercise. The production
integration lives in
[`Nwokike/proot-distro`](https://github.com/Nwokike/proot-distro).

## Requirements

- Flet **1.1.2** (the extension is built and tested against it; the app's exact
  Flet pin must match the `flet-cli` version used to build).
- Android 7.0+ (`minSdk 24`), `arm64-v8a` and/or `x86_64`.
- The app must keep **legacy native-library packaging**
  (`[tool.flet.android].legacy_packaging = true`, already set in the example)
  so `libXlorie.so` is extracted to `nativeLibraryDir`, where the `app_process`
  server loads it — this also compresses the `.so` files and shrinks the APK
  significantly versus modern packaging. Keep `target_arch` within the AAR's
  shipped ABIs (`arm64-v8a`, `x86_64`): an ABI without `libXlorie.so` in the
  AAR produces an APK with no X server.

## Install

Until the package lands on PyPI, install the built wheel from this
repository's GitHub release (the tag workflow attaches it; it carries the
Termux:X11 AAR and the xkb/font data inside):

```toml
[project]
dependencies = ["flet==1.1.2", "flet-x11==0.1.2"]

[tool.uv.sources]
flet-x11 = { url = "https://github.com/Nwokike/flet-x11/releases/download/v0.1.2/flet_x11-0.1.2-py3-none-any.whl" }

# The Activity/paths bridge imports jnius lazily. Flet only ships pyjnius in
# the Android Python runtime when it is declared here.
[tool.flet.android]
dependencies = ["pyjnius==1.9.0"]
```

and pass the same wheel to the build's pip step via `PIP_FIND_LINKS`:

```sh
curl -L -o wheels/flet_x11-0.1.2-py3-none-any.whl   https://github.com/Nwokike/flet-x11/releases/download/v0.1.2/flet_x11-0.1.2-py3-none-any.whl
PIP_FIND_LINKS=wheels uv run flet build apk
```

A plain `git` dependency is **not** enough for this extension: the AAR is
built in CI and never committed, so a source checkout ships without it —
always install the built wheel. Once PyPI publishing is configured, a normal
`flet-x11==0.1.2` pin replaces both snippets.

The extension is Android-only. Importing it on desktop is safe; the Activity
and server helpers raise `X11UnavailableError` when the Android runtime is
absent.

## Use

The host app owns the guest session (proot-distro login, PulseAudio, DBus and
guest notifications). `flet-x11` owns the display:

```python
from flet_x11 import activity, data, paths, server

runtime = paths.files_dir() / "x11"
tmp = runtime / "tmp"
tmp.mkdir(parents=True, exist_ok=True)
xkb = data.ensure_xkb_dir(runtime)

env = server.server_env(
    apk=paths.apk_path(),
    native_dir=paths.native_library_dir(),
    host=paths.host_package(),
    tmpdir=tmp,
    xkb_root=xkb,
)
process = server.start_server(
    server.server_argv(0, "ubuntu-0", host=paths.host_package()),
    env,
)
server.wait_for_socket(server.socket_path(tmp, 0), process=process)
activity.start_activity("ubuntu-0")

# ... later
activity.stop_activity("ubuntu-0")
server.stop_process(process)
```

`server.server_argv()` passes `-ac` and `-tag <tag>`; the guest environment is
`DISPLAY=:N` with **no** `XAUTHORITY` (the socket is app-private and local
UID based). `activity.consume_closed_marker(tag)` reports when the user closes
the native window (`MainActivity.onDestroy` writes the marker); the host should
then stop the guest and the server.

### Settings

Termux:X11's own preferences screen is exported by the AAR:

```python
activity.open_preferences()
```

It covers output resolution/scaling, touch mode, extra keys, clipboard, keyboard
and PiP. The host app only needs its own login/audio/display-number options.

## How it is built

All builds run in GitHub Actions; nothing is built locally.

- `aar/` is a Java/resource-only Android library. `libXlorie.so` is the prebuilt
  upstream binary extracted from a hash-pinned Termux:X11 nightly APK (arm64-v8a
  and x86_64); there is no NDK/CMake build.
- `scripts/sync_termux_x11.py` proves the vendored tree is exactly the pinned
  upstream commit plus `vendor/ADAPTATIONS.patch`, and that the `.so` files match
  the APK. CI runs `--check --upstream <checkout> --apk <apk>`.
- `aar/lorie/src/main/jniLibs` also ships Xorg's `libxkbcomp.so` and its pinned
  X11 closure. The X server invokes `PREFIX/bin/xkbcomp` at startup; the host
  creates that link next to `PREFIX/bin/sh` (see `server_env`). The package
  pins and output hashes are in `vendor/xkbcomp.json`; `--check` verifies them.
- `scripts/stage_x11_data.py` stages the pinned `xkeyboard-config`, Latin bitmap
  fonts and the three DejaVu TTF faces into `src/flet_x11/data`, so a bare
  container has readable text.
- The Flutter package (`src/flutter/flet_x11`) is a packaging-only plugin: a
  no-op `FletX11Plugin` makes Flutter include its Gradle module, merge the AAR's
  manifest/resources/jniLibs, and register the extension. The AAR itself is
  placed into `android/repo/…/lorie-0.1.0.aar` (a Maven-layout repo, because AGP rejects raw
local AAR file dependencies when building the plugin AAR) by the build workflow
before `uv build`.
- `examples/flet_x11_example` is an Android smoke test: start the server, wait
  for the socket, open the Activity, stop. CI builds a split-per-ABI APK and
  attaches it to the release.

### Updating Termux:X11

1. Bump `vendor/UPSTREAM.json` (commit, APK URL/sha256) and `aar/lorie/build.gradle` (`VERSION_NAME`, `COMMIT`).
2. Run `python scripts/sync_termux_x11.py --refresh` (downloads the pinned source/APK, reapplies the patch, verifies and updates the hashes).
3. If the xkbcomp pins rotate, re-extract the closure into `jniLibs` and update `vendor/xkbcomp.json`; `--check` verifies the output hashes.
4. Review the adaptation diff, commit, tag; CI rebuilds the AAR/wheel/APK.

The adaptation is intentionally small (manifest, `LorieApp` ContextWrapper,
`MainActivity` lifecycle marker, `CmdEntryPoint` native-dir/host-package env).
No behavior is forked.

## Verification

- **CI:** ruff/pytest, Dart analyze/test, vendored-tree/APK hash check, AAR
  build, wheel build, example APK build.
- **Device (example APK):** start display; the native Activity opens, the server
  log shows `dix_main`, closing the Activity stops the server through the marker.
- **Device (proot-distro):** full desktop, app-only preset, guest notifications,
  PulseAudio playback/mic, multiple displays, exit cleanup.

## Limitations

- Android only; no iOS/desktop display.
- No LAN/browser/tunnel sharing in this extension (the host app removed it).
- No launcher/home-screen shortcuts (separate extension, later).
- The UI is Termux:X11's, not a custom Andronix-style toolbar; branding can be
  overridden with app resources (`lorie_app_name`, icon).
- App-only displays without a window manager may open apps at their default size.

## License

GPL-3.0-only. Termux:X11 is GPLv3; its full license and the native dependency
notices are in `vendor/`. The pinned upstream source is identified in
`vendor/UPSTREAM.json`, and `vendor/ADAPTATIONS.patch` contains every local
change.
