"""Watches for the phone being plugged in and opens the window.

Runs as a `systemd --user` service, NOT from a udev RUN+= rule. udev executes
RUN as root with no DISPLAY and kills anything still alive when the event
finishes, so a GUI launched that way dies immediately. A user-session watcher
sidesteps both problems.

Matching is on the ADB interface descriptor (ff4201) rather than a product id.
Phones report a different idProduct per USB mode (Samsung uses 6860 for MTP),
so a product-id match silently stops working the moment the mode changes.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time

import pyudev

from . import device as D

ADB_INTERFACE = "ff4201"
LAUNCHER = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "phonebridge-app")

# Ignore repeat events from the same plug-in; a single connect emits several.
_DEBOUNCE_SEC = 8
_last_launch = 0.0


def _looks_like_adb(dev) -> bool:
    ifaces = dev.get("ID_USB_INTERFACES") or ""
    return ADB_INTERFACE in ifaces


def _already_running() -> bool:
    """True if the GUI is already up.

    Deliberately NOT `pgrep -f "python3 -m phonebridge"`: that pattern matches
    any shell whose command line merely mentions it, including the caller, so
    it both false-positives and (with pkill) kills the wrong process. Match the
    real argv of a python process instead.
    """
    try:
        r = subprocess.run(["pgrep", "-x", "python3"], capture_output=True, text=True)
    except OSError:
        return False
    for pid in r.stdout.split():
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as fh:
                argv = fh.read().split(b"\0")
        except OSError:
            continue
        if len(argv) >= 3 and argv[1] == b"-m" and argv[2] == b"phonebridge":
            return True
    return False


def _wait_for_adb(serial: str | None, timeout: int = 25) -> D.Device | None:
    """udev sees the device before adbd finishes negotiating. Give it a moment."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        dev = D.pick_device(serial)
        if dev is not None and dev.transport == "usb":
            return dev
        time.sleep(1.5)
    return None


def _launch() -> None:
    global _last_launch
    now = time.time()
    if now - _last_launch < _DEBOUNCE_SEC:
        return
    _last_launch = now

    if _already_running():
        print("[watcher] already open", flush=True)
        return

    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0")
    subprocess.Popen([LAUNCHER], env=env,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    print("[watcher] opened Phone Bridge", flush=True)


def main() -> int:
    ctx = pyudev.Context()
    mon = pyudev.Monitor.from_netlink(ctx)
    mon.filter_by(subsystem="usb")
    print("[watcher] listening for phone", flush=True)

    for dev in iter(mon.poll, None):
        if dev.action != "add" or dev.get("DEVTYPE") != "usb_device":
            continue
        if not _looks_like_adb(dev):
            continue
        serial = dev.get("ID_SERIAL_SHORT")
        print(f"[watcher] phone plugged in: {serial}", flush=True)
        if _wait_for_adb(serial) is None:
            print("[watcher] adb never came up (phone locked?), skipping", flush=True)
            continue
        _launch()
    return 0


if __name__ == "__main__":
    sys.exit(main())
