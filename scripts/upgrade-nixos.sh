#!/usr/bin/env bash
# Turns an ordinary NixOS into HeapOS, in place: desktop to HeapOS Desktop, server to HeapOS Server.
# Nothing is erased. The computer keeps its disks, boot loader, users, host name and its old
# configuration; HeapOS goes on top. Run it from the HeapOS files (flake.nix next to scripts/), or
# through scripts/upgrade.sh, which fetches them.
#
#   sudo ./scripts/upgrade-nixos.sh [--edition desktop|server] [--user NAME] [--now] [--dry-run] [--yes]
#
#   --edition   which HeapOS to become (default: desktop if this computer starts a graphical session)
#   --user      the main user (default: the user who ran sudo)
#   --now       switch to HeapOS straight away instead of at the next start (a desktop session is cut off)
#   --dry-run   check that the new system can be built and stop there; nothing on this computer changes
#   --yes       do not ask
#
# To go back: pick the previous entry in the boot menu, or run   nixos-rebuild switch --rollback
set -Eeuo pipefail
trap 'rc=$?; echo "ERROR upgrade-nixos.sh stopped at line $LINENO (exit code $rc): $BASH_COMMAND" >&2' ERR

here=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
dir=/etc/heap
state=/var/lib/heap-upgrade
edition="" user="" now=0 dry=0 yes=0

die() { echo "ERROR $*" >&2; exit 1; }
say() { echo ">> $*"; }
usage() { sed -n '2,/^set -euo/p' "$0" | sed -e '$d' -e 's/^# \{0,1\}//' >&2; exit 2; }

while [ $# -gt 0 ]; do
  case "$1" in
    --edition) edition=${2:-}; shift 2 ;;
    --user) user=${2:-}; shift 2 ;;
    --now) now=1; shift ;;
    --dry-run) dry=1; shift ;;
    --yes | -y) yes=1; shift ;;
    -h | --help) usage ;;
    *) usage ;;
  esac
done

nix_() { nix --extra-experimental-features 'nix-command flakes' "$@"; }

# ---- is this the right kind of computer? ------------------------------------------------------
say "Checking this computer"
[ "$(id -u)" = 0 ] || die "Run this as root: sudo $0"
[ -e /etc/NIXOS ] || die "This is not NixOS. (On Fedora, use scripts/upgrade.sh: it picks the right way.)"
[ "$(uname -m)" = x86_64 ] || die "HeapOS is only built for 64-bit PCs (x86_64)."
[ -f "$here/flake.nix" ] || die "The HeapOS files are missing: flake.nix is not in $here."
command -v nix >/dev/null || die "nix is not installed."
command -v git >/dev/null || die "git is needed. Add it to your configuration (environment.systemPackages = [ pkgs.git ]) and try again."
command -v jq >/dev/null || die "jq is needed. Run: nix shell nixpkgs#jq -c $0 $*"
# (HeapOS's own link there is not someone else's flake: the check below answers for it)
if [ -f /etc/nixos/flake.nix ] && [ "$(readlink -f /etc/nixos/flake.nix)" != "$dir/flake.nix" ]; then
  die "This system is already built from a flake (/etc/nixos/flake.nix), so it is yours to extend. Add HeapOS as an input and its modules to your system instead:
   inputs.heapos.url = \"github:david-constantinescu/heapos-nix-desktop\";   # or heapos-nix-server
   modules = [ heapos.nixosModules.base heapos.nixosModules.server heapos.nixosModules.desktop ... ];"
fi
[ -f /etc/nixos/configuration.nix ] || die "/etc/nixos/configuration.nix is missing, so there is nothing to build on."
if [ -f "$dir/flake.nix" ] && [ -f "$dir/local/config-name" ]; then
  die "This computer already runs HeapOS ($dir). To update it use: heap upgrade"
fi
if grep -Eqs '^[^#]*networking\.wireless\.(enable|networks|iwd)' /etc/nixos/*.nix && [ "${HEAP_UPGRADE_FORCE:-}" != 1 ]; then
  die "Your configuration manages Wi-Fi itself (networking.wireless), which HeapOS replaces with NetworkManager. Move your networks to NetworkManager first, or run again with HEAP_UPGRADE_FORCE=1 to go on anyway."
fi
avail_kb=$(df --output=avail -k /nix/store | tail -1)
[ "$avail_kb" -gt 15000000 ] || die "Less than 15 GB are free for /nix/store."
timeout 8 curl -fsI https://cache.nixos.org >/dev/null 2>&1 || die "There is no internet connection."

# ---- which edition, which user ----------------------------------------------------------------
if [ -z "$edition" ]; then
  if [ "$(systemctl get-default 2>/dev/null)" = graphical.target ]; then edition=desktop; else edition=server; fi
fi
case "$edition" in desktop | server) ;; *) die "--edition is desktop or server." ;; esac
name=heap-$edition-upgrade
[ -f "$here/modules/desktop.nix" ] || [ "$edition" = server ] || die "These HeapOS files have no desktop edition. Use the heapos-nix-desktop files."
[ -f "$here/modules/fleet.nix" ] || [ "$edition" = desktop ] || die "These HeapOS files have no server edition. Use the heapos-nix-server files."

if [ -z "$user" ]; then
  user=${SUDO_USER:-}
  [ -n "$user" ] && [ "$user" != root ] || user=$(awk -F: '$3 >= 1000 && $3 < 60000 {print $1; exit}' /etc/passwd)
fi
[ -n "$user" ] && getent passwd "$user" >/dev/null || die "Could not tell who the main user is. Use --user NAME."
full_name=$(getent passwd "$user" | cut -d: -f5 | cut -d, -f1)

timezone=$(timedatectl show -p Timezone --value 2>/dev/null || true)
[ -n "$timezone" ] || timezone=UTC
locale=$( (. /etc/locale.conf 2>/dev/null && echo "${LANG:-}") || true)
[ -n "$locale" ] || locale=$(grep -h 'i18n.defaultLocale' /etc/nixos/*.nix 2>/dev/null | sed -E 's/.*"([^"]+)".*/\1/' | head -1 || true)
[ -n "$locale" ] || locale=en_US.UTF-8
keyboard=$(localectl status 2>/dev/null | awk -F': *' '/X11 Layout/ {print $2}' | cut -d, -f1 || true)
[ -n "$keyboard" ] && [ "$keyboard" != n/a ] || keyboard=us
ssh=false
systemctl is-active --quiet sshd 2>/dev/null && ssh=true
keys=$(grep -hE '^(ssh-(ed25519|rsa)|ecdsa-sha2-nistp(256|384|521)|sk-ssh-ed25519@openssh\.com) ' "$(getent passwd "$user" | cut -d: -f6)/.ssh/authorized_keys" 2>/dev/null | jq -R . | jq -sc . || true)
[ -n "$keys" ] || keys='[]'

cat <<EOF

HeapOS $edition for this NixOS
  main user      $user
  time zone      $timezone
  locale         $locale
  keyboard       $keyboard
  kept as it is  disks, boot loader, host name, your configuration in /etc/nixos
  added          HeapOS ($edition), its updater and, on a desktop, its desktop and apps
  becomes active $([ "$now" = 1 ] && echo "now" || echo "at the next start (the old system stays in the boot menu)")

EOF
if [ "$dry" = 0 ] && [ "$yes" = 0 ]; then
  read -r -p "Go ahead? [y/N] " reply
  [[ "$reply" =~ ^[Yy] ]] || die "Cancelled. Nothing was changed."
fi

# ---- put HeapOS in /etc/heap and check that it builds, before anything on this computer changes ----
created=0
cleanup_failed() {
  if [ "$created" = 1 ]; then rm -rf "$dir"; [ -d "$dir.before-upgrade" ] && mv "$dir.before-upgrade" "$dir"; fi
  return 0
}
trap 'echo "ERROR upgrade-nixos.sh stopped at line $LINENO: $BASH_COMMAND" >&2; cleanup_failed' ERR

target=$dir
if [ "$dry" = 1 ]; then target=$(mktemp -d /tmp/heap-upgrade.XXXXXX); fi
if [ "$dry" = 0 ]; then
  if [ -e "$dir" ]; then mv "$dir" "$dir.before-upgrade"; fi
  created=1
fi
mkdir -p "$target"
rsync -a --exclude .git --exclude local --exclude out "$here/" "$target/"
mkdir -p "$target/local/legacy"
rsync -a --exclude .git --exclude result /etc/nixos/ "$target/local/legacy/"
echo "$name" > "$target/local/config-name"
jq -n --arg user "$user" --arg fullName "$full_name" --arg timeZone "$timezone" --arg locale "$locale" \
  --arg keyboard "$keyboard" --argjson ssh "$ssh" --argjson sshKeys "$keys" \
  '{user: $user, fullName: $fullName, timeZone: $timeZone, locale: $locale, keyboard: $keyboard, ssh: $ssh,
    sshPassword: true, sshKeys: $sshKeys, autoLogin: false, autoUpdate: true}' > "$target/local/machine.json"
[ -f "$target/packages.json" ] || echo '[]' > "$target/packages.json"
git -C "$target" init -q -b main
git -C "$target" config safe.directory "$target"
git -C "$target" add -A
git -C "$target" -c user.name=HeapOS -c user.email=heap@localhost commit -qm "Upgrade to HeapOS"
say "Downloading and pinning versions"
nix_ flake lock "$target"
git -C "$target" add -A
git -C "$target" -c user.name=HeapOS -c user.email=heap@localhost commit -qm "Pin versions"

attr="$target#nixosConfigurations.$name.config.system.build.toplevel"
say "Checking that your configuration and HeapOS fit together"
if ! nix_ eval --raw "$attr.drvPath" >/dev/null; then
  echo "ERROR Your configuration and HeapOS could not be combined (see the message above). Nothing on this computer was changed." >&2
  cleanup_failed
  exit 1
fi
if [ "$dry" = 1 ]; then
  say "Dry run: the new system evaluates. Building it would download and compile what is missing."
  rm -rf "$target"
  exit 0
fi
say "Building HeapOS (this downloads a few GB)"
nix_ build --no-link "$attr"

# ---- switch ---------------------------------------------------------------------------------------
mkdir -p "$state"
{ echo "date=$(date -Is)"; echo "edition=$edition"; echo "previous=$(readlink -f /run/current-system)"; } > "$state/upgrade.env"
trap - ERR
if [ "$now" = 1 ]; then
  nixos-rebuild switch --flake "$dir#$name"
else
  nixos-rebuild boot --flake "$dir#$name"
fi
chown -R root:root "$dir"

cat <<EOF

Done. This computer is now HeapOS ($edition).
$([ "$now" = 1 ] && echo "It is running now." || echo "Restart to start it.")
Your old configuration is untouched in /etc/nixos. To go back, choose the previous entry in the boot menu
or run: nixos-rebuild switch --rollback
After this: heap upgrade (updates), heap search, the Store$([ "$edition" = server ] && echo ", and heap-setup for the fleet").
EOF
