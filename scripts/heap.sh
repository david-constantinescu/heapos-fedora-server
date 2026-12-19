# heap: the command line. Anything that changes the system goes through heap-helper.
case "${1:-help}" in
  install|remove) : "${2:?usage: heap $1 NAME}"; sudo heap-helper "$@" ;;
  update|upgrade) sudo heap-helper "$1" ;;
  rebuild|rollback) sudo heap-helper "$1" ;;
  connect) sudo heap-helper connect ${2:+"$2"} ;;
  set) sudo heap-helper set "${2:?}" "${3:?}" ;;
  search) nix search --inputs-from /etc/heap nixpkgs "${2:?usage: heap search WORD}" ;;
  info) if [ -f "/etc/heap/packs/$2.json" ]; then jq -r '.description, "", (.nix | join(", "))' "/etc/heap/packs/$2.json"; else nix eval --inputs-from /etc/heap --json "nixpkgs#${2:?}.meta.description"; fi ;;
  packs) for f in /etc/heap/packs/*.json; do [ -f "$f" ] && printf '%s: %s\n' "$(basename "$f" .json)" "$(jq -r .description "$f")"; done ;;
  list) jq -r '.[]' /etc/heap/packages.json ;;
  *) echo "heap install|remove|search|info|list|packs|update|upgrade|rebuild|rollback|set|connect" ;;
esac
