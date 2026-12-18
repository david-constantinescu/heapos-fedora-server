"""The parts that only the Fedora edition uses. Runs anywhere, like the other tests."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
import importlib.util

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for part in ("installer", "welcome", "store"):
    sys.path.insert(0, os.path.join(ROOT, "apps", part))

import autoupdate  # noqa: E402
import model  # noqa: E402


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


store_system = load("store_system", "apps/store/system.py")


class Progress(unittest.TestCase):
    def test_copying_moves_the_bar(self):
        progress = model.InstallProgress()
        progress.feed("STEP 5/7 Installing HeapOS")
        start = progress.fraction
        progress.feed("PROGRESS 50")
        half = progress.fraction
        progress.feed("PROGRESS 100")
        self.assertLess(start, half)
        self.assertLess(half, progress.fraction)


class Names(unittest.TestCase):
    def test_copies_follow_the_installed_apps(self):
        sys.path.insert(0, os.path.join(ROOT, "apps", "dock"))
        import names
        with tempfile.TemporaryDirectory() as folder:
            apps, copies = os.path.join(folder, "apps"), os.path.join(folder, "copies")
            os.mkdir(apps)
            os.mkdir(copies)
            for app_id, name in (("org.gnome.Ptyxis", "Ptyxis"), ("htop", "Htop"), ("plain", "plain")):
                with open(os.path.join(apps, app_id + ".desktop"), "w") as handle:
                    handle.write("[Desktop Entry]\nName=%s\nExec=x\n" % name)
            with open(os.path.join(copies, "mine.desktop"), "w") as handle:
                handle.write("[Desktop Entry]\nName=Mine\n")
            names.refresh([apps], copies, ["htop"])
            self.assertEqual(sorted(os.listdir(copies)), ["htop.desktop", "mine.desktop", "org.gnome.Ptyxis.desktop"])
            with open(os.path.join(copies, "htop.desktop")) as handle:
                self.assertIn("NoDisplay=true", handle.read())
            os.remove(os.path.join(apps, "org.gnome.Ptyxis.desktop"))  # uninstalled
            names.refresh([apps], copies, [])
            self.assertEqual(sorted(os.listdir(copies)), ["htop.desktop", "mine.desktop"])


class Kernels(unittest.TestCase):
    def test_restart_is_due_only_for_a_newer_kernel(self):
        with tempfile.TemporaryDirectory() as folder:
            for version in ("7.3.9-300.fc45.x86_64", "7.3.10-300.fc45.x86_64"):
                os.mkdir(os.path.join(folder, version))
            self.assertTrue(autoupdate.newer_kernel("7.3.9-300.fc45.x86_64", folder))
            self.assertFalse(autoupdate.newer_kernel("7.3.10-300.fc45.x86_64", folder))


class Manifest(unittest.TestCase):
    def test_included_and_added_apps_come_from_rpm(self):
        with tempfile.TemporaryDirectory() as folder:
            catalog = os.path.join(folder, "catalog.json")
            with open(catalog, "w") as handle:
                json.dump({"apps": [{"id": "gimp", "rpm": "gimp"}, {"id": "vlc", "rpm": "vlc"},
                                    {"id": "spotify"}]}, handle)
            run = lambda *a, **k: types.SimpleNamespace(stdout="gimp\nvlc\nbash\n")
            manifest = store_system.rpm_manifest(["vlc", "gone"], catalog, run)
            self.assertEqual(manifest, {"included": {"gimp": "gimp"}, "added": {"vlc": "vlc"}})


class Helper(unittest.TestCase):
    """fedora/scripts/helper.sh with a fake dnf."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        bin_dir = os.path.join(self.tmp, "bin")
        os.makedirs(os.path.join(self.tmp, "heap", "local"))
        os.mkdir(bin_dir)
        for name, body in {"id": "echo 0", "flock": "exit 0", "dnf": "exit 0"}.items():
            path = os.path.join(bin_dir, name)
            with open(path, "w") as handle:
                handle.write("#!/bin/sh\n%s\n" % body)
            os.chmod(path, 0o755)
        with open(os.path.join(ROOT, "fedora/scripts/helper.sh")) as handle:
            script = handle.read().replace("dir=/etc/heap\n", "dir=%s/heap\n" % self.tmp)
        script = script.replace("/run/lock/heap.lock", os.path.join(self.tmp, "lock"))
        script = script.replace("/usr/share/heapos/apps/settings/drivers.json", os.path.join(ROOT, "apps/settings/drivers.json"))
        self.script = os.path.join(self.tmp, "helper.sh")
        with open(self.script, "w") as handle:
            handle.write(script)
        with open(os.path.join(self.tmp, "heap", "packages.json"), "w") as handle:
            handle.write("[]\n")
        self.env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ["PATH"])

    def helper(self, *args):
        done = subprocess.run(["bash", self.script, *args], env=self.env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def read(self, name):
        with open(os.path.join(self.tmp, "heap", name)) as handle:
            return json.load(handle)

    def run_helper(self, *args):
        return subprocess.run(["bash", self.script, *args], env=self.env, capture_output=True, text=True)

    @unittest.skipUnless(shutil.which("jq") and shutil.which("ssh-keygen"), "needs jq and ssh-keygen")
    def test_remote_access_keys_and_password(self):
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        with open(os.path.join(self.tmp, "heap", "local", "machine.json"), "w") as handle:
            handle.write('{"user": "ana"}\n')
        conf = os.path.join(self.tmp, "sshd.conf")
        self.env.update(HEAP_SSH_HOME=home, HEAP_SSHD_CONF=conf)
        for name in ("systemctl", "restorecon", "chown"):
            path = os.path.join(self.tmp, "bin", name)
            with open(path, "w") as handle:
                handle.write("#!/bin/sh\nexit 0\n")
            os.chmod(path, 0o755)
        key_file = os.path.join(self.tmp, "k")
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "me@mac", "-f", key_file], check=True)
        with open(key_file + ".pub") as handle:
            key = handle.read().strip()
        authorized = os.path.join(home, ".ssh", "authorized_keys")

        # no key yet: the password cannot be turned off, or nobody could log in
        refused = self.run_helper("ssh", "password", "no")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("nobody could log in", refused.stderr)

        self.helper("ssh", "add-key", key)
        self.helper("ssh", "add-key", key + "\n")  # the same key again changes nothing
        with open(authorized) as handle:
            self.assertEqual(handle.read().splitlines(), [key])
        self.assertEqual(oct(os.stat(authorized).st_mode & 0o777), "0o600")
        bad = self.run_helper("ssh", "add-key", "ssh-ed25519 not*a*key")
        self.assertNotEqual(bad.returncode, 0)

        self.helper("ssh", "password", "no")
        with open(conf) as handle:
            self.assertIn("PasswordAuthentication no", handle.read())
        keys = self.run_helper("ssh", "keys")
        self.assertEqual(keys.returncode, 0)
        self.assertIn("1  256", keys.stdout)
        # the last key cannot go while only keys work
        last = self.run_helper("ssh", "remove-key", "1")
        self.assertNotEqual(last.returncode, 0)
        self.helper("ssh", "password", "yes")
        self.helper("ssh", "remove-key", "1")
        self.assertEqual(self.run_helper("ssh", "keys").stdout.strip(), "No keys.")

        self.helper("set", "ssh", "true")
        self.assertTrue(self.read("local/machine.json")["ssh"])
        self.helper("ssh", "off")
        self.assertFalse(self.read("local/machine.json")["ssh"])

    @unittest.skipUnless(shutil.which("jq"), "needs jq")
    def test_update_upgrade_and_security_ask_dnf_for_different_things(self):
        snapshots, calls = os.path.join(self.tmp, "snapshots"), os.path.join(self.tmp, "dnf-calls")
        fakes = {"rpm": "echo kernel-1", "findmnt": "exit 0", "flatpak": "exit 0", "fwupdmgr": "exit 0",
                 "btrfs": 'case "$3" in snapshot) mkdir -p "$5" ;; delete) rmdir "$4" ;; esac',
                 "date": "echo 20261218-010101", "dnf": 'echo "$@" >> %s' % calls}
        for name, body in fakes.items():
            path = os.path.join(self.tmp, "bin", name)
            with open(path, "w") as handle:
                handle.write("#!/bin/sh\n%s\n" % body)
            os.chmod(path, 0o755)
        with open(self.script) as handle:
            script = handle.read().replace("snapshots=/var/lib/heap-snapshots", "snapshots=" + snapshots)
        with open(self.script, "w") as handle:
            handle.write(script)
        self.env["HEAP_KEYS"] = os.path.join(self.tmp, "keys")
        for action in ("update", "upgrade", "security"):
            self.helper(action)
        with open(calls) as handle:
            update, check, upgrade, security = handle.read().splitlines()[:4]
        self.assertIn("--exclude=kernel*", update)       # the apps only: the system stays as it is
        self.assertNotIn("--security", update)
        self.assertEqual(upgrade.strip(), "-y upgrade --refresh")  # everything
        self.assertIn("--security", security)            # what the background does
        self.assertNotIn("--exclude", security)

    @unittest.skipUnless(shutil.which("jq"), "needs jq")
    def test_installed_and_removed_packages_are_remembered(self):
        self.helper("install", "gnome-mines", "vlc")
        self.assertEqual(self.read("packages.json"), ["gnome-mines", "vlc"])
        self.helper("remove", "vlc")
        self.assertEqual(self.read("packages.json"), ["gnome-mines"])

    @unittest.skipUnless(shutil.which("jq"), "needs jq")
    def test_an_update_that_changes_nothing_leaves_no_snapshot(self):
        snapshots = os.path.join(self.tmp, "snapshots")
        packages = os.path.join(self.tmp, "rpms")
        with open(packages, "w") as handle:
            handle.write("kernel-1\n")
        fakes = {"rpm": "cat %s" % packages, "findmnt": "exit 0",
                 "btrfs": 'case "$3" in snapshot) mkdir -p "$5" ;; delete) rmdir "$4" ;; esac',
                 "date": "echo 20261218-010101", "flatpak": "exit 0"}
        for name, body in fakes.items():
            path = os.path.join(self.tmp, "bin", name)
            with open(path, "w") as handle:
                handle.write("#!/bin/sh\n%s\n" % body)
            os.chmod(path, 0o755)
        with open(self.script) as handle:
            script = handle.read().replace("snapshots=/var/lib/heap-snapshots", "snapshots=" + snapshots)
        with open(self.script, "w") as handle:
            handle.write(script)
        self.env["HEAP_KEYS"] = os.path.join(self.tmp, "keys")
        self.helper("update")
        self.assertEqual(os.listdir(snapshots), [])
        with open(os.path.join(self.tmp, "bin", "dnf"), "w") as handle:  # this time something arrives
            handle.write("#!/bin/sh\necho kernel-2 >> %s\n" % packages)
        self.helper("update")
        self.assertEqual(os.listdir(snapshots), ["20261218-010101"])

    @unittest.skipUnless(shutil.which("jq"), "needs jq")
    def test_a_setting_is_written(self):
        self.helper("set", "drivers", "")
        self.assertEqual(self.read("local/machine.json"), {"drivers": []})


class Versions(unittest.TestCase):
    def test_the_updates_page_finds_the_latest_snapshot(self):
        sys.path.insert(0, os.path.join(ROOT, "apps", "settings"))
        import settingslib
        with tempfile.TemporaryDirectory() as folder:
            database = os.path.join(folder, "rpmdb.sqlite")
            open(database, "w").close()
            none = settingslib.snapshot_versions(database, os.path.join(folder, "none"))
            self.assertIsNone(none["previous"])
            snapshots = os.path.join(folder, "snapshots")
            for name in ("20261217-090000", "20261218-014758"):
                os.makedirs(os.path.join(snapshots, name))
            self.assertEqual(settingslib.snapshot_versions(database, snapshots)["previous"], "20261218-014758")


class Engine(unittest.TestCase):
    def test_the_fedora_installer_is_valid_shell(self):
        with open(os.path.join(ROOT, "scripts/install.sh")) as shared:
            code = [line for line in shared.read().splitlines() if line != 'main "$@"']
        with open(os.path.join(ROOT, "fedora/scripts/install-system.sh")) as fedora:
            code += fedora.read().splitlines()
        result = subprocess.run(["bash", "-n"], input="\n".join(code + ['main "$@"', ""]),
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_catalog_keeps_nix_names_on_the_nix_edition(self):
        catalog = load("store_catalog", "apps/store/catalog.py").Catalog.load()
        self.assertEqual(catalog.get("gimp").nix, "gimp")


if __name__ == "__main__":
    unittest.main()
