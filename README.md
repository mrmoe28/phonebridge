# Phone Bridge

Plug the phone in, a window opens showing every photo and video on it grouped
by album, and you save what you want to a folder of your choosing.

**It never writes to or deletes from the phone.** Copy only, by design.

```
./install.sh          # one time
```

Then plug the phone in. Also on the applications menu as **Phone Bridge**.

---

## How it works

| Piece | What it does |
|---|---|
| `phonebridge/device.py` | adb + Android MediaStore: find the phone, list albums, copy files |
| `phonebridge/thumbs.py` | Thumbnails, cached in `~/.cache/phonebridge/thumbs` |
| `phonebridge/config.py` | Per-album save folders, in `~/.config/phonebridge/config.json` |
| `phonebridge/app.py` | GTK3 window + WebKit view + the JS↔Python bridge |
| `phonebridge/watcher.py` | Watches USB, opens the window on plug-in |
| `ui/` | The interface — plain HTML/CSS/JS |

**adb, not MTP.** This machine has no MTP stack at all (no `gvfsd-mtp`, no
`jmtpfs`), so the file-manager route does not exist here. adb is already
authorized and reads at roughly 20 MB/s.

**WebKit, not GTK widgets.** The design system needs gradient-filled text and
`backdrop-filter` blur. GTK's CSS engine supports neither; WebKit2 4.1 ships
with PyGObject and does both.

---

## Things that are true and will bite you if forgotten

- **adb transport ids rotate.** Observed 2102 → 2103 within one session.
  Everything addresses the phone by serial (`R3GYC0G1DZZ`).
- **Never match `idProduct`.** Samsung reports a different product id per USB
  mode, so `6860` stops matching the moment the mode changes. The watcher
  matches the ADB interface descriptor `ff4201` instead.
- **udev can't launch the GUI.** `RUN+=` runs as root with no `DISPLAY` and
  kills anything still alive when the event completes. Hence a `systemd --user`
  watcher rather than a udev rule.
- **Android 16 removed the MediaStore thumbnails table.** Every thumbnail is
  generated on this side.
- **Half these videos open on a black frame.** Grabbing frame 0 yields a valid
  ~780-byte black JPEG. `thumbs.py` walks a seek ladder (1s, 3s, 10%) and only
  accepts a blank frame as a last resort.
- **Some MP4s put their index at the end.** Camera and Meta AI clips thumbnail
  from a 4 MB partial read in ~0.2s; Screen recordings and Cinecaster need the
  whole file (~3s). The ladder in `_video_thumb` handles both.
- **Don't `pkill -f "python3 -m phonebridge"`.** That pattern matches any shell
  whose command line merely mentions it, including the one running the pkill.
  It killed this session's shell once already.

---

## Where things are

- Glasses media: `/sdcard/Download/Meta AI/` — *not* the Meta app's own
  (empty) folder under `Android/media/com.facebook.stella`.
- Saves default to `~/Desktop/Phone/<Album>/`; change per album with
  **Change folder…** and it is remembered.
- Thumbnail cache: `~/.cache/phonebridge/thumbs` — safe to delete any time.

## Turning the auto-open off

```
systemctl --user disable --now phonebridge-watch.service
```

## Requirements

All already present on this machine: `adb`, `ffmpeg`, `python3-gi`,
`gir1.2-webkit2-4.1`, `python3-pil`, `python3-pyudev`. `install.sh` checks.
