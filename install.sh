#!/usr/bin/env bash
# Install Phone Bridge: app launcher + the plug-in watcher.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "==> checking dependencies"
missing=()
for c in adb ffmpeg python3; do command -v "$c" >/dev/null || missing+=("$c"); done
python3 -c "import gi,PIL,pyudev; gi.require_version('WebKit2','4.1')" 2>/dev/null \
  || missing+=("python3-gi / python3-pil / python3-pyudev / gir1.2-webkit2-4.1")
if [ ${#missing[@]} -gt 0 ]; then
  echo "missing: ${missing[*]}" >&2; exit 1
fi
echo "    all present"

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
systemctl --user --no-pager status phonebridge-watch.service | head -6
echo
echo "Done. Plug the phone in and the window opens."
echo "Stop it any time with:  systemctl --user disable --now phonebridge-watch.service"
