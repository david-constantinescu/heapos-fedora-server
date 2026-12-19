#!/bin/sh
# make-iso.sh ROOT OUTPUT-FOLDER: pack the built system into a bootable UEFI ISO.
set -eu
root=$1 out=$2 work=$(mktemp -d)
case "$(uname -m)" in aarch64) efiarch=aa64 ;; *) efiarch=x64 ;; esac
label=HEAP_INSTALL   # the installer refuses to erase a drive with this label
mkdir -p "$work/iso/LiveOS" "$work/iso/images/pxeboot" "$work/iso/EFI/BOOT" "$out"

cp "$root/boot/vmlinuz-live" "$work/iso/images/pxeboot/vmlinuz"
cp "$root/boot/initramfs-live.img" "$work/iso/images/pxeboot/initrd.img"
rm -f "$root/boot/vmlinuz-live" "$root/boot/initramfs-live.img" "$root/.dockerenv"

# what Docker put in place of these while building
ln -sfn ../run/systemd/resolve/stub-resolv.conf "$root/etc/resolv.conf"
printf 'heapos\n' > "$root/etc/hostname"
printf '127.0.0.1 localhost localhost.localdomain\n::1 localhost localhost.localdomain\n' > "$root/etc/hosts"
: > "$root/etc/machine-id"
rm -rf "$root"/var/log/*.log "$root"/var/cache/dnf "$root"/var/cache/libdnf5
rm -rf "$root"/tmp/* "$root"/var/tmp/*   # what installing left behind

efi=$root/boot/efi/EFI
cp "$efi/fedora/shim$efiarch.efi" "$work/iso/EFI/BOOT/BOOT$(echo $efiarch | tr a-z A-Z).EFI"
cp "$efi/fedora/gcd$efiarch.efi" "$work/iso/EFI/BOOT/grub$efiarch.efi"
cp "$efi/fedora/mm$efiarch.efi" "$work/iso/EFI/BOOT/mm$efiarch.efi"
cat > "$work/iso/EFI/BOOT/grub.cfg" <<GRUB
set default=0
set timeout=3
insmod part_gpt
insmod iso9660
search --no-floppy --set=root --label $label
menuentry "HeapOS" {
  linux /images/pxeboot/vmlinuz root=live:CDLABEL=$label rd.live.image rd.live.overlay.overlayfs=1 quiet rhgb
  initrd /images/pxeboot/initrd.img
}
menuentry "HeapOS (safe graphics)" {
  linux /images/pxeboot/vmlinuz root=live:CDLABEL=$label rd.live.image rd.live.overlay.overlayfs=1 nomodeset
  initrd /images/pxeboot/initrd.img
}
GRUB

# zstd in small blocks: with large ones mkfs.erofs retries each block many times and takes hours
mkfs.erofs --quiet -zzstd,level=${HEAP_COMPRESSION:-6} -C 131072 -T 0 \
  --file-contexts="$root/etc/selinux/targeted/contexts/files/file_contexts" \
  "$work/iso/LiveOS/squashfs.img" "$root"

# the FAT partition that UEFI firmware (Macs included) starts from
size=$(( $(du -sk "$work/iso/EFI" | cut -f1) + 2048 ))
mkfs.vfat -C -n HEAPEFI "$work/efi.img" "$size" >/dev/null
mcopy -s -i "$work/efi.img" "$work/iso/EFI" ::/

xorriso -as mkisofs -iso-level 3 -V "$label" -J -joliet-long -r -partition_offset 16 \
  -append_partition 2 C12A7328-F81F-11D2-BA4B-00A0C93EC93B "$work/efi.img" -appended_part_as_gpt \
  -eltorito-alt-boot -e --interval:appended_partition_2:all:: -no-emul-boot \
  -o "$out/heapos-fedora-$(uname -m).iso" "$work/iso"
( cd "$out" && sha256sum heapos-fedora-$(uname -m).iso > heapos-fedora-$(uname -m).iso.sha256 )
rm -rf "$work"
