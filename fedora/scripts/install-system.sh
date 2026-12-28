
# ---- Fedora edition ---------------------------------------------------------
# Everything above is shared with the NixOS edition. The difference: the system on the stick is
# copied to the drive, so installing needs no internet.

source_dir=${HEAP_SOURCE:-/usr/share/heapos}
zoneinfo=${HEAP_ZONEINFO:-/usr/share/zoneinfo}
live_image=/run/initramfs/live/LiveOS/squashfs.img
image_mount=/run/heap-image

online() { return 0; } # nothing is downloaded

in_target() { chroot "$mnt" "$@"; }

release_disk() {
  [ -e "$marker" ] || return 0
  umount -R "$mnt" >/dev/null 2>&1 || true
  if [ -e /dev/mapper/heaproot ]; then cryptsetup close heaproot >/dev/null 2>&1 || true; fi
  umount "$image_mount" >/dev/null 2>&1 || true
  if ! mountpoint -q "$mnt" && [ ! -e /dev/mapper/heaproot ]; then rm -f "$marker"; fi
}

prepare_disk() {
  local root_part root_device options='compress=zstd:1,noatime' old
  if [ "$disk_mode" = whole ]; then
    esp=$(part_path "$disk" 1)
    boot_part=$(part_path "$disk" 2)
    root_part=$(part_path "$disk" 3)
    for old in $(lsblk -ln -o PATH "$disk" | tail -n +2); do wipefs -q -a "$old" || true; done
    sgdisk --zap-all "$disk" >/dev/null
    sgdisk -n1:0:+1G -t1:EF00 -c1:disk-main-ESP -n2:0:+2G -t2:8300 -c2:disk-main-boot \
           -n3:0:0 -t3:8300 -c3:disk-main-root "$disk" >/dev/null
    partprobe "$disk" || true
    udevadm settle
  else
    make_partitions "1024 EF00 heap-esp" "2048 8300 heap-boot" "0 8300 heap-root"
    esp=${new_parts[0]} boot_part=${new_parts[1]} root_part=${new_parts[2]}
  fi
  mkfs.vfat -F32 -n HEAPESP "$esp" >/dev/null
  mkfs.ext4 -q -F -L heapboot "$boot_part"
  root_device=$root_part
  luks_uuid=""
  if [ "$encrypt" = true ]; then
    printf '%s' "$passphrase" | cryptsetup luksFormat -q --type luks2 --key-file=- "$root_part"
    printf '%s' "$passphrase" | cryptsetup open --key-file=- --allow-discards "$root_part" heaproot
    luks_uuid=$(blkid -s UUID -o value "$root_part")
    root_device=/dev/mapper/heaproot
  fi
  mkfs.btrfs -q -f -L heaproot "$root_device"
  mount "$root_device" "$mnt"
  btrfs -q subvolume create "$mnt/root"
  btrfs -q subvolume create "$mnt/home"
  umount "$mnt"
  mount -o "subvol=root,$options" "$root_device" "$mnt"
  mkdir -p "$mnt/boot" "$mnt/home"
  mount "$boot_part" "$mnt/boot"
  mkdir -p "$mnt/boot/efi"
  mount -o umask=0077 "$esp" "$mnt/boot/efi"
  mount -o "subvol=home,$options" "$root_device" "$mnt/home"
  root_uuid=$(blkid -s UUID -o value "$root_device")
}

copy_system() {
  local from=/run/rootfsbase
  if [ ! -d "$from/usr" ]; then
    mkdir -p "$image_mount"
    mount -o ro,loop "$live_image" "$image_mount"
    from=$image_mount
  fi
  # The EFI partition is FAT, which cannot hold owners or labels: copied separately. Temporary
  # files are left behind (they have no SELinux label, which the copy cannot reproduce).
  rsync -aHAXx --no-inc-recursive --info=progress2 --exclude=/boot/efi --exclude='/tmp/*' \
    --exclude='/var/tmp/*' "$from/" "$mnt/" |
    stdbuf -oL tr '\r' '\n' |
    awk '{ for (i = 1; i <= NF; i++) if ($i ~ /^[0-9]+%$/) { p = $i + 0; if (p != last) { print "PROGRESS " p; fflush(); last = p } } }'
  cp -r "$from/boot/efi/EFI" "$mnt/boot/efi/"
}

configure_system() {
  local group groups=wheel uid_keys keys
  mount --rbind /dev "$mnt/dev" && mount --make-rslave "$mnt/dev"
  mount --rbind /sys "$mnt/sys" && mount --make-rslave "$mnt/sys"
  mount -t proc proc "$mnt/proc"
  mount -t tmpfs tmpfs "$mnt/run"
  # the search for other systems (os-prober) reads what udev knows about the drives
  mkdir -p "$mnt/run/udev" && mount --bind /run/udev "$mnt/run/udev"

  { echo "UUID=$root_uuid / btrfs subvol=root,compress=zstd:1,noatime 0 0"
    echo "UUID=$root_uuid /home btrfs subvol=home,compress=zstd:1,noatime 0 0"
    echo "UUID=$(blkid -s UUID -o value "$boot_part") /boot ext4 noatime 0 2"
    echo "UUID=$(blkid -s UUID -o value "$esp") /boot/efi vfat umask=0077 0 2"
  } > "$mnt/etc/fstab"
  if [ -n "$luks_uuid" ]; then
    # the same name as rd.luks.uuid= gives it, or systemd tries to unlock the drive a second time
    echo "luks-$luks_uuid UUID=$luks_uuid none discard" > "$mnt/etc/crypttab"
  fi

  printf '%s\n' "$host_name" > "$mnt/etc/hostname"
  # the chosen language; dates, times, numbers, paper and units stay American
  { echo "LANG=$locale"
    for group in TIME NUMERIC MONETARY PAPER MEASUREMENT ADDRESS TELEPHONE NAME; do echo "LC_$group=en_US.UTF-8"; done
  } > "$mnt/etc/locale.conf"
  ln -sfn "../usr/share/zoneinfo/$timezone" "$mnt/etc/localtime"
  printf '%s\n' "$keyboard" > "$mnt/etc/heap-keyboard"
  { echo "XKBLAYOUT=$keyboard"
    case "$keyboard" in us*) echo KEYMAP=us ;; *) echo "KEYMAP=${keyboard%%,*}" ;; esac
  } > "$mnt/etc/vconsole.conf"
  mkdir -p "$mnt/etc/X11/xorg.conf.d"
  printf 'Section "InputClass"\n  Identifier "system-keyboard"\n  MatchIsKeyboard "on"\n  Option "XkbLayout" "%s"\nEndSection\n' \
    "$keyboard" > "$mnt/etc/X11/xorg.conf.d/00-keyboard.conf"

  mkdir -p "$mnt/etc/heap/local"
  cp "$work/machine.json" "$mnt/etc/heap/local/machine.json"
  printf '%s\n' "$config" > "$mnt/etc/heap/local/config-name"

  in_target systemd-machine-id-setup >/dev/null 2>&1
  for group in video audio dialout users lp scanner ydotool; do
    if in_target getent group "$group" >/dev/null; then groups=$groups,$group; fi
  done
  in_target useradd -m -c "$full_name" -G "$groups" "$username"
  if [ -n "$password_hash" ]; then
    printf '%s:%s\n' "$username" "$password_hash" | in_target chpasswd -e
  else
    printf '%s:%s\n' "$username" "$password" | in_target chpasswd
  fi
  awk -F: -v u="$username" '$1 == u && substr($2, 1, 1) == "$" { ok = 1 } END { exit !ok }' "$mnt/etc/shadow" ||
    die "The password for $username could not be set."
  mkdir -p "$mnt/var/lib/systemd/linger" && : > "$mnt/var/lib/systemd/linger/$username"
  mkdir -p "$mnt/etc/systemd/system/heap-update.service.d"
  printf '[Service]\nEnvironment=HEAP_NOTIFY_USER=%s\n' "$username" \
    > "$mnt/etc/systemd/system/heap-update.service.d/user.conf"
  if [ "$auto_login" = true ]; then
    printf '\n[initial_session]\ncommand = "uwsm start -e -D Hyprland hyprland-uwsm.desktop"\nuser = "%s"\n' \
      "$username" >> "$mnt/etc/greetd/config.toml"
  fi

  # remote access: who may log in, and whether the password works too (heap ssh changes this later)
  keys=$(ssh_keys | jq -r '.[]')
  if [ -n "$keys" ]; then
    in_target install -d -m 700 -o "$username" -g "$username" "/home/$username/.ssh"
    printf '%s\n' "$keys" > "$mnt/home/$username/.ssh/authorized_keys"
    in_target chown "$username:$username" "/home/$username/.ssh/authorized_keys"
    in_target chmod 600 "/home/$username/.ssh/authorized_keys"
  fi
  mkdir -p "$mnt/etc/ssh/sshd_config.d"
  printf 'PermitRootLogin no\nPasswordAuthentication %s\n' "$([ "$ssh_password" = true ] && echo yes || echo no)" \
    > "$mnt/etc/ssh/sshd_config.d/10-heapos.conf"
  if [ "$ssh" = true ]; then in_target systemctl -q enable sshd; else in_target systemctl -q disable sshd || true; fi
  if [ "$auto_update" != true ]; then in_target systemctl -q disable heap-update.timer; fi

  # the live image carries the everyday apps, so that installing needs no network; take them out unless asked for
  if [ "$config" != heap-server ] && [ "${extras:-false}" != true ]; then
    say "Leaving out the everyday apps..."
    # shellcheck disable=SC2046
    in_target dnf -y -q --disablerepo='*' remove $(cat "$mnt/usr/share/heapos/extras.json" | jq -r '.[]') >/dev/null ||
      echo "Some everyday apps could not be removed; the Store can remove them."
    in_target /usr/libexec/heapos/names || true # or their renamed menu entries stay behind
  fi

  if [ "$nonfree" != true ]; then
    : > "$mnt/etc/heap/no-nonfree"
    in_target dnf -y -q --disablerepo='*' remove broadcom-wl akmod-wl 'kmod-wl*' discord >/dev/null
  elif [ "$nvidia" = true ]; then
    echo "The NVIDIA driver is downloaded after the first start (heap set nvidia true)."
    : > "$mnt/etc/heap/want-nvidia"
  fi

  if [ "$config" = heap-server ]; then
    : > "$mnt/etc/heap/server"
    # a server keeps the ordinary resolver: the ad blocker's parts leave with the desktop
    rm -f "$mnt/etc/NetworkManager/conf.d/20-heap-dns.conf" "$mnt/etc/tmpfiles.d/heap-dns.conf"
    in_target systemctl -q unmask systemd-resolved
    in_target systemctl -q enable systemd-resolved
    in_target systemctl -q disable heap-adblock.timer 2>/dev/null || true
    # only the desktop's stick has a desktop to take away again; the server's stick never had one
    if [ -f "$mnt/usr/share/heapos/desktop-packages.txt" ]; then
      say "Removing the desktop for the server edition..."
      # shellcheck disable=SC2046
      in_target dnf -y -q --disablerepo='*' remove $(cat "$mnt/usr/share/heapos/desktop-packages.txt") >/dev/null
      for f in NetworkManager openssh-server tailscale systemd-resolved; do
        in_target rpm -q "$f" >/dev/null 2>&1 || die "Removing the desktop would have removed $f. Choose the desktop edition and report this."
      done
    fi
    in_target systemctl -q set-default multi-user.target
    rm -f "$mnt/etc/systemd/system/display-manager.service"
  fi
}

install_boot() {
  local kver cmdline extra
  kver=$(ls "$mnt/usr/lib/modules" | sort -V | tail -1)
  # grub2-mkconfig rewrites the start-up entries from GRUB_CMDLINE_LINUX: both must agree
  extra="quiet rhgb"
  [ -z "$luks_uuid" ] || extra="$extra rd.luks.uuid=luks-$luks_uuid"
  cmdline="root=UUID=$root_uuid rootflags=subvol=root ro $extra"
  mkdir -p "$mnt/etc/kernel" "$mnt/etc/default" "$mnt/etc/dracut.conf.d"
  printf '%s\n' "$cmdline" > "$mnt/etc/kernel/cmdline"
  [ -z "$luks_uuid" ] || echo 'add_dracutmodules+=" crypt "' > "$mnt/etc/dracut.conf.d/heapos.conf"
  printf 'GRUB_TIMEOUT=2\nGRUB_DISTRIBUTOR="HeapOS"\nGRUB_DEFAULT=saved\nGRUB_TERMINAL_OUTPUT="console"\nGRUB_CMDLINE_LINUX="%s"\nGRUB_ENABLE_BLSCFG=true\n' \
    "$extra" > "$mnt/etc/default/grub"
  if [ "$disk_mode" != whole ]; then
    # the menu lists the other systems on this computer, and stays up long enough to choose
    sed -i 's/^GRUB_TIMEOUT=.*/GRUB_TIMEOUT=8/' "$mnt/etc/default/grub"
    echo 'GRUB_DISABLE_OS_PROBER=false' >> "$mnt/etc/default/grub"
    in_target grub2-editenv - unset menu_auto_hide >/dev/null 2>&1 || true
  fi
  rm -rf "$mnt"/boot/loader/entries/* "$mnt"/boot/initramfs-* "$mnt"/boot/vmlinuz-*
  in_target kernel-install add "$kver" "/usr/lib/modules/$kver/vmlinuz"
  ls "$mnt"/boot/loader/entries/*.conf >/dev/null 2>&1 || die "The start-up entry could not be written."
  add_other_starts
  in_target grub2-mkconfig -o /boot/grub2/grub.cfg >/dev/null 2>&1
  printf 'search --no-floppy --fs-uuid --set=dev %s\nset prefix=($dev)/grub2\nexport $dev\nconfigfile $prefix/grub.cfg\n' \
    "$(blkid -s UUID -o value "$boot_part")" > "$mnt/boot/efi/EFI/fedora/grub.cfg"
  local efiarch=x64 EFIARCH=X64
  [ "$(uname -m)" != aarch64 ] || { efiarch=aa64; EFIARCH=AA64; }
  [ -f "$mnt/boot/efi/EFI/BOOT/BOOT$EFIARCH.EFI" ] || die "The start-up files are missing."
  # Macs and most computers also find EFI/BOOT/BOOT*.EFI by themselves
  in_target efibootmgr -q -c -d "$disk" -p "${esp##*[!0-9]}" -l "\\EFI\\fedora\\shim$efiarch.efi" -L HeapOS >/dev/null 2>&1 || true
}

install_system() {
  local memory f
  step 1 "Checking this computer"
  [ -d /sys/firmware/efi ] || die "This computer started in legacy BIOS mode. Turn on UEFI in its start-up settings and start the installer again."
  [ -d /run/rootfsbase/usr ] || [ -f "$live_image" ] || die "Start the installer from the HeapOS stick: the system to copy is not here."
  memory=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo 2>/dev/null || true)
  if [ "${memory:-9999999}" -lt 3500000 ]; then say "This computer has less than 4 GB of memory."; fi
  check_disk

  step 2 "Writing your settings"
  work=$(mktemp -d /tmp/heap-install.XXXXXX)
  machine_json > "$work/machine.json"

  step 3 "Checking the drive"
  check_disk

  step 4 "Preparing the drive"
  : > "$marker"
  prepare_disk

  step 5 "Installing HeapOS"
  copy_system

  step 6 "Setting up your account"
  configure_system

  step 7 "Finishing up"
  install_boot
  # keep the Wi-Fi networks joined here, so the new system is online from the start
  for f in /etc/NetworkManager/system-connections/*.nmconnection; do
    [ -f "$f" ] || continue
    install -d -m 700 "$mnt/etc/NetworkManager/system-connections"
    ( umask 077; sed '/^permissions=/d' "$f" > "$mnt/etc/NetworkManager/system-connections/${f##*/}" )
  done
  server_extras
  in_target restorecon -RF /boot /etc /home /root /var/lib /usr/local 2>/dev/null || : > "$mnt/.autorelabel"
  sync
  release_disk
  say "DONE HeapOS is installed."
}

