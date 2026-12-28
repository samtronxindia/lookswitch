#!/usr/bin/env bash
# LookSwitch setup: installs what the Windows and macOS looks use.
#
#   1. Build tools for the themes (dnf; asks for your password once)
#   2. Themes into your home folder, from vinceliuice's GitHub projects:
#        macOS   -> WhiteSur GTK + shell theme, WhiteSur icons, cursors, wallpapers
#        Windows -> Fluent GTK + shell theme, Fluent icons and cursors
#   3. GNOME Shell extensions from extensions.gnome.org, through GNOME's own
#      "Download and install?" dialog: click Install on each one.
#
# Safe to run again: it updates the themes and skips extensions you already have.
#
#   bash setup.sh                    everything
#   bash setup.sh --themes-only
#   bash setup.sh --extensions-only

set -uo pipefail

PAUSE=0
DO_DEPS=1 DO_THEMES=1 DO_EXTS=1
for arg in "$@"; do
  case "$arg" in
    --pause) PAUSE=1 ;;
    --themes-only) DO_EXTS=0 ;;
    --extensions-only) DO_DEPS=0; DO_THEMES=0 ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg"; exit 2 ;;
  esac
done

SRC="${XDG_CACHE_HOME:-$HOME/.cache}/lookswitch/src"
PROBLEMS=()

step() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
ok()   { printf '    \033[32m✓\033[0m %s\n' "$*"; }
warn() { printf '    \033[33m!\033[0m %s\n' "$*"; PROBLEMS+=("$*"); }

finish() {
  [[ -n "${KEEPER_PID:-}" ]] && kill "$KEEPER_PID" 2>/dev/null
  if ((PAUSE)); then
    echo
    read -rp "Press Enter to close this window… " _ || true
  fi
}
trap finish EXIT

if [[ $EUID -eq 0 ]]; then
  echo "Run this as your normal user, not with sudo: the themes go into your home folder."
  exit 1
fi

GS_VER=$(gnome-shell --version 2>/dev/null | awk '{print $3}')
if [[ -z "$GS_VER" ]]; then
  echo "gnome-shell was not found. LookSwitch is for Fedora Workstation (GNOME)."
  exit 1
fi
echo "GNOME Shell $GS_VER · session: ${XDG_SESSION_TYPE:-unknown}"

# ---------------------------------------------------------------- 1. tools
install_deps() {
  step "Build tools for the themes"
  local pkgs=(git sassc glib2-devel libxml2 python3-gobject python3-cairo gtk4 libadwaita gnome-extensions-app)
  local missing=()
  for p in "${pkgs[@]}"; do rpm -q "$p" &>/dev/null || missing+=("$p"); done
  if ((${#missing[@]} == 0)); then
    ok "already installed"
    return
  fi
  echo "    sudo dnf install ${missing[*]}"
  if sudo dnf install -y --skip-unavailable "${missing[@]}" 2>/dev/null ||
     sudo dnf install -y --setopt=strict=0 "${missing[@]}"; then
    ok "installed"
  else
    warn "dnf could not install: ${missing[*]}"
  fi
}

# ---------------------------------------------------------------- 2. themes
fetch() {  # fetch <repo name>: clone or update github.com/vinceliuice/<repo>
  local name=$1 dir="$SRC/$1"
  mkdir -p "$SRC"
  if [[ -d "$dir/.git" ]]; then
    git -C "$dir" pull -q --ff-only 2>/dev/null || echo "    (could not update $name; using the copy already downloaded)"
  else
    git clone -q --depth 1 "https://github.com/vinceliuice/$name.git" "$dir" || { warn "could not download $name"; return 1; }
  fi
}

run_in() {  # run_in <dir under $SRC> <command...>
  local dir="$SRC/$1"; shift
  ( cd "$dir" && "$@" ) >"$SRC/last-install.log" 2>&1
}

install_one() {  # install_one <label> <repo> <subdir> <command...>
  local label=$1 repo=$2 sub=$3; shift 3
  printf '    %s … ' "$label"
  if ! fetch "$repo" >/dev/null; then echo "download failed"; return; fi
  if run_in "$repo${sub:+/$sub}" "$@"; then
    echo "done"
  else
    echo "failed"
    warn "$label failed to install, last lines of its output:"
    tail -n 8 "$SRC/last-install.log" | sed 's/^/        /'
  fi
}

install_themes() {
  step "macOS look: WhiteSur"
  install_one "GTK + shell theme" WhiteSur-gtk-theme "" ./install.sh --shell -i apple
  install_one "icons"            WhiteSur-icon-theme "" ./install.sh
  install_one "cursors"          WhiteSur-cursors    "" ./install.sh
  install_one "wallpapers"       WhiteSur-wallpapers "" ./install-wallpapers.sh -t whitesur

  step "Windows look: Fluent"
  install_one "GTK + shell theme" Fluent-gtk-theme  ""        ./install.sh
  install_one "icons"             Fluent-icon-theme ""        ./install.sh
  install_one "cursors"           Fluent-icon-theme "cursors" ./install.sh
}

# ---------------------------------------------------------------- 3. extensions
EXTENSIONS=(
  "user-theme@gnome-shell-extensions.gcampax.github.com|User Themes (both looks)"
  "appindicatorsupport@rgcjonas.gmail.com|AppIndicator tray icons (both looks)"
  "dash-to-panel@jderose9.github.com|Dash to Panel (Windows taskbar)"
  "arcmenu@arcmenu.com|ArcMenu (Windows Start menu)"
  "ding@rastersoft.com|Desktop Icons NG (Windows desktop icons)"
  "dash-to-dock@micxgx.gmail.com|Dash to Dock (macOS dock)"
  "logomenu@aryan_k|Logo Menu (macOS top-left menu)"
  "just-perfection-desktop@just-perfection|Just Perfection (macOS clock on the right)"
  "blur-my-shell@aunetx|Blur my Shell (macOS translucency)"
)

# Fedora packages for extensions, used when extensions.gnome.org fails.
declare -A FEDORA_PKG=(
  [user-theme@gnome-shell-extensions.gcampax.github.com]=gnome-shell-extension-user-theme
  [appindicatorsupport@rgcjonas.gmail.com]=gnome-shell-extension-appindicator
  [dash-to-panel@jderose9.github.com]=gnome-shell-extension-dash-to-panel
  [dash-to-dock@micxgx.gmail.com]=gnome-shell-extension-dash-to-dock
  [blur-my-shell@aunetx]=gnome-shell-extension-blur-my-shell
)

ext_present() {  # known to GNOME, or already on disk (dnf installs show up after re-login)
  gnome-extensions info "$1" &>/dev/null ||
    [[ -f "$HOME/.local/share/gnome-shell/extensions/$1/metadata.json" ||
       -f "/usr/share/gnome-shell/extensions/$1/metadata.json" ]]
}

# GNOME's extension-install service (org.gnome.Shell.Extensions) quits 2 s after
# it starts unless a connected client holds it, and a pending "Install?" dialog
# does not count. This helper connects, gets one reply (which makes the service
# hold itself for us) and stays connected until setup finishes.
KEEPER_PID=""
start_keeper() {
  python3 -c '
import sys
from gi.repository import Gio, GLib
try:
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    bus.call_sync("org.gnome.Shell.Extensions", "/org/gnome/Shell/Extensions",
                  "org.gnome.Shell.Extensions", "GetExtensionInfo",
                  GLib.Variant("(s)", ("lookswitch-keepalive",)), None,
                  Gio.DBusCallFlags.NONE, 10000, None)
except GLib.Error:
    sys.exit(0)
GLib.MainLoop().run()
' &>/dev/null &
  KEEPER_PID=$!
  sleep 1
}
stop_keeper() { [[ -n "$KEEPER_PID" ]] && kill "$KEEPER_PID" 2>/dev/null; KEEPER_PID=""; }

install_extensions() {
  step "GNOME extensions"
  echo "    GNOME asks \"Download and install …?\" for each one it does not have yet: click Install."
  start_keeper
  local failed=()
  for entry in "${EXTENSIONS[@]}"; do
    local uuid=${entry%%|*} name=${entry#*|} out
    if ext_present "$uuid"; then
      ok "$name: already installed"
      continue
    fi
    printf '    %s … ' "$name"
    out=$(gdbus call --session --timeout 600 \
            --dest org.gnome.Shell.Extensions \
            --object-path /org/gnome/Shell/Extensions \
            --method org.gnome.Shell.Extensions.InstallRemoteExtension "$uuid" 2>&1)
    case "$out" in
      *successful*) echo "installed" ;;
      *cancelled*)  echo "skipped (you clicked Cancel)" ;;
      *)
        sleep 2
        if ext_present "$uuid"; then
          echo "installed"
        else
          echo "failed"
          failed+=("$uuid")
          echo "        $out"
        fi ;;
    esac
  done
  stop_keeper

  # Fall back to Fedora's own packages for anything that still failed.
  local pkgs=() names=()
  for uuid in "${failed[@]}"; do
    if [[ -n "${FEDORA_PKG[$uuid]:-}" ]]; then
      pkgs+=("${FEDORA_PKG[$uuid]}")
    else
      for entry in "${EXTENSIONS[@]}"; do [[ ${entry%%|*} == "$uuid" ]] && names+=("${entry#*|}"); done
    fi
  done
  if ((${#pkgs[@]})); then
    echo "    Trying Fedora's packages instead: ${pkgs[*]}"
    if sudo dnf install -y --skip-unavailable "${pkgs[@]}" 2>/dev/null ||
       sudo dnf install -y --setopt=strict=0 "${pkgs[@]}"; then
      ok "installed from Fedora. Log out and back in once so GNOME loads them."
    else
      warn "dnf could not install ${pkgs[*]}"
    fi
  fi
  for n in "${names[@]}"; do
    warn "$n did not install (it may not support GNOME $GS_VER yet); run 'lookswitch setup --extensions-only' later"
  done
}

# ---------------------------------------------------------------- Flatpak
flatpak_access() {
  command -v flatpak >/dev/null || return 0
  [[ -t 0 ]] || return 0
  step "Flatpak apps (optional)"
  read -rp "    Let Flatpak apps read your theme folders so they match too? [y/N] " a || a=n
  if [[ $a =~ ^[Yy] ]]; then
    flatpak override --user \
      --filesystem=xdg-config/gtk-3.0:ro --filesystem=xdg-config/gtk-4.0:ro \
      --filesystem="$HOME/.themes:ro" --filesystem=xdg-data/themes:ro \
      --filesystem="$HOME/.icons:ro" --filesystem=xdg-data/icons:ro &&
      ok "done (undo any time with: flatpak override --user --reset)"
  else
    ok "skipped"
  fi
}

((DO_DEPS))   && install_deps
((DO_THEMES)) && install_themes
((DO_EXTS))   && install_extensions
((DO_THEMES)) && flatpak_access

step "Finished"
if ((${#PROBLEMS[@]})); then
  echo "    A few things need a look:"
  printf '      - %s\n' "${PROBLEMS[@]}"
  echo "    The looks still work without them; those parts are just skipped."
else
  ok "everything is in place"
fi
echo
echo "    Open LookSwitch and pick a look (or run: lookswitch windows / lookswitch macos)."
echo "    If it says an extension is not loaded yet, log out and back in once."
