"""Everything heap-welcome knows that needs no display."""
import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

DEFAULT_ACCENT = "#0A84FF"

ACCENTS = [
    ("#0A84FF", "Blue"), ("#BF5AF2", "Purple"), ("#FF375F", "Pink"), ("#FF453A", "Red"),
    ("#FF9F0A", "Orange"), ("#FFD60A", "Yellow"), ("#32D74B", "Green"), ("#8E8E93", "Graphite"),
]

# Kept in step with desktop/hyprland.lua by tests/welcome_test.py.
SHORTCUTS = [
    ("Open things", [
        (["Super"], "All your apps"),
        (["Super", "Space"], "Search apps and files (Super + A does the same)"),
        (["Super", "T"], "Terminal"),
        (["Super", "E"], "Files"),
        (["Super", "S"], "Software store"),
        (["Super", ","], "Settings"),
        (["Super", "Shift", "V"], "Clipboard history"),
    ]),
    ("Windows", [
        (["Super", "1 to 9"], "Go to that app on the dock; press again for its next window"),
        (["Super", "Q"], "Quit the app: all its windows close, as Cmd + Q"),
        (["Ctrl", "Q"], "Quit the app too, whichever app it is"),
        (["Ctrl", "W"], "Close the tab, or the window when the app has no tabs"),
        (["Super", "W"], "Close this window (Alt + F4 does the same)"),
        (["Super", "B"], "Open your web browser"),
        (["Super", "F"], "Full screen (Fn + F does the same)"),
        (["Super", "V"], "Switch between floating and tiled"),
        (["Alt", "Tab"], "Switch apps: hold, press Tab, let go (Super + Tab does the same)"),
        (["Alt", "`"], "Next window of the same app (Super + ` does the same)"),
        (["Super", "Left drag"], "Move a window"),
        (["Super", "Right drag"], "Resize a window"),
    ]),
    ("Screen and power", [
        (["Super", "Shift", "S"], "Screenshot of an area you drag"),
        (["Print"], "Screenshot of the whole screen"),
        (["Super", "L"], "Lock the screen"),
        (["Super", "Esc"], "Lock, log out, restart or shut down"),
        (["Fn", "F1 to F12"], "Brightness, volume, music and keyboard light"),
    ]),
]

FEDORA = os.path.exists("/usr/share/heapos/edition")  # which edition of HeapOS this is

# (package name, name, what it is). Nothing here ships with HeapOS already.
APPS = [
    ("celluloid", "Celluloid", "Video player"),
    ("thunderbird", "Thunderbird", "Email"),
    ("signal-desktop", "Signal", "Private messages"),
    ("spotify", "Spotify", "Music streaming"),
    ("obsidian", "Obsidian", "Notes kept as plain files"),
    ("bitwarden-desktop", "Bitwarden", "Password manager"),
    ("gimp", "GIMP", "Photo editing"),
    ("inkscape", "Inkscape", "Drawings and logos"),
    ("audacity", "Audacity", "Audio recording and editing"),
    ("blender", "Blender", "3D modelling and video"),
]
if FEDORA:  # Fedora's own names; what Fedora does not ship is in the store, from Flathub
    APPS = [app for app in APPS if app[0] in ("celluloid", "thunderbird", "gimp", "inkscape", "audacity", "blender")]


# ---- first run ----

def marker(home=None):
    return Path(home or Path.home()) / ".config" / "heap" / "welcome-done"


def is_done(home=None):
    return marker(home).exists()


def mark_done(home=None):
    """Remember that the guide was seen. Returns an error message or None."""
    path = marker(home)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    except OSError as error:
        return "Could not save that the guide is finished: %s" % error
    return None


# ---- look ----

def valid_hex(value):
    return isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value) is not None


def read_json(path):
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None
    return data


def read_theme(home=None, system="/etc/xdg/heap/theme.json"):
    """(accent, mode) as heap-theme would see them."""
    theme = {"accent": DEFAULT_ACCENT, "mode": "dark"}
    user = Path(home or Path.home()) / ".config" / "heap" / "theme.json"
    for path in (system, user):
        data = read_json(path)
        if not isinstance(data, dict):
            continue
        if valid_hex(data.get("accent")):
            theme["accent"] = data["accent"]
        if data.get("mode") in ("dark", "light"):
            theme["mode"] = data["mode"]
    return theme["accent"], theme["mode"]


def text_on(accent):
    """Black or white, whichever reads better on the accent colour."""
    def linear(channel):
        value = int(channel, 16) / 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    red, green, blue = (linear(accent[i:i + 2]) for i in (1, 3, 5))
    return "#000000" if 0.2126 * red + 0.7152 * green + 0.0722 * blue > 0.179 else "#ffffff"


# ---- network ----

def split_terse(line):
    """Split one line of `nmcli -t` output, where ':' and '\\' are escaped with '\\'."""
    fields, current, escaped = [], "", False
    for char in line:
        if escaped:
            current += char
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            fields.append(current)
            current = ""
        else:
            current += char
    fields.append(current)
    return fields


def parse_wifi(output):
    """Networks from `nmcli -t -f IN-USE,SIGNAL,SECURITY,SSID device wifi list`."""
    networks = {}
    for line in output.splitlines():
        fields = split_terse(line)
        if len(fields) != 4 or not fields[3]:
            continue
        in_use, signal, security, ssid = fields
        network = {"ssid": ssid, "in_use": in_use.strip() == "*",
                   "signal": int(signal) if signal.isdigit() else 0,
                   "security": "" if security == "--" else security}
        old = networks.get(ssid)
        if old is None or (network["in_use"], network["signal"]) > (old["in_use"], old["signal"]):
            networks[ssid] = network
    return sorted(networks.values(), key=lambda n: (not n["in_use"], -n["signal"], n["ssid"].lower()))


def has_wifi(device_types):
    """From `nmcli -t -f TYPE device`."""
    return "wifi" in device_types.split()


def saved_wifi(output):
    """Names from `nmcli -t -f NAME,TYPE connection show`."""
    names = set()
    for line in output.splitlines():
        fields = split_terse(line)
        if len(fields) == 2 and fields[1] == "802-11-wireless":
            names.add(fields[0])
    return names


def is_enterprise(network):
    return "802.1X" in network["security"]


def wifi_error(text):
    lowered = text.lower()
    if "secrets were required" in lowered or "password" in lowered or "802-11-wireless-security" in lowered:
        return "That password did not work. Check it and try again."
    if "no network with ssid" in lowered:
        return "That network is no longer in range."
    if "not authorized" in lowered or "insufficient privileges" in lowered:
        return "Your account is not allowed to change the network."
    if "timeout" in lowered or "timed out" in lowered:
        return "The network did not answer in time. Move closer and try again."
    last = text.strip().splitlines()[-1] if text.strip() else "no reason given"
    return "Could not connect: " + last.removeprefix("Error: ")


# ---- system changes ----

def installed_packages(path="/etc/heap/packages.json"):
    data = read_json(path)
    return {name for name in data if isinstance(name, str)} if isinstance(data, list) else set()


def auto_update_enabled(path="/etc/heap/local/machine.json"):
    data = read_json(path)
    return bool(data.get("autoUpdate", True)) if isinstance(data, dict) else True


def helper_argv(args, which=shutil.which, exists=os.path.exists):
    """pkexec must be the setuid wrapper; the real helper path selects HeapOS's password prompt."""
    pkexec = "/run/wrappers/bin/pkexec" if exists("/run/wrappers/bin/pkexec") else "pkexec"
    helper = which("heap-helper")
    return [pkexec, os.path.realpath(helper) if helper else "heap-helper", *args]


def helper_error(code, last_line):
    """Plain words for a failed `pkexec heap-helper` run."""
    if code == 126:
        return "The password prompt was closed, so nothing changed."
    if code == 127:
        return "The password was not accepted, or the change could not be started. Nothing changed."
    if last_line:
        return "That did not work, and nothing was changed. The last message was: " + last_line
    return "That did not work, and nothing was changed."


def update_summary(status):
    """One line about the last automatic update, from autoupdate's status file."""
    result, when = status.get("result"), status.get("time")
    if result == "running":
        return "An update is being installed now."
    if result == "interrupted":
        return "The last update was interrupted. It will be tried again."
    if not when:
        return "No automatic update has run yet."
    stamp = datetime.fromtimestamp(when)
    day = "%s %d at %d:%02d %s" % (stamp.strftime("%B"), stamp.day, stamp.hour % 12 or 12, stamp.minute,
                                  "PM" if stamp.hour >= 12 else "AM")
    text = {
        "updated": "Updates were installed on %s.",
        "current": "Already up to date when checked on %s.",
        "partial": "Updates were installed on %s, but something did not restart cleanly.",
        "failed": "The update on %s failed. It will be tried again.",
    }.get(result)
    if text is None:
        return "No automatic update has run yet."
    text %= day
    if status.get("restart_needed"):
        text += " Restart to finish."
    return text
