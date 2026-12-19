"""Tests for heap-adblock. Run from the repository root:  python3 -m unittest tests/adblock_test.py"""
import importlib.machinery
import importlib.util
import os
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load():
    loader = importlib.machinery.SourceFileLoader("adblock", os.path.join(ROOT, "scripts", "heap-adblock"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("adblock", loader))
    loader.exec_module(module)
    return module


class AdblockTest(unittest.TestCase):
    def setUp(self):
        self.a = load()
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.a.STATE = os.path.join(self.dir.name, "state")
        self.a.CONF = os.path.join(self.dir.name, "conf", "heap-adblock.conf")
        os.environ["HEAP_ADBLOCK_NO_RELOAD"] = "1"
        self.a.write(self.a.path("list.txt"), "# list\nlocal=/ads.example.com/\nlocal=/tracker.net/\n"
                                             "dhcp-script=/bin/sh\naddress=/bank.com/6.6.6.6\n")

    def conf(self):
        with open(self.a.CONF) as handle:
            return handle.read()

    def test_only_block_rules_are_taken(self):
        self.assertEqual(self.a.downloaded(), ["ads.example.com", "tracker.net"])

    def test_on_off_allow_block(self):
        self.assertEqual(self.a.main(["on"]), 0)
        self.assertIn("local=/tracker.net/", self.conf())
        self.assertNotIn("dhcp-script", self.conf())
        self.a.main(["allow", "Example.com"])
        self.assertIn("server=/example.com/#", self.conf())
        self.assertNotIn("local=/ads.example.com/", self.conf())
        self.a.main(["block", "bad.org"])
        self.assertIn("local=/bad.org/", self.conf())
        self.a.main(["off"])
        self.assertNotIn("local=", self.conf())

    def test_bad_names_are_refused(self):
        for bad in ("a b.com", "x.com/#\nserver=/y/1.1.1.1", "nodots", ""):
            self.assertEqual(self.a.main(["block", bad]), 2, bad)

    def test_a_short_download_keeps_the_old_list(self):
        with self.assertRaises(ValueError):
            self.a.update(self.a.settings(), fetch=lambda level: "local=/x.com/\n")
        self.assertEqual(len(self.a.downloaded()), 2)


if __name__ == "__main__":
    unittest.main()
