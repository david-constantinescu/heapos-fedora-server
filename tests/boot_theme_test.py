"""The boot menu theme: GRUB reads one property per line and rejects anything else. Run: python3 -m unittest tests.boot_theme_test"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Theme(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "lib", "grub-theme.txt"), encoding="utf-8") as handle:
            self.text = handle.read()

    def test_no_semicolons_outside_quotes(self):
        for line in self.text.splitlines():
            outside = re.sub(r'"[^"]*"', "", line)
            self.assertNotIn(";", outside, line)  # "unrecognized number" in GRUB, and the whole theme is dropped

    def test_every_placeholder_is_filled_by_the_build(self):
        with open(os.path.join(ROOT, "lib", "grub-theme.nix"), encoding="utf-8") as handle:
            build = handle.read()
        for name in set(re.findall(r"@(\w+)@", self.text)):
            self.assertIn("@%s@" % name, build)

    def test_pictures_are_forced_to_plain_png(self):
        with open(os.path.join(ROOT, "lib", "grub-theme.nix"), encoding="utf-8") as handle:
            build = handle.read()
        self.assertNotRegex(build, r"magick [^\n]*[^:]\$out/\w+\.png\b(?<!PNG24:\$out/background\.png)")
        self.assertIn("PNG32:", build)


if __name__ == "__main__":
    unittest.main()
