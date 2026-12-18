"""heap-app: the server marketplace. Apps are containers run by podman; the same on both editions.

  heap-app list [--json]          what is installed and running
  heap-app install ID [--port N]  pull the image and start it
  heap-app remove ID [--purge]    stop it (and with --purge delete its data)
  heap-app update [ID]            pull newer images and restart the apps that changed
  heap-app show ID                notes and generated passwords
  heap-app start-all              what runs at start-up
"""
import argparse
import json
import os
import re
import secrets
import subprocess
import sys

STATE = os.environ.get("HEAP_APPS_STATE", "/var/lib/heap-apps")
CATALOG_PATHS = [os.environ.get("HEAP_CATALOG", ""), "/usr/share/heapos/fleet/catalog.json",
                 os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "catalog.json"),
                 os.path.join(os.path.dirname(os.path.abspath(__file__)), "catalog.json")]
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")


def catalog():
    for p in CATALOG_PATHS:
        if p and os.path.isfile(p):
            with open(p, encoding="utf-8") as f:
                return json.load(f)
    raise SystemExit("The app catalog was not found.")


def find(app_id):
    if not ID_RE.match(app_id or ""):
        raise SystemExit("'%s' is not an app name." % app_id)
    for a in catalog()["apps"]:
        if a["id"] == app_id:
            return a
    raise SystemExit("There is no app called '%s' in the catalog." % app_id)


def container_name(app_id):
    return "heap-app-" + app_id


def volume_name(app_id, vol):
    return "heap-%s-%s" % (app_id, vol)


def build_run_args(app, state):
    """The podman command that starts an app. Pure, so it can be tested."""
    a = ["podman", "run", "-d", "--name", container_name(app["id"]), "--restart=always",
         "--label", "heap.app=" + app["id"], "--pull=never"]
    if app.get("memory"):
        a += ["--memory", app["memory"]]
    if app.get("host_network"):
        a += ["--network", "host"]
    else:
        bind = "127.0.0.1" if app.get("local_only") else "0.0.0.0"
        chosen = state.get("ports", {})
        for p in app.get("ports", []):
            host = int(chosen.get("%s/%s" % (p["container"], p["proto"]), p["host"]))
            a += ["-p", "%s:%d:%d/%s" % (bind, host, p["container"], p["proto"])]
    for v in app.get("volumes", []):
        a += ["-v", "%s:%s" % (volume_name(app["id"], v["name"]), v["path"])]
    for cap in app.get("caps", []):
        a += ["--cap-add", cap]
    env = dict(app.get("env", {}))
    env.update(state.get("secrets", {}))
    for k in sorted(env):
        a += ["-e", "%s=%s" % (k, env[k])]
    a.append(app["image"])
    a += list(app.get("command", []))
    return a


def state_path(app_id):
    return os.path.join(STATE, app_id + ".json")


def load_state(app_id):
    try:
        with open(state_path(app_id), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save_state(app_id, state):
    os.makedirs(STATE, mode=0o700, exist_ok=True)
    tmp = state_path(app_id) + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, state_path(app_id))


def sh(*cmd, check=True, quiet=False):
    r = subprocess.run(cmd, text=True, stdout=None if not quiet else subprocess.PIPE, stderr=subprocess.STDOUT if quiet else None)
    if check and r.returncode != 0:
        raise SystemExit("%s failed (%d)." % (" ".join(cmd[:3]), r.returncode))
    return r


def out(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def port_busy(port, proto="tcp"):
    flag = "-ltn" if proto == "tcp" else "-lun"
    return re.search(r"[:.]%d\s" % port, out("ss", flag)) is not None


def cmd_install(app_id, port=None):
    app = find(app_id)
    if load_state(app_id):
        raise SystemExit("%s is already installed." % app["name"])
    state = {"installed": True, "ports": {}, "secrets": {s: secrets.token_urlsafe(18) for s in app.get("secrets", [])}}
    if not app.get("host_network"):
        for i, p in enumerate(app.get("ports", [])):
            host = port if (port and i == 0) else p["host"]
            if port_busy(host, p["proto"]):
                raise SystemExit("Port %d is already used on this server. Choose another: heap-app install %s --port N" % (host, app_id))
            state["ports"]["%s/%s" % (p["container"], p["proto"])] = host
    print("Downloading %s ..." % app["image"], flush=True)
    sh("podman", "pull", "-q", app["image"])
    save_state(app_id, state)
    try:
        sh(*build_run_args(app, state))
    except SystemExit:
        os.unlink(state_path(app_id))
        raise
    print("%s is running." % app["name"])
    for line in endpoints(app, state):
        print(line)
    return 0


def endpoints(app, state):
    lines = []
    if app.get("host_network"):
        lines.append("Uses the server's network directly.")
    for p in app.get("ports", []):
        host = state["ports"].get("%s/%s" % (p["container"], p["proto"]), p["host"])
        if p["proto"] == "tcp":
            lines.append("Open port %d%s" % (host, " (this server only)" if app.get("local_only") else ""))
    return lines


def cmd_remove(app_id, purge=False):
    app = find(app_id)
    if not load_state(app_id):
        raise SystemExit("%s is not installed." % app["name"])
    sh("podman", "rm", "-f", "-t", "5", container_name(app_id), check=False)
    if purge:
        for v in app.get("volumes", []):
            sh("podman", "volume", "rm", "-f", volume_name(app_id, v["name"]), check=False)
    try:
        os.unlink(state_path(app_id))
    except OSError:
        pass
    print("%s was removed%s." % (app["name"], " together with its data" if purge else ". Its data is kept: install it again to get it back"))
    return 0


def image_id(image):
    return out("podman", "image", "inspect", "--format", "{{.Id}}", image).strip()


def cmd_update(app_id=None):
    ids = [app_id] if app_id else [f[:-5] for f in sorted(os.listdir(STATE)) if f.endswith(".json")] if os.path.isdir(STATE) else []
    changed = 0
    for i in ids:
        app, state = find(i), load_state(i)
        if not state:
            print("%s is not installed." % i)
            continue
        before = image_id(app["image"])
        r = sh("podman", "pull", "-q", app["image"], check=False)
        if r.returncode != 0:
            print("%s: the image could not be downloaded; keeping the current one." % app["name"])
            continue
        if image_id(app["image"]) == before:
            print("%s is up to date." % app["name"])
            continue
        sh("podman", "rm", "-f", "-t", "10", container_name(i), check=False)
        sh(*build_run_args(app, state))
        print("%s was updated." % app["name"])
        changed += 1
    print("%d app(s) updated." % changed)
    return 0


def cmd_list(as_json=False):
    running = {}
    raw = out("podman", "ps", "-a", "--filter", "label=heap.app", "--format", "json")
    try:
        for c in json.loads(raw or "[]"):
            running[c["Labels"]["heap.app"]] = c.get("State", "unknown")
    except (ValueError, KeyError, TypeError):
        pass
    rows = []
    if os.path.isdir(STATE):
        for f in sorted(os.listdir(STATE)):
            if not f.endswith(".json"):
                continue
            i = f[:-5]
            try:
                app = find(i)
            except SystemExit:
                continue
            st = load_state(i) or {}
            rows.append({"id": i, "name": app["name"], "state": running.get(i, "missing"), "image": app["image"],
                         "ports": [v for v in st.get("ports", {}).values()]})
    if as_json:
        print(json.dumps(rows))
    elif not rows:
        print("No apps are installed. See them all with: heap-app catalog")
    else:
        for r in rows:
            print("%-16s %-10s %s" % (r["id"], r["state"], ",".join(str(p) for p in r["ports"])))
    return 0


def cmd_show(app_id):
    app, st = find(app_id), load_state(app_id)
    if not st:
        raise SystemExit("%s is not installed." % app["name"])
    print(app["name"])
    if app.get("notes"):
        print(app["notes"])
    for line in endpoints(app, st):
        print(line)
    for k, v in st.get("secrets", {}).items():
        print("%s = %s" % (k, v))
    return 0


def cmd_start_all():
    if not os.path.isdir(STATE):
        return 0
    for f in sorted(os.listdir(STATE)):
        if not f.endswith(".json"):
            continue
        i = f[:-5]
        name = container_name(i)
        if sh("podman", "container", "exists", name, check=False).returncode == 0:
            sh("podman", "start", name, check=False, quiet=True)
        else:
            try:
                sh(*build_run_args(find(i), load_state(i) or {}), check=False)
            except SystemExit:
                pass
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="heap-app", description="Install and manage server apps.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list"); p.add_argument("--json", action="store_true")
    p = sub.add_parser("catalog")
    p = sub.add_parser("install"); p.add_argument("id"); p.add_argument("--port", type=int)
    p = sub.add_parser("remove"); p.add_argument("id"); p.add_argument("--purge", action="store_true")
    p = sub.add_parser("update"); p.add_argument("id", nargs="?")
    p = sub.add_parser("show"); p.add_argument("id")
    sub.add_parser("start-all")
    a = ap.parse_args(argv)
    if a.cmd == "catalog":
        for x in catalog()["apps"]:
            print("%-16s %s" % (x["id"], x["summary"]))
        return 0
    if a.cmd == "list":
        return cmd_list(a.json)
    if os.geteuid() != 0 and "HEAP_APPS_STATE" not in os.environ:
        os.execvp("sudo", ["sudo", "-n"] + sys.argv)
    return {"install": lambda: cmd_install(a.id, a.port), "remove": lambda: cmd_remove(a.id, a.purge),
            "update": lambda: cmd_update(a.id), "show": lambda: cmd_show(a.id), "start-all": cmd_start_all}[a.cmd]()


if __name__ == "__main__":
    raise SystemExit(main())
