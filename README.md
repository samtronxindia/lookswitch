# LookSwitch

One click to make Fedora's GNOME desktop look and behave like **Windows**, like **macOS**, or go back to **your own GNOME** exactly as it was.

![The LookSwitch window, with cards for Windows, macOS and GNOME and a list of options](docs/window.png)

## What you need

* Fedora Workstation with the GNOME desktop. `setup.sh` uses `dnf`, so other distributions are not supported.
* An internet connection during setup, to download the themes and extensions.

Installing and running setup has been done on one real computer (Fedora with GNOME 51 on Wayland). The switching itself was tested with simulated themes and extensions, not on many computers, so expect small rough edges and please open an issue if you find one.

## Install

```bash
git clone https://github.com/samtronxindia/lookswitch.git
cd lookswitch
bash install.sh          # puts "LookSwitch" in your app grid (no sudo)
lookswitch setup         # downloads themes + extensions (asks for sudo once, for build tools)
```

No git? Press **Code > Download ZIP** at the top of this page, unzip it and run the last two commands inside the folder.

If the terminal says `lookswitch: command not found`, open LookSwitch from the app grid and press **Install…** there instead.

During setup GNOME asks **"Download and install …?"** once for each extension. Click **Install**. Then open LookSwitch and click a look.

You can also right-click the LookSwitch icon in the dash or app grid and pick **Switch to Windows look**, **Switch to macOS look** or **Back to my GNOME**. Or use the terminal:

```bash
lookswitch windows | macos | gnome | status
lookswitch set centered_taskbar off     # options: see below
```

## What each look changes

| | Windows | macOS |
|---|---|---|
| Panel | One bottom taskbar (Dash to Panel), centered like Windows 11 or left-aligned like 10 | Top menu bar with an "Apple-style" menu at the top left (Logo Menu), clock on the right |
| Launcher | Start menu on the Super key (ArcMenu, "Eleven" layout) | Dock at the bottom (Dash to Dock), app grid button on the left |
| Window buttons | minimize, maximize, close on the right | close, minimize, maximize on the left (traffic lights) |
| Themes | Fluent GTK, shell, icons, cursors | WhiteSur GTK, shell, icons, cursors, wallpaper, Blur my Shell |
| Desktop | Desktop icons (Desktop Icons NG) | – |
| Shortcuts | Super+D desktop · Super+E Files · Alt+Tab per window · Super+Shift+S screenshot · Ctrl+Shift+Esc System Monitor | Super+Q quit · Super+Space search · Ctrl+Space input source · Super+Shift+3 / 4 / 5 screenshots |
| Behaviour | Starts on the desktop, no hot corner, edge snapping | Starts on the desktop, new windows centered, no hot corner |

GNOME apps restyle when you reopen them. GTK3 apps, the panel and cursors change right away.

## How undo works (and why it's safe)

* The first time you leave stock GNOME, LookSwitch saves the current value of **every setting it is going to touch** (`~/.local/share/lookswitch/baseline.json`).
* Every switch starts from that snapshot and puts the chosen look on top. So going Windows → macOS leaves nothing from Windows behind, and **GNOME** brings back exactly what you had, including your enabled extensions, shortcuts and custom keybindings.
* Settings you change while you're on the GNOME look are picked up the next time you switch.
* Nothing is deleted. If you already had files in `~/.config/gtk-4.0`, they're **moved** to `~/.local/share/lookswitch/gtk4-backup` and moved back when you return to GNOME. LookSwitch only removes the symlinks it created there itself.

## Options (in the app, or `lookswitch set <name> on|off`)

| name | what it does |
|---|---|
| `centered_taskbar` | Windows 11 layout (on) or Windows 10 layout (off) |
| `shell_theme` | Themes the top bar, panel and overview. Turn this off if the panel looks wrong on a very new GNOME release |
| `libadwaita` | Themes GTK4 apps (Settings, Files, Text Editor…) through `~/.config/gtk-4.0` |
| `wallpaper` | Changes the wallpaper. To use your own, put `windows-light.jpg`, `windows-dark.jpg`, `macos-light.jpg` or `macos-dark.jpg` in `~/.local/share/lookswitch/wallpapers/` |
| `shortcuts` | Windows or macOS keyboard shortcuts |
| `follow_dark` | Off by default. When on, it adds a small helper to autostart that re-applies the look when you switch between dark and light mode. Turning it off removes the helper |

## Customizing

Everything a look does is in the `LOOKS` section near the top of `lookswitch.py` (`~/.local/bin/lookswitch` once installed). Each line is a schema, a key and a value. Edit it while you're on the GNOME look, so the snapshot includes any new setting you add.

## Troubleshooting

* **"…is installed but GNOME has not loaded it yet"**: log out and back in once. This happens after installing extensions with dnf instead of setup.
* **An extension "is not compatible with this GNOME version yet"**: new Fedora releases sometimes come out before an extension catches up. That piece is skipped and the rest of the look still works. Run `lookswitch setup --extensions-only` again later.
* **The panel looks odd**: the WhiteSur and Fluent shell themes are tuned up to GNOME 48. Turn off *Theme the panel and overview*.
* **Flatpak apps don't match**: run setup again and answer *y* to the Flatpak question. To undo that, run `flatpak override --user --reset`.
* **A second theme app appeared ("GNOME-GTK-Theme-Setting")**: the WhiteSur installer adds its own GTK4 theme switcher. It writes to the same `~/.config/gtk-4.0` folder, so use LookSwitch or that app, not both.
* **Mac-style Cmd+C / Cmd+V**: this needs a key remapper. Toshy (github.com/RedBearAK/toshy) does it on Wayland GNOME. LookSwitch doesn't touch your keyboard layout.

## Update

```bash
cd lookswitch && git pull && bash install.sh
```

## Uninstall

```bash
bash uninstall.sh    # restores your GNOME first, then asks before removing anything
```

The themes and extensions stay. Remove extensions in the Extensions app, and themes from `~/.themes` and `~/.local/share/icons`.

## Credits

Themes by vinceliuice (WhiteSur, Fluent). Extensions by their authors on extensions.gnome.org: Dash to Panel, ArcMenu, Dash to Dock, Logo Menu, Just Perfection, Blur my Shell, Desktop Icons NG, AppIndicator, User Themes.

This is an independent project. It is not connected to Microsoft, Apple, GNOME or Fedora.

## License

MIT, see [LICENSE](LICENSE). The themes and extensions that setup downloads have their own licenses.
