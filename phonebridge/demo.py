"""Demo mode: a fake phone with generated sample media.

Set PHONEBRIDGE_DEMO=1 and the app runs with no phone attached at all. Useful
for taking screenshots without publishing your own photos, and for anyone who
wants to poke at the UI without an Android device handy.

Everything here is drawn procedurally with Pillow -- no bundled image assets.
"""
from __future__ import annotations

import os
import random

from PIL import Image, ImageDraw

DEMO_DIR = os.path.expanduser("~/.cache/phonebridge/demo")

# (album, count, kind, mime, extension)
_LAYOUT = [
    ("Camera", 24, "image"),
    ("Camera", 6, "video"),
    ("Meta AI", 9, "image"),
    ("Meta AI", 4, "video"),
    ("Screenshots", 8, "image"),
    ("Screen recordings", 5, "video"),
    ("Movies", 4, "video"),
    ("WhatsApp Images", 6, "image"),
    ("Download", 5, "image"),
]

# Palettes chosen to look like a varied camera roll at thumbnail size without
# resembling any actual photograph.
_PALETTES = [
    ((26, 42, 68), (94, 158, 214)),
    ((58, 32, 44), (219, 132, 112)),
    ((24, 54, 48), (118, 196, 150)),
    ((48, 40, 22), (222, 186, 96)),
    ((38, 28, 58), (158, 122, 220)),
    ((22, 46, 60), (96, 186, 198)),
    ((54, 26, 30), (214, 110, 120)),
    ((30, 44, 30), (146, 190, 108)),
]


def _gradient(w: int, h: int, top: tuple, bottom: tuple) -> Image.Image:
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(1, h - 1)
        d.line([(0, y), (w, y)],
               fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    return img


def _sample(seed: int, kind: str) -> Image.Image:
    """One synthetic 'photo': a gradient plus a few soft geometric shapes."""
    rnd = random.Random(seed)
    w, h = (1200, 1600) if rnd.random() < 0.55 else (1600, 1200)
    top, bottom = _PALETTES[seed % len(_PALETTES)]
    img = _gradient(w, h, top, bottom)
    d = ImageDraw.Draw(img, "RGBA")

    for _ in range(rnd.randint(2, 5)):
        cx, cy = rnd.randint(0, w), rnd.randint(0, h)
        r = rnd.randint(min(w, h) // 8, min(w, h) // 2)
        shade = rnd.randint(120, 255)
        alpha = rnd.randint(18, 46)
        if rnd.random() < 0.5:
            d.ellipse([cx - r, cy - r, cx + r, cy + r],
                      fill=(shade, shade, shade, alpha))
        else:
            d.polygon([(cx, cy - r), (cx + r, cy + r), (cx - r, cy + r)],
                      fill=(shade, shade, shade, alpha))

    # A horizon line gives the thumbnails a sense of orientation.
    hy = int(h * rnd.uniform(0.45, 0.72))
    d.rectangle([0, hy, w, h], fill=(0, 0, 0, rnd.randint(24, 54)))

    if kind == "video":
        # Letterbox bars, so videos read as videos in the grid.
        bar = int(h * 0.09)
        d.rectangle([0, 0, w, bar], fill=(0, 0, 0, 210))
        d.rectangle([0, h - bar, w, h], fill=(0, 0, 0, 210))
        cx, cy, r = w // 2, h // 2, min(w, h) // 9
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 255, 255, 40))
        tri = r * 0.5
        d.polygon([(cx - tri * 0.5, cy - tri), (cx - tri * 0.5, cy + tri),
                   (cx + tri, cy)], fill=(255, 255, 255, 150))
    return img


def ensure_media() -> list[dict]:
    """Create the sample files if needed; describe them for the fake MediaStore."""
    os.makedirs(DEMO_DIR, exist_ok=True)
    out: list[dict] = []
    n = 0
    base_mtime = 1_756_000_000          # fixed so the demo is reproducible

    for album, count, kind in _LAYOUT:
        for i in range(count):
            n += 1
            ext = "mp4" if kind == "video" else "jpg"
            # Deterministic pseudo-shuffle so photos and videos interleave by
            # date the way a real camera roll does, instead of all the videos
            # landing at the end of every album. Seeded, so the demo looks the
            # same every run.
            stamp = base_mtime - random.Random(f"{album}-{i}-{kind}").randint(0, 4000) * 3600
            name = f"{'VID' if kind == 'video' else 'IMG'}_{20260800 + (n % 28) + 1}_{100000 + n}.{ext}"
            path = os.path.join(DEMO_DIR, f"{album.replace(' ', '_')}_{i}.jpg")
            if not os.path.exists(path):
                _sample(n, kind).save(path, "JPEG", quality=88)
            out.append({
                "id": str(n),
                "path": path,
                "name": name,
                # Plausible sizes; the grid shows these, and they are what the
                # save path would copy if this were a real device.
                "size": os.path.getsize(path) * (28 if kind == "video" else 3),
                "mtime": stamp,
                "mime": "video/mp4" if kind == "video" else "image/jpeg",
                "bucket": album,
                "kind": kind,
                "duration": (12000 + (n * 7919) % 240000) if kind == "video" else 0,
            })
    return out


def read_bytes(path: str, limit: int | None = None) -> bytes:
    with open(path, "rb") as fh:
        return fh.read(limit) if limit else fh.read()


def looks_like_demo(path: str) -> bool:
    return os.path.abspath(path).startswith(os.path.abspath(DEMO_DIR))


def total_count() -> int:
    return sum(c for _, c, _ in _LAYOUT)
