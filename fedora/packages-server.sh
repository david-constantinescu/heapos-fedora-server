#!/bin/bash
# Runs inside the server image being built: installs Fedora and the packages in server/packages.txt.
set -euo pipefail
section() { sed -n "/^\[$1\]/,/^\[/p" /tmp/build/packages.txt | grep -vE '^(\[|#|$)'; }
# shellcheck disable=SC2046
dnf -y --setopt=keepcache=True install $(section base)
