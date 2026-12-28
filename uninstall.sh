#!/usr/bin/env bash
# Removes LookSwitch. It first puts your own GNOME setup back.
# The themes and extensions it installed stay; remove those from the
# Extensions app and ~/.themes, ~/.local/share/icons yourself if you want.
set -euo pipefail

BIN="$HOME/.local/bin"
SHARE="${XDG_DATA_HOME:-$HOME/.local/share}"
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/lookswitch"
ID=org.lookswitch.LookSwitch

if [[ -x "$BIN/lookswitch" ]]; then
  "$BIN/lookswitch" gnome || true
  "$BIN/lookswitch" set follow_dark off || true
fi

FILES=("$BIN/lookswitch" "$SHARE/applications/$ID.desktop" "$SHARE/icons/hicolor/scalable/apps/$ID.svg")
echo "This removes:"
printf '  %s\n' "${FILES[@]}"
echo "  $SHARE/lookswitch  (LookSwitch's saved snapshot and settings)"
read -rp "Go ahead? [y/N] " a
[[ $a =~ ^[Yy] ]] || { echo "Nothing removed."; exit 0; }

rm -f "${FILES[@]}"
if [[ -d "$SHARE/lookswitch/gtk4-backup" && -n "$(ls -A "$SHARE/lookswitch/gtk4-backup")" ]]; then
  echo "Keeping $SHARE/lookswitch/gtk4-backup: it still holds files of yours."
  rm -f "$SHARE/lookswitch"/{state.json,baseline.json,setup.sh,switch.lock,watch.lock}
else
  rm -rf "$SHARE/lookswitch"
fi

if [[ -d "$CACHE" ]]; then
  read -rp "Also remove the downloaded theme sources in $CACHE? [y/N] " b
  [[ $b =~ ^[Yy] ]] && rm -rf "$CACHE"
fi
echo "LookSwitch removed."
