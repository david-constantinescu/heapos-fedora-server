#!/bin/bash
# heap-autoinstall: an unattended install, started by the boot parameter heap.answers=SOURCE where SOURCE
# is an address, a path, 'auto' (looks on every plugged-in disk) or /dev/sdb1:/file. Both editions use it.
# Without the parameter it does nothing. The answers file must itself say install.confirm_erase: true.
set -uo pipefail
cmdline=${HEAP_CMDLINE:-/proc/cmdline}
param() { tr ' ' '\n' < "$cmdline" | sed -n "s/^$1=//p" | head -n1; }
source_=$(param heap.answers)
[ -n "$source_" ] || exit 0
sha=$(param heap.answers_sha256)
log() { printf '%s\n' "$*" | tee /dev/console 2>/dev/null; }

log "HeapOS: unattended install from the answers file ($source_)"
args=(--answers "$source_")
[ -z "$sha" ] || args+=(--answers-sha256 "$sha")

# a web address needs the network first; a disk does not
case "$source_" in
  http://*|https://*)
    for _ in $(seq 1 60); do
      curl -fsS --max-time 5 -o /dev/null "${source_%%#*}" 2>/dev/null && break
      sleep 2
    done ;;
esac

if heap-install "${args[@]}" 2>&1 | tee /dev/console; then
  after=$(heap-answers "$source_" --json 2>/dev/null | jq -r '.after_install // "reboot"')
  case "$after" in
    none) log "HeapOS: installed. Nothing more to do; the machine stays on." ;;
    poweroff) log "HeapOS: installed. Powering off; take the install medium out before the next start."; sleep 5; systemctl poweroff ;;
    *) log "HeapOS: installed. Restarting; take the install medium out now."; sleep 8; systemctl reboot ;;
  esac
else
  log "HeapOS: the unattended install stopped. Nothing is restarted: read the lines above, fix the answers file, and run heap-install --answers $source_"
  exit 1
fi
