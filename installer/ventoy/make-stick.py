#!/usr/bin/env python3
"""Turns a USB stick into a Ventoy stick on macOS (Ventoy's own installer only runs on Linux).

The layout is the one of Ventoy's VentoyWorker.sh, MBR style: boot code and core.img in the first MiB,
an exFAT partition for the images, and the 32 MiB VTOYEFI partition at the end.

  sudo python3 make-stick.py VENTOY_DIR SIZE_IN_BYTES "MEDIA NAME" [--keep FILE BYTES SHA256]

VENTOY_DIR is an unpacked ventoy-*-linux.tar.gz. SIZE and NAME are the stick's, as `diskutil info` shows them:
the script writes only to the one external USB disk that has both. --keep first copies the image the
stick holds now to FILE and checks it, and stops without writing if the checksum differs.
EVERYTHING ON THE STICK IS ERASED.
"""
import hashlib
import lzma
import os
import plistlib
import struct
import subprocess
import sys
import time

ESP_SECTORS = 65536
CHUNK = 4 * 1024 * 1024


def layout(total):
    """First sectors and lengths of the two partitions on a disk of `total` sectors."""
    esp = total - ESP_SECTORS
    esp -= esp % 8
    return (2048, esp - 2048), (esp, ESP_SECTORS)


def header(boot, core, total):
    """The first MiB of the stick."""
    head = bytearray(2048 * 512)
    head[:446] = boot[:446]
    head[384:400] = os.urandom(16)  # disk UUID
    head[440:446] = os.urandom(4) + b"\0\0"  # disk signature
    (start1, size1), (start2, size2) = layout(total)
    lba = b"\xfe\xff\xff"  # positions are given by sector number only
    head[446:510] = bytes(64)
    head[446:462] = b"\x80" + lba + b"\x07" + lba + struct.pack("<II", start1, size1)
    head[462:478] = b"\x00" + lba + b"\xef" + lba + struct.pack("<II", start2, size2)
    head[510:512] = b"\x55\xaa"
    core = core[:2047 * 512]
    head[512:512 + len(core)] = core
    return bytes(head)


def run(*command):
    return subprocess.run(command, check=True, capture_output=True).stdout


def find_disk(size, name):
    found = []
    for disk in plistlib.loads(run("diskutil", "list", "-plist", "external", "physical"))["WholeDisks"]:
        info = plistlib.loads(run("diskutil", "info", "-plist", disk))
        if info["TotalSize"] == size and info.get("MediaName") == name and info.get("BusProtocol") == "USB":
            found.append(disk)
    if len(found) != 1:
        sys.exit("STOP: expected one USB disk '%s' of %d bytes, found %d" % (name, size, len(found)))
    return found[0]


def unmount(disk):
    subprocess.run(["diskutil", "unmountDisk", "force", disk], capture_output=True)


def digest(path, length, offset=0):
    """SHA-256 of `length` bytes. Raw disks only read whole sectors, so the last chunk is cut after."""
    total = hashlib.sha256()
    with open(path, "rb", buffering=0) as handle:
        handle.seek(offset)
        left = length
        while left:
            block = handle.read(CHUNK if left >= CHUNK else (left + 511) // 512 * 512)
            if not block:
                break
            total.update(block[:left])
            left -= min(left, len(block))
    return total.hexdigest()


def keep(raw, path, length, sha):
    if os.path.exists(path) and os.path.getsize(path) == length and digest(path, length) == sha:
        print("The image is already saved in", path)
        return
    print("Saving the image on the stick to", path, "...")
    with open(raw, "rb", buffering=0) as source, open(path + ".part", "wb") as target:
        left = length
        while left:
            block = source.read(CHUNK)
            if not block:
                sys.exit("STOP: the stick ended early; nothing was written to it")
            target.write(block[:left])
            left -= min(left, len(block))
    if digest(path + ".part", length) != sha:
        sys.exit("STOP: the saved copy does not match the image; nothing was written to the stick")
    os.rename(path + ".part", path)
    if "SUDO_UID" in os.environ:
        os.chown(path, int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"]))
    print("Saved and checked.")


def main(argv):
    ventoy, size, name = argv[0], int(argv[1]), argv[2]
    with open(ventoy + "/boot/boot.img", "rb") as handle:
        boot = handle.read()
    with open(ventoy + "/boot/core.img.xz", "rb") as handle:
        core = lzma.decompress(handle.read())
    with open(ventoy + "/ventoy/ventoy.disk.img.xz", "rb") as handle:
        esp = lzma.decompress(handle.read())
    assert len(esp) == ESP_SECTORS * 512, "unexpected VTOYEFI image size"
    disk = find_disk(size, name)
    raw = "/dev/r" + disk
    unmount(disk)
    if argv[3:4] == ["--keep"]:
        keep(raw, argv[4], int(argv[5]), argv[6])
        unmount(disk)
    total = size // 512
    head = header(boot, core, total)
    offset = layout(total)[1][0] * 512
    print("Writing Ventoy to", disk, "...")
    with open(raw, "r+b", buffering=0) as target:
        # old file system marks at the start of the images partition would confuse the formatter
        target.seek(2048 * 512)
        target.write(bytes(CHUNK))
        target.seek(offset)
        for at in range(0, len(esp), CHUNK):
            target.write(esp[at:at + CHUNK])
        target.seek(0)
        target.write(head)
    unmount(disk)
    if digest(raw, len(head)) != hashlib.sha256(head).hexdigest() or \
            digest(raw, len(esp), offset) != hashlib.sha256(esp).hexdigest():
        sys.exit("STOP: what was read back differs from what was written")
    print("Written and read back correctly.")
    part = "/dev/%ss1" % disk
    for _ in range(20):
        if os.path.exists(part):
            break
        time.sleep(1)
    else:
        sys.exit("STOP: %s did not appear. Unplug the stick, plug it in and run this again." % part)
    unmount(disk)
    print("Formatting the images partition ...")
    run("newfs_exfat", "-v", "Ventoy", "-b", "32768", "/dev/r%ss1" % disk)
    subprocess.run(["diskutil", "mountDisk", disk], capture_output=True)
    print("VENTOY_OK", disk)


if __name__ == "__main__":
    main(sys.argv[1:])
