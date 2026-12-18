"""The update and rollback paths of scripts/helper.sh, against real git repositories and fake nix."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git(folder, *args):
    return subprocess.run(["git", "-C", folder, "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          check=True, capture_output=True, text=True).stdout


def write(folder, name, text):
    path = os.path.join(folder, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


@unittest.skipUnless(shutil.which("jq") and shutil.which("git"), "needs jq and git")
class UpdateAndRollback(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.upstream = os.path.join(self.tmp, "upstream")
        self.installed = os.path.join(self.tmp, "installed")
        keys = os.path.join(self.tmp, "keys")
        bin_dir = os.path.join(self.tmp, "bin")
        for name, body in {"id": "echo 0", "flock": "exit 0", "nix": "echo /nowhere",
                           "nixos-rebuild": "exit 0", "readlink": "echo /nowhere"}.items():
            write(bin_dir, name, f"#!/bin/sh\n{body}\n")
            os.chmod(os.path.join(bin_dir, name), 0o755)
        write(keys, "id_ed25519", "not a real key\n")

        os.makedirs(self.upstream)
        git(self.upstream, "init", "-q", "-b", "main")
        write(self.upstream, "modules/a.nix", "new\n")
        write(self.upstream, "modules/added.nix", "added\n")
        write(self.upstream, "flake.nix", "new\n")
        write(self.upstream, "packages.json", "[]\n")
        git(self.upstream, "add", "-A")
        git(self.upstream, "commit", "-qm", "upstream")

        os.makedirs(self.installed)
        git(self.installed, "init", "-q", "-b", "main")
        for name, text in {"modules/a.nix": "old\n", "modules/gone.nix": "gone\n", "flake.nix": "old\n",
                           "packages.json": '["mine"]\n', "local/config-name": "heap-desktop\n",
                           "local/machine.json": "{}\n"}.items():
            write(self.installed, name, text)
        git(self.installed, "add", "-A")
        git(self.installed, "commit", "-qm", "installed")

        with open(os.path.join(ROOT, "scripts", "helper.sh"), encoding="utf-8") as handle:
            script = handle.read().replace("dir=/etc/heap\n", f"dir={self.installed}\n")
        script = script.replace("/run/lock/heap.lock", os.path.join(self.tmp, "lock"))
        write(self.tmp, "helper.sh", script)
        self.env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ["PATH"],
                        HEAP_REPO=self.upstream, HEAP_KEYS=keys)

    def helper(self, *args):
        done = subprocess.run(["bash", "-euo", "pipefail", os.path.join(self.tmp, "helper.sh"), *args],
                              env=self.env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def read(self, name):
        with open(os.path.join(self.installed, name), encoding="utf-8") as handle:
            return handle.read()

    def exists(self, name):
        return os.path.exists(os.path.join(self.installed, name))

    def test_check_for_updates_only_touches_apps_and_security_only_the_system(self):
        out = self.helper("update")
        self.assertIn("Apps are up to date", out)
        self.assertEqual(self.read("modules/a.nix"), "old\n")       # HeapOS itself is not replaced
        self.helper("security")
        self.assertEqual(self.read("modules/a.nix"), "old\n")       # nor by the background update
        self.assertFalse(self.exists("modules/added.nix"))
        self.helper("upgrade")
        self.assertEqual(self.read("modules/a.nix"), "new\n")       # only an upgrade brings it

    def test_update_brings_new_code_and_keeps_this_computers_files(self):
        self.helper("upgrade")
        self.assertEqual(self.read("modules/a.nix"), "new\n")
        self.assertTrue(self.exists("modules/added.nix"))
        self.assertFalse(self.exists("modules/gone.nix"))
        self.assertEqual(self.read("packages.json"), '["mine"]\n')
        self.assertTrue(self.exists("local/machine.json"))

        self.helper("rollback")
        self.assertEqual(self.read("modules/a.nix"), "old\n")
        self.assertTrue(self.exists("modules/gone.nix"))
        self.assertFalse(self.exists("modules/added.nix"))

    def test_remote_access_settings_and_keys(self):
        key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGivenKeyForTheTestsOnly1234567890abcde me@mac"
        self.helper("set", "ssh", "true")
        self.helper("set", "sshKey", key)
        self.helper("set", "sshKey", key)  # the same key twice is one key
        self.helper("set", "sshPassword", "false")
        machine = json.loads(self.read("local/machine.json"))
        self.assertEqual((machine["ssh"], machine["sshPassword"], machine["sshKeys"]), (True, False, [key]))
        bad = subprocess.run(["bash", "-euo", "pipefail", os.path.join(self.tmp, "helper.sh"), "set", "sshKey", "nope"],
                             env=self.env, capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)

    def test_without_a_key_only_packages_update(self):
        self.env["HEAP_KEYS"] = os.path.join(self.tmp, "nothing")
        self.assertIn("heap connect", self.helper("upgrade"))
        self.assertEqual(self.read("modules/a.nix"), "old\n")

    def test_without_an_address_only_packages_update(self):
        del self.env["HEAP_REPO"]
        self.assertIn("heap connect", self.helper("upgrade"))
        self.assertEqual(self.read("modules/a.nix"), "old\n")


if __name__ == "__main__":
    unittest.main()
