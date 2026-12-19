"""Display-free tests for the first-boot guide, the automatic updates and the server menu.

Run: python3 -m unittest tests/welcome_test.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "apps" / "welcome"))
sys.dont_write_bytecode = True

import autoupdate  # noqa: E402
import logic  # noqa: E402

HOUR = 3600
DAY = 24 * HOUR


class Temp(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)


class FirstRun(Temp):
    def test_marker(self):
        self.assertFalse(logic.is_done(self.tmp))
        self.assertIsNone(logic.mark_done(self.tmp))
        self.assertTrue(logic.is_done(self.tmp))
        self.assertEqual(logic.marker(self.tmp), self.tmp / ".config/heap/welcome-done")

    def test_if_first_run_exits_silently_before_loading_gtk(self):
        logic.mark_done(self.tmp)
        done = subprocess.run(
            [sys.executable, "-B", str(ROOT / "apps/welcome/main.py"), "--if-first-run"],
            env={**os.environ, "HOME": str(self.tmp)}, capture_output=True, text=True, timeout=30)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))


class Look(Temp):
    def test_theme_defaults_system_then_user(self):
        system = self.tmp / "system.json"
        self.assertEqual(logic.read_theme(self.tmp, system), ("#0A84FF", "dark"))
        system.write_text(json.dumps({"accent": "#112233", "mode": "light", "wallpaper": None}))
        self.assertEqual(logic.read_theme(self.tmp, system), ("#112233", "light"))
        user = self.tmp / ".config/heap/theme.json"
        user.parent.mkdir(parents=True)
        user.write_text(json.dumps({"accent": "nonsense", "mode": "dark"}))
        self.assertEqual(logic.read_theme(self.tmp, system), ("#112233", "dark"))
        user.write_text("{broken")
        self.assertEqual(logic.read_theme(self.tmp, system), ("#112233", "light"))

    def test_text_colour_and_presets(self):
        self.assertEqual(logic.text_on("#0A84FF"), "#000000")
        self.assertEqual(logic.text_on("#1a237e"), "#ffffff")
        self.assertEqual(logic.ACCENTS[0][0], "#0A84FF")
        self.assertTrue(all(logic.valid_hex(value) for value, _ in logic.ACCENTS))


class Network(unittest.TestCase):
    def test_terse_escapes(self):
        self.assertEqual(logic.split_terse(r"a\:b:c\\d:"), ["a:b", "c\\d", ""])

    def test_wifi_list(self):
        output = "\n".join([
            " :40:WPA2:Home", " :90:WPA2:Home", "*:55:WPA2 802.1X:Work", " :70::Cafe\\: free",
            " :60:--:Open", " :99:WPA2:", "junk"])
        found = logic.parse_wifi(output)
        self.assertEqual([n["ssid"] for n in found], ["Work", "Home", "Cafe: free", "Open"])
        self.assertTrue(found[0]["in_use"])
        self.assertEqual(found[1]["signal"], 90)
        self.assertEqual(found[3]["security"], "")
        self.assertTrue(logic.is_enterprise(found[0]))
        self.assertFalse(logic.is_enterprise(found[1]))

    def test_devices_saved_and_errors(self):
        self.assertTrue(logic.has_wifi("ethernet\nwifi\nloopback\n"))
        self.assertFalse(logic.has_wifi("ethernet\nwifi-p2p\n"))
        self.assertEqual(logic.saved_wifi("Home:802-11-wireless\nWired:802-3-ethernet\n"), {"Home"})
        self.assertIn("password", logic.wifi_error(
            "Error: Connection activation failed: Secrets were required, but not provided."))
        self.assertIn("range", logic.wifi_error("Error: No network with SSID 'x' found."))
        self.assertIn("something odd", logic.wifi_error("Error: something odd"))


class Changes(Temp):
    def test_installed_and_auto_update(self):
        packages = self.tmp / "packages.json"
        self.assertEqual(logic.installed_packages(packages), set())
        packages.write_text('["gimp"]')
        self.assertEqual(logic.installed_packages(packages), {"gimp"})
        machine = self.tmp / "machine.json"
        self.assertTrue(logic.auto_update_enabled(machine))
        machine.write_text('{"autoUpdate": false}')
        self.assertFalse(logic.auto_update_enabled(machine))
        machine.write_text('{"user": "x"}')
        self.assertTrue(logic.auto_update_enabled(machine))

    def test_helper_command_and_errors(self):
        argv = logic.helper_argv(["install", "gimp"], which=lambda _n: None, exists=lambda _p: True)
        self.assertEqual(argv, ["/run/wrappers/bin/pkexec", "heap-helper", "install", "gimp"])
        self.assertIn("closed", logic.helper_error(126, ""))
        self.assertIn("password", logic.helper_error(127, ""))
        self.assertIn("No package called x", logic.helper_error(2, "No package called x"))

    def test_quick_pick_apps_are_not_preinstalled(self):
        preinstalled = (ROOT / "modules/apps.nix").read_text()
        words = set(re.findall(r"[A-Za-z0-9_-]+", preinstalled))
        for attribute, _name, _what in logic.APPS:
            self.assertNotIn(attribute, words)


class Shortcuts(unittest.TestCase):
    """The guide must show what desktop/hyprland.lua really binds."""

    NAMES = {"SPACE": "Space", "CTRL": "Ctrl", "comma": ",", "Escape": "Esc", "TAB": "Tab", "grave": "`",
             "mouse:272": "Left drag", "mouse:273": "Right drag"}

    def setUp(self):
        self.lua = (ROOT / "desktop/hyprland.lua").read_text()

    def keys(self, combo, has_super):
        parts = [p.strip() for p in combo.split("+") if p.strip()]
        keys = [self.NAMES.get(p, "Shift" if p == "SHIFT" else p) for p in parts]
        return tuple((["Super"] if has_super else []) + keys)

    def listed(self):
        return {tuple(keys): text for _group, entries in logic.SHORTCUTS for keys, text in entries}

    def test_every_binding_is_shown(self):
        bound = set()
        for combo in re.findall(r'(?:run|hl\.bind)\(m \.\. " \+ ([^"]+)",', self.lua):
            bound.add(("Super",) if combo == "SUPER_L" else self.keys(combo, True))
        bound |= {self.keys(k, False) for k in re.findall(r'run\("([^"]+)",', self.lua)
                  if not k.startswith("XF86")}
        # the app switcher is bound in one loop for Alt and Super
        self.assertIn('for _, mod in ipairs({ "ALT", m }) do', self.lua)
        switcher = {self.keys(k, False) for k in re.findall(r'run\(mod \.\. " \+ ([^"]+)",', self.lua)}
        self.assertEqual(switcher, {("Tab",), ("Shift", "Tab"), ("`",)})
        listed = set(self.listed())
        same_as_space = ("Super", "A")
        # Super+1..9 are bound in a loop
        self.assertIn('run(m .. " + " .. i, dock("open-number " .. i))', self.lua)
        described = {("Fn", "F1 to F12"), ("Alt", "Tab"), ("Alt", "`"), ("Super", "1 to 9"),
                     ("Ctrl", "W")}  # Ctrl+W is the apps' own key
        self.assertEqual(bound - {same_as_space}, listed - described)
        self.assertIn(same_as_space, bound)
        self.assertIn('"ALT + F4"', self.lua)
        self.assertNotIn("workspace =", self.lua)

    def test_commands_behind_the_keys(self):
        for combo, program in (("SPACE", "heap-launcher"), ("A", "heap-launcher"),
                               ("T", "uwsm app -- ptyxis"), ("E", "uwsm app -- nautilus"),
                               ("S", "uwsm app -- heap-store"), ("comma", "uwsm app -- heap-settings"),
                               ("Escape", "heap-power"), ("SHIFT + V", "heap-clipboard"),
                               ("SHIFT + S", "heap-screenshot area")):
            self.assertIn('run(m .. " + %s", "%s")' % (combo, program), self.lua)


class UpdateDecisions(Temp):
    NOW = 2_000_000_000

    def decide(self, status, uptime=HOUR, on_battery=False, capacity=None):
        return autoupdate.decide(status, self.NOW, uptime, on_battery, capacity)[0]

    def test_once_a_day_and_retry_after_failure(self):
        self.assertTrue(self.decide({}))
        self.assertFalse(self.decide({"last_attempt": self.NOW - 19 * HOUR, "result": "current"}))
        self.assertTrue(self.decide({"last_attempt": self.NOW - 21 * HOUR, "result": "current"}))
        for result in ("failed", "running", "interrupted"):
            self.assertFalse(self.decide({"last_attempt": self.NOW - 5 * HOUR, "result": result}))
            self.assertTrue(self.decide({"last_attempt": self.NOW - 7 * HOUR, "result": result}))
        # the clock went backwards: do not wait for the old time to come round again
        self.assertTrue(self.decide({"last_attempt": self.NOW + DAY, "result": "current"}))

    def test_uptime_and_battery(self):
        self.assertFalse(self.decide({}, uptime=60))
        self.assertFalse(self.decide({"first_seen": self.NOW}, on_battery=True, capacity=90))
        old = {"last_success": self.NOW - 8 * DAY}
        self.assertTrue(self.decide(old, on_battery=True, capacity=90))
        self.assertFalse(self.decide(old, on_battery=True, capacity=20))
        self.assertTrue(self.decide({"first_seen": self.NOW - 8 * DAY}, on_battery=True, capacity=80))

    def supply(self, name, **files):
        folder = self.tmp / name
        folder.mkdir()
        for key, value in files.items():
            (folder / key).write_text(value + "\n")

    def test_power(self):
        self.assertEqual(autoupdate.power(self.tmp / "none"), (False, None))
        self.supply("AC", type="Mains", online="0")
        self.supply("BAT0", type="Battery", status="Discharging", capacity="63")
        self.supply("mouse", type="Battery", status="Discharging", capacity="5", scope="Device")
        self.assertEqual(autoupdate.power(self.tmp), (True, 63))
        (self.tmp / "AC/online").write_text("1\n")
        self.assertEqual(autoupdate.power(self.tmp), (False, 63))

    def test_restart_needed(self):
        for name in ("old", "new"):
            (self.tmp / name).write_text(name)
        for system in ("booted", "current"):
            (self.tmp / system).mkdir()
            for part in ("kernel", "initrd", "kernel-modules"):
                (self.tmp / system / part).symlink_to(self.tmp / "old")
        booted, current = self.tmp / "booted", self.tmp / "current"
        self.assertFalse(autoupdate.needs_restart(booted, current))
        (current / "kernel").unlink()
        (current / "kernel").symlink_to(self.tmp / "new")
        self.assertTrue(autoupdate.needs_restart(booted, current))

    def test_outcomes_and_messages(self):
        self.assertEqual(autoupdate.outcome(0, "a", "b"), "updated")
        self.assertEqual(autoupdate.outcome(0, "a", "a"), "current")
        self.assertEqual(autoupdate.outcome(1, "a", "b"), "partial")
        self.assertEqual(autoupdate.outcome(1, "a", "a"), "failed")
        self.assertIsNone(autoupdate.message("current", False))
        self.assertIn("Restart", autoupdate.message("updated", True)[1])
        self.assertIn("boot menu", autoupdate.message("partial", False)[1])

    def test_notify_does_nothing_on_servers(self):
        calls = []
        with mock.patch.dict(os.environ, {}, clear=True):
            autoupdate.notify("a", "b", run=lambda *a, **k: calls.append(a))
        self.assertEqual(calls, [])

    def test_stream(self):
        code, last = autoupdate.stream([sys.executable, "-c", "print('one'); print('two'); exit(3)"])
        self.assertEqual((code, last), (3, "two"))
        self.assertEqual(autoupdate.stream([str(self.tmp / "missing")])[0], 127)


class UpdateRun(Temp):
    """main() from start to finish with the system calls replaced."""

    def run_main(self, code=0, paths=("/a", "/b"), online=True, before=None):
        status = self.tmp / "status.json"
        if before is not None:
            status.write_text(json.dumps(before))
        systems = iter(paths)
        told = []
        ran = []

        def stream(argv):
            ran.append(argv)
            return code, "last line"

        with mock.patch.multiple(
                autoupdate, STATUS_PATH=str(status), stream=stream,
                power=lambda: (False, None), uptime_seconds=lambda: float(HOUR),
                wait_online=lambda: online, online=lambda: online, needs_restart=lambda: False,
                notify=lambda title, body, urgent=False: told.append(title)), \
                mock.patch.object(autoupdate.os.path, "realpath", lambda _p: next(systems)):
            exit_code = autoupdate.main()
        return exit_code, autoupdate.load_status(status), told, ran

    def test_successful_update(self):
        code, status, told, ran = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(status["result"], "updated")
        self.assertIn("last_success", status)
        self.assertEqual(told, ["Updates installed"])
        self.assertEqual(ran[0][0], "systemd-inhibit")
        self.assertEqual(ran[0][-2:], ["/run/current-system/sw/bin/heap-helper", "security"])
        self.assertIn("Updates were installed", logic.update_summary(status))

    def test_failure_is_reported_once_a_day(self):
        code, status, told, _ran = self.run_main(code=1, paths=("/a", "/a"))
        self.assertEqual((code, status["result"], status["detail"]), (1, "failed", "last line"))
        self.assertEqual(told, ["Updates could not be installed"])
        status["last_attempt"] -= 7 * HOUR
        _code, status, told, _ran = self.run_main(code=1, paths=("/a", "/a"), before=status)
        self.assertEqual(told, [])

    def test_offline_waits_without_recording_a_failure(self):
        code, status, told, ran = self.run_main(online=False)
        self.assertEqual((code, told, ran), (0, [], []))
        self.assertNotIn("last_attempt", status)

    def test_interrupted_run_is_noticed(self):
        before = {"result": "running", "last_attempt": int(autoupdate.time.time()) - HOUR}
        _code, status, _told, ran = self.run_main(before=before)
        self.assertEqual((status["result"], ran), ("interrupted", []))
        self.assertIn("interrupted", logic.update_summary(status))


@unittest.skipUnless(shutil.which("bash") and shutil.which("jq") and shutil.which("ssh-keygen"),
                     "needs bash, jq and ssh-keygen")
class ServerMenu(Temp):
    """scripts/firstboot-server.sh with the system commands replaced by stand-ins."""

    def setUp(self):
        super().setUp()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.log = self.tmp / "calls"
        for name, body in {
            "ip": 'echo "1.1.1.1 via 10.0.0.1 dev eth0 src 10.0.0.5 uid 1000"',
            "timedatectl": 'if [ "$1" = show ]; then echo Europe/Bucharest; else '
                           "printf '%s\\n' Europe/Bucharest America/New_York; fi",
            "tailscale": 'echo \'{"BackendState":"NeedsLogin"}\'',
            "timeout": 'shift; exec "$@"',
            "nmtui": "exit 0",
            "sudo": 'echo "sudo $*" >> "%s"' % self.log,
        }.items():
            path = self.bin / name
            path.write_text("#!/bin/sh\n" + body + "\n")
            path.chmod(0o755)

    def menu(self, typed, *args):
        done = subprocess.run(
            ["bash", "-euo", "pipefail", str(ROOT / "scripts/firstboot-server.sh"), *args],
            input=typed, capture_output=True, text=True, timeout=60,
            env={"PATH": "%s:%s" % (self.bin, os.environ["PATH"]), "HOME": str(self.home)})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(done.stderr, "")
        return done.stdout

    def marker(self):
        return self.home / ".config/heap/welcome-done"

    def test_status_and_close_for_now(self):
        out = self.menu("q\n", "--login")
        for text in ("10.0.0.5", "Europe/Bucharest", "not signed in", "Automatic updates   on"):
            self.assertIn(text, out)
        self.assertFalse(self.marker().exists())

    def test_done_stops_the_sign_in_menu(self):
        self.menu("d\n")
        self.assertTrue(self.marker().exists())
        self.assertEqual(self.menu("", "--login"), "")

    def test_end_of_input_closes_cleanly(self):
        self.menu("")
        self.menu("2\n")
        self.menu("4\n")
        self.menu("5\n")

    def test_timezone(self):
        out = self.menu("2\nnew york\n1\n\nq\n")
        self.assertIn("America/New_York", out)
        self.assertEqual(self.log.read_text(), "sudo heap-helper set timeZone America/New_York\n")
        self.assertIn("No timezone matches", self.menu("2\nnowhere\n\nq\n"))

    def test_updates_and_tailscale(self):
        self.menu("5\n1\n\n3\n\nq\n")
        self.assertEqual(self.log.read_text(),
                         "sudo heap-helper set autoUpdate false\nsudo tailscale up --qr\n")

    def test_paste_ssh_key_once(self):
        key = self.tmp / "key"
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "me@laptop", "-f", str(key)],
                       check=True)
        public = key.with_suffix(".pub").read_text().strip()
        out = self.menu("4\n2\n%s\n\nq\n" % public)
        self.assertIn("Added:", out)
        self.assertIn("ssh ", out)
        authorized = self.home / ".ssh/authorized_keys"
        self.assertEqual(authorized.read_text(), public + "\n")
        self.assertEqual(authorized.stat().st_mode & 0o777, 0o600)
        self.assertIn("already there", self.menu("4\n2\n%s\n\nq\n" % public))
        self.assertEqual(authorized.read_text(), public + "\n")
        self.assertIn("ignored", self.menu("4\n2\nnot a key\n\nq\n"))


if __name__ == "__main__":
    unittest.main()
