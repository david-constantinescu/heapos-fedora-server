"""Talking to the live system: nmcli, the install engine, power. No gi imports here."""
import json
import os
import re
import shutil
import subprocess

import model

FEDORA = os.path.exists("/usr/share/heapos/edition")  # which edition of HeapOS this is

SUDO = "/run/wrappers/bin/sudo"
ENGINE = "/run/current-system/sw/bin/heap-install"


def state_dir():
    path = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/heap-installer-{os.getuid()}",
                        "heap-installer")
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def run(command, timeout=60):
    """Returns (ok, output). Never raises: errors come back as text."""
    try:
        result = subprocess.run(command, capture_output=True, text=True, errors="replace",
                                timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return False, "Timeout: the command took too long."
    except OSError as error:
        return False, f"{command[0]} could not be started: {error.strerror}"
    if result.returncode == 0:
        return True, result.stdout
    return False, (result.stderr or result.stdout).strip()


def engine_command(args):
    engine = ENGINE if os.path.exists(ENGINE) else shutil.which("heap-install") or "heap-install"
    if os.getuid() == 0:
        return [engine] + args
    sudo = SUDO if os.path.exists(SUDO) else "sudo"
    return [sudo, "-n", engine] + args


def list_disks(config):
    """Returns (disks, error message)."""
    ok, output = run(engine_command(["--list-disks", "--config", config]))
    if not ok:
        return [], output or "The drives could not be listed."
    try:
        return model.parse_disks(output), ""
    except (ValueError, KeyError, TypeError):
        return [], "The drives could not be listed: the answer was not understood."


def shrink_info(config, partition):
    """How much room a partition can give up: (answer, error message)."""
    ok, output = run(engine_command(["--shrink-info", "--config", config, "--partition", partition]), timeout=300)
    if not ok:
        return None, output or "The partition could not be looked at."
    try:
        return json.loads(output), ""
    except ValueError:
        return None, "The partition could not be looked at: the answer was not understood."


# ---- network ----------------------------------------------------------------------------------

def is_online():
    """The places the installation downloads from (Fedora edition: just "is there internet")."""
    urls = ("https://fedoraproject.org/static/hotspot.txt",) if FEDORA else \
           ("https://cache.nixos.org/nix-cache-info", "https://github.com")
    for url in urls:
        ok, _ = run(["curl", "-fsS", "--max-time", "8", "-o", "/dev/null", url], timeout=12)
        if not ok:
            return False
    return True


def has_wifi_adapter():
    ok, output = run(["nmcli", "-t", "-f", "TYPE", "device"])
    return ok and "wifi" in output.split()


def wifi_scan():
    """Returns (networks, error message)."""
    run(["nmcli", "radio", "wifi", "on"])
    ok, output = run(["nmcli", "-t", "-f", "IN-USE,SIGNAL,SECURITY,SSID", "device", "wifi", "list",
                      "--rescan", "auto"])
    if not ok:
        return [], model.wifi_error(output)
    return model.parse_wifi(output), ""


def wifi_connect(ssid, password=None, hidden=False):
    """Returns an error message, or "" when connected."""
    if password:
        # a saved attempt with a wrong password would otherwise be reused
        run(["nmcli", "connection", "delete", "id", ssid])
    command = ["nmcli", "--wait", "30", "device", "wifi", "connect", ssid]
    if password:
        command += ["password", password]
    if hidden:
        command += ["hidden", "yes"]
    ok, output = run(command, timeout=45)
    if ok:
        return ""
    if password:
        run(["nmcli", "connection", "delete", "id", ssid])
    return model.wifi_error(output)


# ---- hardware, power --------------------------------------------------------------------------

def nvidia_present():
    ok, output = run(["lspci", "-nn"])
    return ok and model.has_nvidia(output)


def _power(action):
    """sudo, so that someone signed in over SSH does not turn this into a password question."""
    systemctl = "/run/current-system/sw/bin/systemctl"
    command = [systemctl if os.path.exists(systemctl) else "systemctl", action]
    if os.getuid() != 0 and os.path.exists(SUDO):
        command = [SUDO, "-n"] + command
    ok, output = run(command)
    return "" if ok else output


def reboot():
    return _power("reboot")


def power_off():
    return _power("poweroff")


def set_live_keyboard(layout):
    """Switch the running live desktop to another layout. True when it did."""
    if not re.fullmatch(r"[a-z]{2,8}", layout):
        return False
    ok, _ = run(["hyprctl", "eval", 'hl.config({ input = { kb_layout = "%s" } })' % layout], timeout=10)
    return ok


def apply_keyboard(state, layout):
    """Ask the kiosk (installer/kiosk.sh) to start the screen again with another keyboard layout."""
    folder = state_dir()
    with open(os.path.join(folder, "state.json"), "w", encoding="utf-8") as handle:
        json.dump(state, handle)
    with open(os.path.join(folder, "keyboard"), "w", encoding="utf-8") as handle:
        handle.write(layout)
    with open(os.path.join(folder, "restart"), "w", encoding="utf-8") as handle:
        handle.write("1")


def take_saved_state():
    """The state saved before a keyboard restart, once."""
    path = os.path.join(state_dir(), "state.json")
    try:
        with open(path, encoding="utf-8") as handle:
            state = json.load(handle)
        os.unlink(path)
        return state
    except (OSError, ValueError):
        return None


# ---- running the engine -----------------------------------------------------------------------

def write_secret(path, value):
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(handle, 0o600)
        os.write(handle, (value + "\n").encode())
    finally:
        os.close(handle)


class Install:
    """One run of the engine. Secrets go in 0600 files that are removed afterwards."""

    def __init__(self, choices):
        folder = state_dir()
        self.log_path = os.path.join(folder, "install.log")
        self.secrets = [os.path.join(folder, "password")]
        write_secret(self.secrets[0], choices.password)
        if choices.encrypt:
            self.secrets.append(os.path.join(folder, "passphrase"))
            write_secret(self.secrets[1], choices.passphrase)
        self.args = choices.engine_args(*self.secrets)

    def run(self, on_line):
        """Blocks. Calls on_line(text) for every line and returns the exit status."""
        try:
            with open(self.log_path, "w", encoding="utf-8") as log:
                process = subprocess.Popen(engine_command(self.args), stdin=subprocess.DEVNULL,
                                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                           text=True, errors="replace", bufsize=1)
                for line in process.stdout:
                    log.write(line)
                    log.flush()
                    on_line(line.rstrip("\n"))
                return process.wait()
        except OSError as error:
            on_line(f"ERROR The installer could not be started: {error}")
            return 1
        finally:
            for path in self.secrets:
                try:
                    os.unlink(path)
                except OSError:
                    pass
