#!/usr/bin/env python3
"""Writes apps/launcher/heaplauncher/settings_index.py: every setting, for the search panel.

The options come from apps/settings/options.py; the entries below are the settings of the older pages.
Run after changing either (tests/launcher_semantic_test.py checks that it was done).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "apps", "settings"))
import options  # noqa: E402

# (key, title, page title, page, keywords)
OLDER = [
    ("adblock", "Block ads and trackers", "Ad Blocker", "adblock", ("ad blocker", "adblock", "ads", "tracking", "malware", "dns")),
    ("wallpaper", "Wallpaper", "Appearance", "appearance", ("background", "picture", "desktop picture")),
    ("accent", "Accent colour", "Appearance", "appearance", ("color", "highlight", "blue", "theme colour")),
    ("dark-mode", "Dark or light appearance", "Appearance", "appearance", ("dark mode", "night", "light mode")),
    ("clock24", "24-hour time", "Dock & Control Center", "dock", ("am pm", "12 hour", "clock format")),
    ("clock-date", "Show the date in the bar", "Dock & Control Center", "dock", ("date", "calendar")),
    ("clock-seconds", "Show seconds", "Dock & Control Center", "dock", ("seconds", "clock")),
    ("now-playing", "Now playing in the bar", "Dock & Control Center", "dock", ("music", "player", "media")),
    ("battery-percent", "Battery percentage", "Dock & Control Center", "dock", ("battery", "charge")),
    ("control-center", "Control Center controls", "Dock & Control Center", "dock",
     ("rearrange", "add controls", "edit controls", "quick settings")),
    ("natural-scroll", "Natural scrolling", "Keyboard", "keyboard", ("scroll direction", "trackpad", "mouse")),
    ("keyboard-layout", "Keyboard layout", "Keyboard", "keyboard", ("language", "input source")),
    ("night-time", "Time zone", "Time zone", "timezone", ("city", "clock", "region")),
    ("resolution", "Screen resolution and scale", "Displays", "displays", ("scaling", "retina", "refresh rate")),
    ("wifi-networks", "Wi-Fi networks", "Network", "network", ("join", "wireless", "hotspot")),
    ("output-device", "Sound output", "Sound", "sound", ("speakers", "headphones", "volume")),
    ("pair", "Pair a Bluetooth device", "Bluetooth", "bluetooth", ("headphones", "mouse", "keyboard")),
    ("extra-drivers", "Drivers and firmware", "Drivers", "drivers", ("wifi driver", "nvidia", "non-free", "firmware")),
    ("check-updates", "Check for updates", "Updates", "updates", ("software update", "update apps", "install updates")),
    ("upgrade", "Upgrade the system", "Updates", "updates", ("upgrade everything", "system update", "new version")),
    ("auto-updates", "Automatic updates", "Updates", "updates", ("security patches", "background updates")),
    ("rollback", "Go back to the previous version", "Updates", "updates", ("undo update", "restore", "roll back")),
    ("about", "About this computer", "About", "about", ("version", "specs", "serial", "processor", "memory")),
    ("storage", "Storage", "Storage", "storage", ("disk space", "free space", "empty trash", "clean up")),
    ("default-browser", "Default web browser", "Default Apps", "defaults", ("open links with", "browser")),
    ("default-apps", "Default apps", "Default Apps", "defaults", ("open with", "file types", "associations")),
]


def entries():
    return OLDER + options.search_entries()


def render():
    lines = ['"""Every setting, for the search panel. Written by scripts/gen-settings-index.py: do not edit."""',
             "", "# (key, title, page title, page, keywords)", "ENTRIES = ["]
    for entry in entries():
        lines.append("    %r," % (tuple(entry[:4]) + (tuple(entry[4]),),))
    lines.append("]")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    target = os.path.join(ROOT, "apps", "launcher", "heaplauncher", "settings_index.py")
    with open(target, "w", encoding="utf-8") as handle:
        handle.write(render())
