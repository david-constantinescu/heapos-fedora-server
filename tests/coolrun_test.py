"""scripts/coolrun.sh pauses a job above the stop temperature and lets it go below the resume temperature."""
import os
import pathlib
import subprocess
import tempfile
import time
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "coolrun.sh"


class CoolrunTest(unittest.TestCase):
    def run_cool(self, command, temp):
        with tempfile.TemporaryDirectory() as tmp:
            sensor = pathlib.Path(tmp) / "temp1_input"
            sensor.write_text(str(temp * 1000))
            env = dict(os.environ, COOLRUN_SENSORS=str(sensor))
            return subprocess.run(["bash", str(SCRIPT)] + command, env=env, capture_output=True, text=True, timeout=60)

    def test_cool_machine_just_runs_the_job_and_passes_its_exit_status(self):
        done = self.run_cool(["sh", "-c", "echo ran; exit 3"], 50)
        self.assertEqual(done.returncode, 3)
        self.assertIn("ran", done.stdout)
        self.assertNotIn("paused", done.stderr)

    def test_usage_without_a_command(self):
        done = self.run_cool([], 50)
        self.assertEqual(done.returncode, 2)

    def test_pauses_when_hot_and_continues_when_cool(self):
        with tempfile.TemporaryDirectory() as tmp:
            sensor = pathlib.Path(tmp) / "temp1_input"
            sensor.write_text("90000")
            env = dict(os.environ, COOLRUN_SENSORS=str(sensor))
            proc = subprocess.Popen(["bash", str(SCRIPT), "sleep", "12"], env=env, stderr=subprocess.PIPE, text=True)
            time.sleep(8)                      # at least one 5 s check while hot
            sensor.write_text("60000")         # cooled down
            _out, err = proc.communicate(timeout=60)
            self.assertIn("90 C, paused", err)
            self.assertIn("60 C, continuing", err)


if __name__ == "__main__":
    unittest.main()
