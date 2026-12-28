#!/usr/bin/env bash
# Installs LookSwitch for your user only (no sudo):
#   ~/.local/bin/lookswitch, an app-grid entry, and the setup script.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
BIN="$HOME/.local/bin"
SHARE="${XDG_DATA_HOME:-$HOME/.local/share}"
ID=org.lookswitch.LookSwitch

install -Dm755 "$HERE/lookswitch.py" "$BIN/lookswitch"
install -Dm755 "$HERE/setup.sh" "$SHARE/lookswitch/setup.sh"
install -Dm644 "$HERE/lookswitch.svg" "$SHARE/icons/hicolor/scalable/apps/$ID.svg"
mkdir -p "$SHARE/applications"
cat > "$SHARE/applications/$ID.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=LookSwitch
Comment=Switch between a Windows, macOS or GNOME look in one click
Exec=$BIN/lookswitch
Icon=$ID
Terminal=false
Categories=Settings;DesktopSettings;GTK;
Keywords=theme;appearance;windows;macos;mac;dock;taskbar;look;
StartupNotify=true
Actions=windows;macos;gnome;

[Desktop Action windows]
Name=Switch to Windows look
Exec=$BIN/lookswitch windows

[Desktop Action macos]
Name=Switch to macOS look
Exec=$BIN/lookswitch macos

[Desktop Action gnome]
Name=Back to my GNOME
Exec=$BIN/lookswitch gnome
EOF

command -v update-desktop-database >/dev/null && update-desktop-database "$SHARE/applications" 2>/dev/null || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t "$SHARE/icons/hicolor" 2>/dev/null || true

echo "LookSwitch is installed. Open it from the app grid, or run: lookswitch"
echo "Next: press Install… in the app (or run: lookswitch setup) to get the themes and extensions."
[[ ":$PATH:" == *":$BIN:"* ]] || echo "Note: $BIN is not on your PATH in this terminal yet; the app grid entry works regardless."
