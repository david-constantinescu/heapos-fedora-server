#!/bin/sh
# Builds the HeapOS Server (Fedora) ISO. Same needs as build.sh.    ./fedora/build-server.sh [OUTPUT-FOLDER]
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
out=${1:-$here/../out}
mkdir -p "$out"
# Docker or Podman; HEAP_PLATFORM=linux/arm64 builds for 64-bit ARM (needs qemu-user-static on a PC)
engine=$(command -v docker || command -v podman) || { echo "Docker or Podman is needed." >&2; exit 1; }
platform=${HEAP_PLATFORM:+--platform=$HEAP_PLATFORM}
progress=""; case "$engine" in *docker) progress=--progress=plain ;; esac
# shellcheck disable=SC2086
DOCKER_BUILDKIT=1 "$engine" build $progress $platform -f "$here/Containerfile.server" -t heapos-fedora-server-iso "$here/.."
# shellcheck disable=SC2086
id=$("$engine" create $platform heapos-fedora-server-iso true)
trap '"$engine" rm "$id" >/dev/null' EXIT
"$engine" cp "$id:/out/." "$out/"
ls -lh "$out"
