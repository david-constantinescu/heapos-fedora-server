# heap-numlock start|end PID: Num Lock is on while somebody is typing a password, and afterwards goes back to
# how it was before. PID is whoever is asking; several can ask at once (lock screen, sudo, a second try),
# and the old state comes back only when the last one is done. modules/numlock.nix wraps this.
dir=${HEAP_NUMLOCK_DIR:-/run/heap-numlock}
leds=${HEAP_NUMLOCK_LEDS:-/sys/class/leds}
procs=${HEAP_NUMLOCK_PROC:-/proc}
export YDOTOOL_SOCKET=${YDOTOOL_SOCKET:-/run/ydotoold/socket}

lit() { grep -qsx 1 "$leds"/*numlock/brightness; }
now() { if lit; then echo on; else echo off; fi; }
want() {   # want on|off: press the Num Lock key if needed, and wait for the light to follow
  [ "$(now)" = "$1" ] && return
  ydotool key 69:1 69:0 >/dev/null 2>&1 || return
  for _ in 1 2 3 4 5 6 7 8 9 10; do [ "$(now)" = "$1" ] && return; sleep 0.05; done
}
forget_gone() {   # askers that died without saying so
  for holder in "$dir"/holder.*; do
    [ -e "$holder" ] && [ ! -d "$procs/${holder##*.}" ] && rm -f "$holder"
  done
}

case "$2" in ''|*[!0-9]*) exit 0 ;; esac
[ -d "$dir" ] || exit 0
umask 007
exec 9>>"$dir/lock" || exit 0
flock -w 3 9 || exit 0
case "$1" in
  start)
    forget_gone
    [ -e "$dir/before" ] || now > "$dir/before"
    : > "$dir/holder.$2"
    want on ;;
  end)
    rm -f "$dir/holder.$2"
    forget_gone
    for holder in "$dir"/holder.*; do [ -e "$holder" ] && exit 0; done
    if [ -e "$dir/before" ]; then
      want "$(cat "$dir/before")"
      rm -f "$dir/before"
    fi ;;
esac
exit 0
