#!/bin/sh
# build.sh [ARCH] [OUTPUT-FOLDER]: builds the HeapOS Lite ISO in a privileged Alpine container (podman or docker).
# Needs network and about 3 GB of disk. Run it from anywhere inside the HeapOS checkout; the ISO ends up in OUTPUT-FOLDER
# (default lite/out). Nothing is published: copying the ISO anywhere is a separate step.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
arch=${1:-x86_64}
out=${2:-$here/out}
engine=$(command -v podman || command -v docker || { echo "podman or docker is needed" >&2; exit 1; })
mkdir -p "$out"
chmod 777 "$out"   # the build user inside the container (another uid under rootless podman) writes there
"$engine" build -t heapos-lite-build -f "$here/Containerfile" "$here"
"$engine" run --rm --privileged --cpus "${HEAP_CPUS:-2.5}" -v "$repo":/src:ro -v "$out":/out heapos-lite-build sh -eu -c '
  cd /home/build
  # HeapOS files, laid over the image by the apkovl
  rm -rf overlay && mkdir overlay
  sh /src/lite/install-files.sh /home/build/overlay
  sudo chown -R root:root overlay
  cp /src/lite/packages.txt /src/lite/packages-extra.txt /src/lite/packages-install.txt .
  cp /src/lite/mkimg.heap.sh /src/lite/genapkovl-heap.sh aports/scripts/
  # the check for names Alpine does not have, before the long part
  sudo apk update -q
  missing=0
  for p in $(cat packages.txt packages-extra.txt packages-install.txt | grep -v "^#") linux-lts linux-firmware-none; do
    [ -n "$(apk search -e "$p")" ] || { echo "NOT IN ALPINE: $p"; missing=1; }
  done
  [ "$missing" = 0 ] || { echo "fix packages.txt"; exit 1; }
  cd aports/scripts
  sh mkimage.sh --tag lite --outdir /out --arch '"$arch"' \
    --repository https://dl-cdn.alpinelinux.org/alpine/v3.22/main \
    --repository https://dl-cdn.alpinelinux.org/alpine/v3.22/community --profile heap
'
ls -l "$out"
