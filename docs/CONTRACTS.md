# Contracts between HeapOS's parts

## Ownership (only touch your own files)
| Part | Files |
|---|---|
| installer | installer/, apps/installer/, scripts/install.sh, tests/installer* |
| store | apps/store/, modules/store.nix, tests/store* |
| launcher | apps/launcher/, modules/launcher.nix, tests/launcher* |
| theme + settings | apps/theme/, apps/settings/, modules/theme.nix, tests/theme* |
| welcome + updates | apps/welcome/, modules/welcome.nix, modules/updates.nix, modules/server-welcome.nix, scripts/firstboot-server.sh, tests/welcome* |

Everything else (flake.nix, lib/, modules/{base,options,cli,desktop,server,...}.nix,
scripts/{helper,heap}.sh, desktop/) is shared. Do not edit it; report needed changes instead.

## Apps
Python 3 + GTK4 + libadwaita, built with `lib/pyapp.nix` (`(import ../lib/pyapp.nix { inherit pkgs; }) { name, src, ... }`),
entry point `main.py`. Keep logic that needs no display in separate modules with no `gi` import,
so unit tests run anywhere with `python3 -m unittest`. No KDE libraries, ever.

## Commands
- `heap-launcher`  toggles the search overlay (Super+Space)
- `heap-store`     software store (Super+S)
- `heap-settings`  settings, including theme colours (Super+,)
- `heap-welcome [--if-first-run]`  first-boot guide
- `heap-theme apply [--startup]` | `set accent #RRGGBB` | `set mode dark|light` | `set wallpaper PATH|none` | `get`
- `heap-power`, `heap-screenshot`, `heap-clipboard`  (in desktop.nix)
- `heap-helper` (root, via `pkexec heap-helper ...` from GUIs): `install NAME`, `remove NAME`, `update`,
  `rebuild`, `rollback`, `set autoUpdate|autoLogin|nvidia|nonfree true|false`, `set timeZone|keyboard VALUE`,
  `set drivers name,name` (names from apps/settings/drivers.json).
  It takes the lock /run/lock/heap.lock, prints progress lines, exit 0 = applied. NAME is a nixpkgs attribute path.

## Files
- System flake: /etc/heap (root-owned git repo). Active config name: /etc/heap/local/config-name
  (`heap-desktop`, `heap-server`). Always `nixos-rebuild --flake /etc/heap#<that name>`,
  never the hostname.
- /etc/heap/packages.json: JSON array of nixpkgs attribute paths added by the user.
- /etc/heap/local/machine.json keys: user, fullName, hostName, disk, encrypt, timeZone, locale, keyboard,
  autoLogin, autoUpdate, nvidia, nonfree, drivers, accent, sshKeys. local/hardware.nix: `nixos-generate-config --no-filesystems` output.
- Theme: ~/.config/heap/theme.json {accent, mode, wallpaper}; system default /etc/xdg/heap/theme.json.
  heap-theme renders: ~/.config/gtk-3.0/gtk.css, gtk-4.0/gtk.css, ~/.config/heap/dock.css (the
  accent; heap-dock reloads it by itself), ~/.config/heap/hypr-colors.lua
  (`return { accent = "rgba(rrggbbff)", background = "#rrggbb" }`), fuzzel/fuzzel.ini, mako/config.
- First-run marker: ~/.config/heap/welcome-done
- Hyprland is 0.57 with a Lua config (desktop/hyprland.lua).

## Pinned software
nixpkgs branch nixos-26.11 (see flake.lock). Verify option and package names against it, never from memory.

## Hard rules for builders
- Never run anything that partitions, formats, installs or reboots, on any machine.
- Don't commit, push or publish anything.
