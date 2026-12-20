#!/bin/bash
# Turns an ordinary Fedora into HeapOS, in place: Fedora Workstation (or any desktop) to HeapOS Desktop,
# Fedora Server to HeapOS Server. Nothing is erased. Users, files, disks, the boot loader, the network
# set-up and SSH stay as they are. Run it from the HeapOS files (fedora/ next to scripts/), or through
# scripts/upgrade.sh, which fetches them.
#
#   sudo ./fedora/scripts/upgrade-fedora.sh [--edition desktop|server] [--dry-run] [--yes]
#        [--fleet-hub URL --fleet-token TOKEN]
#
#   --edition       which HeapOS to become (default: desktop if this computer starts a graphical session)
#   --dry-run       say what would be installed and stop; nothing changes
#   --yes           do not ask
#   --fleet-hub, --fleet-token   (server) join a HeapOS fleet right away
#
# Files this replaces are first copied to /var/lib/heap-upgrade/backup. To go back, remove the HeapOS
# packages and files listed in /var/lib/heap-upgrade/ (see "heap-upgrade-undo.txt").
set -Eeuo pipefail
trap 'rc=$?; echo "ERROR upgrade-fedora.sh stopped at line $LINENO (exit code $rc): $BASH_COMMAND" >&2' ERR

here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
state=/var/lib/heap-upgrade
edition="" dry=0 yes=0 hub="" token=""

die() { echo "ERROR $*" >&2; exit 1; }
say() { echo ">> $*"; }
usage() { sed -n '2,/^set -euo/p' "$0" | sed -e '$d' -e 's/^# \{0,1\}//' >&2; exit 2; }

while [ $# -gt 0 ]; do
  case "$1" in
    --edition) edition=${2:-}; shift 2 ;;
    --dry-run) dry=1; shift ;;
    --yes | -y) yes=1; shift ;;
    --fleet-hub) hub=${2:-}; shift 2 ;;
    --fleet-token) token=${2:-}; shift 2 ;;
    -h | --help) usage ;;
    *) usage ;;
  esac
done

# ---- is this the right kind of computer? ------------------------------------------------------
say "Checking this computer"
[ "$(id -u)" = 0 ] || die "Run this as root: sudo $0"
. /etc/os-release
[ "${ID:-}" = fedora ] || die "This is not Fedora. (On NixOS, use scripts/upgrade.sh: it picks the right way.)"
[ "$(uname -m)" = x86_64 ] || die "HeapOS is only built for 64-bit PCs (x86_64)."
command -v dnf >/dev/null || die "dnf is missing."
[ -d "$here/fedora" ] || die "The HeapOS files are missing: $here/fedora does not exist."
if [ -e /usr/share/heapos/edition ]; then die "This computer already runs HeapOS ($(cat /usr/share/heapos/edition)). To update it use: heap upgrade"; fi
if [ -n "${container:-}" ]; then die "This looks like a container. HeapOS is for whole computers."; fi

if [ -z "$edition" ]; then
  if [ "$(systemctl get-default 2>/dev/null)" = graphical.target ]; then edition=desktop; else edition=server; fi
fi
case "$edition" in
  desktop) packages=$here/fedora/packages.txt; sections="base desktop" ;;
  server) packages=$here/fedora/server/packages.txt; sections="base" ;;
  *) die "--edition is desktop or server." ;;
esac
[ -f "$packages" ] || die "These HeapOS files have no $edition edition. Use the heapos-fedora-$edition files."
[ -z "$hub$token" ] || [ "$edition" = server ] || die "--fleet-hub is for the server edition."
[ -z "$hub" ] || [ -n "$token" ] || die "--fleet-hub needs --fleet-token."

release=$(rpm -E %fedora)
# the server download has only Containerfile.server
build_release=$(cat "$here"/fedora/Containerfile* 2>/dev/null | sed -n 's/^ARG RELEASE=//p' | head -1 || true)
if [ -n "$build_release" ] && [ "$release" != "$build_release" ]; then
  say "NOTE this is Fedora $release; HeapOS is built and tested on Fedora $build_release."
fi
avail_kb=$(df --output=avail -k /usr | tail -1)
need_gb=$([ "$edition" = desktop ] && echo 12 || echo 4)
[ "$avail_kb" -gt $((need_gb * 1000000)) ] || die "Less than $need_gb GB are free on /usr."
say "Fedora $release, $((avail_kb / 1000000)) GB free; checking the internet connection"
timeout 8 curl -fsI https://mirrors.fedoraproject.org >/dev/null 2>&1 || die "There is no internet connection."

section() { sed -n "/^\[$1\]/,/^\[/p" "$packages" | grep -vE '^(\[|#|$)'; }
# parts of the boot set-up that this computer already has its own of
skip='^(dracut-live|dracut-config-generic|grub2-.*|shim-x64|efibootmgr|kernel-devel|systemd-pam|firewalld|systemd-resolved)$'
list=()
for s in $sections; do while IFS= read -r p; do [[ "$p" =~ $skip ]] || list+=("$p"); done < <(section "$s"); done

cat <<EOF

HeapOS $edition for Fedora $release
  installs     ${#list[@]} packages from the HeapOS list (dnf skips what is already there), RPM Fusion,
               and HeapOS's own programs$([ "$edition" = desktop ] && echo ", its desktop, login screen and apps")
  keeps        users, files, disks, boot loader, network set-up, SSH
  replaces     a few settings files, each copied to $state/backup first
  active       after the next restart

EOF
if [ "$dry" = 1 ]; then
  say "Dry run: these packages would be asked for:"
  printf '   %s\n' "${list[@]}" | column -c 100 2>/dev/null || printf '   %s\n' "${list[@]}"
  exit 0
fi
if [ "$yes" = 0 ]; then
  read -r -p "Go ahead? [y/N] " reply
  [[ "$reply" =~ ^[Yy] ]] || die "Cancelled. Nothing was changed."
fi

mkdir -p "$state/backup"
exec 9>/run/lock/heap-upgrade.lock
flock -n 9 || die "Another upgrade is running."
log=$state/upgrade.log
exec > >(tee -a "$log") 2>&1   # everything shown is also kept
say "Logging to $log"
echo "started $(date -Is) edition=$edition release=$release" >> "$log"

# ---- 1. what this will overwrite, kept ---------------------------------------------------------
say "Saving the settings files that HeapOS replaces"
if [ "$edition" = desktop ]; then trees=("$here/fedora/files"); else trees=("$here/fedora/server/files"); fi
for tree in "${trees[@]}"; do
  while IFS= read -r f; do
    rel=${f#"$tree"/}
    if [[ "$rel" == etc/* ]] && [ -e "/$rel" ] && [ ! -e "$state/backup/$rel" ]; then
      mkdir -p "$state/backup/$(dirname "$rel")"
      cp -a "/$rel" "$state/backup/$rel"
    fi
  done < <(find "$tree" -type f)
done
cp -a /etc/os-release "$state/backup/os-release" 2>/dev/null || true
cp -a /etc/default/grub "$state/backup/grub-default" 2>/dev/null || true
systemctl get-default > "$state/backup/default-target"
systemctl list-unit-files --state=enabled --no-legend | awk '{print $1}' > "$state/backup/enabled-units"

# ---- 2. packages ---------------------------------------------------------------------------------
say "Adding the RPM Fusion repositories"
if ! rpm -q rpmfusion-free-release >/dev/null 2>&1; then
  dnf -y install "https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-$release.noarch.rpm" \
                 "https://mirrors.rpmfusion.org/nonfree/fedora/rpmfusion-nonfree-release-$release.noarch.rpm" \
    || die "Could not add RPM Fusion (see $log)."
fi
if [ "$edition" = desktop ]; then
  for repo in "$here"/fedora/repos/*.repo; do
    [ "$(basename "$repo")" = heapos-third-party.repo ] || continue
    install -m644 "$repo" "/etc/yum.repos.d/$(basename "$repo")"
  done
fi
say "Installing packages (this is the long part)"
# tuned-ppd would take the place of power-profiles-daemon, whose command the control center uses
dnf -y install --skip-unavailable --exclude=tuned-ppd "${list[@]}"  \
  || die "Installing the packages failed. Nothing of HeapOS is active yet. See $log."
mkdir -p /usr/share/heapos
if [ "$edition" = desktop ]; then section desktop > /usr/share/heapos/desktop-packages.txt; fi

# ---- 3. programs that Fedora does not package -----------------------------------------------------
if [ "$edition" = desktop ]; then
  if ! command -v regreet >/dev/null 2>&1; then
    say "Installing the login screen (ReGreet)"
    if ! dnf -y install regreet; then
      work=$(mktemp -d /tmp/heap-regreet.XXXXXX)
      dnf -y install git cargo rust gcc make gtk4-devel
      git clone -q --depth 1 --branch 0.5.0 https://github.com/rharish101/ReGreet "$work/regreet"
      (cd "$work/regreet" && cargo build --release --locked -j "$(nproc)")
      install -m755 "$work/regreet/target/release/regreet" /usr/bin/regreet
      rm -rf "$work"
    fi
  fi
  if grep -qi apple /sys/class/dmi/id/sys_vendor 2>/dev/null && ! command -v mbpfan >/dev/null 2>&1; then
    say "Installing fan control for this Mac (mbpfan)"
    work=$(mktemp -d /tmp/heap-mbpfan.XXXXXX)
    dnf -y install git gcc make
    git clone -q --depth 1 --branch v2.4.0 https://github.com/linux-on-mac/mbpfan "$work/mbpfan"
    make -C "$work/mbpfan"
    install -m755 "$work/mbpfan/bin/mbpfan" /usr/sbin/mbpfan
    [ -f /etc/mbpfan.conf ] || install -m644 "$work/mbpfan/mbpfan.conf" /etc/mbpfan.conf
    rm -rf "$work"
  fi
  command -v regreet >/dev/null || die "The login screen could not be installed (see $log). Nothing of HeapOS is active yet."
  if command -v npm >/dev/null 2>&1; then npm install -g opencode-ai || true; fi
  flatpak remote-add --system --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo 2>/dev/null || true
fi

# ---- 4. HeapOS itself --------------------------------------------------------------------------------
say "Installing HeapOS"
if [ "$edition" = desktop ]; then
  /bin/bash "$here/fedora/install-files.sh" /
else
  /bin/bash "$here/fedora/install-server-files.sh" /
fi
command -v restorecon >/dev/null && restorecon -R /usr/share/heapos /usr/bin /usr/libexec/heapos /etc /usr/lib/systemd 2>/dev/null || true
systemd-sysusers 2>/dev/null || true
systemd-tmpfiles --create 2>/dev/null || true
systemctl daemon-reload

enabled=()
enable() { # unit...: only the ones that exist
  local u
  for u in "$@"; do
    if systemctl list-unit-files "$u" --no-legend 2>/dev/null | grep -q .; then
      say "Enabling $u"
      systemctl enable "$u" && enabled+=("$u") || say "NOTE could not enable $u"
    fi
  done
}
# Network, name lookup, the firewall and SSH are left exactly as this computer has them.
if [ "$edition" = desktop ]; then
  for dm in gdm sddm lightdm lxdm; do systemctl disable "$dm" || true; done
  systemctl enable --force greetd && enabled+=(greetd)
  enable bluetooth keyd cups avahi-daemon tailscaled fstrim.timer power-profiles-daemon akmods heap-broadcom-wl heap-wifi-on \
    heap-update.timer heap-flatpaks.timer heap-names.path heap-nvidia.timer ydotool
  grep -qi apple /sys/class/dmi/id/sys_vendor 2>/dev/null && enable mbpfan
  systemctl set-default graphical.target
  systemctl --global enable heap-launcher.service heap-wallpaper.timer || true
else
  enable chronyd avahi-daemon tailscaled fstrim.timer heap-update.timer heap-fleet-apply heap-apps heap-apps-install
fi

if [ -n "$hub" ]; then
  say "Joining the fleet at $hub"
  heap-fleet enroll --hub "$hub" --token "$token" || say "NOTE could not join the fleet now. Run later: heap-fleet enroll --hub $hub --token ..."
fi

# ---- 5. what to undo, and done ----------------------------------------------------------------------
{
  echo "HeapOS upgrade of $(date -Is), edition $edition"
  echo "Settings files replaced are saved in $state/backup (same paths)."
  echo "Units enabled by the upgrade: ${enabled[*]}"
  echo "Previous default target: $(cat "$state/backup/default-target")"
  echo "To undo: systemctl disable the units above, systemctl set-default $(cat "$state/backup/default-target"),"
  echo "  restore $state/backup/os-release to /etc/os-release, and delete /usr/share/heapos."
} > "$state/heap-upgrade-undo.txt"
echo "finished $(date -Is)" >> "$log"

cat <<EOF

Done. This computer is now HeapOS ($edition). Restart to start it.
$([ "$edition" = desktop ] && echo "You will see the HeapOS login screen; sign in with your usual user and password.")
Updates: heap upgrade.   What was changed, and how to undo it: $state/heap-upgrade-undo.txt
EOF
