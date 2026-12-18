import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "fleet"))
from heapfleet import answers as A  # noqa: E402

GOOD = """
# a comment
edition: server
install:
  disk: /dev/nvme0n1
  confirm_erase: true
hostname: rack-01
user: admin
password_hash: "$6$salt$hashhashhash"
ssh_keys:
  - ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabcdef me@laptop
network:
  mode: static
  address: 192.168.1.20/24
  gateway: 192.168.1.1
  dns: [1.1.1.1, 9.9.9.9]
fleet:
  role: agent
  hub: http://192.168.1.10:8470
  token: abcdefghijklmnop1234
apps: [jellyfin, vaultwarden]
"""


class ParseTests(unittest.TestCase):
    def test_yaml_maps_lists_and_inline(self):
        d = A.parse(GOOD)
        self.assertEqual(d["install"]["disk"], "/dev/nvme0n1")
        self.assertIs(d["install"]["confirm_erase"], True)
        self.assertEqual(d["network"]["dns"], ["1.1.1.1", "9.9.9.9"])
        self.assertEqual(d["apps"], ["jellyfin", "vaultwarden"])

    def test_block_text_and_quotes(self):
        d = A.parse("ssh_keys: |\n  one\n  two\nname: 'it''s'\nn: 5\nflag: no\n")
        self.assertEqual(d["ssh_keys"], "one\ntwo\n")
        self.assertEqual(d["name"], "it's")
        self.assertEqual(d["n"], 5)
        self.assertIs(d["flag"], False)

    def test_comment_inside_quotes_is_kept(self):
        self.assertEqual(A.parse('a: "x # y"  # real comment\n')["a"], "x # y")

    def test_conf_format(self):
        d = A.parse("hostname = rack-02\n[install]\ndisk = /dev/sda\nconfirm_erase = true\n[network]\ndns = 1.1.1.1, 9.9.9.9\n")
        self.assertEqual(d["install"]["disk"], "/dev/sda")
        self.assertEqual(d["network"]["dns"], ["1.1.1.1", "9.9.9.9"])

    def test_json_format(self):
        self.assertEqual(A.parse('{"hostname": "x"}')["hostname"], "x")

    def test_broken_files_explain_themselves(self):
        for bad in ("", "just words", "a: [1, 2\n"):
            with self.assertRaises(A.AnswersError):
                A.parse(bad)


class CheckTests(unittest.TestCase):
    def settings(self, text=GOOD, **kw):
        return A.normalize(A.parse(text), **kw)

    def test_good_file_has_no_problems(self):
        s, p = self.settings()
        self.assertEqual(p, [])
        self.assertEqual(s["config"], "heap-server")
        self.assertEqual(s["disk"], "/dev/nvme0n1")
        self.assertEqual(s["network"]["address"], "192.168.1.20/24")
        self.assertFalse(s["ssh_password"])  # a key is there, so no password login by default

    def test_erase_must_be_confirmed(self):
        _, p = self.settings(GOOD.replace("confirm_erase: true", "confirm_erase: false"))
        self.assertTrue(any("confirm_erase" in x for x in p))

    def test_disk_is_never_guessed(self):
        _, p = self.settings(GOOD.replace("  disk: /dev/nvme0n1\n", ""))
        self.assertTrue(any("install.disk" in x for x in p))

    def test_lockout_is_refused(self):
        text = GOOD.replace("ssh_keys:\n  - ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabcdef me@laptop\n", "ssh_password_login: false\n")
        _, p = self.settings(text)
        self.assertTrue(any("lock you out" in x for x in p))

    def test_password_or_hash_needed(self):
        _, p = self.settings(GOOD.replace('password_hash: "$6$salt$hashhashhash"\n', ""))
        self.assertTrue(any("password" in x for x in p))
        _, p = self.settings(GOOD.replace("$6$salt$hashhashhash", "plain"))
        self.assertTrue(any("crypt hash" in x for x in p))

    def test_unknown_setting_is_reported(self):
        _, p = self.settings(GOOD + "hostnam: x\n")
        self.assertTrue(any("Unknown setting 'hostnam'" in x for x in p))

    def test_bad_values(self):
        _, p = self.settings(GOOD.replace("rack-01", "-bad name"))
        self.assertTrue(any("hostname" in x for x in p))
        _, p = self.settings(GOOD.replace("user: admin", "user: root"))
        self.assertTrue(any("user" in x for x in p))
        _, p = self.settings(GOOD.replace("192.168.1.20/24", "300.1.1.1/24"))
        self.assertTrue(any("network.address" in x for x in p))
        _, p = self.settings(GOOD.replace("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabcdef me@laptop", "not a key"))
        self.assertTrue(any("not an SSH public key" in x for x in p))

    def test_agent_needs_hub_and_token(self):
        _, p = self.settings(GOOD.replace("  token: abcdefghijklmnop1234\n", ""))
        self.assertTrue(any("fleet.token" in x for x in p))

    def test_keys_url_is_fetched_through_the_given_function(self):
        text = GOOD.replace("ssh_keys:", "ssh_keys_url: https://example.com/me.keys\nssh_keys:")
        s, p = self.settings(text, fetch_keys=lambda url: "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIzzzzzz web\n# c\n")
        self.assertEqual(p, [])
        self.assertEqual(len(s["ssh_keys"]), 2)

    def test_encrypt_needs_a_passphrase(self):
        _, p = self.settings(GOOD.replace("  confirm_erase: true\n", "  confirm_erase: true\n  encrypt: true\n"))
        self.assertTrue(any("luks_passphrase" in x for x in p))


class SourceTests(unittest.TestCase):
    def test_find_in_dirs_prefers_listed_names(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(A.find_in_dirs([d]))
            open(os.path.join(d, "heap-answers.conf"), "w").write("hostname = x\n")
            self.assertTrue(A.find_in_dirs([d]).endswith("heap-answers.conf"))

    def test_file_source_and_missing_file(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as f:
            f.write(GOOD)
        try:
            data, where = A.load(f.name)
            self.assertEqual(data["hostname"], "rack-01")
        finally:
            os.unlink(f.name)
        with self.assertRaises(A.AnswersError):
            A.load("/nonexistent/heap.yaml")

    def test_only_web_addresses_are_downloaded(self):
        with self.assertRaises(A.AnswersError):
            A.fetch_url("file:///etc/passwd")

    def test_scan_disks_reads_a_mounted_volume(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "heap-answers.yaml"), "w").write("hostname: from-stick\n")
            lsblk = json.dumps({"blockdevices": [{"path": "/dev/sdb", "type": "disk", "children": [{"path": "/dev/sdb1", "type": "part", "fstype": "vfat", "label": "HEAP-CONFIG", "mountpoint": d}]}]})
            run = lambda *a: type("R", (), {"stdout": lsblk, "returncode": 0})()
            text, where = A.scan_disks(run)
            self.assertIn("from-stick", text)
            self.assertIn("/dev/sdb1", where)


if __name__ == "__main__":
    unittest.main()
