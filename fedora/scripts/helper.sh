#!/bin/bash
# heap-helper (Fedora edition): the only HeapOS program that changes the system. Runs as root
# (sudo or pkexec). Prints progress lines; exit status says whether the change was applied.
# Before an update the system is snapshotted, which is what "rollback" goes back to.
set -euo pipefail
dir=/etc/heap
list="$dir/packages.json"
machine="$dir/local/machine.json"
hold="$dir/local/hold-updates"
keys=${HEAP_KEYS:-/var/lib/heap-update}
snapshots=/var/lib/heap-snapshots
catalog=/usr/share/heapos/apps/settings/drivers.json

die() { echo "$1" >&2; exit "${2:-1}"; }
usage() { die "usage: heap-helper install NAME... | remove NAME... | update | upgrade | security | rebuild | rollback | connect | set KEY VALUE | ssh on|off|password yes|no|keys|add-key KEY|remove-key N|status" 2; }
[ "$(id -u)" = 0 ] || die "heap-helper must run as root"
exec 9>/run/lock/heap.lock
if ! flock -n 9; then echo "Waiting for another HeapOS change to finish..."; flock 9; fi

valid() { [[ "$1" =~ ^[A-Za-z0-9_][A-Za-z0-9_.+-]*$ ]] || die "Not a package name: $1" 2; }

write_json() { # file jq-filter [jq options...]
  local file=$1 filter=$2 new
  shift 2
  new=$(jq "$@" "$filter" "$file")
  printf '%s\n' "$new" > "$file"
}

# new apps and updates get the same short names as the rest
rename_apps() { /usr/libexec/heapos/names || true; }

# the package names are positional arguments to the filter, so the list comes in on standard input
change_list() { # jq-filter names...
  local filter=$1 new
  shift
  new=$(jq "$filter" --args "$@" < "$list")
  printf '%s\n' "$new" > "$list"
}

# ---- remote access (SSH) ----------------------------------------------------

sshd_conf=${HEAP_SSHD_CONF:-/etc/ssh/sshd_config.d/10-heapos.conf}
key_re='^(ssh-(ed25519|rsa|dss)|ecdsa-sha2-nistp(256|384|521)|sk-ssh-ed25519@openssh\.com|sk-ecdsa-sha2-nistp256@openssh\.com) [A-Za-z0-9+/]+=*( [^[:cntrl:]]*)?$'

# the user whose keys these are: the one who was set up first
ssh_user() { jq -r '.user // empty' "$machine" 2>/dev/null; }
ssh_home() { getent passwd "$1" | cut -d: -f6; }
ssh_file() {
  local user home
  user=$(ssh_user); [ -n "$user" ] || die "No user is set up on this computer."
  home=${HEAP_SSH_HOME:-$(ssh_home "$user")}
  [ -n "$home" ] || die "The home folder of $user was not found."
  printf '%s/.ssh/authorized_keys' "$home"
}
ssh_key_count() { local f n=0; f=$(ssh_file); if [ -r "$f" ]; then n=$(grep -cE '^(ssh-|ecdsa-|sk-)' "$f" || true); fi; echo "${n:-0}"; }
ssh_password_allowed() { ! grep -qiE '^PasswordAuthentication[[:space:]]+no' "$sshd_conf" 2>/dev/null; }

ssh_reload() { if systemctl is-active -q sshd; then systemctl reload sshd; fi; }

ssh_set_password() { # yes|no
  mkdir -p "${sshd_conf%/*}"
  printf 'PermitRootLogin no\nPasswordAuthentication %s\n' "$1" > "$sshd_conf"
  ssh_reload
}

ssh_add_key() { # a key, a file, or github:NAME
  local source=$1 text file user home
  case "$source" in
    github:*)
      [[ "${source#github:}" =~ ^[A-Za-z0-9-]{1,39}$ ]] || die "That is not a GitHub user name." 2
      text=$(curl -fsS --max-time 20 "https://github.com/${source#github:}.keys") || die "The keys of ${source#github:} could not be fetched."
      [ -n "$text" ] || die "${source#github:} has no public keys on GitHub." ;;
    ssh-*|ecdsa-*|sk-*) text=$source ;;
    *) [ -r "$source" ] || die "Give a public key, a file of public keys, or github:NAME." 2
       text=$(cat "$source") ;;
  esac
  file=$(ssh_file); user=$(ssh_user); home=${file%/.ssh/authorized_keys}
  install -d -m 700 -o "$user" -g "$user" "${file%/*}" 2>/dev/null || install -d -m 700 "${file%/*}"
  [ -e "$file" ] || { : > "$file"; chmod 600 "$file"; chown "$user:$user" "$file" 2>/dev/null || true; }
  local added=0 line
  while IFS= read -r line; do
    line=${line%$'\r'}
    [ -n "$line" ] && [[ "$line" != \#* ]] || continue
    [[ "$line" =~ $key_re ]] || die "That is not a public key: ${line:0:50}" 2
    grep -qxF "$line" "$file" || { printf '%s\n' "$line" >> "$file"; added=$((added + 1)); }
  done <<<"$text"
  restorecon -R "${file%/*}" 2>/dev/null || true
  echo "Added $added key(s)."
}

ssh_command() {
  local what=${1:-status}
  shift || true
  case "$what" in
    on)
      [ "$(ssh_key_count)" -gt 0 ] || ssh_password_allowed || die "Turn on a key first: with the password off and no key, nobody could log in."
      systemctl enable --now sshd; write_json "$machine" '.ssh = true'
      echo "Remote access is on. Log in with: ssh $(ssh_user)@$(hostname).local" ;;
    off) systemctl disable --now sshd; write_json "$machine" '.ssh = false'; echo "Remote access is off." ;;
    password)
      case "${1:-}" in
        yes|on) ssh_set_password yes; echo "The password now works over SSH." ;;
        no|off)
          [ "$(ssh_key_count)" -gt 0 ] || die "Add a key first (heap ssh add-key ...): with no key and no password nobody could log in." 
          ssh_set_password no; echo "Only keys work over SSH now." ;;
        *) die "usage: heap ssh password yes|no" 2 ;;
      esac ;;
    keys)
      local f; f=$(ssh_file)
      if [ -r "$f" ]; then
        local n=0 line
        while IFS= read -r line; do
          [[ "$line" =~ ^(ssh-|ecdsa-|sk-) ]] || continue
          n=$((n + 1)); printf '%d  %s\n' "$n" "$(ssh-keygen -lf /dev/stdin <<<"$line" 2>/dev/null | cut -d' ' -f1-4)"
        done < "$f"
        [ "$n" -gt 0 ] || echo "No keys."
      else echo "No keys."; fi ;;
    add-key) [ $# -ge 1 ] || die "usage: heap ssh add-key KEY | FILE | github:NAME" 2; ssh_add_key "$1" ;;
    remove-key)
      [[ "${1:-}" =~ ^[0-9]+$ ]] || die "usage: heap ssh remove-key NUMBER (see heap ssh keys)" 2
      local f; f=$(ssh_file)
      [ -r "$f" ] || die "There are no keys."
      if [ "$(ssh_key_count)" -le 1 ] && ! ssh_password_allowed; then die "That is the last key and the password is off: nobody could log in."; fi
      local keep; keep=$(awk -v n="$1" '/^(ssh-|ecdsa-|sk-)/ { c++; if (c == n) next } { print }' "$f")
      printf '%s\n' "$keep" > "$f"; echo "Removed key $1." ;;
    status)
      echo "SSH server:  $(systemctl is-active sshd 2>/dev/null || true) ($(systemctl is-enabled sshd 2>/dev/null || echo disabled))"
      echo "Password login: $(ssh_password_allowed && echo yes || echo no)"
      echo "Keys: $(ssh_key_count)"
      echo "Log in with: ssh $(ssh_user)@$(hostname).local" ;;
    *) usage ;;
  esac
}

root_device() { findmnt -n -o SOURCE / | sed 's/\[.*//'; }

made=""
snapshot() {
  findmnt -n -t btrfs / >/dev/null || return 0
  mkdir -p "$snapshots"
  local name
  name="$snapshots/$(date +%Y%m%d-%H%M%S)"
  btrfs -q subvolume snapshot / "$name" || return 0
  made=$name
}

# keep the last three
prune() {
  find "$snapshots" -mindepth 1 -maxdepth 1 2>/dev/null | sort -r | tail -n +4 | while read -r old; do
    btrfs -q subvolume delete "$old" || true
  done
}

# what an update can change: the packages and HeapOS's own files
system_state() {
  rpm -qa --qf '%{NEVRA}\n' | sort | cksum
  git -C "$keys/src" rev-parse HEAD 2>/dev/null || true
}

# Updates are looked for every hour. A snapshot after which nothing changed is thrown away, so that
# it never pushes out the one from before the last real update.
keep_snapshot_if_changed() { # state from before
  if [ -n "$made" ] && [ "$(system_state)" = "$1" ]; then btrfs -q subvolume delete "$made" || true; fi
  made=""
  prune
}

fetch_code() {
  local repo=${HEAP_REPO:-}
  [ -n "$repo" ] || { [ -f "$keys/repo" ] && repo=$(<"$keys/repo"); } || true
  if [ -z "$repo" ] || [ ! -f "$keys/id_ed25519" ]; then
    echo "HeapOS's own updates are not set up on this computer (run: heap connect). Updating packages only."
    return 1
  fi
  export GIT_SSH_COMMAND="ssh -i $keys/id_ed25519 -o IdentitiesOnly=yes -o UserKnownHostsFile=$keys/known_hosts -o StrictHostKeyChecking=yes -o BatchMode=yes -o ConnectTimeout=15"
  if [ -d "$keys/src/.git" ]; then
    git -C "$keys/src" fetch -q --no-tags "$repo" main && git -C "$keys/src" reset -q --hard FETCH_HEAD
  else
    git clone -q --branch main "$repo" "$keys/src"
  fi || { echo "Could not read the HeapOS repository (is this computer's key added to it? heap connect shows it). Updating packages only."; return 1; }
}

connect() {
  local url=${1:-}
  [ -n "$url" ] || { [ -f "$keys/repo" ] && url=$(<"$keys/repo"); } || true
  [[ "$url" =~ ^git@github\.com:[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die "Usage: heap connect git@github.com:OWNER/NAME.git" 2
  mkdir -p "$keys"
  chmod 755 "$keys"
  echo "$url" > "$keys/repo"
  [ -f "$keys/id_ed25519" ] || ssh-keygen -q -t ed25519 -N "" -C "heap@$(uname -n)" -f "$keys/id_ed25519"
  echo "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl" > "$keys/known_hosts"
  echo "Add this key to that repository on GitHub (Settings > Deploy keys, without write access):"
  echo
  cat "$keys/id_ed25519.pub"
}

apply_files() {
  [ -f "$keys/src/fedora/install-files.sh" ] || return 0
  /bin/bash "$keys/src/fedora/install-files.sh" /
  systemctl daemon-reload
}

rollback() {
  local latest device top kver undone
  latest=$(find "$snapshots" -mindepth 1 -maxdepth 1 2>/dev/null | sort | tail -1)
  [ -n "$latest" ] || die "There is no earlier state to go back to."
  device=$(root_device)
  top=$(mktemp -d)
  mount -o subvolid=5 "$device" "$top"
  undone="$top/root.undone-$(date +%Y%m%d-%H%M%S)"
  mv "$top/root" "$undone"
  btrfs -q subvolume snapshot "$undone$latest" "$top/root" || { mv "$undone" "$top/root"; die "Could not go back. Nothing was changed."; }
  umount "$top" && rmdir "$top"
  # start-up entries must match the kernels that the restored system has
  mount -o "subvol=root" "$device" /mnt
  mount --bind /boot /mnt/boot
  mount --bind /boot/efi /mnt/boot/efi
  mount --rbind /dev /mnt/dev && mount --make-rslave /mnt/dev
  mount --rbind /sys /mnt/sys && mount --make-rslave /mnt/sys
  mount -t proc proc /mnt/proc
  rm -rf /mnt/boot/loader/entries/*
  for kver in /mnt/usr/lib/modules/*; do
    kver=${kver##*/}
    [ -f "/mnt/usr/lib/modules/$kver/vmlinuz" ] && chroot /mnt kernel-install add "$kver" "/usr/lib/modules/$kver/vmlinuz"
  done
  echo "Rolled back. Automatic updates are paused until you update by hand." > /mnt/etc/heap/local/hold-updates
  umount -R /mnt
  echo "Rolled back to ${latest##*/}. Restart the computer to use it. Your own files were not touched."
}

# A pack is a named list of programs in packs/NAME.json ("heap install ctf-pack"); the ones Fedora does not have are skipped.
is_pack() { [[ "$1" =~ ^[a-z0-9-]+$ ]] && [ -f "$dir/packs/$1.json" ]; }
expand_packs() { # names... -> $expanded, each pack replaced by its dnf names
  expanded=()
  local n p
  for n in "$@"; do
    if is_pack "$n"; then
      while IFS= read -r p; do valid "$p"; expanded+=("$p"); done < <(jq -r '.dnf[]' "$dir/packs/$n.json")
    else
      expanded+=("$n")
    fi
  done
}

action=${1:-}
[ $# -gt 0 ] && shift
case "$action" in
  install)
    [ $# -ge 1 ] || usage
    for pkg in "$@"; do valid "$pkg"; done
    expand_packs "$@"
    dnf -y install --skip-unavailable "${expanded[@]}" || die "Could not install $*"
    change_list '. + $ARGS.positional | unique' "$@"
    rename_apps ;;
  remove)
    [ $# -ge 1 ] || usage
    for pkg in "$@"; do valid "$pkg"; done
    expand_packs "$@"
    dnf -y remove "${expanded[@]}" || die "Could not remove $*"
    change_list '. - $ARGS.positional' "$@"
    rename_apps ;;
  update)
    # Check for updates: the apps. The kernel, the system and the desktop stay as they are (no restart
    # needed); "upgrade" brings those up to date too.
    echo "Checking for updates..."
    before=$(system_state)
    snapshot
    dnf -y upgrade --refresh --exclude='kernel*' --exclude='systemd*' --exclude='glibc*' --exclude='grub2*' \
      --exclude='shim*' --exclude='dracut*' --exclude='selinux-policy*' --exclude='mesa*' \
      --exclude='NetworkManager*' --exclude='greetd*' --exclude='hyprland*' --exclude='akmod*' \
      --exclude='kmod*' || { keep_snapshot_if_changed "$before"; die "Update failed, keeping the current versions."; }
    keep_snapshot_if_changed "$before"
    rm -f "$hold"
    if command -v flatpak >/dev/null; then flatpak update --system -y --noninteractive || true; fi
    if dnf -q check-upgrade >/dev/null 2>&1; then echo "Apps are up to date."
    else echo "Apps are up to date. System updates are waiting: choose Upgrade."; fi
    rename_apps ;;
  upgrade)
    echo "Checking for updates..."
    before=$(system_state)
    snapshot
    fetch_code && apply_files
    dnf -y upgrade --refresh || { keep_snapshot_if_changed "$before"; die "Update failed, keeping the current versions."; }
    keep_snapshot_if_changed "$before"
    rm -f "$hold"
    if command -v flatpak >/dev/null; then flatpak update --system -y --noninteractive || true; fi
    if command -v fwupdmgr >/dev/null; then
      fwupdmgr refresh --force >/dev/null 2>&1 || true
      fwupdmgr update -y --no-reboot-check --no-metadata-check || true
    fi
    rename_apps ;;
  security)
    # what the hourly background update does: only security fixes, never asks, never touches the desktop
    before=$(system_state)
    snapshot
    dnf -y upgrade --refresh --security || { keep_snapshot_if_changed "$before"; die "Update failed, keeping the current versions."; }
    keep_snapshot_if_changed "$before"
    if command -v flatpak >/dev/null; then flatpak update --system -y --noninteractive || true; fi ;;
  rebuild) apply_files; rename_apps ;;
  rollback) rollback ;;
  connect) connect "${1:-}" ;;
  ssh) ssh_command "$@" ;;
  set)
    [ $# -eq 2 ] || usage
    key=$1 value=$2
    [ -f "$machine" ] || { mkdir -p "${machine%/*}"; echo '{}' > "$machine"; }
    case "$key" in
      ssh)
        [[ "$value" =~ ^(true|false)$ ]] || die "ssh must be true or false." 2
        if [ "$value" = true ]; then ssh_command on; else ssh_command off; fi
        exit 0 ;;
      autoUpdate|autoLogin|nvidia|nonfree)
        [[ "$value" =~ ^(true|false)$ ]] || die "$key must be true or false." 2
        json=$value ;;
      timeZone|keyboard)
        [[ "$value" =~ ^[A-Za-z0-9_+,/-]+$ ]] || die "That is not a valid $key." 2
        json=$(jq -n --arg v "$value" '$v') ;;
      drivers)
        [[ "$value" =~ ^([a-z0-9-]+(,[a-z0-9-]+)*)?$ ]] || die "drivers must be a list of names separated by commas." 2
        json=$(jq -cn --arg v "$value" '$v | split(",")') ;;
      *) die "Unknown setting: $key" 2 ;;
    esac
    case "$key" in
      autoUpdate)
        if [ "$value" = true ]; then systemctl enable --now heap-update.timer; else systemctl disable --now heap-update.timer; fi ;;
      autoLogin)
        sed -i '/^\[initial_session\]/,$d' /etc/greetd/config.toml
        if [ "$value" = true ]; then
          printf '[initial_session]\ncommand = "uwsm start -e -D Hyprland hyprland-uwsm.desktop"\nuser = "%s"\n' \
            "$(jq -r .user "$machine")" >> /etc/greetd/config.toml
        fi ;;
      nvidia)
        snapshot; prune
        if [ "$value" = true ]; then dnf -y install akmod-nvidia && akmods --force && dracut --regenerate-all --force
        else dnf -y remove 'akmod-nvidia*' 'kmod-nvidia*' 'xorg-x11-drv-nvidia*'; fi
        rm -f "$dir/want-nvidia" ;;
      nonfree)
        snapshot; prune
        if [ "$value" = true ]; then rm -f "$dir/no-nonfree"; dnf -y install broadcom-wl akmod-wl && akmods --force
        else : > "$dir/no-nonfree"; dnf -y remove broadcom-wl akmod-wl 'kmod-wl*'; fi ;;
      timeZone) timedatectl set-timezone "$value" ;;
      keyboard) echo "$value" > /etc/heap-keyboard; localectl set-x11-keymap "$value" ;;
      drivers)
        wanted=$(jq -r --arg v "$value" '.drivers[] | select(.id as $id | ($v | split(",")) | index($id)) | .fedora // [] | .[]' "$catalog")
        unwanted=$(jq -r --arg v "$value" '.drivers[] | select(.id as $id | ($v | split(",")) | index($id) | not) | .fedora // [] | .[]' "$catalog")
        previous=$(jq -r --argjson c "$(cat "$catalog")" '(.drivers // []) as $had | $c.drivers[] | select(.id as $id | $had | index($id)) | .fedora // [] | .[]' "$machine")
        # shellcheck disable=SC2086
        [ -z "$wanted" ] || dnf -y install $wanted || die "Those drivers could not be installed."
        for pkg in $previous; do
          if grep -qx "$pkg" <<<"$unwanted" && ! grep -qx "$pkg" <<<"$wanted"; then dnf -y remove "$pkg" || true; fi
        done ;;
    esac
    write_json "$machine" '.[$k] = $v' --arg k "$key" --argjson v "$json" ;;
  *) usage ;;
esac
