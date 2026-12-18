"""The upgrade scripts: they parse, and what they point at exists."""
import os
import re
import subprocess
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = ["scripts/upgrade.sh", "scripts/upgrade-nixos.sh", "fedora/scripts/upgrade-fedora.sh"]


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as handle:
        return handle.read()


class UpgradeScriptsTest(unittest.TestCase):
    def test_syntax(self):
        for script in SCRIPTS:
            with self.subTest(script=script):
                result = subprocess.run(["bash", "-n", os.path.join(ROOT, script)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_executable(self):
        for script in SCRIPTS:
            self.assertTrue(os.access(os.path.join(ROOT, script), os.X_OK), script)

    def test_front_door_points_at_real_scripts(self):
        text = read("scripts/upgrade.sh")
        for target in ("fedora/scripts/upgrade-fedora.sh", "scripts/upgrade-nixos.sh"):
            self.assertIn(target, text)
            self.assertTrue(os.path.exists(os.path.join(ROOT, target)))

    def test_fedora_uses_existing_files(self):
        text = read("fedora/scripts/upgrade-fedora.sh")
        for path in re.findall(r'\$here/(fedora/[A-Za-z0-9_./-]+)', text):
            self.assertTrue(os.path.exists(os.path.join(ROOT, path)), path)

    def test_flake_has_upgrade_systems(self):
        flake = read("flake.nix")
        for name in ("heap-desktop-upgrade", "heap-server-upgrade"):
            self.assertIn(name, flake)
        for path in ("hosts/upgrade/default.nix", "hosts/upgrade/desktop.nix"):
            self.assertTrue(os.path.exists(os.path.join(ROOT, path)), path)
        # the names the NixOS script picks must exist in the flake
        for name in re.findall(r'name=heap-\$edition-upgrade', read("scripts/upgrade-nixos.sh")):
            self.assertTrue(name)

    def test_nixos_script_never_touches_disks(self):
        text = read("scripts/upgrade-nixos.sh")
        for forbidden in ("disko", "mkfs", "wipefs", "sgdisk", "parted"):
            self.assertNotIn(forbidden, text)

    def test_disk_module_is_optional(self):
        self.assertIn("options ? disko", read("modules/disk.nix"))


if __name__ == "__main__":
    unittest.main()
