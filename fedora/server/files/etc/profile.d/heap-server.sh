# servers: offer the setup menu at sign-in
if [ -e /etc/heap/server ] && [ ! -e /etc/heap-live ]; then
  case $- in
    *i*) if [ -t 0 ] && [ -t 1 ] && [ -z "${TMUX:-}" ] && [ "$(id -u)" -ge 1000 ]; then heap-setup --login; fi ;;
  esac
fi
# the install medium starts the text installer on the first console
if [ -e /etc/heap-live ] && [ "$(tty 2>/dev/null)" = /dev/tty1 ] && [ ! -e /tmp/heap-install-offered ] && ! grep -q 'heap.answers=' /proc/cmdline; then
  case $- in *i*)
    touch /tmp/heap-install-offered
    echo; echo "Welcome to the HeapOS Server installer. Press Ctrl-C to get a shell instead."
    sudo heap-install heap-server || true ;;
  esac
fi
