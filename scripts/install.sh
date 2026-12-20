# heap-install: the one install engine. The graphical installer calls it with every option;
# run by hand (sudo heap-install) it asks for whatever is missing.
# It can erase the chosen drive, install into its free space, or replace one partition. It destroys
# data, so: no default drive, the drive is checked twice, and every download and configuration check
# happens before anything is touched.
# Output: "STEP n/N text" marks progress, "ERROR text" explains a failure in plain words.
set -euo pipefail

source_dir=${HEAP_SOURCE:-/etc/heap}
zoneinfo=${HEAP_ZONEINFO:-/etc/zoneinfo}
iso_label=HEAP_INSTALL          # volume label of the installer image (installer/default.nix)
mnt=/mnt
luks_key=/tmp/heap-luks-key     # path fixed by modules/disk.nix
marker=/run/heap-install.mounted
total=7

usage() {
  cat <<'EOF'
usage: heap-install [options] [heap-desktop|heap-server]

Installs HeapOS: on the whole drive (which is ERASED), in its free space, or in place of one
partition. Anything not given is asked for.

  --config NAME          heap-desktop (or desktop), heap-server (or server)
  --disk PATH            the drive to install on, for example /dev/nvme0n1
  --disk-mode MODE       whole: erase the drive (default); free: use its unused space and keep
                         everything else; partition: erase only the partition given by --partition
  --partition PATH       the partition to replace, for example /dev/nvme0n1p4
  --user NAME            your user name
  --full-name TEXT       your name
  --password-file FILE   first line is the password; the file is deleted after reading
  --hostname NAME        the computer's name
  --timezone ZONE        for example Europe/Bucharest
  --locale LOCALE        for example en_US.UTF-8
  --keyboard LAYOUT      for example us, ro, de
  --encrypt | --no-encrypt
  --luks-file FILE       disk passphrase (with --encrypt); deleted after reading
  --accent '#RRGGBB'
  --nvidia | --no-nvidia
  --extras | --no-extras   everyday apps: video player, PDF viewer, clock, camera... (default: no)
  --nonfree | --no-nonfree   drivers and firmware that are not free software (default: yes)
  --auto-login | --no-auto-login
  --auto-update | --no-auto-update
  --ssh | --no-ssh       remote access over SSH (default: on for a server, and for a desktop that
                         has a key; the keys built into the stick are always offered)
  --ssh-key 'ssh-ed25519 AAAA... name'   one more public key that may log in (repeat for more)
  --ssh-key-file FILE    a file of public keys, one per line (repeat for more)
  --ssh-password-login | --no-ssh-password-login
                         allow the password over SSH (default: only when there is no key)
  --yes                  do not ask anything; fail if something is missing
  --answers SOURCE       take every setting from an answers file instead of asking: a path, an
                         http(s) address, 'auto' (looks on every plugged-in disk) or /dev/sdb1:/file.
                         Options given on the command line win. The file must say
                         install.confirm_erase: true; nothing is asked. See docs/server-install.md
  --answers-sha256 HEX   refuse the answers file unless it has this checksum

  --list-disks           print the drives as JSON and change nothing
  --check                check the options, print the settings and change nothing
EOF
}

say() { printf '%s\n' "$*"; }
err_shown=0
die() { err_shown=1; say "ERROR $*"; exit 1; }
current=""
step() { current=$2; say "STEP $1/$total $2"; }

config="" disk="" username="" full_name="" password_file="" host_name=""
timezone="" locale="" keyboard="" encrypt="" luks_file="" accent=""
nvidia="" auto_login="" auto_update="" nonfree="" extras=""
ssh="" ssh_password="" key_files=() key_lines=()
disk_mode="" target_part="" new_parts=() esp_id="" root_uuid="" luks_uuid=""
yes=0 mode=install password="" passphrase="" work="" installing=0 disk_id=""
answers="" answers_sha="" password_hash="" network_json=null fleet_json=null apps_json='[]' after_install="" hub_password="" fleet_token=""

need() { [ $# -ge 2 ] && [ -n "$2" ] || die "The option $1 needs a value."; }

parse_args() {
  while [ $# -gt 0 ]; do
    case "$1" in
      --config) need "$@"; config=$2; shift ;;
      --disk) need "$@"; disk=$2; shift ;;
      --disk-mode) need "$@"; disk_mode=$2; shift ;;
      --partition) need "$@"; target_part=$2; shift ;;
      --user) need "$@"; username=$2; shift ;;
      --full-name) need "$@"; full_name=$2; shift ;;
      --password-file) need "$@"; password_file=$2; shift ;;
      --hostname) need "$@"; host_name=$2; shift ;;
      --timezone) need "$@"; timezone=$2; shift ;;
      --locale) need "$@"; locale=$2; shift ;;
      --keyboard) need "$@"; keyboard=$2; shift ;;
      --luks-file) need "$@"; luks_file=$2; shift ;;
      --accent) need "$@"; accent=$2; shift ;;
      --ssh-key) need "$@"; key_lines+=("$2"); shift ;;
      --ssh-key-file) need "$@"; key_files+=("$2"); shift ;;
      --ssh) ssh=true ;;
      --no-ssh) ssh=false ;;
      --ssh-password-login) ssh_password=true ;;
      --no-ssh-password-login) ssh_password=false ;;
      --encrypt) encrypt=true ;;
      --no-encrypt) encrypt=false ;;
      --nvidia) nvidia=true ;;
      --no-nvidia) nvidia=false ;;
      --extras) extras=true ;;
      --no-extras) extras=false ;;
      --nonfree) nonfree=true ;;
      --no-nonfree) nonfree=false ;;
      --auto-login) auto_login=true ;;
      --no-auto-login) auto_login=false ;;
      --auto-update) auto_update=true ;;
      --no-auto-update) auto_update=false ;;
      --yes) yes=1 ;;
      --answers) need "$@"; answers=$2; shift ;;
      --answers-sha256) need "$@"; answers_sha=$2; shift ;;
      --list-disks) mode=list ;;
      --check) mode=check ;;
      -h|--help) usage; exit 0 ;;
      -*) die "Unknown option: $1" ;;
      *) [ -z "$config" ] || die "Unexpected argument: $1"; config=$1 ;;
    esac
    shift
  done
  case "$config" in desktop) config=heap-desktop ;; server) config=heap-server ;; esac
}

# ---- drives -----------------------------------------------------------------

# Unused stretches of a GPT partition table (sfdisk -J), aligned to 1 MiB, the largest first.
# shellcheck disable=SC2016
region_def='
  def regions:
    .partitiontable as $t
    | (1048576 / ($t.sectorsize // 512)) as $al
    | (reduce (($t.partitions // []) | sort_by(.start))[] as $p
        ({next: $t.firstlba, gaps: []};
         (if $p.start > .next then .gaps += [[.next, $p.start - 1]] else . end)
         | .next = ([.next, $p.start + $p.size] | max))
      | if .next <= $t.lastlba then .gaps += [[.next, $t.lastlba]] else . end
      | .gaps)
    | map({start: (((.[0] + $al - 1) / $al | floor) * $al), end: ((((.[1] + 1) / $al | floor) * $al) - 1)}
          | select(.end > .start) | .bytes = ((.end - .start + 1) * ($t.sectorsize // 512)))
    | sort_by(-.bytes);
'

# shellcheck disable=SC2016
disk_filter='
  def tree: ., (.children[]? | tree);
  [ (.blockdevices // [])[]
    | select(.type == "disk")
    | select((.name // "") | test("^(loop|ram|zram|fd|sr|nbd)|boot[0-9]$|rpmb$") | not)
    | select((.size // 0 | tonumber) > 0)
    | [tree] as $all
    | ($tables[.path] // null) as $t
    | (($t.partitiontable.label? // "") == "gpt") as $gpt
    | { path, name, size: (.size | tonumber),
        model: ((.model // "") | gsub("^ +| +$"; "")),
        transport: (.tran // ""),
        removable: (.rm == true or .rm == "1"),
        contents: ([$all[] | .fstype // empty] | unique),
        heap: any($all[]; (.partlabel // "") | startswith("disk-main-")),
        installer: any($all[];
          .path == $boot or .label == $iso or .label == "VTOYEFI"
          or (.fstype == "iso9660" and ((.label // "") | startswith("nixos-")))
          or any(.mountpoints[]?; . == "/iso" or . == "/run/initramfs/live")),
        busy: any($all[]; any(.mountpoints[]?; . != null)),
        readonly: (.ro == true or .ro == "1"),
        gpt: $gpt,
        free: (if $gpt then ([$t | regions[] | .bytes | select(. >= $min)] | first // 0) else 0 end),
        partitions: (if $gpt then
          [ $t.partitiontable.partitions[]? as $p
            | ([$all[] | select(.path == $p.node)] | first // {}) as $b
            | { path: $p.node, size: ($p.size * ($t.partitiontable.sectorsize // 512)),
                fstype: ($b.fstype // ""), label: ($b.label // $p.name // ""),
                reason: (if (($p.type // "") | ascii_upcase) == "C12A7328-F81F-11D2-BA4B-00A0C93EC93B"
                           then "This is a start-up partition that other systems need."
                         elif ($p.size * ($t.partitiontable.sectorsize // 512)) < $min
                           then "Too small. At least \($min / 1000000000) GB are needed."
                         else null end) } ]
          else [] end) } ]
  | . as $list
  | map(. as $x
      | [ $list[] | select(.heap and .path != $x.path) | .path ] as $others
      | .reason = (
          if .installer then "This is the drive the installer is running from."
          elif .busy then "This drive is in use right now."
          elif .readonly then "This drive is read-only."
          elif .size < $min then "This drive is too small. At least \($min / 1000000000) GB are needed."
          else null end)
      | .whole_reason = (
          if .reason then .reason
          elif ($others | length) > 0 then "Another drive (\($others | join(", "))) already holds a HeapOS installation. Unplug it first, or install on that one."
          else null end)
      | (if .reason == null and .whole_reason != null and .free == 0 and (any(.partitions[]; .reason == null) | not)
         then .reason = .whole_reason else . end)
      | del(.installer, .busy, .readonly, .heap))
'

read_table() { command -v sfdisk >/dev/null 2>&1 && sfdisk -J "$1" 2>/dev/null; }

list_disks() {
  local boot min=30000000000 blocks tables='{}' path table
  [ "$config" = heap-server ] && min=16000000000
  boot=$(findmnt -n -o SOURCE /iso 2>/dev/null || true)
  if [ -n "$boot" ] && [ -e "$boot" ]; then boot=$(readlink -f "$boot"); fi
  blocks=$(lsblk -J -b -o NAME,PATH,TYPE,SIZE,MODEL,TRAN,RM,RO,LABEL,PARTLABEL,FSTYPE,MOUNTPOINTS) || return 1
  for path in $(jq -r '(.blockdevices // [])[] | select(.type == "disk") | .path' <<<"$blocks"); do
    table=$(read_table "$path") || continue
    tables=$(jq -c --arg p "$path" --argjson t "$table" '.[$p] = $t' <<<"$tables") || return 1
  done
  jq -c --arg boot "$boot" --arg iso "$iso_label" --argjson min "$min" --argjson tables "$tables" \
    "$region_def$disk_filter" <<<"$blocks"
}

part_path() { # drive number
  case "$1" in *[0-9]) printf '%sp%s' "$1" "$2" ;; *) printf '%s%s' "$1" "$2" ;; esac
}

# Install beside what is there: makes new partitions in the free space, or where the chosen partition
# was, and touches nothing else. Arguments are "MiB TYPE NAME" (0 MiB: the rest). Sets new_parts.
make_partitions() {
  local table first last ss num used spec mib type name from to
  table=$(read_table "$disk") || die "The partition table of $disk could not be read."
  ss=$(jq -r '.partitiontable.sectorsize // 512' <<<"$table")
  if [ "$disk_mode" = partition ]; then
    num=${target_part##*[!0-9]}
    first=$(jq -r --arg p "$target_part" '.partitiontable.partitions[] | select(.node == $p) | .start' <<<"$table")
    last=$(jq -r --arg p "$target_part" '.partitiontable.partitions[] | select(.node == $p) | .start + .size - 1' <<<"$table")
    [ -n "$first" ] && [ -n "$last" ] || die "$target_part is no longer there. Nothing was changed."
    wipefs -q -a "$target_part"
    sgdisk -d "$num" "$disk" >/dev/null
  else
    first=$(jq -r "$region_def"'regions[0].start // empty' <<<"$table")
    last=$(jq -r "$region_def"'regions[0].end // empty' <<<"$table")
    [ -n "$first" ] || die "There is no free space left on $disk. Nothing was changed."
  fi
  used=" $(jq -r '[.partitiontable.partitions[]?.node | capture("(?<n>[0-9]+)$").n] | join(" ")' <<<"$table") "
  [ "$disk_mode" != partition ] || used=${used/ $num / }
  new_parts=()
  from=$first
  for spec in "$@"; do
    read -r mib type name <<<"$spec"
    num=1
    while [[ $used == *" $num "* ]]; do num=$((num + 1)); done
    used="$used$num "
    if [ "$mib" = 0 ]; then to=$last; else to=$((from + mib * 1048576 / ss - 1)); fi
    sgdisk -n "$num:$from:$to" -t "$num:$type" -c "$num:$name" "$disk" >/dev/null
    new_parts+=("$(part_path "$disk" "$num")")
    from=$((to + 1))
  done
  partprobe "$disk" || true
  udevadm settle
  for spec in "${new_parts[@]}"; do wipefs -q -a "$spec" || true; done
}

# The name of a drive that survives restarts (/dev/sda can become /dev/sdb).
stable_name() {
  local link
  for link in /dev/disk/by-id/*; do
    [ -e "$link" ] || continue
    case "$link" in *-part[0-9]*|*/wwn-*|*/nvme-eui.*|*/nvme-nvme.*|*/dm-*|*/lvm-*|*/md-*) continue ;; esac
    if [ "$(readlink -f "$link")" = "$1" ]; then printf '%s' "$link"; return; fi
  done
  printf '%s' "$1"
}

# Stops unless HeapOS may be put on $disk the way that was chosen.
check_disk() {
  local real entry reason
  [ -n "$disk" ] || die "No drive was chosen. Nothing is chosen for you: give --disk."
  real=$disk
  [ -e "$disk" ] && real=$(readlink -f "$disk")
  entry=$(list_disks | jq -c --arg p "$real" '.[] | select(.path == $p)') || die "The drives could not be listed."
  [ -n "$entry" ] || die "$disk is not a whole drive in this computer."
  reason=$(printf '%s' "$entry" | jq -r '.reason // empty')
  [ -z "$reason" ] || die "$disk cannot be used. $reason"
  case "${disk_mode:=whole}" in
    whole)
      reason=$(printf '%s' "$entry" | jq -r '.whole_reason // empty')
      [ -z "$reason" ] || die "$disk cannot be used. $reason" ;;
    free)
      [ "$(printf '%s' "$entry" | jq -r .gpt)" = true ] || die "$disk has no GPT partition table, so nothing can be installed beside what is on it."
      [ "$(printf '%s' "$entry" | jq -r .free)" != 0 ] || die "$disk has not enough free space in one piece. Shrink a partition first, or replace one." ;;
    partition)
      [ -n "$target_part" ] || die "No partition was chosen: give --partition."
      [ ! -e "$target_part" ] || target_part=$(readlink -f "$target_part")
      reason=$(printf '%s' "$entry" | jq -r --arg p "$target_part" 'first(.partitions[] | select(.path == $p) | .reason // "ok") // "missing"')
      [ "$reason" != missing ] && [ -n "$reason" ] || die "$target_part is not a partition of $disk."
      [ "$reason" = ok ] || die "$target_part cannot be replaced. $reason" ;;
    *) die "--disk-mode is whole, free or partition." ;;
  esac
  disk=$real
  disk_id=$(stable_name "$real")
}

# Undo mounts left by this installer, so that a second attempt can use the drive again.
release_disk() {
  [ -e "$marker" ] || return 0
  umount -R "$mnt" >/dev/null 2>&1 || true
  if [ -e /dev/mapper/heaproot ]; then cryptsetup close heaproot >/dev/null 2>&1 || true; fi
  if ! mountpoint -q "$mnt" && [ ! -e /dev/mapper/heaproot ]; then rm -f "$marker"; fi
}

# ---- checking values --------------------------------------------------------

user_re='^[a-z_][a-z0-9_-]{0,30}$'
host_re='^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$'
zone_re='^[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*$'
locale_re='^[a-z]{2,3}_[A-Z]{2}\.UTF-8$'
keyboard_re='^[a-z]{2,8}(,[a-z]{2,8})*$'
accent_re='^#[0-9a-fA-F]{6}$'

valid_config() { case "$1" in heap-desktop|heap-server) ;; *) return 1 ;; esac; }
valid_user() {
  [[ $1 =~ $user_re ]] || return 1
  case "$1" in
    root|nixos|live|nobody|nogroup|daemon|messagebus|sshd|greeter|wheel|users|audio|video|networkmanager|plex|jackett|avahi|polkituser|tty|disk|input|kvm|render|lp|scanner|podman|dialout|ydotool) return 1 ;;
    systemd*|nixbld*) return 1 ;;
  esac
}
valid_full_name() { [ -n "$1" ] && [[ $1 != *:* ]] && [[ $1 != *[[:cntrl:]]* ]]; }
valid_host() { [[ $1 =~ $host_re ]]; }
valid_zone() { [[ $1 =~ $zone_re ]] && { [ ! -d "$zoneinfo" ] || [ -f "$zoneinfo/$1" ]; }; }
valid_locale() { [[ $1 =~ $locale_re ]]; }
valid_keyboard() { [[ $1 =~ $keyboard_re ]]; }
valid_accent() { [[ $1 =~ $accent_re ]]; }

check_values() {
  valid_config "$config" || die "Choose what to install: heap-desktop or heap-server."
  valid_user "$username" || die "The user name '$username' cannot be used. Use lower case letters, digits, - and _, starting with a letter."
  valid_full_name "$full_name" || die "The full name must not be empty or contain a colon."
  valid_host "$host_name" || die "The computer name '$host_name' cannot be used. Use letters, digits and hyphens."
  valid_zone "$timezone" || die "Unknown time zone: $timezone"
  valid_locale "$locale" || die "Unknown language setting: $locale"
  valid_keyboard "$keyboard" || die "Unknown keyboard layout: $keyboard"
  valid_accent "$accent" || die "The accent colour must look like #0A84FF."
}

# Settings that were not given.
apply_defaults() {
  [ -n "$full_name" ] || full_name=$username
  [ -n "$host_name" ] || host_name=$config
  [ -n "$timezone" ] || timezone=Europe/Bucharest
  [ -n "$locale" ] || locale=en_US.UTF-8
  [ -n "$keyboard" ] || keyboard=us
  [ -n "$accent" ] || accent='#0A84FF'
  [ -n "$encrypt" ] || encrypt=false
  [ -n "$auto_update" ] || auto_update=true
  [ -n "$nvidia" ] || nvidia=false
  [ -n "$nonfree" ] || nonfree=true
  [ -n "$extras" ] || extras=false
  [ "$config" != heap-server ] || extras=false
  [ -n "$auto_login" ] || auto_login=false
  if [ "$config" = heap-server ]; then auto_login=false; nvidia=false; fi
  # remote access: the keys that may log in decide the defaults
  collect_keys
  if [ -z "$ssh" ]; then
    if [ "$config" = heap-server ] || [ "$(jq length <<<"$keys_json")" -gt 0 ]; then ssh=true; else ssh=false; fi
  fi
  [ "$ssh" = true ] || keys_json='[]'
  if [ -z "$ssh_password" ]; then
    if [ "$(jq length <<<"$keys_json")" -gt 0 ]; then ssh_password=false; else ssh_password=true; fi
  fi
  if [ "$ssh" = true ] && [ "$ssh_password" = false ] && [ "$(jq length <<<"$keys_json")" -eq 0 ]; then
    die "Remote access without a key and without the password would lock you out. Give --ssh-key or --ssh-key-file, or allow the password."
  fi
}

# Public keys that may log in over SSH: the ones the stick was built with, then those given.
key_re='^(ssh-(ed25519|rsa|dss)|ecdsa-sha2-nistp(256|384|521)|sk-ssh-ed25519@openssh\.com|sk-ecdsa-sha2-nistp256@openssh\.com) [A-Za-z0-9+/]+=*( [^[:cntrl:]]*)?$'
keys_json='[]'
collect_keys() {
  local file="$source_dir/installer/authorized_keys" all="" line
  [ -r "$file" ] || file=/usr/share/heapos/installer/authorized_keys  # the Fedora edition keeps it here
  [ ! -r "$file" ] || all=$(grep -E '^(ssh-|ecdsa-|sk-)' "$file" || true)
  for file in ${key_files[@]+"${key_files[@]}"}; do
    [ -r "$file" ] || die "The key file $file cannot be read."
    all+=$'\n'$(grep -vE '^[[:space:]]*(#|$)' "$file" || true)
  done
  for line in ${key_lines[@]+"${key_lines[@]}"}; do
    [[ $line != *$'\n'* ]] || die "One of the SSH keys is not a public key: it has more than one line."
    all+=$'\n'$line
  done
  keys_json=$(printf '%s\n' "$all" | sed 's/\r$//' | { grep -v '^$' || true; } | while IFS= read -r line; do
    [[ $line =~ $key_re ]] || { echo "BAD $line"; continue; }
    printf '%s\n' "$line"
  done | awk '!seen[$0]++' | jq -Rsc 'split("\n") | map(select(length > 0))')
  if jq -e 'any(.[]; startswith("BAD "))' <<<"$keys_json" >/dev/null; then
    die "One of the SSH keys is not a public key: $(jq -r '[.[] | select(startswith("BAD "))][0][4:60]' <<<"$keys_json")"
  fi
}

ssh_keys() { printf '%s' "$keys_json"; }

machine_json() {
  jq -n --arg user "$username" --arg fullName "$full_name" --arg hostName "$host_name" \
    --arg disk "$disk_id" --arg timeZone "$timezone" --arg locale "$locale" --arg keyboard "$keyboard" \
    --arg accent "$accent" --argjson encrypt "$encrypt" --argjson autoLogin "$auto_login" \
    --argjson autoUpdate "$auto_update" --argjson nvidia "$nvidia" --argjson nonfree "$nonfree" --argjson extras "${extras:-false}" --argjson sshKeys "$(ssh_keys)" \
    --argjson ssh "$ssh" --argjson sshPassword "$ssh_password" \
    --argjson fleet "$(jq -c 'if . == null then {role: "none"} else {role: .role, hub: (.hub // ""), hubPort: (.hub_port // 8470)} end' <<<"$fleet_json")" \
    '{fleet: $fleet, ssh: $ssh, sshPassword: $sshPassword, user: $user, fullName: $fullName, hostName: $hostName, disk: $disk, encrypt: $encrypt,
      timeZone: $timeZone, locale: $locale, keyboard: $keyboard, autoLogin: $autoLogin,
      autoUpdate: $autoUpdate, nvidia: $nvidia, nonfree: $nonfree, extras: $extras, accent: $accent, sshKeys: $sshKeys}'
}

# local/hardware.nix: the detected hardware and the choices that follow from it.
hardware_module() {
  cat <<'EOF'
# Written by the HeapOS installer. hardware-scan.nix is what was detected on this computer.
{ lib, ... }:
let m = builtins.fromJSON (builtins.readFile ./machine.json); in {
  imports = [ ./hardware-scan.nix ];
  # What was chosen for this computer.
  heap.disk = lib.mkForce m.disk;
  heap.autoLogin = lib.mkOverride 900 (m.autoLogin or false);
  # The passphrase of an encrypted disk is typed at start-up: load the keyboard layout early, and
  # for layouts other than US use the text prompt, because the start-up picture may assume US.
  console.earlySetup = lib.mkIf (m.encrypt or false) true;
  boot.plymouth.enable = lib.mkIf ((m.encrypt or false) && (m.keyboard or "us") != "us") (lib.mkForce false);
}
EOF
}

# ---- secrets ----------------------------------------------------------------

read_secrets() {
  if [ -n "$password_file" ]; then
    [ -r "$password_file" ] || die "The password file cannot be read."
    IFS= read -r password < "$password_file" || true
    rm -f "$password_file"
    [ ${#password} -ge 6 ] || die "The password needs at least 6 characters."
  fi
  if [ -n "$luks_file" ]; then
    [ -r "$luks_file" ] || die "The passphrase file cannot be read."
    IFS= read -r passphrase < "$luks_file" || true
    rm -f "$luks_file"
    [ ${#passphrase} -ge 8 ] || die "The disk passphrase needs at least 8 characters."
  fi
}

# ---- asking (text installer) ------------------------------------------------

ask() { # variable question default
  local reply
  read -r -p "$2${3:+ [$3]}: " reply || die "No answer."
  printf -v "$1" '%s' "${reply:-${3:-}}"
}

ask_valid() { # variable question default check
  while true; do
    ask "$1" "$2" "$3"
    "$4" "${!1}" && return 0
    say "That cannot be used, try again."
  done
}

ask_yes_no() { # variable question default(true|false)
  local reply hint="y/N"
  [ "$3" = true ] && hint="Y/n"
  while true; do
    read -r -p "$2 ($hint): " reply || die "No answer."
    case "$reply" in
      "") printf -v "$1" '%s' "$3"; return ;;
      y|Y|yes) printf -v "$1" true; return ;;
      n|N|no) printf -v "$1" false; return ;;
    esac
  done
}

ask_secret() { # variable question minimum-length
  local one two
  while true; do
    read -r -s -p "$2 (at least $3 characters): " one || die "No answer."; echo
    if [ ${#one} -lt "$3" ]; then say "Too short."; continue; fi
    read -r -s -p "Once more: " two || die "No answer."; echo
    [ "$one" = "$two" ] && break
    say "They do not match."
  done
  printf -v "$1" '%s' "$one"
}

# Make the console type with the chosen layout before any password is asked for.
load_keyboard() {
  case "$(tty 2>/dev/null || true)" in
    /dev/tty[0-9]*)
      if ! { ckbcomp -layout "$keyboard" | loadkeys -; } >/dev/null 2>&1; then
        say "Note: this console may not use the $keyboard layout. Avoid letters and signs that differ from US in passwords."
      fi ;;
  esac
}

online() {
  curl -fsS --max-time 15 -o /dev/null https://cache.nixos.org/nix-cache-info 2>/dev/null &&
    curl -fsS --max-time 15 -o /dev/null https://github.com 2>/dev/null
}

ask_missing() {
  local choice disks count default_accent='#0A84FF'
  [ -t 0 ] || die "Something is missing and there is no keyboard to ask. Run heap-install --help."
  # a server can take all its answers from a file instead
  if [ -z "$answers" ] && [ -z "$disk" ] && { [ -z "$config" ] || [ "$config" = heap-server ]; } && command -v heap-answers >/dev/null 2>&1; then
    ask choice "Answers file: a path, a web address, auto (a plugged-in disk), or Enter to answer the questions here" ""
    if [ -n "$choice" ]; then answers=$choice; load_answers; return 0; fi
  fi
  [ -n "$config" ] || config=heap-desktop
  valid_config "$config" || die "Choose what to install: heap-desktop or heap-server."
  [ -n "$keyboard" ] || ask_valid keyboard "Keyboard layout (us, gb, ro, de, fr, ...)" us valid_keyboard
  load_keyboard
  [ -n "$timezone" ] || ask_valid timezone "Time zone" Europe/Bucharest valid_zone
  [ -n "$locale" ] || ask_valid locale "Language setting" en_US.UTF-8 valid_locale

  while ! online; do
    say "There is no internet connection. Installing downloads packages, so it needs one."
    say "Connect a cable, or join a Wi-Fi network."
    ask choice "Press Enter to check again, or type w to choose a Wi-Fi network" ""
    if [ "$choice" = w ]; then nmtui connect || true; fi
  done

  if [ -z "$disk" ]; then
    disks=$(list_disks) || die "The drives could not be listed."
    say "Drives in this computer:"
    printf '%s' "$disks" | jq -r '.[] | "  \(.path)  \(.size / 1000000000 | floor) GB  \(.model)\(if .reason then "  (cannot be used: \(.reason))" else "" end)"'
    count=$(printf '%s' "$disks" | jq '[.[] | select(.reason == null)] | length')
    [ "$count" -gt 0 ] || die "There is no drive that HeapOS can be installed on."
    while true; do
      ask disk "Drive to install on (type the full path)" ""
      choice=$disk
      [ -e "$disk" ] && choice=$(readlink -f "$disk")
      printf '%s' "$disks" | jq -e --arg p "$choice" 'any(.[]; .path == $p and .reason == null)' >/dev/null && break
      say "That drive cannot be used. Type one of the paths listed above."
    done
  fi
  [ -n "$disk_mode" ] || ask_disk_mode
  check_disk

  if [ -z "$username" ]; then
    ask_valid username "User name" "" valid_user
  fi
  [ -n "$full_name" ] || ask_valid full_name "Your name" "$username" valid_full_name
  [ -n "$password" ] || ask_secret password "Password for $username" 6
  [ -n "$host_name" ] || ask_valid host_name "Computer name" "$config" valid_host
  if [ "$config" != heap-server ] && [ -z "$accent" ]; then
    ask_valid accent "Accent colour" "$default_accent" valid_accent
  fi
  [ -n "$encrypt" ] || ask_yes_no encrypt "Encrypt the drive" false
  if [ "$encrypt" = true ] && [ -z "$passphrase" ]; then
    [ "$config" != heap-server ] || say "An encrypted server waits for the passphrase at its own keyboard every time it starts."
    ask_secret passphrase "Disk passphrase" 8
  fi
  [ -n "$auto_update" ] || ask_yes_no auto_update "Install updates automatically" true
  if [ "$config" != heap-server ]; then
    if [ -z "$auto_login" ]; then
      ask_yes_no auto_login "Sign in automatically after start-up" false
    fi
    [ -n "$nvidia" ] || ask_yes_no nvidia "Use NVIDIA's own driver (GTX 16 series, RTX or newer)" false
  fi
}


# Offered only when there is a way to keep what is on the drive.
ask_disk_mode() {
  local entry free parts choice real=$disk
  [ ! -e "$disk" ] || real=$(readlink -f "$disk")
  entry=$(list_disks | jq -c --arg p "$real" '.[] | select(.path == $p)') || die "The drives could not be listed."
  free=$(jq -r '.free // 0' <<<"$entry")
  parts=$(jq -r '.partitions[]? | select(.reason == null) | "  \(.path)  \(.size / 1000000000 | floor) GB  \(.fstype) \(.label)"' <<<"$entry")
  if [ "$free" = 0 ] && [ -z "$parts" ]; then disk_mode=whole; return; fi
  say ""
  say "How should HeapOS use $disk?"
  [ -n "$(jq -r '.whole_reason // empty' <<<"$entry")" ] || say "  w) erase the whole drive"
  [ "$free" = 0 ] || say "  f) use the free space ($((free / 1000000000)) GB) and keep everything that is there"
  [ -z "$parts" ] || say "  p) erase one partition and keep the others"
  while true; do
    ask choice "Your choice" ""
    case "$choice" in
      w) [ -z "$(jq -r '.whole_reason // empty' <<<"$entry")" ] && { disk_mode=whole; return; } ;;
      f) [ "$free" != 0 ] && { disk_mode=free; return; } ;;
      p) [ -n "$parts" ] && { disk_mode=partition; break; } ;;
    esac
    say "Type one of the letters listed above."
  done
  say "$parts"
  while true; do
    ask target_part "Partition to replace (type the full path)" ""
    jq -e --arg p "$target_part" 'any(.partitions[]; .path == $p and .reason == null)' <<<"$entry" >/dev/null && return
    say "Type one of the paths listed above."
  done
}

# ---- answers file ------------------------------------------------------------

# Fills in every setting that was not given on the command line from an answers file (see
# fleet/heapfleet/answers.py, which reads and checks it). Nothing is asked afterwards.
load_answers() {
  local json tmp args=("$answers") only_disk count
  command -v heap-answers >/dev/null 2>&1 || die "heap-answers is missing from this installer."
  [ -z "$answers_sha" ] || args+=(--sha256 "$answers_sha")
  say "Reading the answers file ($answers)..."
  tmp=$(mktemp)   # private (mode 600): the settings include the password
  if ! heap-answers "${args[@]}" --json >"$tmp" 2>"$tmp.err"; then
    sed 's/^ERROR //; s/^/ERROR /' "$tmp.err"; rm -f "$tmp" "$tmp.err"; err_shown=1; exit 1
  fi
  json=$(cat "$tmp"); rm -f "$tmp" "$tmp.err"
  jq_ () { jq -r "$1 | if . == null then empty else tostring end" <<<"$json"; }
  [ -n "$config" ] || config=heap-server
  [ -n "$disk" ] || disk=$(jq_ .disk)
  [ -n "$disk_mode" ] || disk_mode=$(jq_ .disk_mode)
  [ -n "$target_part" ] || target_part=$(jq_ .partition)
  if [ "$disk" = auto ]; then
    only_disk=$(list_disks | jq -r '[.[] | select(.reason == null and (.removable | not))] | map(.path) | .[]')
    count=$(printf '%s\n' "$only_disk" | grep -c . || true)
    [ "$count" = 1 ] || die "disk: auto needs exactly one internal drive that can be used, and this computer has $count. Name one: disk: /dev/sda"
    disk=$only_disk
  fi
  [ -n "$username" ] || username=$(jq_ .username)
  [ -n "$full_name" ] || full_name=$(jq_ .full_name)
  [ -n "$host_name" ] || host_name=$(jq_ .host_name)
  [ -n "$timezone" ] || timezone=$(jq_ .timezone)
  [ -n "$locale" ] || locale=$(jq_ .locale)
  [ -n "$keyboard" ] || keyboard=$(jq_ .keyboard)
  [ -n "$encrypt" ] || encrypt=$(jq_ .encrypt)
  [ -n "$passphrase" ] || passphrase=$(jq_ .luks_passphrase)
  [ -n "$auto_update" ] || auto_update=$(jq_ .auto_update)
  [ -n "$password" ] || password=$(jq_ .password)
  [ -n "$password_hash" ] || password_hash=$(jq_ .password_hash)
  [ -n "$ssh_password" ] || ssh_password=$(jq_ .ssh_password)
  [ -n "$ssh" ] || ssh=true
  while IFS= read -r line; do [ -z "$line" ] || key_lines+=("$line"); done < <(jq -r '.ssh_keys[]?' <<<"$json")
  network_json=$(jq -c '.network' <<<"$json")
  fleet_json=$(jq -c '.fleet' <<<"$json")
  apps_json=$(jq -c '.apps' <<<"$json")
  after_install=$(jq_ .after_install)
  hub_password=$(jq -r '.fleet.hub_password // empty' <<<"$json")
  fleet_token=$(jq -r '.fleet.token // empty' <<<"$json")
  yes=1
}

# What only a server needs, written into the new system: the network, the fleet and its secrets,
# and the apps to install at first start. Both editions call this just before they finish.
server_extras() {
  local net_mode iface addr gw dns uuid role dir="$mnt/var/lib/heap-secrets"
  [ "$config" = heap-server ] || return 0
  net_mode=$(jq -r '.mode // "dhcp"' <<<"$network_json" 2>/dev/null || echo dhcp)
  if [ "$net_mode" = static ]; then
    iface=$(jq -r '.interface // "auto"' <<<"$network_json")
    addr=$(jq -r '.address' <<<"$network_json"); gw=$(jq -r '.gateway' <<<"$network_json")
    dns=$(jq -r '.dns | map(. + ";") | join("")' <<<"$network_json")
    uuid=$(cat /proc/sys/kernel/random/uuid 2>/dev/null || uuidgen)
    install -d -m 700 "$mnt/etc/NetworkManager/system-connections"
    ( umask 077
      { echo "[connection]"; echo "id=heap-static"; echo "uuid=$uuid"; echo "type=ethernet"; echo "autoconnect=true"
        [ "$iface" = auto ] || echo "interface-name=$iface"
        echo; echo "[ipv4]"; echo "method=manual"; echo "address1=$addr,$gw"; echo "dns=$dns"
        echo; echo "[ipv6]"; echo "method=auto"
      } > "$mnt/etc/NetworkManager/system-connections/heap-static.nmconnection" )
  fi
  role=$(jq -r '.role // "none"' <<<"$fleet_json" 2>/dev/null || echo none)
  install -d -m 700 "$dir"
  if [ "$role" = hub ] || [ "$role" = hub+agent ]; then
    if [ -z "$hub_password" ]; then
      hub_password=$(head -c 48 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 16)
      say "NOTE The dashboard password was made for you. After the first start, read it with: sudo cat /var/lib/heap-secrets/hub-password"
    fi
    ( umask 077; printf '%s\n' "$hub_password" > "$dir/hub-password" )
  fi
  if [ -n "$fleet_token" ] && [ "$role" = agent ]; then ( umask 077; printf '%s\n' "$fleet_token" > "$dir/enroll-token" ); fi
  if [ "$(jq 'length' <<<"$apps_json" 2>/dev/null || echo 0)" -gt 0 ]; then
    jq -r '.[]' <<<"$apps_json" > "$mnt/var/lib/heap-apps-wanted"
  fi
}

confirm_erase() {
  local typed word entry
  entry=$(list_disks | jq -c --arg p "$disk" '.[] | select(.path == $p)')
  say ""
  say "About to install $config on $disk ($(jq -r '"\(.size / 1000000000 | floor) GB \(.model)"' <<<"$entry"))."
  case "${disk_mode:-whole}" in
    free)
      word=install
      say "HeapOS goes into $(($(jq -r .free <<<"$entry") / 1000000000)) GB of free space. What is on the drive now stays."
      read -r -p "Type $word to go on, or anything else to stop: " typed || typed="" ;;
    partition)
      word=${target_part##*/}
      say "EVERYTHING ON $target_part WILL BE ERASED. The rest of the drive stays. This cannot be undone."
      read -r -p "Type $word to erase it, or anything else to stop: " typed || typed="" ;;
    *)
      word=${disk##*/}
      say "EVERYTHING ON THIS DRIVE WILL BE ERASED. This cannot be undone."
      read -r -p "Type $word to erase it, or anything else to stop: " typed || typed="" ;;
  esac
  [ "$typed" = "$word" ] || die "Stopped. Nothing was changed."
}

# Beside other systems: HeapOS gets its own start-up partition, and a menu that lists the others.
new_uuid() { cat /proc/sys/kernel/random/uuid 2>/dev/null || uuidgen | tr 'A-F' 'a-f'; }

alongside_module() {
  local mounts="" name
  for name in root:/ home:/home nix:/nix; do
    mounts+="  fileSystems.\"${name#*:}\" = { device = \"/dev/disk/by-uuid/$root_uuid\"; fsType = \"btrfs\"; options = [ \"subvol=${name%:*}\" \"compress=zstd\" \"noatime\" ]; };"$'\n'
  done
  cat <<EOF
# Written by the HeapOS installer: HeapOS shares this drive with other systems.
{ lib, ... }: {
  heap.diskMode = "$disk_mode";
$mounts  fileSystems."/boot" = { device = "/dev/disk/by-uuid/${esp_id:0:4}-${esp_id:4:4}"; fsType = "vfat"; options = [ "umask=0077" ]; };
$([ "$encrypt" != true ] || printf '  boot.initrd.luks.devices.heaproot = { device = "/dev/disk/by-uuid/%s"; allowDiscards = true; };' "$luks_uuid")
  # GRUB, because it can list the systems that start from other partitions (Windows, another Linux)
  boot.loader.systemd-boot.enable = lib.mkForce false;
  boot.loader.grub = { enable = true; efiSupport = true; device = "nodev"; useOSProber = true; configurationLimit = 10; };
  boot.loader.timeout = lib.mkForce 8;
}
EOF
}

format_alongside() {
  local root_device options='compress=zstd,noatime' sub
  make_partitions "1024 EF00 heap-esp" "0 8300 heap-root"
  mkfs.vfat -F32 -i "$esp_id" -n HEAPESP "${new_parts[0]}" >/dev/null
  root_device=${new_parts[1]}
  if [ "$encrypt" = true ]; then
    printf '%s' "$passphrase" | cryptsetup luksFormat -q --type luks2 --uuid "$luks_uuid" --key-file=- "$root_device"
    printf '%s' "$passphrase" | cryptsetup open --key-file=- --allow-discards "$root_device" heaproot
    root_device=/dev/mapper/heaproot
  fi
  mkfs.btrfs -q -f -U "$root_uuid" -L heaproot "$root_device"
  mount "$root_device" "$mnt"
  for sub in root home nix; do btrfs -q subvolume create "$mnt/$sub"; done
  umount "$mnt"
  mount -o "subvol=root,$options" "$root_device" "$mnt"
  mkdir -p "$mnt/boot" "$mnt/home" "$mnt/nix"
  mount -o "subvol=home,$options" "$root_device" "$mnt/home"
  mount -o "subvol=nix,$options" "$root_device" "$mnt/nix"
  mount -o umask=0077 "${new_parts[0]}" "$mnt/boot"
}

# ---- installing -------------------------------------------------------------

nix_() { nix --extra-experimental-features 'nix-command flakes' "$@"; }

commit_work() {
  git -C "$work" add -A
  if ! git -C "$work" rev-parse -q --verify HEAD >/dev/null || ! git -C "$work" diff --cached --quiet; then
    git -C "$work" -c user.name=HeapOS -c user.email=heap@localhost commit -q -m "$1"
  fi
}

on_exit() {
  local status=$?
  trap - EXIT
  set +e
  [ -z "$password_file" ] || rm -f "$password_file"
  [ -z "$luks_file" ] || rm -f "$luks_file"
  if [ "$installing" = 1 ]; then
    rm -f "$luks_key"
    if [ "$status" != 0 ]; then
      [ "$err_shown" = 1 ] || say "ERROR \"${current:-Installing}\" did not finish. The details in the log say why."
      release_disk
    fi
  fi
  [ -z "$work" ] || rm -rf "$work"
  exit "$status"
}

install_system() {
  local device script attr memory f chpasswd_flag

  step 1 "Checking this computer"
  [ -d /sys/firmware/efi ] || die "This computer started in legacy BIOS mode. Turn on UEFI in its start-up settings and start the installer again."
  [ -f "$source_dir/flake.nix" ] || die "The HeapOS files are missing from this installer ($source_dir)."
  online || die "There is no internet connection. Connect and try again."
  memory=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo 2>/dev/null || true)
  if [ "${memory:-9999999}" -lt 3500000 ]; then
    say "This computer has less than 4 GB of memory. The installation may fail."
  fi
  check_disk

  step 2 "Writing your settings"
  work=$(mktemp -d /tmp/heap-install.XXXXXX)
  cp -rL "$source_dir/." "$work/"
  chmod -R u+rwX,go+rX,go-w "$work"
  rm -rf "$work/local" "$work/.git"
  mkdir "$work/local"
  printf '%s\n' "$config" > "$work/local/config-name"
  machine_json > "$work/local/machine.json"
  nixos-generate-config --no-filesystems --show-hardware-config > "$work/local/hardware-scan.nix"
  hardware_module > "$work/local/hardware.nix"
  if [ "$disk_mode" != whole ]; then
    esp_id=$(new_uuid); esp_id=$(printf '%s' "${esp_id:0:8}" | tr 'a-f' 'A-F')
    root_uuid=$(new_uuid)
    [ "$encrypt" != true ] || luks_uuid=$(new_uuid)
    alongside_module > "$work/local/alongside.nix"
    sed 's|imports = \[ ./hardware-scan.nix \];|imports = [ ./hardware-scan.nix ./alongside.nix ];|' \
      "$work/local/hardware.nix" > "$work/local/hardware.new"
    mv "$work/local/hardware.new" "$work/local/hardware.nix"
  fi
  if [ -f "$work/lib/local-configuration.nix" ]; then cp "$work/lib/local-configuration.nix" "$work/local/configuration.nix"; fi   # the file to edit by hand
  git -C "$work" init -q -b main
  commit_work "Install HeapOS"

  step 3 "Downloading and checking the system"
  attr="$work#nixosConfigurations.$config.config"
  [ -f "$work/flake.lock" ] || nix_ flake lock "$work"
  commit_work "Pin versions"
  # Everything is evaluated and the partitioning tool is built BEFORE the drive is touched.
  if [ "$disk_mode" = whole ]; then
    device=$(nix_ eval --raw "$attr.disko.devices.disk.main.device")
    [ "$device" = "$disk_id" ] || die "The system description would erase $device, not $disk_id. Nothing was changed."
    nix_ eval --raw "$attr.system.build.toplevel.drvPath" >/dev/null
    script=$(nix_ build --no-link --print-out-paths "$attr.system.build.destroyFormatMount")
  else
    device=$(nix_ eval --raw "$attr.fileSystems.\"/\".device")
    [ "$device" = "/dev/disk/by-uuid/$root_uuid" ] || die "The system description does not fit the new partitions. Nothing was changed."
    nix_ eval --raw "$attr.system.build.toplevel.drvPath" >/dev/null
  fi

  step 4 "Preparing the drive"
  check_disk
  : > "$marker"
  if [ "$disk_mode" = whole ]; then
    [ "$device" = "$disk_id" ] || die "The drive changed while installing. Nothing was erased."
    if [ "$encrypt" = true ]; then ( umask 077; rm -f "$luks_key"; printf '%s' "$passphrase" > "$luks_key" ); fi
    "$script/bin/disko-destroy-format-mount" --yes-wipe-all-disks </dev/null
    rm -f "$luks_key"
  else
    format_alongside
  fi
  { mountpoint -q "$mnt" && mountpoint -q "$mnt/boot"; } || die "The drive was not prepared correctly."

  step 5 "Installing HeapOS"
  nixos-install --root "$mnt" --flake "$work#$config" --no-root-passwd --no-channel-copy </dev/null

  step 6 "Setting up your account"
  if [ -n "$password_hash" ]; then chpasswd_flag=-e; else chpasswd_flag=""; fi
  printf '%s:%s\n' "$username" "${password_hash:-$password}" |
    nixos-enter --root "$mnt" -c "/nix/var/nix/profiles/system/sw/bin/chpasswd $chpasswd_flag"
  awk -F: -v u="$username" '$1 == u && substr($2, 1, 1) == "$" { ok = 1 } END { exit !ok }' "$mnt/etc/shadow" ||
    die "The password for $username could not be set."

  step 7 "Finishing up"
  commit_work "Installed"
  install -d -m 755 "$mnt/etc/heap"
  cp -a "$work/." "$mnt/etc/heap/"
  chown -R root:root "$mnt/etc/heap"
  chmod 755 "$mnt/etc/heap"
  # keep the Wi-Fi networks joined here, so the new system is online from the start
  for f in /etc/NetworkManager/system-connections/*.nmconnection; do
    [ -f "$f" ] || continue
    install -d -m 700 "$mnt/etc/NetworkManager/system-connections"
    # a network limited to the installer's own user would be useless afterwards
    ( umask 077; sed '/^permissions=/d' "$f" > "$mnt/etc/NetworkManager/system-connections/${f##*/}" )
  done
  server_extras
  sync
  release_disk
  say "DONE HeapOS is installed."
}

main() {
  parse_args "$@"
  [ -z "$answers" ] || load_answers

  if [ "$mode" = list ]; then list_disks; return; fi

  if [ "$mode" = check ]; then
    trap on_exit EXIT
    read_secrets
    apply_defaults
    check_values
    check_disk
    say "CONFIG $config"
    machine_json
    return
  fi

  [ "$(id -u)" = 0 ] || exec sudo -- "$0" "$@"
  trap on_exit EXIT
  trap 'exit 130' INT TERM HUP
  exec 9>/run/heap-install.lock
  flock -n 9 || die "Another installation is already running."
  release_disk
  read_secrets

  if [ "$yes" = 0 ]; then
    ask_missing
  else
    [ -n "$config" ] || die "--config is missing."
    [ -n "$disk" ] || die "--disk is missing."
    [ -n "$password" ] || [ -n "$password_hash" ] || die "--password-file is missing."
    [ -n "$username" ] || die "--user is missing."
  fi
  apply_defaults
  [ "$encrypt" != true ] || [ -n "$passphrase" ] || die "--luks-file is missing."
  check_values
  check_disk
  [ "$yes" = 1 ] || confirm_erase

  installing=1
  install_system
}

main "$@"
