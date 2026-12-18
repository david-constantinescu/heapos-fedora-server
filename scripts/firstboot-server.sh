# heap-setup: the text setup menu of HeapOS's server edition.
#   heap-setup           open the menu
#   heap-setup --login   what runs at sign-in: the menu until it has been finished once
# Built with writeShellApplication (errexit, nounset, pipefail).

marker="$HOME/.config/heap/welcome-done"
machine=/etc/heap/local/machine.json
status_file=/var/lib/heap-update/status.json
me=$(id -un)

say() { printf '%s\n' "$*"; }
ask() { # ask VARIABLE PROMPT; fails on Ctrl-D
  local reply=""
  printf '%s' "$2"
  IFS= read -r reply || { echo; return 1; }
  printf -v "$1" '%s' "$reply"
}
pause() {
  printf '%s' "Press Enter to go back to the menu. "
  read -r || echo
}

# --- what the menu shows ---
address() { # the address other computers on the network use to reach this one
  { ip -4 route get 1.1.1.1 2>/dev/null || true; } | sed -n 's/.* src \([0-9.]*\).*/\1/p'
}
timezone() {
  local zone
  zone=$(timedatectl show -p Timezone --value 2>/dev/null || true)
  say "${zone:-unknown}"
}
tailscale_state() { { timeout 5 tailscale status --json 2>/dev/null || true; } | jq -r '.BackendState // empty' 2>/dev/null || true; }
auto_updates() {
  if [ -r "$machine" ] && [ "$(jq -r '.autoUpdate' "$machine" 2>/dev/null || true)" = false ]; then
    say off
  else
    say on
  fi
}
key_files() {
  local f
  for f in "/etc/ssh/authorized_keys.d/$me" "$HOME/.ssh/authorized_keys"; do
    if [ -r "$f" ]; then say "$f"; fi
  done
}
all_keys() {
  local f
  key_files | while IFS= read -r f; do cat "$f"; echo; done
}
key_count() { all_keys | grep -c -E '(^| )(ssh-|ecdsa-|sk-)[^ ]+ +AAAA' || true; }

last_update() {
  local result when restart text
  if [ ! -r "$status_file" ]; then say "No automatic update has run yet."; return 0; fi
  result=$(jq -r '.result // empty' "$status_file" 2>/dev/null || true)
  when=$(jq -r '.time // empty' "$status_file" 2>/dev/null || true)
  restart=$(jq -r '.restart_needed // false' "$status_file" 2>/dev/null || true)
  if [ "$result" = running ]; then say "An update is being installed now."; return 0; fi
  if [ "$result" = interrupted ]; then say "The last update was interrupted. It will be tried again."; return 0; fi
  if [ -z "$when" ]; then say "No automatic update has run yet."; return 0; fi
  when=$(date -d "@$when" '+%-d %B at %H:%M')
  case "$result" in
    updated) text="Updates were installed on $when." ;;
    current) text="Already up to date when checked on $when." ;;
    partial) text="Updates were installed on $when, but something did not restart cleanly." ;;
    failed) text="The update on $when failed. Details: journalctl -u heap-update" ;;
    *) text="No automatic update has run yet." ;;
  esac
  if [ "$restart" = true ]; then text="$text Restart to finish: sudo reboot"; fi
  say "$text"
}

# --- the menu entries ---
network() {
  say "Opening the network screen. Choose \"Activate a connection\" to join Wi-Fi."
  say "A plugged-in cable normally connects by itself."
  if ! nmtui; then say "The network screen closed with an error."; fi
  local ip
  ip=$(address)
  if [ -n "$ip" ]; then say "This server's address is $ip."; else say "Still not connected."; fi
  pause
}

set_timezone() {
  local word="" zone number="" i=0 matches
  say "Current timezone: $(timezone)"
  ask word "Type part of a city name (for example bucharest), or Enter to keep it: " || return 0
  [ -n "$word" ] || return 0
  word=${word// /_}
  matches=()
  while IFS= read -r zone; do matches+=("$zone"); done < <(timedatectl list-timezones | grep -i -F -- "$word" || true)
  if [ "${#matches[@]}" = 0 ]; then
    say "No timezone matches \"$word\". Try the nearest large city."
    pause; return 0
  fi
  if [ "${#matches[@]}" -gt 20 ]; then
    say "${#matches[@]} timezones match. Type more of the name."
    pause; return 0
  fi
  for zone in "${matches[@]}"; do i=$((i + 1)); printf '  %2d) %s\n' "$i" "$zone"; done
  ask number "Number (or Enter to cancel): " || return 0
  if ! [[ "$number" =~ ^[1-9][0-9]?$ ]] || [ "$number" -gt "${#matches[@]}" ]; then return 0; fi
  zone=${matches[$((number - 1))]}
  say "Setting the timezone to $zone. This takes a few minutes and asks for your password."
  if sudo heap-helper set timeZone "$zone"; then
    say "Timezone set to $zone."
  else
    say "The timezone was not changed. Check that you're online, then try again."
  fi
  pause
}

tailscale_signin() {
  if [ "$(tailscale_state)" = Running ]; then
    say "Already signed in to Tailscale. This server's Tailscale address:"
    tailscale ip -4 || say "(could not read it)"
    pause; return 0
  fi
  say "A link and a QR code appear below. Open one on your phone or computer and sign in."
  say "This waits until you have signed in. Press Ctrl-C to stop waiting."
  if sudo tailscale up --qr; then
    say "Signed in to Tailscale."
  else
    say "Not signed in. Check that you're online, then try again."
  fi
  pause
}

# add_keys TEXT: add every valid public key line in TEXT to ~/.ssh/authorized_keys
add_keys() {
  local line blob added=0 known=0 bad=0 tmp file="$HOME/.ssh/authorized_keys"
  local pattern='^(ssh-ed25519|ssh-rsa|ecdsa-sha2-[a-z0-9-]+|sk-[a-z0-9@.-]+) +(AAAA[A-Za-z0-9+/=]+)( .*)?$'
  tmp=$(mktemp)
  while IFS= read -r line; do
    line=${line%$'\r'}
    [ -n "${line//[[:space:]]/}" ] || continue
    printf '%s\n' "$line" > "$tmp"
    if ! [[ "$line" =~ $pattern ]] || ! ssh-keygen -l -f "$tmp" > /dev/null 2>&1; then
      bad=$((bad + 1)); continue
    fi
    blob=${BASH_REMATCH[2]}
    # no grep -q: stopping early would break the pipe and fail the test under pipefail
    if all_keys | grep -F -- "$blob" > /dev/null; then known=$((known + 1)); continue; fi
    mkdir -p "$HOME/.ssh"; chmod 700 "$HOME/.ssh"
    touch "$file"; chmod 600 "$file"
    if [ -s "$file" ] && [ -n "$(tail -c 1 "$file")" ]; then echo >> "$file"; fi
    cat "$tmp" >> "$file"
    added=$((added + 1))
    say "Added: $(ssh-keygen -l -f "$tmp")"
  done <<< "$1"
  rm -f "$tmp"
  if [ "$known" -gt 0 ]; then say "$known already there."; fi
  if [ "$bad" -gt 0 ]; then say "$bad line(s) were not public SSH keys and were ignored."; fi
  if [ "$added" = 0 ] && [ "$known" = 0 ]; then say "No key was added."; fi
}

ssh_key() {
  local choice="" text="" name="" keys f ip
  say "SSH keys let you sign in from your own computer. Passwords are not accepted over SSH."
  say "Keys that can sign in now:"
  if [ "$(key_count)" = 0 ]; then
    say "  none"
  else
    key_files | while IFS= read -r f; do ssh-keygen -l -f "$f" 2>/dev/null | sed 's/^/  /' || true; done
  fi
  say ""
  say "  1) Fetch my keys from GitHub (easiest at the server's own keyboard)"
  say "  2) Paste a public key"
  say "  Enter) Back"
  ask choice "Choose: " || return 0
  case "$choice" in
    1)
      ask name "Your GitHub user name: " || return 0
      if ! [[ "$name" =~ ^[A-Za-z0-9-]+$ ]]; then say "That is not a GitHub user name."; pause; return 0; fi
      if ! keys=$(curl -fsS --max-time 20 "https://github.com/$name.keys"); then
        say "Could not fetch the keys. Check the name and that you're online."; pause; return 0
      fi
      if [ -z "$keys" ]; then say "$name has no public keys on GitHub."; pause; return 0; fi
      say "Keys published by $name:"
      printf '%s\n' "$keys" | cut -c 1-72 | sed 's/^/  /'
      ask text "Let these sign in to this server? (y/N) " || return 0
      if [ "$text" = y ] || [ "$text" = Y ]; then add_keys "$keys"; fi
      ;;
    2)
      say "Paste one line that starts with ssh-ed25519 or ssh-rsa (the .pub file, never the private one)."
      ask text "Key: " || return 0
      [ -n "$text" ] || return 0
      add_keys "$text"
      ;;
    *) return 0 ;;
  esac
  ip=$(address)
  if [ -n "$ip" ]; then say "Sign in from your computer with: ssh $me@$ip"; fi
  pause
}

updates() {
  local choice="" now new value
  now=$(auto_updates)
  if [ "$now" = on ]; then new=off; value=false; else new=on; value=true; fi
  say "Automatic updates are $now. They install security and bug fixes once a day."
  say "$(last_update)"
  say "If an update causes trouble, run \"heap rollback\" or pick the previous version in the boot menu."
  say ""
  say "  1) Turn automatic updates $new"
  say "  2) Update now"
  say "  Enter) Back"
  ask choice "Choose: " || return 0
  case "$choice" in
    1)
      say "This takes a few minutes and asks for your password."
      if sudo heap-helper set autoUpdate "$value"; then
        say "Automatic updates are now $new."
      else
        say "Nothing was changed. Check that you're online, then try again."
      fi
      pause ;;
    2)
      if sudo heap-helper update; then say "Up to date."; else say "The update did not finish. See the messages above."; fi
      pause ;;
  esac
}

commands() {
  cat <<'EOF'
The heap command:
  heap search WORD     find software
  heap info NAME       what a package is
  heap install NAME    add software
  heap remove NAME     take it away again
  heap list            what you have added
  heap update          install updates now
  heap rebuild         apply changes made in /etc/heap
  heap rollback        go back to the previous version
  heap-setup           this menu
EOF
  pause
}

menu() {
  local choice="" ip ts
  while true; do
    ip=$(address)
    case "$(tailscale_state)" in
      Running) ts="signed in" ;;
      "") ts="not running" ;;
      *) ts="not signed in" ;;
    esac
    say ""
    say "HeapOS server setup"
    say ""
    say "  1) Network             ${ip:-not connected}"
    say "  2) Timezone            $(timezone)"
    say "  3) Tailscale           $ts"
    say "  4) SSH keys            $(key_count) can sign in"
    say "  5) Automatic updates   $(auto_updates)"
    say "  6) The heap commands"
    say ""
    say "  d) Done, stop showing this when I sign in"
    say "  q) Close for now"
    ask choice "Choose 1-6, d or q: " || return 0
    case "$choice" in
      1) network ;;
      2) set_timezone ;;
      3) tailscale_signin ;;
      4) ssh_key ;;
      5) updates ;;
      6) commands ;;
      d|D)
        mkdir -p "${marker%/*}"; touch "$marker"
        say "Done. Type heap-setup whenever you want this menu again."
        return 0 ;;
      q|Q) return 0 ;;
      *) say "Type a number from 1 to 6, or d or q." ;;
    esac
  done
}

# Ctrl-C stops the step that is running, not the menu
trap 'echo' INT

case "${1:-}" in
  --login)
    if [ -e "$marker" ]; then
      if [ -r "$status_file" ] && [ "$(jq -r '.result // empty' "$status_file" 2>/dev/null || true)" = failed ]; then
        say "$(last_update)"
      fi
    else
      menu
    fi ;;
  "") menu ;;
  *) say "usage: heap-setup"; exit 2 ;;
esac
