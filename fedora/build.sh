#!/bin/sh
# Builds the HeapOS Fedora edition ISO. Needs Linux with Docker or Podman, about 40 GB free and 4 GB of memory
# plus swap. Nothing runs privileged: the system is built as a container image and then packed into
# a bootable ISO.    ./fedora/build.sh [OUTPUT-FOLDER]
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
out=${1:-$here/../out}
mkdir -p "$out"
# Docker or Podman; HEAP_PLATFORM=linux/arm64 builds for 64-bit ARM (needs qemu-user-static on a PC)
engine=$(command -v docker || command -v podman) || { echo "Docker or Podman is needed." >&2; exit 1; }
platform=${HEAP_PLATFORM:+--platform=$HEAP_PLATFORM}
progress=""; case "$engine" in *docker) progress=--progress=plain ;; esac
# shellcheck disable=SC2086
DOCKER_BUILDKIT=1 "$engine" build $progress $platform -f "$here/Containerfile" -t heapos-fedora-iso "$here/.."
# shellcheck disable=SC2086
id=$("$engine" create $platform heapos-fedora-iso true)
trap '"$engine" rm "$id" >/dev/null' EXIT
"$engine" cp "$id:/out/." "$out/"
ls -lh "$out"
