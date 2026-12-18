#!/bin/bash
# Runs inside the server image being built, after packages-server.sh: adds HeapOS itself and prepares the
# live system. (The desktop edition's system.sh does the same for its much larger image.)
set -euo pipefail

/bin/bash /tmp/heapos/fedora/install-server-files.sh /

kver=$(ls /usr/lib/modules | sort -V | tail -1)
systemctl enable NetworkManager systemd-resolved sshd chronyd firewalld avahi-daemon tailscaled \
  heap-update.timer heap-live heap-fleet-apply heap-apps heap-apps-install heap-autoinstall fstrim.timer
systemctl set-default multi-user.target
# the initramfs that starts from the stick: every driver, and the live system support
dracut --force --no-hostonly --add "dmsquash-live" /boot/initramfs-live.img "$kver"
cp "/usr/lib/modules/$kver/vmlinuz" /boot/vmlinuz-live
dnf clean all
rm -rf /root/.npm /tmp/akmods*
