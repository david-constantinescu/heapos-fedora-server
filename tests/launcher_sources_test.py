"""Installed apps, the file list, recent documents and the theme."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "apps", "launcher")
sys.path.insert(0, APP)

from heaplauncher import desktop_entries, files, recent, style  # noqa: E402


def write(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def entry(name, extra="", exec_line="prog %U"):
    return f"[Desktop Entry]\nType=Application\nName={name}\nExec={exec_line}\n{extra}\n" \
           "[Desktop Action other]\nName=Not the app name\nExec=other\n"


class Apps(unittest.TestCase):
    def test_scan_rules(self):
        with tempfile.TemporaryDirectory() as root:
            user, system = os.path.join(root, "user"), os.path.join(root, "system")
            apps = os.path.join(system, "applications")
            write(os.path.join(apps, "files.desktop"), entry(
                "Files", "Keywords=folder;manager;\nName[ro]=Fișiere\nIcon=org.gnome.Nautilus",
                "nautilus --new-window %U"))
            write(os.path.join(apps, "hidden.desktop"), entry("Hidden", "NoDisplay=true"))
            write(os.path.join(apps, "gnome.desktop"), entry("Only", "OnlyShowIn=GNOME;"))
            write(os.path.join(apps, "not.desktop"), entry("Not", "NotShowIn=Hyprland;"))
            write(os.path.join(apps, "gone.desktop"), entry("Gone", "TryExec=not-there"))
            write(os.path.join(apps, "sub", "deep.desktop"), entry("Deep"))
            write(os.path.join(apps, "masked.desktop"), entry("Masked"))
            write(os.path.join(user, "applications", "masked.desktop"), entry("Masked", "Hidden=true"))
            flatpak = os.path.join(user, "flatpak/exports/share/applications")
            write(os.path.join(flatpak, "org.example.Flat.desktop"),
                  entry("Flat app", exec_line="flatpak run org.example.Flat"))
            env = {"HOME": root, "XDG_DATA_HOME": user, "XDG_DATA_DIRS": system,
                   "XDG_CURRENT_DESKTOP": "Hyprland", "LANG": "ro_RO.UTF-8"}
            found = {a.id: a for a in desktop_entries.scan(env, which=lambda name: None)}
            mine = {k for k, a in found.items() if a.path.startswith(root)}
            self.assertEqual(mine, {"files.desktop", "sub-deep.desktop", "org.example.Flat.desktop"})
            app = found["files.desktop"]
            self.assertEqual(app.name, "Fișiere")
            self.assertEqual(app.icon, "org.gnome.Nautilus")
            for word in ("folder", "manager", "Files", "nautilus"):
                self.assertIn(word, app.keywords)

            before = desktop_entries.signature(env)
            os.utime(apps, ns=(1, 1))
            self.assertNotEqual(before, desktop_entries.signature(env))

    def test_escapes(self):
        self.assertEqual(desktop_entries.split_list(r"a\;b;c\sd;"), ["a;b", "c d"])


class FileList(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = self.folder.name
        for path in ("Documents/School/physics report.pdf", "Documents/report.txt",
                     "Downloads/setup.iso", ".config/secret.txt", "project/node_modules/x/report.js",
                     "project/main.py", "Thumbs/CACHEDIR.TAG", "Thumbs/report.cache",
                     "Știri/ediție.txt"):
            write(os.path.join(self.root, path))
        os.symlink(os.path.join(self.root, "Documents"), os.path.join(self.root, "link to documents"))

    def tearDown(self):
        self.folder.cleanup()

    def index(self):
        return files.FileIndex(self.root, files.entries(files.scan(self.root)))

    def names(self, index, query):
        return [os.path.relpath(path, self.root) for _, path, _ in index.search(query)]

    def test_skips_hidden_caches_and_dependencies(self):
        everything = {p for p, _ in files.entries(files.scan(self.root))}
        self.assertIn("project/main.py", everything)
        self.assertIn("link to documents", everything)
        self.assertNotIn("link to documents/report.txt", everything)  # links not followed
        self.assertFalse([p for p in everything
                          if "secret" in p or "node_modules" in p or "report.cache" in p])

    def test_search(self):
        index = self.index()
        found = self.names(index, "report")
        self.assertEqual(found[0], "Documents/report.txt")
        self.assertIn("Documents/School/physics report.pdf", found)
        self.assertEqual(self.names(index, "school phys"), ["Documents/School/physics report.pdf"])
        self.assertEqual(self.names(index, "editie"), ["Știri/ediție.txt"])
        self.assertEqual(self.names(index, "school"), ["Documents/School"])  # not all inside it
        self.assertEqual(index.search("r"), [])

    def test_unchanged_folders_are_not_listed_again(self):
        first = files.scan(self.root)
        first["project"][1] = ["from memory.txt"]
        second = files.scan(self.root, previous=first)
        self.assertEqual(second["project"][1], ["from memory.txt"])
        write(os.path.join(self.root, "project/new.txt"))
        os.utime(os.path.join(self.root, "project"), ns=(5, 5))
        third = files.scan(self.root, previous=second)
        self.assertEqual(third["project"][1], ["main.py", "new.txt"])

    def test_limit_keeps_the_shallow_folders(self):
        tree = files.scan(self.root, max_entries=1)
        self.assertEqual(list(tree), [""])

    def test_new_downloads_show_before_the_next_rebuild(self):
        tree = files.scan(self.root)
        write(os.path.join(self.root, "Downloads/just arrived.zip"))
        self.assertEqual(files.fresh(self.root, tree), [("Downloads/just arrived.zip", False)])

    def test_background_indexer(self):
        output = os.path.join(self.root, ".cache", "heap-launcher", "files.json")
        subprocess.run([sys.executable, "-B", os.path.join(APP, "main.py"), "--index",
                        self.root, output], check=True)
        tree = files.load_tree(output, self.root)
        self.assertIn("Documents", tree)
        self.assertEqual(files.load_tree(output, "/elsewhere"), {})
        write(output, "{broken")
        self.assertEqual(files.load_tree(output, self.root), {})


class Recent(unittest.TestCase):
    def test_newest_first(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "recently-used.xbel")
            write(path, """<?xml version="1.0"?><xbel version="1.0">
<bookmark href="file:///home/u/old.txt" modified="2024-01-01T10:00:00Z"/>
<bookmark href="file:///home/u/new%20one.pdf" modified="2025-01-01T10:00:00.123456Z"/>
<bookmark href="file:///home/u/.config/x" modified="2026-01-01T10:00:00Z"/>
<bookmark href="https://example.com" modified="2026-01-01T10:00:00Z"/>
</xbel>""")
            self.assertEqual(recent.load(path), ["/home/u/new one.pdf", "/home/u/old.txt"])
            write(path, "<broken")
            self.assertEqual(recent.load(path), [])
            self.assertEqual(recent.load(path + ".missing"), [])


class Theme(unittest.TestCase):
    def test_user_theme_wins_and_bad_values_are_ignored(self):
        with tempfile.TemporaryDirectory() as home:
            system = os.path.join(home, "system.json")
            write(system, json.dumps({"accent": "#112233", "mode": "light"}))
            self.assertEqual(style.load_theme(home, system), {"accent": "#112233", "mode": "light"})
            mine = os.path.join(home, ".config/heap/theme.json")
            write(mine, json.dumps({"accent": "#AABBCC", "mode": "dark", "wallpaper": None}))
            self.assertEqual(style.load_theme(home, system), {"accent": "#AABBCC", "mode": "dark"})
            write(mine, json.dumps({"accent": "red; } *{", "mode": 3}))
            self.assertEqual(style.load_theme(home, system), {"accent": "#112233", "mode": "light"})

    def test_css(self):
        sheet = style.css({"accent": "#7DDB3B", "mode": "dark"})
        self.assertIn("#7DDB3B", sheet)
        self.assertNotIn("%(", sheet)
        self.assertEqual(style.text_on("#7DDB3B"), "#0d100e")
        self.assertEqual(style.text_on("#1a3a8a"), "#ffffff")


if __name__ == "__main__":
    unittest.main()
