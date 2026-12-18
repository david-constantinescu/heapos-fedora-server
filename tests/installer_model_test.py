import os
import re
import tempfile
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from installer_helpers import ENGINE, load_model

model = load_model()


class ProgressTest(unittest.TestCase):
    def test_follows_the_real_work_and_never_goes_back(self):
        progress = model.InstallProgress()
        self.assertEqual(progress.feed("STEP 1/7 Checking this computer"), 0.0)
        progress.feed("STEP 5/7 Installing HeapOS")
        start = progress.fraction
        progress.feed("these 4 paths will be fetched (1.0 MiB download, 2.0 MiB unpacked):")
        for _ in range(2):
            progress.feed("copying path '/nix/store/x' from 'https://cache.nixos.org'...")
        self.assertAlmostEqual(progress.fraction, start + 0.71 / 2)
        self.assertEqual(progress.detail(), "2 of 4 parts")
        half = progress.fraction
        progress.feed("these 100 derivations will be built:")
        self.assertEqual(progress.fraction, half)
        progress.feed("STEP 7/7 Finishing up")
        self.assertAlmostEqual(progress.fraction, 0.96)


class Validation(unittest.TestCase):
    def test_user_names(self):
        self.assertEqual(model.user_error("alex"), "")
        self.assertEqual(model.user_error("a_b-2"), "")
        for bad in ("", "Alex", "2cool", "root", "nixos", "systemd-x", "a b", "x" * 40, "a:b"):
            self.assertNotEqual(model.user_error(bad), "", bad)

    def test_names_and_hosts(self):
        self.assertEqual(model.full_name_error("Ana Pop"), "")
        self.assertNotEqual(model.full_name_error("a:b"), "")
        self.assertNotEqual(model.full_name_error("   "), "")
        self.assertEqual(model.host_error("heap-desktop"), "")
        for bad in ("", "-a", "a-", "a.b", "a b"):
            self.assertNotEqual(model.host_error(bad), "", bad)

    def test_secrets(self):
        self.assertEqual(model.secret_error("secret1", "secret1", 6), "")
        self.assertIn("at least", model.secret_error("abc", "abc", 6))
        self.assertIn("do not match", model.secret_error("secret1", "secret2", 6))

    def test_username_suggestion(self):
        self.assertEqual(model.suggest_username("Ștefan Popescu"), "stefan")
        self.assertEqual(model.suggest_username("Alex"), "alex")
        self.assertEqual(model.suggest_username("42 Ana"), "")
        self.assertEqual(model.suggest_username(""), "")

    def test_accent(self):
        self.assertTrue(model.valid_accent("#0A84FF"))
        self.assertFalse(model.valid_accent("7DDB3B"))
        self.assertFalse(model.valid_accent("#7DDB3"))
        self.assertEqual(model.accent_foreground("#32D74B"), "#101312")
        self.assertEqual(model.accent_foreground("#202080"), "#ffffff")


class Parsing(unittest.TestCase):
    def test_steps_and_errors(self):
        self.assertEqual(model.parse_step("STEP 3/7 Downloading\n"), (3, 7, "Downloading"))
        self.assertIsNone(model.parse_step("copying path STEP 1/2"))
        self.assertEqual(model.parse_error("ERROR No internet."), "No internet.")
        self.assertIsNone(model.parse_error("error: build failed"))

    def test_step_list_matches_the_engine(self):
        with open(ENGINE, encoding="utf-8") as handle:
            script = handle.read()
        steps = re.findall(r'^\s*step (\d+) "([^"]+)"', script, re.M)
        self.assertEqual([title for _, title in steps], model.ENGINE_STEPS)
        self.assertEqual([int(n) for n, _ in steps], list(range(1, len(model.ENGINE_STEPS) + 1)))
        self.assertIn(f"total={len(model.ENGINE_STEPS)}\n", script)

    def test_wifi(self):
        output = ("*:70:WPA2:Home\n"
                  " :90:WPA2:Home\n"
                  " :40::Cafe\\: free\n"
                  " :55:WPA2 802.1X:Uni\n"
                  " :99:WPA2:\n")
        networks = model.parse_wifi(output)
        self.assertEqual([n["ssid"] for n in networks], ["Home", "Uni", "Cafe: free"])
        self.assertTrue(networks[0]["active"])
        self.assertTrue(networks[1]["enterprise"])
        self.assertFalse(networks[2]["secured"])

    def test_wifi_errors(self):
        self.assertEqual(model.wifi_error("Error: Connection activation failed: Secrets were required."),
                         "That password was not accepted.")
        self.assertEqual(model.wifi_error("Error: something odd"), "something odd")

    def test_nvidia(self):
        card = "01:00.0 VGA compatible controller [0300]: NVIDIA Corporation TU117 [10de:1f99] (rev a1)"
        audio = "01:00.1 Audio device [0403]: NVIDIA Corporation [10de:10fa]"
        self.assertTrue(model.has_nvidia(card))
        self.assertFalse(model.has_nvidia(audio))

    def test_timezones(self):
        with tempfile.TemporaryDirectory() as folder:
            with open(os.path.join(folder, "zone1970.tab"), "w", encoding="utf-8") as handle:
                handle.write("# comment\nRO\t+4426+02606\tEurope/Bucharest\nJP\t+353916+1394441\tAsia/Tokyo\n")
            self.assertEqual(model.list_timezones(folder), ["Asia/Tokyo", "Europe/Bucharest", "UTC"])

    def test_disk_description(self):
        disk = {"path": "/dev/sdb", "model": "Stick", "size": 64_000_000_000, "transport": "usb",
                "contents": ["ntfs"]}
        self.assertEqual(model.disk_title(disk), "Stick, 64 GB")
        self.assertIn("Windows", model.disk_details(disk))
        self.assertEqual(model.format_size(2_000_398_934_016), "2.0 TB")


class ChoicesTests(unittest.TestCase):
    def test_nothing_is_preselected(self):
        self.assertIsNone(model.Choices().disk)

    def test_edition_changes_follow_through(self):
        choices = model.Choices()
        choices.set_config(model.SERVER)
        self.assertEqual(choices.hostname, "heap-server")
        choices.set_config(model.DESKTOP)
        self.assertEqual((choices.hostname, choices.auto_login), ("heap-desktop", False))
        choices.hostname = "mybox"
        choices.set_config(model.SERVER)
        self.assertEqual(choices.hostname, "mybox")

    def test_server_drops_desktop_options(self):
        choices = model.Choices()
        choices.disk = {"path": "/dev/sda", "size": 1, "model": "x"}
        choices.auto_login = choices.nvidia = True
        choices.set_config(model.SERVER)
        args = choices.engine_args("/p")
        self.assertIn("--no-auto-login", args)
        self.assertIn("--no-nvidia", args)
        self.assertIn("--nonfree", args)
        self.assertNotIn("--luks-file", args)
        self.assertNotIn("Accent colour", dict(choices.summary()))

    def test_remote_access_follows_the_edition_and_the_keys(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            keys, none = os.path.join(folder, "keys"), os.path.join(folder, "empty")
            with open(keys, "w") as handle:
                handle.write("# comment\nssh-ed25519 AAAA me@mac\n")
            with open(none, "w") as handle:
                handle.write("# nothing here\n")
            self.assertTrue(model.stick_has_keys((os.path.join(folder, "missing"), keys)))
            self.assertFalse(model.stick_has_keys((none, os.path.join(folder, "missing"))))
        choices = model.Choices()
        choices.disk = {"path": "/dev/sda", "size": 1, "model": "x"}
        choices.set_config(model.SERVER)
        self.assertTrue(choices.remote)
        self.assertIn("--ssh", choices.engine_args("/p"))
        choices.ssh = False
        self.assertIn("--no-ssh", choices.engine_args("/p"))
        self.assertEqual(dict(choices.summary())["Remote access (SSH)"], "No")

    def test_saved_state_has_no_secrets(self):
        choices = model.Choices()
        choices.password, choices.passphrase = "hunter22", "correct horse"
        state = choices.to_state()
        self.assertNotIn("hunter22", state.values())
        self.assertNotIn("correct horse", state.values())
        restored = model.Choices()
        restored.load_state(dict(state, password="x", keyboard="ro"))
        self.assertEqual((restored.keyboard, restored.password), ("ro", ""))


if __name__ == "__main__":
    unittest.main()
