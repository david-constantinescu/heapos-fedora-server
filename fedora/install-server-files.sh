#!/bin/bash
# Puts HeapOS Server's files into a system: install-server-files.sh ROOT. Safe to run any number of times.
set -euo pipefail
src=$(cd "$(dirname "$0")/.." && pwd)
root=${1:?usage: install-server-files.sh ROOT}
root=${root%/}
share=$root/usr/share/heapos

rm -rf "$share/fleet"
mkdir -p "$share/fleet" "$share/installer" "$root/usr/bin" "$root/etc/heap/local"
cp -r "$src/fleet/heapfleet" "$src/fleet/web" "$src/fleet/catalog.json" "$share/fleet/"
find "$share" -name __pycache__ -type d -prune -exec rm -rf {} +
cp "$src/installer/authorized_keys" "$share/installer/"
echo fedora-server > "$share/edition"
sed -e 's/^NAME=.*/NAME="HeapOS Server"/' -e 's/^PRETTY_NAME=.*/PRETTY_NAME="HeapOS Server (Fedora '"$(. "$root/usr/lib/os-release" && echo "$VERSION_ID")"')"/' \
  "$root/usr/lib/os-release" > "$root/etc/os-release.new"
mv -f "$root/etc/os-release.new" "$root/etc/os-release"

tool() { # command python-module
  printf '#!/bin/sh\nexport PYTHONPATH=/usr/share/heapos/fleet PYTHONDONTWRITEBYTECODE=1\nexec /usr/bin/python3 -m %s "$@"\n' "$2" > "$root/usr/bin/$1"
  chmod 755 "$root/usr/bin/$1"
}
tool heap-fleet heapfleet
tool heap-app heapfleet.apps
tool heap-answers heapfleet.answers

cp -r --no-preserve=ownership "$src/fedora/server/files/." "$root/"
install -m755 "$src/fedora/scripts/helper.sh" "$root/usr/bin/heap-helper"
install -m755 "$src/fedora/scripts/heap.sh" "$root/usr/bin/heap"
install -m755 "$src/scripts/firstboot-server.sh" "$root/usr/bin/heap-setup"
install -m755 "$src/scripts/remote.sh" "$root/usr/bin/heap-remote"
install -m755 "$src/scripts/autoinstall.sh" "$root/usr/bin/heap-autoinstall"
mkdir -p "$share/apps" && cp -r "$src/apps/welcome" "$share/apps/"
find "$share" -name __pycache__ -type d -prune -exec rm -rf {} +
# the installer: the shared engine with the Fedora way of installing put in before it starts
{ sed '/^main "\$@"$/d' "$src/scripts/install.sh"; cat "$src/fedora/scripts/install-system.sh"; echo 'main "$@"'; } > "$root/usr/bin/heap-install"
sed -i '1i #!/bin/bash' "$root/usr/bin/heap-install"
chmod 755 "$root/usr/bin/heap-install"
cp "$src/fedora/files/usr/lib/systemd/system/heap-update.service" "$src/fedora/files/usr/lib/systemd/system/heap-update.timer" "$root/usr/lib/systemd/system/"
sed "/^Before=/s/greetd.service //" "$src/fedora/files/usr/lib/systemd/system/heap-live.service" > "$root/usr/lib/systemd/system/heap-live.service"
cp "$src/fedora/files/usr/lib/sysusers.d/heapos.conf" "$root/usr/lib/sysusers.d/" 2>/dev/null || true
: > "$root/etc/heap/server"
[ -f "$root/etc/heap/packages.json" ] || echo '[]' > "$root/etc/heap/packages.json"
