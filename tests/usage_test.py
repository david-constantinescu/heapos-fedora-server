import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "apps", "dock"))
import usage  # noqa: E402


class UsageTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()

    def put(self, path, data):
        path = os.path.join(self.home, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as handle:
            json.dump(data, handle)

    def test_nothing_signed_in(self):
        self.assertFalse(usage.present(self.home))
        got = usage.read(self.home)
        self.assertIn("Not signed in", got["problem"])
        self.assertEqual((usage.short(got), got["claude"], got["opencode"]), ("–", 0, 0))

    def test_claude(self):
        self.put(".claude/.credentials.json", {"claudeAiOauth": {"accessToken": "t", "expiresAt": 4e12}})
        fetch = lambda url, token, headers: {"five_hour": {"utilization": 42.4, "resets_at": "2030-01-01T00:00:00Z"},
                                             "seven_day": {"utilization": 7}, "seven_day_sonnet": None}
        got = usage.claude(self.home, fetch)
        self.assertEqual([w[0] for w in got], ["Session", "Weekly"])
        self.assertEqual(usage.short({"windows": got}), "42%")

    def test_claude_run_out(self):
        self.put(".claude/.credentials.json", {"claudeAiOauth": {"accessToken": "t", "expiresAt": 1000}})
        with self.assertRaises(usage.Problem):
            usage.claude(self.home, lambda *a: self.fail("must not ask"))

    def test_last_reading_kept(self):
        usage.remember(self.home, [("Session", 42.0, 500.0), ("Weekly", 7.0, None)], now=100)
        self.assertEqual(usage.recall(self.home, now=200), ([("Session", 42.0, 500.0), ("Weekly", 7.0, None)], 100))
        later = usage.recall(self.home, now=600)[0]  # the session has reset since: nothing is known about it
        self.assertEqual(later, [("Weekly", 7.0, None)])
        self.assertEqual(usage.short({"windows": later}), "–")
        got = usage.read(self.home)  # not signed in: the kept numbers still show, with why they are old
        self.assertEqual([w[0] for w in got["windows"]], ["Weekly"])
        self.assertTrue(got["problem"] and got["as_of"])

    def test_today(self):
        now = 1800000000.0
        path = os.path.join(self.home, ".claude", "projects", "p", "s.jsonl")
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as handle:
            for name, at, used in (("a", now - 60, 100), ("a", now - 60, 140), ("b", now - 86400 * 2, 2000)):
                stamp = usage.datetime.fromtimestamp(at).astimezone().isoformat()
                handle.write(json.dumps({"timestamp": stamp, "requestId": name,
                                         "message": {"id": name, "usage": {"input_tokens": used}}}) + "\n")
        os.utime(path, (now, now))
        self.assertEqual(usage.today(usage.claude_entries, self.home, now), 140)
        self.assertEqual([usage.amount(n) for n in (8, 132212, 4100000)], ["8", "132.2k", "4.1M"])

    def test_resets(self):
        self.assertEqual(usage.resets(3600 + 120, now=0.1), "resets in 1 h 1 min")


if __name__ == "__main__":
    unittest.main()
