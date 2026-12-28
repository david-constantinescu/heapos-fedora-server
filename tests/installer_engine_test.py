"""scripts/install.sh against an invented computer: nothing real is listed, mounted or written.

The last class runs the whole install path with every system tool replaced by a fake that only
records how it was called, on a copy of the script whose fixed paths point into a temporary folder.
"""
import json
import os
import pty
import select
import shutil
import stat
import subprocess
import tempfile
import time
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import installer_helpers as helpers
from installer_helpers import BUSY, ENGINE, FREE, STICK, device, environment, fake_bin, run_engine, tool

model = helpers.load_model()

CONTRACT_KEYS = {"fleet", "user", "fullName", "hostName", "disk", "encrypt", "timeZone", "locale", "keyboard",
                 "autoLogin", "autoUpdate", "nvidia", "nonfree", "extras", "accent", "sshKeys", "ssh", "sshPassword"}


@unittest.skipUnless(shutil.which("jq"), "jq is not installed")
class Disks(unittest.TestCase):
    def listing(self, disks, config="heap-desktop", boot=STICK + "p1"):
        with tempfile.TemporaryDirectory() as folder:
            env = environment(fake_bin(folder, disks, boot))
            result = run_engine(["--list-disks", "--config", config], env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return {d["path"]: d for d in json.loads(result.stdout)}

    def test_only_the_free_drive_is_usable(self):
        disks = self.listing(helpers.usual_machine())
        self.assertIsNone(disks[FREE]["reason"])
        self.assertIn("installer", disks[STICK]["reason"])
        self.assertIn("in use", disks[BUSY]["reason"])
        self.assertEqual(disks[FREE]["contents"], ["ntfs"])
        self.assertEqual(disks[FREE]["model"], "Test Drive")

    def test_installer_stick_is_refused_even_when_not_mounted(self):
        # the image was copied to memory: nothing is mounted from the stick
        for label, fstype in (("HEAP_INSTALL", "iso9660"), ("nixos-minimal-26.11-x86_64", "iso9660")):
            disks = self.listing([device(STICK, label=label, fstype=fstype)], boot="")
            self.assertIn("installer", disks[STICK]["reason"])

    def test_swap_read_only_small_and_virtual_devices(self):
        disks = self.listing([
            device("/dev/heaptest3", children=[device("/dev/heaptest3p1", "part", mounts=["[SWAP]"])]),
            device("/dev/heaptest4", ro=True),
            device("/dev/heaptest5", size=20_000_000_000),
            device("/dev/loop0"), device("/dev/zram0"), device("/dev/mmcblk0boot0"),
            device("/dev/sr0", "rom"), device("/dev/heaptest6", size=0),
        ])
        self.assertEqual(sorted(disks), ["/dev/heaptest3", "/dev/heaptest4", "/dev/heaptest5"])
        self.assertIn("in use", disks["/dev/heaptest3"]["reason"])
        self.assertIn("read-only", disks["/dev/heaptest4"]["reason"])
        self.assertIn("too small", disks["/dev/heaptest5"]["reason"])
        server = self.listing([device("/dev/heaptest5", size=20_000_000_000)], "heap-server")
        self.assertIsNone(server["/dev/heaptest5"]["reason"])

    def test_a_second_heap_installation_blocks_other_drives(self):
        old = device("/dev/heaptest7", children=[device("/dev/heaptest7p2", "part", partlabel="disk-main-root")])
        disks = self.listing([device(FREE), old])
        self.assertIn("/dev/heaptest7", disks[FREE]["reason"])
        self.assertIsNone(disks["/dev/heaptest7"]["reason"])


@unittest.skipUnless(shutil.which("jq"), "jq is not installed")
class Check(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        self.env = environment(fake_bin(self.folder, helpers.usual_machine()),
                               HEAP_ZONEINFO=os.path.join(self.folder, "no-zoneinfo"))

    def secret(self, name, value):
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(value + "\n")
        return path

    def choices(self, config):
        choices = model.Choices()
        choices.set_config(config)
        choices.disk = {"path": FREE, "size": 1, "model": "x"}
        choices.user, choices.full_name = "ana", "Ana O'Brien \"Pop\" $(id)"
        return choices

    def check(self, choices):
        password = self.secret("password", "pass word:1")
        luks = self.secret("luks", "correct horse") if choices.encrypt else None
        result = run_engine(choices.engine_args(password, luks) + ["--check"], self.env)
        for path in (password, luks):
            if path:
                self.assertFalse(os.path.exists(path), "secret file was left behind")
        self.assertNotIn("pass word", result.stdout + result.stderr)
        self.assertNotIn("correct horse", result.stdout + result.stderr)
        return result

    def settings(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        head, body = result.stdout.split("\n", 1)
        return head, json.loads(body)

    def test_what_the_wizard_sends_is_accepted(self):
        for config in (model.DESKTOP, model.SERVER):
            choices = self.choices(config)
            choices.encrypt = config == model.DESKTOP
            head, settings = self.settings(self.check(choices))
            self.assertEqual(head, f"CONFIG {config}")
            self.assertEqual(set(settings), CONTRACT_KEYS)
            self.assertEqual(settings["disk"], FREE)
            self.assertEqual(settings["fullName"], choices.full_name)
            self.assertEqual(settings["encrypt"], choices.encrypt)
            self.assertEqual(settings["autoLogin"], False)

    def test_defaults_and_short_names(self):
        head, settings = self.settings(run_engine(
            ["server", "--disk", FREE, "--user", "ana", "--check"], self.env))
        self.assertEqual(head, "CONFIG heap-server")
        self.assertEqual((settings["hostName"], settings["keyboard"], settings["accent"], settings["autoUpdate"]),
                         ("heap-server", "us", "#0A84FF", True))

    def test_remote_access_choices(self):
        key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGivenKeyForTheTestsOnly1234567890abcde test@mac"
        base = ["--config", "desktop", "--disk", FREE, "--user", "ana", "--check"]
        # a desktop with no key has no remote access; the password would be the only way in if it were on
        _, off = self.settings(run_engine(base, self.env))
        self.assertEqual((off["ssh"], off["sshKeys"]), (False, []))
        # a key given on the command line turns it on, key only
        _, on = self.settings(run_engine(base + ["--ssh-key", key], self.env))
        self.assertEqual((on["ssh"], on["sshKeys"], on["sshPassword"]), (True, [key], False))
        # a file of keys, with comments and a repeated line
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "keys.pub")
            with open(path, "w") as handle:
                handle.write("# my laptop\n%s\n%s\n\n" % (key, key))
            _, filed = self.settings(run_engine(base + ["--ssh-key-file", path, "--ssh-password-login"], self.env))
            self.assertEqual((filed["sshKeys"], filed["sshPassword"]), ([key], True))
        # a server is reached over SSH even before any key exists, so the password works
        _, server = self.settings(run_engine(
            ["--config", "server", "--disk", FREE, "--user", "ana", "--check"], self.env))
        self.assertEqual((server["ssh"], server["sshPassword"]), (True, True))
        # --no-ssh wins over keys
        _, none = self.settings(run_engine(base + ["--ssh-key", key, "--no-ssh"], self.env))
        self.assertEqual((none["ssh"], none["sshKeys"]), (False, []))

    def test_bad_keys_and_lockouts_are_refused(self):
        base = ["--config", "desktop", "--disk", FREE, "--user", "ana"]
        self.refused(base + ["--ssh-key", "not a key"], "not a public key")
        self.refused(base + ["--ssh-key", "ssh-ed25519 AAAA\nssh-rsa BBBB"], "not a public key")
        self.refused(base + ["--ssh-key-file", "/nonexistent/keys"], "cannot be read")
        self.refused(base + ["--ssh", "--no-ssh-password-login"], "lock you out")

    def refused(self, args, words):
        result = run_engine(args + ["--check"], self.env)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("ERROR", result.stdout)
        self.assertIn(words, result.stdout)

    def test_refusals(self):
        base = ["--config", "desktop", "--user", "ana"]
        self.refused(base, "No drive was chosen")
        self.refused(base + ["--disk", STICK], "installer is running from")
        self.refused(base + ["--disk", BUSY], "in use")
        self.refused(base + ["--disk", FREE + "p1"], "not a whole drive")
        self.refused(base + ["--disk", "/dev/nothing"], "not a whole drive")
        good = base + ["--disk", FREE]
        self.refused(good + ["--hostname", "bad name"], "computer name")
        self.refused(good + ["--full-name", "a:b"], "full name")
        self.refused(good + ["--keyboard", "us; reboot"], "keyboard")
        self.refused(good + ["--accent", "green"], "accent")
        self.refused(good + ["--locale", "english"], "language")
        self.refused(good + ["--timezone", "../etc/passwd"], "time zone")
        self.refused(["--config", "heap-nas", "--user", "ana", "--disk", FREE], "Choose what to install")
        self.refused(["--user", "root", "--config", "desktop", "--disk", FREE], "user name")

    def test_short_password(self):
        result = run_engine(["desktop", "--disk", FREE, "--user", "ana", "--password-file",
                             self.secret("password", "abc"), "--check"], self.env)
        self.assertIn("at least 6", result.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.folder, "password")))


@unittest.skipUnless(shutil.which("jq"), "jq is not installed")
class Alongside(unittest.TestCase):
    """A Windows drive with 50 GB unused at the end."""

    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        gb = 10 ** 9 // 512
        esp = {"node": FREE + "p1", "start": 2048, "size": 204800, "type": "C12A7328-F81F-11D2-BA4B-00A0C93EC93B"}
        windows = {"node": FREE + "p2", "start": 206848, "size": 60 * gb, "type": "EBD0A0A2-B9E5-4433-87C0-68B6B72699C7"}
        table = {"partitiontable": {"label": "gpt", "firstlba": 2048, "sectorsize": 512,
                                    "lastlba": 206848 + 110 * gb, "partitions": [esp, windows]}}
        disks = [device(FREE, size=120 * 10 ** 9, children=[device(FREE + "p1", "part", fstype="vfat"),
                                                             device(FREE + "p2", "part", fstype="ntfs")])]
        self.bin = fake_bin(folder, disks)
        tool(self.bin, "sfdisk", f"[ \"$2\" = {FREE} ] && echo '{json.dumps(table)}'")
        self.env = environment(self.bin)

    def check(self, *args):
        return run_engine(["desktop", "--disk", FREE, "--user", "ana", "--check"] + list(args), self.env)

    def test_the_drive_offers_free_space_and_the_windows_partition(self):
        result = run_engine(["--list-disks"], self.env)
        entry = json.loads(result.stdout)[0]
        self.assertGreater(entry["free"], 49 * 10 ** 9)
        self.assertEqual([p["path"] for p in entry["partitions"] if not p["reason"]], [FREE + "p2"])

    def test_modes(self):
        self.assertEqual(self.check("--disk-mode", "free").returncode, 0)
        self.assertEqual(self.check("--disk-mode", "partition", "--partition", FREE + "p2").returncode, 0)

    def test_the_start_up_partition_is_never_replaced(self):
        result = self.check("--disk-mode", "partition", "--partition", FREE + "p1")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("start-up partition", result.stdout)

    def test_a_partition_of_another_drive_is_refused(self):
        result = self.check("--disk-mode", "partition", "--partition", "/dev/other1")
        self.assertIn("is not a partition of", result.stdout)


    def shrink(self, probe=0, minimum=20 * 10 ** 9):
        tool(self.bin, "ntfs-3g.probe", f"exit {probe}")
        tool(self.bin, "ntfsresize", f"echo 'You might resize at {minimum} bytes or 1 MB (freeing 1 MB).'")

    def test_the_windows_partition_can_be_made_smaller(self):
        self.shrink()
        entry = json.loads(run_engine(["--list-disks"], self.env).stdout)[0]
        self.assertEqual([p["path"] for p in entry["partitions"] if p["shrink"]], [FREE + "p2"])
        info = json.loads(run_engine(["--shrink-info", "--partition", FREE + "p2"], self.env).stdout)
        self.assertIsNone(info["reason"])
        self.assertGreater(info["max_free"], 30 * 10 ** 9)
        self.assertEqual(self.check("--disk-mode", "shrink", "--partition", FREE + "p2", "--size", "30").returncode, 0)

    def test_shrink_refusals(self):
        for probe, words in ((14, "hibernation"), (15, "did not close it properly")):
            self.shrink(probe)
            result = self.check("--disk-mode", "shrink", "--partition", FREE + "p2")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(words, result.stdout)
        self.shrink(minimum=55 * 10 ** 9)
        self.assertIn("too full", self.check("--disk-mode", "shrink", "--partition", FREE + "p2").stdout)
        self.shrink()
        result = self.check("--disk-mode", "shrink", "--partition", FREE + "p2", "--size", "200")
        self.assertIn("can be freed", result.stdout)
        result = self.check("--disk-mode", "shrink", "--partition", FREE + "p1")
        self.assertIn("cannot be made smaller", result.stdout)


@unittest.skipUnless(shutil.which("jq") and shutil.which("git"), "jq and git are needed")
class SimulatedInstall(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        join = lambda *parts: os.path.join(self.folder, *parts)
        self.calls = join("calls")
        self.mnt = join("mnt")
        self.key = join("luks-key")
        self.marker = join("mounted")
        for name in ("efi", "source", "run", "mnt", "script/bin", "source/local"):
            os.makedirs(join(name), exist_ok=True)
        for name, body in (("source/flake.nix", "{ }"), ("source/local/stale", "old machine")):
            with open(join(name), "w", encoding="utf-8") as handle:
                handle.write(body)

        with open(ENGINE, encoding="utf-8") as handle:
            script = handle.read()
        for old, new in (("mnt=/mnt\n", f"mnt={self.mnt}\n"),
                         ("luks_key=/tmp/heap-luks-key ", f"luks_key={self.key} "),
                         ("marker=/run/heap-install.mounted", f"marker={self.marker}"),
                         ("/sys/firmware/efi", join("efi")),
                         ("/run/heap-install.lock", join("run", "lock"))):
            self.assertIn(old, script)
            script = script.replace(old, new)
        self.script = join("install.sh")
        with open(self.script, "w", encoding="utf-8") as handle:
            handle.write(script)

        self.bin = fake_bin(self.folder, helpers.usual_machine())
        record = f"echo \"$(basename \"$0\") $*\" >> '{self.calls}'"
        for name in ("curl", "flock", "chown", "cryptsetup", "sync"):
            tool(self.bin, name, record)
        tool(self.bin, "umount", record + f"; rm -f '{join('disk-ready')}'")
        tool(self.bin, "id", "echo 0")
        tool(self.bin, "mountpoint", record + f"; [ -e '{join('disk-ready')}' ]")
        tool(self.bin, "nixos-generate-config", record + "; echo '{ }'")
        tool(self.bin, "nixos-install", record + f"\n[ ! -e '{join('fail-install')}' ]")
        tool(self.bin, "nixos-enter", record + f"""
mkdir -p '{self.mnt}/etc'
IFS=: read -r user password
[ -n "$password" ] && echo "$user:\\$y\\$hashed:1:::::" > '{self.mnt}/etc/shadow'""")
        tool(join("script/bin"), "disko-destroy-format-mount", record.replace('$(basename "$0")', "disko") + f"""
touch '{join('disk-ready')}'
if [ -e '{self.key}' ]; then ls -l '{self.key}' | cut -c1-10 > '{join('key-mode')}'; cat '{self.key}' > '{join('key-seen')}'; fi""")
        tool(self.bin, "nix", record + f"""
shift 2
case "$*" in
  "flake lock "*) echo '{{}}' > "$3/flake.lock" ;;
  *disko.devices.disk.main.device) cat '{join('device')}' ;;
  *destroyFormatMount) echo '{join('script')}' ;;
  *) echo /nix/store/fake ;;
esac""")
        self.write("device", FREE)
        self.env = environment(self.bin, HEAP_SOURCE=join("source"),
                               HEAP_ZONEINFO=join("no-zoneinfo"))

    def write(self, name, value):
        path = os.path.join(self.folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(value)
        return path

    def read(self, *parts):
        with open(os.path.join(self.folder, *parts), encoding="utf-8") as handle:
            return handle.read()

    def install(self, *extra):
        password = self.write("password", "s3cret-pw\n")
        args = ["--config", "desktop", "--disk", FREE, "--user", "ana", "--password-file", password, "--yes"]
        result = run_engine(args + list(extra), self.env, self.script)
        self.assertFalse(os.path.exists(password))
        self.assertFalse(os.path.exists(self.key))
        self.assertNotIn("s3cret-pw", result.stdout + result.stderr)
        return result

    def test_whole_path(self):
        luks = self.write("passphrase", "correct horse\n")
        result = self.install("--encrypt", "--luks-file", luks, "--keyboard", "ro")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        steps = [model.parse_step(line) for line in result.stdout.splitlines() if model.parse_step(line)]
        self.assertEqual([title for _, _, title in steps], model.ENGINE_STEPS)
        self.assertIn("DONE", result.stdout)

        calls = self.read("calls").splitlines()
        first = lambda words: next(i for i, call in enumerate(calls) if words in call)
        erase = first("disko --yes-wipe-all-disks")
        # everything is evaluated and downloaded before the drive is touched
        for words in ("nixos-generate-config", "disk.main.device", "toplevel.drvPath", "destroyFormatMount"):
            self.assertLess(first(words), erase, words)
        self.assertLess(erase, first("nixos-install --root"))
        self.assertIn("--no-root-passwd --no-channel-copy", calls[first("nixos-install --root")])
        self.assertNotIn("s3cret-pw", "\n".join(calls))

        self.assertEqual(self.read("key-seen"), "correct horse")
        self.assertEqual(self.read("key-mode").strip(), "-rw-------")

        etc = os.path.join(self.mnt, "etc", "heap")
        self.assertEqual(self.read(etc, "local", "config-name"), "heap-desktop\n")
        settings = json.loads(self.read(etc, "local", "machine.json"))
        self.assertEqual(set(settings), CONTRACT_KEYS)
        self.assertEqual((settings["disk"], settings["encrypt"], settings["keyboard"]), (FREE, True, "ro"))
        self.assertIn("lib.mkForce m.disk", self.read(etc, "local", "hardware.nix"))
        self.assertTrue(os.path.isfile(os.path.join(etc, "local", "hardware-scan.nix")))
        self.assertFalse(os.path.exists(os.path.join(etc, "local", "stale")))
        self.assertTrue(os.path.isdir(os.path.join(etc, ".git")))
        self.assertTrue(os.path.isfile(os.path.join(etc, "flake.lock")))
        self.assertEqual(stat.S_IMODE(os.stat(etc).st_mode), 0o755)
        self.assertFalse(os.path.exists(self.marker))

    def test_a_description_that_names_another_drive_stops_before_erasing(self):
        self.write("device", "/dev/sda")
        result = self.install()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("would erase /dev/sda", result.stdout)
        self.assertNotIn("disko ", self.read("calls"))

    def test_a_failed_install_releases_the_drive(self):
        self.write("fail-install", "")
        result = self.install()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('ERROR "Installing HeapOS" did not finish.', result.stdout)
        self.assertIn("umount -R " + self.mnt, self.read("calls"))

    def type_into(self, answers):
        """Run the text installer on a pseudo terminal, answering each question as it appears."""
        master, slave = pty.openpty()
        process = subprocess.Popen(["bash", self.script], env=self.env, stdin=slave, stdout=slave, stderr=slave,
                                   close_fds=True, start_new_session=True)
        os.close(slave)
        output, position = b"", 0
        try:
            def read_until(question):
                nonlocal output, position
                deadline = time.time() + 30
                while question.encode() not in output[position:]:
                    ready = select.select([master], [], [], 1)[0]
                    if ready:
                        try:
                            chunk = os.read(master, 4096)
                        except OSError:
                            chunk = b""
                        if not chunk:
                            break
                        output += chunk
                    if time.time() > deadline:
                        break
                found = output.find(question.encode(), position)
                self.assertGreaterEqual(found, 0, f"never asked {question!r}:\n{output.decode(errors='replace')}")
                position = found + len(question)

            for question, answer in answers:
                read_until(question)
                time.sleep(0.05)
                os.write(master, (answer + "\n").encode())
            while True:
                if select.select([master], [], [], 1)[0]:
                    try:
                        chunk = os.read(master, 4096)
                    except OSError:
                        break
                    if not chunk:
                        break
                    output += chunk
                elif process.poll() is not None:
                    break
            process.wait(timeout=30)
        finally:
            if process.poll() is None:
                process.kill()
            os.close(master)
        return process.returncode, output.decode(errors="replace")

    QUESTIONS = [("Keyboard layout", ""), ("Time zone", ""), ("Language setting", ""),
                 ("Drive to install on", "/dev/nothing"), ("Drive to install on", FREE), ("User name", "ana"),
                 ("Your name", ""), ("Password for ana", "s3cret-pw"), ("Once more", "s3cret-pw"),
                 ("Computer name", ""), ("Accent colour", ""), ("Encrypt the drive", ""),
                 ("Install updates", ""), ("Sign in automatically", "y"), ("NVIDIA", "")]

    def test_text_installer(self):
        status, output = self.type_into(self.QUESTIONS + [("to erase it, or anything else", "heaptest0")])
        self.assertEqual(status, 0, output)
        self.assertNotIn("s3cret-pw", output)
        settings = json.loads(self.read("mnt", "etc", "heap", "local", "machine.json"))
        self.assertEqual((settings["user"], settings["hostName"], settings["autoLogin"], settings["autoUpdate"]),
                         ("ana", "heap-desktop", True, True))

    def test_text_installer_stops_without_the_drive_name(self):
        status, output = self.type_into(self.QUESTIONS + [("to erase it, or anything else", "yes")])
        self.assertNotEqual(status, 0, output)
        self.assertIn("Nothing was changed", output)
        self.assertNotIn("disko ", self.read("calls"))

    def test_without_yes_and_without_a_keyboard_nothing_happens(self):
        result = run_engine(["--config", "desktop", "--disk", FREE, "--user", "ana"], self.env, self.script)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ERROR", result.stdout)
        self.assertFalse(os.path.exists(self.calls) and "disko " in self.read("calls"))


if __name__ == "__main__":
    unittest.main()
