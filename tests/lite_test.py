"""HeapOS Lite: the labwc window-list backend, the backend choice, the Lite scripts. Runs anywhere (no labwc needed)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "apps", "dock"))

try:
    import gi  # noqa: F401
    HAVE_GI = True
except ImportError:  # the Mac has no PyGObject: stand in for the one thing the backends import from it
    HAVE_GI = False
    gi = types.ModuleType("gi")
    repo = types.ModuleType("gi.repository")
    repo.GLib = types.SimpleNamespace(timeout_add=lambda *a: 0, timeout_add_seconds=lambda *a: 0,
                                      io_add_watch=lambda *a: 0, PRIORITY_DEFAULT=0,
                                      IOCondition=types.SimpleNamespace(IN=1, HUP=2))
    gi.repository = repo
    sys.modules["gi"], sys.modules["gi.repository"] = gi, repo

import docklib  # noqa: E402
import labwc  # noqa: E402
import wm  # noqa: E402

# what `lswt -c ait` printed on a real labwc (1.0), plus a title with commas and a window without an app id
LSWT = ("foot,d0adefe595339680ea90ffc699bff984,foot\n"
        "thunar,aaaa,Files, Pictures, 2026\n"
        "hidden,bbbb,gone\n"
        ",cccc,no id\n"
        "garbage line\n")


def windows_with_active(app):
    windows = labwc.parse_list(LSWT)

    class Done:
        def __init__(self, code):
            self.returncode = code
    asked = []

    def run(argv, **kw):
        asked.append(argv)
        selector = argv[3]
        return Done(0 if selector == "app_id:%s" % app else 1)
    labwc.active(windows, run)
    return windows, asked


class Parse(unittest.TestCase):
    def test_reads_lswt_lines(self):
        windows = labwc.parse_list(LSWT)
        self.assertEqual([w["app"] for w in windows], ["foot", "thunar", "hidden", ""])
        self.assertEqual(windows[1]["title"], "Files, Pictures, 2026")  # commas in a title stay in the title
        self.assertEqual(windows[0]["id"], "d0adefe595339680ea90ffc699bff984")

    def test_junk_is_an_empty_list(self):
        self.assertEqual(labwc.parse_list("not json"), [])
        self.assertEqual(labwc.parse_list(""), [])

    def test_the_active_window_is_asked_of_wlrctl(self):
        windows, asked = windows_with_active("thunar")
        self.assertEqual([w["activated"] for w in windows], [False, True, False, False])
        self.assertEqual(asked[0][:4], ["wlrctl", "toplevel", "find", "app_id:foot"])
        self.assertEqual(len(asked), 2)  # it stops at the one that has the keyboard


class Clients(unittest.TestCase):
    def clients(self, app="foot"):
        windows, _asked = windows_with_active(app)
        return labwc.to_clients(windows, labwc.History())

    def test_same_shape_as_hyprland(self):
        clients = self.clients()
        by_class = {c["class"]: c for c in clients}
        self.assertNotIn("", by_class)  # a window with no app id is not an app
        self.assertEqual(by_class["foot"]["focusHistoryID"], 0)
        self.assertEqual(by_class["thunar"]["focusHistoryID"], 1)
        for c in clients:
            for key in ("class", "title", "address", "mapped", "focusHistoryID"):
                self.assertIn(key, c)

    def test_docklib_groups_them(self):
        class Apps:
            def for_class(self, name):
                return name
        groups = docklib.group_windows(self.clients(), Apps())
        self.assertEqual(sorted(groups), ["foot", "hidden", "thunar"])
        self.assertEqual(docklib.focused_app(groups), "foot")

    def test_focus_history_follows_who_was_active(self):
        history = labwc.History()

        def state(active):
            return labwc.parse_list("a,1,a\nb,2,b\nc,3,c\n") and [
                {"app": t, "id": t, "title": t, "activated": t == active, "minimized": False} for t in "abc"]
        labwc.to_clients(state("a"), history)
        labwc.to_clients(state("b"), history)
        clients = {c["class"]: c["focusHistoryID"] for c in labwc.to_clients(state("c"), history)}
        self.assertEqual((clients["c"], clients["b"], clients["a"]), (0, 1, 2))

    def test_closed_windows_leave_the_history(self):
        history = labwc.History()
        windows = labwc.parse_list(LSWT)
        history.number(windows)
        history.number(windows[:1])
        self.assertEqual(len(history.order), 1)

    def test_nobody_active_means_nothing_is_focused(self):
        windows = labwc.parse_list("a,1,a\n")
        self.assertEqual(labwc.to_clients(windows, labwc.History())[0]["focusHistoryID"], 1)


class Commands(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.real = subprocess.run
        subprocess.run = lambda argv, **kw: self.calls.append(argv)
        self.addCleanup(lambda: setattr(subprocess, "run", self.real))

    def test_focus_and_close_use_wlrctl_with_an_exact_match(self):
        labwc.focus(labwc.address("org.gnome.Foo", "A (1) [x]"))
        labwc.close(labwc.address("foot", ""))
        self.assertEqual(self.calls[0][:3], ["wlrctl", "toplevel", "focus"])
        self.assertEqual(self.calls[0][3], "app_id:org.gnome.Foo")
        self.assertEqual(self.calls[0][4], "title:A (1) [x]")
        self.assertEqual(self.calls[1], ["wlrctl", "toplevel", "close", "app_id:foot"])

    def test_no_app_no_call(self):
        labwc.focus("")
        labwc.close("\ttitle only")
        self.assertEqual(self.calls, [])

    def test_launch_refuses_odd_ids(self):
        started = []
        real = subprocess.Popen
        subprocess.Popen = lambda argv, **kw: started.append(argv)
        try:
            labwc.launch("a;rm -rf x")
            labwc.launch("org.heapos.Store")
        finally:
            subprocess.Popen = real
        self.assertEqual(started, [["gtk-launch", "org.heapos.Store"]])


class Choice(unittest.TestCase):
    def test_pick(self):
        self.assertEqual(wm.pick({"HEAP_WM": "labwc"}), "labwc")
        self.assertEqual(wm.pick({"HYPRLAND_INSTANCE_SIGNATURE": "x"}), "hypr")
        self.assertEqual(wm.pick({"XDG_CURRENT_DESKTOP": "labwc:wlroots"}), "labwc")
        self.assertEqual(wm.pick({"HEAP_WM": "hypr", "XDG_CURRENT_DESKTOP": "labwc"}), "hypr")

    def test_both_backends_have_the_same_interface(self):
        names = ("clients", "focus", "close", "launch", "run", "Events")
        for name in names:
            self.assertTrue(hasattr(labwc, name), name)
        if HAVE_GI:
            import hypr
            for name in names:
                self.assertTrue(hasattr(hypr, name), name)
        else:
            text = open(os.path.join(ROOT, "apps", "dock", "hypr.py"), encoding="utf-8").read()
            for name in names:
                self.assertRegex(text, r"(def|class) %s\b" % name)


def sh(script, *args, env=None):
    return subprocess.run(["sh", script, *args], capture_output=True, text=True, env={**os.environ, **(env or {})})


class Files(unittest.TestCase):
    def test_shell_scripts_parse(self):
        base = os.path.join(ROOT, "lite")
        for folder, _dirs, files in os.walk(base):
            for name in files:
                path = os.path.join(folder, name)
                with open(path, encoding="utf-8") as handle:
                    first = handle.readline()
                if first.startswith("#!") and "sh" in first and "openrc" not in first or name.endswith(".sh"):
                    done = subprocess.run(["sh", "-n", path], capture_output=True, text=True)
                    self.assertEqual(done.returncode, 0, path + done.stderr)

    def test_xml_parses(self):
        import xml.dom.minidom
        for name in ("rc.xml", "menu.xml"):
            xml.dom.minidom.parse(os.path.join(ROOT, "lite/files/etc/xdg/labwc", name))

    def test_shortcuts_match_the_full_edition(self):
        rc = open(os.path.join(ROOT, "lite/files/etc/xdg/labwc/rc.xml"), encoding="utf-8").read()
        for key in ("W-space", "W-q", "W-t", "W-e", "W-s", "W-comma", "A-Tab", "W-Tab", "A-grave", "W-w", "W-f"):
            self.assertIn('key="%s"' % key, rc, key)
        self.assertIn("quit-app", rc)
        self.assertIn("switch-next", rc)

    def test_cairo_renderer_is_set(self):
        env = open(os.path.join(ROOT, "lite/files/etc/xdg/labwc/environment"), encoding="utf-8").read()
        self.assertIn("GSK_RENDERER=cairo", env)

    def test_effects_are_off_in_labwc(self):
        rc = open(os.path.join(ROOT, "lite/files/etc/xdg/labwc/rc.xml"), encoding="utf-8").read()
        self.assertIn("<dropShadows>no</dropShadows>", rc)

    def test_every_package_is_listed_once(self):
        names = [l.strip() for l in open(os.path.join(ROOT, "lite/packages.txt"), encoding="utf-8")
                 if l.strip() and not l.startswith("#")]
        self.assertEqual(len(names), len(set(names)))
        for need in ("labwc", "gtk4.0", "gtk4-layer-shell", "lswt", "wlrctl", "keyd", "libadwaita"):
            self.assertIn(need, names)


class Heap(unittest.TestCase):
    """heap-helper with a fake apk: what it asks apk to do, and the package list it keeps."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        self.bin = os.path.join(self.root, "bin")
        os.mkdir(self.bin)
        log = os.path.join(self.root, "calls")
        with open(os.path.join(self.bin, "apk"), "w", encoding="utf-8") as handle:
            handle.write('#!/bin/sh\necho "apk $*" >> %s\n[ "$1" = add ] && case "$*" in *nonesuch*) exit 1;; esac\nexit 0\n' % log)
        os.chmod(os.path.join(self.bin, "apk"), 0o755)
        self.log = log
        self.env = {"PATH": self.bin + ":" + os.environ["PATH"], "HEAP_DIR": os.path.join(self.root, "heap"),
                    "HEAP_LOCK": os.path.join(self.root, "lock")}
        # the helper insists on root; run it with `id` answering 0
        with open(os.path.join(self.bin, "id"), "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\necho 0\n")
        os.chmod(os.path.join(self.bin, "id"), 0o755)
        # macOS has no flock
        if not shutil.which("flock"):
            with open(os.path.join(self.bin, "flock"), "w", encoding="utf-8") as handle:
                handle.write("#!/bin/sh\nexit 0\n")
            os.chmod(os.path.join(self.bin, "flock"), 0o755)
        self.helper = os.path.join(ROOT, "lite/scripts/helper.sh")

    def calls(self):
        return open(self.log, encoding="utf-8").read() if os.path.exists(self.log) else ""

    def packages(self):
        return json.load(open(os.path.join(self.root, "heap", "packages.json"), encoding="utf-8"))

    def test_install_uses_apk_and_remembers(self):
        done = sh(self.helper, "install", "htop", "foot", env=self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("apk add --no-progress htop foot", self.calls())
        self.assertEqual(self.packages(), ["foot", "htop"])

    def test_remove_forgets(self):
        sh(self.helper, "install", "htop", "foot", env=self.env)
        done = sh(self.helper, "remove", "htop", env=self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("apk del --no-progress htop", self.calls())
        self.assertEqual(self.packages(), ["foot"])

    def test_failed_install_is_not_remembered(self):
        done = sh(self.helper, "install", "nonesuch", env=self.env)
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(self.packages(), [])

    def test_bad_names_never_reach_apk(self):
        for name in ("-X", "a;b", "a b", "$(x)"):
            done = sh(self.helper, "install", name, env=self.env)
            self.assertEqual(done.returncode, 2, name)
        self.assertEqual(self.calls(), "")

    def test_a_pack_expands_to_what_alpine_has(self):
        packs = os.path.join(self.root, "heap", "packs")
        os.makedirs(packs)
        with open(os.path.join(packs, "demo-pack.json"), "w", encoding="utf-8") as handle:
            json.dump({"description": "d", "apk": ["nmap", "gone-tool", "gdb"]}, handle)
        # an apk that knows nmap and gdb only
        with open(os.path.join(self.bin, "apk"), "w", encoding="utf-8") as handle:
            handle.write('#!/bin/sh\necho "apk $*" >> %s\n'
                         'if [ "$1" = search ]; then for a; do case "$a" in nmap|gdb) echo "$a-1.0";; esac; done; fi\n'
                         'exit 0\n' % self.log)
        done = sh(self.helper, "install", "demo-pack", "htop", env=self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("skipping gone-tool: not in this release", done.stdout)
        self.assertIn("apk add --no-progress nmap gdb htop", self.calls())
        self.assertEqual(self.packages(), ["gdb", "htop", "nmap"])
        done = sh(self.helper, "remove", "demo-pack", env=self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("apk del --no-progress nmap gdb", self.calls())
        self.assertEqual(self.packages(), ["htop"])

    def test_heap_command_search_uses_apk(self):
        script = os.path.join(ROOT, "lite/scripts/heap.sh")
        done = sh(script, "search", "htop", env=self.env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("apk search -v -d htop", self.calls())


class BootFixes(unittest.TestCase):
    def read(self, path):
        with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
            return handle.read()

    def test_sign_in_uses_a_login_with_pam(self):
        self.assertIn("\nutil-linux-login\n", self.read("lite/packages.txt"))

    def test_the_clock_comes_from_the_hardware(self):
        lines = [l for l in self.read("lite/genapkovl-heap.sh").splitlines() if not l.startswith("#")]
        self.assertIn("hwclock", "\n".join(lines))
        self.assertNotIn("swclock", "\n".join(lines))

    def test_the_installer_is_the_shared_engine_in_a_terminal(self):
        files = self.read("lite/install-files.sh")
        self.assertNotIn("heap-installer", self.read("lite/files/etc/xdg/labwc/autostart"))
        self.assertIn("scripts/install.sh", files)
        self.assertIn("lite/installer/install-system.sh", files)

    def test_the_browser_is_on_the_disc_but_not_installed_at_start(self):
        world = self.read("lite/packages.txt").split()
        extra = self.read("lite/packages-extra.txt").split()
        for name in ("firefox", "webkit2gtk-6.0"):
            self.assertNotIn(name, world)
            self.assertIn(name, extra)
        self.assertIn("packages-extra.txt", self.read("lite/mkimg.heap.sh"))
        self.assertIn("MemTotal", self.read("lite/files/etc/local.d/30-heap-extras.start"))


if __name__ == "__main__":
    unittest.main()
