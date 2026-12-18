#!/bin/bash
# heap: the command line. Anything that changes the system goes through heap-helper.
case "${1:-help}" in
  install|remove) : "${2:?usage: heap $1 NAME}"; sudo heap-helper "$@" ;;
  update|upgrade) sudo heap-helper "$1" ;;
  rebuild|rollback) sudo heap-helper "$1" ;;
  connect) sudo heap-helper connect ${2:+"$2"} ;;
  set) sudo heap-helper set "${2:?}" "${3:?}" ;;
  ssh) shift; sudo heap-helper ssh "$@" ;;
  search) dnf search "${2:?usage: heap search WORD}" ;;
  info) dnf info "${2:?}" ;;
  list) jq -r '.[]' /etc/heap/packages.json ;;
  *) echo "heap install|remove|search|info|list|update|upgrade|rebuild|rollback|set|connect|ssh" ;;
esac
