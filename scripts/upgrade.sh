#!/usr/bin/env bash
# heap-upgrade: turn the Linux on this computer into HeapOS, in place, keeping your files, users and disks.
#
#   Fedora Workstation (or another Fedora desktop)  ->  HeapOS Desktop (Fedora)
#   Fedora Server                                   ->  HeapOS Server (Fedora)
#   NixOS desktop                                   ->  HeapOS Desktop (NixOS)
#   NixOS server                                    ->  HeapOS Server (NixOS)
#
#   curl -fsSL https://raw.githubusercontent.com/david-constantinescu/heap/main/scripts/upgrade.sh | sudo bash
#   sudo ./scripts/upgrade.sh [--edition desktop|server] [--dry-run] [--yes] [--source FOLDER] [more options, see below]
#
# It works out the distribution and edition (override the edition with --edition), fetches the matching HeapOS
# files from GitHub (or uses --source FOLDER, or the folder this script is in), and runs the right upgrade:
#   Fedora: fedora/scripts/upgrade-fedora.sh    options: --dry-run --yes --fleet-hub URL --fleet-token TOKEN
#   NixOS:  scripts/upgrade-nixos.sh            options: --dry-run --yes --now --user NAME
# Use --dry-run first: it only checks what would happen.
set -Eeuo pipefail
trap 'rc=$?; echo "ERROR upgrade.sh stopped at line $LINENO (exit code $rc): $BASH_COMMAND" >&2' ERR
say() { echo ">> $*"; }

owner=${HEAP_UPGRADE_OWNER:-david-constantinescu}
source_dir="" edition=""
args=()
while [ $# -gt 0 ]; do
  case "$1" in
    --source) source_dir=${2:?--source needs a folder}; shift 2 ;;
    --edition) edition=${2:-}; args+=("$1" "$2"); shift 2 ;;
    -h | --help) sed -n '2,/^set -euo/p' "$0" | sed -e '$d' -e 's/^# \{0,1\}//'; exit 0 ;;
    *) args+=("$1"); shift ;;
  esac
done

die() { echo "ERROR $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "Run this as root: curl ... | sudo bash   (or sudo $0)"
. /etc/os-release
say "This computer: ${PRETTY_NAME:-unknown}, $(uname -m)"
case "${ID:-}" in
  fedora) family=fedora ;;
  nixos) family=nix ;;
  *) die "HeapOS can be put on Fedora and NixOS. This is ${PRETTY_NAME:-an unknown system}." ;;
esac
if [ -z "$edition" ]; then
  if [ "$(systemctl get-default 2>/dev/null)" = graphical.target ]; then edition=desktop; else edition=server; fi
  args+=(--edition "$edition")
fi
case "$edition" in desktop | server) ;; *) die "--edition is desktop or server." ;; esac
say "Edition: $edition"

if [ -z "$source_dir" ]; then
  here=$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." 2>/dev/null && pwd || true)
  if [ -n "$here" ] && { [ -f "$here/flake.nix" ] || [ -d "$here/fedora" ]; } && [ "${BASH_SOURCE[0]:-}" != "" ] && [ -f "$here/scripts/upgrade.sh" ]; then
    source_dir=$here
  fi
fi
if [ -z "$source_dir" ]; then
  repo=heapos-$family-$edition
  work=$(mktemp -d /tmp/heap-upgrade-src.XXXXXX)
  trap 'rm -rf "$work"' EXIT
  echo ">> Fetching HeapOS ($repo) from github.com/$owner"
  curl -fsSL "https://github.com/$owner/$repo/archive/refs/heads/main.tar.gz" | tar -xz -C "$work" --strip-components=1 \
    || die "Could not download $repo. Is this computer online?"
  source_dir=$work
  say "Downloaded"
fi

if [ "$family" = fedora ]; then
  script=$source_dir/fedora/scripts/upgrade-fedora.sh
else
  script=$source_dir/scripts/upgrade-nixos.sh
fi
[ -f "$script" ] || die "These HeapOS files do not contain the upgrade for $family. ($script)"
# when this script itself came through a pipe, questions are answered on the keyboard
if [ ! -t 0 ] && [ -r /dev/tty ] && : < /dev/tty 2>/dev/null; then exec_in=/dev/tty; else exec_in=/dev/stdin; fi
say "Starting ${script##*/} ${args[*]}"
if bash "$script" "${args[@]}" < "$exec_in"; then rc=0; else rc=$?; fi
[ "$rc" = 0 ] || echo "ERROR the upgrade ended with exit code $rc (see the lines above)." >&2
exit "$rc"
