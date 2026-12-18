#!/bin/sh
# Copy the tree to the x86_64 build machine (no .git: it is built as a plain path).
host=${1:?usage: sync-to-build-host.sh user@host}
cd "$(dirname "$0")/.." && rsync -a --delete --exclude .git --exclude __pycache__ --exclude result ./ "$host:/var/tmp/heap-flake/"
