#!/bin/sh
# heap (Lite edition): the command line. Anything that changes the system goes through heap-helper, which uses apk.
case "${1:-help}" in
  install|remove) : "${2:?usage: heap $1 NAME}"; doas heap-helper "$@" ;;
  update|upgrade|rebuild) doas heap-helper "$1" ;;
  set) doas heap-helper set "${2:?}" "${3:?}" ;;
  search) apk search -v -d "${2:?usage: heap search WORD}" ;;
  info) if [ -f "/etc/heap/packs/$2.json" ]; then jq -r '.description, "", (.apk | join(", "))' "/etc/heap/packs/$2.json"; else apk info -a "${2:?}"; fi ;;
  packs) for f in /etc/heap/packs/*.json; do [ -f "$f" ] && printf '%s: %s\n' "$(basename "$f" .json)" "$(jq -r .description "$f")"; done ;;
  list) jq -r '.[]' /etc/heap/packages.json ;;
  *) echo "heap install|remove|search|info|list|packs|update|upgrade|set  (Lite: packages come from Alpine through apk)" ;;
esac
