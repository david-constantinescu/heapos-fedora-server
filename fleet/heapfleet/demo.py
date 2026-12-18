"""A pretend fleet for trying the dashboard without any servers:  python3 -m heapfleet.demo

Starts a hub on 127.0.0.1:8470 with a temporary password and six made-up servers that report like real ones."""
import math
import random
import tempfile
import threading
import time

from . import hub as hubmod
from .store import Store

SERVERS = [
    ("atlas", "nixos", "192.168.1.10", 8, 32, 1800, 0.34, "NixOS 26.11 (Yarara)"),
    ("rack-02", "fedora", "192.168.1.12", 4, 16, 900, 0.22, "Fedora Linux 45 (Server Edition)"),
    ("media", "nixos", "192.168.1.14", 4, 8, 4000, 0.71, "NixOS 26.11 (Yarara)"),
    ("edge-ro", "fedora", "10.8.0.4", 2, 4, 120, 0.15, "Fedora Linux 45 (Server Edition)"),
    ("backup", "nixos", "192.168.1.20", 2, 8, 8000, 0.88, "NixOS 26.11 (Yarara)"),
    ("lab-pi", "fedora", "192.168.1.31", 4, 4, 64, 0.45, "Fedora Linux 45 (Server Edition)"),
]
SERVICES = ["sshd", "NetworkManager", "systemd-resolved", "tailscaled", "heap-fleet-agent", "chronyd", "podman", "crond", "cups", "avahi-daemon"]
GB = 1024 ** 3


def seed(store, history_minutes=180):
    now = int(time.time())
    ids = []
    for n, (name, ed, addr, cores, ram, disk, fill, osname) in enumerate(SERVERS):
        sid, _ = store.enroll(name, {"edition": ed})
        ids.append(sid)
        rnd = random.Random(n)
        for i in range(history_minutes * 6):
            ts = now - (history_minutes * 6 - i) * 10
            base = 12 + 40 * (n % 3) / 3
            cpu = max(1, base + 18 * math.sin(i / 40 + n) + 10 * math.sin(i / 7) + rnd.uniform(-4, 4))
            if name == "media" and i > history_minutes * 6 - 90:
                cpu = min(97, cpu + 45)
            store.x("insert into metrics values(?,?,?,?,?,?,?,?)", sid, ts, min(99, cpu), 30 + 25 * math.sin(i / 90 + n) + rnd.uniform(-2, 2) + n * 4,
                    fill * 100, int(max(0, 400_000 + 300_000 * math.sin(i / 30) + rnd.uniform(0, 200_000)) * (1 + n)), int(max(0, 150_000 + 90_000 * math.sin(i / 22 + n))), 0.5 + cpu / 100 * cores / 2)
        up = {"result": "updated" if n != 3 else "failed", "time": now - 3600 * (5 + n), "restart_needed": n == 2, "auto": True}
        sample(store, sid, name, ed, addr, cores, ram, disk, fill, osname, up, rnd, now)
    return ids


def sample(store, sid, name, ed, addr, cores, ram, disk, fill, osname, up, rnd, now=None):
    cpu = rnd.uniform(5, 60)
    used = int(ram * GB * (0.3 + rnd.random() * 0.4))
    svc = [{"name": s, "state": "running", "description": s} for s in SERVICES[: 6 + rnd.randint(0, 4)]]
    apps = [{"id": a, "name": a.title(), "state": "running", "ports": [8000 + rnd.randint(0, 99)]} for a in rnd.sample(["jellyfin", "vaultwarden", "uptime-kuma", "grafana", "forgejo"], rnd.randint(0, 3))]
    report = {
        "info": {"hostname": name, "edition": ed, "os": osname, "kernel": "6.12.%d" % rnd.randint(30, 60), "address": addr, "user": "admin", "ssh": True,
                 "cpu_model": "Intel(R) Core(TM) i5-%d" % 3210},
        "metrics": {"time": int(time.time()), "cpu": cpu, "cores": cores, "load": [round(cpu / 100 * cores, 2)] * 3,
                    "mem": {"total": ram * GB, "used": used, "swap_total": 0, "swap_used": 0},
                    "disks": [{"mount": "/", "device": "/dev/sda2", "fs": "btrfs", "total": disk * GB, "used": int(disk * GB * fill)}],
                    "rx": rnd.randint(50_000, 900_000), "tx": rnd.randint(20_000, 400_000), "uptime": rnd.randint(3600, 86400 * 40), "temp": round(rnd.uniform(38, 66), 1)},
        "services": svc, "apps": apps, "updates": up, "failed": ["cups"] if name == "atlas" else [],
    }
    store.record(sid, report)


def run(port=8470):
    d = tempfile.mkdtemp(prefix="heap-fleet-demo.")
    import os
    os.environ["HEAP_FLEET_PASSWORD"] = "demo-password"
    httpd, hub, stop = hubmod.make_server(d, "127.0.0.1", port)
    ids = seed(hub.store)
    rnd = random.Random(99)

    def tick():
        while not stop.wait(5):
            for sid, (name, ed, addr, cores, ram, disk, fill, osname) in zip(ids, SERVERS):
                row = hub.store.one("select updates from servers where id=?", sid)
                sample(hub.store, sid, name, ed, addr, cores, ram, disk, fill, osname, __import__("json").loads(row["updates"]), rnd)
    threading.Thread(target=tick, daemon=True).start()
    print("Demo fleet on http://127.0.0.1:%d  password: demo-password" % port, flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    run()
