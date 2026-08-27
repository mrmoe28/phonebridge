#!/usr/bin/env bash
# Install Phone Bridge: desktop entry + the plug-in watcher service.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "==> checking dependencies"
missing=()
for c in adb ffmpeg python3; do
  command -v "$c" >/dev/null || missing+=("$c")
done
python3 - <<'PY' 2>/dev/null || missing+=("python3-gi + gir1.2-webkit2-4.1 + python3-pil + python3-pyudev")
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gtk, WebKit2
import PIL, pyudev
PY
if [ ${#missing[@]} -gt 0 ]; then
  echo
  echo "Missing: ${missing[*]}" >&2
  echo "On Debian/Ubuntu/Mint:" >&2
  echo "  sudo apt install adb ffmpeg python3-gi python3-pil python3-pyudev gir1.2-webkit2-4.1" >&2
  exit 1
fi
echo "    all present"

# The launcher path differs per machine, so both unit files are generated here
# rather than shipped with somebody else's home directory baked in.
echo "==> generating unit files for $HERE"
sed "s|@@APPDIR@@|$HERE|g" "$HERE/phonebridge.desktop.in" > "$HERE/phonebridge.desktop"
sed "s|@@APPDIR@@|$HERE|g" "$HERE/systemd/phonebridge-watch.service.in" \
  > "$HERE/systemd/phonebridge-watch.service"

echo "==> installing desktop entry"
mkdir -p "$HOME/.local/share/applications"
install -m644 "$HERE/phonebridge.desktop" "$HOME/.local/share/applications/phonebridge.desktop"
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true

echo "==> installing plug-in watcher"
mkdir -p "$HOME/.config/systemd/user"
install -m644 "$HERE/systemd/phonebridge-watch.service" \
  "$HOME/.config/systemd/user/phonebridge-watch.service"
systemctl --user daemon-reload
systemctl --user enable --now phonebridge-watch.service

echo
systemctl --user --no-pager status phonebridge-watch.service | head -5
echo
echo "Done. Plug your phone in and the window opens."
echo "Turn the auto-open off with:"
echo "  systemctl --user disable --now phonebridge-watch.service"
