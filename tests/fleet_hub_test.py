import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "fleet"))
os.environ["HEAP_FLEET_PASSWORD"] = "correct horse battery"
os.environ["HEAP_FLEET_DISCOVERY"] = "0"
from heapfleet import agent, apps, discovery, hub as hubmod, metrics  # noqa: E402
from heapfleet.store import Store  # noqa: E402


def call(base, path, body=None, method=None, cookie=None, secret=None, header=True):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method or ("POST" if body is not None else "GET"))
    if data:
        req.add_header("Content-Type", "application/json")
    if header:
        req.add_header("X-HF", "1")
    if cookie:
        req.add_header("Cookie", cookie)
    if secret:
        req.add_header("Authorization", "Bearer " + secret)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}"), r.headers
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), e.headers


class HubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.httpd, cls.hub, cls.stop = hubmod.make_server(cls.dir, "127.0.0.1", 0)
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        st, _, h = call(cls.base, "/api/login", {"password": "correct horse battery"})
        assert st == 200
        cls.cookie = h["Set-Cookie"].split(";")[0]

    @classmethod
    def tearDownClass(cls):
        cls.stop.set()
        cls.httpd.shutdown()

    def test_dashboard_is_private(self):
        self.assertEqual(call(self.base, "/api/fleet")[0], 401)
        self.assertEqual(call(self.base, "/api/login", {"password": "nope"})[0], 401)
        self.assertEqual(call(self.base, "/api/fleet", cookie=self.cookie)[0], 200)

    def test_changes_need_the_header(self):
        self.assertEqual(call(self.base, "/api/tokens", {}, cookie=self.cookie, header=False)[0], 403)

    def test_enrol_report_command_roundtrip(self):
        st, made, _ = call(self.base, "/api/tokens", {"note": "t"}, cookie=self.cookie)
        self.assertEqual(st, 200)
        st, joined, _ = call(self.base, "/api/enroll", {"token": made["token"], "name": "test-box", "info": {"edition": "nixos"}})
        self.assertEqual(st, 200)
        # the token works once
        self.assertEqual(call(self.base, "/api/enroll", {"token": made["token"], "name": "again"})[0], 403)
        sid, secret = joined["id"], joined["secret"]
        self.assertEqual(call(self.base, "/api/agent/report", {}, secret="wrong")[0], 401)
        report = {"info": {"edition": "nixos", "address": "10.0.0.5", "user": "admin"},
                  "metrics": {"cpu": 12.5, "cores": 4, "load": [0.1], "mem": {"total": 8000, "used": 2000}, "disks": [{"mount": "/", "total": 100, "used": 40}], "rx": 5, "tx": 6},
                  "services": [{"name": "sshd", "state": "running", "description": ""}], "updates": {"result": "current"}, "failed": []}
        st, r, _ = call(self.base, "/api/agent/report", report, secret=secret)
        self.assertEqual((st, r["commands"]), (200, []))
        fleet = call(self.base, "/api/fleet", cookie=self.cookie)[1]
        row = [x for x in fleet["servers"] if x["id"] == sid][0]
        self.assertTrue(row["online"])
        self.assertEqual(row["cpu"], 12.5)
        # queue a command; the next report receives it, and a later one carries the result
        st, c, _ = call(self.base, f"/api/servers/{sid}/command", {"kind": "update"}, cookie=self.cookie)
        self.assertEqual(st, 200)
        r = call(self.base, "/api/agent/report", report, secret=secret)[1]
        self.assertEqual([x["kind"] for x in r["commands"]], ["update"])
        report["results"] = [{"id": c["id"], "ok": True, "output": "done"}]
        call(self.base, "/api/agent/report", report, secret=secret)
        detail = call(self.base, f"/api/servers/{sid}", cookie=self.cookie)[1]
        self.assertEqual(detail["commands"][0]["status"], "done")

    def test_commands_are_checked(self):
        self.assertIsNotNone(hubmod.validate_command("destroy", {}))
        self.assertIsNotNone(hubmod.validate_command("service-restart", {"name": "a; reboot"}))
        self.assertIsNotNone(hubmod.validate_command("app-install", {"id": "../x"}))
        self.assertIsNone(hubmod.validate_command("app-install", {"id": "jellyfin", "port": 8096}))
        self.assertIsNone(hubmod.validate_command("upgrade", {}))

    def test_static_files_cannot_escape(self):
        req = urllib.request.Request(self.base + "/..%2f..%2fetc/passwd")
        try:
            urllib.request.urlopen(req, timeout=5)
            self.fail("served a file outside the dashboard")
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 404)

    def test_index_is_served(self):
        with urllib.request.urlopen(self.base + "/", timeout=5) as r:
            self.assertIn(b"HeapOS Fleet", r.read())


class StoreTests(unittest.TestCase):
    def test_password_hash_and_tokens(self):
        s = Store(":memory:")
        s.set_admin_password("a long enough one")
        self.assertTrue(s.check_admin("a long enough one"))
        self.assertFalse(s.check_admin("another"))
        t = s.new_token(uses=2)
        self.assertTrue(s.use_token(t) and s.use_token(t))
        self.assertFalse(s.use_token(t))

    def test_offline_sweep_and_events(self):
        s = Store(":memory:")
        sid, _ = s.enroll("a", {})
        s.record(sid, {"metrics": {"cpu": 1}})
        s.x("update servers set last_seen=last_seen-100 where id=?", sid)
        self.assertEqual(s.sweep(), 1)
        self.assertFalse(s.one("select online from servers where id=?", sid)["online"])
        s.record(sid, {"metrics": {"cpu": 1}})
        kinds = [e["kind"] for e in s.events()]
        self.assertIn("offline", kinds)
        self.assertIn("online", kinds)


class MetricsTests(unittest.TestCase):
    def test_cpu_and_memory(self):
        a = metrics.parse_cpu("cpu  100 0 100 800 0 0 0 0\n")
        b = metrics.parse_cpu("cpu  200 0 200 1000 0 0 0 0\n")
        self.assertEqual(metrics.cpu_percent(a, b), 50.0)
        m = metrics.parse_mem("MemTotal: 1000 kB\nMemAvailable: 400 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n")
        self.assertEqual((m["total"], m["used"]), (1024000, 614400))

    def test_net_skips_loopback_and_containers(self):
        text = "h\nh\n    lo: 100 0 0 0 0 0 0 0 100 0\n  eth0: 5000 0 0 0 0 0 0 0 7000 0\nveth1: 9 0 0 0 0 0 0 0 9 0\n"
        self.assertEqual(metrics.parse_net(text), (5000, 7000))

    def test_services_and_mounts(self):
        self.assertEqual(metrics.parse_services("sshd.service loaded active running OpenSSH server\n")[0]["name"], "sshd")
        mounts = "/dev/sda2 / btrfs rw 0 0\ntmpfs /run tmpfs rw 0 0\n/dev/sda2 /home btrfs rw 0 0\n"
        self.assertEqual([m[1] for m in metrics.parse_mounts(mounts)], ["/"])


class AgentTests(unittest.TestCase):
    KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabc heap-fleet-hub"

    def test_hub_key_is_added_once_between_markers(self):
        with tempfile.TemporaryDirectory() as home:
            ok, _ = agent.authorize_key("admin", self.KEY, home)
            self.assertTrue(ok)
            agent.authorize_key("admin", self.KEY, home)
            text = open(os.path.join(home, ".ssh", "authorized_keys")).read()
            self.assertEqual(text.count(self.KEY), 1)
            self.assertIn(agent.MARK_BEGIN, text)

    def test_bad_keys_and_names_are_refused(self):
        self.assertFalse(agent.authorize_key("admin", "ssh-rsa x; whoami")[0])
        self.assertFalse(agent.authorize_key("../root", self.KEY)[0])

    def test_unknown_commands_do_nothing(self):
        ok, text = agent.execute({"kind": "format-disk", "args": {}})
        self.assertFalse(ok)
        self.assertFalse(agent.execute({"kind": "service-restart", "args": {"name": "x; reboot"}})[0])


class AppTests(unittest.TestCase):
    def setUp(self):
        apps.CATALOG_PATHS.insert(0, os.path.join(os.path.dirname(__file__), "..", "fleet", "catalog.json"))

    def tearDown(self):
        apps.CATALOG_PATHS.pop(0)

    def test_every_catalog_app_builds_a_command(self):
        seen = set()
        for a in apps.catalog()["apps"]:
            self.assertNotIn(a["id"], seen)
            seen.add(a["id"])
            self.assertRegex(a["id"], r"^[a-z0-9][a-z0-9-]*$")
            args = apps.build_run_args(a, {"ports": {}, "secrets": {s: "x" for s in a.get("secrets", [])}})
            self.assertEqual(args[:3], ["podman", "run", "-d"])
            self.assertIn(a["image"], args)
        self.assertGreaterEqual(len(seen), 20)

    def test_local_only_apps_bind_to_loopback(self):
        a = apps.find("postgres")
        self.assertIn("127.0.0.1:5432:5432/tcp", apps.build_run_args(a, {"ports": {}, "secrets": {}}))

    def test_chosen_port_wins(self):
        a = apps.find("jellyfin")
        args = apps.build_run_args(a, {"ports": {"8096/tcp": 9000}})
        self.assertIn("0.0.0.0:9000:8096/tcp", args)

    def test_unknown_app_stops(self):
        with self.assertRaises(SystemExit):
            apps.find("not-an-app")
        with self.assertRaises(SystemExit):
            apps.find("../etc")


class DiscoveryTests(unittest.TestCase):
    def test_hub_answers_a_broadcast_with_its_address(self):
        import socket
        import time
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        stop = threading.Event()
        old = discovery.PORT
        discovery.PORT = port  # answer on a free port for the test
        try:
            threading.Thread(target=discovery.answer_forever, args=(8470, stop), daemon=True).start()
            time.sleep(0.3)
            self.assertEqual(discovery.find(2, port, "127.0.0.1"), "http://127.0.0.1:8470")
        finally:
            stop.set()
            discovery.PORT = old


if __name__ == "__main__":
    unittest.main()
