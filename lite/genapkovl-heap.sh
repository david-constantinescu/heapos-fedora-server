#!/bin/sh -e
# Makes the apkovl (the files laid over the live system's /etc on every boot): HeapOS Lite's settings.
# build.sh puts HeapOS's own files in /home/build/overlay (what install-files.sh writes for a root).
HOSTNAME="$1"
[ -n "$HOSTNAME" ] || { echo "usage: $0 hostname" >&2; exit 1; }
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
rc_add() { mkdir -p "$tmp/etc/runlevels/$2"; ln -sf "/etc/init.d/$1" "$tmp/etc/runlevels/$2/$1"; }

cp -a /home/build/overlay/. "$tmp/"
mkdir -p "$tmp/etc/apk"
echo "$HOSTNAME" > "$tmp/etc/hostname"
touch "$tmp/etc/heap-live" "$tmp/etc/heap-lite"
printf '/media/cdrom/apks\nhttps://dl-cdn.alpinelinux.org/alpine/v3.22/main\nhttps://dl-cdn.alpinelinux.org/alpine/v3.22/community\n' > "$tmp/etc/apk/repositories"
printf 'auto lo\niface lo inet loopback\n' > "$tmp/etc/network/interfaces" 2>/dev/null || { mkdir -p "$tmp/etc/network"; printf 'auto lo\niface lo inet loopback\n' > "$tmp/etc/network/interfaces"; }

mkdir -p "$tmp/etc/heap"
grep -v '^#' /home/build/packages-extra.txt > "$tmp/etc/heap/live-extras"

# the live user logs in on the first console by itself
sed 's|^tty1::.*|tty1::respawn:/sbin/agetty --autologin heap --noclear tty1 linux|' /etc/inittab > "$tmp/etc/inittab"

# the packages (the live system installs what "world" lists from the apks on the medium before it starts)
grep -v '^#' /home/build/packages.txt > "$tmp/etc/apk/world"
for s in devfs dmesg modloop udev udev-trigger udev-settle; do rc_add "$s" sysinit; done
# hwclock, not swclock: swclock sets the date from a file's age and overrode the computer's clock
for s in modules sysctl hostname bootmisc hwclock syslog; do rc_add "$s" boot; done
for s in dbus elogind seatd polkit networkmanager chronyd crond keyd heap-zram local heap-update; do rc_add "$s" default; done
for s in mount-ro killprocs savecache; do rc_add "$s" shutdown; done

tar -c -C "$tmp" . | gzip -9n > "$HOSTNAME.apkovl.tar.gz"
