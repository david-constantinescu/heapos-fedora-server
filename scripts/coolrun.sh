#!/bin/bash
# coolrun: run a long, hot job (an image build) on a computer that overheats, pausing it when the processor gets too hot.
#   coolrun [--stop 84] [--resume 74] COMMAND ARGS...
# The job and any Podman containers are paused above --stop degrees and continue below --resume, so the machine
# never reaches the point where a MacBook cuts its own power. Needs no root.
stop=84; resume=74
while [ $# -gt 0 ]; do
  case "$1" in
    --stop) stop=$2; shift 2 ;;
    --resume) resume=$2; shift 2 ;;
    --) shift; break ;;
    *) break ;;
  esac
done
[ $# -gt 0 ] || { echo "usage: coolrun [--stop DEG] [--resume DEG] COMMAND..." >&2; exit 2; }

hottest() { # whole degrees
  local m=0 v f
  for f in ${COOLRUN_SENSORS:-/sys/class/hwmon/hwmon*/temp*_input}; do
    [ -r "$f" ] || continue
    v=$(cat "$f" 2>/dev/null) || continue
    [ "$v" -gt "$m" ] 2>/dev/null && m=$v
  done
  echo $((m / 1000))
}

if command -v setsid >/dev/null; then setsid "$@" & else set -m; "$@" & fi
job=$!
paused=0
# Containers first: a stopped build can be holding Podman's lock, and then "podman ps" would hang for good.
pause_all() {
  command -v podman >/dev/null && timeout 10 podman ps -q 2>/dev/null | xargs -r timeout 20 podman pause >/dev/null 2>&1
  kill -STOP -- "-$job" 2>/dev/null
}
resume_all() {
  kill -CONT -- "-$job" 2>/dev/null
  command -v podman >/dev/null && timeout 10 podman ps -q --filter status=paused 2>/dev/null | xargs -r timeout 20 podman unpause >/dev/null 2>&1
}
trap 'resume_all; kill -TERM -- "-$job" 2>/dev/null; exit 130' INT TERM

while kill -0 "$job" 2>/dev/null; do
  t=$(hottest)
  if [ "$paused" = 0 ] && [ "$t" -ge "$stop" ]; then
    paused=1; pause_all; echo "coolrun: $t C, paused" >&2
  elif [ "$paused" = 1 ] && [ "$t" -le "$resume" ]; then
    paused=0; resume_all; echo "coolrun: $t C, continuing" >&2
  fi
  sleep 5
done
wait "$job"
