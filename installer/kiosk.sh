# Keeps the graphical installer on screen (tty1). $1 is the installer program.
# cage reads the keyboard layout only when it starts, so the app asks to be started again by
# leaving a "restart" file next to the layout it wants.
state=${XDG_RUNTIME_DIR:?}/heap-installer
mkdir -p "$state"
chmod 700 "$state"
failures=0

while true; do
  layout=$(cat "$state/keyboard" 2>/dev/null || true)
  [[ $layout =~ ^[a-z]{2,8}$ ]] || layout=us
  rm -f "$state/restart"
  started=$SECONDS
  # -s lets Ctrl+Alt+F2 reach the text console
  XKB_DEFAULT_LAYOUT=$layout cage -s -d -- "$1" --kiosk || true
  [ -e "$state/restart" ] && continue

  if (( SECONDS - started < 30 )); then failures=$((failures + 1)); else failures=0; fi
  if (( failures >= 4 )); then
    { printf '\n\nThe graphical installer cannot start on this computer.\n'
      printf 'Press Ctrl+Alt+F2 and type heap-install to use the text installer.\n'; } > /dev/tty1 || true
    exec sleep infinity
  fi
  sleep 2
done
