#!/usr/bin/env python3
"""
LookSwitch - one-click Windows / macOS / stock GNOME look and feel for Fedora.

    lookswitch                open the window
    lookswitch windows        switch to the Windows look
    lookswitch macos          switch to the macOS look
    lookswitch gnome          put your own GNOME setup back exactly as it was
    lookswitch status         show the current look and anything still missing
    lookswitch setup          install the themes and extensions (runs setup.sh)

How it stays safe
-----------------
The first time you leave stock GNOME, LookSwitch saves the current value of
every setting it is about to touch (baseline.json).  Every switch starts from
that snapshot and lays the chosen look on top, so switching Windows -> macOS
never leaves Windows leftovers behind, and "gnome" restores exactly what you had.
Nothing is deleted: if ~/.config/gtk-4.0 already holds your own files they are
moved into ~/.local/share/lookswitch/gtk4-backup and moved back later.

Edit LOOKS below to change what each look does.  Make edits while you are on
the GNOME look, so the snapshot picks up any new setting you add.
"""

import fcntl
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

APP_ID = "org.lookswitch.LookSwitch"
VERSION = "1.0"

HOME = Path.home()
XDG_DATA = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share")
XDG_CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
STATE_DIR = XDG_DATA / "lookswitch"
STATE_FILE = STATE_DIR / "state.json"
BASELINE_FILE = STATE_DIR / "baseline.json"
LOCK_FILE = STATE_DIR / "switch.lock"
WATCH_LOCK = STATE_DIR / "watch.lock"
USER_WALLPAPERS = STATE_DIR / "wallpapers"
GTK4_DIR = XDG_CONFIG / "gtk-4.0"
GTK4_BACKUP_DIR = STATE_DIR / "gtk4-backup"
GTK4_NAMES = ["gtk.css", "gtk-dark.css", "assets", "windows-assets"]
AUTOSTART_FILE = XDG_CONFIG / "autostart" / f"{APP_ID}.Watch.desktop"

THEME_DIRS = [HOME / ".themes", XDG_DATA / "themes", Path("/usr/share/themes")]
ICON_DIRS = [HOME / ".icons", XDG_DATA / "icons", Path("/usr/share/icons")]
EXT_DIRS = [
    XDG_DATA / "gnome-shell/extensions",
    Path("/usr/local/share/gnome-shell/extensions"),
    Path("/usr/share/gnome-shell/extensions"),
]

DEFAULT_OPTIONS = {
    "centered_taskbar": True,   # Windows 11 style (False = Windows 10, left aligned)
    "shell_theme": True,        # theme the top bar / panel / overview too
    "libadwaita": True,         # theme GTK4 apps (Settings, Files, Text Editor...)
    "wallpaper": True,          # change the wallpaper
    "shortcuts": True,          # Windows/macOS keyboard shortcuts
    "follow_dark": False,       # re-apply automatically when dark/light mode changes
}

OPTION_TEXT = {
    "centered_taskbar": ("Centered taskbar (Windows 11)",
                         "Off gives the left-aligned Windows 10 taskbar and menu"),
    "shell_theme": ("Theme the panel and overview",
                    "Uses the User Themes extension; turn off if it looks broken on your GNOME version"),
    "libadwaita": ("Theme GTK4 / libadwaita apps",
                   "Settings, Files, Text Editor and friends; reopen apps to see it"),
    "wallpaper": ("Change wallpaper",
                  "Your own pictures: ~/.local/share/lookswitch/wallpapers/<look>-light.jpg / -dark.jpg"),
    "shortcuts": ("Keyboard shortcuts",
                  "Windows: Super+D, Super+E, Alt+Tab, Ctrl+Shift+Esc... macOS: Super+Q, Super+Space, Super+Shift+4..."),
    "follow_dark": ("Follow dark / light mode",
                    "Starts a tiny helper at login that re-applies the look when you toggle dark mode"),
}

# --------------------------------------------------------------------------
# GNOME Shell extensions
# --------------------------------------------------------------------------
DASH_TO_PANEL = "dash-to-panel@jderose9.github.com"
ARCMENU = "arcmenu@arcmenu.com"
DASH_TO_DOCK = "dash-to-dock@micxgx.gmail.com"
USER_THEME = "user-theme@gnome-shell-extensions.gcampax.github.com"
APPINDICATOR = "appindicatorsupport@rgcjonas.gmail.com"
BLUR_MY_SHELL = "blur-my-shell@aunetx"
DESKTOP_ICONS = "ding@rastersoft.com"
DESKTOP_ICONS_GTK4 = "gtk4-ding@smedius.gitlab.com"
JUST_PERFECTION = "just-perfection-desktop@just-perfection"
LOGO_MENU = "logomenu@aryan_k"
FEDORA_LOGO = "background-logo@fedorahosted.org"

EXT_NAMES = {
    DASH_TO_PANEL: "Dash to Panel",
    ARCMENU: "ArcMenu",
    DASH_TO_DOCK: "Dash to Dock",
    USER_THEME: "User Themes",
    APPINDICATOR: "AppIndicator (tray icons)",
    BLUR_MY_SHELL: "Blur my Shell",
    DESKTOP_ICONS: "Desktop Icons NG",
    DESKTOP_ICONS_GTK4: "Adw. Desktop Icons",
    JUST_PERFECTION: "Just Perfection",
    LOGO_MENU: "Logo Menu",
    FEDORA_LOGO: "Fedora background logo",
}

# Extensions that reshape the panel. A look turns off the ones it does not use.
STRUCTURAL = [DASH_TO_PANEL, DASH_TO_DOCK, ARCMENU, LOGO_MENU]
# Other things that clash with a Windows/macOS layout; off in both looks.
CONFLICTS = [FEDORA_LOGO, "ubuntu-dock@ubuntu.com", "dash2dock-lite@icedman.github.com",
             "zorin-taskbar@zorinos.com", "zorin-menu@zorinos.com"]

# --------------------------------------------------------------------------
# Schemas
# --------------------------------------------------------------------------
SHELL = "org.gnome.shell"
IFACE = "org.gnome.desktop.interface"
WMPREF = "org.gnome.desktop.wm.preferences"
WMKEYS = "org.gnome.desktop.wm.keybindings"
SHELLKEYS = "org.gnome.shell.keybindings"
MEDIAKEYS = "org.gnome.settings-daemon.plugins.media-keys"
CUSTOMKB = "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding"
MUTTER = "org.gnome.mutter"
BG = "org.gnome.desktop.background"
USERTHEME_S = "org.gnome.shell.extensions.user-theme"
DTP_S = "org.gnome.shell.extensions.dash-to-panel"
DTD_S = "org.gnome.shell.extensions.dash-to-dock"
ARC_S = "org.gnome.shell.extensions.arcmenu"
JP_S = "org.gnome.shell.extensions.just-perfection"
LOGO_S = "org.gnome.shell.extensions.logo-menu"

TASKMGR_PATH = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/lookswitch-task-manager/"

# Keys always tracked in the snapshot, whatever the looks contain.
BASE_KEYS = [(SHELL, "enabled-extensions", None),
             (SHELL, "disabled-extensions", None),
             (SHELL, "disable-user-extensions", None)]

SKIP = object()  # a value function returns this to leave a key alone


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def which(*cmds):
    for c in cmds:
        if shutil.which(c):
            return c
    return None


def first_dir(dirs, names, need=None):
    """First theme/icon folder called one of `names` that contains `need`."""
    for n in names:
        for d in dirs:
            p = d / n
            if p.is_dir() and (need is None or (p / need).exists()):
                return n, p
    return None


def ext_path(uuid):
    for d in EXT_DIRS:
        p = d / uuid
        if (p / "metadata.json").exists():
            return p
    return None


def ext_installed(uuid):
    return ext_path(uuid) is not None


def kid(schema, key, path=None):
    return f"{schema}|{path or ''}|{key}"


def load_json(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def save_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True))
    tmp.replace(path)


def load_state():
    st = load_json(STATE_FILE, {})
    st.setdefault("mode", "gnome")
    opts = dict(DEFAULT_OPTIONS)
    opts.update(st.get("options", {}))
    st["options"] = opts
    st.setdefault("gtk4_backup", [])
    return st


def save_state(st):
    save_json(STATE_FILE, st)


# --------------------------------------------------------------------------
# GSettings access, including schemas shipped inside extensions
# --------------------------------------------------------------------------
class Store:
    def __init__(self):
        src = Gio.SettingsSchemaSource.get_default()
        # System extensions first, user extensions last so they win lookups.
        for d in reversed(EXT_DIRS):
            if not d.is_dir():
                continue
            for ext in sorted(d.iterdir()):
                sd = ext / "schemas"
                if (sd / "gschemas.compiled").exists():
                    try:
                        src = Gio.SettingsSchemaSource.new_from_directory(str(sd), src, False)
                    except GLib.Error:
                        pass
        self.source = src
        self._cache = {}

    def get(self, schema_id, path=None):
        k = (schema_id, path)
        if k not in self._cache:
            schema = self.source.lookup(schema_id, True) if self.source else None
            if schema is None:
                self._cache[k] = None
            else:
                if path and schema.get_path() is not None:
                    path = None  # not relocatable
                self._cache[k] = (Gio.Settings.new_full(schema, None, path), schema)
        return self._cache[k]

    def has(self, schema_id, key, path=None):
        got = self.get(schema_id, path)
        return bool(got) and got[1].has_key(key)

    def read(self, schema_id, key, path=None):
        if not self.has(schema_id, key, path):
            return None
        return self.get(schema_id, path)[0].get_value(key).unpack()

    def default(self, schema_id, key, path=None):
        if not self.has(schema_id, key, path):
            return None
        v = self.get(schema_id, path)[0].get_default_value(key)
        return v.unpack() if v is not None else None

    def user_value(self, schema_id, key, path=None):
        if not self.has(schema_id, key, path):
            return None
        return self.get(schema_id, path)[0].get_user_value(key)

    def write(self, schema_id, key, value, path=None):
        """value: python value, GLib.Variant, or None (= reset to default)."""
        got = self.get(schema_id, path)
        if not got:
            return "schema not installed"
        settings, schema = got
        if not schema.has_key(key):
            return "key not in this version"
        if value is None:
            settings.reset(key)
            return "ok"
        skey = schema.get_key(key)
        vtype = skey.get_value_type().dup_string()
        if isinstance(value, GLib.Variant):
            var = value
            if var.get_type_string() != vtype:
                settings.reset(key)
                return "ok"
        else:
            if vtype == "d":
                value = float(value)
            try:
                var = GLib.Variant(vtype, value)
            except (TypeError, ValueError, OverflowError) as e:
                return f"bad value ({e})"
        if not skey.range_check(var):
            return f"value {var.print_(False)} not accepted"
        if not settings.set_value(key, var):
            return "not writable (locked?)"
        return "ok"


# --------------------------------------------------------------------------
# Building blocks for looks
# --------------------------------------------------------------------------
@dataclass
class S:
    schema: str
    key: str
    value: object               # python value, or callable(ctx) -> value / SKIP
    tag: str = None             # option name that must be on for this to apply
    path: str = None            # for relocatable schemas


@dataclass
class Look:
    id: str
    label: str
    subtitle: str
    extensions: list            # uuid, or tuple of alternatives (first installed wins)
    settings: list
    gtk4: object = None         # callable(ctx) -> theme folder for libadwaita, or SKIP
    setup_hint: list = field(default_factory=list)


class Ctx:
    """What value functions can look at while a look is being applied."""

    def __init__(self, store, baseline, options):
        self.store = store
        self.baseline = baseline
        self.options = options
        self.missing = []
        self.dark = store.read(IFACE, "color-scheme") == "prefer-dark"

    def miss(self, what):
        if what not in self.missing:
            self.missing.append(what)

    def opt(self, name):
        return self.options.get(name, DEFAULT_OPTIONS.get(name))

    def base(self, schema, key, path=None):
        """Value of a key in your saved GNOME setup."""
        rec = self.baseline.get(kid(schema, key, path))
        if rec:
            try:
                return GLib.Variant.parse(GLib.VariantType.new(rec["t"]), rec["v"], None, None).unpack()
            except GLib.Error:
                pass
        return self.store.default(schema, key, path)


def theme(dark, light, need, label):
    def f(ctx):
        hit = first_dir(THEME_DIRS, dark if ctx.dark else light, need)
        if not hit:
            ctx.miss(label)
            return SKIP
        return hit[0]
    return f


def theme_dir(dark, light, need, label):
    def f(ctx):
        hit = first_dir(THEME_DIRS, dark if ctx.dark else light, need)
        if not hit:
            ctx.miss(label)
            return SKIP
        return hit[1]
    return f


def icons(dark, light, need, label):
    def f(ctx):
        hit = first_dir(ICON_DIRS, dark if ctx.dark else light, need)
        if not hit:
            ctx.miss(label)
            return SKIP
        return hit[0]
    return f


def wallpaper(look_id, variant, fallbacks, label=None):
    def f(ctx):
        for ext in ("jpg", "jpeg", "png", "webp"):
            p = USER_WALLPAPERS / f"{look_id}-{variant}.{ext}"
            if p.exists():
                return p.as_uri()
        for name in fallbacks:
            p = XDG_DATA / "backgrounds" / name
            if p.exists():
                return p.as_uri()
        if label:
            ctx.miss(label)
        return SKIP
    return f


def task_manager_cmd(ctx=None):
    return which("gnome-system-monitor", "resources") or SKIP


def if_task_manager(value):
    return lambda ctx: SKIP if task_manager_cmd() is SKIP else value


def task_manager_list(ctx):
    if task_manager_cmd() is SKIP:
        return SKIP
    current = list(ctx.base(MEDIAKEYS, "custom-keybindings") or [])
    return current + [TASKMGR_PATH] if TASKMGR_PATH not in current else current


def terminal_cmd(ctx=None):
    return which("ptyxis", "gnome-terminal", "kgx", "konsole", "xterm") or SKIP


def mac_logo_icon(ctx):
    hit = first_dir(THEME_DIRS, ["WhiteSur-Dark", "WhiteSur-Light"], "gnome-shell/assets")
    if hit:
        for name in ("activities-white.svg", "activities.svg"):
            p = hit[1] / "gnome-shell/assets" / name
            if p.exists():
                return str(p)
    return SKIP


def dtp_elements(ctx):
    centered = ctx.opt("centered_taskbar")
    mid = "centerMonitor" if centered else "stackedTL"
    has_menu = ext_installed(ARCMENU)
    elems = [
        {"element": "showAppsButton", "visible": not has_menu, "position": mid},
        {"element": "activitiesButton", "visible": False, "position": "stackedTL"},
        {"element": "leftBox", "visible": True, "position": mid},
        {"element": "taskbar", "visible": True, "position": mid},
        {"element": "centerBox", "visible": True, "position": "stackedBR"},
        {"element": "rightBox", "visible": True, "position": "stackedBR"},
        {"element": "dateMenu", "visible": True, "position": "stackedBR"},
        {"element": "systemMenu", "visible": True, "position": "stackedBR"},
        {"element": "desktopButton", "visible": True, "position": "stackedBR"},
    ]
    return json.dumps({str(i): elems for i in range(4)})


# --------------------------------------------------------------------------
# The looks
# --------------------------------------------------------------------------
WINDOWS = Look(
    id="windows",
    label="Windows",
    subtitle="Taskbar at the bottom, Start menu on Super, buttons on the right",
    extensions=[DASH_TO_PANEL, ARCMENU, USER_THEME, APPINDICATOR,
                (DESKTOP_ICONS, DESKTOP_ICONS_GTK4)],
    gtk4=theme_dir(["Fluent-Dark"], ["Fluent-Light", "Fluent"], "gtk-4.0/gtk.css", "Fluent GTK theme"),
    settings=[
        S(IFACE, "gtk-theme", theme(["Fluent-Dark"], ["Fluent-Light", "Fluent"], "gtk-3.0", "Fluent GTK theme")),
        S(IFACE, "icon-theme", icons(["Fluent-dark", "Fluent"], ["Fluent", "Fluent-light"], "index.theme", "Fluent icons")),
        S(IFACE, "cursor-theme", icons(["Fluent-cursors"], ["Fluent-cursors"], "cursors", "Fluent cursors")),
        S(USERTHEME_S, "name", theme(["Fluent-Dark"], ["Fluent-Light", "Fluent"], "gnome-shell/gnome-shell.css",
                                     "Fluent shell theme"), tag="shell_theme"),
        S(IFACE, "accent-color", "blue"),
        S(IFACE, "enable-hot-corners", False),
        S(IFACE, "clock-show-date", True),
        S(IFACE, "clock-show-weekday", False),
        S(WMPREF, "button-layout", "appmenu:minimize,maximize,close"),
        S(MUTTER, "edge-tiling", True),
        S(MUTTER, "center-new-windows", False),
        # Dash to Panel: one bottom taskbar, no top bar
        S(DTP_S, "panel-positions", json.dumps({str(i): "BOTTOM" for i in range(4)})),
        S(DTP_S, "panel-element-positions", dtp_elements),
        S(DTP_S, "stockgs-keep-top-panel", False),
        S(DTP_S, "hide-overview-on-startup", True),
        S(DTP_S, "show-activities-button", False),
        S(DTP_S, "click-action", "CYCLE-MIN"),
        # ArcMenu: Start menu on the Super key
        S(ARC_S, "menu-layout", lambda c: "Eleven" if c.opt("centered_taskbar") else "Windows"),
        S(ARC_S, "force-menu-location", lambda c: "BottomCentered" if c.opt("centered_taskbar") else "Off"),
        S(ARC_S, "enable-menu-hotkey", True),
        S(ARC_S, "menu-hotkey-type", "Super_L"),
        # Keyboard shortcuts
        S(WMKEYS, "show-desktop", ["<Super>d"], tag="shortcuts"),
        S(WMKEYS, "switch-windows", ["<Alt>Tab"], tag="shortcuts"),
        S(WMKEYS, "switch-windows-backward", ["<Shift><Alt>Tab"], tag="shortcuts"),
        S(WMKEYS, "switch-applications", ["<Super>Tab"], tag="shortcuts"),
        S(WMKEYS, "switch-applications-backward", ["<Shift><Super>Tab"], tag="shortcuts"),
        S(MEDIAKEYS, "home", ["<Super>e"], tag="shortcuts"),
        S(SHELLKEYS, "show-screenshot-ui", ["Print", "<Shift><Super>s"], tag="shortcuts"),
        S(MEDIAKEYS, "custom-keybindings", task_manager_list, tag="shortcuts"),
        S(CUSTOMKB, "name", if_task_manager("Task Manager (LookSwitch)"), tag="shortcuts", path=TASKMGR_PATH),
        S(CUSTOMKB, "command", task_manager_cmd, tag="shortcuts", path=TASKMGR_PATH),
        S(CUSTOMKB, "binding", if_task_manager("<Control><Shift>Escape"), tag="shortcuts", path=TASKMGR_PATH),
    ],
)

MACOS = Look(
    id="macos",
    label="macOS",
    subtitle="Menu bar on top, dock at the bottom, traffic-light buttons on the left",
    extensions=[DASH_TO_DOCK, USER_THEME, APPINDICATOR, BLUR_MY_SHELL, JUST_PERFECTION, LOGO_MENU],
    gtk4=theme_dir(["WhiteSur-Dark", "WhiteSur-Dark-solid"], ["WhiteSur-Light", "WhiteSur-Light-solid"],
                   "gtk-4.0/gtk.css", "WhiteSur GTK theme"),
    settings=[
        S(IFACE, "gtk-theme", theme(["WhiteSur-Dark", "WhiteSur-Dark-solid"],
                                    ["WhiteSur-Light", "WhiteSur-Light-solid"], "gtk-3.0", "WhiteSur GTK theme")),
        S(IFACE, "icon-theme", icons(["WhiteSur-dark", "WhiteSur"], ["WhiteSur", "WhiteSur-light"],
                                     "index.theme", "WhiteSur icons")),
        S(IFACE, "cursor-theme", icons(["WhiteSur-cursors"], ["WhiteSur-cursors"], "cursors", "WhiteSur cursors")),
        S(USERTHEME_S, "name", theme(["WhiteSur-Dark"], ["WhiteSur-Light"], "gnome-shell/gnome-shell.css",
                                     "WhiteSur shell theme"), tag="shell_theme"),
        S(IFACE, "accent-color", "blue"),
        S(IFACE, "enable-hot-corners", False),
        S(IFACE, "clock-show-date", True),
        S(IFACE, "clock-show-weekday", True),
        S(WMPREF, "button-layout", "close,minimize,maximize:"),
        S(MUTTER, "center-new-windows", True),
        S(MUTTER, "edge-tiling", True),
        S(BG, "picture-uri", wallpaper("macos", "light", ["WhiteSur-light.jpg", "WhiteSur.jpg"],
                                       "WhiteSur wallpapers"), tag="wallpaper"),
        S(BG, "picture-uri-dark", wallpaper("macos", "dark", ["WhiteSur-dark.jpg"]), tag="wallpaper"),
        # Dash to Dock: always-visible dock at the bottom, like a fresh Mac
        S(DTD_S, "dock-position", "BOTTOM"),
        S(DTD_S, "extend-height", False),
        S(DTD_S, "dock-fixed", True),
        S(DTD_S, "dash-max-icon-size", 48),
        S(DTD_S, "show-trash", True),
        S(DTD_S, "show-mounts", False),
        S(DTD_S, "show-apps-at-top", True),
        S(DTD_S, "show-show-apps-button", True),
        S(DTD_S, "click-action", "minimize-or-previews"),
        S(DTD_S, "running-indicator-style", "DOTS"),
        S(DTD_S, "apply-custom-theme", False),
        S(DTD_S, "custom-theme-shrink", True),
        S(DTD_S, "transparency-mode", "DYNAMIC"),
        S(DTD_S, "disable-overview-on-startup", True),
        # Just Perfection: start on the desktop, clock at the far right
        S(JP_S, "startup-status", 0),
        S(JP_S, "clock-menu-position", 1),
        S(JP_S, "clock-menu-position-offset", 20),
        # Logo Menu: the "Apple menu" (About, Settings, Force Quit, Sleep, Restart...)
        S(LOGO_S, "show-activities-button", False),
        S(LOGO_S, "show-power-options", True),
        S(LOGO_S, "use-custom-icon", lambda c: mac_logo_icon(c) is not SKIP),
        S(LOGO_S, "custom-icon-path", mac_logo_icon),
        S(LOGO_S, "menu-button-terminal", terminal_cmd),
        S(LOGO_S, "menu-button-system-monitor", task_manager_cmd),
        # Keyboard shortcuts (Super plays the Command key)
        S(WMKEYS, "close", ["<Alt>F4", "<Super>q"], tag="shortcuts"),
        S(SHELLKEYS, "toggle-overview", ["<Super>space"], tag="shortcuts"),
        S(WMKEYS, "switch-input-source", ["<Control>space", "XF86Keyboard"], tag="shortcuts"),
        S(WMKEYS, "switch-input-source-backward", ["<Shift><Control>space", "<Shift>XF86Keyboard"], tag="shortcuts"),
        S(SHELLKEYS, "screenshot", ["<Shift>Print", "<Shift><Super>3"], tag="shortcuts"),
        S(SHELLKEYS, "show-screenshot-ui", ["Print", "<Shift><Super>4", "<Shift><Super>5"], tag="shortcuts"),
    ],
)

LOOKS = {"windows": WINDOWS, "macos": MACOS}
ALIASES = {"win": "windows", "windows": "windows", "mac": "macos", "macos": "macos", "osx": "macos",
           "gnome": "gnome", "default": "gnome", "restore": "gnome", "reset": "gnome"}
LABELS = {"windows": "Windows", "macos": "macOS", "gnome": "GNOME"}


def tracked_keys():
    keys = list(BASE_KEYS)
    for look in LOOKS.values():
        for s in look.settings:
            k = (s.schema, s.key, s.path)
            if k not in keys:
                keys.append(k)
    return keys


def resolve_ext(spec):
    """uuid or tuple of alternatives -> (uuid to use or None, display name)."""
    alts = spec if isinstance(spec, tuple) else (spec,)
    for u in alts:
        if ext_installed(u):
            return u, EXT_NAMES.get(u, u)
    return None, EXT_NAMES.get(alts[0], alts[0])


# --------------------------------------------------------------------------
# Snapshot, switching, libadwaita files
# --------------------------------------------------------------------------
def capture_baseline(store):
    snap = {}
    for schema, key, path in tracked_keys():
        v = store.user_value(schema, key, path)
        snap[kid(schema, key, path)] = None if v is None else {"t": v.get_type_string(), "v": v.print_(True)}
    return snap


def _gtk4_ours(p):
    if not p.is_symlink():
        return False
    target = os.readlink(p)
    return "/gtk-4.0/" in target and any(target.startswith(str(d)) for d in THEME_DIRS)


def gtk4_clear():
    for name in GTK4_NAMES:
        p = GTK4_DIR / name
        if _gtk4_ours(p):
            p.unlink()  # our own symlink, never a real file


def gtk4_backup(state, log):
    for name in GTK4_NAMES:
        p = GTK4_DIR / name
        if (p.exists() or p.is_symlink()) and not _gtk4_ours(p):
            GTK4_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
            dest = GTK4_BACKUP_DIR / name
            if dest.exists() or dest.is_symlink():
                dest = GTK4_BACKUP_DIR / f"{name}.{int(time.time())}"
            shutil.move(str(p), str(dest))
            state["gtk4_backup"].append([name, str(dest)])
            log(f"Moved your {p} to {dest} (it comes back on the GNOME look)")


def gtk4_restore(state, log):
    left = []
    for name, src in reversed(state.get("gtk4_backup", [])):
        p, s = GTK4_DIR / name, Path(src)
        if not (s.exists() or s.is_symlink()):
            continue
        if p.exists() or p.is_symlink():
            left.append([name, src])
            continue
        GTK4_DIR.mkdir(parents=True, exist_ok=True)
        shutil.move(src, str(p))
        log(f"Put back your {p}")
    for name, src in left:
        log(f"Kept {src} in the backup folder because {GTK4_DIR / name} already exists", "warn")
    state["gtk4_backup"] = list(reversed(left))


def gtk4_link(folder, log):
    GTK4_DIR.mkdir(parents=True, exist_ok=True)
    for name in GTK4_NAMES:
        src = Path(folder) / "gtk-4.0" / name
        dst = GTK4_DIR / name
        if src.exists() and not (dst.exists() or dst.is_symlink()):
            dst.symlink_to(src)
    log(f"GTK4 apps now use {Path(folder).name} (reopen apps to see it)")


class _Lock:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.path, "w")
        fcntl.flock(self.fh, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        fcntl.flock(self.fh, fcntl.LOCK_UN)
        self.fh.close()


def switch(target, log=None):
    """Apply 'windows', 'macos' or 'gnome'. Returns list of missing pieces."""
    log = log or (lambda msg, level="info": print(msg))
    with _Lock(LOCK_FILE):
        state = load_state()
        store = Store()
        current = state.get("mode", "gnome")

        if target == "gnome" and current == "gnome":
            gtk4_clear()
            gtk4_restore(state, log)
            save_state(state)
            log("Already on your own GNOME setup")
            return []

        if current == "gnome" or not BASELINE_FILE.exists():
            baseline = capture_baseline(store)
            save_json(BASELINE_FILE, baseline)
            log("Saved a snapshot of your GNOME settings")
        else:
            baseline = load_json(BASELINE_FILE, {})

        # Start from the snapshot ...
        plan = {}
        for schema, key, path in tracked_keys():
            rec = baseline.get(kid(schema, key, path))
            val = None
            if rec:
                try:
                    val = GLib.Variant.parse(GLib.VariantType.new(rec["t"]), rec["v"], None, None)
                except GLib.Error:
                    val = None
            plan[(schema, key, path)] = val

        ctx = Ctx(store, baseline, state["options"])
        from_look = set()
        want = []
        if target != "gnome":
            look = LOOKS[target]
            # ... lay the look on top
            for s in look.settings:
                if s.tag and not ctx.opt(s.tag):
                    continue
                v = s.value(ctx) if callable(s.value) else s.value
                if v is SKIP:
                    continue
                plan[(s.schema, s.key, s.path)] = v
                from_look.add((s.schema, s.key, s.path))

            for spec in look.extensions:
                uuid, name = resolve_ext(spec)
                if uuid == USER_THEME and not ctx.opt("shell_theme"):
                    continue
                if uuid:
                    want.append(uuid)
                else:
                    ctx.miss(f"{name} extension")
            off = [u for u in STRUCTURAL + CONFLICTS if u not in want]
            enabled = list(ctx.base(SHELL, "enabled-extensions") or [])
            disabled = list(ctx.base(SHELL, "disabled-extensions") or [])
            enabled = [u for u in enabled if u not in off] + [u for u in want if u not in enabled]
            disabled = [u for u in disabled if u not in want] + \
                       [u for u in off if ext_installed(u) and u not in disabled]
            plan[(SHELL, "enabled-extensions", None)] = enabled
            plan[(SHELL, "disabled-extensions", None)] = disabled
            plan[(SHELL, "disable-user-extensions", None)] = False

        # Write settings first, the extension lists last.
        last = {(SHELL, "enabled-extensions", None), (SHELL, "disabled-extensions", None)}
        for k in sorted(plan, key=lambda k: k in last):
            schema, key, path = k
            res = store.write(schema, key, plan[k], path)
            if res == "key not in this version":
                if k in from_look:
                    log(f"  skipped {schema} {key} (not in your GNOME/extension version)")
            elif res not in ("ok", "schema not installed"):
                log(f"  {schema} {key}: {res}", "warn")
        Gio.Settings.sync()

        # libadwaita / GTK4 apps
        gtk4_clear()
        folder = None
        if target != "gnome" and state["options"].get("libadwaita") and LOOKS[target].gtk4:
            folder = LOOKS[target].gtk4(ctx)
            folder = None if folder is SKIP else folder
        if folder:
            gtk4_backup(state, log)
            gtk4_link(folder, log)
        else:
            gtk4_restore(state, log)

        state["mode"] = target
        state["want_extensions"] = want
        save_state(state)

    if target == "gnome":
        log("Back to your own GNOME setup")
    else:
        log(f"Switched to the {LABELS[target]} look")
    for m in ctx.missing:
        log(f"Missing: {m} (run setup to install it)", "warn")
    return ctx.missing


def requirements(look_id, state=None):
    """Dry run: what would be missing for a look right now."""
    state = state or load_state()
    store = Store()
    ctx = Ctx(store, load_json(BASELINE_FILE, {}), state["options"])
    look = LOOKS[look_id]
    for s in look.settings:
        if s.tag and not ctx.opt(s.tag):
            continue
        if callable(s.value):
            s.value(ctx)
    if look.gtk4 and ctx.opt("libadwaita"):
        look.gtk4(ctx)
    for spec in look.extensions:
        uuid, name = resolve_ext(spec)
        if uuid is None and not (spec == USER_THEME and not ctx.opt("shell_theme")):
            ctx.miss(f"{name} extension")
    return ctx.missing


# --------------------------------------------------------------------------
# Talking to GNOME Shell about extension health
# --------------------------------------------------------------------------
EXT_STATE_TEXT = {3: "failed to start", 4: "is not compatible with this GNOME version yet"}


def extension_report(uuids):
    """Plain-language problems with the extensions a look needs."""
    try:
        proxy = Gio.DBusProxy.new_for_bus_sync(
            Gio.BusType.SESSION, Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES, None,
            "org.gnome.Shell.Extensions", "/org/gnome/Shell/Extensions",
            "org.gnome.Shell.Extensions", None)
    except GLib.Error:
        return []
    problems = []
    for u in uuids:
        try:
            info = proxy.call_sync("GetExtensionInfo", GLib.Variant("(s)", (u,)),
                                   Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]
        except GLib.Error:
            return problems  # Shell not reachable (not a GNOME session)
        name = EXT_NAMES.get(u, u)
        if not info:
            problems.append(f"{name} is installed but GNOME has not loaded it yet: log out and back in once")
            continue
        st = int(info.get("state", 0))
        if st in EXT_STATE_TEXT:
            err = info.get("error") or ""
            problems.append(f"{name} {EXT_STATE_TEXT[st]}" + (f": {err}" if err else ""))
    return problems


# --------------------------------------------------------------------------
# Follow dark/light mode helper
# --------------------------------------------------------------------------
def set_follow_dark(enabled):
    state = load_state()
    state["options"]["follow_dark"] = bool(enabled)
    save_state(state)
    if enabled:
        AUTOSTART_FILE.parent.mkdir(parents=True, exist_ok=True)
        exe = shlex.quote(str(Path(sys.argv[0]).resolve()))
        AUTOSTART_FILE.write_text(
            "[Desktop Entry]\nType=Application\nName=LookSwitch dark-mode helper\n"
            f"Exec={exe} --watch\nNoDisplay=true\nX-GNOME-Autostart-enabled=true\n")
        subprocess.Popen([sys.executable, str(Path(sys.argv[0]).resolve()), "--watch"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    else:
        if AUTOSTART_FILE.exists():
            AUTOSTART_FILE.unlink()  # the file LookSwitch itself created
        try:
            pid = int(WATCH_LOCK.read_text().strip() or 0)
            if pid:
                os.kill(pid, signal.SIGTERM)
        except (OSError, ValueError):
            pass


def run_watch():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    fh = open(WATCH_LOCK, "a+")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0  # already running
    fh.seek(0)
    fh.truncate()
    fh.write(str(os.getpid()))
    fh.flush()
    store = Store()
    settings = store.get(IFACE)[0]
    loop = GLib.MainLoop()

    def changed(*_):
        st = load_state()
        if not st["options"].get("follow_dark"):
            loop.quit()
            return
        if st["mode"] != "gnome":
            switch(st["mode"], log=lambda *a: None)

    settings.connect("changed::color-scheme", changed)
    loop.run()
    return 0


# --------------------------------------------------------------------------
# Setup script
# --------------------------------------------------------------------------
def setup_script():
    for p in (STATE_DIR / "setup.sh", Path(__file__).resolve().with_name("setup.sh")):
        if p.exists():
            return p
    return None


def open_setup_in_terminal():
    script = setup_script()
    if not script:
        return "setup.sh not found; reinstall LookSwitch"
    cmd = ["bash", str(script), "--pause"]
    for term, args in (("ptyxis", ["--new-window", "--"]), ("gnome-terminal", ["--"]),
                       ("kgx", ["--"]), ("konsole", ["-e"]), ("xterm", ["-e"])):
        if shutil.which(term):
            try:
                subprocess.Popen([term, *args, *cmd], start_new_session=True)
                return None
            except OSError:
                continue
    return "No terminal app found. Run this yourself: bash " + str(script)


# --------------------------------------------------------------------------
# Window
# --------------------------------------------------------------------------
def run_gui():
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gdk, Gtk
    import math

    css = """
    .lookcard { padding: 12px; border-radius: 14px; }
    .lookcard.active-look { box-shadow: inset 0 0 0 3px @accent_bg_color; }
    .look-title { font-weight: 700; font-size: 1.15em; }
    .look-status { font-size: 0.85em; }
    .look-status.active { color: @accent_color; font-weight: 700; }
    .look-status.needs { color: @warning_color; }
    .logview { font-family: monospace; font-size: 0.85em; }
    """

    def esc(text):
        return GLib.markup_escape_text(text)

    def rrect(cr, x, y, w, h, r):
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()

    def draw_preview(kind, cr, w, h, dark):
        import cairo
        rrect(cr, 0, 0, w, h, 10)
        cr.clip()
        grads = {
            "windows": ((0.05, 0.22, 0.55), (0.30, 0.62, 0.95)),
            "macos": ((0.35, 0.22, 0.60), (0.96, 0.58, 0.42)),
            "gnome": ((0.13, 0.17, 0.25), (0.25, 0.38, 0.60)),
        }
        a, b = grads[kind]
        g = cairo.LinearGradient(0, 0, w, h)
        g.add_color_stop_rgb(0, *a)
        g.add_color_stop_rgb(1, *b)
        cr.set_source(g)
        cr.paint()

        win_bg = (0.16, 0.16, 0.18) if dark else (0.98, 0.98, 0.98)
        bar_bg = (0.22, 0.22, 0.25) if dark else (0.90, 0.90, 0.92)
        glyph = (0.85, 0.85, 0.85) if dark else (0.30, 0.30, 0.30)
        top = h * 0.12 if kind != "windows" else 0
        wx, wy, ww, wh = w * 0.17, top + h * 0.10, w * 0.62, h * 0.50
        cr.set_source_rgba(0, 0, 0, 0.25)
        rrect(cr, wx + 2, wy + 3, ww, wh, 7)
        cr.fill()
        cr.set_source_rgb(*win_bg)
        rrect(cr, wx, wy, ww, wh, 7)
        cr.fill()
        cr.set_source_rgb(*bar_bg)
        rrect(cr, wx, wy, ww, h * 0.10, 7)
        cr.fill()
        cr.rectangle(wx, wy + h * 0.05, ww, h * 0.05)
        cr.fill()
        ty = wy + h * 0.05
        if kind == "macos":
            for i, col in enumerate(((1, 0.37, 0.34), (1, 0.74, 0.18), (0.16, 0.78, 0.25))):
                cr.set_source_rgb(*col)
                cr.arc(wx + 9 + i * 9, ty, 3, 0, 2 * math.pi)
                cr.fill()
        elif kind == "windows":
            cr.set_source_rgb(*glyph)
            cr.set_line_width(1.2)
            x0 = wx + ww - 34
            cr.move_to(x0, ty)
            cr.line_to(x0 + 6, ty)
            cr.rectangle(x0 + 12, ty - 3, 6, 6)
            cr.move_to(x0 + 24, ty - 3)
            cr.line_to(x0 + 30, ty + 3)
            cr.move_to(x0 + 30, ty - 3)
            cr.line_to(x0 + 24, ty + 3)
            cr.stroke()
        else:
            cr.set_source_rgba(0.5, 0.5, 0.5, 0.35)
            cr.arc(wx + ww - 9, ty, 4, 0, 2 * math.pi)
            cr.fill()
            cr.set_source_rgb(*glyph)
            cr.set_line_width(1)
            cr.move_to(wx + ww - 11, ty - 2)
            cr.line_to(wx + ww - 7, ty + 2)
            cr.move_to(wx + ww - 7, ty - 2)
            cr.line_to(wx + ww - 11, ty + 2)
            cr.stroke()
        # body lines
        cr.set_source_rgba(*glyph, 0.25)
        for i in range(3):
            rrect(cr, wx + 10, wy + h * 0.16 + i * h * 0.08, ww * (0.75 - i * 0.15), h * 0.035, 2)
            cr.fill()

        icon_cols = ((0.95, 0.35, 0.30), (0.25, 0.70, 0.35), (0.98, 0.75, 0.20),
                     (0.55, 0.40, 0.90), (0.20, 0.65, 0.90), (0.90, 0.45, 0.70))
        if kind == "windows":
            bh = h * 0.14
            cr.set_source_rgba(0.08, 0.10, 0.16, 0.82)
            cr.rectangle(0, h - bh, w, bh)
            cr.fill()
            n, s, gap = 6, bh * 0.56, bh * 0.25
            x = (w - (n * s + (n - 1) * gap)) / 2
            for i in range(n):
                cr.set_source_rgb(*((0.35, 0.65, 1.0) if i == 0 else icon_cols[i]))
                rrect(cr, x + i * (s + gap), h - bh + (bh - s) / 2, s, s, 2.5)
                cr.fill()
            cr.set_source_rgba(1, 1, 1, 0.8)
            rrect(cr, w - 30, h - bh * 0.66, 22, bh * 0.14, 1)
            cr.fill()
            rrect(cr, w - 26, h - bh * 0.42, 18, bh * 0.12, 1)
            cr.fill()
        else:
            cr.set_source_rgba(0, 0, 0, 0.88 if kind == "gnome" else 0.35)
            cr.rectangle(0, 0, w, top)
            cr.fill()
            cr.set_source_rgba(1, 1, 1, 0.85)
            if kind == "gnome":
                rrect(cr, 8, top * 0.35, 18, top * 0.3, top * 0.15)
                cr.fill()
                rrect(cr, w / 2 - 14, top * 0.35, 28, top * 0.3, 1)
                cr.fill()
            else:
                cr.arc(10, top / 2, top * 0.22, 0, 2 * math.pi)
                cr.fill()
                for i, ln in enumerate((14, 18, 12)):
                    rrect(cr, 20 + i * 22, top * 0.38, ln, top * 0.24, 1)
                    cr.fill()
                rrect(cr, w - 40, top * 0.36, 32, top * 0.28, 1)
                cr.fill()
            for i in range(3):
                rrect(cr, w - 8 - (40 if kind == "macos" else 0) - (i + 1) * 9, top * 0.36, 6, top * 0.28, 1)
                cr.fill()
            if kind == "macos":
                n, s, gap = 6, h * 0.10, h * 0.03
                dw = n * s + (n - 1) * gap + 10
                dx, dy = (w - dw) / 2, h - s - 14
                cr.set_source_rgba(1, 1, 1, 0.35)
                rrect(cr, dx, dy, dw, s + 8, 6)
                cr.fill()
                for i in range(n):
                    cr.set_source_rgb(*icon_cols[i])
                    rrect(cr, dx + 5 + i * (s + gap), dy + 4, s, s, 3)
                    cr.fill()

    class LookCard(Gtk.Button):
        def __init__(self, look_id, title, subtitle, on_click):
            super().__init__()
            self.look_id = look_id
            self.add_css_class("card")
            self.add_css_class("lookcard")
            self.add_css_class("flat")
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            self.area = Gtk.DrawingArea(content_width=210, content_height=128)
            self.area.set_draw_func(self._draw)
            box.append(self.area)
            t = Gtk.Label(label=title, xalign=0)
            t.add_css_class("look-title")
            box.append(t)
            sub = Gtk.Label(label=subtitle, xalign=0, wrap=True, max_width_chars=28)
            sub.add_css_class("dim-label")
            sub.add_css_class("caption")
            box.append(sub)
            self.status = Gtk.Label(xalign=0)
            self.status.add_css_class("look-status")
            box.append(self.status)
            self.set_child(box)
            self.connect("clicked", lambda *_: on_click(look_id))

        def _draw(self, area, cr, w, h):
            dark = Adw.StyleManager.get_default().get_dark()
            try:
                draw_preview(self.look_id, cr, w, h, dark)
            except Exception:  # preview is decoration only
                pass

        def set_state(self, active, needs):
            for c in ("active", "needs"):
                self.status.remove_css_class(c)
            if active:
                self.add_css_class("active-look")
                self.status.set_label("Current look")
                self.status.add_css_class("active")
            else:
                self.remove_css_class("active-look")
                if needs:
                    self.status.set_label("Needs setup (works partly without it)")
                    self.status.add_css_class("needs")
                else:
                    self.status.set_label("Ready")

    class MainWindow(Adw.ApplicationWindow):
        def __init__(self, app):
            super().__init__(application=app, title="LookSwitch")
            self.set_default_size(800, 760)
            self.toasts = Adw.ToastOverlay()
            view = Adw.ToolbarView()
            header = Adw.HeaderBar()
            menu = Gio.Menu()
            menu.append("Install themes and extensions…", "app.setup")
            menu.append("Open the Extensions app", "app.extensions")
            menu.append("About LookSwitch", "app.about")
            header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu))
            view.add_top_bar(header)

            desk = os.environ.get("XDG_CURRENT_DESKTOP", "")
            if "GNOME" not in desk.upper():
                banner = Adw.Banner(title=esc(f"LookSwitch is made for GNOME; this session reports '{desk or 'unknown'}'."))
                banner.set_revealed(True)
                view.add_top_bar(banner)

            scroller = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
            clamp = Adw.Clamp(maximum_size=860)
            body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18,
                           margin_top=18, margin_bottom=24, margin_start=18, margin_end=18)
            title = Gtk.Label(label="Pick a look", xalign=0)
            title.add_css_class("title-1")
            body.append(title)
            hint = Gtk.Label(xalign=0, wrap=True, label=(
                "One click switches themes, panel, dock, window buttons and shortcuts. "
                "Your own GNOME setup is saved the first time you switch, so GNOME always "
                "brings back exactly what you had."))
            hint.add_css_class("dim-label")
            body.append(hint)

            row = Gtk.Box(spacing=12, homogeneous=True)
            self.cards = {}
            for lid, ttl, sub in (("windows", "Windows", WINDOWS.subtitle),
                                  ("macos", "macOS", MACOS.subtitle),
                                  ("gnome", "GNOME", "Your own Fedora setup, exactly as you left it")):
                card = LookCard(lid, ttl, sub, self.on_pick)
                self.cards[lid] = card
                row.append(card)
            body.append(row)

            opts = Adw.PreferencesGroup(title="Options",
                                        description="Changes apply right away to the current look.")
            self.switches = {}
            state = load_state()
            for name, (ttl, sub) in OPTION_TEXT.items():
                if hasattr(Adw, "SwitchRow"):
                    r = Adw.SwitchRow(title=esc(ttl), subtitle=esc(sub))
                    r.set_active(bool(state["options"].get(name)))
                    r.connect("notify::active", self.on_option, name)
                else:
                    r = Adw.ActionRow(title=esc(ttl), subtitle=esc(sub))
                    sw = Gtk.Switch(active=bool(state["options"].get(name)), valign=Gtk.Align.CENTER)
                    sw.connect("notify::active", self.on_option, name)
                    r.add_suffix(sw)
                self.switches[name] = r
                opts.add(r)
            body.append(opts)

            self.setup_group = Adw.PreferencesGroup(
                title="Setup", description="Themes and extensions each look uses.")
            btn = Gtk.Button(label="Install…", valign=Gtk.Align.CENTER)
            btn.add_css_class("suggested-action")
            btn.connect("clicked", lambda *_: self.run_setup())
            refresh = Gtk.Button(icon_name="view-refresh-symbolic", valign=Gtk.Align.CENTER,
                                 tooltip_text="Check again")
            refresh.add_css_class("flat")
            refresh.connect("clicked", lambda *_: self.refresh())
            suffix = Gtk.Box(spacing=6)
            suffix.append(refresh)
            suffix.append(btn)
            self.setup_group.set_header_suffix(suffix)
            self.setup_rows = {}
            for lid in LOOKS:
                r = Adw.ActionRow(title=LABELS[lid])
                if hasattr(r, "set_subtitle_lines"):
                    r.set_subtitle_lines(3)
                self.setup_rows[lid] = r
                self.setup_group.add(r)
            body.append(self.setup_group)

            exp = Gtk.Expander(label="Details of the last switch")
            self.logbuf = Gtk.TextBuffer()
            tv = Gtk.TextView(buffer=self.logbuf, editable=False, cursor_visible=False,
                              wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=8, bottom_margin=8,
                              left_margin=8, right_margin=8)
            tv.add_css_class("logview")
            sw = Gtk.ScrolledWindow(min_content_height=140, child=tv)
            sw.add_css_class("card")
            exp.set_child(sw)
            body.append(exp)

            clamp.set_child(body)
            scroller.set_child(clamp)
            view.set_content(scroller)
            self.toasts.set_child(view)
            self.set_content(self.toasts)
            Adw.StyleManager.get_default().connect(
                "notify::dark", lambda *_: [c.area.queue_draw() for c in self.cards.values()])
            self.refresh()

        # -- helpers
        def log(self, msg, level="info"):
            end = self.logbuf.get_end_iter()
            self.logbuf.insert(end, ("⚠ " if level == "warn" else "") + msg + "\n")

        def toast(self, text):
            self.toasts.add_toast(Adw.Toast(title=text, timeout=4))

        def refresh(self):
            state = load_state()
            for lid, card in self.cards.items():
                needs = requirements(lid, state) if lid in LOOKS else []
                card.set_state(state["mode"] == lid, bool(needs))
                if lid in self.setup_rows:
                    self.setup_rows[lid].set_subtitle(
                        "All set" if not needs else esc("Missing: " + ", ".join(needs)))

        # -- actions
        def on_pick(self, look_id):
            self.logbuf.set_text("")
            self.set_cursor(Gdk.Cursor.new_from_name("wait"))
            try:
                missing = switch(look_id, self.log)
            except Exception as e:  # keep the window alive, show what broke
                self.log(f"Error: {e}", "warn")
                self.toast("Something went wrong; see Details")
                missing = None
            finally:
                self.set_cursor(None)
            self.refresh()
            if missing is None:
                return
            if look_id == "gnome":
                self.toast("Back to your own GNOME setup")
            elif missing:
                self.toast(f"{LABELS[look_id]} look applied, but some parts are missing (see Setup)")
            else:
                self.toast(f"{LABELS[look_id]} look applied. Reopen apps to restyle them fully.")
            if look_id in LOOKS:
                GLib.timeout_add(2000, self.check_extensions)

        def check_extensions(self):
            want = load_state().get("want_extensions", [])
            for p in extension_report(want):
                self.log(p, "warn")
                self.toast(p)
            return False

        def on_option(self, widget, _pspec, name):
            value = widget.get_active()
            if name == "follow_dark":
                set_follow_dark(value)
                self.toast("Dark-mode helper on" if value else "Dark-mode helper off")
                return
            state = load_state()
            state["options"][name] = value
            save_state(state)
            if state["mode"] != "gnome":
                self.on_pick(state["mode"])
            else:
                self.refresh()

        def run_setup(self):
            err = open_setup_in_terminal()
            self.toast(err or "Setup opened in a terminal. Come back and press ↻ when it finishes.")

    class App(Adw.Application):
        def __init__(self):
            flags = getattr(Gio.ApplicationFlags, "DEFAULT_FLAGS", Gio.ApplicationFlags.FLAGS_NONE)
            super().__init__(application_id=APP_ID, flags=flags)

        def do_startup(self):
            Adw.Application.do_startup(self)
            provider = Gtk.CssProvider()
            if hasattr(provider, "load_from_string"):
                provider.load_from_string(css)
            else:
                provider.load_from_data(css.encode())
            Gtk.StyleContext.add_provider_for_display(
                Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            for name, cb in (("setup", self.on_setup), ("extensions", self.on_extensions),
                             ("about", self.on_about)):
                act = Gio.SimpleAction.new(name, None)
                act.connect("activate", cb)
                self.add_action(act)

        def do_activate(self):
            win = self.props.active_window or MainWindow(self)
            win.present()

        def on_setup(self, *_):
            self.props.active_window.run_setup()

        def on_extensions(self, *_):
            for did in ("org.gnome.Extensions.desktop", "com.mattjakeman.ExtensionManager.desktop"):
                try:
                    info = Gio.DesktopAppInfo.new(did)
                except TypeError:
                    info = None
                if info:
                    info.launch([], None)
                    return
            self.props.active_window.toast("Install 'Extensions' from GNOME Software first")

        def on_about(self, *_):
            kw = dict(application_name="LookSwitch", version=VERSION, application_icon=APP_ID,
                      comments="One-click Windows, macOS or stock GNOME look for Fedora.",
                      license_type=Gtk.License.MIT_X11)
            if hasattr(Adw, "AboutDialog"):
                Adw.AboutDialog(**kw).present(self.props.active_window)
            else:
                Adw.AboutWindow(transient_for=self.props.active_window, **kw).present()

    return App().run([sys.argv[0]])


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------
def cli_log(msg, level="info"):
    print(("warning: " if level == "warn" else "") + msg, file=sys.stderr if level == "warn" else sys.stdout)


def main(argv):
    if len(argv) < 2:
        return run_gui()
    cmd = argv[1].lower()
    if cmd in ("-h", "--help", "help"):
        print(__doc__.strip().split("\n\nHow it stays safe")[0])
        return 0
    if cmd == "--watch":
        return run_watch()
    if cmd == "--version":
        print(VERSION)
        return 0
    if cmd == "setup":
        script = setup_script()
        if not script:
            print("setup.sh not found", file=sys.stderr)
            return 1
        os.execvp("bash", ["bash", str(script), *argv[2:]])
    if cmd == "status":
        state = load_state()
        print(f"Current look: {LABELS.get(state['mode'], state['mode'])}")
        for lid in LOOKS:
            need = requirements(lid, state)
            print(f"  {LABELS[lid]:8} " + ("ready" if not need else "missing: " + ", ".join(need)))
        print("Options: " + ", ".join(f"{k}={'on' if v else 'off'}" for k, v in state["options"].items()))
        return 0
    if cmd in ("set", "option") and len(argv) == 4:
        name, val = argv[2], argv[3].lower() in ("1", "on", "true", "yes")
        if name not in DEFAULT_OPTIONS:
            print("Options: " + ", ".join(DEFAULT_OPTIONS), file=sys.stderr)
            return 1
        if name == "follow_dark":
            set_follow_dark(val)
        else:
            st = load_state()
            st["options"][name] = val
            save_state(st)
            if st["mode"] != "gnome":
                switch(st["mode"], cli_log)
        return 0
    target = ALIASES.get(cmd)
    if not target:
        print(f"Unknown command '{argv[1]}'. Try: windows, macos, gnome, status, setup", file=sys.stderr)
        return 2
    switch(target, cli_log)
    if target in LOOKS:
        time.sleep(2)
        for p in extension_report(load_state().get("want_extensions", [])):
            cli_log(p, "warn")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
