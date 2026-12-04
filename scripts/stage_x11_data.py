#!/usr/bin/env python3
"""Stage the xkb/font package data used by the embedded X server.

Termux's xkeyboard-config and X font packages are pinned and sha256-verified,
then copied into ``src/flet_x11/data``. The Latin-only bitmap-font allowlist and
the three DejaVu TTF faces are the same subset the app's Xvnc wheel ships, so a
bare container gets readable text without installing anything.

Run from the repo root:
    python scripts/stage_x11_data.py
"""

from __future__ import annotations

import gzip
import hashlib
import io
import re
import struct
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "src" / "flet_x11" / "data"
POOL_MAIN = "https://packages.termux.dev/apt/termux-main"
POOL_X11 = "https://packages.termux.dev/apt/termux-x11"
TIMEOUT = 120.0
UA = "kiri-flet-x11-data/1.0 (+https://github.com/Nwokike/flet-x11)"

_PINS = {
    "xkeyboard-config": (
        POOL_X11,
        "pool/main/x/xkeyboard-config/xkeyboard-config_2.49_all.deb",
        "9523dbe04fd7fba2218451813041872957dca459d86dfed9c23a3b247e8fa371",
        "data/data/com.termux/files/usr/share/xkeyboard-config-2/",
        "xkb",
        None,
    ),
    "xorg-fonts-misc": (
        POOL_X11,
        "pool/main/x/xorg-fonts-misc/xorg-fonts-misc_1.0.4_all.deb",
        "147796032e94f6dfbdfc71948a95fbaf791e62a5eff9eac8baf3b11d7af6fa0c",
        "data/data/com.termux/files/usr/share/fonts/misc/",
        "fonts/misc",
        "bitmap",
    ),
    "ttf-dejavu": (
        POOL_MAIN,
        "pool/main/t/ttf-dejavu/ttf-dejavu_2.37-8_all.deb",
        "3fa9352d528cb19aebcdd2de5d1fb0cb67b201be3ae264207fc1a277d2cfd6da",
        "data/data/com.termux/files/usr/share/fonts/TTF/",
        "fonts/ttf",
        "ttf",
    ),
}

_FONT_ALLOWLIST_RE = re.compile(
    r"^(?:[0-9]+x[0-9]+(?:[BO]|rk)?|cl[RB][0-9]+x[0-9]+|fixed)"
    r"(?:-ISO8859-1)?\.pcf\.gz$"
)
_TTF_ALLOWED = frozenset({"DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSansMono.ttf"})


def _fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return response.read()


def _parse_ar(blob: bytes) -> dict[str, bytes]:
    if not blob.startswith(b"!<arch>\n"):
        raise SystemExit("not an ar archive (bad magic)")
    members: dict[str, bytes] = {}
    off = 8
    while off + 60 <= len(blob):
        header = blob[off : off + 60]
        name = header[0:16].decode("ascii", "replace").strip().rstrip("/")
        size = int(header[48:58].decode("ascii").strip() or "0")
        data = blob[off + 60 : off + 60 + size]
        if len(data) != size:
            raise SystemExit(f"truncated ar member {name!r}")
        members[name] = data
        off += 60 + size + (size % 2)
    return members


def _deb_payloads(deb: bytes) -> dict[str, bytes]:
    members = _parse_ar(deb)
    data = next((v for k, v in members.items() if k.startswith("data.tar")), None)
    if data is None:
        raise SystemExit("no data.tar.* member in .deb")
    out: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
        for member in tar:
            if member.isfile():
                extracted = tar.extractfile(member)
                if extracted is not None:
                    out[member.name.lstrip("./")] = extracted.read()
    return out


def _pcf_font_name(raw: bytes) -> str | None:
    """The FONT property of an uncompressed PCF file (XLFD name)."""
    if raw[:4] != b"\x01fcp":
        return None
    n_tables = struct.unpack_from("<I", raw, 4)[0]
    base = None
    for index in range(n_tables):
        entry = 8 + index * 16
        if entry + 16 > len(raw):
            return None
        if struct.unpack_from("<I", raw, entry)[0] == 1:  # PCF_PROPERTIES
            base = struct.unpack_from("<I", raw, entry + 12)[0]
            break
    if base is None or base + 8 > len(raw):
        return None
    fmt = struct.unpack_from("<I", raw, base)[0]
    order = ">" if fmt & 1 == 0 else "<"
    nprops = struct.unpack_from(order + "I", raw, base + 4)[0]
    if not 0 < nprops < 256:
        return None
    entries: list[tuple[int, int, int]] = []
    pos = base + 8
    for _ in range(nprops):
        if pos + 9 > len(raw):
            return None
        entries.append(struct.unpack_from(order + "IBI", raw, pos))
        pos += 9
    pos += (-pos) % 4
    if pos + 4 > len(raw):
        return None
    size = struct.unpack_from(order + "I", raw, pos)[0]
    strings = raw[pos + 4 : pos + 4 + size]

    def cstr(offset: int) -> str | None:
        if not 0 <= offset < len(strings):
            return None
        end = strings.find(b"\x00", offset)
        if end < 0:
            return None
        try:
            return strings[offset:end].decode("ascii")
        except UnicodeDecodeError:
            return None

    for name_offset, is_string, value in entries:
        if is_string and cstr(name_offset) == "FONT":
            return cstr(value)
    return None


def _make_fonts_dir(font_blobs: dict[str, bytes]) -> bytes:
    entries: list[str] = []
    for name, blob in sorted(font_blobs.items()):
        try:
            raw = gzip.decompress(blob)
        except OSError as exc:
            raise SystemExit(f"{name}: not gzip ({exc})") from exc
        font = _pcf_font_name(raw)
        if font is None or not font.startswith("-") or font.count("-") < 10:
            continue
        entries.append(f"{name} {font}")
    if len(entries) < 10:
        raise SystemExit(f"fonts.dir would list only {len(entries)} fonts")
    return (f"{len(entries)}\n" + "\n".join(entries) + "\n").encode()


def _allowed(name: str, kind: str | None) -> bool:
    base = name.rsplit("/", 1)[-1]
    if kind == "bitmap":
        return bool(_FONT_ALLOWLIST_RE.match(base))
    if kind == "ttf":
        return base in _TTF_ALLOWED
    return True


def main() -> int:
    DATA.mkdir(parents=True, exist_ok=True)
    for package, (pool, rel, sha, prefix, dest, kind) in _PINS.items():
        url = f"{pool}/{rel}"
        print(f"fetching {rel}")
        blob = _fetch(url)
        got = hashlib.sha256(blob).hexdigest()
        if got != sha:
            raise SystemExit(f"{rel}: sha256 mismatch\n  expected {sha}\n  got      {got}")
        payloads = _deb_payloads(blob)
        target = DATA / dest
        if target.exists():
            for path in target.rglob("*"):
                if path.is_file():
                    path.unlink()
        target.mkdir(parents=True, exist_ok=True)
        members = {
            name: data
            for name, data in payloads.items()
            if name.startswith(prefix) and _allowed(name, kind)
        }
        if not members:
            raise SystemExit(f"{package}: no files under {prefix}")
        for name, data in sorted(members.items()):
            out = target / name[len(prefix) :]
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
        if kind == "bitmap":
            font_blobs = {
                name.rsplit("/", 1)[-1]: data
                for name, data in members.items()
                if name.endswith(".pcf.gz")
            }
            (target / "fonts.dir").write_bytes(_make_fonts_dir(font_blobs))
        print(f"  {package}: {len(members)} files -> {target}")
    print(f"OK: staged data under {DATA}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
