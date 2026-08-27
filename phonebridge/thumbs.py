"""Thumbnail generation and on-disk cache.

Android 16 removed the MediaStore thumbnails table (the
content://media/external/images/thumbnails query returns "No result found"),
so every thumbnail is produced on this side.

Videos are the expensive case. Whether a cheap partial read is enough depends
on where the MP4 stores its index (`moov`). Measured on a Galaxy S25 over USB:

    source              moov at    4MB read   result
    camera photos/video 36         0.19s      works
    smart-glasses clips 32         0.19s      works
    downloaded video    end        0.20s      needs 12MB
    screen captures     40         0.30s      needs the whole file
    screen recordings   end        0.40s      needs the whole file

Hence the escalating ladder below: cheap partial reads first, full pull only
when the file genuinely stores its index at the end.
"""
from __future__ import annotations

import hashlib
import io
import os
import subprocess
import tempfile

from PIL import Image

from . import device as D

CACHE_DIR = os.path.expanduser("~/.cache/phonebridge/thumbs")
THUMB_PX = 400
_PARTIAL_STEPS = (4 * 1024 * 1024, 12 * 1024 * 1024)
# Under this, the JPEG is a flat colour -- a black opening frame, not a picture.
_BLANK_JPEG_BYTES = 2500


def _cache_path(item: D.MediaItem) -> str:
    stamp = f"{item.kind}-{item.id}-{item.mtime}-{item.size}-{THUMB_PX}"
    digest = hashlib.sha1(stamp.encode()).hexdigest()[:20]
    return os.path.join(CACHE_DIR, f"{digest}.jpg")


def _write_jpeg(img: Image.Image, dest: str) -> str:
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    img = img.convert("RGB")
    img.thumbnail((THUMB_PX, THUMB_PX), Image.Resampling.LANCZOS)
    tmp = dest + ".part"
    img.save(tmp, "JPEG", quality=82, optimize=True)
    os.replace(tmp, dest)
    return dest


def _image_thumb(dev: D.Device, item: D.MediaItem, dest: str) -> str | None:
    try:
        raw = D.read_bytes(dev, item.path, timeout=120)
        img = Image.open(io.BytesIO(raw))
        img.load()
    except Exception:
        return None
    return _write_jpeg(img, dest)


def _frame_from(blob: bytes, dest: str, seek: float = 0.0) -> str | None:
    """Ask ffmpeg for one frame out of a (possibly truncated) video blob.

    `seek` matters more than it looks: plenty of real videos (screen captures
    especially, but also plain camera clips) open on a solid black frame, so
    grabbing frame 0 yields a ~780-byte black JPEG that is technically valid
    and completely useless. Callers walk a seek ladder instead.
    """
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as fh:
        fh.write(blob)
        src = fh.name
    out = src + ".jpg"
    try:
        cmd = ["ffmpeg", "-v", "error"]
        if seek:
            cmd += ["-ss", str(seek)]           # before -i == fast seek
        cmd += ["-i", src, "-frames:v", "1",
                "-vf", f"scale={THUMB_PX}:-2", "-update", "1", "-y", out]
        r = subprocess.run(cmd, capture_output=True, timeout=60)
        if r.returncode != 0 or not os.path.exists(out):
            return None
        if os.path.getsize(out) < _BLANK_JPEG_BYTES:
            return None                         # blank frame, try a later seek
        img = Image.open(out)
        img.load()
        return _write_jpeg(img, dest)
    except Exception:
        return None
    finally:
        for p in (src, out):
            try:
                os.unlink(p)
            except OSError:
                pass


def _frame_ladder(blob: bytes, dest: str, duration_ms: int) -> str | None:
    """Try a few offsets, then accept frame 0 even if it is blank."""
    secs = duration_ms / 1000.0 if duration_ms else 0.0
    seeks = [s for s in (1.0, 3.0, 0.1 * secs) if s and (not secs or s < secs * 0.9)]
    for sk in seeks:
        got = _frame_from(blob, dest, seek=sk)
        if got:
            return got
    return _frame_from(blob, dest, seek=0.0) or _frame_from_any(blob, dest)


def _frame_from_any(blob: bytes, dest: str) -> str | None:
    """Last resort: accept a blank frame rather than showing nothing."""
    global _BLANK_JPEG_BYTES
    saved, _BLANK_JPEG_BYTES = _BLANK_JPEG_BYTES, 0
    try:
        return _frame_from(blob, dest, seek=0.0)
    finally:
        _BLANK_JPEG_BYTES = saved


def _video_thumb(dev: D.Device, item: D.MediaItem, dest: str) -> str | None:
    for limit in _PARTIAL_STEPS:
        if item.size and limit >= item.size:
            break                       # whole file already; skip to full read
        try:
            blob = D.read_bytes(dev, item.path, limit=limit, timeout=120)
        except D.DeviceError:
            return None
        got = _frame_ladder(blob, dest, item.duration)
        if got:
            return got

    # Index lives at the end of the file -- nothing for it but the whole thing.
    try:
        blob = D.read_bytes(dev, item.path, timeout=900)
    except D.DeviceError:
        return None
    return _frame_ladder(blob, dest, item.duration)


def get(dev: D.Device, item: D.MediaItem) -> str | None:
    """Path to a cached thumbnail, generating it if needed. None if impossible."""
    dest = _cache_path(item)
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        return dest
    if item.kind == "image":
        return _image_thumb(dev, item, dest)
    return _video_thumb(dev, item, dest)


def cached_only(item: D.MediaItem) -> str | None:
    dest = _cache_path(item)
    return dest if os.path.exists(dest) and os.path.getsize(dest) > 0 else None
