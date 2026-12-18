import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import installer_helpers as helpers
from installer_helpers import load_model

model = load_model()


class Wizard(unittest.TestCase):
    def test_click_through(self):
        # its own process: the stand-in gi must not leak into other tests
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "installer_ui_smoke.py")
        result = subprocess.run([sys.executable, "-B", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class Secrets(unittest.TestCase):
    def test_secret_files_are_private_and_removed(self):
        code = """
import os, stat, sys
sys.path.insert(0, sys.argv[1])
import model, system
choices = model.Choices()
choices.disk, choices.user, choices.full_name = {"path": "/dev/heaptest0"}, "ana", "Ana"
choices.password, choices.encrypt, choices.passphrase = "secret-1", True, "correct horse"
job = system.Install(choices)
assert [stat.S_IMODE(os.stat(p).st_mode) for p in job.secrets] == [0o600, 0o600]
assert "secret-1" not in " ".join(job.args) and "correct horse" not in " ".join(job.args)
system.engine_command = lambda args: ["/bin/echo", "STEP 1/7 Checking this computer"]
lines = []
assert job.run(lines.append) == 0
assert lines == ["STEP 1/7 Checking this computer"], lines
assert not any(os.path.exists(p) for p in job.secrets)
"""
        with tempfile.TemporaryDirectory() as folder:
            env = dict(os.environ, XDG_RUNTIME_DIR=folder)
            result = subprocess.run([sys.executable, "-B", "-c", code, os.path.join(helpers.ROOT, "apps", "installer")],
                                    env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
