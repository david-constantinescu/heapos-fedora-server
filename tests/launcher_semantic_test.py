"""Finding apps and settings by meaning. Run: python3 -m unittest tests.launcher_semantic_test"""
import importlib.util
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "apps", "launcher"))

from heaplauncher import actions, providers, semantic  # noqa: E402
from heaplauncher.desktop_entries import App  # noqa: E402


def app(ident, name, generic="", keywords=(), comment="", categories=()):
    return App(ident, "/a/" + ident, name, generic, "", list(keywords), comment, list(categories))


APPS = [
    app("firefox.desktop", "Firefox Developer Edition", "Web Browser", ["internet"],
        "Browse the World Wide Web", ["Network", "WebBrowser"]),
    app("gimp.desktop", "GIMP", "Image Editor", [], "Create images and edit photographs",
        ["Graphics", "RasterGraphics"]),
    app("notes.desktop", "Notes", "", ["memo"], "Take notes", ["Utility"]),
    app("spotify.desktop", "Spotify", "", [], "Music streaming", ["AudioVideo", "Audio"]),
    app("vlc.desktop", "VLC media player", "Multimedia player", [], "Play videos", ["AudioVideo", "Player"]),
    app("terminal.desktop", "Terminal", "Terminal", ["console", "shell"], "Use the command line",
        ["System", "TerminalEmulator"]),
    app("files.desktop", "Files", "File Manager", [], "Access and organize files", ["Utility", "FileManager"]),
    app("docs.desktop", "Document Viewer", "", ["pdf"], "View PDF documents", ["Office", "Viewer"]),
]


def engine():
    class Nothing:
        def boost(self, _key):
            return 0

        def top(self, _count):
            return []

    found = providers.Engine("/home/x", Nothing(), exists=lambda p: False, isdir=lambda p: False)
    found.apps = APPS
    found.actions = actions.ACTIONS + actions.setting_actions()
    found.meaning = providers.Engine.build_meaning(found.apps, found.actions)
    return found


class MeaningTest(unittest.TestCase):
    def first(self, query):
        return [r.title for r in engine().search(query)]

    def test_apps_are_found_by_what_they_are_for(self):
        for query, wanted in (("browse the internet", "Firefox Developer Edition"), ("edit photos", "GIMP"),
                              ("write a note", "Notes"), ("listen to music", "Spotify"),
                              ("watch a movie", "VLC media player"), ("command line", "Terminal"),
                              ("read a pdf", "Document Viewer")):
            with self.subTest(query):
                self.assertIn(wanted, self.first(query))
                self.assertEqual(self.first(query)[0], wanted)

    def test_single_settings_are_found(self):
        for query, wanted in (("how fast is my pointer", "Tracking speed"), ("bigger text", "Text size"),
                              ("remote login", "Remote login (SSH)"), ("animations", "Animate windows"),
                              ("check for updates", "Check for updates"),
                              ("pair headphones", "Pair a Bluetooth device")):
            with self.subTest(query):
                self.assertIn(wanted, self.first(query))

    def test_a_good_name_match_still_comes_first(self):
        self.assertEqual(self.first("gimp")[0], "GIMP")
        self.assertEqual(self.first("terminal")[0], "Terminal")

    def test_nonsense_finds_nothing_by_meaning(self):
        index = engine().meaning
        self.assertEqual(index.search("qzxv"), [])
        self.assertEqual(index.search("the of"), [])

    def test_stems_meet(self):
        self.assertEqual(semantic.stem("photos"), semantic.stem("photo"))
        self.assertEqual(semantic.stem("editing"), semantic.stem("edit"))


class SettingsIndexTest(unittest.TestCase):
    def test_the_index_is_up_to_date(self):
        spec = importlib.util.spec_from_file_location("gen", os.path.join(ROOT, "scripts", "gen-settings-index.py"))
        gen = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gen)
        with open(os.path.join(ROOT, "apps", "launcher", "heaplauncher", "settings_index.py"), encoding="utf-8") as f:
            self.assertEqual(f.read(), gen.render(), "run scripts/gen-settings-index.py")


if __name__ == "__main__":
    unittest.main()
