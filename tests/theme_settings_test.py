"""Display-free parts of Settings. Run: python3 -m unittest discover -s tests -p 'theme*.py'"""
import ast
import json
import os
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
SETTINGS = os.path.join(os.path.dirname(__file__), "..", "apps", "settings")
sys.path.insert(0, SETTINGS)

import options  # noqa: E402
import settingslib  # noqa: E402
import window_tools  # noqa: E402


class Pages(unittest.TestCase):
    def test_names_and_aliases(self):
        for name, _, _ in settingslib.PAGES:
            self.assertEqual(settingslib.resolve_page(name), name)
        self.assertEqual(settingslib.resolve_page(" WiFi "), "network")
        self.assertEqual(settingslib.resolve_page("theme"), "appearance")
        self.assertIsNone(settingslib.resolve_page("nope"))
        self.assertIsNone(settingslib.resolve_page(None))

    def test_every_page_has_a_class(self):
        with open(os.path.join(SETTINGS, "pages.py")) as handle:
            tree = ast.parse(handle.read())
        mapping = next(node.value for node in tree.body if isinstance(node, ast.Assign)
                       and node.targets[0].id == "PAGE_TYPES")
        # the older pages are listed in pages.py, the rest in pages_more.py: from options.py, and these four
        listed = [key.value for key in mapping.keys] + [name for name, *_ in options.PAGES] + [
            "storage", "defaults", "adblock"]
        self.assertEqual(sorted(set(listed)), sorted(page[0] for page in settingslib.PAGES))
        self.assertEqual(len(listed), len(set(listed)), "a page is listed twice")


class Drivers(unittest.TestCase):
    def test_catalog_is_complete_and_names_are_usable(self):
        groups = settingslib.driver_catalog(os.path.join(SETTINGS, "drivers.json"))
        drivers = [driver for _group, items in groups for driver in items]
        names = [driver["id"] for driver in drivers]
        self.assertEqual(len(names), len(set(names)))
        for driver in drivers:
            self.assertRegex(driver["id"], r"^[a-z0-9-]+$")  # what heap-helper accepts
            self.assertTrue(driver["name"] and driver["about"])
            self.assertEqual(sum(key in driver for key in ("kernel", "print", "scan", "option")), 1, driver)
        with open(os.path.join(SETTINGS, "..", "..", "modules", "extra-drivers.nix")) as handle:
            module = handle.read()
        for driver in drivers:
            if "option" in driver:
                self.assertIn('has "%s"' % driver["option"], module)

    def test_saved_choices_and_hardware(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "machine.json")
            with open(path, "w") as handle:
                json.dump({"drivers": ["tablet", "razer"]}, handle)
            self.assertEqual(settingslib.driver_choices(path),
                             {"nonfree": True, "nvidia": False, "drivers": ["razer", "tablet"]})
            self.assertIsNone(settingslib.driver_choices(path + ".missing"))
        output = ("00:02.0 VGA compatible controller: Intel Corporation HD 4000 (rev 09)\n"
                  "\tKernel driver in use: i915\n"
                  "02:00.0 Network controller: Broadcom BCM4331 802.11a/b/g/n (rev 02)\n"
                  "00:1f.0 ISA bridge: Intel Corporation LPC\n"
                  "\tKernel driver in use: lpc_ich\n")
        self.assertEqual(settingslib.hardware_drivers(output),
                         [("Graphics", "Intel Corporation HD 4000", "i915"),
                          ("Network", "Broadcom BCM4331 802.11a/b/g/n", None)])


class Colors(unittest.TestCase):
    def test_text_on_matches_the_theme_engine(self):
        sys.path.insert(0, os.path.join(SETTINGS, "..", "theme"))
        import themelib
        for _, color in settingslib.ACCENTS + (("", "#000000"), ("", "#ffffff"), ("", "#777777")):
            self.assertEqual(settingslib.text_on(color), themelib.on_color(color), color)


class Network(unittest.TestCase):
    def test_wifi_list(self):
        text = ("*:Home\\:5G:80:WPA2\n :Cafe:30:\n :Cafe:60:\n :::WPA2\n"
                " :Work:90:WPA2 802.1X\nbroken\n")
        networks = settingslib.parse_wifi(text)
        self.assertEqual([n["ssid"] for n in networks], ["Home:5G", "Work", "Cafe"])
        self.assertTrue(networks[0]["active"])
        self.assertEqual(networks[2]["signal"], 60)
        self.assertEqual(networks[2]["security"], "")

    def test_saved_and_summary(self):
        self.assertEqual(settingslib.saved_wifi("Home:802-11-wireless\nWired 1:802-3-ethernet\n"), {"Home"})
        self.assertEqual(settingslib.connection_summary("wifi:connected:Home\nloopback:connected (externally):lo\n"),
                         "Connected. Wi-Fi: Home")
        self.assertEqual(settingslib.connection_summary("wifi:disconnected:\n"), "Not connected")


class Devices(unittest.TestCase):
    def test_audio(self):
        data = [{"name": "out", "description": "Speakers", "mute": True,
                 "volume": {"l": {"value_percent": "40%"}, "r": {"value_percent": "45%"}}},
                {"name": "out.monitor", "description": "Monitor", "volume": {}}]
        self.assertEqual(settingslib.parse_audio_devices(json.dumps(data)),
                         [{"name": "out", "description": "Speakers", "volume": 45, "mute": True}])
        self.assertEqual(settingslib.parse_audio_devices("oops"), [])

    def test_bluetooth(self):
        self.assertEqual(settingslib.parse_bluetooth("Controller X\n\tPowered: yes\n"),
                         {"present": True, "powered": True})
        self.assertEqual(settingslib.parse_bluetooth("No default controller available\n"),
                         {"present": False, "powered": False})


class Lists(unittest.TestCase):
    def test_layouts(self):
        text = ("! model\n  pc105 Generic\n! layout\n  us              English (US)\n"
                "  ro              Romanian\n  custom          A user layout\n! variant\n  dvorak us: Dvorak\n")
        self.assertEqual(settingslib.parse_layouts(text), [("us", "English (US)"), ("ro", "Romanian")])

    def test_timezones(self):
        zones = settingslib.parse_timezones("# c\nRO\t+4426+02606\tEurope/Bucharest\nAsia/Tokyo\n")
        self.assertEqual(zones, ["Asia/Tokyo", "Europe/Bucharest", "UTC"])
        self.assertEqual(settingslib.timezone_from_link("/etc/zoneinfo/Europe/Bucharest"), "Europe/Bucharest")
        self.assertIsNone(settingslib.timezone_from_link("/somewhere"))


class Updates(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = temp.name

    def test_automatic(self):
        path = os.path.join(self.folder, "machine.json")
        self.assertTrue(settingslib.automatic_updates(path))
        for content, wanted in (('{"user": "a"}', True), ('{"autoUpdate": false}', False), ("{", None)):
            with open(path, "w") as handle:
                handle.write(content)
            self.assertEqual(settingslib.automatic_updates(path), wanted)

    def test_last_update(self):
        path = os.path.join(self.folder, "status.json")
        self.assertIsNone(settingslib.last_update(path, str))
        for content, wanted in (
                ({"first_seen": 1}, None), ([1], None),
                ({"result": "current", "time": 5}, "Everything was up to date (5)"),
                ({"result": "running", "last_attempt": 7}, "Running now (7)"),
                ({"result": "updated", "time": 9, "restart_needed": True},
                 "Updates were installed (9). Restart the computer to finish")):
            with open(path, "w") as handle:
                json.dump(content, handle)
            self.assertEqual(settingslib.last_update(path, str), wanted)

    def test_versions(self):
        self.assertIsNone(settingslib.system_versions(self.folder))
        for number in (3, 7, 9):
            os.symlink("/nowhere", os.path.join(self.folder, "system-%d-link" % number))
        os.symlink("system-7-link", os.path.join(self.folder, "system"))
        info = settingslib.system_versions(self.folder)
        self.assertEqual((info["current"], info["previous"]), (7, 3))

    def test_failures_are_plain_words(self):
        self.assertIn("closed", settingslib.helper_failure(126, "")[1])
        self.assertIn("password", settingslib.helper_failure(127, "Error: Not authorized")[1])
        self.assertIn("missing", settingslib.helper_failure(127, "heap-helper: No such file or directory")[1])
        self.assertIn("boom", settingslib.helper_failure(1, "building\n\x1b[31merror: boom\x1b[0m\nmore\n")[1])


class Small(unittest.TestCase):
    def test_about(self):
        self.assertEqual(settingslib.parse_os_release('PRETTY_NAME="HeapOS 26.11"\n')["PRETTY_NAME"], "HeapOS 26.11")
        self.assertEqual(settingslib.processor_name("model name\t: Intel  i5\n"), "Intel i5")
        self.assertEqual(settingslib.memory_bytes("MemTotal:  2048 kB\n"), 2097152)
        self.assertEqual(settingslib.size_words(8 * 1024 ** 3), "8.0 GB")
        self.assertEqual(settingslib.size_words(500 * 1024 ** 3), "500 GB")

    def test_run_command_never_raises(self):
        self.assertEqual(window_tools.run_command(["/no/such/program"])[0], 127)
        self.assertEqual(window_tools.last_line("a\n\x1b[1mb\x1b[0m\n\n"), "b")
        self.assertIsNone(window_tools.read_file("/no/such/file"))


if __name__ == "__main__":
    unittest.main()
