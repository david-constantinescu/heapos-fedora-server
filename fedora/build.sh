#!/bin/sh
# Builds the HeapOS Fedora edition ISO. Needs Linux with Docker, about 40 GB free and 4 GB of memory
# plus swap. Nothing runs privileged: the system is built as a container image and then packed into
# a bootable ISO.    ./fedora/build.sh [OUTPUT-FOLDER]
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
out=${1:-$here/../out}
mkdir -p "$out"
DOCKER_BUILDKIT=1 docker build --progress=plain -f "$here/Containerfile" -t heapos-fedora-iso "$here/.."
id=$(docker create heapos-fedora-iso true)
trap 'docker rm "$id" >/dev/null' EXIT
docker cp "$id:/out/." "$out/"
ls -lh "$out"
