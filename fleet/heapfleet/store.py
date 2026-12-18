"""The hub's database: servers, readings, commands, events, tokens and sign-ins. One SQLite file."""
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time

SCHEMA = """
create table if not exists servers(
  id text primary key, name text not null, secret_hash text not null, enrolled integer not null,
  last_seen integer, info text not null default '{}', latest text not null default '{}',
  services text not null default '[]', apps text not null default '[]', updates text not null default '{}',
  failed text not null default '[]', online integer not null default 0, note text not null default '');
create table if not exists metrics(server text not null, ts integer not null, cpu real, mem real, disk real, rx integer, tx integer, load real);
create index if not exists metrics_idx on metrics(server, ts);
create table if not exists commands(id integer primary key autoincrement, server text not null, kind text not null, args text not null default '{}',
  status text not null default 'pending', output text not null default '', created integer not null, finished integer, by text not null default '');
create table if not exists events(id integer primary key autoincrement, ts integer not null, server text, kind text not null, text text not null);
create table if not exists tokens(hash text primary key, note text, created integer not null, expires integer not null, uses_left integer not null);
create table if not exists sessions(hash text primary key, expires integer not null);
create table if not exists settings(k text primary key, v text not null);
"""

KEEP_METRICS = 3 * 24 * 3600
KEEP_EVENTS = 30 * 24 * 3600


def hash_secret(s):
    return hashlib.sha256(s.encode()).hexdigest()


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000)
    return "pbkdf2$%s$%s" % (salt, dk.hex())


def check_password(password, stored):
    try:
        _, salt, _ = stored.split("$")
    except ValueError:
        return False
    return hmac.compare_digest(hash_password(password, salt), stored)


class Store:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        if path != ":memory:":
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        with self.lock:
            self.db.execute("pragma journal_mode=wal")
            self.db.executescript(SCHEMA)
        if path != ":memory:":
            os.chmod(path, 0o600)

    def q(self, sql, *args):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def one(self, sql, *args):
        rows = self.q(sql, *args)
        return rows[0] if rows else None

    def x(self, sql, *args):
        with self.lock:
            return self.db.execute(sql, args)

    # ---- settings and the admin
    def get(self, k, default=None):
        r = self.one("select v from settings where k=?", k)
        return r["v"] if r else default

    def put(self, k, v):
        self.x("insert into settings(k,v) values(?,?) on conflict(k) do update set v=excluded.v", k, v)

    def set_admin_password(self, password):
        self.put("admin", hash_password(password))

    def check_admin(self, password):
        stored = self.get("admin")
        return bool(stored) and check_password(password, stored)

    # ---- sign-in sessions
    def new_session(self, hours=12):
        token = secrets.token_urlsafe(32)
        self.x("insert into sessions values(?,?)", hash_secret(token), int(time.time()) + hours * 3600)
        return token

    def session_ok(self, token):
        if not token:
            return False
        r = self.one("select expires from sessions where hash=?", hash_secret(token))
        return bool(r) and r["expires"] > time.time()

    def end_session(self, token):
        self.x("delete from sessions where hash=?", hash_secret(token))

    # ---- enrolment
    def new_token(self, note="", hours=24, uses=1):
        token = secrets.token_urlsafe(24)
        now = int(time.time())
        self.x("insert into tokens values(?,?,?,?,?)", hash_secret(token), note, now, now + hours * 3600, uses)
        return token

    def list_tokens(self):
        now = int(time.time())
        return [dict(r) for r in self.q("select note, created, expires, uses_left from tokens where expires>? and uses_left>0 order by created desc", now)]

    def use_token(self, token):
        h = hash_secret(token)
        with self.lock:
            r = self.one("select uses_left, expires from tokens where hash=?", h)
            if not r or r["expires"] < time.time() or r["uses_left"] < 1:
                return False
            self.db.execute("update tokens set uses_left=uses_left-1 where hash=?", (h,))
            return True

    def enroll(self, name, info):
        sid = secrets.token_hex(6)
        secret = secrets.token_urlsafe(32)
        self.x("insert into servers(id,name,secret_hash,enrolled,info) values(?,?,?,?,?)", sid, name, hash_secret(secret), int(time.time()), json.dumps(info))
        self.event(sid, "enrolled", "%s joined the fleet" % name)
        return sid, secret

    def server_by_secret(self, secret):
        if not secret:
            return None
        return self.one("select * from servers where secret_hash=?", hash_secret(secret))

    # ---- reports
    def record(self, sid, report):
        now = int(time.time())
        m = report.get("metrics") or {}
        mem = m.get("mem") or {}
        disks = m.get("disks") or []
        root = max(disks, key=lambda d: d.get("total", 0), default=None)
        mem_pct = 100.0 * mem.get("used", 0) / mem["total"] if mem.get("total") else 0.0
        disk_pct = 100.0 * root["used"] / root["total"] if root and root.get("total") else 0.0
        load = (m.get("load") or [0])[0]
        with self.lock:
            prev = self.one("select online, name from servers where id=?", sid)
            self.db.execute(
                "update servers set last_seen=?, info=?, latest=?, services=?, apps=?, updates=?, failed=?, online=1 where id=?",
                (now, json.dumps(report.get("info") or {}), json.dumps(m), json.dumps(report.get("services") or []),
                 json.dumps(report.get("apps") or []), json.dumps(report.get("updates") or {}), json.dumps(report.get("failed") or []), sid))
            self.db.execute("insert into metrics values(?,?,?,?,?,?,?,?)",
                            (sid, now, m.get("cpu", 0), mem_pct, disk_pct, m.get("rx", 0), m.get("tx", 0), load))
        if prev and not prev["online"]:
            self.event(sid, "online", "%s is back online" % prev["name"])

    def series(self, sid, minutes=60, points=120):
        since = int(time.time()) - minutes * 60
        rows = self.q("select ts,cpu,mem,disk,rx,tx,load from metrics where server=? and ts>=? order by ts", sid, since)
        if len(rows) > points:
            step = len(rows) / points
            out = []
            for i in range(points):
                chunk = rows[int(i * step): int((i + 1) * step)] or [rows[-1]]
                n = len(chunk)
                out.append({"ts": chunk[-1]["ts"], "cpu": sum(r["cpu"] for r in chunk) / n, "mem": sum(r["mem"] for r in chunk) / n,
                            "disk": chunk[-1]["disk"], "rx": sum(r["rx"] for r in chunk) / n, "tx": sum(r["tx"] for r in chunk) / n,
                            "load": sum(r["load"] for r in chunk) / n})
            return out
        return [dict(r) for r in rows]

    def sweep(self, offline_after=35):
        """Mark servers that went quiet. Returns how many changed."""
        now = int(time.time())
        n = 0
        for r in self.q("select id, name from servers where online=1 and (last_seen is null or last_seen<?)", now - offline_after):
            self.x("update servers set online=0 where id=?", r["id"])
            self.event(r["id"], "offline", "%s stopped reporting" % r["name"])
            n += 1
        self.x("delete from metrics where ts<?", now - KEEP_METRICS)
        self.x("delete from events where ts<?", now - KEEP_EVENTS)
        self.x("delete from sessions where expires<?", now)
        return n

    # ---- commands
    def queue(self, sid, kind, args, by="dashboard"):
        cur = self.x("insert into commands(server,kind,args,created,by) values(?,?,?,?,?)", sid, kind, json.dumps(args or {}), int(time.time()), by)
        return cur.lastrowid

    def take_commands(self, sid):
        rows = self.q("select id, kind, args from commands where server=? and status='pending' order by id", sid)
        for r in rows:
            self.x("update commands set status='sent' where id=?", r["id"])
        return [{"id": r["id"], "kind": r["kind"], "args": json.loads(r["args"])} for r in rows]

    def finish_command(self, sid, cid, ok, output):
        self.x("update commands set status=?, output=?, finished=? where id=? and server=?",
               "done" if ok else "failed", (output or "")[-4000:], int(time.time()), cid, sid)
        r = self.one("select kind from commands where id=?", cid)
        s = self.one("select name from servers where id=?", sid)
        if r and s:
            self.event(sid, "command", "%s on %s %s" % (r["kind"], s["name"], "finished" if ok else "failed"))

    def commands(self, sid=None, limit=30):
        if sid:
            rows = self.q("select * from commands where server=? order by id desc limit ?", sid, limit)
        else:
            rows = self.q("select * from commands order by id desc limit ?", limit)
        return [dict(r) for r in rows]

    # ---- events
    def event(self, sid, kind, text):
        self.x("insert into events(ts,server,kind,text) values(?,?,?,?)", int(time.time()), sid, kind, text)

    def events(self, limit=40):
        return [dict(r) for r in self.q("select ts, server, kind, text from events order by id desc limit ?", limit)]

    def forget(self, sid):
        for t in ("servers", "metrics", "commands"):
            self.x("delete from %s where %s=?" % (t, "id" if t == "servers" else "server"), sid)
