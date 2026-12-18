# servers: offer the setup menu at sign-in
if [ -e /etc/heap/server ]; then
  case $- in
    *i*) if [ -t 0 ] && [ -t 1 ] && [ -z "${TMUX:-}" ] && [ "$(id -u)" -ge 1000 ]; then heap-setup --login; fi ;;
  esac
fi
