"""What an agent reports: read from /proc and a few commands. Parsers take text so tests need no Linux."""
import json
import os
import re
import socket
import subprocess
import time

PSEUDO_FS = {"tmpfs", "devtmpfs", "proc", "sysfs", "cgroup", "cgroup2", "overlay", "squashfs", "erofs", "ramfs", "devpts",
             "securityfs", "debugfs", "tracefs", "configfs", "fusectl", "pstore", "bpf", "autofs", "mqueue", "hugetlbfs",
             "binfmt_misc", "efivarfs", "nsfs", "fuse.portal", "fuse.gvfsd-fuse"}


def parse_cpu(stat_text):
    """Total and idle jiffies from the first line of /proc/stat."""
    for line in stat_text.splitlines():
        if line.startswith("cpu "):
            v = [int(x) for x in line.split()[1:]]
            idle = v[3] + (v[4] if len(v) > 4 else 0)
            return sum(v[:8]), idle
    return 0, 0


def cpu_percent(prev, cur):
    dt, di = cur[0] - prev[0], cur[1] - prev[1]
    if dt <= 0:
        return 0.0
    return round(max(0.0, min(100.0, 100.0 * (dt - di) / dt)), 1)


def parse_mem(text):
    kv = {}
    for line in text.splitlines():
        m = re.match(r"^(\w+):\s+(\d+)", line)
        if m:
            kv[m.group(1)] = int(m.group(2)) * 1024
    total = kv.get("MemTotal", 0)
    avail = kv.get("MemAvailable", kv.get("MemFree", 0))
    swap = kv.get("SwapTotal", 0)
    return {"total": total, "used": max(0, total - avail), "swap_total": swap, "swap_used": max(0, swap - kv.get("SwapFree", 0))}


def parse_net(text):
    rx = tx = 0
    for line in text.splitlines()[2:]:
        name, _, rest = line.partition(":")
        name = name.strip()
        if not rest or name == "lo" or name.startswith(("veth", "docker", "br-", "cni", "podman", "virbr", "tailscale")):
            continue
        f = rest.split()
        rx += int(f[0])
        tx += int(f[8])
    return rx, tx


def parse_mounts(text):
    seen, out = set(), []
    for line in text.splitlines():
        f = line.split()
        if len(f) < 3:
            continue
        dev, mp, fs = f[0], f[1].replace("\\040", " "), f[2]
        if fs in PSEUDO_FS or not dev.startswith("/") or dev in seen:
            continue
        if mp.startswith(("/run", "/sys", "/proc", "/dev", "/var/lib/containers", "/nix/store", "/var/lib/docker")):
            continue
        seen.add(dev)
        out.append((dev, mp, fs))
    return out


def parse_services(text):
    """`systemctl list-units --type=service --state=running --plain --no-legend` -> names and descriptions."""
    out = []
    for line in text.splitlines():
        f = line.split(None, 4)
        if len(f) >= 4 and f[0].endswith(".service"):
            out.append({"name": f[0][:-8], "state": f[3], "description": f[4].strip() if len(f) > 4 else ""})
    return out


def parse_os_release(text):
    kv = {}
    for line in text.splitlines():
        k, sep, v = line.partition("=")
        if sep:
            kv[k] = v.strip().strip('"')
    return kv


def read(path, default=""):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return default


def run(*cmd, timeout=8):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout
    except (OSError, subprocess.SubprocessError):
        return ""


class Collector:
    """Keeps the last reading so that CPU and network can be shown as rates."""

    def __init__(self):
        self.cpu = None
        self.net = None
        self.time = None

    def sample(self):
        now = time.time()
        cpu = parse_cpu(read("/proc/stat"))
        net = parse_net(read("/proc/net/dev"))
        cpu_pct = cpu_percent(self.cpu, cpu) if self.cpu else 0.0
        rx_rate = tx_rate = 0
        if self.net and self.time and now > self.time:
            span = now - self.time
            rx_rate = max(0, int((net[0] - self.net[0]) / span))
            tx_rate = max(0, int((net[1] - self.net[1]) / span))
        self.cpu, self.net, self.time = cpu, net, now
        mem = parse_mem(read("/proc/meminfo"))
        disks = []
        for dev, mp, fs in parse_mounts(read("/proc/mounts")):
            try:
                st = os.statvfs(mp)
            except OSError:
                continue
            total = st.f_blocks * st.f_frsize
            if total:
                disks.append({"mount": mp, "device": dev, "fs": fs, "total": total, "used": total - st.f_bavail * st.f_frsize})
        load = (os.getloadavg() if hasattr(os, "getloadavg") else (0, 0, 0))
        up = read("/proc/uptime").split()
        return {
            "time": int(now), "cpu": cpu_pct, "cores": os.cpu_count() or 1, "load": [round(x, 2) for x in load],
            "mem": mem, "disks": disks, "rx": rx_rate, "tx": tx_rate,
            "uptime": int(float(up[0])) if up else 0, "temp": temperature(),
        }


def temperature():
    best = None
    base = "/sys/class/thermal"
    try:
        for name in os.listdir(base):
            if name.startswith("thermal_zone"):
                v = read(os.path.join(base, name, "temp")).strip()
                if v.lstrip("-").isdigit():
                    c = int(v) / 1000.0
                    best = c if best is None else max(best, c)
    except OSError:
        pass
    return None if best is None else round(best, 1)


def address():
    out = run("ip", "-4", "route", "get", "1.1.1.1")
    m = re.search(r" src (\d+\.\d+\.\d+\.\d+)", out)
    return m.group(1) if m else ""


def info(machine_path="/etc/heap/local/machine.json"):
    osr = parse_os_release(read("/etc/os-release"))
    machine = {}
    try:
        machine = json.loads(read(machine_path) or "{}")
    except ValueError:
        pass
    cpu_model = ""
    for line in read("/proc/cpuinfo").splitlines():
        if line.startswith("model name"):
            cpu_model = line.partition(":")[2].strip()
            break
    edition = "nixos" if os.path.exists("/etc/NIXOS") else ("fedora" if "fedora" in osr.get("ID", "") else osr.get("ID", "linux"))
    return {
        "hostname": socket.gethostname(), "edition": edition, "os": osr.get("PRETTY_NAME", ""), "kernel": os.uname().release,
        "arch": os.uname().machine, "cpu_model": cpu_model, "address": address(), "user": machine.get("user", ""),
        "ssh": bool(machine.get("ssh", True)),
    }


def update_status(path="/var/lib/heap-update/status.json"):
    try:
        d = json.loads(read(path) or "{}")
    except ValueError:
        d = {}
    return {"result": d.get("result", "never"), "time": d.get("time"), "restart_needed": bool(d.get("restart_needed")),
            "auto": bool(d.get("auto", True))}


def services():
    return parse_services(run("systemctl", "list-units", "--type=service", "--state=running", "--plain", "--no-legend", "--no-pager"))


def failed_units():
    out = run("systemctl", "list-units", "--state=failed", "--plain", "--no-legend", "--no-pager")
    return [l.split()[0] for l in out.splitlines() if l.split()]


def apps_state():
    out = run("heap-app", "list", "--json", timeout=15)
    try:
        return json.loads(out) if out.strip() else []
    except ValueError:
        return []
