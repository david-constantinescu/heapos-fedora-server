"""Tests for the parts of HeapOS Store that need no display.

Run from the repository root:  python3 -m unittest tests/store_test.py
"""
import ast
import datetime
import gzip
import json
import os
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "apps", "store")
sys.path.insert(0, APP)
sys.dont_write_bytecode = True

import appstream  # noqa: E402
import flatpak  # noqa: E402
import jobs  # noqa: E402
import messages  # noqa: E402
import operations  # noqa: E402
import state  # noqa: E402
import system  # noqa: E402
from catalog import App, Catalog  # noqa: E402

CATALOG = Catalog.load()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def desktop(folder, name, title, extra=""):
    write(os.path.join(folder, "share/applications", name + ".desktop"),
          "[Desktop Entry]\nType=Application\nName=%s\nIcon=%s\n%s\n" % (title, name, extra))


class CatalogTest(unittest.TestCase):
    def test_entries_are_complete(self):
        categories = {c.id for c in CATALOG.categories}
        self.assertGreaterEqual(len(CATALOG.apps), 80)
        for app in CATALOG.apps:
            self.assertTrue(app.name and app.summary and app.icon, app.id)
            self.assertIn(app.category, categories, app.id)
            self.assertTrue(app.nix or app.flathub or app.website or app.web, app.id)
            if app.flathub:
                self.assertRegex(app.flathub, flatpak.APP_ID)
            if app.nix:
                # the same rule heap-helper applies
                self.assertRegex(app.nix, r"^[A-Za-z0-9_][A-Za-z0-9_.+-]*$")

    def test_no_duplicates(self):
        for field in ("id", "nix", "flathub"):
            values = [getattr(a, field) for a in CATALOG.apps if getattr(a, field)]
            self.assertEqual(len(values), len(set(values)), field)

    def test_every_category_has_apps_and_featured_exist(self):
        for category in CATALOG.categories:
            self.assertTrue(CATALOG.in_category(category.id), category.id)
        self.assertEqual(len(CATALOG.featured), 12)

    def test_search(self):
        self.assertEqual(CATALOG.search("firefox")[0].id, "firefox")
        self.assertIn("libreoffice", [a.id for a in CATALOG.search("word")])
        self.assertIn("gimp", [a.id for a in CATALOG.search("photo edit")])
        self.assertEqual(CATALOG.search("zzzz-not-an-app"), [])
        self.assertEqual(CATALOG.search("   "), [])


class FlatpakTest(unittest.TestCase):
    def test_search_output(self):
        text = ("Spotify\tMusic\tcom.spotify.Client\tflathub\n"
                "Elsewhere\tx\torg.example.App\tother\n"
                "Both\ty\torg.example.Both\tother,flathub\n"
                "Spotify\tMusic\tcom.spotify.Client\tflathub\n")
        self.assertEqual([a.flathub for a in flatpak.parse_search(text)],
                         ["com.spotify.Client", "org.example.Both"])
        self.assertEqual(flatpak.parse_search("No matches found\n"), [])

    def test_package_search_fedora(self):
        import packages
        packages.FEDORA = True
        text = ("htop\tInteractive process viewer\nhtop-devel\tHeaders\npcp-htop\tPCP viewer\n"
                "python3-htop\tBinding\nhtop\tInteractive process viewer\nlibhtop\tx\n")
        found = packages.parse_search(text, "htop")
        self.assertEqual([a.nix for a in found], ["htop", "pcp-htop"])
        self.assertEqual(found[0].id, "nix:htop")
        argv = packages.search_argv("  -htop viewer ")
        self.assertEqual(argv[-1], "*htop*viewer*")
        self.assertIn("repoquery", argv)

    def test_package_search_nix(self):
        import packages
        packages.FEDORA = False
        text = ('{"legacyPackages.x86_64-linux.htop": {"pname": "htop", "description": "A viewer"},'
                ' "legacyPackages.x86_64-linux.htop-vim": {"description": ""},'
                ' "legacyPackages.x86_64-linux.python3-x": {"description": "no"}}')
        found = packages.parse_search(text, "htop")
        self.assertEqual([a.nix for a in found], ["htop", "htop-vim"])
        self.assertEqual(found[0].summary, "A viewer")
        self.assertEqual(packages.parse_search("not json", "x"), [])

    def test_search_query_cannot_be_an_option(self):
        self.assertEqual(flatpak.search_argv("--help")[-1], "help")

    def test_list_and_updates(self):
        listed = flatpak.parse_list(
            "org.a.App\tA\t1.0\tflathub\tsystem\norg.a.App\tA\t0.9\tflathub\tuser\n"
            "org.b.App\tB\t\tflathub\tuser\n")
        self.assertEqual(listed["org.a.App"]["installation"], "system")
        self.assertEqual(listed["org.b.App"]["installation"], "user")
        updates = flatpak.parse_updates("org.a.App\tA\t2.0\norg.freedesktop.Platform\t\t24\n")
        self.assertEqual([u["id"] for u in updates], ["org.a.App", "org.freedesktop.Platform"])

    def test_kde_runtime_is_refused(self):
        self.assertIn("KDE", flatpak.check_runtime(["org.kde.Platform/x86_64/6.11"]))
        self.assertIsNone(flatpak.check_runtime(["org.gnome.Platform/x86_64/50"]))

    def test_capture_never_raises(self):
        code, _, err = flatpak.capture(["/nonexistent/flatpak"])
        self.assertIsNone(code)
        self.assertIn("not installed", err)


class MessagesTest(unittest.TestCase):
    def test_progress_counts_downloads_and_builds(self):
        progress = messages.Progress("Installing Spotify")
        self.assertEqual(progress.status, "Installing Spotify")
        progress.feed("this derivation will be built:")
        progress.feed("these 3 paths will be fetched (1.0 MiB download, 2.0 MiB unpacked):")
        progress.feed("copying path '/nix/store/x-a' from 'https://cache.nixos.org'...")
        self.assertEqual(progress.status, "Downloading (1 of 4)")
        self.assertEqual(progress.fraction, 0.25)
        progress.feed("building '/nix/store/x.drv'...")
        self.assertEqual(progress.status, "Building (2 of 4)")
        progress.feed("activating the configuration...")
        self.assertIsNone(progress.fraction)
        progress.feed("Installing app/com.spotify.Client/x86_64/stable")
        self.assertEqual(progress.status, "Installing com.spotify.Client")

    def test_explanations(self):
        self.assertIn("password prompt", messages.explain(126, [], elevated=True))
        self.assertIn("permission", messages.explain(127, [], elevated=True))
        self.assertIn("internet", messages.explain(1, ["error: unable to download 'x'"]))
        self.assertIn("disk is full", messages.explain(1, ["write: No space left on device"]))
        self.assertIn("no package", messages.explain(2, ["No package called nope"]))
        self.assertIn("boom", messages.explain(1, ["error: boom", "trace line"]))
        self.assertIn("status 3", messages.explain(3, []))
        self.assertIn("could not be started", messages.explain(None, []))


class FakeRunner:
    def __init__(self, *results):
        self.results = list(results)
        self.calls = []

    def __call__(self, argv, on_line):
        self.calls.append(argv)
        code, lines = self.results.pop(0) if self.results else (0, [])
        for line in lines:
            on_line(line)
        return code


class JobTest(unittest.TestCase):
    def test_install_commands(self):
        app = CATALOG.get("spotify")
        nix = operations.install(app, "nix")
        self.assertEqual(os.path.basename(nix.steps[0].argv[0]), "pkexec")
        self.assertEqual(nix.steps[0].argv[2:], ["install", "spotify"])
        flathub = operations.install(app, "flathub")
        self.assertIn("--show-runtime", flathub.steps[0].argv)
        self.assertEqual(flathub.steps[1].argv[-2:], ["flathub", "com.spotify.Client"])

    def test_remove_commands(self):
        app = CATALOG.get("spotify")
        self.assertEqual(operations.remove(app, "nix").steps[0].argv[2:], ["remove", "spotify"])
        user = operations.remove(app, "flathub", "user").steps[0]
        self.assertIn("--user", user.argv)
        self.assertIsNone(user.fallback)

    def test_kde_app_is_not_installed(self):
        runner = FakeRunner((0, ["org.kde.Platform/x86_64/6.11"]))
        job = operations.install(CATALOG.get("spotify"), "flathub")
        jobs.execute(job, runner)
        self.assertEqual(job.state, "failed")
        self.assertEqual(len(runner.calls), 1)

    def test_refused_flatpak_is_retried_with_password(self):
        runner = FakeRunner((0, ["org.freedesktop.Platform/x86_64/25.08"]),
                            (1, ["error: Flatpak system operation Deploy not allowed for user"]),
                            (0, []))
        job = operations.install(CATALOG.get("spotify"), "flathub")
        jobs.execute(job, runner)
        self.assertEqual(job.state, "done", job.error)
        self.assertEqual(os.path.basename(runner.calls[2][0]), "pkexec")

    def test_failed_system_update_still_updates_flathub(self):
        runner = FakeRunner((1, ["error: boom"]), (0, []))
        job = operations.update_all()
        jobs.execute(job, runner)
        self.assertEqual(len(runner.calls), 2)
        self.assertEqual(job.state, "failed")
        self.assertTrue(job.error.startswith("The system was not updated."))

    def test_closed_password_prompt_stops_the_update(self):
        runner = FakeRunner((126, []))
        job = operations.update_all()
        jobs.execute(job, runner)
        self.assertEqual(len(runner.calls), 1)
        self.assertIn("password prompt", job.error)

    def test_queue_runs_one_at_a_time(self):
        release, finished, order = threading.Event(), threading.Semaphore(0), []

        def runner(argv, _on_line):
            order.append(argv[0])
            release.wait(5)
            return 0

        def job(key):
            return jobs.Job(key, key, key, [jobs.Step([key], key)])

        queue = jobs.JobQueue(on_finish=lambda _job: finished.release(), runner=runner)
        self.assertTrue(queue.submit(job("a")))
        self.assertTrue(queue.submit(job("b")))
        self.assertTrue(queue.submit(job("c")))
        self.assertFalse(queue.submit(job("b")))
        self.assertTrue(queue.cancel("c"))
        self.assertTrue(queue.busy)
        release.set()
        self.assertTrue(finished.acquire(timeout=5))
        self.assertTrue(finished.acquire(timeout=5))
        self.assertFalse(queue.busy)
        self.assertEqual(order, ["a", "b"])

    def test_queue_survives_a_crash(self):
        finished, outcome = threading.Event(), []

        def runner(_argv, _on_line):
            raise RuntimeError("surprise")

        queue = jobs.JobQueue(on_finish=lambda j: (outcome.append(j), finished.set()),
                              runner=runner)
        queue.submit(jobs.Job("k", "t", "d", [jobs.Step(["x"], "x")]))
        self.assertTrue(finished.wait(5))
        self.assertEqual(outcome[0].state, "failed")
        self.assertIn("surprise", outcome[0].error)

    def test_run_command(self):
        lines = []
        self.assertEqual(jobs.run_command([sys.executable, "-c", "print('hi')"], lines.append), 0)
        self.assertEqual(lines, ["hi"])
        self.assertIsNone(jobs.run_command(["/nonexistent"], lines.append))


class StateTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        root = self.root = self.folder.name
        self.paths = system.Paths(
            packages=root + "/packages.json", manifest=root + "/store.json",
            apps_dir=root + "/sw/share/applications", flake_lock=root + "/flake.lock",
            machine=root + "/machine.json", theme_user=root + "/theme.json",
            theme_default=root + "/theme-default.json", appstream=root + "/appstream")
        desktop(root + "/pkg-vscode", "code", "Visual Studio Code")
        desktop(root + "/pkg-spotify", "spotify", "Spotify")
        desktop(root + "/sw", "code", "Visual Studio Code")
        desktop(root + "/sw", "spotify", "Spotify")
        desktop(root + "/sw", "hidden", "Hidden", "NoDisplay=true")
        desktop(root + "/sw", "kdeonly", "Elsewhere", "OnlyShowIn=KDE;")
        desktop(root + "/sw", "htop", "htop", "Terminal=true")
        write(self.paths.packages, json.dumps(["spotify", "ripgrep"]))
        write(self.paths.manifest, json.dumps({
            "included": {"vscode": root + "/pkg-vscode"},
            "added": {"spotify": root + "/pkg-spotify"}}))

    def load(self, listing="com.discordapp.Discord\tDiscord\t1\tflathub\tsystem\n"):
        return state.load(self.paths, capture=lambda _argv: (0, listing, ""))

    def test_sources_and_badges(self):
        installed = self.load()
        vscode = CATALOG.get("vscode")
        self.assertEqual([s.kind for s in installed.sources(vscode)], ["included"])
        self.assertFalse(installed.sources(vscode)[0].removable)
        self.assertEqual(installed.badge(vscode), "Included")
        self.assertEqual(installed.badge(CATALOG.get("spotify")), "Installed from Nix")
        discord = CATALOG.get("discord")
        self.assertEqual([(s.kind, s.installed) for s in installed.sources(discord)],
                         [("flathub", True), ("nix", False)])
        gimp = CATALOG.get("gimp")
        self.assertEqual([s.kind for s in installed.sources(gimp)], ["nix", "flathub"])
        self.assertEqual(installed.badge(gimp), "")

    def test_installed_view(self):
        installed = self.load()
        added = {(app.name, source.kind) for app, source in installed.added_items(CATALOG)}
        self.assertEqual(added, {("Discord", "flathub"), ("ripgrep", "nix"), ("Spotify", "nix")})
        self.assertEqual([e.id for e in installed.included_entries()], ["code.desktop"])

    def test_open_entry(self):
        installed = self.load()
        self.assertEqual(installed.desktop_entry(CATALOG.get("vscode"), "included").id,
                         "code.desktop")
        self.assertEqual(installed.desktop_entry(CATALOG.get("spotify"), "nix").id,
                         "spotify.desktop")
        self.assertIsNone(installed.desktop_entry(App("nix:ripgrep", "rg", nix="ripgrep"), "nix"))

    def test_missing_and_broken_files(self):
        os.remove(self.paths.packages)
        self.assertEqual(system.read_added(self.paths), ([], None))
        write(self.paths.packages, "{ not json")
        added, problem = system.read_added(self.paths)
        self.assertEqual(added, [])
        self.assertIn("packages.json", problem)
        broken = state.load(self.paths, capture=lambda _argv: (1, "", "no flatpak"))
        self.assertEqual(len(broken.problems), 2)

    def test_settings_files(self):
        self.assertEqual(system.theme_mode(self.paths), "dark")
        write(self.paths.theme_default, '{"mode": "light"}')
        self.assertEqual(system.theme_mode(self.paths), "light")
        self.assertTrue(system.auto_update(self.paths))
        write(self.paths.machine, '{"autoUpdate": false}')
        self.assertFalse(system.auto_update(self.paths))
        self.assertIsNone(system.versions_date(self.paths))
        write(self.paths.flake_lock,
              '{"nodes": {"nixpkgs": {"locked": {"lastModified": 1765000000}}}}')
        self.assertIsInstance(system.versions_date(self.paths), datetime.date)


APPSTREAM = """<?xml version="1.0" encoding="UTF-8"?>
<components>
 <component><id>org.other.App</id><description><p>Not this one</p></description></component>
 <component type="desktop-application">
  <id>org.example.App.desktop</id>
  <description>
   <p>Hello <em>there</em>.</p><p xml:lang="ro">Salut.</p>
   <ul><li>One</li><li xml:lang="ro">Unu</li></ul>
  </description>
  <developer id="org.example"><name>Example Ltd</name></developer>
  <project_license>LicenseRef-proprietary</project_license>
  <url type="homepage">https://example.org</url>
 </component>
</components>
"""


class AppstreamTest(unittest.TestCase):
    def test_lookup(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(appstream.lookup(folder, "org.example.App"))
            with gzip.open(folder + "/appstream.xml.gz", "wt", encoding="utf-8") as handle:
                handle.write(APPSTREAM)
            found = appstream.lookup(folder, "org.example.App")
            self.assertEqual(found["description"], "Hello there.\n\n• One")
            self.assertEqual(found["developer"], "Example Ltd")
            self.assertEqual(found["license"], "Proprietary")
            self.assertEqual(found["homepage"], "https://example.org")
            self.assertIsNone(appstream.lookup(folder, "org.missing.App"))


class SourceTest(unittest.TestCase):
    """What can be checked about the GTK code without a display."""

    def test_no_gtk_in_logic_modules(self):
        interface = {"main.py", "pages.py", "widgets.py"}
        for name in os.listdir(APP):
            if name.endswith(".py") and name not in interface:
                with open(os.path.join(APP, name), encoding="utf-8") as handle:
                    tree = ast.parse(handle.read())
                imported = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import)
                            for a in n.names]
                imported += [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
                self.assertNotIn("gi", [m.split(".")[0] for m in imported if m], name)


if __name__ == "__main__":
    unittest.main()
