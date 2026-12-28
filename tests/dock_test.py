"""The dock. Run: python3 -m unittest tests.dock_test"""
import json
import os
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
for folder in ("dock", "settings"):
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "apps", folder))

import controls  # noqa: E402
import docklib  # noqa: E402
import settingslib  # noqa: E402


def window(cls, address, history, title="w"):
    return {"class": cls, "address": address, "focusHistoryID": history, "title": title, "mapped": True}


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        self.env = {"HOME": self.root, "XDG_DATA_DIRS": os.path.join(self.root, "share")}
        self.put("share/applications/claude.desktop",
                 "[Desktop Entry]\nName=Claude\nIcon=heap-claude\nExec=/x/chromium --app=https://claude.ai\n"
                 "StartupWMClass=chrome-claude.ai__-Default\n")
        self.put("share/applications/org.gnome.Nautilus.desktop", "[Desktop Entry]\nName=Files\nExec=nautilus\n")

    def put(self, name, text):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)


class Windows(Base):
    def setUp(self):
        super().setUp()
        self.apps = docklib.Apps(self.env)

    def test_windows_are_matched_to_apps_newest_first(self):
        groups = docklib.group_windows(
            [window("chrome-claude.ai__-Default", "0x2", 3), window("chrome-claude.ai__-Default", "0x1", 1),
             window("org.gnome.Nautilus", "0x3", 0), window("nm-applet", "0x4", 2), window("mystery", "0x5", 4)],
            self.apps)
        self.assertEqual([w["address"] for w in groups["claude"]], ["0x1", "0x2"])
        self.assertEqual(sorted(groups), ["claude", "mystery", "org.gnome.Nautilus"])
        self.assertEqual(docklib.focused_app(groups), "org.gnome.Nautilus")
        self.assertEqual(docklib.switch_order(groups), ["org.gnome.Nautilus", "claude", "mystery"])

    def test_only_what_is_open_in_the_order_it_appeared(self):
        seen = []
        groups = docklib.group_windows([window("zeta", "0x1", 0)], self.apps)
        self.assertEqual(docklib.dock_items(groups, seen), ["zeta"])
        groups = docklib.group_windows([window("zeta", "0x1", 1), window("alpha", "0x2", 0)], self.apps)
        self.assertEqual(docklib.dock_items(groups, seen), ["zeta", "alpha"])
        self.assertEqual(docklib.dock_items({}, seen), [])

    def test_names_for_the_bar(self):
        self.assertEqual(self.apps.name("claude"), "claude")
        self.assertEqual(self.apps.name("org.gnome.Ptyxis"), "terminal")
        self.assertEqual(self.apps.name("org.example.paint"), "paint")
        self.assertEqual(self.apps.name("chrome-www.example.com__-Default"), "example.com")
        self.assertEqual(self.apps.name("mystery"), "mystery")

    def test_names_are_short_and_lower_case(self):
        self.assertEqual(docklib.simple_name("x", "Firefox Developer Edition"), "firefox")
        self.assertEqual(docklib.simple_name("firefox-devedition", "Firefox Developer Edition"), "firefox-dev")
        self.assertEqual(docklib.simple_name("x", "Visual Studio Code (Insiders)"), "visual studio code")
        self.assertEqual(docklib.simple_name("x", "GNOME Maps"), "maps")
        self.assertEqual(docklib.simple_name("org.gnome.TextEditor", "Text Editor"), "textedit")

    def test_desktop_files_get_the_same_names(self):
        import names
        text = "[Desktop Entry]\nName=Text Editor\nName[ro]=Editor de text\nExec=x\n[Desktop Action new]\nName=New Window\n"
        self.assertEqual(names.rename(text, "org.gnome.TextEditor"),
                         "[Desktop Entry]\nKeywords=Text Editor;\nComment=Text Editor\nName=textedit\nExec=x\n[Desktop Action new]\nName=New Window\n")

    def test_dots_raising_and_cycling(self):
        windows = [window("a", "0x1", 0), window("a", "0x2", 5), window("a", "0x3", 2)]
        self.assertEqual(docklib.dots(windows), 3)
        self.assertEqual(docklib.dots(windows * 3), 4)
        self.assertEqual(docklib.raise_order(windows), ["0x2", "0x3", "0x1"])
        self.assertEqual(docklib.next_window(windows), "0x2")
        self.assertIsNone(docklib.next_window(windows[:1]))
        self.assertEqual(docklib.step(0, -1, 3), 2)
        self.assertEqual(docklib.numbered(["a", "b"], 2), "b")
        self.assertIsNone(docklib.numbered(["a", "b"], 3))
        self.assertIsNone(docklib.numbered([], 1))

class Words(unittest.TestCase):
    def test_times_and_scrolling(self):
        self.assertEqual(docklib.clock_time(83_000_000), "1:23")
        self.assertEqual(docklib.clock_time(3_723_000_000), "1:02:03")
        self.assertEqual(docklib.marquee_offset(10, 100, 150), 0)
        self.assertEqual(docklib.marquee_offset(1, 300, 150), 0)  # waits before moving
        self.assertEqual(docklib.marquee_offset(3, 300, 150), 30)


class Status(Base):
    def test_network_lists(self):
        found = docklib.parse_wifi(" :40:WPA2:Home\n*:80:WPA2:Home\n :90::Cafe\\: free\n :10:WPA2:\n")
        self.assertEqual([(n["ssid"], n["active"], n["secure"]) for n in found],
                         [("Home", True, True), ("Cafe: free", False, False)])
        self.assertEqual(docklib.parse_saved_wifi("Home:802-11-wireless\nvpn1:vpn\nCafe\\: free:802-11-wireless\n"),
                         {"Home", "Cafe: free"})
        self.assertTrue(docklib.parse_wifi(" :50:WPA2 802.1X:Uni\n")[0]["enterprise"])
        self.assertEqual(docklib.parse_devices("loopback:connected (externally):lo\nwifi:connected:Home\n"),
                         ("wifi", "Home"))
        self.assertEqual(docklib.parse_devices("wifi:disconnected:\n"), (None, ""))

    def test_volume(self):
        self.assertEqual(docklib.parse_volume("Volume: 0.45 [MUTED]\n"), (0.45, True))
        self.assertIsNone(docklib.parse_volume("error"))
        self.assertEqual(docklib.volume_icon(0.9, False), "audio-volume-high-symbolic")
        self.assertTrue(docklib.sound_event("Event 'change' on sink #52"))
        self.assertFalse(docklib.sound_event("Event 'change' on sink-input #52"))
        self.assertFalse(docklib.sound_event("Event 'new' on client #7"))

    def test_battery_and_lights(self):
        for name, text in (("BAT0/type", "Battery"), ("BAT0/capacity", "55"), ("BAT0/status", "Discharging"),
                           ("BAT0/charge_now", "3000"), ("BAT0/charge_full", "6000"),
                           ("BAT0/current_now", "1500"), ("hid/type", "Battery"), ("hid/scope", "Device"),
                           ("hid/capacity", "3")):
            self.put("power/" + name, text + "\n")
        state = docklib.battery(os.path.join(self.root, "power"))
        self.assertEqual((state["percent"], state["seconds"]), (55, 7200))
        self.assertEqual(docklib.battery_text(state), "On battery, 2 h 00 min left")
        self.put("leds/smc::kbd_backlight/brightness", "51")
        self.put("leds/smc::kbd_backlight/max_brightness", "255")
        self.assertEqual(docklib.light(os.path.join(self.root, "leds"), "*kbd_backlight*"),
                         ("smc::kbd_backlight", 0.2))

    def test_clock_reads_like_a_mac(self):
        def at(hour, minute, **changes):
            when = time.struct_time((2026, 12, 7, hour, minute, 9, 0, 341, 0))
            return docklib.clock_text(when, dict(docklib.PREFS, **changes))

        self.assertEqual(at(18, 41), "Mon Dec 7  6:41 PM")
        self.assertEqual(at(0, 5, date=False), "12:05 AM")
        self.assertEqual(at(12, 0, date=False), "12:00 PM")
        self.assertEqual(at(9, 3, date=False, seconds=True), "9:03:09 AM")
        self.assertEqual(at(18, 41, date=False, clock24=True), "18:41")
        when = time.struct_time((2026, 12, 7, 0, 5, 9, 0, 341, 0))
        self.assertEqual(os.path.basename(docklib.recording_path("/h", when)),
                         "Screen Recording 2026-12-07 at 12.05.09 AM.mp4")

    def test_vpns(self):
        listing = "Home:802-11-wireless:yes\nwork:vpn:no\nwg0:wireguard:yes\n"
        self.assertEqual(docklib.vpn_connections(listing), [("wg0", True), ("work", False)])

    def test_choices_are_kept_and_shared_with_settings(self):
        path = os.path.join(self.root, "heap", "dock.json")
        self.assertEqual(docklib.load_prefs(path), dict(docklib.PREFS, controls=None))
        self.assertEqual(settingslib.DOCK_DEFAULTS, docklib.PREFS)
        settingslib.write_dock(path, "clock24", True)
        docklib.save_prefs(path, {"controls": controls.default_layout()})
        found = docklib.load_prefs(path)
        self.assertTrue(found["clock24"])
        self.assertEqual(found["controls"], controls.default_layout())
        settingslib.write_dock(path, "controls", None)
        self.assertIsNone(docklib.load_prefs(path)["controls"])
        self.assertTrue(docklib.load_prefs(path)["clock24"])
        self.put("heap/dock.json", "not json")
        self.assertEqual(docklib.load_prefs(path), dict(docklib.PREFS, controls=None))
        self.put("heap/dock.json", json.dumps({"date": "yes"}))
        self.assertTrue(docklib.load_prefs(path)["date"])


class Controls(unittest.TestCase):
    def names(self, layout):
        return [name for name, _size in layout["shown"]]

    def test_every_control_is_somewhere(self):
        layout = controls.default_layout()
        self.assertEqual(sorted(self.names(layout) + layout["hidden"]), sorted(controls.BY_ID))
        for control in controls.CATALOG:
            self.assertIn(control.size, control.sizes)

    def test_a_saved_layout_is_tidied(self):
        saved = {"shown": [["mic", 4], ["wifi", 9], ["gone", 1], ["wifi", 1], "junk"], "hidden": ["sound", 7]}
        layout = controls.clean_layout(saved)
        self.assertEqual(layout["shown"][:2], [["mic", 4], ["wifi", 2]])
        self.assertIn("sound", layout["hidden"])
        self.assertEqual(sorted(self.names(layout) + layout["hidden"]), sorted(controls.BY_ID))
        self.assertEqual(controls.clean_layout("nonsense"), controls.default_layout())

    def test_packing_never_overflows_a_row(self):
        cells = controls.pack({"shown": [["wifi", 2], ["night", 1], ["focus", 2], ["display", 4]], "hidden": []})
        self.assertEqual(cells, [("wifi", 0, 0, 2), ("night", 2, 0, 1), ("focus", 0, 1, 2), ("display", 0, 2, 4)])
        self.assertEqual(controls.pack({"shown": [["wifi", 2], ["night", 1]], "hidden": []}, {"wifi"}),
                         [("night", 0, 0, 1)])

    def test_editing(self):
        layout = {"shown": [["wifi", 2], ["display", 4], ["night", 1]], "hidden": ["zoom"]}
        self.assertEqual(self.names(controls.move(layout, "night", -1, {"display"})), ["night", "display", "wifi"])
        self.assertEqual(self.names(controls.move(layout, "wifi", -1)), ["wifi", "display", "night"])
        self.assertEqual(self.names(controls.drop(layout, "night", "wifi")), ["night", "wifi", "display"])
        self.assertEqual(self.names(controls.drop(layout, "wifi", "night")), ["display", "night", "wifi"])
        removed = controls.remove(layout, "display")
        self.assertEqual(removed["hidden"], ["zoom", "display"])
        self.assertEqual(self.names(controls.add(removed, "zoom")), ["wifi", "night", "zoom"])
        self.assertEqual(controls.resize(layout, "wifi")["shown"][0], ["wifi", 1])
        self.assertEqual(controls.resize(layout, "display")["shown"][1], ["display", 4])
        self.assertEqual(self.names(layout), ["wifi", "display", "night"])  # the original is left alone


class Session(unittest.TestCase):
    def test_what_was_open_comes_back(self):
        import session
        groups = {"firefox": [window("firefox", "0x1", 3), window("firefox", "0x2", 0)],
                  "org.gnome.Nautilus": [dict(window("n", "0x3", 1), workspace={"id": 2}, at=[1, 2], size=[3, 4]),
                                         window("n", "0x4", 2)],
                  "unknown": [window("u", "0x5", 4)]}
        saved = session.snapshot(groups, lambda a: a != "unknown")
        self.assertEqual(saved[-1]["app"], "firefox")  # used last, so opened on top
        self.assertEqual(saved[-2], {"app": "org.gnome.Nautilus", "workspace": 2, "at": [1, 2], "size": [3, 4]})
        started = session.launches(saved, lambda a: True)
        self.assertEqual(sorted(started), ["firefox", "org.gnome.Nautilus", "org.gnome.Nautilus"])
        placing = session.Placing(saved)
        self.assertEqual(len(placing.match(groups)), 4)
        self.assertEqual(placing.match(groups), [])

    def test_saved_whole_and_started_once_a_login(self):
        import session
        with tempfile.TemporaryDirectory() as root:
            file = session.path({"HOME": root})
            session.save(file, [{"app": "code"}])
            self.assertEqual(session.load(file), [{"app": "code"}])
            env = {"XDG_RUNTIME_DIR": root, "HYPRLAND_INSTANCE_SIGNATURE": "one"}
            self.assertTrue(session.first_start(env))
            self.assertFalse(session.first_start(env))
            self.assertTrue(session.first_start(dict(env, HYPRLAND_INSTANCE_SIGNATURE="two")))


if __name__ == "__main__":
    unittest.main()


class NotesTest(unittest.TestCase):
    def test_history_newest_first(self):
        import notes
        text = json.dumps({"type": "aa{sv}", "data": [[
            {"id": {"type": "u", "data": 1}, "summary": {"type": "s", "data": "Old"}, "body": {"type": "s", "data": ""}, "app-name": {"type": "s", "data": "x"}},
            {"id": {"type": "u", "data": 3}, "summary": {"type": "s", "data": "New"}, "body": {"type": "s", "data": "hello"}, "app-name": {"type": "s", "data": "y"}},
            {"id": {"type": "u", "data": 2}, "summary": {"type": "s", "data": ""}, "body": {"type": "s", "data": ""}}]]})
        got = notes.parse_history(text)
        self.assertEqual([n["summary"] for n in got], ["New", "Old"])
        self.assertEqual(notes.parse_history("not json"), [])

    def test_history_plain_text(self):
        import notes
        text = "Notification 2: Test one\n  App name: notify-send\n  Urgency: normal\nNotification 1: Updates installed\n  App name: HeapOS\n  Urgency: normal\n"
        got = notes.parse_history(text)
        self.assertEqual([(n["summary"], n["app"]) for n in got], [("Test one", "notify-send"), ("Updates installed", "HeapOS")])
