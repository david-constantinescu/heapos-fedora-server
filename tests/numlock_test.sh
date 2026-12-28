#!/usr/bin/env bash
# Num Lock goes back to how it was, however the password goes. Needs Linux (flock). No real keys are pressed.
set -u
here=$(cd "$(dirname "$0")/.." && pwd)
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
mkdir -p "$t/bin" "$t/leds/x::numlock" "$t/state" "$t/proc"
led="$t/leds/x::numlock/brightness"
printf '#!/bin/sh\n[ "$(cat "%s")" = 1 ] && echo 0 > "%s" || echo 1 > "%s"\n' "$led" "$led" "$led" > "$t/bin/ydotool"
chmod +x "$t/bin/ydotool"
export PATH="$t/bin:$PATH" HEAP_NUMLOCK_DIR="$t/state" HEAP_NUMLOCK_LEDS="$t/leds" HEAP_NUMLOCK_PROC="$t/proc"
nl() { bash "$here/scripts/numlock.sh" "$@"; }
ask() { mkdir -p "$t/proc/$1"; nl start "$1"; }
gone() { rmdir "$t/proc/$1" 2>/dev/null; }
reset() { rm -rf "$t/state"/* "$t/proc"/*; echo "$1" > "$led"; }
fail=0
check() { if [ "$(cat "$led")" = "$1" ]; then echo "ok   $2"; else echo "FAIL $2"; fail=1; fi; }

for was in 0 1; do
  echo "-- Num Lock was $was"
  reset $was; ask 10; check 1 "on while asking"; nl end 10; gone 10; check $was "right password"
  reset $was; ask 10; nl start 10; check 1 "sudo: stays on after a wrong try"; nl end 10; check $was "sudo: then right"
  reset $was; ask 10; nl start 10; nl start 10; gone 10; nl end 10; check $was "three wrong tries"
  reset $was; ask 10; gone 10; nl end 10; check $was "cancelled"
  reset $was; ask 10; gone 10; ask 11; nl end 10; check 1 "permission window: stays on for the second try"
  nl end 11; check $was "then right"
  reset $was; ask 20; ask 10; nl end 10; check 1 "stays on while the lock screen still asks"; nl end 20; check $was "unlocked"
  reset $was; ask 10; nl end 10 & nl end 10 & wait; check $was "two endings at once"
  reset $was; ask 10; gone 10; ask 11; nl end 11; check $was "a dead asker is forgotten"
  reset $was; nl end 99; check $was "an end without a start changes nothing"
  reset $was; ask 10; echo 0 > "$led"; nl end 10; check $was "Num Lock pressed while typing"
done
[ $fail = 0 ] && echo "all passed"; exit $fail
