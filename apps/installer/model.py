"""Everything the installer decides that needs no display. No gi imports here."""
import json
import os
import re
import unicodedata

# Must match the step lines of scripts/install.sh (tests/installer checks this).
ENGINE_STEPS = [
    "Checking this computer",
    "Writing your settings",
    "Downloading and checking the system",
    "Preparing the drive",
    "Installing HeapOS",
    "Setting up your account",
    "Finishing up",
]

# Fedora edition: nothing is downloaded, and its engine names the third step accordingly
if os.path.exists("/usr/share/heapos/edition"):
    ENGINE_STEPS[2] = "Checking the drive"

DESKTOP = "heap-desktop"
SERVER = "heap-server"

EDITIONS = {
    DESKTOP: ("Desktop", "A full computer with windows, apps, a store and settings, for everyday use."),
    SERVER: ("Server", "No screen interface, only a text console and remote access, for a machine that runs services."),
}

# (locale, name shown)
LANGUAGES = [
    ("en_US.UTF-8", "English (United States)"),
    ("en_GB.UTF-8", "English (United Kingdom)"),
    ("ro_RO.UTF-8", "Română"),
    ("de_DE.UTF-8", "Deutsch (Deutschland)"),
    ("de_AT.UTF-8", "Deutsch (Österreich)"),
    ("de_CH.UTF-8", "Deutsch (Schweiz)"),
    ("fr_FR.UTF-8", "Français (France)"),
    ("fr_BE.UTF-8", "Français (Belgique)"),
    ("es_ES.UTF-8", "Español (España)"),
    ("es_MX.UTF-8", "Español (México)"),
    ("it_IT.UTF-8", "Italiano"),
    ("pt_PT.UTF-8", "Português (Portugal)"),
    ("pt_BR.UTF-8", "Português (Brasil)"),
    ("nl_NL.UTF-8", "Nederlands"),
    ("pl_PL.UTF-8", "Polski"),
    ("cs_CZ.UTF-8", "Čeština"),
    ("sk_SK.UTF-8", "Slovenčina"),
    ("hu_HU.UTF-8", "Magyar"),
    ("bg_BG.UTF-8", "Български"),
    ("el_GR.UTF-8", "Ελληνικά"),
    ("hr_HR.UTF-8", "Hrvatski"),
    ("sl_SI.UTF-8", "Slovenščina"),
    ("sv_SE.UTF-8", "Svenska"),
    ("nb_NO.UTF-8", "Norsk bokmål"),
    ("da_DK.UTF-8", "Dansk"),
    ("fi_FI.UTF-8", "Suomi"),
    ("et_EE.UTF-8", "Eesti"),
    ("lv_LV.UTF-8", "Latviešu"),
    ("lt_LT.UTF-8", "Lietuvių"),
    ("tr_TR.UTF-8", "Türkçe"),
    ("uk_UA.UTF-8", "Українська"),
    ("ru_RU.UTF-8", "Русский"),
]

# (XKB layout, name shown). Latin layouts only: user names and passwords need Latin letters.
KEYBOARDS = [
    ("us", "English (US)"),
    ("gb", "English (UK)"),
    ("ro", "Romanian"),
    ("md", "Moldovan"),
    ("de", "German"),
    ("at", "German (Austria)"),
    ("ch", "Swiss"),
    ("fr", "French"),
    ("be", "Belgian"),
    ("es", "Spanish"),
    ("latam", "Spanish (Latin America)"),
    ("it", "Italian"),
    ("pt", "Portuguese"),
    ("br", "Portuguese (Brazil)"),
    ("nl", "Dutch"),
    ("pl", "Polish"),
    ("cz", "Czech"),
    ("sk", "Slovak"),
    ("hu", "Hungarian"),
    ("hr", "Croatian"),
    ("si", "Slovenian"),
    ("se", "Swedish"),
    ("no", "Norwegian"),
    ("dk", "Danish"),
    ("fi", "Finnish"),
    ("ee", "Estonian"),
    ("lv", "Latvian"),
    ("lt", "Lithuanian"),
    ("tr", "Turkish"),
    ("ie", "Irish"),
    ("ca", "Canadian"),
]

ACCENTS = [
    ("#0A84FF", "Blue"), ("#BF5AF2", "Purple"), ("#FF375F", "Pink"), ("#FF453A", "Red"),
    ("#FF9F0A", "Orange"), ("#FFD60A", "Yellow"), ("#32D74B", "Green"), ("#8E8E93", "Graphite"),
]

RESERVED_USERS = {
    "root", "nixos", "live", "nobody", "nogroup", "daemon", "messagebus", "sshd", "greeter", "wheel", "users",
    "audio", "video", "networkmanager", "plex", "jackett", "avahi", "polkituser", "tty", "disk", "input",
    "kvm", "render", "lp", "scanner", "podman", "dialout", "ydotool",
}

MIN_PASSWORD = 6
MIN_PASSPHRASE = 8


# ---- validation: each returns "" when fine, otherwise what to tell the user -------------------

def user_error(name):
    if not name:
        return "Enter a user name."
    if not re.fullmatch(r"[a-z_][a-z0-9_-]{0,30}", name):
        return "Use lower case letters, digits, - and _ only, starting with a letter."
    if name in RESERVED_USERS or name.startswith(("systemd", "nixbld")):
        return f"The name {name} is used by the system. Choose another one."
    return ""


def full_name_error(name):
    if not name.strip():
        return "Enter your name."
    if ":" in name or any(unicodedata.category(c) == "Cc" for c in name):
        return "Your name cannot contain a colon."
    return ""


def host_error(name):
    if not name:
        return "Enter a name for this computer."
    if not re.fullmatch(r"[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", name):
        return "The computer name can use letters, digits and hyphens, and cannot start or end with a hyphen."
    return ""


def secret_error(value, again, minimum, what="password"):
    if len(value) < minimum:
        return f"The {what} needs at least {minimum} characters."
    if "\n" in value or "\r" in value:
        return f"The {what} cannot contain a line break."
    if value != again:
        return f"The two {what}s do not match."
    return ""


def valid_accent(value):
    return bool(re.fullmatch(r"#[0-9a-fA-F]{6}", value))


def accent_foreground(value):
    """Black or white, whichever is easier to read on the accent colour."""
    r, g, b = (int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    luminance = 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
    return "#101312" if luminance > 0.25 else "#ffffff"


def suggest_username(full_name):
    first = full_name.strip().split(" ")[0]
    ascii_name = unicodedata.normalize("NFKD", first).encode("ascii", "ignore").decode().lower()
    ascii_name = re.sub(r"[^a-z0-9_-]", "", ascii_name).lstrip("0123456789-")
    return ascii_name[:31]


# ---- engine output ----------------------------------------------------------------------------

def parse_step(line):
    """'STEP 3/7 Downloading' -> (3, 7, 'Downloading'), anything else -> None."""
    match = re.match(r"STEP (\d+)/(\d+) (.+)$", line.rstrip())
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), match.group(3)


class InstallProgress:
    """How far the installation is (0 to 1), read from the engine's output.

    Every step has a share of the bar. Inside "Installing HeapOS" nix says how many parts it will
    fetch and build, then names each one, so that step moves with the real work.
    """
    SHARES = (2, 2, 14, 5, 71, 2, 4)  # per ENGINE_STEPS, percent
    INSTALL = 5

    def __init__(self):
        self.step = self.total = self.done = 0
        self.copying = False  # Fedora: the parts are percents, already shown by the bar
        self.fraction = 0.0

    def feed(self, line):
        found = parse_step(line)
        if found:
            self.step = found[0]
        elif self.step == self.INSTALL and line.startswith("PROGRESS "):  # Fedora: percent copied
            percent = line[9:].strip()
            if percent.isdigit():
                self.copying = True
                self.total, self.done = 100, max(self.done, min(int(percent), 100))
        elif self.step == self.INSTALL:
            many = re.match(r"these (\d+) (?:paths will be fetched|derivations will be built)", line)
            if many:
                self.total += int(many.group(1))
            elif re.match(r"this (?:path will be fetched|derivation will be built)", line):
                self.total += 1
            elif line.startswith(("copying path '", "building '")):
                self.done += 1
        if 1 <= self.step <= len(self.SHARES):
            inside = 0.0
            if self.step == self.INSTALL and self.total:
                inside = self.SHARES[self.step - 1] * min(self.done / self.total, 1.0)
            value = (sum(self.SHARES[:self.step - 1]) + inside) / 100
            self.fraction = max(self.fraction, value)  # never goes backwards
        return self.fraction

    def detail(self):
        if self.step == self.INSTALL and self.total and not self.copying:
            return f"{min(self.done, self.total)} of {self.total} parts"
        return ""


def parse_error(line):
    return line[6:].strip() if line.startswith("ERROR ") else None


# ---- time zones, networks, drives -------------------------------------------------------------

def list_timezones(zoneinfo="/etc/zoneinfo"):
    zones = set()
    for name in ("zone1970.tab", "zone.tab"):
        try:
            with open(os.path.join(zoneinfo, name), encoding="utf-8") as handle:
                for line in handle:
                    fields = line.rstrip("\n").split("\t")
                    if not line.startswith("#") and len(fields) >= 3:
                        zones.add(fields[2])
        except OSError:
            continue
        if zones:
            break
    if not zones:
        try:
            import zoneinfo as zi
            zones = {z for z in zi.available_timezones() if "/" in z}
        except ImportError:
            pass
    zones.add("UTC")
    zones.add("Europe/Bucharest")
    return sorted(zones)


def split_terse(line):
    """Split a line of `nmcli -t` output: ':' separates, '\\' escapes."""
    fields, current, escaped = [], "", False
    for char in line:
        if escaped:
            current += char
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            fields.append(current)
            current = ""
        else:
            current += char
    fields.append(current)
    return fields


def parse_wifi(output):
    """Output of `nmcli -t -f IN-USE,SIGNAL,SECURITY,SSID device wifi list`."""
    networks = {}
    for line in output.splitlines():
        fields = split_terse(line)
        if len(fields) < 4 or not fields[3]:
            continue
        in_use, signal, security, ssid = fields[0] == "*", fields[1], fields[2], fields[3]
        entry = {
            "ssid": ssid,
            "signal": int(signal) if signal.isdigit() else 0,
            "secured": security not in ("", "--"),
            "enterprise": "802.1X" in security,
            "active": in_use,
        }
        old = networks.get(ssid)
        if old is None or (entry["active"], entry["signal"]) > (old["active"], old["signal"]):
            networks[ssid] = entry
    return sorted(networks.values(), key=lambda n: (not n["active"], -n["signal"], n["ssid"].lower()))


def signal_icon(signal):
    level = "excellent" if signal >= 75 else "good" if signal >= 50 else "ok" if signal >= 25 else "weak"
    return f"network-wireless-signal-{level}-symbolic"


def wifi_error(message):
    """nmcli's error text in plain words."""
    text = message.strip()
    if "Secrets were required" in text or "802-11-wireless-security" in text:
        return "That password was not accepted."
    if "No network with SSID" in text:
        return "That network is not in range."
    if "Timeout" in text or "timed out" in text:
        return "The network did not answer in time."
    return text.removeprefix("Error: ") or "Could not connect."


KEY_FILES = ("/etc/heap/installer/authorized_keys", "/usr/share/heapos/installer/authorized_keys")


def stick_has_keys(paths=KEY_FILES):
    """Whether the stick was made with SSH keys that may log in to what it installs."""
    for path in paths:
        try:
            with open(path, encoding="utf-8") as handle:
                if any(line.startswith(("ssh-", "ecdsa-", "sk-")) for line in handle):
                    return True
        except OSError:
            continue
    return False


def has_nvidia(lspci_output):
    """Input: `lspci -nn`."""
    return any("[10de:" in line and re.search(r"VGA compatible|3D controller|Display controller", line)
               for line in lspci_output.splitlines())


def format_size(size):
    size = int(size)
    if size >= 10 ** 12:
        return f"{size / 10 ** 12:.1f} TB"
    return f"{size / 10 ** 9:.0f} GB"


def parse_disks(text):
    disks = json.loads(text)
    return sorted(disks, key=lambda d: (d.get("reason") is not None, d["path"]))


def disk_title(disk):
    return f"{disk.get('model') or 'Drive'}, {format_size(disk['size'])}"


def disk_modes(disk):
    """The ways HeapOS can be put on a drive, as the engine reported it."""
    modes = [] if disk.get("whole_reason") else ["whole"]
    if disk.get("free"):
        modes.append("free")
    if usable_partitions(disk):
        modes.append("partition")
    if shrinkable_partitions(disk):
        modes.append("shrink")
    return modes


def shrinkable_partitions(disk):
    return [p for p in disk.get("partitions") or [] if p.get("shrink")]


def usable_partitions(disk):
    return [p for p in disk.get("partitions") or [] if not p.get("reason")]


def partition_title(part):
    what = " ".join(x for x in (part.get("fstype"), part.get("label")) if x) or "no file system"
    return f"{part['path']}, {format_size(part['size'])}, {what}"


def disk_details(disk):
    parts = [disk["path"]]
    if disk.get("transport") == "usb" or disk.get("removable"):
        parts.append("USB or removable drive")
    contents = disk.get("contents") or []
    if "ntfs" in contents or "BitLocker" in contents:
        parts.append("contains Windows partitions")
    elif "apfs" in contents or "hfsplus" in contents:
        parts.append("contains macOS partitions")
    elif contents:
        parts.append("contains data (" + ", ".join(contents) + ")")
    return ", ".join(parts)


# ---- the choices ------------------------------------------------------------------------------

def default_host(config):
    return config


class Choices:
    """What the user picked. Passwords are never written to the saved state."""

    SAVED = ["config", "disk", "disk_mode", "partition", "shrink_part", "size_gb", "user", "full_name", "hostname", "timezone", "locale", "keyboard",
             "accent", "encrypt", "auto_login", "auto_update", "nvidia", "nonfree", "ssh", "extras"]

    def __init__(self):
        self.config = DESKTOP
        self.disk = None            # a dict from heap-install --list-disks; never preselected
        self.disk_mode = None       # "whole", "free", "partition" or "shrink"
        self.shrink_part = None     # for "shrink": one of disk["partitions"]
        self.size_gb = 0            # for "shrink": the room made for HeapOS
        self.partition = None       # for "partition": one of disk["partitions"]
        self.user = ""
        self.full_name = ""
        self.hostname = default_host(DESKTOP)
        self.timezone = "Europe/Bucharest"
        self.locale = "en_US.UTF-8"
        self.keyboard = "us"
        self.accent = "#0A84FF"
        self.encrypt = False
        self.auto_login = False
        self.auto_update = True
        self.nvidia = False
        self.nonfree = True
        self.extras = False
        self.ssh = None             # None: what the engine would do (on for a server or if the stick has keys)
        self.password = ""
        self.passphrase = ""

    @property
    def desktop(self):
        return self.config != SERVER

    @property
    def remote(self):
        """Remote access over SSH on the installed system."""
        if self.ssh is not None:
            return self.ssh
        return self.config == SERVER or stick_has_keys()

    def set_config(self, config):
        if config == self.config:
            return
        if self.hostname == default_host(self.config):
            self.hostname = default_host(config)
        self.config = config

    def engine_args(self, password_file, luks_file=None):
        def flag(name, value):
            return f"--{name}" if value else f"--no-{name}"

        args = [
            "--config", self.config,
            "--disk", self.disk["path"],
            "--disk-mode", self.disk_mode or "whole",
            "--user", self.user,
            "--full-name", self.full_name.strip(),
            "--password-file", password_file,
            "--hostname", self.hostname,
            "--timezone", self.timezone,
            "--locale", self.locale,
            "--keyboard", self.keyboard,
            "--accent", self.accent,
            flag("encrypt", self.encrypt),
            flag("auto-login", self.desktop and self.auto_login),
            flag("auto-update", self.auto_update),
            flag("nvidia", self.desktop and self.nvidia),
            flag("nonfree", self.nonfree),
            flag("ssh", self.remote),
            flag("extras", self.desktop and self.extras),
            "--yes",
        ]
        if self.disk_mode == "partition":
            args += ["--partition", self.partition["path"]]
        if self.disk_mode == "shrink":
            args += ["--partition", self.shrink_part["path"], "--size", str(self.size_gb)]
        if self.encrypt:
            args += ["--luks-file", luks_file]
        return args

    def how(self):
        if self.disk_mode == "free":
            return "In the free space, keeping what is there"
        if self.disk_mode == "partition" and self.partition:
            return f"Replaces {self.partition['path']}, keeping the rest"
        if self.disk_mode == "shrink" and self.shrink_part:
            return f"Makes {self.shrink_part['path']} {self.size_gb} GB smaller, keeping everything"
        return "Erases the whole drive"

    def summary(self):
        def yes_no(value):
            return "Yes" if value else "No"

        languages = dict(LANGUAGES)
        keyboards = dict(KEYBOARDS)
        rows = [
            ("Drive", f"{disk_title(self.disk)} ({self.disk['path']})" if self.disk else "Not chosen"),
            ("How", self.how()),
            ("Your account", f"{self.full_name.strip()} ({self.user})"),
            ("Computer name", self.hostname),
            ("Language", languages.get(self.locale, self.locale)),
            ("Keyboard", keyboards.get(self.keyboard, self.keyboard)),
            ("Time zone", self.timezone),
            ("Drive encryption", yes_no(self.encrypt)),
            ("Automatic updates", yes_no(self.auto_update)),
            ("Extra drivers and firmware", yes_no(self.nonfree)),
            ("Remote access (SSH)", yes_no(self.remote)),
        ]
        if self.desktop:
            rows += [
                ("Everyday apps", yes_no(self.extras)),
                ("Accent colour", dict(ACCENTS).get(self.accent, self.accent)),
                ("Sign in automatically", yes_no(self.auto_login)),
                ("NVIDIA driver", yes_no(self.nvidia)),
            ]
        return rows

    def to_state(self):
        return {key: getattr(self, key) for key in self.SAVED}

    def load_state(self, state):
        for key in self.SAVED:
            if key in state:
                setattr(self, key, state[key])
