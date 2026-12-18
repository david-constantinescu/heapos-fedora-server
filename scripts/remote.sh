#!/bin/bash
# heap-remote: install HeapOS from another computer. The installer stick only (both editions).
#   heap-remote on       a one-time password for the live user over SSH (the stick's own keys always work)
#   heap-remote off      take the password away again
#   heap-remote status   how to reach this computer
set -euo pipefail
user=${HEAP_LIVE_USER:-$(if id live >/dev/null 2>&1; then echo live; else echo nixos; fi)}
marker=${HEAP_LIVE_MARKER:-/etc/heap-live}
[ -e "$marker" ] || { echo "This only works on the installer stick." >&2; exit 1; }
# the Fedora live system has drop-in folders for sshd; NixOS builds the configuration in advance
# (password logins are allowed there, and stay useless while the password is empty)
dropin=${HEAP_SSHD_DIR:-/etc/ssh/sshd_config.d}
conf=$dropin/05-heap-remote.conf  # read before 10-heap-live.conf: the first value wins
issue=${HEAP_ISSUE_DIR:-/etc/issue.d}/heap-remote.issue

addresses() { ip -4 -o addr show scope global 2>/dev/null | awk '{print $4}' | cut -d/ -f1; }

explain() { # password
  echo "Install HeapOS from another computer:"
  echo "  ssh $user@$(hostname).local     (or ssh $user@$(addresses | head -n 1))"
  if [ -n "${1:-}" ]; then echo "  password: $1"; else echo "  with the key this stick was made with (no password)"; fi
  echo "then run:  sudo heap-install"
}

root() { [ "$(id -u)" = 0 ] || exec sudo "$0" "$@"; }

case "${1:-status}" in
  on)
    root "$@"
    pass=$(head -c 256 /dev/urandom | tr -dc 'abcdefghjkmnpqrstuvwxyz23456789' | head -c 12 | sed 's/.\{4\}/&-/g; s/-$//')
    echo "$user:$pass" | chpasswd
    if [ -d "$dropin" ]; then printf 'PasswordAuthentication yes\nAllowUsers %s\n' "$user" > "$conf"; fi
    mkdir -p "${issue%/*}"
    systemctl enable --now sshd >/dev/null 2>&1 || true
    systemctl reload sshd 2>/dev/null || systemctl restart sshd || true
    explain "$pass" | tee "$issue"
    ;;
  off)
    root "$@"
    rm -f "$conf" "$issue"
    passwd -d "$user" >/dev/null
    systemctl reload sshd 2>/dev/null || true
    echo "The password is gone. Only the stick's own keys can log in."
    ;;
  status)
    if [ -e "$issue" ]; then cat "$issue"
    else explain ""; echo "(heap-remote on gives it a one-time password)"; fi
    ;;
  *) echo "usage: heap-remote on|off|status" >&2; exit 2 ;;
esac
