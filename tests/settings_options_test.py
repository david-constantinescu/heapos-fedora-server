"""The options Settings keeps, and what they write. Run: python3 -m unittest tests.settings_options_test"""
import json
import os
import subprocess
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "apps", "settings"))

import options  # noqa: E402
import settingslib  # noqa: E402


class Catalog(unittest.TestCase):
    def test_every_option_is_well_formed(self):
        ids = [o.id for o in options.OPTIONS]
        self.assertEqual(len(ids), len(set(ids)))
        pages = {name for name, *_ in options.PAGES}
        for option in options.OPTIONS:
            self.assertIn(option.page, pages)
            self.assertIn(option.target, ("hypr", "idle", "gsets", "mako", "helper"))
            self.assertTrue(option.title and option.subtitle and option.group)
            if option.kind == options.CHOICE:
                self.assertIn(option.default, [value for value, _ in option.choices], option.id)
            else:
                self.assertIsInstance(option.default, bool)
            if option.target in ("helper", "gsets"):
                self.assertTrue(option.key, option.id)

    def test_every_page_has_options_or_its_own_class(self):
        own = {"storage", "defaults"}
        for name, *_ in options.PAGES:
            self.assertTrue(options.options_for(name), name)
        self.assertFalse(own & {name for name, *_ in options.PAGES})

    def test_there_are_many(self):
        self.assertGreaterEqual(len(options.OPTIONS), 25)
        self.assertGreaterEqual(len(settingslib.PAGES), 20)


class Saving(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.env = {"HOME": self.tmp}

    def test_defaults_without_a_file(self):
        self.assertEqual(options.load(options.path(self.env)), options.defaults())

    def test_what_is_saved_comes_back_and_nonsense_does_not(self):
        file = options.path(self.env)
        values = options.defaults()
        values["rounding"] = 16
        options.save(file, values)
        self.assertEqual(options.load(file)["rounding"], 16)
        with open(file, "w", encoding="utf-8") as handle:
            json.dump({"rounding": 7, "blur": "yes", "animation_speed": 1.5}, handle)
        loaded = options.load(file)
        self.assertEqual(loaded["rounding"], 10)       # not one of the choices
        self.assertEqual(loaded["blur"], False)        # not a switch value: the default
        self.assertEqual(loaded["animation_speed"], 1.5)
        with open(file, "w", encoding="utf-8") as handle:
            handle.write("{broken")
        self.assertEqual(options.load(file), options.defaults())


class Outputs(unittest.TestCase):
    def test_the_hyprland_file_is_valid_lua_and_follows_the_choices(self):
        values = options.defaults()
        values.update(spacing="roomy", animation_speed=0.5, tap_to_click=False, reduce_motion=True)
        text = options.render_hypr(values)
        self.assertIn("gaps_in = 8", text)
        self.assertIn("gaps_out = 16", text)
        self.assertIn("animation_speed = 0.5", text)
        self.assertIn("tap_to_click = false", text)
        self.assertIn("animations = false", text)      # reduced motion turns them off
        luac = shutil.which("luac") or shutil.which("luac5.4")
        if luac:
            with tempfile.NamedTemporaryFile("w", suffix=".lua", delete=False) as handle:
                handle.write(text)
            self.addCleanup(os.unlink, handle.name)
            self.assertEqual(subprocess.run([luac, "-p", handle.name], capture_output=True).returncode, 0)

    def test_idle_file_has_the_listeners_chosen(self):
        values = options.defaults()
        text = options.render_idle(values)
        self.assertIn("timeout = 600", text)
        self.assertIn("timeout = 660", text)
        self.assertIn("timeout = 900", text)
        self.assertIn("before_sleep_cmd = loginctl lock-session", text)
        values.update(sleep_after=0, lock_after=5, password_on_wake=False)
        text = options.render_idle(values)
        self.assertNotIn("systemctl suspend", text)    # 0 means never
        self.assertIn("timeout = 300", text)
        self.assertNotIn("before_sleep_cmd", text)

    def test_what_runs_after_a_change(self):
        values = options.defaults()
        self.assertEqual(options.effects(options.BY_ID["rounding"], values), [["hyprctl", "reload"]])
        self.assertEqual(options.effects(options.BY_ID["do_not_disturb"], values)[0][:2], ["makoctl", "mode"])
        steps = options.effects(options.BY_ID["text_size"], values)
        self.assertEqual(steps[0][:3], ["gsettings", "set", "org.gnome.desktop.interface"])
        self.assertEqual(options.effects(options.BY_ID["remote_login"], values), [])
        self.assertIn(["hyprctl", "reload"], options.effects(options.BY_ID["reduce_motion"], values))
        self.assertEqual(options.effects(options.BY_ID["lock_after"], values)[0][0], "sh")

    def test_the_desktop_config_reads_every_key_that_is_written(self):
        with open(os.path.join(ROOT, "desktop", "hyprland.lua"), encoding="utf-8") as handle:
            config = handle.read()
        for line in options.render_hypr(options.defaults()).splitlines():
            if line.startswith("  "):
                self.assertIn("options." + line.split("=")[0].strip(), config, line)


class AboutHelpers(unittest.TestCase):
    def test_a_mac_gets_its_apple_name(self):
        self.assertEqual(settingslib.model_name("Apple Inc.", "MacBookPro9,2"), "MacBook Pro (13-inch, Mid 2012)")
        self.assertEqual(settingslib.model_name("Dell Inc.", "XPS 13"), "Dell Inc. XPS 13")

    def test_graphics_and_uptime(self):
        line = "00:02.0 VGA compatible controller: Intel Corporation 3rd Gen Core processor Graphics Controller (rev 09)"
        self.assertEqual(settingslib.graphics_name(line), "Intel Corporation 3rd Gen Core processor Graphics Controller")
        self.assertEqual(settingslib.uptime_words(90061), "1 day, 1 hour")
        self.assertEqual(settingslib.uptime_words(300), "5 minutes")

    def test_machine_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = os.path.join(tmp, "m.json")
            with open(file, "w") as handle:
                json.dump({"ssh": True}, handle)
            self.assertIs(settingslib.machine_value(file, "ssh", False), True)
            self.assertIs(settingslib.machine_value(file, "autoLogin", False), False)
            self.assertIs(settingslib.machine_value(os.path.join(tmp, "none"), "ssh", False), False)


if __name__ == "__main__":
    unittest.main()


class AboutHelpers(unittest.TestCase):
    def test_about_helpers(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "apps", "settings"))
        import settingslib
        self.assertEqual(settingslib.battery_health("4300000", "5000000"), "86% of its original capacity")
        self.assertIsNone(settingslib.battery_health("", "5"))
        self.assertEqual(settingslib.first_address("2: eth0    inet 192.168.1.5/24 brd x"), "192.168.1.5")
        self.assertEqual(settingslib.firmware_name("Apple Inc.", "MBP91", "03/05/2019"), "Apple Inc. MBP91, 03/05/2019")
