#!/bin/sh
# heap-helper (Lite edition): the only HeapOS program that changes the system. Runs as root (doas).
# Packages are Alpine's, through apk. Prints progress lines; the exit status says whether the change was applied.
# There is no rollback on Lite: the image is small enough to reinstall, and apk keeps the last versions in /var/cache/apk.
dir=${HEAP_DIR:-/etc/heap}
list=$dir/packages.json
die() { echo "$1" >&2; exit "${2:-1}"; }
usage() { die "usage: heap-helper install NAME... | remove NAME... | update | upgrade | set keyboard|timeZone VALUE" 2; }
[ "$(id -u)" = 0 ] || die "heap-helper must run as root"
mkdir -p "$dir"
[ -f "$list" ] || echo '[]' > "$list"
lock=${HEAP_LOCK:-/run/heap.lock}
exec 9>"$lock"
flock -n 9 || { echo "Waiting for another HeapOS change to finish..."; flock 9; }

valid() { case "$1" in ''|-*|*[!A-Za-z0-9_.+-]*) die "Not a package name: $1" 2 ;; esac; }
change_list() { # jq-filter names...
  filter=$1; shift
  new=$(jq "$filter" --args "$@" < "$list") || return 1
  printf '%s\n' "$new" > "$list"
}

# A pack (/etc/heap/packs/NAME.json) stands for a list of programs; the ones this Alpine release does not have are skipped,
# so one retired package never blocks the rest.
is_pack() { case "$1" in ''|*[!a-z0-9-]*) return 1 ;; esac; [ -f "$dir/packs/$1.json" ]; }
expand_packs() { # names... -> names with each pack replaced by what is in it (checked), in $expanded
  expanded=
  for n in "$@"; do
    if is_pack "$n"; then
      echo "$n: adding its programs..."
      for p in $(jq -r '.apk[]' "$dir/packs/$n.json"); do
        valid "$p"
        if [ -n "$(apk search -q -e "$p" 2>/dev/null)" ]; then expanded="$expanded $p"; else echo "  skipping $p: not in this release"; fi
      done
    else
      expanded="$expanded $n"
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
    # shellcheck disable=SC2086
    set -- $expanded
    [ $# -ge 1 ] || die "Nothing to install."
    apk add --no-progress "$@" || die "Could not install $*"
    change_list '. + $ARGS.positional | unique' "$@" ;;
  remove)
    [ $# -ge 1 ] || usage
    for pkg in "$@"; do valid "$pkg"; done
    expand_packs "$@"
    # shellcheck disable=SC2086
    set -- $expanded
    [ $# -ge 1 ] || die "Nothing to remove."
    apk del --no-progress "$@" || die "Could not remove $*"
    change_list '. - $ARGS.positional' "$@" ;;
  update)
    echo "Checking for updates..."
    apk update || die "Could not reach the package servers."
    # the desktop and the kernel wait for "upgrade", as on the other editions
    apk upgrade --no-progress --available $(apk list -u 2>/dev/null | sed 's/-[0-9].*//' | grep -Ev '^(linux-|labwc|gtk4|libadwaita|mesa|elogind|openrc)' | tr '\n' ' ') \
      || die "Update failed, keeping the current versions."
    rm -f "$dir/local/hold-updates"
    echo "Apps are up to date. System updates are waiting: choose Upgrade." ;;
  upgrade)
    echo "Checking for updates..."
    apk update && apk upgrade --no-progress || die "Update failed, keeping the current versions."
    rm -f "$dir/local/hold-updates" ;;
  set)
    [ $# -eq 2 ] || usage
    case "$1" in
      keyboard)
        case "$2" in ''|*[!A-Za-z0-9_+,/-]*) die "That is not a valid keyboard." 2 ;; esac
        echo "$2" > /etc/heap-keyboard ;;
      timeZone)
        case "$2" in ''|*[!A-Za-z0-9_+/-]*) die "That is not a valid time zone." 2 ;; esac
        [ -e "/usr/share/zoneinfo/$2" ] || die "Unknown time zone: $2" 2
        setup-timezone -z "$2" >/dev/null ;;
      *) die "Lite does not have the setting: $1" 2 ;;
    esac ;;
  rebuild) echo "Nothing to rebuild on HeapOS Lite." ;;
  rollback|connect) die "Not on HeapOS Lite." 2 ;;
  *) usage ;;
esac
