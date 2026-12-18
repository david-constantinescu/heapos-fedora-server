"""The ranked result list and the commands behind each result."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "apps", "launcher"))

from heaplauncher import actions, files, launch, providers, usage  # noqa: E402
from heaplauncher.desktop_entries import App  # noqa: E402

HOME = "/home/u"


def which(name):
    return name if name.startswith("/") else f"/bin/{name}"


class Engine(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.memory = usage.Usage(os.path.join(self.folder.name, "usage.json"))
        self.engine = providers.Engine(HOME, self.memory, exists=lambda p: True,
                                       isdir=lambda p: False)
        self.engine.apps = [
            App("firefox-devedition.desktop", "/a/firefox-devedition.desktop",
                "Firefox Developer Edition", "Web Browser", "firefox-devedition"),
            App("org.gnome.Nautilus.desktop", "/a/org.gnome.Nautilus.desktop", "Files"),
            App("org.heapos.Store.desktop", "/a/org.heapos.Store.desktop", "Store"),
            App("fileroller.desktop", "/a/fileroller.desktop", "File Roller"),
        ]
        self.engine.actions = actions.available(which=which)
        self.engine.index = files.FileIndex(HOME, [("Documents", True), ("Documents/filing.txt", False)])

    def tearDown(self):
        self.folder.cleanup()

    def titles(self, query):
        return [r.title for r in self.engine.search(query)]

    def test_web_search_is_always_last(self):
        for query in ("f", "files", "nothing matches this", "2+2", "example.com"):
            with self.subTest(query):
                results = self.engine.search(query)
                self.assertEqual(results[-1].kind, "web")
                self.assertLessEqual(len(results), providers.MAX_RESULTS)
        self.assertEqual(len(self.engine.search("nothing matches this")), 1)

    def test_apps_first_and_recently_used_move_up(self):
        self.assertEqual(self.titles("file")[0], "Files")
        for _ in range(3):
            self.memory.record("app:fileroller.desktop")
        self.assertEqual(self.titles("file")[0], "File Roller")

    def test_calculator_and_address_lead(self):
        first = self.engine.search("6*7")[0]
        self.assertEqual((first.kind, first.title, first.data["text"]), ("calc", "42", "42"))
        self.assertEqual(self.engine.search("=1/0")[0].title, "No answer")
        self.assertEqual(self.engine.search("www.files.com")[0].kind, "url")

    def test_settings_and_actions(self):
        self.assertEqual(self.titles("wifi")[0], "Wi-Fi")
        self.assertEqual(self.titles("blueto")[0], "Bluetooth")
        self.assertEqual(self.titles("volume")[0], "Sound")
        self.assertEqual(self.titles("lock")[0], "Lock screen")
        self.assertEqual(self.titles("screenshot")[0], "Screenshot")
        self.assertEqual(self.titles("upgrade")[0], "Upgrade the system")
        self.assertIn("Theme and colours", self.titles("theme"))

    def test_the_store_is_not_listed_twice(self):
        titles = self.titles("software store")
        self.assertEqual(titles[0], "Store")
        self.assertNotIn("Software store", titles)

    def test_restart_needs_to_be_meant(self):
        self.assertNotIn("Restart", self.titles("re"))
        result = self.engine.search("restart")[0]
        self.assertEqual(result.title, "Restart")
        self.assertTrue(result.data["confirm"])

    def test_only_working_actions_are_offered(self):
        self.engine.actions = actions.available(which=lambda n: None if n == "nm-connection-editor" else n)
        self.assertNotIn("Network connections", self.titles("network connections"))

    def test_files_and_recent_documents(self):
        results = self.engine.search("filing")
        self.assertEqual((results[0].kind, results[0].subtitle), ("file", "~/Documents"))
        self.engine.recent = [f"{HOME}/Documents/filing.txt"]
        results = self.engine.search("filing")
        self.assertEqual(results[0].subtitle, "Recent · ~/Documents")
        self.assertEqual(sum(r.key == results[0].key for r in results), 1)
        self.engine.exists = lambda p: False
        self.assertEqual([r.kind for r in self.engine.search("filing")], ["web"])

    def test_before_typing(self):
        self.assertIn("Store", self.titles(""))
        self.assertNotIn("web", [r.kind for r in self.engine.search("")])
        self.memory.record("app:org.gnome.Nautilus.desktop")
        self.memory.record("action:shutdown")
        self.memory.record(f"file:{HOME}/Documents/filing.txt")
        self.assertEqual(self.titles(""), ["Files", "filing.txt"])


class Commands(unittest.TestCase):
    def result(self, kind, **data):
        return providers.Result(kind, "k", "t", data=data)

    def command(self, result, handler=lambda kind, value: "handler.desktop", **kw):
        return launch.command_for(result, handler, which=which, **kw)[0]

    PREFIX = ["/bin/uwsm", "app", "-t", "service", "--"]

    def test_apps_go_through_uwsm(self):
        self.assertEqual(self.command(self.result("app", path="/a/x.desktop")),
                         self.PREFIX + ["/a/x.desktop"])

    def test_dollar_signs_survive_systemd(self):
        got = self.command(self.result("file", path="/home/u/a $HOME.txt"))
        self.assertEqual(got, self.PREFIX + ["handler.desktop", "/home/u/a $$HOME.txt"])

    def test_folders_reveal_and_urls(self):
        self.assertEqual(self.command(self.result("folder", path="/d")),
                         self.PREFIX + ["/bin/nautilus", "/d"])
        self.assertEqual(self.command(self.result("file", path="/d/f"), reveal=True),
                         self.PREFIX + ["/bin/nautilus", "--select", "/d/f"])
        self.assertEqual(self.command(self.result("web", url="https://x/?q=a")),
                         self.PREFIX + ["handler.desktop", "https://x/?q=a"])
        self.assertEqual(self.command(self.result("web", url="https://x"), handler=lambda k, v: None),
                         self.PREFIX + ["/bin/gio", "open", "https://x"])

    def test_system_commands_are_waited_for(self):
        got = self.command(self.result("action", argv=["systemctl", "reboot"], direct=True))
        self.assertEqual(got, ["/bin/systemctl", "reboot"])

    def test_settings_pages(self):
        engine = providers.Engine(HOME, usage.Usage("/nonexistent/usage.json"))
        wifi = next(a for a in actions.available(which=which) if a.key == "wifi")
        self.assertEqual(self.command(engine._action(wifi)),
                         self.PREFIX + ["/bin/heap-settings", "--page", "network"])

    def test_calculator_copies(self):
        argv, is_copy = launch.command_for(self.result("calc", text="-5"), which=which)
        self.assertEqual((argv, is_copy), (["/bin/wl-copy", "--", "-5"], True))

    def test_problems_are_in_plain_words(self):
        with self.assertRaisesRegex(launch.LaunchError, "No app can open"):
            self.command(self.result("file", path="/d/f"), handler=lambda k, v: None)
        with self.assertRaisesRegex(launch.LaunchError, "not installed"):
            launch.command_for(self.result("action", argv=["nothing"]), which=lambda n: None)

    def test_every_action_builds_a_command(self):
        engine = providers.Engine(HOME, usage.Usage("/nonexistent/usage.json"))
        for action in actions.available(which=which):
            with self.subTest(action.key):
                self.assertTrue(self.command(engine._action(action)))


if __name__ == "__main__":
    unittest.main()
