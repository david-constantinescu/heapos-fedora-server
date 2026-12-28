#!/usr/bin/env python3
"""heap-welcome: the short first-boot guide."""
import sys

import logic

if "--if-first-run" in sys.argv[1:] and logic.is_done():
    sys.exit(0)

import os  # noqa: E402
import queue  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

import autoupdate  # noqa: E402


def on_ui(function, *args):
    def call():
        function(*args)
        return GLib.SOURCE_REMOVE
    GLib.idle_add(call)


def in_thread(work, done):
    """Run work() off the UI thread and hand its result (or exception) to done()."""
    def run():
        try:
            result = work()
        except Exception as error:  # reported to the user by done()
            result = error
        on_ui(done, result)
    threading.Thread(target=run, daemon=True).start()


def command(argv, timeout=60):
    """(status, stdout, stderr). Never raises."""
    try:
        done = subprocess.run(argv, capture_output=True, text=True, errors="replace",
                              timeout=timeout, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        return 127, "", "%s is not installed." % argv[0]
    except subprocess.TimeoutExpired:
        return 124, "", "Timed out."
    except OSError as error:
        return 126, "", str(error)
    return done.returncode, done.stdout, done.stderr


class Queue:
    """Runs jobs one after another on a background thread."""

    def __init__(self):
        self.jobs = queue.Queue()
        self.pending = 0            # only touched on the UI thread
        threading.Thread(target=self._work, daemon=True).start()

    def add(self, work, done):
        self.pending += 1
        self.jobs.put((work, done))

    def _work(self):
        while True:
            work, done = self.jobs.get()
            try:
                result = work()
            except Exception as error:
                result = error
            on_ui(self._finished, done, result)

    def _finished(self, done, result):
        self.pending -= 1
        done(result)


def run_helper(args, progress):
    """pkexec heap-helper ARGS. Output goes to a file, not a pipe, so that the change
    carries on safely even if this window is gone."""
    folder = Path.home() / ".cache" / "heap"
    folder.mkdir(parents=True, exist_ok=True)
    handle, path = tempfile.mkstemp(prefix="welcome-", suffix=".log", dir=folder)
    last = ""
    with os.fdopen(handle, "w") as log, open(path, errors="replace") as reader:
        process = subprocess.Popen(logic.helper_argv(args), stdout=log,
                                   stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        while True:
            finished = process.poll() is not None
            lines = [line.strip() for line in reader.read().splitlines() if line.strip()]
            if lines:
                last = lines[-1]
                on_ui(progress, last)
            if finished:
                break
            time.sleep(0.5)
    if process.returncode == 0:
        os.unlink(path)
    return process.returncode, last, path


def label(text, *classes, **properties):
    properties.setdefault("wrap", True)
    widget = Gtk.Label(label=text, **properties)
    for name in classes:
        widget.add_css_class(name)
    return widget


def centered(text, *classes):
    return label(text, *classes, justify=Gtk.Justification.CENTER)


def button(text, clicked, *classes, **properties):
    widget = Gtk.Button(label=text, **properties)
    for name in classes:
        widget.add_css_class(name)
    widget.connect("clicked", lambda *_: clicked())
    return widget


def row(title, subtitle=""):
    # row titles are read as markup, and network names can contain anything
    return Adw.ActionRow(title=GLib.markup_escape_text(title),
                         subtitle=GLib.markup_escape_text(subtitle))


class Guide(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="welcome")
        self.set_default_size(820, 700)
        app.set_accels_for_action("window.close", ["<Control>w"])  # as in every Mac app
        self.accent, self.mode = logic.read_theme()
        self.changes = Queue()      # heap-helper: installs and settings
        self.looks = Queue()        # heap-theme
        self.failures = []
        self.index = 0

        self.css = Gtk.CssProvider()
        # one above the user's gtk.css so that a new colour shows here at once
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), self.css, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        self.apply_look()

        view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.add_css_class("keep")   # holds "Skip setup": not a mere title bar
        self.heading = Adw.WindowTitle(title="Welcome", subtitle="")
        header.set_title_widget(self.heading)
        header.pack_end(button("Skip setup", self.close,
                               tooltip_text="Close the guide. You can open it again from search."))
        view.add_top_bar(header)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT,
                               vexpand=True)
        view.set_content(self.stack)

        bar = Gtk.CenterBox(margin_top=12, margin_bottom=14, margin_start=18, margin_end=18)
        self.back = button("Back", lambda: self.show_page(self.index - 1), "pill")
        self.forward = button("Next", self.advance, "pill", "suggested-action")
        dots = Gtk.Box(spacing=7, valign=Gtk.Align.CENTER)
        bar.set_start_widget(self.back)
        bar.set_center_widget(dots)
        bar.set_end_widget(self.forward)
        view.add_bottom_bar(bar)

        self.toasts = Adw.ToastOverlay(child=view)
        self.set_content(self.toasts)

        self.pages = [
            ("Welcome", self.welcome_page(), None),
            ("Get online", self.online_page(), self.refresh_network),
            ("Make it yours", self.look_page(), None),
            ("Get around", self.shortcuts_page(), None),
            ("Add apps", self.apps_page(), self.refresh_apps),
            ("Updates", self.updates_page(), self.refresh_updates),
            ("Finished", self.finished_page(), None),
        ]
        self.dots = []
        for number, (_title, widget, _enter) in enumerate(self.pages):
            self.stack.add_named(widget, str(number))
            dot = Gtk.Box(valign=Gtk.Align.CENTER)
            dot.add_css_class("dot")
            dots.append(dot)
            self.dots.append(dot)

        for name, step, keys in (("back", -1, "<Alt>Left"), ("forward", 1, "<Alt>Right")):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _a, _p, step=step: self.show_page(self.index + step))
            self.add_action(action)
            app.set_accels_for_action("win." + name, [keys])

        self.connect("close-request", self.on_close)
        self.show_page(0)

    # ---- frame ----

    def show_page(self, number):
        if not 0 <= number < len(self.pages):
            return
        self.index = number
        title, _widget, enter = self.pages[number]
        self.stack.set_visible_child_name(str(number))
        self.heading.set_title(title)
        self.heading.set_subtitle("Step %d of %d" % (number + 1, len(self.pages)))
        self.back.set_sensitive(number > 0)
        last = number == len(self.pages) - 1
        self.forward.set_label("Start using HeapOS" if last else "Next")
        for position, dot in enumerate(self.dots):
            if position == number:
                dot.add_css_class("current")
            else:
                dot.remove_css_class("current")
        if enter:
            enter()
        self.forward.grab_focus()

    def advance(self):
        if self.index == len(self.pages) - 1:
            self.close()
        else:
            self.show_page(self.index + 1)

    def page(self, title, subtitle, *children):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, valign=Gtk.Align.CENTER,
                      margin_top=28, margin_bottom=28, margin_start=18, margin_end=18)
        box.append(centered(title, "title-1"))
        box.append(centered(subtitle, "dim-label"))
        for child in children:
            box.append(child)
        return Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                  child=Adw.Clamp(maximum_size=580, child=box))

    def say(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=5))

    def alert(self, heading, body):
        dialog = Adw.AlertDialog(heading=heading, body=body)
        dialog.add_response("ok", "OK")
        dialog.present(self)

    def spawn(self, argv, what):
        try:
            subprocess.Popen(argv, start_new_session=True)
        except OSError as error:
            self.alert("Could not open " + what, str(error))

    def on_close(self, *_):
        problem = logic.mark_done()
        if problem:
            print(problem, file=sys.stderr)
        if self.changes.pending or self.looks.pending:
            # finish what was started, then quit
            self.set_visible(False)
            if self.changes.pending:
                self.tell("Still working", "The guide is finishing your changes in the background.")
            GLib.timeout_add_seconds(1, self.quit_when_done)
            return True
        return False

    def quit_when_done(self):
        if self.get_visible():          # opened again meanwhile
            return GLib.SOURCE_REMOVE
        if self.changes.pending or self.looks.pending:
            return GLib.SOURCE_CONTINUE
        if self.failures:
            self.tell("Some changes did not work",
                        ", ".join(self.failures) + ". Open the welcome guide to try again.")
        self.destroy()
        return GLib.SOURCE_REMOVE

    def tell(self, title, body):
        note = Gio.Notification.new(title)
        note.set_body(body)
        self.get_application().send_notification(None, note)

    # ---- 1. welcome ----

    def welcome_page(self):
        points = Adw.PreferencesGroup()
        for icon, title, text in (
                ("network-wireless-signal-excellent-symbolic", "Get online", "Join your Wi-Fi"),
                ("applications-graphics-symbolic", "Make it yours", "Your accent colour"),
                ("input-keyboard-symbolic", "Get around", "The keyboard shortcuts"),
                ("list-add-symbolic", "Add apps and updates", "Choose what you need")):
            item = row(title, text)
            item.add_prefix(Gtk.Image.new_from_icon_name(icon))
            points.add(item)
        return self.page("Welcome to HeapOS",
                         "A few short steps. It takes about two minutes, and you can skip any of them.",
                         points)

    # ---- 2. network ----

    def online_page(self):
        self.net_row = row("Checking the connection…")
        self.net_icon = Gtk.Image.new_from_icon_name("network-wired-symbolic")
        self.net_spinner = Gtk.Spinner(spinning=True)
        self.net_row.add_prefix(self.net_icon)
        self.net_row.add_suffix(self.net_spinner)
        status = Adw.PreferencesGroup()
        status.add(self.net_row)

        self.wifi_group = Adw.PreferencesGroup(title="Wi-Fi networks")
        self.rescan = button("Search again", self.refresh_network, "flat", valign=Gtk.Align.CENTER)
        self.wifi_group.set_header_suffix(self.rescan)
        self.wifi_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.wifi_list.add_css_class("boxed-list")
        self.wifi_group.add(self.wifi_list)
        self.scanning = False
        self.connecting = False

        more = button("Other network settings",
                      lambda: self.spawn(["nm-connection-editor"], "network settings"),
                      halign=Gtk.Align.CENTER)
        return self.page("Get online",
                         "Pick your Wi-Fi network, plug in a cable, or share your phone's connection over USB. "
                         "Apps and updates need a connection.",
                         status, self.wifi_group, more)

    def refresh_network(self):
        if self.scanning or self.connecting:
            return
        self.scanning = True
        self.rescan.set_sensitive(False)
        self.wifi_list.set_sensitive(False)
        self.net_row.set_title("Checking the connection…")
        self.net_row.set_subtitle("")
        self.net_spinner.set_visible(True)

        def work():
            code, types, error = command(["nmcli", "-t", "-f", "TYPE", "device"], 20)
            if code != 0:
                return {"online": autoupdate.online(), "error": error.strip()}
            found = {"online": False, "wifi": logic.has_wifi(types), "networks": [], "saved": set()}
            if found["wifi"]:
                code, listing, error = command(
                    ["nmcli", "-t", "-f", "IN-USE,SIGNAL,SECURITY,SSID", "device", "wifi", "list",
                     "--rescan", "yes"], 40)
                if code != 0:
                    found["error"] = error.strip()
                found["networks"] = logic.parse_wifi(listing)
                _code, saved, _error = command(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"], 20)
                found["saved"] = logic.saved_wifi(saved)
            found["online"] = autoupdate.online()
            return found

        in_thread(work, self.show_network)

    def show_network(self, found):
        self.scanning = False
        self.rescan.set_sensitive(True)
        self.wifi_list.set_sensitive(True)
        self.net_spinner.set_visible(False)
        self.wifi_list.remove_all()
        if isinstance(found, Exception):
            found = {"online": False, "error": str(found)}
        if found["online"]:
            self.net_row.set_title("You're online")
            self.net_row.set_subtitle("Nothing more to do here.")
            self.net_icon.set_from_icon_name("object-select-symbolic")
        else:
            self.net_row.set_title("Not online yet")
            self.net_row.set_subtitle("Join a network below or plug in a cable, then search again.")
            self.net_icon.set_from_icon_name("network-offline-symbolic")
        self.wifi_group.set_visible(found.get("wifi", False) or bool(found.get("error")))

        if found.get("error"):
            self.wifi_list.append(row("Could not look for networks", found["error"]))
        elif not found.get("networks"):
            self.wifi_list.append(row("No networks found", "Move closer to the router and search again."))
        for network in found.get("networks", []):
            details = "Signal %d%%" % network["signal"]
            details += ", password needed" if network["security"] else ", no password"
            item = row(network["ssid"], details)
            if network["in_use"]:
                item.add_suffix(label("Connected", "dim-label"))
            else:
                join = button("Connect", lambda n=network, s=found["saved"]: self.ask_wifi(n, s),
                              valign=Gtk.Align.CENTER)
                item.add_suffix(join)
                item.set_activatable_widget(join)
            self.wifi_list.append(item)

    def ask_wifi(self, network, saved):
        ssid = network["ssid"]
        if ssid in saved:
            self.join_wifi(network, ["nmcli", "--wait", "40", "connection", "up", "id", ssid], True)
        elif logic.is_enterprise(network):
            self.alert("This network needs more details",
                       "It asks for a user name or certificate. Use “Other network settings” to set it up.")
        elif not network["security"]:
            self.join_wifi(network, ["nmcli", "--wait", "40", "device", "wifi", "connect", ssid], False)
        else:
            self.ask_password(network)

    def ask_password(self, network):
        ssid = network["ssid"]
        dialog = Adw.AlertDialog(heading="Connect to " + ssid, body="Enter the Wi-Fi password.")
        entry = Gtk.PasswordEntry(show_peek_icon=True, activates_default=True)
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("connect", "Connect")
        dialog.set_response_appearance("connect", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("connect")
        dialog.set_close_response("cancel")

        def answered(_dialog, response):
            if response != "connect":
                return
            if not entry.get_text():
                self.say("No password entered.")
                return
            self.join_wifi(network, ["nmcli", "--wait", "40", "device", "wifi", "connect", ssid,
                                     "password", entry.get_text()], False)

        dialog.connect("response", answered)
        dialog.present(self)
        entry.grab_focus()

    def join_wifi(self, network, argv, was_saved):
        if self.connecting or self.scanning:
            return
        self.connecting = True
        ssid = network["ssid"]
        self.net_row.set_title(GLib.markup_escape_text("Connecting to %s…" % ssid))
        self.net_row.set_subtitle("")
        self.net_spinner.set_visible(True)
        self.wifi_list.set_sensitive(False)
        self.rescan.set_sensitive(False)

        def work():
            code, out, error = command(argv, 60)
            if code != 0 and not was_saved:
                # do not keep a network with a wrong password around
                command(["nmcli", "connection", "delete", "id", ssid], 20)
            return code, error or out

        def done(result):
            self.connecting = False
            self.wifi_list.set_sensitive(True)
            if isinstance(result, Exception):
                result = (1, str(result))
            if result[0] != 0:
                text = logic.wifi_error(result[1])
                if was_saved:
                    text += " To type the password again, remove the saved network in " \
                            "“Other network settings”."
                self.alert("Not connected", text)
            self.refresh_network()

        in_thread(work, done)

    # ---- 3. look ----

    def apply_look(self):
        Adw.StyleManager.get_default().set_color_scheme(
            Adw.ColorScheme.FORCE_LIGHT if self.mode == "light" else Adw.ColorScheme.FORCE_DARK)
        accent, on_accent = self.accent, logic.text_on(self.accent)
        swatches = "".join("button.swatch.sw%d { background: %s; color: %s; }\n"
                           % (number, value, logic.text_on(value))
                           for number, (value, _name) in enumerate(logic.ACCENTS))
        self.css.load_from_string("""
@define-color accent_bg_color %(accent)s;
@define-color accent_fg_color %(on)s;
:root { --accent-bg-color: %(accent)s; --accent-fg-color: %(on)s; }
.dot { min-width: 8px; min-height: 8px; border-radius: 4px; background: alpha(currentColor, 0.25); }
.dot.current { min-width: 22px; background: %(accent)s; }
.keycap { padding: 2px 9px; border-radius: 6px; border: 1px solid alpha(currentColor, 0.25);
          border-bottom-width: 2px; background: alpha(currentColor, 0.06); font-weight: bold; }
button.swatch { min-width: 40px; min-height: 40px; padding: 0; border-radius: 999px; }
button.swatch image { opacity: 0; }
button.swatch:checked image { opacity: 1; }
button.swatch:checked { box-shadow: 0 0 0 3px alpha(currentColor, 0.45); }
""" % {"accent": accent, "on": on_accent} + swatches)

    def look_page(self):
        swatches = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        self.swatches, first = [], None
        for number, (value, name) in enumerate(logic.ACCENTS):
            toggle = Gtk.ToggleButton(tooltip_text=name, valign=Gtk.Align.CENTER,
                                      child=Gtk.Image.new_from_icon_name("object-select-symbolic"))
            toggle.add_css_class("swatch")
            toggle.add_css_class("sw%d" % number)
            if first:
                toggle.set_group(first)
            first = first or toggle
            toggle.set_active(value.lower() == self.accent.lower())
            toggle.connect("toggled", self.on_swatch, value)
            swatches.append(toggle)
            self.swatches.append((toggle, value))

        colour = Gdk.RGBA()
        colour.parse(self.accent)
        picker = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False, title="Your colour"),
                                       valign=Gtk.Align.CENTER)
        picker.set_rgba(colour)
        picker.connect("notify::rgba", self.on_picker)
        self.picker = picker
        custom = row("Any other colour", "Pick exactly the one you like")
        custom.add_suffix(picker)
        custom.set_activatable_widget(picker)
        group = Adw.PreferencesGroup()
        group.add(custom)

        return self.page("Make it yours", "You can change these later in Settings (Super + ,).",
                         swatches, group)

    def on_swatch(self, toggle, value):
        if toggle.get_active() and value.lower() != self.accent.lower():
            self.accent = value
            self.apply_look()
            colour = Gdk.RGBA()
            colour.parse(value)
            self.picker.set_rgba(colour)
            self.set_theme("accent", value)

    def on_picker(self, picker, _property):
        colour = picker.get_rgba()
        value = "#%02X%02X%02X" % tuple(round(c * 255) for c in (colour.red, colour.green, colour.blue))
        if value.lower() == self.accent.lower():
            return
        self.accent = value
        self.apply_look()
        for toggle, preset in self.swatches:
            toggle.set_active(preset.lower() == value.lower())
        self.set_theme("accent", value)

    def set_theme(self, key, value):
        def done(result):
            if isinstance(result, Exception):
                self.alert("Could not change the look", str(result))
            elif result[0] != 0:
                self.failures.append("Your colours")
                text = result[2].strip().splitlines()
                self.alert("Could not change the look",
                           text[-1].removeprefix("warning: ") if text else "heap-theme failed.")

        self.looks.add(lambda: command(["heap-theme", "set", key, value], 60), done)

    # ---- 4. shortcuts ----

    def shortcuts_page(self):
        groups = []
        for heading, entries in logic.SHORTCUTS:
            group = Adw.PreferencesGroup(title=GLib.markup_escape_text(heading))
            for keys, text in entries:
                item = row(text)
                caps = Gtk.Box(spacing=5, valign=Gtk.Align.CENTER)
                for key in keys:
                    caps.append(label(key, "keycap", wrap=False))
                item.add_suffix(caps)
                group.add(item)
            groups.append(group)
        tips = centered("With the mouse: click HeapOS in the top left to search. Settings and Power "
                        "are in the top right, and your apps are in the dock at the bottom.")
        return self.page("Get around",
                         "Super is the Windows key, or ⌘ on a Mac keyboard.", *groups, tips)

    # ---- 5. apps ----

    def apps_page(self):
        group = Adw.PreferencesGroup()
        self.app_buttons = {}
        for attribute, name, what in logic.APPS:
            item = row(name, what)
            install = button("Install", lambda a=attribute, n=name: self.install(a, n),
                             valign=Gtk.Align.CENTER)
            item.add_suffix(install)
            group.add(item)
            self.app_buttons[attribute] = install
        self.busy_apps = set()

        self.app_progress = centered("", "dim-label", "caption")
        self.app_progress.set_visible(False)
        store = button("Open the software store",
                       lambda: self.spawn(["heap-store"], "the software store"),
                       "pill", halign=Gtk.Align.CENTER)
        return self.page("Add apps",
                         "Firefox, %s, LibreOffice, Discord and VS Code are already here. " % ("Chrome" if logic.FEDORA else "Chromium") +
                         
                         "Each app you add asks for your password and takes a few minutes. "
                         "You can carry on while it installs.",
                         self.app_progress, group, store)

    def refresh_apps(self):
        installed = logic.installed_packages()
        for attribute, widget in self.app_buttons.items():
            if attribute in self.busy_apps:
                continue
            present = attribute in installed
            widget.set_label("Installed" if present else "Install")
            widget.set_sensitive(not present)

    def install(self, attribute, name):
        widget = self.app_buttons[attribute]
        widget.set_label("Waiting…")
        widget.set_sensitive(False)
        self.busy_apps.add(attribute)

        def progress(line):
            self.app_progress.set_visible(True)
            self.app_progress.set_label("%s: %s" % (name, line[:120]))

        def work():
            on_ui(widget.set_label, "Installing…")
            if not autoupdate.online():
                return "offline"
            return run_helper(["install", attribute], progress)

        def done(result):
            self.busy_apps.discard(attribute)
            self.app_progress.set_visible(False)
            self.refresh_apps()
            if result == "offline":
                self.failures.append(name)
                self.alert(name + " was not installed",
                           "You're not online. Go back to “Get online”, connect, then try again.")
            elif isinstance(result, Exception):
                self.failures.append(name)
                self.alert(name + " was not installed", str(result))
            elif result[0] != 0:
                self.failures.append(name)
                self.alert(name + " was not installed",
                           logic.helper_error(result[0], result[1]) + "\n\nDetails: " + result[2])
            else:
                widget.set_label("Installed")
                widget.set_sensitive(False)
                self.say(name + " is installed.")

        self.changes.add(work, done)

    # ---- 6. updates ----

    def updates_page(self):
        group = Adw.PreferencesGroup()
        self.auto_row = Adw.SwitchRow(title="Install updates automatically",
                                      subtitle="Once a day, when you're online and charged")
        self.auto_value = logic.auto_update_enabled()
        self.auto_row.set_active(self.auto_value)
        self.auto_busy = False
        self.auto_row.connect("notify::active", self.on_auto)
        group.add(self.auto_row)
        self.last_update = row("Last update")
        group.add(self.last_update)

        self.auto_progress = centered("", "dim-label", "caption")
        self.auto_progress.set_visible(False)
        undo = centered("If an update ever causes trouble, restart and pick the previous version "
                        "in the boot menu that appears first.")
        return self.page("Automatic updates",
                         "HeapOS can keep itself patched with security and bug fixes. "
                         "Changing this asks for your password and takes a few minutes.",
                         group, self.auto_progress, undo)

    def refresh_updates(self):
        self.last_update.set_subtitle(logic.update_summary(autoupdate.load_status()))

    def on_auto(self, switch, _property):
        wanted = switch.get_active()
        if self.auto_busy or wanted == self.auto_value:
            return
        self.auto_busy = True
        switch.set_sensitive(False)
        self.auto_progress.set_visible(True)
        self.auto_progress.set_label("Applying the change. You can carry on in the meantime.")

        def progress(line):
            self.auto_progress.set_label(line[:120])

        def done(result):
            if isinstance(result, Exception):
                problem = str(result)
            elif result[0] != 0:
                problem = logic.helper_error(result[0], result[1]) + "\n\nDetails: " + result[2]
            else:
                problem = None
                self.auto_value = wanted
            switch.set_active(self.auto_value)
            switch.set_sensitive(True)
            self.auto_busy = False
            self.auto_progress.set_visible(False)
            if problem:
                self.failures.append("Automatic updates")
                self.alert("Automatic updates were not changed", problem)
            else:
                self.say("Automatic updates are %s." % ("on" if wanted else "off"))

        self.changes.add(
            lambda: run_helper(["set", "autoUpdate", "true" if wanted else "false"], progress), done)

    # ---- 7. finished ----

    def finished_page(self):
        group = Adw.PreferencesGroup()
        for title, text in (
                ("Press Super + Space", "to find any app or file"),
                ("Press Super + ,", "to change colours, wallpaper and other settings"),
                ("Search for “Welcome guide”", "to see these steps again")):
            group.add(row(title, text))
        return self.page("You're all set", "Three things worth remembering.", group)


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id="org.heapos.Welcome")
        self.window = None

    def do_activate(self):
        if self.window is None or self.window.get_application() is None:
            self.window = Guide(self)
        self.window.present()


if __name__ == "__main__":
    # --if-first-run is handled above; Gtk does not need to see it
    sys.exit(App().run([sys.argv[0]]))
