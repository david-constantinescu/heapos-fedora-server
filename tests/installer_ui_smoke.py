"""Drive the wizard with a stand-in for gi. Run by installer_ui_test.py in its own process.

This finds mistakes in our own Python (wrong names, broken page order, lost values). It cannot
check the GTK and libadwaita calls themselves; only a real start in a virtual machine can.
"""
import os
import sys
import tempfile
import types
from unittest.mock import MagicMock

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "apps", "installer")


class Widget:
    """Any widget: remembers text, state and signal handlers; accepts every other call."""

    def __init__(self, *args, **kwargs):
        self._data = dict(kwargs)
        self._signals = {}
        self._mocks = {}

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name.startswith("set_"):
            return lambda *values: self._data.__setitem__(name[4:], values[0] if values else None)
        if name.startswith("get_"):
            return lambda *values: self._data.get(name[4:], "")
        return self._mocks.setdefault(name, MagicMock())

    def connect(self, signal, callback, *extra):
        self._signals.setdefault(signal, []).append((callback, extra))

    def emit(self, signal, *args):
        for callback, extra in self._signals.get(signal, []):
            callback(self, *args, *extra)

    def set_text(self, value):
        changed = self._data.get("text", "") != value
        self._data["text"] = value
        if changed:
            self.emit("changed")

    def set_active(self, value):
        changed = bool(self._data.get("active", False)) != bool(value)
        self._data["active"] = bool(value)
        if changed:
            self.emit("toggled")
            self.emit("notify::active", None)

    def get_buffer(self):
        buffer = self._mocks.setdefault("buffer", MagicMock())
        buffer.get_line_count.return_value = 1
        return buffer

    def get_active(self):
        return bool(self._data.get("active", False))

    def get_visible(self):
        return self._data.get("visible", True)


class Constants(type):
    """So that Gtk.Orientation.VERTICAL and the like exist."""

    def __getattr__(cls, name):
        if name.isupper():
            return name
        raise AttributeError(name)


class Namespace(types.ModuleType):
    """Gtk, Adw and friends: class-like names become fake widgets, constants become mocks."""

    def __init__(self, name):
        super().__init__(name)
        self._made = {}

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name not in self._made:
            if name[0].isupper() and not name.isupper():
                made = Constants(name, (Widget,), {})
                made.new = classmethod(lambda cls, *args: cls())
                made.new_from_icon_name = classmethod(lambda cls, *args: cls())
                made.new_from_file = classmethod(lambda cls, *args: cls())
                made.add_provider_for_display = staticmethod(lambda *args: None)
                made.get_default = classmethod(lambda cls: MagicMock())
            else:
                made = MagicMock()
            self._made[name] = made
        return self._made[name]


repository = types.ModuleType("gi.repository")
for space in ("Adw", "Gdk", "Gio", "GLib", "Gtk", "Pango"):
    setattr(repository, space, Namespace(space))
repository.GLib.idle_add = lambda callback, *args: callback(*args)
repository.GLib.timeout_add = lambda *args: 1
repository.GLib.timeout_add_seconds = lambda *args: 1
repository.GLib.markup_escape_text = lambda value: value
gi = types.ModuleType("gi")
gi.require_version = lambda *args: None
gi.repository = repository
sys.modules["gi"] = gi
sys.modules["gi.repository"] = repository

runtime = tempfile.mkdtemp()
os.environ["XDG_RUNTIME_DIR"] = runtime
os.environ["XKB_DEFAULT_LAYOUT"] = "us"
sys.path.insert(0, APP)

import main  # noqa: E402
import model  # noqa: E402
import pages  # noqa: E402
import system  # noqa: E402

DISK = {"path": "/dev/heaptest0", "name": "heaptest0", "size": 500_000_000_000, "model": "Test", "reason": None}
USED = {"path": "/dev/heaptest1", "name": "heaptest1", "size": 64_000_000_000, "model": "Stick",
        "reason": "This is the drive the installer is running from."}
system.list_disks = lambda config: ([dict(DISK), dict(USED)], "")
system.is_online = lambda: True
system.has_wifi_adapter = lambda: True
system.wifi_scan = lambda: (model.parse_wifi("*:80:WPA2:Home\n :40::Open\n"), "")
system.nvidia_present = lambda: True
pages.in_thread = lambda work, done: done(work())


class Now:
    def __init__(self, target, daemon=None):
        self.target = target

    def start(self):
        self.target()


pages.threading.Thread = Now


def check(condition, message):
    if not condition:
        raise SystemExit(f"FAILED on '{wizard.current}': {message}")


def advance(expected):
    wizard.go_next()
    check(wizard.current == expected, f"expected to reach {expected}")


app = MagicMock()
wizard = main.Wizard(app, kiosk=True)
screen = wizard.pages

check(wizard.current == "welcome", "starts on welcome")
for name, page in screen.items():
    check(isinstance(getattr(page, "nav_label", None), str), f"the sidebar has no text for {name}")
advance("region")
advance("network")
advance("disk")

# nothing is chosen for the user
check(wizard.choices.disk is None and not screen["disk"].ready(), "a drive was preselected")
wizard.go_next()
check(wizard.current == "disk", "went on without a drive")
# a drive with room beside another system: the way to install must be picked, nothing is preselected
PART = {"path": "/dev/heaptest1p2", "size": 40 * 10 ** 9, "fstype": "ntfs", "label": "Windows", "reason": None}
SHARED = dict(DISK, path="/dev/heaptest1", free=50 * 10 ** 9, partitions=[PART], whole_reason=None)
screen["disk"].toggled(MagicMock(get_active=lambda: True), SHARED)
check(wizard.choices.disk_mode is None and not screen["disk"].ready(), "a way to install was preselected")
for mode, wanted in (("free", "free space"), ("partition", PART["path"])):
    screen["disk"].mode_toggled(MagicMock(get_active=lambda: True), mode)
    check(screen["disk"].ready(), f"{mode} was chosen but the page is not ready")
    check(wanted in wizard.choices.how(), f"the summary of {mode} says {wizard.choices.how()}")
wizard.choices.user = "ana"
args = wizard.choices.engine_args("/p")
check(args[args.index("--disk-mode") + 1] == "partition" and args[args.index("--partition") + 1] == PART["path"],
      f"wrong engine call {args}")
wizard.choices.user = ""
screen["disk"].toggled(MagicMock(get_active=lambda: True), dict(DISK))
advance("account")

account = screen["account"]
check(not account.ready(), "an empty account was accepted")
account.full_name.set_text("Ana Pop")
check(account.user.get_text() == "ana", "user name not suggested")
account.password.set_text("secret-1")
account.again.set_text("secret-2")
check(not account.ready() and "match" in account.error.get_label(), "different passwords accepted")
wizard.go_back()
wizard.go_next()
check(not account.ready(), "going back and forth skipped the password confirmation")
account.again.set_text("secret-1")
check(account.ready(), account.error.get_label())
advance("accent")

screen["accent"].pick("#3B9EFF")
screen["accent"].entry.set_text("nonsense")
check(not screen["accent"].ready(), "a bad colour was accepted")
screen["accent"].entry.set_text("#112233")
check(wizard.choices.accent == "#112233", "custom colour not stored")
advance("options")

options = screen["options"]
options.encrypt.set_active(True)
check(not options.ready(), "encryption without a passphrase was accepted")
options.phrase.set_text("correct horse")
options.phrase_again.set_text("correct horse")
advance("review")

check(screen["review"].ready(), "review is not ready")


class FakeInstall:
    lines = ["STEP 1/7 Checking this computer", "STEP 2/7 Writing your settings", "noise",
             "ERROR There is no internet connection."]
    status = 1

    def __init__(self, choices):
        self.log_path = "/tmp/log"
        FakeInstall.args = choices.engine_args("/p", "/l")

    def run(self, on_line):
        for line in self.lines:
            on_line(line)
        return self.status


system.Install = FakeInstall
drains = []
pages.GLib.timeout_add = lambda delay, callback: drains.append(callback) or 1

wizard.start_install()
check(wizard.current == "progress" and screen["progress"].running, "install did not start")
check(wizard.close_request(None), "the window could be closed during the installation")
drains.pop()()
check(screen["progress"].error.get_label() == "There is no internet connection.", "the error was not shown")
check(not screen["progress"].running, "still marked as running")
screen["progress"].back()
check(wizard.current == "review", "cannot go back after a failure")

FakeInstall.lines, FakeInstall.status = ["STEP 7/7 Finishing up", "DONE HeapOS is installed."], 0
wizard.start_install()
drains.pop()()
check(wizard.current == "done", "did not reach the last screen")
for wanted in ("--disk", "/dev/heaptest0", "--accent", "#112233", "--encrypt", "--yes"):
    check(wanted in FakeInstall.args, f"{wanted} missing from the engine call")

# server: no colour page, no desktop-only switches
wizard.choices.set_config(model.SERVER)
check("accent" not in wizard.flow(), "server still asks for a colour")
wizard.show("options")
check(not options.login.get_visible() and not options.nvidia.get_visible(), "desktop options on a server")

# a keyboard change restarts the screen and comes back without passwords on disk
wizard.choices.keyboard = "ro"
wizard.show("region")
wizard.go_next()
check(app.quit.called, "the screen was not restarted for the new keyboard")
saved = open(os.path.join(system.state_dir(), "state.json"), encoding="utf-8").read()
check("secret-1" not in saved and "correct horse" not in saved, "a secret was written to the saved state")
os.environ["XKB_DEFAULT_LAYOUT"] = "ro"
again = main.Wizard(MagicMock(), kiosk=True)
check(again.current == "network" and again.choices.keyboard == "ro" and again.choices.accent == "#112233",
      "the choices were not restored after the restart")
print("ok")
