#!/usr/bin/env python3
"""Vendor/check the pinned Termux:X11 source and libXlorie.so binaries.

The extension is built from a hash-pinned upstream commit plus a small,
reviewed adaptation patch (``vendor/ADAPTATIONS.patch``). This script proves
that the tree in ``aar/lorie/src/main`` is exactly upstream + that patch, and
that the shipped ``libXlorie.so`` files match the pinned nightly APK.

Usage:
    # CI: verify the committed tree against a fresh upstream checkout
    python scripts/sync_termux_x11.py --check --upstream /tmp/termux-x11

    # CI: also verify the native libraries against the pinned APK
    python scripts/sync_termux_x11.py --check --apk /tmp/termux-x11.apk

    # Maintainer: refresh the vendored tree from the pinned upstream/APK
    python scripts/sync_termux_x11.py --refresh

Stdlib only, like the app's payload builders. ``patch(1)`` is required for
--check --upstream and --refresh.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ROOT / "vendor"
UPSTREAM_JSON = VENDOR / "UPSTREAM.json"
XKB_MANIFEST = VENDOR / "xkbcomp.json"
PATCH = VENDOR / "ADAPTATIONS.patch"
AAR_MAIN = ROOT / "aar" / "lorie" / "src" / "main"
SOURCE_DIRS = ("java", "aidl", "res")
SOURCE_FILES = ("AndroidManifest.xml",)
NATIVE_ABIS = ("arm64-v8a", "x86_64")
TIMEOUT = 120.0
UA = "kiri-flet-x11-vendor/1.0 (+https://github.com/Nwokike/flet-x11)"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _load_pin() -> dict:
    return json.loads(UPSTREAM_JSON.read_text(encoding="utf-8"))


def _save_pin(pin: dict) -> None:
    UPSTREAM_JSON.write_text(json.dumps(pin, indent=2) + "\n", encoding="utf-8")


def _fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return response.read()


def _source_files(base: Path) -> set[str]:
    files: set[str] = set()
    for name in SOURCE_FILES:
        path = base / name
        if path.is_file():
            files.add(name)
    for name in SOURCE_DIRS:
        directory = base / name
        if directory.is_dir():
            files.update(
                str(path.relative_to(base)) for path in directory.rglob("*") if path.is_file()
            )
    return files


def _copy_source(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for name in SOURCE_FILES:
        path = src / name
        if path.is_file():
            shutil.copy2(path, dst / name)
    for name in SOURCE_DIRS:
        path = src / name
        if path.is_dir():
            target = dst / name
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(path, target)


def _apply_patch(tree: Path) -> None:
    result = subprocess.run(
        ["patch", "-p1", "-d", str(tree), "--forward", "--batch"],
        input=PATCH.read_bytes(),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit(
            "ADAPTATIONS.patch did not apply cleanly:\n" + result.stdout.decode("utf-8", "replace")
        )


def _extract_apk_libs(apk: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(apk) as archive:
        return {abi: archive.read(f"lib/{abi}/libXlorie.so") for abi in NATIVE_ABIS}


def _check_hashes(pin: dict) -> None:
    failures: list[str] = []
    actual = set(_source_files(AAR_MAIN))
    tracked = set(pin["adaptedSha256"])
    for stray in sorted(actual - tracked):
        failures.append(f"untracked vendored file {stray}")
    for rel, expected in pin["adaptedSha256"].items():
        path = AAR_MAIN / rel
        if not path.is_file():
            failures.append(f"missing adapted file {rel}")
        elif _sha(path.read_bytes()) != expected:
            failures.append(f"hash mismatch: {rel}")
    for abi, expected in pin["nativeSha256"].items():
        name = abi.split("/", 1)[1] if "/" in abi else "libXlorie.so"
        path = AAR_MAIN / "jniLibs" / abi.split("/", 1)[0] / name
        if not path.is_file():
            failures.append(f"missing native library {path}")
        elif _sha(path.read_bytes()) != expected:
            failures.append(f"native hash mismatch: {path}")
    _check_xkbcomp(failures)
    if failures:
        raise SystemExit("vendored tree does not match UPSTREAM.json:\n  " + "\n  ".join(failures))


def _check_xkbcomp(failures: list[str]) -> None:
    """Verify the xkbcomp closure shipped beside libXlorie.so.

    Xorg invokes ``PREFIX/bin/xkbcomp`` at startup; the binary and its X11
    closure are extracted from hash-pinned Termux debs into the AAR jniLibs.
    """
    if not XKB_MANIFEST.is_file():
        failures.append(f"missing {XKB_MANIFEST.relative_to(ROOT)}")
        return
    manifest = json.loads(XKB_MANIFEST.read_text(encoding="utf-8"))
    for jni, libs in manifest.get("libs", {}).items():
        for name, meta in libs.items():
            path = AAR_MAIN / "jniLibs" / jni / name
            if not path.is_file():
                failures.append(f"missing xkbcomp library {path.relative_to(AAR_MAIN)}")
            elif _sha(path.read_bytes()) != meta.get("sha256"):
                failures.append(f"xkbcomp hash mismatch: {path.relative_to(AAR_MAIN)}")


def _check_against_upstream(pin: dict, upstream: Path) -> None:
    upstream_main = upstream / "lorie" / "src" / "main"
    if not upstream_main.is_dir():
        raise SystemExit(f"upstream source not found at {upstream_main}")
    with tempfile.TemporaryDirectory(prefix="flet-x11-check-") as temp:
        tree = Path(temp)
        _copy_source(upstream_main, tree)
        _apply_patch(tree)
        expected = _source_files(tree)
        actual = _source_files(AAR_MAIN)
        missing = sorted(expected - actual)
        extra = sorted(actual - expected)
        changed = sorted(
            rel
            for rel in expected & actual
            if (tree / rel).read_bytes() != (AAR_MAIN / rel).read_bytes()
        )
        if missing or extra or changed:
            raise SystemExit(
                "vendored tree is not upstream + ADAPTATIONS.patch:\n"
                + f"  missing: {missing}\n"
                + f"  extra: {extra}\n"
                + f"  changed: {changed}\n"
            )


def _check_apk(pin: dict, apk: Path) -> None:
    data = apk.read_bytes()
    if _sha(data) != pin["apkSha256"]:
        raise SystemExit(f"APK sha256 mismatch for {apk}")
    expected = _extract_apk_libs(apk)
    for abi, blob in expected.items():
        local = AAR_MAIN / "jniLibs" / abi / "libXlorie.so"
        if not local.is_file() or local.read_bytes() != blob:
            raise SystemExit(f"libXlorie.so for {abi} does not match the pinned APK")


def _refresh(pin: dict, apk: Path | None) -> None:
    commit = pin["commit"]
    archive_url = f"https://github.com/termux/termux-x11/archive/{commit}.tar.gz"
    print(f"fetching {archive_url}")
    archive = _fetch(archive_url)
    with tempfile.TemporaryDirectory(prefix="flet-x11-refresh-") as temp:
        root = Path(temp)
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
            tar.extractall(root, filter="data")
        source_root = next(
            (
                path
                for path in root.iterdir()
                if path.is_dir() and (path / "lorie" / "src" / "main").is_dir()
            ),
            None,
        )
        if source_root is None:
            raise SystemExit("could not find lorie/src/main in the upstream archive")
        upstream_main = source_root / "lorie" / "src" / "main"
        upstream_hashes = {
            rel: _sha((upstream_main / rel).read_bytes()) for rel in pin["upstreamSha256"]
        }
        _copy_source(upstream_main, AAR_MAIN)
        _apply_patch(AAR_MAIN)
        # The adaptation must apply to the copied tree too; keep the patch
        # reproducible by verifying it against a fresh copy.
        _check_against_upstream(pin, source_root)

    if apk is None:
        print(f"fetching {pin['apkUrl']}")
        apk_data = _fetch(pin["apkUrl"])
        apk = ROOT / "build" / "termux-x11.apk"
        apk.parent.mkdir(parents=True, exist_ok=True)
        apk.write_bytes(apk_data)
    _check_apk(pin, apk)
    for abi, blob in _extract_apk_libs(apk).items():
        target = AAR_MAIN / "jniLibs" / abi / "libXlorie.so"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob)
        pin["nativeSha256"][f"{abi}/libXlorie.so"] = _sha(blob)

    # Hash EVERY vendored source file, not just previously-known keys: a new
    # upstream file must be tracked from its first refresh, or --check can
    # never guard it.
    pin["upstreamSha256"] = upstream_hashes
    pin["adaptedSha256"] = {
        str(rel): _sha((AAR_MAIN / rel).read_bytes()) for rel in _source_files(AAR_MAIN)
    }
    _save_pin(pin)
    print(f"refreshed {AAR_MAIN} and {UPSTREAM_JSON}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify the vendored tree")
    parser.add_argument("--upstream", type=Path, help="upstream checkout root (for --check)")
    parser.add_argument("--apk", type=Path, help="pinned APK to verify/refresh from")
    parser.add_argument("--refresh", action="store_true", help="re-vendor from the pinned upstream")
    args = parser.parse_args()
    pin = _load_pin()
    if args.refresh:
        _refresh(pin, args.apk)
        return 0
    if not args.check:
        parser.error("pass --check or --refresh")
    _check_hashes(pin)
    if args.upstream:
        _check_against_upstream(pin, args.upstream)
    if args.apk:
        _check_apk(pin, args.apk)
    print("OK: vendored Termux:X11 tree matches the pinned upstream and APK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
