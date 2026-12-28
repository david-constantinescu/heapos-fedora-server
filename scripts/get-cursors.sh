#!/bin/sh
# get-cursors.sh ROOT: the macOS-style pointer themes (ful1e5/apple_cursor, GPL-3.0) for the editions whose own
# package sources lack them (Fedora, Lite; NixOS has apple-cursor). Safe to run again; without a network the
# system simply keeps the standard pointer and the next update tries again.
root=${1:?usage: get-cursors.sh ROOT}
icons=${root%/}/usr/share/icons
[ -d "$icons/macOS/cursors" ] && [ -d "$icons/macOS-White/cursors" ] && exit 0
work=$(mktemp -d) || exit 0
trap 'rm -rf "$work"' EXIT
url=https://github.com/ful1e5/apple_cursor/releases/download/v2.0.1/macOS.tar.xz
sum=9c6e5e13b068ce51a9e90a9abd6ce232ec7d25d4ceb05aa8ac76efbb99c76762
if curl -fsSL --max-time 120 -o "$work/macOS.tar.xz" "$url" &&
   echo "$sum  $work/macOS.tar.xz" | sha256sum -c - >/dev/null 2>&1 &&
   tar -xJf "$work/macOS.tar.xz" -C "$work" && mkdir -p "$icons" &&
   cp -r "$work"/macOS "$work"/macOS-White "$icons/"; then
  chmod -R a+rX "$icons/macOS" "$icons/macOS-White"
else
  echo "The macOS-style pointers could not be fetched; the next update tries again." >&2
fi
exit 0
