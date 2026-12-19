# heap-helper: the only program that changes the system. Runs as root (sudo or pkexec).
# Prints progress lines; exit status says whether the change was applied.
# Every applied change is committed in /etc/heap, which is what "rollback" goes back through.
dir=/etc/heap
list="$dir/packages.json"
machine="$dir/local/machine.json"
hold="$dir/local/hold-updates"

die() { echo "$1" >&2; exit "${2:-1}"; }
usage() { die "usage: heap-helper install NAME... | remove NAME... | update | upgrade | security | rebuild | rollback | connect | set KEY VALUE (KEY: autoUpdate autoLogin nvidia nonfree ssh sshPassword sshKey timeZone keyboard drivers)" 2; }

[ "$(id -u)" = 0 ] || die "heap-helper must run as root"
name=$(cat "$dir/local/config-name" 2>/dev/null) ||
  die "$dir/local/config-name is missing, so HeapOS does not know which system to build."

exec 9>/run/lock/heap.lock
if ! flock -n 9; then echo "Waiting for another HeapOS change to finish..."; flock 9; fi

saved=$(mktemp -d)
trap 'rm -rf "$saved"' EXIT

track() { if [ -d "$dir/.git" ]; then git -C "$dir" add -A; fi; }
commit() {
  track
  [ -d "$dir/.git" ] || return 0
  git -C "$dir" diff --cached --quiet && return 0
  git -C "$dir" -c user.name=HeapOS -c user.email=heap@localhost commit -qm "$1"
}
current() { readlink -f /run/current-system; }

# Build what /etc/heap says now and switch to it. Fails only if nothing was switched.
apply() {
  local out
  # Nix warns "Git tree is dirty" for anything staged but not committed, so commit before building
  commit "Apply changes made in /etc/heap"
  out=$(nix build --no-link --print-out-paths "$dir#nixosConfigurations.$name.config.system.build.toplevel") || return 1
  if nixos-rebuild switch --flake "$dir#$name"; then return 0; fi
  [ "$(current)" = "$(readlink -f "$out")" ] || return 1
  echo "The change is in place, but part of the system did not restart cleanly. Restart the computer."
}

restore() { # file-in-saved destination
  cp "$saved/$1" "$2"
  track
}

# HeapOS itself can come from a private GitHub repository, set per computer with `heap connect` and
# read with a key that never leaves it. These are the parts an update may replace; local/ and packages.json are never touched.
keys=${HEAP_KEYS:-/var/lib/heap-update}
repo=${HEAP_REPO:-}
[ -n "$repo" ] || { [ -f "$keys/repo" ] && repo=$(<"$keys/repo"); } || true
code=(apps assets desktop docs hosts installer lib modules packs scripts flake.nix README.md)

fetch_code() {
  if [ -z "$repo" ] || [ ! -f "$keys/id_ed25519" ]; then
    echo "HeapOS's own updates are not set up on this computer (run: heap connect). Updating packages only."
    return 1
  fi
  GIT_SSH_COMMAND="ssh -i $keys/id_ed25519 -o IdentitiesOnly=yes -o UserKnownHostsFile=$keys/known_hosts -o StrictHostKeyChecking=yes -o BatchMode=yes -o ConnectTimeout=15" \
    git -C "$dir" fetch -q --no-tags "$repo" main || {
    echo "Could not read the HeapOS repository (is this computer's key added to it? heap connect shows it). Updating packages only."
    return 1
  }
}

connect() { # [git@github.com:OWNER/NAME.git]
  local url=${1:-$repo}
  [[ "$url" =~ ^git@github\.com:[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] ||
    die "Usage: heap connect git@github.com:OWNER/NAME.git" 2
  mkdir -p "$keys"
  chmod 755 "$keys"
  echo "$url" > "$keys/repo"
  [ -f "$keys/id_ed25519" ] || ssh-keygen -q -t ed25519 -N "" -C "heap@$(uname -n)" -f "$keys/id_ed25519"
  echo "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl" > "$keys/known_hosts"
  echo "Add this key to that repository on GitHub (Settings > Deploy keys, without write access):"
  echo
  cat "$keys/id_ed25519.pub"
}

# The apps HeapOS comes with are not in packages.json: uninstalling one notes it in local/removed.json.
shipped=${HEAP_PREINSTALLED:-/etc/heapos/preinstalled.json}
[ -r "$shipped" ] || shipped=$dir/modules/preinstalled.json
preinstalled() { jq -e --arg n "$1" 'index($n) != null' "$shipped" >/dev/null 2>&1; }
removed=$dir/local/removed.json
# the filters are jq, not shell
# shellcheck disable=SC2016
change_preinstalled() { # install|remove message names...
  local how=$1 message=$2 filter='. + $ARGS.positional | unique'
  shift 2
  [ "$how" = install ] && filter='. - $ARGS.positional'
  [ -f "$removed" ] || echo '[]' > "$removed"
  cp "$removed" "$saved/removed"
  jq "$filter" --args "$@" < "$saved/removed" > "$removed"
  apply || { restore removed "$removed"; exit 1; }
  commit "$message $*"
}
# splits $expanded into apps HeapOS comes with ($own) and the others ($expanded)
split_own() {
  local p rest=()
  own=()
  for p in ${expanded[@]+"${expanded[@]}"}; do
    if preinstalled "$p"; then own+=("$p"); else rest+=("$p"); fi
  done
  expanded=(${rest[@]+"${rest[@]}"})
}

valid() { [[ "$1" =~ ^[A-Za-z0-9_][A-Za-z0-9_.+-]*$ ]] || die "Not a package name: $1" 2; }

# the filters passed to change_list are jq, not shell
# shellcheck disable=SC2016
change_list() { # jq-filter message names...
  local filter=$1 message=$2
  shift 2
  cp "$list" "$saved/list"
  jq "$filter" --args "$@" < "$saved/list" > "$saved/new"
  cp "$saved/new" "$list"
  apply || { restore list "$list"; exit 1; }
  commit "$message ${label:-$*}"
}

# A pack is a named list of programs in packs/NAME.json ("heap install ctf-pack"). Programs a pack names that this
# release of HeapOS does not have are skipped, so one retired package never blocks the rest.
is_pack() { [[ "$1" =~ ^[a-z0-9-]+$ ]] && [ -f "$dir/packs/$1.json" ]; }
expand_packs() { # names... -> names with each pack replaced by what is in it (checked), in $expanded
  expanded=()
  local n p
  for n in "$@"; do
    if is_pack "$n"; then
      echo "$n: adding its programs..."
      while IFS= read -r p; do
        valid "$p"
        if nix eval --raw --inputs-from "$dir" "nixpkgs#$p.name" >/dev/null 2>&1; then expanded+=("$p"); else echo "  skipping $p: not in this release"; fi
      done < <(jq -r '.nix[]' "$dir/packs/$n.json")
    else
      expanded+=("$n")
    fi
  done
}

action=${1:-}
[ $# -gt 0 ] && shift

# shellcheck disable=SC2016
case "$action" in
  install)
    [ $# -ge 1 ] || usage
    for pkg in "$@"; do
      valid "$pkg"
      is_pack "$pkg" || nix eval --raw --inputs-from "$dir" "nixpkgs#$pkg.name" >/dev/null 2>&1 || die "No package called $pkg" 2
    done
    label=$*
    expand_packs "$@"
    split_own
    [ ${#own[@]} -eq 0 ] || change_preinstalled install Install "${own[@]}"
    [ ${#expanded[@]} -eq 0 ] || change_list '. + $ARGS.positional | unique' Install "${expanded[@]}" ;;
  remove)
    [ $# -ge 1 ] || usage
    for pkg in "$@"; do valid "$pkg"; done
    label=$*
    expand_packs "$@"
    split_own
    [ ${#own[@]} -eq 0 ] || change_preinstalled remove Remove "${own[@]}"
    [ ${#expanded[@]} -eq 0 ] || change_list '. - $ARGS.positional' Remove "${expanded[@]}" ;;
  update)
    # Check for updates: the apps. Programs on NixOS come with the system itself, so only the Flatpak
    # apps are brought up to date here; "upgrade" brings the rest.
    echo "Checking for updates..."
    if command -v flatpak >/dev/null; then flatpak update --system -y --noninteractive || true; fi
    echo "Apps are up to date. Upgrade brings the system and its programs up to date."
    rm -f "$hold" ;;
  upgrade | security)
    # upgrade: the whole system, HeapOS itself, firmware and apps. security: what the hourly background
    # update does: the system moves to the newest fixes of its release, nothing else, and it never asks.
    had_lock=0
    if [ -f "$dir/flake.lock" ]; then cp "$dir/flake.lock" "$saved/lock"; had_lock=1; fi
    echo "Checking for updates..."
    got_code=0
    if [ "$action" = upgrade ] && fetch_code; then
      # take the new files, dropping the ones that no longer exist upstream
      present=()
      for f in "${code[@]}"; do
        if git -C "$dir" cat-file -e "FETCH_HEAD:$f" 2>/dev/null; then present+=("$f"); fi
      done
      git -C "$dir" restore --source=FETCH_HEAD --staged --worktree -- "${present[@]}"
      got_code=1
    fi
    nix flake update --flake "$dir"
    if ! apply; then
      echo "Update failed, keeping the current versions." >&2
      if [ "$got_code" = 1 ]; then git -C "$dir" restore --source=HEAD --staged --worktree -- "${present[@]}"; fi
      if [ "$had_lock" = 1 ]; then restore lock "$dir/flake.lock"; fi
      exit 1
    fi
    [ "$action" = upgrade ] && rm -f "$hold"
    commit "Update"
    if command -v flatpak >/dev/null; then flatpak update --system -y --noninteractive || true; fi
    if [ "$action" = upgrade ] && command -v fwupdmgr >/dev/null; then
      fwupdmgr refresh --force >/dev/null 2>&1 || true
      fwupdmgr update -y --no-reboot-check --no-metadata-check || true
    fi ;;
  connect)
    connect "${2:-}" ;;
  rebuild)
    [ -e "$dir/local/configuration.nix" ] || cp "$dir/lib/local-configuration.nix" "$dir/local/configuration.nix"
    apply || exit 1
    commit "Rebuild" ;;
  rollback)
    # undo the last change HeapOS made: versions, added apps and settings
    files=()
    for f in flake.lock packages.json local/machine.json "${code[@]}"; do
      if git -C "$dir" cat-file -e "HEAD~1:$f" 2>/dev/null && ! git -C "$dir" diff --quiet HEAD~1 HEAD -- "$f"; then
        files+=("$f")
      fi
    done
    if [ "${#files[@]}" -gt 0 ]; then
      git -C "$dir" restore --source=HEAD~1 --staged --worktree -- "${files[@]}"
      if ! apply; then
        git -C "$dir" restore --source=HEAD --staged --worktree -- "${files[@]}"
        die "Could not go back. Nothing was changed."
      fi
    else
      nixos-rebuild switch --rollback
    fi
    # otherwise tonight's automatic update would put back what was just undone
    echo "Rolled back. Automatic updates are paused until you update by hand." > "$hold"
    cat "$hold"
    commit "Roll back" ;;
  set)
    [ $# -eq 2 ] || usage
    key=$1 value=$2
    mkdir -p "$dir/local"
    [ -f "$machine" ] || echo '{}' > "$machine"
    case "$key" in
      autoUpdate|autoLogin|nvidia|nonfree|ssh|sshPassword)
        [[ "$value" =~ ^(true|false)$ ]] || die "$key must be true or false." 2
        json=$value ;;
      timeZone|keyboard)
        [[ "$value" =~ ^[A-Za-z0-9_+,/-]+$ ]] || die "That is not a valid $key." 2
        json=$(jq -n --arg v "$value" '$v') ;;
      sshKey) # adds a public key that may log in over SSH
        [[ "$value" =~ ^(ssh-(ed25519|rsa)|ecdsa-sha2-nistp(256|384|521)|sk-ssh-ed25519@openssh\.com)\ [A-Za-z0-9+/]+=*(\ [^[:cntrl:]]*)?$ ]] || die "That is not a public key." 2
        cp "$machine" "$saved/machine"
        jq --arg v "$value" '.sshKeys = ((.sshKeys // []) + [$v] | unique) | .ssh = true' "$saved/machine" > "$saved/new"
        cp "$saved/new" "$machine"
        apply || { restore machine "$machine"; exit 1; }
        commit "Allow another SSH key"
        exit 0 ;;
      drivers)
        [[ "$value" =~ ^([a-z0-9-]+(,[a-z0-9-]+)*)?$ ]] || die "drivers must be a list of names separated by commas." 2
        json=$(jq -cn --arg v "$value" '$v | split(",")') ;;
      *) die "Unknown setting: $key" 2 ;;
    esac
    cp "$machine" "$saved/machine"
    jq --arg k "$key" --argjson v "$json" '.[$k] = $v' "$saved/machine" > "$saved/new"
    cp "$saved/new" "$machine"
    apply || { restore machine "$machine"; exit 1; }
    commit "Set $key to $value" ;;
  *) usage ;;
esac
