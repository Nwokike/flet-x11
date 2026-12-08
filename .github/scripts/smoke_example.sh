#!/usr/bin/env bash
# Minimal on-device smoke test for the flet-x11 example APK.
#
# It proves the parts CI cannot see at build time: pyjnius is packaged, the
# Xlorie app_process starts, the X socket appears and the :x11 Activity opens.
# The example intentionally starts a bare X server (black root window), so a
# non-black screenshot is NOT a valid assertion here.
set -euo pipefail

APK="${1:?usage: smoke_example.sh <x86_64 apk>}"
OUT="${RUNNER_TEMP:-/tmp}/x11-smoke"
mkdir -p "$OUT"

fail() {
  echo "::error::$*"
  timeout 60 adb logcat -d > "$OUT/logcat.txt" 2>&1 || true
  timeout 30 adb shell dumpsys activity activities > "$OUT/activities.txt" 2>&1 || true
  timeout 30 adb shell dumpsys window windows > "$OUT/windows.txt" 2>&1 || true
  timeout 30 adb exec-out screencap -p > "$OUT/failure.png" 2>&1 || true
  exit 1
}

timeout 30 adb root >/dev/null 2>&1 || true
timeout 120 adb wait-for-device || fail "the emulator did not come back after adb root"
adb shell settings put global window_animation_scale 0 || true
adb shell settings put global transition_animation_scale 0 || true
adb shell settings put global animator_duration_scale 0 || true

timeout 180 adb install -r "$APK" || fail "APK install failed"

pkg="$(adb shell pm list packages | sed 's/^package://' | tr -d '\r' | grep -i fletx | head -1)"
[ -n "$pkg" ] || fail "the example package is not installed"
echo "package: $pkg"

timeout 30 adb shell monkey -p "$pkg" -c android.intent.category.LAUNCHER 1 >/dev/null 2>&1 || true
sleep 8

# Flutter exposes the button as an accessibility node; if it does not, fall
# back to the first button's position in the example's top-aligned column.
timeout 30 adb shell uiautomator dump /sdcard/x11-ui.xml >/dev/null 2>&1 || true
timeout 15 adb pull /sdcard/x11-ui.xml "$OUT/ui-before.xml" >/dev/null 2>&1 || true
coords="$(python3 - "$OUT/ui-before.xml" <<'PY'
import re, sys
try:
    xml = open(sys.argv[1], encoding="utf-8").read()
except OSError:
    sys.exit(0)
m = re.search(r'text="Start display"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', xml)
if not m:
    m = re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"[^>]*text="Start display"', xml)
if m:
    x1, y1, x2, y2 = map(int, m.groups())
    print((x1 + x2) // 2, (y1 + y2) // 2)
PY
)"
if [ -n "$coords" ]; then
  echo "tapping Start display at $coords"
  # shellcheck disable=SC2086
  timeout 20 adb shell input tap $coords
else
  size="$(timeout 20 adb shell wm size | tr -d '\r' | awk -F'[: x]+' '{print $3" "$4}')"
  width="${size%% *}"
  height="${size##* }"
  # Start display is the leftmost button in the example's row.
  x=$((width * 15 / 100))
  y=$((height * 22 / 100))
  echo "::warning::Start display node not found; tapping $x $y"
  timeout 20 adb shell input tap "$x" "$y"
fi
sleep 20

timeout 60 adb logcat -d > "$OUT/logcat.txt" 2>&1 || true
timeout 30 adb shell dumpsys activity activities > "$OUT/activities.txt" 2>&1 || true
timeout 30 adb shell dumpsys window windows > "$OUT/windows.txt" 2>&1 || true
timeout 30 adb exec-out screencap -p > "$OUT/final.png" 2>&1 || true

if grep -Eq 'pyjnius is unavailable|X11UnavailableError|Failed to load native library' "$OUT/logcat.txt"; then
  fail "the Android runtime/pyjnius bridge failed (see logcat)"
fi
if grep -Eq 'xkbcomp: (not found|No such file)|xkbcomp.*failed|Cannot open display|Fatal server error' "$OUT/logcat.txt"; then
  fail "the X server host contract failed (see logcat)"
fi

sock="/data/user/0/$pkg/files/x11-example/tmp/.X11-unix/X0"
kind="$(timeout 20 adb shell "stat -c %F '$sock' 2>/dev/null" | tr -d '\r')"
if [ "$kind" != "socket" ]; then
  fail "the X socket $sock was not created (stat: ${kind:-missing})"
fi

if ! grep -Eq 'com\.termux\.x11\.MainActivity|android:process=":x11"|com\.termux\.x11\.MainActivity\$MainActivityTagged' "$OUT/activities.txt"; then
  fail "the native :x11 Activity did not open"
fi

echo "X11 smoke test passed: pyjnius packaged, Xlorie alive, socket + Activity present"
