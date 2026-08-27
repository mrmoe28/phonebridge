"""Talking to the phone over adb.

Everything here addresses the device by SERIAL, never by transport id --
transport ids are reassigned every time the cable is touched (seen going
2102 -> 2103 inside a single session), so anything holding one goes stale.
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess
import time
from dataclasses import dataclass, field

ADB = "adb"

# PHONEBRIDGE_DEMO=1 runs against generated sample media instead of a phone.
DEMO = os.environ.get("PHONEBRIDGE_DEMO") == "1"

# MediaStore columns we ask for, in this order.
_COLS = ["_id", "_data", "_display_name", "_size", "date_modified",
         "mime_type", "bucket_display_name", "duration"]
_IMG_COLS = [c for c in _COLS if c != "duration"]

_URI_IMAGES = "content://media/external/images/media"
_URI_VIDEO = "content://media/external/video/media"

# Albums we never want to see in the dashboard.
_HIDDEN_BUCKETS = {"NULL", ".thumbnails"}


class DeviceError(RuntimeError):
    pass


@dataclass
class Device:
    serial: str
    model: str
    transport: str          # "usb" or "wifi"

    @property
    def label(self) -> str:
        name = self.model.replace("_", " ") if self.model else self.serial
        return f"{name} ({'USB' if self.transport == 'usb' else 'Wi-Fi'})"


@dataclass
class MediaItem:
    id: str
    path: str
    name: str
    size: int
    mtime: int
    mime: str
    bucket: str
    kind: str               # "image" | "video"
    duration: int = 0       # milliseconds, videos only

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.id}"


@dataclass
class Album:
    name: str
    items: list[MediaItem] = field(default_factory=list)

    @property
    def photo_count(self) -> int:
        return sum(1 for i in self.items if i.kind == "image")

    @property
    def video_count(self) -> int:
        return sum(1 for i in self.items if i.kind == "video")

    @property
    def total_bytes(self) -> int:
        return sum(i.size for i in self.items)


def _run(args: list[str], timeout: int = 60) -> str:
    try:
        p = subprocess.run(args, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise DeviceError(f"timed out: {' '.join(args[:3])}") from e
    if p.returncode != 0:
        err = p.stderr.decode("utf-8", "replace").strip()
        raise DeviceError(err or f"exit {p.returncode}")
    return p.stdout.decode("utf-8", "replace")


def list_devices() -> list[Device]:
    """Every authorized device, USB first.

    A phone plugged in AND on wifi shows up twice with the same model; the USB
    entry is preferred because it is ~10x faster.
    """
    if DEMO:
        return [Device(serial="demo", model="Demo_Phone", transport="usb")]
    try:
        out = _run([ADB, "devices", "-l"], timeout=20)
    except (DeviceError, FileNotFoundError):
        return []

    found: list[Device] = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line or "\tdevice" not in line.replace("  ", "\t") and " device " not in f" {line} ":
            continue
        parts = line.split()
        if len(parts) < 2 or parts[1] != "device":
            continue
        serial = parts[0]
        model = ""
        for p in parts[2:]:
            if p.startswith("model:"):
                model = p.split(":", 1)[1]
        transport = "wifi" if re.match(r"^\d+\.\d+\.\d+\.\d+:\d+$", serial) else "usb"
        found.append(Device(serial=serial, model=model, transport=transport))

    found.sort(key=lambda d: 0 if d.transport == "usb" else 1)
    return found


def pick_device(prefer_serial: str | None = None) -> Device | None:
    devs = list_devices()
    if not devs:
        return None
    if prefer_serial:
        for d in devs:
            if d.serial == prefer_serial:
                return d
    return devs[0]


def _shell(dev: Device, cmd: str, timeout: int = 90) -> str:
    return _run([ADB, "-s", dev.serial, "shell", cmd], timeout=timeout)


_ROW_RE = re.compile(r"^Row:\s*\d+\s+(.*)$")


def _parse_rows(out: str, cols: list[str]) -> list[dict]:
    """Parse `content query` output.

    Format is `Row: 0 col=val, col2=val2`. Values can contain commas and '='
    (file paths with spaces, names like 'a, b'), so split on ', <col>=' using
    the known column names rather than naive splitting.
    """
    rows: list[dict] = []
    pattern = re.compile(r"(?:^|,\s)(" + "|".join(re.escape(c) for c in cols) + r")=")
    for line in out.splitlines():
        m = _ROW_RE.match(line.strip())
        if not m:
            continue
        body = m.group(1)
        marks = list(pattern.finditer(body))
        if not marks:
            continue
        row: dict[str, str] = {}
        for i, mk in enumerate(marks):
            end = marks[i + 1].start() if i + 1 < len(marks) else len(body)
            val = body[mk.end():end]
            if val.endswith(","):
                val = val[:-1]
            row[mk.group(1)] = val.strip()
        rows.append(row)
    return rows


def _to_int(v: str | None) -> int:
    if v is None:
        return 0
    try:
        return int(v)
    except ValueError:
        return 0


def _query(dev: Device, uri: str, cols: list[str], kind: str) -> list[MediaItem]:
    cmd = "content query --uri {} --projection {}".format(uri, ":".join(cols))
    out = _shell(dev, cmd, timeout=180)
    items: list[MediaItem] = []
    for r in _parse_rows(out, cols):
        path = r.get("_data", "")
        bucket = r.get("bucket_display_name", "") or "Other"
        if not path or bucket in _HIDDEN_BUCKETS:
            continue
        if r.get("_id") is None:
            continue
        items.append(MediaItem(
            id=r["_id"],
            path=path,
            name=r.get("_display_name") or os.path.basename(path),
            size=_to_int(r.get("_size")),
            mtime=_to_int(r.get("date_modified")),
            mime=r.get("mime_type", ""),
            bucket=bucket,
            kind=kind,
            duration=_to_int(r.get("duration")) if kind == "video" else 0,
        ))
    return items


def scan(dev: Device) -> list[Album]:
    """Every photo and video on the phone, grouped into albums, newest first."""
    if DEMO:
        from . import demo
        items = [MediaItem(**row) for row in demo.ensure_media()]
    else:
        items = _query(dev, _URI_IMAGES, _IMG_COLS, "image")
        items += _query(dev, _URI_VIDEO, _COLS, "video")

    by_bucket: dict[str, Album] = {}
    for it in items:
        by_bucket.setdefault(it.bucket, Album(name=it.bucket)).items.append(it)

    albums = list(by_bucket.values())
    for a in albums:
        a.items.sort(key=lambda i: i.mtime, reverse=True)
    albums.sort(key=lambda a: (-len(a.items), a.name.lower()))
    return albums


def read_bytes(dev: Device, remote_path: str, limit: int | None = None,
               timeout: int = 180) -> bytes:
    """Raw bytes of a file on the phone.

    exec-out is used rather than `adb pull` so nothing lands on disk unless the
    caller wants it. `limit` caps the read for thumbnailing large videos.
    """
    if DEMO:
        from . import demo
        return demo.read_bytes(remote_path, limit)
    quoted = shlex.quote(remote_path)
    cmd = f"cat {quoted}" if limit is None else f"dd if={quoted} bs=65536 count={limit // 65536 + 1} 2>/dev/null"
    p = subprocess.run([ADB, "-s", dev.serial, "exec-out", cmd],
                       capture_output=True, timeout=timeout)
    if p.returncode != 0:
        raise DeviceError(p.stderr.decode("utf-8", "replace").strip() or "read failed")
    data = p.stdout
    return data[:limit] if limit is not None else data


def save_to(dev: Device, item: MediaItem, dest_dir: str) -> str:
    """Copy one file to dest_dir. Never modifies the phone.

    Writes to `<name>.part` and renames only once the size matches, so an
    unplug mid-copy leaves an obvious partial rather than a silent truncation.
    """
    os.makedirs(dest_dir, exist_ok=True)
    final = os.path.join(dest_dir, item.name)
    if os.path.exists(final) and os.path.getsize(final) == item.size:
        return final                      # already saved, byte-identical size

    stem, ext = os.path.splitext(item.name)
    n = 1
    while os.path.exists(final):
        final = os.path.join(dest_dir, f"{stem} ({n}){ext}")
        n += 1

    part = final + ".part"
    if DEMO:
        import shutil
        shutil.copyfile(item.path, part)
        os.replace(part, final)
        return final
    quoted = shlex.quote(item.path)
    with open(part, "wb") as fh:
        p = subprocess.run([ADB, "-s", dev.serial, "exec-out", f"cat {quoted}"],
                           stdout=fh, stderr=subprocess.PIPE, timeout=900)
    if p.returncode != 0:
        os.unlink(part)
        raise DeviceError(p.stderr.decode("utf-8", "replace").strip() or "copy failed")

    got = os.path.getsize(part)
    if item.size and got != item.size:
        os.unlink(part)
        raise DeviceError(f"size mismatch: got {got}, expected {item.size}")

    os.replace(part, final)
    if item.mtime:
        os.utime(final, (time.time(), item.mtime))
    return final
