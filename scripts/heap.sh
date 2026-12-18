# heap: the command line. Anything that changes the system goes through heap-helper.
case "${1:-help}" in
  install|remove) : "${2:?usage: heap $1 NAME}"; sudo heap-helper "$@" ;;
  update|upgrade) sudo heap-helper "$1" ;;
  rebuild|rollback) sudo heap-helper "$1" ;;
  connect) sudo heap-helper connect ${2:+"$2"} ;;
  set) sudo heap-helper set "${2:?}" "${3:?}" ;;
  search) nix search --inputs-from /etc/heap nixpkgs "${2:?usage: heap search WORD}" ;;
  info) nix eval --inputs-from /etc/heap --json "nixpkgs#${2:?}.meta.description" ;;
  list) jq -r '.[]' /etc/heap/packages.json ;;
  *) echo "heap install|remove|search|info|list|update|upgrade|rebuild|rollback|set|connect" ;;
esac
