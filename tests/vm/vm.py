#!/usr/bin/env python3
"""Drive a HeapOS test VM on the build host: UEFI, KVM, a qcow2 disk only (never a real drive).

  vm.py start [--iso PATH [--usb]] [--fresh]   boot (from the image first if --iso is given)
  vm.py shot FILE.png                  screenshot
  vm.py key KEY [KEY...]               press keys together, e.g. vm.py key meta_l spc
  vm.py type "text"                    type text (US layout)
  vm.py click X Y                      click at screen pixel X Y (size taken from the last shot)
  vm.py scroll N                      wheel down N notches
  vm.py stop
Needs QEMU=... and OVMF=... (directory with OVMF_CODE.fd and OVMF_VARS.fd) in the environment.
VM_CPUS and VM_MEM (MiB) make it smaller for a small build host.
"""
import json
import os
import socket
import struct
import subprocess
import sys
import time

DIR = os.environ.get("VM_DIR", "/var/tmp/heap-vm")
QMP = f"{DIR}/qmp.sock"
DISK = f"{DIR}/disk.qcow2"
VARS = f"{DIR}/vars.fd"


def qmp(command, **arguments):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(60)
        s.connect(QMP)
        f = s.makefile("rw")
        f.readline()
        for message in ({"execute": "qmp_capabilities"}, {"execute": command, "arguments": arguments}):
            f.write(json.dumps(message) + "\n")
            f.flush()
            while True:
                reply = json.loads(f.readline())
                if "return" in reply or "error" in reply:
                    break
        if "error" in reply:
            raise SystemExit(reply["error"]["desc"])
        return reply["return"]


def start(args):
    qemu, ovmf = os.environ["QEMU"], os.environ["OVMF"]
    os.makedirs(DIR, exist_ok=True)
    fresh = "--fresh" in args
    iso = args[args.index("--iso") + 1] if "--iso" in args else None
    if fresh or not os.path.exists(DISK):
        subprocess.run([f"{os.path.dirname(qemu)}/qemu-img", "create", "-q", "-f", "qcow2", DISK, "80G"], check=True)
    if fresh or not os.path.exists(VARS):
        with open(f"{ovmf}/OVMF_VARS.fd", "rb") as src, open(VARS, "wb") as dst:
            dst.write(src.read())
    cmd = [qemu, "-enable-kvm", "-machine", "q35", "-cpu", "host",
           "-smp", os.environ.get("VM_CPUS", "4"), "-m", os.environ.get("VM_MEM", "6144"),
           "-drive", f"if=pflash,format=raw,readonly=on,file={ovmf}/OVMF_CODE.fd",
           "-drive", f"if=pflash,format=raw,file={VARS}",
           "-drive", f"if=none,id=disk,format=qcow2,file={DISK},cache=unsafe",
           "-device", "virtio-blk-pci,drive=disk,bootindex=2,serial=HEAPVM",
           "-netdev", "user,id=net,hostfwd=tcp:127.0.0.1:2222-:22", "-device", "virtio-net-pci,netdev=net",
           "-device", "virtio-vga", "-device", "qemu-xhci", "-device", "usb-tablet", "-device", "usb-kbd",
           "-display", "none", "-serial", f"file:{DIR}/serial.log",
           "-qmp", f"unix:{QMP},server=on,wait=off", "-daemonize", "-pidfile", f"{DIR}/pid"]
    if iso and "--usb" in args:  # the way a written USB stick starts
        cmd += ["-drive", f"if=none,id=stick,format=raw,readonly=on,file={iso}",
                "-device", "usb-storage,drive=stick,bootindex=1,removable=on"]
    elif iso:
        cmd += ["-drive", f"if=none,id=cd,media=cdrom,readonly=on,file={iso}",
                "-device", "ide-cd,drive=cd,bootindex=1"]
    subprocess.run(cmd, check=True)


def shot(path):
    qmp("screendump", filename=os.path.abspath(path), format="png")


def screen_size():
    probe = f"{DIR}/probe.png"
    shot(probe)
    with open(probe, "rb") as f:
        return struct.unpack(">II", f.read(24)[16:24])


def key(names):
    qmp("send-key", keys=[{"type": "qcode", "data": n} for n in names])


PLAIN = {" ": "spc", "-": "minus", "=": "equal", ".": "dot", ",": "comma", "/": "slash", "\n": "ret",
         ";": "semicolon", "'": "apostrophe", "\\": "backslash", "[": "bracket_left", "]": "bracket_right",
         "`": "grave_accent", "\t": "tab"}
SHIFTED = dict(zip('!@#$%^&*()_+:"?<>{}|~', ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "minus", "equal",
                   "semicolon", "apostrophe", "slash", "comma", "dot", "bracket_left", "bracket_right",
                   "backslash", "grave_accent"]))


def type_text(text):
    for c in text:
        if c.isalpha():
            key((["shift"] if c.isupper() else []) + [c.lower()])
        elif c.isdigit():
            key([c])
        elif c in PLAIN:
            key([PLAIN[c]])
        else:
            key(["shift", SHIFTED[c]])
        time.sleep(0.03)


def click(x, y):
    width, height = screen_size()
    move = [{"type": "abs", "data": {"axis": a, "value": int(v * 32767 / m)}}
            for a, v, m in (("x", x, width), ("y", y, height))]
    qmp("input-send-event", events=move)
    time.sleep(0.2)
    for down in (True, False):
        qmp("input-send-event", events=[{"type": "btn", "data": {"down": down, "button": "left"}}])
        time.sleep(0.1)


def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    command, args = argv[0], argv[1:]
    if command == "start":
        start(args)
    elif command == "shot":
        shot(args[0])
    elif command == "key":
        key(args)
    elif command == "type":
        type_text(args[0])
    elif command == "click":
        click(int(args[0]), int(args[1]))
    elif command == "scroll":
        for _ in range(int(args[0])):
            for down in (True, False):
                qmp("input-send-event", events=[{"type": "btn", "data": {"down": down, "button": "wheel-down"}}])
    elif command == "stop":
        qmp("quit")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
