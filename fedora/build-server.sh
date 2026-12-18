#!/bin/sh
# Builds the HeapOS Server (Fedora) ISO. Same needs as build.sh.    ./fedora/build-server.sh [OUTPUT-FOLDER]
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
out=${1:-$here/../out}
mkdir -p "$out"
DOCKER_BUILDKIT=1 docker build --progress=plain -f "$here/Containerfile.server" -t heapos-fedora-server-iso "$here/.."
id=$(docker create heapos-fedora-server-iso true)
trap 'docker rm "$id" >/dev/null' EXIT
docker cp "$id:/out/." "$out/"
ls -lh "$out"
