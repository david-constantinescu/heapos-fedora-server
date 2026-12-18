#!/bin/sh
# heap (Lite edition): the command line. Anything that changes the system goes through heap-helper, which uses apk.
case "${1:-help}" in
  install|remove) : "${2:?usage: heap $1 NAME}"; doas heap-helper "$@" ;;
  update|upgrade|rebuild) doas heap-helper "$1" ;;
  set) doas heap-helper set "${2:?}" "${3:?}" ;;
  search) apk search -v -d "${2:?usage: heap search WORD}" ;;
  info) apk info -a "${2:?}" ;;
  list) jq -r '.[]' /etc/heap/packages.json ;;
  *) echo "heap install|remove|search|info|list|update|upgrade|set  (Lite: packages come from Alpine through apk)" ;;
esac
