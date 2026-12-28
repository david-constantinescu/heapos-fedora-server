"""The answers file: everything the installer would ask, in one text file.

Reads YAML (the simple subset below), INI-style .conf, or JSON, from a file, a web address, or any
disk that is plugged in, and turns it into one checked dictionary. No third-party YAML library,
because the installer image should not need one.

YAML subset: `key: value` maps nested by indentation, `- item` lists, `[a, b]` and `{a: b}` inline,
quoted strings, `|` block text, `#` comments, true/false/null/numbers.
"""
import json
import os
import re
import urllib.request

MAX_BYTES = 1_000_000
FILE_NAMES = ("heap-answers.yaml", "heap-answers.yml", "heap-answers.conf", "heap-answers.json")
DISK_LABELS = ("HEAP-CONFIG", "HEAP_CONFIG", "CIDATA", "OEMDRV")


class AnswersError(Exception):
    """A problem in plain words, ready to show to whoever wrote the file."""


# ---------------------------------------------------------------- reading text

def _scalar(text):
    t = text.strip()
    if t == "" or t in ("~", "null", "Null", "NULL"):
        return None
    if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'":
        inner = t[1:-1]
        if t[0] == '"':
            try:
                return json.loads(t)
            except ValueError:
                return inner
        return inner.replace("''", "'")
    low = t.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if re.fullmatch(r"-?\d+", t):
        return int(t)
    if re.fullmatch(r"-?\d+\.\d+", t):
        return float(t)
    if t[0] in "[{":
        return _inline(t)
    return t


def _split_top(text):
    parts, depth, quote, cur = [], 0, "", ""
    for ch in text:
        if quote:
            cur += ch
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
            cur += ch
        elif ch in "[{":
            depth += 1
            cur += ch
        elif ch in "]}":
            depth -= 1
            cur += ch
        elif ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur)
    return parts


def _inline(t):
    t = t.strip()
    if t.startswith("["):
        if not t.endswith("]"):
            raise AnswersError("A list written with [ ] is not closed: %s" % t[:40])
        return [_scalar(p) for p in _split_top(t[1:-1])]
    if not t.endswith("}"):
        raise AnswersError("A map written with { } is not closed: %s" % t[:40])
    out = {}
    for part in _split_top(t[1:-1]):
        key, sep, val = part.partition(":")
        if not sep:
            raise AnswersError("Expected key: value inside { }: %s" % part.strip())
        out[key.strip().strip("\"'")] = _scalar(val)
    return out


def _strip_comment(line):
    quote = ""
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i].rstrip()
    return line.rstrip()


def parse_yaml(text):
    raw = text.replace("\r\n", "\n").replace("\t", "  ").split("\n")
    lines = []  # (indent, content, original line number)
    i = 0
    while i < len(raw):
        line = raw[i]
        i += 1
        body = _strip_comment(line)
        if not body.strip() or body.strip() == "---":
            continue
        indent = len(body) - len(body.lstrip(" "))
        content = body.strip()
        # a block scalar (`key: |`, `key: >-`, `- |`): collect the more-indented lines that follow
        m = re.match(r"^(.*?)(?:^|\s)([|>])(-?)$", content)
        if m and (content.endswith(":") is False) and re.match(r"^(- |[^\s:][^:]*:\s)", content + " "):
            head, style, strip = m.group(1).rstrip(), m.group(2), m.group(3)
            block = []
            while i < len(raw):
                nxt = raw[i]
                if nxt.strip() == "":
                    block.append("")
                    i += 1
                    continue
                if len(nxt) - len(nxt.lstrip(" ")) <= indent:
                    break
                block.append(nxt)
                i += 1
            while block and block[-1] == "":
                block.pop()
            pad = min([len(b) - len(b.lstrip(" ")) for b in block if b.strip()] or [0])
            rows = [b[pad:] for b in block]
            value = "\n".join(rows) if style == "|" else " ".join(r for r in rows if r)
            if not strip:
                value += "\n"
            lines.append((indent, (head + " " if head else "") + json.dumps(value), i))
            continue
        lines.append((indent, content, i))
    if not lines:
        return {}
    value, pos = _block(lines, 0, lines[0][0])
    if pos != len(lines):
        raise AnswersError("Line %d is indented in a way that does not fit." % lines[pos][2])
    return value


def _block(lines, pos, indent):
    if lines[pos][1].startswith("- ") or lines[pos][1] == "-":
        return _seq(lines, pos, indent)
    return _map(lines, pos, indent)


def _seq(lines, pos, indent):
    out = []
    while pos < len(lines) and lines[pos][0] == indent and (lines[pos][1].startswith("- ") or lines[pos][1] == "-"):
        item = lines[pos][1][1:].strip()
        if item == "":
            if pos + 1 < len(lines) and lines[pos + 1][0] > indent:
                value, pos = _block(lines, pos + 1, lines[pos + 1][0])
                out.append(value)
                continue
            out.append(None)
            pos += 1
        elif re.match(r"^[A-Za-z0-9_.-]+:(\s|$)", item) and not item.startswith(("\"", "'")):
            # a map starting inside the list item: re-read it as a map at the deeper indent
            deeper = indent + 2
            lines[pos] = (deeper, item, lines[pos][2])
            value, pos = _map(lines, pos, deeper)
            out.append(value)
        else:
            out.append(_scalar(item))
            pos += 1
    return out, pos


def _map(lines, pos, indent):
    out = {}
    while pos < len(lines) and lines[pos][0] == indent:
        indent_, content, number = lines[pos]
        if content.startswith("- "):
            break
        m = re.match(r"^(\"[^\"]*\"|'[^']*'|[^:]+?):(?:\s+(.*))?$", content)
        if not m:
            raise AnswersError("Line %d is not 'name: value': %s" % (number, content[:50]))
        key = m.group(1).strip().strip("\"'")
        rest = m.group(2)
        pos += 1
        if rest is None or rest == "":
            if pos < len(lines) and (lines[pos][0] > indent or (lines[pos][0] == indent and lines[pos][1].startswith("- "))):
                value, pos = _block(lines, pos, lines[pos][0])
                out[key] = value
            else:
                out[key] = None
        else:
            out[key] = _scalar(rest)
        if key in out and isinstance(out[key], str) and False:
            pass
    return out, pos


def parse_conf(text):
    """key = value lines, [section] headers, dotted keys; lists are comma separated."""
    out, section = {}, None
    for number, line in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        body = _strip_comment(line).strip()
        if not body:
            continue
        m = re.fullmatch(r"\[([A-Za-z0-9_.-]+)\]", body)
        if m:
            section = m.group(1)
            continue
        key, sep, val = body.partition("=")
        if not sep:
            raise AnswersError("Line %d needs the form name = value: %s" % (number, body[:50]))
        path = ([section] if section else []) + key.strip().split(".")
        val = val.strip()
        value = [_scalar(p) for p in _split_top(val)] if "," in val and val[:1] not in "\"'[{" else _scalar(val)
        node = out
        for part in path[:-1]:
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                raise AnswersError("Line %d: %s is used both as a value and as a section." % (number, part))
        node[path[-1]] = value
    return out


def parse(text):
    stripped = text.lstrip("﻿ \t\r\n")
    if not stripped:
        raise AnswersError("The answers file is empty.")
    if stripped[0] in "{[" and stripped[:1] == "{":
        try:
            data = json.loads(text)
        except ValueError as e:
            raise AnswersError("The JSON in the answers file is broken: %s" % e)
    elif re.search(r"^\s*[A-Za-z0-9_.-]+\s*=", text, re.M) and not re.search(r"^\s*[A-Za-z0-9_.-]+:(\s|$)", text, re.M):
        data = parse_conf(text)
    else:
        data = parse_yaml(text)
    if not isinstance(data, dict):
        raise AnswersError("The answers file must be a list of name: value settings.")
    return data


# ---------------------------------------------------------------- finding the file

def fetch_url(url, sha256=None, timeout=20):
    if not re.match(r"^https?://", url):
        raise AnswersError("Only http:// and https:// addresses can be used: %s" % url)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "heapos-installer"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read(MAX_BYTES + 1)
    except Exception as e:
        raise AnswersError("The answers file could not be downloaded from %s (%s)." % (url, e))
    if len(data) > MAX_BYTES:
        raise AnswersError("The answers file is larger than 1 MB.")
    if sha256:
        import hashlib
        if hashlib.sha256(data).hexdigest() != sha256.lower():
            raise AnswersError("The downloaded answers file does not match the checksum you gave. Nothing was used.")
    return data.decode("utf-8", "replace")


def find_in_dirs(dirs):
    for d in dirs:
        for name in FILE_NAMES:
            p = os.path.join(d, name)
            if os.path.isfile(p):
                return p
    return None


def scan_disks(run=None):
    """Mount every plugged-in volume read-only for a moment and look for heap-answers.* in its top folder."""
    import subprocess
    import tempfile
    run = run or (lambda *a: subprocess.run(a, capture_output=True, text=True))
    out = run("lsblk", "-J", "-o", "PATH,TYPE,FSTYPE,LABEL,MOUNTPOINT,RM")
    try:
        devs = json.loads(out.stdout or "{}").get("blockdevices", [])
    except ValueError:
        devs = []
    flat = []

    def walk(items):
        for d in items:
            flat.append(d)
            walk(d.get("children", []))
    walk(devs)
    cands = [d for d in flat if d.get("fstype") in ("vfat", "exfat", "ext4", "ext3", "iso9660", "ntfs", "udf", "btrfs", "xfs")]
    # labelled volumes first, then the others
    cands.sort(key=lambda d: (d.get("label") or "") not in DISK_LABELS)
    for d in cands:
        mp = d.get("mountpoint")
        if mp and mp not in ("/", "/boot", "/boot/efi"):
            path = find_in_dirs([mp])
            if path:
                with open(path, encoding="utf-8", errors="replace") as f:
                    return f.read(MAX_BYTES), "%s on %s" % (os.path.basename(path), d["path"])
            continue
        if mp:
            continue
        tmp = tempfile.mkdtemp(prefix="heap-answers.")
        try:
            if run("mount", "-o", "ro", d["path"], tmp).returncode != 0:
                continue
            try:
                path = find_in_dirs([tmp])
                if path:
                    with open(path, encoding="utf-8", errors="replace") as f:
                        return f.read(MAX_BYTES), "%s on %s" % (os.path.basename(path), d["path"])
            finally:
                run("umount", tmp)
        finally:
            try:
                os.rmdir(tmp)
            except OSError:
                pass
    raise AnswersError("No heap-answers.yaml (or .conf, .json) was found on any plugged-in disk.")


def load(source, sha256=None):
    """source: a path, an http(s) address, 'auto' (look on every disk), or DEVICE:PATH like /dev/sdb1:/heap.yaml."""
    if source in ("auto", "scan", ""):
        text, where = scan_disks()
        return parse(text), where
    if re.match(r"^https?://", source):
        if "#sha256=" in source and not sha256:
            source, _, sha256 = source.partition("#sha256=")
        return parse(fetch_url(source, sha256)), source
    m = re.match(r"^(/dev/[A-Za-z0-9/_.-]+):(/.+)$", source)
    if m:
        import subprocess
        import tempfile
        tmp = tempfile.mkdtemp(prefix="heap-answers.")
        try:
            if subprocess.run(["mount", "-o", "ro", m.group(1), tmp], capture_output=True).returncode != 0:
                raise AnswersError("The disk %s could not be opened." % m.group(1))
            try:
                p = os.path.join(tmp, m.group(2).lstrip("/"))
                if not os.path.isfile(p):
                    raise AnswersError("%s was not found on %s." % (m.group(2), m.group(1)))
                with open(p, encoding="utf-8", errors="replace") as f:
                    return parse(f.read(MAX_BYTES)), source
            finally:
                subprocess.run(["umount", tmp], capture_output=True)
        finally:
            try:
                os.rmdir(tmp)
            except OSError:
                pass
    if not os.path.isfile(source):
        raise AnswersError("The answers file %s does not exist." % source)
    with open(source, encoding="utf-8", errors="replace") as f:
        data = f.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise AnswersError("The answers file is larger than 1 MB.")
    return parse(data), source


# ---------------------------------------------------------------- checking

HOST_RE = re.compile(r"^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$")
USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,30}$")
ZONE_RE = re.compile(r"^[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*$")
LOCALE_RE = re.compile(r"^[a-z]{2,3}_[A-Z]{2}\.UTF-8$")
KEYBOARD_RE = re.compile(r"^[a-z]{2,8}(,[a-z]{2,8})*$")
KEY_RE = re.compile(r"^(ssh-(ed25519|rsa)|ecdsa-sha2-nistp(256|384|521)|sk-ssh-ed25519@openssh\.com|sk-ecdsa-sha2-nistp256@openssh\.com) [A-Za-z0-9+/]+=*( [^\x00-\x1f]*)?$")
CIDR_RE = re.compile(r"^(\d{1,3}\.){3}\d{1,3}/\d{1,2}$")
IP_RE = re.compile(r"^(\d{1,3}\.){3}\d{1,3}$")
HASH_RE = re.compile(r"^\$(6|y|5|2[aby])\$[./A-Za-z0-9$,=-]+$")
RESERVED_USERS = {"root", "nixos", "live", "nobody", "nogroup", "daemon", "messagebus", "sshd", "wheel", "users", "podman", "tty", "disk", "kvm"}
KNOWN_KEYS = {"edition", "install", "hostname", "user", "full_name", "password", "password_hash", "ssh_keys", "ssh_keys_url",
              "ssh_password_login", "timezone", "locale", "keyboard", "network", "updates", "fleet", "apps", "after_install", "version"}
ROLES = ("agent", "hub", "hub+agent", "none")


def _as_list(v):
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _valid_ip(s):
    return bool(IP_RE.match(s)) and all(int(p) <= 255 for p in s.split("."))


def normalize(raw, fetch_keys=None):
    """Check an answers dictionary. Returns (settings, problems). Settings use the installer's own names."""
    problems = []
    if not isinstance(raw, dict):
        return {}, ["The answers file must be a list of name: value settings."]
    for key in raw:
        if key not in KNOWN_KEYS:
            problems.append("Unknown setting '%s'. Known settings: %s." % (key, ", ".join(sorted(KNOWN_KEYS))))

    def get(name, default=None):
        v = raw.get(name)
        return default if v is None else v

    s = {}
    edition = str(get("edition", "server")).lower()
    if edition != "server":
        problems.append("edition must be 'server' (the desktop is installed from its own image).")
    s["config"] = "heap-server"

    inst = get("install", {}) or {}
    if not isinstance(inst, dict):
        problems.append("install: must contain settings such as disk and confirm_erase.")
        inst = {}
    disk = inst.get("disk")
    if disk in (None, ""):
        problems.append("install.disk is missing. Use a path like /dev/nvme0n1, or 'auto' to take the only internal drive.")
    elif disk != "auto" and not (isinstance(disk, str) and re.match(r"^/dev/[A-Za-z0-9/_.:-]+$", disk)):
        problems.append("install.disk must be a path starting with /dev/ (for example /dev/sda), or 'auto'.")
    s["disk"] = disk
    use = inst.get("use") or "whole"
    if use not in ("whole", "free", "partition", "shrink"):
        problems.append("install.use must be whole, free, partition or shrink.")
    part = inst.get("partition")
    if use in ("partition", "shrink") and not str(part or "").startswith("/dev/"):
        problems.append("install.partition must be a path like /dev/sda3 when install.use is %s." % use)
    size = inst.get("size_gb")
    if size is not None and (isinstance(size, bool) or not str(size).isdigit() or int(size) < 1):
        problems.append("install.size_gb must be a whole number of GB.")
        size = None
    s["disk_mode"] = use
    s["partition"] = part if use in ("partition", "shrink") else None
    s["size_gb"] = int(size) if use == "shrink" and size is not None else None
    if inst.get("confirm_erase") is not True:
        problems.append("install.confirm_erase must be true: an unattended install erases the drive and asks nothing.")
    s["encrypt"] = bool(inst.get("encrypt", False))
    s["luks_passphrase"] = inst.get("luks_passphrase")
    if s["encrypt"] and not (isinstance(s["luks_passphrase"], str) and len(s["luks_passphrase"]) >= 8):
        problems.append("install.luks_passphrase (at least 8 characters) is needed when install.encrypt is true.")

    host = str(get("hostname", "heap-server"))
    if not HOST_RE.match(host):
        problems.append("hostname '%s' cannot be used. Use letters, digits and hyphens." % host)
    s["host_name"] = host
    user = str(get("user", "admin"))
    if not USER_RE.match(user) or user in RESERVED_USERS or user.startswith(("systemd", "nixbld")):
        problems.append("user '%s' cannot be used. Use lower case letters, digits, - and _, starting with a letter." % user)
    s["username"] = user
    full = str(get("full_name", user))
    if ":" in full or any(ord(c) < 32 for c in full):
        problems.append("full_name must not contain a colon or control characters.")
    s["full_name"] = full

    pw, ph = get("password"), get("password_hash")
    if pw is not None and ph is not None:
        problems.append("Give either password or password_hash, not both.")
    if pw is None and ph is None:
        problems.append("password_hash (or password) is missing. Make a hash with: openssl passwd -6")
    if pw is not None and (not isinstance(pw, (str, int)) or len(str(pw)) < 6):
        problems.append("password needs at least 6 characters (a password_hash is safer in a file that travels).")
    if ph is not None and not (isinstance(ph, str) and HASH_RE.match(ph)):
        problems.append("password_hash must be a crypt hash such as the output of: openssl passwd -6")
    s["password"] = None if pw is None else str(pw)
    s["password_hash"] = ph

    keys = [str(k).strip() for k in _as_list(get("ssh_keys")) if str(k).strip()]
    # a block of keys, one per line
    split = []
    for k in keys:
        split.extend(x.strip() for x in k.splitlines() if x.strip() and not x.strip().startswith("#"))
    keys = split
    url = get("ssh_keys_url")
    if url:
        if not re.match(r"^https?://", str(url)):
            problems.append("ssh_keys_url must be an http:// or https:// address (for example https://github.com/NAME.keys).")
        elif fetch_keys is not None:
            try:
                keys.extend(x.strip() for x in fetch_keys(str(url)).splitlines() if x.strip() and not x.strip().startswith("#"))
            except AnswersError as e:
                problems.append(str(e))
    for k in keys:
        if not KEY_RE.match(k):
            problems.append("This is not an SSH public key: %s" % k[:50])
    seen, uniq = set(), []
    for k in keys:
        if k not in seen:
            seen.add(k)
            uniq.append(k)
    s["ssh_keys"] = uniq
    pwlogin = get("ssh_password_login")
    if pwlogin is None:
        pwlogin = not uniq
    if not isinstance(pwlogin, bool):
        problems.append("ssh_password_login must be true or false.")
    s["ssh_password"] = bool(pwlogin)
    if not uniq and not pwlogin:
        problems.append("No SSH key and no password login would lock you out of the server. Give ssh_keys or allow ssh_password_login.")

    tz = str(get("timezone", "UTC"))
    if not ZONE_RE.match(tz):
        problems.append("timezone '%s' is not a time zone name like Europe/Bucharest." % tz)
    s["timezone"] = tz
    loc = str(get("locale", "en_US.UTF-8"))
    if not LOCALE_RE.match(loc):
        problems.append("locale '%s' must look like en_US.UTF-8." % loc)
    s["locale"] = loc
    kb = str(get("keyboard", "us"))
    if not KEYBOARD_RE.match(kb):
        problems.append("keyboard '%s' must be a layout code such as us, de or ro." % kb)
    s["keyboard"] = kb

    net = get("network", {}) or {}
    if not isinstance(net, dict):
        problems.append("network: must contain mode, address, gateway and dns.")
        net = {}
    mode = str(net.get("mode", "dhcp")).lower()
    if mode not in ("dhcp", "static"):
        problems.append("network.mode must be dhcp or static.")
    nets = {"mode": mode, "interface": str(net.get("interface", "auto")), "address": None, "gateway": None, "dns": []}
    if mode == "static":
        a, g = net.get("address"), net.get("gateway")
        if not (isinstance(a, str) and CIDR_RE.match(a) and _valid_ip(a.split("/")[0]) and int(a.split("/")[1]) <= 32):
            problems.append("network.address must look like 192.168.1.20/24.")
        if not (isinstance(g, str) and _valid_ip(g)):
            problems.append("network.gateway must look like 192.168.1.1.")
        dns = [str(d) for d in _as_list(net.get("dns"))] or ["1.1.1.1"]
        for d in dns:
            if not _valid_ip(d):
                problems.append("network.dns entry '%s' is not an address." % d)
        nets.update(address=a, gateway=g, dns=dns)
    if not re.match(r"^(auto|[a-zA-Z0-9_.:-]{1,15})$", nets["interface"]):
        problems.append("network.interface must be auto or a name like enp3s0.")
    s["network"] = nets

    up = get("updates", {}) or {}
    if not isinstance(up, dict):
        problems.append("updates: must contain auto and security.")
        up = {}
    s["auto_update"] = bool(up.get("auto", True))
    s["security_updates"] = bool(up.get("security", True))

    fl = get("fleet", {}) or {}
    if not isinstance(fl, dict):
        problems.append("fleet: must contain role, hub and token.")
        fl = {}
    role = str(fl.get("role", "agent" if fl.get("hub") else "none")).lower()
    if role not in ROLES:
        problems.append("fleet.role must be one of: %s." % ", ".join(ROLES))
    hub, token = fl.get("hub"), fl.get("token")
    if role in ("agent", "hub+agent") and role != "hub+agent":
        if not (isinstance(hub, str) and re.match(r"^https?://[^\s/]+(:\d+)?(/.*)?$", hub)):
            problems.append("fleet.hub must be the hub's address, like https://fleet.example.com or http://192.168.1.10:8470.")
        if not (isinstance(token, str) and re.match(r"^[A-Za-z0-9_-]{16,128}$", token)):
            problems.append("fleet.token must be an enrolment token made in the dashboard (Add a server).")
    s["fleet"] = {"role": role, "hub": hub, "token": token,
                  "hub_password": fl.get("hub_password"), "hub_port": int(fl.get("hub_port", 8470) or 8470)}
    if role in ("hub", "hub+agent") and s["fleet"]["hub_password"] is not None and len(str(s["fleet"]["hub_password"])) < 10:
        problems.append("fleet.hub_password needs at least 10 characters (leave it out to get a generated one).")

    apps = [str(a) for a in _as_list(get("apps"))]
    for a in apps:
        if not re.match(r"^[a-z0-9][a-z0-9-]{0,40}$", a):
            problems.append("The app name '%s' is not a catalog id (lower case letters, digits and -)." % a)
    s["apps"] = apps

    after = str(get("after_install", "reboot")).lower()
    if after not in ("reboot", "poweroff", "none"):
        problems.append("after_install must be reboot, poweroff or none.")
    s["after_install"] = after
    return s, problems


def to_install_json(settings):
    """What the installer reads: the fields above, plus the machine description."""
    return json.dumps(settings, indent=1, sort_keys=True)


def main(argv=None):
    import argparse
    import sys
    ap = argparse.ArgumentParser(prog="heap-answers", description="Read and check a HeapOS answers file.")
    ap.add_argument("source", help="a file, an http(s) address, 'auto' (any plugged-in disk) or /dev/sdb1:/path")
    ap.add_argument("--sha256", help="refuse the file unless it has this checksum")
    ap.add_argument("--json", action="store_true", help="print the checked settings as JSON for the installer")
    a = ap.parse_args(argv)
    try:
        raw, where = load(a.source, a.sha256)
        settings, problems = normalize(raw, fetch_keys=lambda u: fetch_url(u))
    except AnswersError as e:
        print("ERROR %s" % e, file=sys.stderr)
        return 2
    if problems:
        for p in problems:
            print("ERROR %s" % p, file=sys.stderr)
        return 1
    if a.json:
        print(to_install_json(settings))
    else:
        print("OK  %s: %d settings checked, %d SSH keys, %d apps." % (where, len(raw), len(settings["ssh_keys"]), len(settings["apps"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
