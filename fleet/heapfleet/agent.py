"""The agent: runs on every server, reports every ten seconds, and does the few things the hub may ask."""
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

from . import metrics

STATE = os.environ.get("HEAP_FLEET_STATE", "/var/lib/heap-fleet")
AGENT_FILE = "agent.json"
MARK_BEGIN, MARK_END = "# BEGIN heap-fleet hub key", "# END heap-fleet hub key"
SERVICE_RE = re.compile(r"^[A-Za-z0-9@:._-]{1,80}$")
APP_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
# What each command runs. Nothing from the hub is ever passed to a shell.
FIXED = {"update": ["heap-helper", "update"], "upgrade": ["heap-helper", "upgrade"], "security": ["heap-helper", "security"],
         "app-update": ["heap-app", "update"]}


def post(url, body, secret=None, timeout=20):
    data = json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "User-Agent": "heap-fleet-agent"})
    if secret:
        req.add_header("Authorization", "Bearer " + secret)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error", "")
        except Exception:
            msg = ""
        raise RuntimeError(msg or "The hub answered %d." % e.code)
    except (urllib.error.URLError, OSError) as e:
        raise RuntimeError("The hub could not be reached (%s)." % getattr(e, "reason", e))


def load():
    try:
        with open(os.path.join(STATE, AGENT_FILE), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save(d):
    os.makedirs(STATE, mode=0o700, exist_ok=True)
    p = os.path.join(STATE, AGENT_FILE)
    fd = os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(d, f)
    os.replace(p + ".tmp", p)


def enroll(hub, token, name=None):
    hub = hub.rstrip("/")
    name = name or socket.gethostname()
    r = post(hub + "/api/enroll", {"token": token, "name": name, "info": metrics.info()})
    save({"hub": hub, "id": r["id"], "secret": r["secret"]})
    return r["id"]


def run_limited(cmd, timeout=3600):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode == 0, (r.stdout + r.stderr)[-3500:]
    except FileNotFoundError:
        return False, "%s is not installed on this server." % cmd[0]
    except subprocess.TimeoutExpired:
        return False, "It took longer than an hour and was stopped."


def authorize_key(user, key, home=None):
    """Put the hub's public key into the admin user's authorized_keys, between markers so it can be removed."""
    if not re.match(r"^ssh-ed25519 [A-Za-z0-9+/]+=* ?[^\n]*$", key or ""):
        return False, "The hub sent something that is not an SSH key."
    if not re.match(r"^[a-z_][a-z0-9_-]{0,30}$", user or ""):
        return False, "This server has no admin user to give the key to."
    home = home or os.path.expanduser("~" + user)
    d = os.path.join(home, ".ssh")
    os.makedirs(d, mode=0o700, exist_ok=True)
    p = os.path.join(d, "authorized_keys")
    try:
        text = open(p, encoding="utf-8").read()
    except OSError:
        text = ""
    text = re.sub(r"\n?%s.*?%s\n?" % (re.escape(MARK_BEGIN), re.escape(MARK_END)), "\n", text, flags=re.S).strip("\n")
    text = (text + "\n" if text else "") + "%s\n%s\n%s\n" % (MARK_BEGIN, key.strip(), MARK_END)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(p, 0o600)
    try:
        import pwd
        pw = pwd.getpwnam(user)
        os.chown(d, pw.pw_uid, pw.pw_gid)
        os.chown(p, pw.pw_uid, pw.pw_gid)
    except (ImportError, KeyError, PermissionError):
        pass
    return True, "The hub may now open a shell as %s." % user


def execute(cmd, hub_key="", user=""):
    kind, args = cmd.get("kind"), cmd.get("args") or {}
    if kind in FIXED:
        return run_limited(FIXED[kind])
    if kind == "reboot":
        subprocess.Popen(["systemd-run", "--on-active=5", "systemctl", "reboot"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True, "Restarting in five seconds."
    if kind == "refresh":
        return True, "Reporting now."
    if kind == "service-restart":
        name = str(args.get("name", ""))
        if not SERVICE_RE.match(name):
            return False, "That is not a service name."
        return run_limited(["systemctl", "restart", name + ".service" if not name.endswith(".service") else name], 120)
    if kind == "app-install":
        app = str(args.get("id", ""))
        if not APP_RE.match(app):
            return False, "That is not an app name."
        c = ["heap-app", "install", app]
        if isinstance(args.get("port"), int):
            c += ["--port", str(args["port"])]
        return run_limited(c, 1800)
    if kind == "app-remove":
        app = str(args.get("id", ""))
        if not APP_RE.match(app):
            return False, "That is not an app name."
        return run_limited(["heap-app", "remove", app] + (["--purge"] if args.get("purge") is True else []), 300)
    if kind == "authorize-hub-key":
        return authorize_key(user, hub_key)
    return False, "This server does not know the command '%s'." % kind


def report(col):
    return {"info": metrics.info(), "metrics": col.sample(), "services": metrics.services()[:80], "apps": metrics.apps_state(),
            "updates": metrics.update_status(), "failed": metrics.failed_units()}


def run_forever():
    cfg = load()
    if not cfg:
        print("This server has not joined a fleet: heap-fleet enroll --hub URL --token TOKEN", file=sys.stderr)
        return 1
    col = metrics.Collector()
    col.sample()
    results = []
    interval = 10
    backoff = 0
    while True:
        try:
            body = report(col)
            body["results"] = results
            r = post(cfg["hub"] + "/api/agent/report", body, cfg["secret"])
            results = []
            backoff = 0
            interval = max(5, min(60, int(r.get("interval", 10))))
            user = body["info"].get("user", "")
            for cmd in r.get("commands", []):
                ok, output = execute(cmd, r.get("hub_key", ""), user)
                results.append({"id": cmd["id"], "ok": ok, "output": output})
            if results:
                continue  # report the outcome straight away
        except RuntimeError as e:
            print(str(e), file=sys.stderr, flush=True)
            backoff = min(300, (backoff or 5) * 2)
        time.sleep(interval + backoff)
