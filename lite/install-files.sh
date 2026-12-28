#!/bin/sh
# install-files.sh ROOT: puts HeapOS's own files into a root ("/" for this computer). Used while the image is built
# and again by `heap rebuild`, so it must be safe to run any number of times.
set -eu
src=$(cd "$(dirname "$0")/.." && pwd)
root=${1:?usage: install-files.sh ROOT}
root=${root%/}
share=$root/usr/share/heapos

mkdir -p "$share/apps" "$share/wallpapers" "$root/usr/bin" "$root/usr/share/applications" "$root/usr/libexec/heapos" \
  "$root/usr/share/icons/hicolor/scalable/apps" "$root/etc/xdg/heap"
sh "$src/scripts/get-cursors.sh" "${root:-/}"   # the macOS-style pointers Settings offers
for a in dock launcher settings store theme webapp welcome; do
  rm -rf "${share:?}/apps/$a"
  cp -r "$src/apps/$a" "$share/apps/$a"
done
cp "$src"/assets/wallpapers/* "$share/wallpapers/"
find "$share" -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
echo lite > "$share/edition"

app() { # command folder [environment...]
  name=$1 folder=$2
  shift 2
  { echo '#!/bin/sh'
    for assignment in "$@"; do echo "export $assignment"; done
    echo "exec /usr/bin/python3 /usr/share/heapos/apps/$folder/main.py \"\$@\""
  } > "$root/usr/bin/$name"
  chmod 755 "$root/usr/bin/$name"
}
shell_library=/usr/lib/libgtk4-layer-shell.so.0
app heap-dock dock "HEAP_LAYER_SHELL=$shell_library" "HEAP_WM=labwc" "GSK_RENDERER=cairo"
app heap-launcher-daemon launcher "HEAP_LAYER_SHELL_LIB=$shell_library" "GSK_RENDERER=cairo"
app heap-store store "GSK_RENDERER=cairo"
app heap-theme theme HEAP_WALLPAPER_DIR=/usr/share/heapos/wallpapers
app heap-settings settings HEAP_WALLPAPER_DIR=/usr/share/heapos/wallpapers HEAP_XKB_RULES=/usr/share/X11/xkb/rules/evdev.lst "GSK_RENDERER=cairo"
app heap-welcome welcome "GSK_RENDERER=cairo"
app heap-webapp webapp
install -m755 "$src/scripts/heap-adblock" "$root/usr/bin/heap-adblock"
/bin/sh "$src/scripts/firefox-policies.sh" "$root"

entry() { # id name comment exec icon categories [extra line]
  printf '[Desktop Entry]\nType=Application\nName=%s\nComment=%s\nExec=%s\nIcon=%s\nCategories=%s;\n%s\n' \
    "$2" "$3" "$4" "$5" "$6" "${7:-}" > "$root/usr/share/applications/$1.desktop"
}
entry org.heapos.Store store "Install, remove and update apps" heap-store heap-store "System;PackageManager" StartupWMClass=org.heapos.Store
entry org.heapos.Settings settings "Change how HeapOS looks and works" heap-settings org.heapos.Settings Settings StartupWMClass=org.heapos.Settings
entry org.heapos.Welcome welcome "Set up HeapOS and learn your way around" heap-welcome heap-welcome System StartupWMClass=org.heapos.Welcome

icons=$root/usr/share/icons/hicolor/scalable/apps
cp "$src/apps/settings/icon.svg" "$icons/org.heapos.Settings.svg"
cp "$src/apps/store/data/heap-store.svg" "$icons/heap-store.svg"
cp "$src/apps/welcome/icon.svg" "$icons/heap-welcome.svg"

# the installer: the engine every edition shares, with Lite's own steps after it
{ sed '/^main "\$@"$/d' "$src/scripts/install.sh"; cat "$src/lite/installer/install-system.sh"; echo 'main "$@"'; } \
  > "$root/usr/libexec/heapos/heap-install.sh"
install -m755 "$src/lite/installer/heap-install" "$root/usr/bin/heap-install"
mkdir -p "$root/etc/heap"
cp "$src/lite/packages.txt" "$root/etc/heap/packages-base"
cp "$src/lite/packages-extra.txt" "$root/etc/heap/packages-extra"
cp "$src/lite/packages-install.txt" "$root/etc/heap/packages-install"
entry org.heapos.Installer "install heapos" "Put HeapOS Lite on this computer" "foot -e heap-install" drive-harddisk "System"

# settings, commands and services of the Lite edition
cp -r "$src/lite/files/." "$root/"
install -m755 "$src/lite/scripts/helper.sh" "$root/usr/bin/heap-helper"
install -m755 "$src/lite/scripts/heap.sh" "$root/usr/bin/heap"
install -Dm644 "$src/desktop/mako.conf" "$root/etc/xdg/mako/config"
[ -f "$root/etc/heap-keyboard" ] || echo us > "$root/etc/heap-keyboard"
mkdir -p "$root/etc/heap/local" "$root/etc/heap/packs"
cp "$src"/packs/*.json "$root/etc/heap/packs/"
[ -f "$root/etc/heap/packages.json" ] || echo '[]' > "$root/etc/heap/packages.json"
printf 'NAME="HeapOS Lite"\nPRETTY_NAME="HeapOS Lite (Alpine)"\nID=alpine\nID_LIKE=alpine\nHOME_URL="https://os.soft-hoarders.com"\n' > "$root/etc/os-release"
