"""HeapOS's automatic updates. heap-update.service runs this as root.

A timer starts it every hour. It installs updates at most once a day, waits for a
better moment when the computer is offline or on battery, runs `heap-helper security` (security fixes, no questions asked)
and records what happened. No gi imports: it also runs on servers.
"""
import json
import os
import re
import ssl
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

FEDORA = os.path.exists("/usr/share/heapos/edition")  # which edition of HeapOS this is
RPM_DATABASE = "/usr/lib/sysimage/rpm/rpmdb.sqlite"
if os.path.exists("/var/lib/dpkg/status") and FEDORA:  # the Debian edition keeps its list here
    RPM_DATABASE = "/var/lib/dpkg/status"
HOUR = 3600
AFTER_SUCCESS = 20 * HOUR     # "once a day", with room for the timer's random delay
AFTER_FAILURE = 6 * HOUR
OVERDUE = 7 * 24 * HOUR       # this old, updating on battery is better than not updating
MIN_BATTERY = 40
MIN_UPTIME = 10 * 60          # leave a freshly started computer alone for a moment
PROBE_URL = ("https://fedoraproject.org/static/hotspot.txt" if FEDORA
             else "https://cache.nixos.org/nix-cache-info")
STATUS_PATH = "/var/lib/heap-update/status.json"
CA_FILE = "/etc/ssl/certs/ca-certificates.crt"   # where NixOS keeps the certificates


def load_status(path=None):
    try:
        data = json.loads(Path(path or STATUS_PATH).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_status(data, path=None):
    path = Path(path or STATUS_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".new")
    tmp.write_text(json.dumps(data, indent=1) + "\n")
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def power(root="/sys/class/power_supply"):
    """(running on battery, battery percentage or None)."""
    def read(entry, name):
        try:
            return (entry / name).read_text().strip()
        except OSError:
            return ""

    mains_online, levels, discharging = False, [], False
    try:
        entries = list(Path(root).iterdir())
    except OSError:
        entries = []
    for entry in entries:
        kind = read(entry, "type")
        if read(entry, "scope") == "Device":   # a mouse or controller battery
            continue
        if kind == "Battery":
            if read(entry, "capacity").isdigit():
                levels.append(int(read(entry, "capacity")))
            discharging = discharging or read(entry, "status") == "Discharging"
        elif read(entry, "online") == "1":
            mains_online = True
    on_battery = discharging and not mains_online
    return on_battery, (max(levels) if levels else None)


def decide(status, now, uptime, on_battery, capacity):
    """(run now?, why not)."""
    last = status.get("last_attempt")
    if last is not None and last <= now:
        wait = AFTER_FAILURE if status.get("result") in ("failed", "running", "interrupted") else AFTER_SUCCESS
        if now - last < wait:
            return False, "not due yet"
    if uptime < MIN_UPTIME:
        return False, "the computer has only just started"
    if on_battery:
        since = status.get("last_success") or status.get("first_seen") or now
        if now - since < OVERDUE:
            return False, "running on battery, waiting for the charger"
        if capacity is not None and capacity < MIN_BATTERY:
            return False, "the battery is too low"
    return True, ""


def online(url=PROBE_URL, timeout=8):
    try:
        context = ssl.create_default_context(cafile=CA_FILE if os.path.exists(CA_FILE) else None)
        with urllib.request.urlopen(url, timeout=timeout, context=context):
            return True
    except (OSError, ValueError):
        return False


def wait_online(tries=6, delay=10, check=online):
    for attempt in range(tries):
        if check():
            return True
        if attempt < tries - 1:
            time.sleep(delay)
    return False


def system_state():
    """Something that changes when an update changed the system."""
    if FEDORA:
        try:
            return str(os.stat(RPM_DATABASE).st_mtime_ns)
        except OSError:
            return ""
    return os.path.realpath("/run/current-system")


def newer_kernel(running=None, modules="/usr/lib/modules"):
    """Fedora: is there a kernel installed that is not the one running?"""
    running = running or os.uname().release
    try:
        installed = os.listdir(modules)
    except OSError:
        return False
    def order(version):
        return [int(n) for n in re.findall(r"\d+", version)]
    return any(order(version) > order(running) for version in installed)


def needs_restart(booted="/run/booted-system", current="/run/current-system"):
    if FEDORA and booted == "/run/booted-system":
        return newer_kernel()
    parts = ("kernel", "initrd", "kernel-modules")
    return any(os.path.realpath(os.path.join(booted, p)) != os.path.realpath(os.path.join(current, p))
               for p in parts)


def outcome(code, before, after):
    """What happened, judged by the exit status and whether the running system changed."""
    if code == 0:
        return "updated" if before != after else "current"
    return "partial" if before != after else "failed"


def message(result, restart):
    """(title, body) for a notification, or None when there is nothing to say."""
    if result == "updated":
        body = "Restart when it suits you to finish." if restart else "Everything is up to date."
        return "Updates installed", body
    if result == "partial":
        return ("Updates installed with a problem",
                "Something did not restart cleanly. Restart the computer. If it still misbehaves, "
                "pick the previous version in the boot menu.")
    if result == "failed":
        return ("Updates could not be installed",
                "Nothing was changed. HeapOS will try again later.")
    return None


def notify(title, body, urgent=False, run=subprocess.run):
    """Tell the desktop user. Does nothing on servers and never fails."""
    user = os.environ.get("HEAP_NOTIFY_USER")
    program = os.environ.get("HEAP_NOTIFY_SEND")
    if not user or not program:
        return
    try:
        import pwd
        bus = "/run/user/%d/bus" % pwd.getpwnam(user).pw_uid
        if not os.path.exists(bus):
            return
        run(["runuser", "-u", user, "--", "env", "DBUS_SESSION_BUS_ADDRESS=unix:path=" + bus,
             program, "-a", "HeapOS", "-u", "critical" if urgent else "normal", title, body],
            timeout=15, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as error:  # a notification must never turn a good update into a failed one
        print("Could not show a notification:", error, flush=True)


def stream(argv):
    """Run a command, pass its output to the journal, return (status, last line)."""
    last = ""
    try:
        with subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              stdin=subprocess.DEVNULL, text=True, errors="replace") as process:
            for line in process.stdout:
                print(line, end="", flush=True)
                if line.strip():
                    last = line.strip()
    except OSError as error:
        print(error, flush=True)
        return 127, str(error)
    return process.returncode, last


def uptime_seconds():
    try:
        return float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return float(MIN_UPTIME)


def main():
    if os.path.exists(os.environ.get("HEAP_HOLD", "/etc/heap/local/hold-updates")):
        print("Not updating now: paused after a rollback, update by hand to resume.", flush=True)
        return 0
    status = load_status()
    now = int(time.time())
    status.setdefault("first_seen", now)
    if status.get("result") == "running":   # only one of these runs at a time
        status["result"] = "interrupted"
    save_status(status)
    on_battery, capacity = power()
    go, why = decide(status, now, uptime_seconds(), on_battery, capacity)
    if not go:
        print("Not updating now:", why, flush=True)
        return 0
    if not wait_online():
        print("Not updating now: offline, will try again in an hour.", flush=True)
        return 0

    previous = dict(status)
    status.update(last_attempt=now, result="running")
    save_status(status)
    before = system_state()
    helper = os.environ.get("HEAP_HELPER", "/usr/bin/heap-helper" if FEDORA else "/run/current-system/sw/bin/heap-helper")
    code, last = stream(["systemd-inhibit", "--what=sleep", "--who=HeapOS",
                         "--why=Installing updates", helper, "security"])
    result = outcome(code, before, system_state())

    if result == "failed" and not online():
        previous["first_seen"] = status["first_seen"]
        save_status(previous)
        print("The connection dropped during the update, will try again in an hour.", flush=True)
        return 0

    done = int(time.time())
    restart = needs_restart()
    status.update(result=result, time=done, restart_needed=restart,
                  detail="" if result in ("updated", "current") else last)
    if result != "failed":
        status["last_success"] = done
    told = message(result, restart)
    if told:
        # one failure notice a day is enough
        if result != "failed" or done - status.get("failure_told", 0) >= 24 * HOUR:
            notify(*told, urgent=result != "updated")
            if result == "failed":
                status["failure_told"] = done
    save_status(status)
    print("Update result:", result, flush=True)
    return 1 if result in ("failed", "partial") else 0


if __name__ == "__main__":
    sys.exit(main())
