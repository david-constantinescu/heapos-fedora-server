"""The hub: one small web server that holds the fleet's state and serves the dashboard.

Sign-in is one admin password. Agents never sign in: each has its own secret, made when it joined with a
one-time token. Everything the dashboard can make a server do is a short list of named commands.
"""
import json
import mimetypes
import os
import re
import secrets
import subprocess
import threading
import time
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import VERSION
from . import discovery
from .store import Store

WEB = os.environ.get("HEAP_FLEET_WEB") or next(
    (p for p in (os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "web"), "/usr/share/heapos/fleet/web") if os.path.isdir(p)), "")
MAX_BODY = 256 * 1024
# what the dashboard may ask a server to do; the agent checks again on its side
COMMANDS = {"update", "upgrade", "security", "reboot", "refresh", "authorize-hub-key", "service-restart", "app-install", "app-remove", "app-update"}
NAME_RE = re.compile(r"^[A-Za-z0-9@:._-]{1,80}$")
APP_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")


def validate_command(kind, args):
    """Returns an error text, or None when the command is allowed."""
    if kind not in COMMANDS:
        return "Unknown command."
    args = args or {}
    if kind == "service-restart" and not NAME_RE.match(str(args.get("name", ""))):
        return "A service name is needed."
    if kind in ("app-install", "app-remove") and not APP_RE.match(str(args.get("id", ""))):
        return "An app name is needed."
    if kind == "app-install" and args.get("port") is not None and not (isinstance(args["port"], int) and 1 <= args["port"] <= 65535):
        return "The port must be a number from 1 to 65535."
    return None


class Hub:
    def __init__(self, state_dir, public_url=""):
        self.dir = state_dir
        self.store = Store(os.path.join(state_dir, "hub.db"))
        self.public_url = public_url.rstrip("/")
        self.failures = {}
        self.failures_lock = threading.Lock()
        self.catalog = {}
        for p in (os.environ.get("HEAP_CATALOG", ""), os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "catalog.json"), "/usr/share/heapos/fleet/catalog.json"):
            if p and os.path.isfile(p):
                with open(p, encoding="utf-8") as f:
                    self.catalog = json.load(f)
                break
        self.ensure_admin()
        self.ensure_key()

    # ---- first start
    def ensure_admin(self):
        if self.store.get("admin"):
            return
        given = os.environ.get("HEAP_FLEET_PASSWORD")
        pwfile = os.environ.get("HEAP_FLEET_PASSWORD_FILE")  # a secret handed over by systemd or the installer
        if not given and pwfile and os.path.isfile(pwfile):
            with open(pwfile, encoding="utf-8") as f:
                given = f.readline().rstrip("\n") or None
        file = os.path.join(self.dir, "admin-password")
        if given:
            self.store.set_admin_password(given)
            return
        password = secrets.token_urlsafe(12)
        self.store.set_admin_password(password)
        fd = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(password + "\n")
        print("The dashboard password was made and saved in %s" % file, flush=True)

    def ensure_key(self):
        """The hub's own SSH key. Servers are told to trust it, so the hub can open a shell on them."""
        key = os.path.join(self.dir, "hub_ed25519")
        if not os.path.exists(key):
            try:
                subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "heap-fleet-hub", "-f", key], check=True, capture_output=True, timeout=30)
            except (OSError, subprocess.SubprocessError):
                return
        try:
            with open(key + ".pub", encoding="utf-8") as f:
                self.store.put("hub_pubkey", f.read().strip())
        except OSError:
            pass

    # ---- login throttle
    def too_many(self, ip):
        with self.failures_lock:
            n, first = self.failures.get(ip, (0, time.time()))
            if time.time() - first > 600:
                return False
            return n >= 8

    def fail(self, ip):
        with self.failures_lock:
            n, first = self.failures.get(ip, (0, time.time()))
            if time.time() - first > 600:
                n, first = 0, time.time()
            self.failures[ip] = (n + 1, first)

    # ---- the views
    def server_row(self, r, detail=False):
        latest = json.loads(r["latest"] or "{}")
        info = json.loads(r["info"] or "{}")
        mem = latest.get("mem") or {}
        disks = latest.get("disks") or []
        root = max(disks, key=lambda d: d.get("total", 0), default=None)
        row = {
            "id": r["id"], "name": r["name"], "online": bool(r["online"]), "last_seen": r["last_seen"], "enrolled": r["enrolled"],
            "edition": info.get("edition", ""), "os": info.get("os", ""), "address": info.get("address", ""), "kernel": info.get("kernel", ""),
            "cores": latest.get("cores"), "cpu": latest.get("cpu"), "mem_used": mem.get("used"), "mem_total": mem.get("total"),
            "disk_used": root and root["used"], "disk_total": root and root["total"], "rx": latest.get("rx"), "tx": latest.get("tx"),
            "load": latest.get("load"), "uptime": latest.get("uptime"), "temp": latest.get("temp"),
            "updates": json.loads(r["updates"] or "{}"), "failed": json.loads(r["failed"] or "[]"),
            "apps": json.loads(r["apps"] or "[]"), "note": r["note"],
        }
        if detail:
            row.update(info=info, latest=latest, services=json.loads(r["services"] or "[]"),
                       user=info.get("user", ""), ssh=info.get("ssh", True))
        return row

    def fleet(self):
        rows = [self.server_row(r) for r in self.store.q("select * from servers order by name")]
        for r in rows:
            r["spark"] = [round(p["cpu"]) for p in self.store.series(r["id"], 30, 40)]
        online = [r for r in rows if r["online"]]
        return {
            "version": VERSION, "servers": rows,
            "totals": {
                "servers": len(rows), "online": len(online),
                "cpu": round(sum(r["cpu"] or 0 for r in online) / len(online), 1) if online else 0,
                "mem_used": sum(r["mem_used"] or 0 for r in online), "mem_total": sum(r["mem_total"] or 0 for r in online),
                "rx": sum(r["rx"] or 0 for r in online), "tx": sum(r["tx"] or 0 for r in online),
                "failed": sum(len(r["failed"]) for r in online),
                "restart": sum(1 for r in online if (r["updates"] or {}).get("restart_needed")),
            },
        }

    def fleet_series(self, minutes):
        """Average CPU and summed network of all servers over time, for the top strip."""
        by = {}
        for r in self.store.q("select id from servers"):
            for p in self.store.series(r["id"], minutes, 90):
                b = by.setdefault(int(p["ts"] // max(1, minutes * 60 // 90)), [])
                b.append(p)
        out = []
        for k in sorted(by):
            ps = by[k]
            out.append({"ts": ps[-1]["ts"], "cpu": sum(p["cpu"] for p in ps) / len(ps), "mem": sum(p["mem"] for p in ps) / len(ps),
                        "rx": sum(p["rx"] for p in ps), "tx": sum(p["tx"] for p in ps)})
        return out

    def snippet(self, token, base):
        return ("fleet:\n  role: agent\n  hub: %s\n  token: %s\n" % (base, token))


class Handler(BaseHTTPRequestHandler):
    hub = None
    server_version = "HeapFleet"
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    # ---- plumbing
    def ip(self):
        return self.client_address[0]

    def send_json(self, obj, status=200, headers=None):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def fail(self, status, text):
        self.send_json({"error": text}, status)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ValueError("too large")
        raw = self.rfile.read(n) if n else b""
        return json.loads(raw) if raw else {}

    def cookie(self):
        c = cookies.SimpleCookie(self.headers.get("Cookie", ""))
        return c["hf"].value if "hf" in c else ""

    def signed_in(self):
        return self.hub.store.session_ok(self.cookie())

    def bearer(self):
        h = self.headers.get("Authorization", "")
        return h[7:] if h.startswith("Bearer ") else ""

    def base_url(self):
        if self.hub.public_url:
            return self.hub.public_url
        return "http://%s" % (self.headers.get("Host") or "localhost")

    # ---- routing
    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def do_DELETE(self):
        self.route("DELETE")

    def route(self, method):
        try:
            url = urlparse(self.path)
            path = url.path
            if path.startswith("/api/"):
                if method != "GET" and path not in ("/api/agent/report", "/api/enroll") and self.headers.get("X-HF") != "1":
                    return self.fail(403, "Missing header.")
                return self.api(method, path, parse_qs(url.query))
            if method != "GET":
                return self.fail(405, "Not allowed.")
            return self.static(path)
        except (ValueError, json.JSONDecodeError):
            return self.fail(400, "That request could not be read.")
        except BrokenPipeError:
            return
        except Exception as e:  # never take the hub down for one request
            try:
                self.fail(500, "Something went wrong in the hub: %s" % e.__class__.__name__)
            except OSError:
                pass

    def static(self, path):
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        full = os.path.normpath(os.path.join(WEB, rel))
        if not WEB or not full.startswith(os.path.normpath(WEB) + os.sep) or not os.path.isfile(full):
            return self.fail(404, "Not found.")
        with open(full, "rb") as f:
            data = f.read()
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text/") or ctype.endswith("javascript") else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def api(self, method, path, query):
        h, st = self.hub, self.hub.store
        # agents
        if path == "/api/enroll" and method == "POST":
            b = self.body()
            if not st.use_token(str(b.get("token", ""))):
                return self.fail(403, "That enrolment token is wrong, used or expired. Make a new one in the dashboard.")
            name = re.sub(r"[^A-Za-z0-9._-]", "", str(b.get("name", "server")))[:60] or "server"
            sid, secret = st.enroll(name, b.get("info") or {})
            return self.send_json({"id": sid, "secret": secret, "interval": 10})
        if path == "/api/agent/report" and method == "POST":
            row = st.server_by_secret(self.bearer())
            if not row:
                return self.fail(401, "Unknown server.")
            b = self.body()
            for r in b.get("results") or []:
                if isinstance(r, dict) and isinstance(r.get("id"), int):
                    st.finish_command(row["id"], r["id"], bool(r.get("ok")), str(r.get("output", "")))
            st.record(row["id"], b)
            return self.send_json({"commands": st.take_commands(row["id"]), "interval": 10, "hub_key": st.get("hub_pubkey", "")})
        # sign-in
        if path == "/api/login" and method == "POST":
            if h.too_many(self.ip()):
                return self.fail(429, "Too many wrong passwords. Wait ten minutes.")
            if not st.check_admin(str(self.body().get("password", ""))):
                h.fail(self.ip())
                return self.fail(401, "That password is not right.")
            token = st.new_session()
            return self.send_json({"ok": True}, headers={"Set-Cookie": "hf=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=43200" % token})
        if path == "/api/logout" and method == "POST":
            st.end_session(self.cookie())
            return self.send_json({"ok": True}, headers={"Set-Cookie": "hf=; Path=/; Max-Age=0"})
        if path == "/api/session":
            return self.send_json({"signed_in": self.signed_in(), "version": VERSION})
        if not self.signed_in():
            return self.fail(401, "Sign in first.")
        # dashboard
        if path == "/api/fleet" and method == "GET":
            data = h.fleet()
            data["series"] = h.fleet_series(int((query.get("minutes") or ["60"])[0]))
            return self.send_json(data)
        m = re.fullmatch(r"/api/servers/([0-9a-f]{12})", path)
        if m:
            row = st.one("select * from servers where id=?", m.group(1))
            if not row:
                return self.fail(404, "No such server.")
            if method == "DELETE":
                st.forget(m.group(1))
                return self.send_json({"ok": True})
            if method == "POST":
                note = str(self.body().get("note", ""))[:200]
                st.x("update servers set note=? where id=?", note, m.group(1))
                return self.send_json({"ok": True})
            d = h.server_row(row, detail=True)
            d["commands"] = st.commands(m.group(1), 20)
            d["hub_key"] = st.get("hub_pubkey", "")
            return self.send_json(d)
        m = re.fullmatch(r"/api/servers/([0-9a-f]{12})/series", path)
        if m and method == "GET":
            minutes = max(5, min(2880, int((query.get("minutes") or ["60"])[0])))
            return self.send_json({"series": st.series(m.group(1), minutes, 150)})
        m = re.fullmatch(r"/api/servers/([0-9a-f]{12})/command", path)
        if m and method == "POST":
            if not st.one("select id from servers where id=?", m.group(1)):
                return self.fail(404, "No such server.")
            b = self.body()
            err = validate_command(b.get("kind"), b.get("args"))
            if err:
                return self.fail(400, err)
            cid = st.queue(m.group(1), b["kind"], b.get("args"))
            return self.send_json({"id": cid})
        if path == "/api/events":
            return self.send_json({"events": st.events(int((query.get("limit") or ["40"])[0]))})
        if path == "/api/catalog":
            return self.send_json(h.catalog)
        if path == "/api/tokens" and method == "GET":
            return self.send_json({"tokens": st.list_tokens()})
        if path == "/api/tokens" and method == "POST":
            b = self.body()
            token = st.new_token(str(b.get("note", ""))[:80], hours=24, uses=max(1, min(50, int(b.get("uses", 1)))))
            base = self.base_url()
            return self.send_json({"token": token, "hub": base, "answers": h.snippet(token, base),
                                   "command": "sudo heap-fleet enroll --hub %s --token %s" % (base, token)})
        if path == "/api/password" and method == "POST":
            b = self.body()
            if not st.check_admin(str(b.get("current", ""))):
                return self.fail(403, "The current password is not right.")
            new = str(b.get("new", ""))
            if len(new) < 10:
                return self.fail(400, "The new password needs at least 10 characters.")
            st.set_admin_password(new)
            return self.send_json({"ok": True})
        return self.fail(404, "Not found.")


def sweeper(hub, stop):
    while not stop.wait(10):
        try:
            hub.store.sweep()
        except Exception:
            pass


def make_server(state_dir, host="0.0.0.0", port=8470, public_url=""):
    hub = Hub(state_dir, public_url)
    token_file = os.environ.get("HEAP_FLEET_SELF_TOKEN_FILE")
    if token_file:  # lets the server that runs the hub join its own fleet, with no typing
        fd = os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(hub.store.new_token("this server", hours=1, uses=1) + "\n")
    handler = type("H", (Handler,), {"hub": hub})
    httpd = ThreadingHTTPServer((host, port), handler)
    httpd.daemon_threads = True
    stop = threading.Event()
    threading.Thread(target=sweeper, args=(hub, stop), daemon=True).start()
    if os.environ.get("HEAP_FLEET_DISCOVERY", "1") == "1" and host not in ("127.0.0.1", "localhost"):
        discovery.start(port, stop)
    return httpd, hub, stop


def serve(state_dir, host, port, public_url=""):
    httpd, hub, stop = make_server(state_dir, host, port, public_url)
    print("HeapOS fleet hub on http://%s:%d" % (host, port), flush=True)
    try:
        httpd.serve_forever()
    finally:
        stop.set()
