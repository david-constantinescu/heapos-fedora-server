# on the first console, start the desktop; a missing graphics card gets the software renderer
if [ -z "$WAYLAND_DISPLAY" ] && [ "$(tty)" = /dev/tty1 ] && [ "$(id -u)" != 0 ]; then
  export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
  mkdir -p "$XDG_RUNTIME_DIR" 2>/dev/null && chmod 700 "$XDG_RUNTIME_DIR"
  # elogind makes /run/user only for PAM sign-ins, which the automatic one is not
  [ -w "$XDG_RUNTIME_DIR" ] || { export XDG_RUNTIME_DIR=/tmp/runtime-$(id -u); mkdir -p -m 700 "$XDG_RUNTIME_DIR"; }
  [ -e /dev/dri/card0 ] || export WLR_RENDERER=pixman WLR_NO_HARDWARE_CURSORS=1 LIBGL_ALWAYS_SOFTWARE=1
  [ -r /etc/heap-keyboard ] && export XKB_DEFAULT_LAYOUT=$(cat /etc/heap-keyboard)
  exec dbus-run-session labwc -C /etc/xdg/labwc
fi
