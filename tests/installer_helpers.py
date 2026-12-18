"""Shared by the installer tests: load the gi-free model and run the engine against fake tools."""
import importlib.util
import json
import os
import shutil
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(ROOT, "scripts", "install.sh")


def load_model():
    # under its own name, so another app's "model" module cannot be picked up by mistake
    spec = importlib.util.spec_from_file_location("installer_model", os.path.join(ROOT, "apps", "installer", "model.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def device(path, type="disk", size=500_000_000_000, mounts=None, children=None, **extra):
    node = {"name": path.rsplit("/", 1)[1], "path": path, "type": type, "size": size, "model": "Test Drive ",
            "tran": "sata", "rm": False, "ro": False, "label": None, "partlabel": None, "fstype": None,
            "mountpoints": mounts if mounts is not None else [None]}
    node.update(extra)
    if children:
        node["children"] = children
    return node


FREE = "/dev/heaptest0"
STICK = "/dev/heaptest1"
BUSY = "/dev/heaptest2"


def usual_machine():
    return [
        device(FREE, children=[device(FREE + "p1", "part", fstype="ntfs")]),
        device(STICK, rm=True, tran="usb",
               children=[device(STICK + "p1", "part", label="HEAP_INSTALL", fstype="iso9660", mounts=["/iso"])]),
        device(BUSY, children=[device(BUSY + "p1", "part", fstype="ext4", mounts=["/data"])]),
    ]


def tool(folder, name, body):
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("#!/bin/bash\n" + body + "\n")
    os.chmod(path, 0o755)


def fake_bin(folder, disks, boot=STICK + "p1"):
    """A directory with lsblk and findmnt that describe an invented computer."""
    bin_dir = os.path.join(folder, "bin")
    os.makedirs(bin_dir, exist_ok=True)
    fixture = os.path.join(folder, "lsblk.json")
    with open(fixture, "w", encoding="utf-8") as handle:
        json.dump({"blockdevices": disks}, handle)
    tool(bin_dir, "lsblk", f"cat '{fixture}'")
    tool(bin_dir, "findmnt", f"echo '{boot}'")
    return bin_dir


def environment(bin_dir, **extra):
    tools = os.path.dirname(shutil.which("jq") or "/usr/bin/jq")
    env = {"PATH": f"{bin_dir}:{tools}:/usr/bin:/bin:/usr/sbin:/sbin", "HOME": bin_dir, "LANG": "C"}
    env.update(extra)
    return env


def run_engine(args, env, script=ENGINE):
    return subprocess.run(["bash", script] + args, env=env, capture_output=True, text=True, timeout=60,
                          stdin=subprocess.DEVNULL)
