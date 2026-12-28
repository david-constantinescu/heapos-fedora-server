#!/bin/sh
# firefox-policies.sh ROOT (Fedora and Lite; NixOS does this in modules/web.nix): puts uBlock Origin (ads, including
# YouTube's) and SponsorBlock into every Firefox. The add-ons are downloaded once into the image, so the first start
# needs no network; if that fails here, Firefox fetches them itself.
set -eu
root=${1:-}
dir=$root/usr/share/heapos/extensions
mkdir -p "$dir" "$root/etc/firefox/policies"
get() { # file address sha256 slug -> the address Firefox should install from
  if [ ! -s "$dir/$1" ]; then
    curl -fsSL --max-time 120 -o "$dir/$1.new" "$2" && echo "$3  $dir/$1.new" | sha256sum -c - >/dev/null 2>&1 &&
      mv "$dir/$1.new" "$dir/$1"
  fi
  if [ -s "$dir/$1" ]; then echo "file:///usr/share/heapos/extensions/$1"
  else echo "https://addons.mozilla.org/firefox/downloads/latest/$4/latest.xpi"; fi
}
ublock=$(get ublock-origin.xpi https://addons.mozilla.org/firefox/downloads/file/5316374/ublock_origin-1.77.4.xpi \
  5ffd52b863d5a02a639423e90252f7a7f8866c5599e360970f4d1f69dfc4b74a ublock-origin)
sponsor=$(get sponsorblock.xpi https://addons.mozilla.org/firefox/downloads/file/4897574/sponsorblock-6.1.7.xpi \
  0d50e1632c6f15ee15a543e670e1c572974605a5c02622916e08e026803df83f sponsorblock)
policy() { # uBlock-address SponsorBlock-address
  cat <<EOF
{"policies": {
  "NoDefaultBookmarks": true,
  "SearchEngines": {"Default": "DuckDuckGo"},
  "ExtensionSettings": {
    "uBlock0@raymondhill.net": {"installation_mode": "normal_installed", "install_url": "$1"},
    "sponsorBlocker@ajay.app": {"installation_mode": "normal_installed", "install_url": "$2"}
  },
  "Preferences": {"media.ffmpeg.vaapi.enabled": {"Value": true, "Status": "default"},
    "browser.startup.page": {"Value": 3, "Status": "default"}}
}}
EOF
}
policy "$ublock" "$sponsor" > "$root/etc/firefox/policies/policies.json"
# the bookmarks bar shows only once there is something on it (scripts/firefox-autoconfig.js). Fedora's Firefox is
# already there, found by its application.ini; Lite's is installed later, into usr/lib/firefox.
here=$(cd "$(dirname "$0")" && pwd)
for app in "$root/usr/lib/firefox" "$root"/usr/lib*/firefox*; do
  if [ "$app" != "$root/usr/lib/firefox" ] && [ ! -e "$app/application.ini" ]; then continue; fi
  mkdir -p "$app/defaults/pref"
  cp "$here/firefox-autoconfig.js" "$app/heapos.cfg"
  printf '%s\n' '// HeapOS' 'pref("general.config.filename", "heapos.cfg");' \
    'pref("general.config.obscure_value", 0);' 'pref("general.config.sandbox_enabled", false);' \
    > "$app/defaults/pref/heapos-autoconfig.js"
done

# a Flatpak Firefox cannot see the files above: it has its own place for these rules
flatpak=$root/var/lib/flatpak/extension/org.mozilla.firefox.systemconfig/$(uname -m)/stable/policies
mkdir -p "$flatpak"
policy https://addons.mozilla.org/firefox/downloads/latest/ublock-origin/latest.xpi \
  https://addons.mozilla.org/firefox/downloads/latest/sponsorblock/latest.xpi > "$flatpak/policies.json"
