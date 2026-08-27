"""GTK3 window hosting the WebKit UI, plus the JS<->Python bridge.

Why WebKit rather than GTK widgets: the interface leans on gradient-filled
text and backdrop blur, and GTK's CSS engine supports neither. WebKit2 4.1
comes with PyGObject, so it costs no extra dependency.

Threading rule: adb work never runs on the GTK main thread. Every bridge method
that touches the phone hands off to a worker and replies via GLib.idle_add.
"""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import subprocess
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import GLib, Gtk, WebKit2  # noqa: E402

from . import config as C  # noqa: E402
from . import device as D  # noqa: E402
from . import thumbs as T  # noqa: E402

UI_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ui")


def _tilde(path: str) -> str:
    """Collapse $HOME to ~ so the UI never puts a username on screen."""
    home = os.path.expanduser("~")
    if path == home:
        return "~"
    if path.startswith(home + os.sep):
        return "~" + path[len(home):]
    return path


class Bridge:
    """Implements the methods app.js calls."""

    def __init__(self, win: "Window") -> None:
        self.win = win
        self.cfg = C.Config()
        self.dev: D.Device | None = None
        self.items: dict[str, D.MediaItem] = {}
        self.albums: list[D.Album] = []
        self.pool = ThreadPoolExecutor(max_workers=3)
        self.thumb_pool = ThreadPoolExecutor(max_workers=3)

    # -- helpers ---------------------------------------------------------
    def _need_device(self) -> D.Device:
        dev = D.pick_device(self.dev.serial if self.dev else None)
        if dev is None:
            raise D.DeviceError("Plug the phone in, or unlock it and accept the USB debugging prompt.")
        self.dev = dev
        return dev

    # -- methods ---------------------------------------------------------
    def scan(self, _params: dict) -> dict:
        dev = self._need_device()
        self.albums = D.scan(dev)
        self.items = {i.key: i for a in self.albums for i in a.items}
        return {
            "device": {"serial": dev.serial, "label": dev.label, "transport": dev.transport},
            "albums": [
                {
                    "name": a.name,
                    "photos": a.photo_count,
                    "videos": a.video_count,
                    "bytes": a.total_bytes,
                    "items": [
                        {"key": i.key, "name": i.name, "size": i.size, "kind": i.kind,
                         "mtime": i.mtime, "duration": i.duration}
                        for i in a.items
                    ],
                }
                for a in self.albums
            ],
        }

    def dest(self, params: dict) -> str:
        """Display form of the save folder. Display only -- save() and
        open_folder() both resolve the real path themselves."""
        return _tilde(self.cfg.dir_for(params.get("album") or ""))

    def thumb(self, params: dict) -> bool:
        """Generate one thumbnail off-thread and push it to the page."""
        key = params.get("key") or ""
        item = self.items.get(key)
        if not item:
            return False

        def work() -> None:
            try:
                dev = self.dev or self._need_device()
                path = T.get(dev, item)
                if not path:
                    return
                with open(path, "rb") as fh:
                    uri = "data:image/jpeg;base64," + base64.b64encode(fh.read()).decode()
                GLib.idle_add(self.win.push_thumb, key, uri)
            except Exception:
                pass

        self.thumb_pool.submit(work)
        return True

    def choose_folder(self, params: dict) -> str | None:
        """Native GTK folder picker. Must run on the main thread."""
        album = params.get("album") or ""
        result: dict[str, str | None] = {}
        done = threading.Event()

        def ask() -> bool:
            dlg = Gtk.FileChooserDialog(
                title=f"Save “{album}” to…", parent=self.win.win,
                action=Gtk.FileChooserAction.SELECT_FOLDER)
            dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                            Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
            start = self.cfg.dir_for(album)
            probe = start
            while probe and not os.path.isdir(probe):
                parent = os.path.dirname(probe)
                if parent == probe:
                    break
                probe = parent
            dlg.set_current_folder(probe or os.path.expanduser("~"))
            result["v"] = dlg.get_filename() if dlg.run() == Gtk.ResponseType.OK else None
            dlg.destroy()
            done.set()
            return False

        GLib.idle_add(ask)
        done.wait(300)
        picked = result.get("v")
        if picked and album:
            self.cfg.set_dir(album, picked)
        return picked

    def open_folder(self, params: dict) -> bool:
        """Open a folder in the file manager. Only ever a directory we saved to."""
        path = params.get("path") or ""
        if not path or not os.path.isdir(path):
            raise D.DeviceError("That folder is not there any more.")
        subprocess.Popen(["xdg-open", path],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return True

    def save(self, params: dict) -> dict:
        album = params.get("album") or ""
        keys = [k for k in (params.get("keys") or []) if k in self.items]
        dest = self.cfg.dir_for(album)
        dev = self._need_device()

        saved = failed = 0
        errors: list[str] = []
        for n, k in enumerate(keys, 1):
            try:
                D.save_to(dev, self.items[k], dest)
                saved += 1
            except Exception as e:
                failed += 1
                errors.append(f"{self.items[k].name}: {e}")
            GLib.idle_add(self.win.push_progress, n, len(keys))

        if errors:
            print("[phonebridge] save errors:\n  " + "\n  ".join(errors[:8]))
        # `dir` is the real path (used by open_folder); `dir_display` is what
        # the toast shows, with $HOME collapsed to ~.
        return {"saved": saved, "failed": failed,
                "dir": dest, "dir_display": _tilde(dest)}


class Window:
    def __init__(self) -> None:
        self.bridge = Bridge(self)

        self.win = Gtk.Window(title="Phone Bridge")
        self.win.set_default_size(1280, 820)
        self.win.set_position(Gtk.WindowPosition.CENTER)
        icon = os.path.join(UI_DIR, "icon.png")
        if os.path.exists(icon):
            try:
                self.win.set_icon_from_file(icon)
            except Exception:
                pass
        self.win.connect("destroy", Gtk.main_quit)

        self.view = WebKit2.WebView()
        settings = self.view.get_settings()
        settings.set_enable_developer_extras(True)
        settings.set_enable_write_console_messages_to_stdout(True)

        mgr = self.view.get_user_content_manager()
        mgr.connect("script-message-received::py", self._on_message)
        mgr.register_script_message_handler("py")

        # Match the page background (dark slate) so there is no flash on open.
        try:
            from gi.repository import Gdk
            rgba = Gdk.RGBA()
            rgba.parse("#1a1d23")
            self.view.set_background_color(rgba)
        except Exception:
            pass

        self.win.add(self.view)
        self.view.load_uri("file://" + os.path.join(UI_DIR, "index.html"))

    # -- JS -> Python ----------------------------------------------------
    def _on_message(self, _mgr, message) -> None:
        try:
            raw = message.get_js_value().to_string()
            req = json.loads(raw)
        except Exception:
            return
        rid = req.get("id")
        method = req.get("method")
        params = req.get("params") or {}
        fn = getattr(self.bridge, method, None) if method in {
            "scan", "dest", "thumb", "choose_folder", "save", "open_folder"} else None
        if fn is None:
            self._reply(rid, False, f"unknown method: {method}")
            return

        def work() -> None:
            try:
                self._reply(rid, True, fn(params))
            except Exception as e:
                if not isinstance(e, D.DeviceError):
                    traceback.print_exc()
                self._reply(rid, False, str(e))

        self.bridge.pool.submit(work)

    # -- Python -> JS ----------------------------------------------------
    def _js(self, script: str) -> None:
        GLib.idle_add(lambda: (self.view.evaluate_javascript(script, -1, None, None, None), False)[1])

    def _reply(self, rid, ok: bool, payload) -> None:
        self._js(f"window.pb.resolve({json.dumps(str(rid))},{json.dumps(bool(ok))},"
                 f"{json.dumps(payload)})")

    def push_thumb(self, key: str, uri: str) -> bool:
        self._js(f"window.pb.thumb({json.dumps(key)},{json.dumps(uri)})")
        return False

    def push_progress(self, done: int, total: int) -> bool:
        self._js(f"window.pb.progress({int(done)},{int(total)})")
        return False

    def run(self) -> None:
        self.win.show_all()
        Gtk.main()


def main() -> int:
    mimetypes.init()
    Window().run()
    return 0
