"""Per-album save folders, remembered between runs."""
from __future__ import annotations

import json
import os

CONFIG_DIR = os.path.expanduser("~/.config/phonebridge")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

DEFAULT_ROOT = os.path.expanduser("~/Desktop/Phone")


class Config:
    def __init__(self) -> None:
        self.album_dirs: dict[str, str] = {}
        self.default_dir: str = DEFAULT_ROOT
        self.load()

    def load(self) -> None:
        try:
            with open(CONFIG_PATH) as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return
        if isinstance(data.get("album_dirs"), dict):
            self.album_dirs = {str(k): str(v) for k, v in data["album_dirs"].items()}
        if isinstance(data.get("default_dir"), str) and data["default_dir"]:
            self.default_dir = data["default_dir"]

    def save(self) -> None:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp = CONFIG_PATH + ".part"
        with open(tmp, "w") as fh:
            json.dump({"album_dirs": self.album_dirs,
                       "default_dir": self.default_dir}, fh, indent=2)
        os.replace(tmp, CONFIG_PATH)

    def dir_for(self, album: str) -> str:
        """Where this album saves to. Falls back to <default>/<album>."""
        got = self.album_dirs.get(album)
        if got:
            return got
        safe = album.replace("/", "-").strip() or "Phone"
        return os.path.join(self.default_dir, safe)

    def set_dir(self, album: str, path: str) -> None:
        self.album_dirs[album] = path
        self.save()
