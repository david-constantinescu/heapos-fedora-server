"""The packs (packs/*.json) that `heap install NAME` expands: well formed, no duplicates, names HeapOS accepts."""
import json
import pathlib
import re
import unittest

PACKS = sorted((pathlib.Path(__file__).resolve().parent.parent / "packs").glob("*.json"))
NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.+-]*$")


class PackTest(unittest.TestCase):
    def test_there_is_a_ctf_pack(self):
        self.assertIn("ctf-pack", [p.stem for p in PACKS])

    def test_packs_are_well_formed(self):
        for path in PACKS:
            with self.subTest(pack=path.stem):
                self.assertRegex(path.stem, r"^[a-z0-9-]+$")
                data = json.loads(path.read_text())
                self.assertTrue(data["description"])
                for key in ("nix", "dnf", "apk"):
                    names = data[key]
                    self.assertTrue(names, key)
                    self.assertEqual(len(names), len(set(names)), "duplicates in " + key)
                    for name in names:
                        self.assertRegex(name, NAME)

    def test_the_helpers_know_about_packs(self):
        root = pathlib.Path(__file__).resolve().parent.parent
        for helper in ("scripts/helper.sh", "fedora/scripts/helper.sh", "lite/scripts/helper.sh"):
            self.assertIn("expand_packs", (root / helper).read_text(), helper)

    def test_lite_ships_the_packs(self):
        root = pathlib.Path(__file__).resolve().parent.parent
        text = (root / "lite/install-files.sh").read_text()
        self.assertIn("packs/*.json", text)
        self.assertIn("/etc/heap/packs", text)

    def test_the_apk_list_has_the_basics(self):
        data = json.loads(pathlib.Path(PACKS[0].parent / "ctf-pack.json").read_text())
        for name in ("nmap", "gdb", "radare2", "tcpdump"):
            self.assertIn(name, data["apk"])


if __name__ == "__main__":
    unittest.main()
