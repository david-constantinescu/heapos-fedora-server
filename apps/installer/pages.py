"""The screens of the installer."""
import os
import shutil
import threading

from gi.repository import Adw, GLib, Gtk, Pango

import model
import system


def in_thread(work, done):
    """Run work() off the screen thread, then done(result) on it."""
    def finish(result):
        done(result)
        return GLib.SOURCE_REMOVE

    threading.Thread(target=lambda: GLib.idle_add(finish, work()), daemon=True).start()


def text(value, *classes, center=True):
    label = Gtk.Label(label=value, wrap=True, xalign=0.5 if center else 0.0)
    if center:
        label.set_justify(Gtk.Justification.CENTER)
    for name in classes:
        label.add_css_class(name)
    return label


def action_row(title, subtitle=""):
    # no markup: network and drive names may contain & or <
    row = Adw.ActionRow(use_markup=False)
    row.set_title(title)
    row.set_subtitle(subtitle)
    return row


def button(label, callback, *classes, center=True):
    widget = Gtk.Button(label=label)
    if center:
        widget.set_halign(Gtk.Align.CENTER)
    for name in classes:
        widget.add_css_class(name)
    widget.connect("clicked", lambda _b: callback())
    return widget


def combo_row(title, names, selected, on_change, search=False):
    row = Adw.ComboRow(title=title)
    row.set_model(Gtk.StringList.new(names))
    if search:
        row.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
        row.set_enable_search(True)
        if hasattr(row, "set_search_match_mode"):
            row.set_search_match_mode(Gtk.StringFilterMatchMode.SUBSTRING)
    row.set_selected(selected)
    row.connect("notify::selected", lambda r, _p: on_change(r.get_selected()))
    return row


class Page:
    name = ""
    next_label = "Continue"
    title = ""
    hint = ""

    def __init__(self, wizard):
        self.wizard = wizard
        self.choices = wizard.choices
        self.widget = self.build()

    def column(self, *children):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=28,
                      margin_bottom=28, margin_start=18, margin_end=18)
        if self.title:
            box.append(text(self.title, "title-1"))
        if self.hint:
            box.append(text(self.hint, "dim-label"))
        for child in children:
            box.append(child)
        scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.set_child(Adw.Clamp(maximum_size=660, child=box))
        return scroll

    def build(self):
        raise NotImplementedError

    def visible(self):
        return True

    def on_enter(self):
        pass

    def on_leave(self):
        return True

    def ready(self):
        return True

    def changed(self):
        self.wizard.update_nav()


class Welcome(Page):
    name = "welcome"
    nav_label = "Welcome"
    next_label = "Install HeapOS"

    def build(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        if not self.wizard.kiosk:
            box.append(button("Try HeapOS first", self.try_it, "pill"))
            box.append(text("Check that Wi-Fi, sound and the screen work. Nothing on this computer changes.",
                            "dim-label"))
        box.append(text("Prefer a text installer? Press Ctrl+Alt+F2 and type heap-install.", "dim-label"))
        if shutil.which("heap-remote"):
            self.remote_note = text("Or install from another computer over SSH.", "dim-label")
            box.append(self.remote_note)
            box.append(button("Allow a password for that", self.allow_remote))
            in_thread(lambda: system.run(["heap-remote", "status"]),
                      lambda result: self.remote_note.set_label(result[1].strip()) if result[0] else None)
        self.error = text("", "error")
        box.append(self.error)
        box.append(button("Shut down", self.shut_down, "pill"))
        return Adw.StatusPage(
            icon_name="computer-symbolic",
            title="Welcome to HeapOS",
            description="This installs HeapOS on this computer. "
                        + ("No internet is needed.\n" if system.FEDORA else "It needs an internet connection.\n") +
                        "Nothing on the computer is changed until you confirm on the review screen.",
            child=box, vexpand=True, hexpand=True)

    def allow_remote(self):
        """Gives the stick a one-time password for SSH and shows how to use it."""
        def done(result):
            ok, output = result
            self.remote_note.set_label(output.strip() if ok else "That did not work: " + output)

        in_thread(lambda: system.run([system.SUDO if os.path.exists(system.SUDO) else "sudo", "-n",
                                      "heap-remote", "on"]), done)

    def try_it(self):
        system.run(["notify-send", "You are trying HeapOS",
                    "To install it, press Super (Command on a Mac) and Space, then type Install."])
        self.wizard.window.close()

    def shut_down(self):
        self.error.set_label(system.power_off())


class Region(Page):
    name = "region"
    nav_label = "Language and keyboard"
    title = "Language and keyboard"

    def build(self):
        self.active_keyboard = os.environ.get("XKB_DEFAULT_LAYOUT", "us") or "us"
        self.languages = [code for code, _ in model.LANGUAGES]
        self.keyboards = [code for code, _ in model.KEYBOARDS]
        self.zones = model.list_timezones()

        def index(values, value, fallback):
            return values.index(value) if value in values else values.index(fallback)

        group = Adw.PreferencesGroup(
            description="The installer is in English. The language sets dates, numbers and apps on the installed system.")
        group.add(combo_row("Language", [n for _, n in model.LANGUAGES],
                            index(self.languages, self.choices.locale, "en_US.UTF-8"),
                            self.set_language, search=True))
        group.add(combo_row("Keyboard layout", [n for _, n in model.KEYBOARDS],
                            index(self.keyboards, self.choices.keyboard, "us"),
                            self.set_keyboard, search=True))
        group.add(combo_row("Time zone", self.zones,
                            index(self.zones, self.choices.timezone, "Europe/Bucharest"),
                            self.set_timezone, search=True))

        test = Adw.PreferencesGroup()
        entry = Adw.EntryRow(title="Type here to try your keyboard")
        test.add(entry)
        self.apply = button("Use this keyboard now", self.use_keyboard, "pill")
        self.apply_note = text("The screen blinks while the keyboard layout changes." if self.wizard.kiosk
                               else "Passwords are typed with this layout on the installed system.", "dim-label")
        self.update_apply()
        return self.column(group, test, self.apply, self.apply_note)

    def set_language(self, i):
        self.choices.locale = self.languages[i]

    def set_keyboard(self, i):
        self.choices.keyboard = self.keyboards[i]
        self.update_apply()

    def set_timezone(self, i):
        self.choices.timezone = self.zones[i]

    def update_apply(self):
        needed = self.choices.keyboard != self.active_keyboard
        self.apply.set_visible(needed)
        self.apply_note.set_visible(needed)

    def on_leave(self):
        # passwords must be typed with the layout the installed system will use
        if self.choices.keyboard == self.active_keyboard:
            return True
        if self.wizard.kiosk:
            self.wizard.restart_with_keyboard("network")
            return False
        self.use_keyboard()
        return True

    def use_keyboard(self):
        if self.wizard.kiosk:
            self.wizard.restart_with_keyboard(self.name)
        elif system.set_live_keyboard(self.choices.keyboard):
            self.active_keyboard = self.choices.keyboard
            self.update_apply()


class Network(Page):
    name = "network"
    nav_label = "Internet"
    title = "Connect to the internet"
    hint = ("Optional: HeapOS installs from the stick. A network joined now is remembered." if system.FEDORA
            else "The installation downloads its packages, so it needs a connection.")

    def build(self):
        self.online = False
        self.checking = False
        self.scanning = False
        self.connecting = False
        self.timer = 0
        self.rows = []

        status = Adw.PreferencesGroup()
        self.status = action_row("Checking the connection...")
        self.status_icon = Gtk.Image.new_from_icon_name("network-wired-symbolic")
        self.status.add_prefix(self.status_icon)
        status.add(self.status)

        self.wifi = Adw.PreferencesGroup(title="Wi-Fi networks")
        refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Search again")
        refresh.add_css_class("flat")
        refresh.connect("clicked", lambda _b: self.scan())
        self.wifi.set_header_suffix(refresh)

        self.message = text("", "dim-label")
        self.hidden = button("Join a hidden network", self.ask_hidden, "pill")
        return self.column(status, self.message, self.wifi, self.hidden)

    def on_enter(self):
        self.check()
        self.scan()
        if not self.timer:
            self.timer = GLib.timeout_add_seconds(4, self.tick)

    def tick(self):
        if self.wizard.current != self.name:
            self.timer = 0
            return GLib.SOURCE_REMOVE
        self.check()
        return GLib.SOURCE_CONTINUE

    def check(self):
        if self.checking:
            return
        self.checking = True
        in_thread(system.is_online, self.checked)

    def checked(self, online):
        self.checking = False
        self.online = online
        self.status.set_title("You are online" if online else "Not connected")
        self.status.set_subtitle("" if online else "Choose a Wi-Fi network, plug in a cable, or connect your phone by USB and "
                                 "turn on USB tethering (Android) or Personal Hotspot (iPhone).")
        self.status_icon.set_from_icon_name("emblem-ok-symbolic" if online else "network-offline-symbolic")
        self.changed()

    def scan(self):
        if self.scanning:
            return
        self.scanning = True
        if not self.connecting:
            self.message.set_label("Searching for networks...")

        def work():
            if not system.has_wifi_adapter():
                return None
            return system.wifi_scan()

        in_thread(work, self.scanned)

    def scanned(self, result):
        self.scanning = False
        for row in self.rows:
            self.wifi.remove(row)
        self.rows = []
        self.wifi.set_visible(result is not None)
        self.hidden.set_visible(result is not None)
        if result is None:
            self.message.set_label("No Wi-Fi adapter was found. Use a network cable or share a phone's connection over USB.")
            return
        networks, error = result
        if not self.connecting:
            self.message.set_label(error or ("" if networks else "No networks found. Move closer and search again."))
        for network in networks[:30]:
            detail = "Connected" if network["active"] else "Password needed" if network["secured"] else "Open network"
            row = action_row(network["ssid"], detail)
            row.add_prefix(Gtk.Image.new_from_icon_name(model.signal_icon(network["signal"])))
            if network["active"]:
                row.add_suffix(Gtk.Image.new_from_icon_name("object-select-symbolic"))
            else:
                row.set_activatable(True)
                row.connect("activated", lambda _r, n=network: self.choose(n))
            self.wifi.add(row)
            self.rows.append(row)

    def choose(self, network):
        if self.connecting:
            return
        if network["enterprise"]:
            self.message.set_label("This network needs a user name as well, which the installer does not support. "
                                   "Use a cable or a phone hotspot.")
        elif network["secured"]:
            self.ask_password(network["ssid"])
        else:
            self.connect(network["ssid"])

    def dialog(self, heading, body, fields, on_accept):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for field in fields:
            box.append(field)
        dialog = Adw.AlertDialog(heading=heading, body=body)
        dialog.set_extra_child(box)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("connect", "Connect")
        dialog.set_response_appearance("connect", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("connect")
        dialog.set_close_response("cancel")

        def answered(_dialog, response):
            if response == "connect":
                on_accept()

        dialog.connect("response", answered)
        dialog.present(self.wizard.window)
        fields[0].grab_focus()

    def ask_password(self, ssid):
        entry = Gtk.PasswordEntry(show_peek_icon=True, activates_default=True)
        self.dialog("Wi-Fi password", f"Enter the password for {ssid}.", [entry],
                    lambda: self.connect(ssid, entry.get_text()))

    def ask_hidden(self):
        name = Gtk.Entry(placeholder_text="Network name", activates_default=True)
        password = Gtk.PasswordEntry(show_peek_icon=True, activates_default=True,
                                     placeholder_text="Password (empty if none)")

        def accept():
            if name.get_text():
                self.connect(name.get_text(), password.get_text(), hidden=True)

        self.dialog("Hidden network", "Enter the network's name and password.", [name, password], accept)

    def connect(self, ssid, password=None, hidden=False):
        self.connecting = True
        self.message.set_label(f"Connecting to {ssid}...")

        def done(error):
            self.connecting = False
            self.message.set_label(error)
            self.check()
            self.scan()

        in_thread(lambda: system.wifi_connect(ssid, password, hidden), done)

    def ready(self):
        return self.online or system.FEDORA


class Disk(Page):
    name = "disk"
    nav_label = "Drive"
    title = "Where should HeapOS be installed?"
    hint = "Use a whole drive, or keep the systems already on it."

    def build(self):
        self.loading = False
        self.rows = []
        self.group = Adw.PreferencesGroup(title="Drives")
        refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Look again")
        refresh.add_css_class("flat")
        refresh.connect("clicked", lambda _b: self.load())
        self.group.set_header_suffix(refresh)
        self.message = text("", "dim-label")
        self.how = Adw.PreferencesGroup(title="How to install", visible=False)
        self.how_rows = []
        return self.column(self.message, self.group, self.how)

    def show_modes(self):
        """The radio rows for the chosen drive; nothing is preselected when there is a choice to make."""
        for row in self.how_rows:
            self.how.remove(row)
        self.how_rows = []
        disk = self.choices.disk
        modes = model.disk_modes(disk) if disk else []
        if self.choices.disk_mode not in modes:
            self.choices.disk_mode = modes[0] if len(modes) == 1 else None
        self.partition_row = None
        self.shrink_rows = []
        smaller = model.shrinkable_partitions(disk) if disk else []
        if self.choices.shrink_part not in smaller:
            self.choices.shrink_part = smaller[0] if smaller else None
        parts = model.usable_partitions(disk) if disk else []
        if self.choices.partition not in parts:
            self.choices.partition = parts[0] if parts else None
        self.how.set_visible(len(modes) > 1 or modes not in ([], ["whole"]))
        words = {
            "whole": ("Erase the whole drive", "Every system and file on it is removed."),
            "free": ("Install alongside, in the free space",
                     f"{model.format_size((disk or {}).get('free') or 0)} are free. What is there now stays."),
            "partition": ("Replace one partition", "Only that partition is erased. The others stay."),
            "shrink": ("Keep everything, and make room",
                       "One partition is made smaller. Every system and file stays. Back up first."),
        }
        first = None
        for mode in modes:
            row = action_row(*words[mode])
            check = Gtk.CheckButton(valign=Gtk.Align.CENTER)
            if first is None:
                first = check
            else:
                check.set_group(first)
            check.set_active(mode == self.choices.disk_mode)
            check.connect("toggled", self.mode_toggled, mode)
            row.add_prefix(check)
            row.set_activatable_widget(check)
            self.how.add(row)
            self.how_rows.append(row)
        if "partition" in modes:
            row = combo_row("Partition to replace", [model.partition_title(p) for p in parts],
                            parts.index(self.choices.partition), lambda i: self.part_chosen(parts[i]))
            row.set_sensitive(self.choices.disk_mode == "partition")
            self.partition_row = row
            self.how.add(row)
            self.how_rows.append(row)
        if "shrink" in modes:
            chooser = combo_row("Partition to make smaller", [model.partition_title(p) for p in smaller],
                                smaller.index(self.choices.shrink_part), lambda i: self.shrink_chosen(smaller[i]))
            self.size_row = Adw.SpinRow.new_with_range(0, 0, 1)
            self.size_row.set_title("Room for HeapOS (GB)")
            self.size_row.connect("notify::value", lambda r, _p: self.size_changed(r))
            self.shrink_rows = [chooser, self.size_row]
            for row in self.shrink_rows:
                row.set_sensitive(self.choices.disk_mode == "shrink")
                self.how.add(row)
                self.how_rows.append(row)
            self.limits = None
            if self.choices.disk_mode == "shrink":
                self.look()

    def shrink_chosen(self, part):
        self.choices.shrink_part = part
        if self.choices.disk_mode == "shrink":
            self.look()

    def look(self):
        """Asks the engine how much the chosen partition can give up (it reads the whole file system)."""
        part = self.choices.shrink_part["path"]
        config = self.choices.config
        self.limits = None
        self.size_row.set_subtitle("Looking at how much room it can give up...")
        self.changed()
        in_thread(lambda: system.shrink_info(config, part), lambda result: self.looked(part, result))

    def looked(self, part, result):
        info, error = result
        if not self.shrink_rows or not self.choices.shrink_part or self.choices.shrink_part["path"] != part:
            return
        reason = error or info.get("reason")
        if reason:
            self.size_row.set_subtitle(reason)
            self.limits = None
        else:
            low = info["min_free"] // 10 ** 9
            high = (info["max_free"] - 2097152) // 10 ** 9
            self.limits = (low, high)
            wanted = self.choices.size_gb if low <= self.choices.size_gb <= high else max(low, high // 2)
            self.size_row.get_adjustment().configure(wanted, low, high, 1, 10, 0)
            self.choices.size_gb = wanted
            self.size_row.set_subtitle(f"From {low} to {high} GB can be freed.")
        self.changed()

    def size_changed(self, row):
        if getattr(self, "limits", None):
            self.choices.size_gb = int(row.get_value())

    def mode_toggled(self, check, mode):
        if check.get_active():
            self.choices.disk_mode = mode
            if self.partition_row:
                self.partition_row.set_sensitive(mode == "partition")
            for row in self.shrink_rows:
                row.set_sensitive(mode == "shrink")
            if mode == "shrink":
                self.look()
            self.changed()

    def part_chosen(self, part):
        self.choices.partition = part

    def on_enter(self):
        self.load()

    def load(self):
        if self.loading:
            return
        self.loading = True
        self.message.set_label("Looking for drives...")
        config = self.choices.config
        in_thread(lambda: system.list_disks(config), self.loaded)
        self.changed()

    def loaded(self, result):
        self.loading = False
        disks, error = result
        for row in self.rows:
            self.group.remove(row)
        self.rows = []

        previous = self.choices.disk["path"] if self.choices.disk else None
        self.choices.disk = None
        first = None
        for disk in disks:
            reason = disk.get("reason")
            details = model.disk_details(disk)
            row = action_row(model.disk_title(disk), f"{details}\n{reason}" if reason else details)
            row.set_subtitle_lines(0)
            row.add_prefix(Gtk.Image.new_from_icon_name("drive-harddisk-symbolic"))
            if reason:
                row.set_sensitive(False)
            else:
                check = Gtk.CheckButton(valign=Gtk.Align.CENTER)
                if first is None:
                    first = check
                else:
                    check.set_group(first)
                if disk["path"] == previous:
                    check.set_active(True)
                    self.choices.disk = disk
                check.connect("toggled", self.toggled, disk)
                row.add_suffix(check)
                row.set_activatable_widget(check)
            self.group.add(row)
            self.rows.append(row)

        if error:
            self.message.set_label(error)
        elif not any(not d.get("reason") for d in disks):
            self.message.set_label("No drive can be used. Connect one, then look again.")
        else:
            self.message.set_label("")
        self.show_modes()
        self.changed()

    def toggled(self, check, disk):
        if check.get_active():
            self.choices.disk = disk
            self.show_modes()
            self.changed()

    def ready(self):
        if self.choices.disk_mode == "shrink" and not getattr(self, "limits", None):
            return False
        return not self.loading and self.choices.disk is not None and self.choices.disk_mode is not None


class Account(Page):
    name = "account"
    nav_label = "Your account"
    title = "Your account"

    def build(self):
        self.filling = False
        self.user_edited = bool(self.choices.user)
        person = Adw.PreferencesGroup()
        self.full_name = Adw.EntryRow(title="Your name")
        self.user = Adw.EntryRow(title="User name")
        self.password = Adw.PasswordEntryRow(title=f"Password (at least {model.MIN_PASSWORD} characters)")
        self.again = Adw.PasswordEntryRow(title="Password again")
        for row in (self.full_name, self.user, self.password, self.again):
            person.add(row)
        machine = Adw.PreferencesGroup(title="This computer")
        self.host = Adw.EntryRow(title="Computer name")
        machine.add(self.host)

        self.full_name.connect("changed", self.name_changed)
        self.user.connect("changed", self.user_changed)
        for row in (self.password, self.again, self.host):
            row.connect("changed", lambda _r: self.read())
        for row in (self.full_name, self.user, self.password, self.again, self.host):
            row.connect("entry-activated", lambda _r: self.wizard.go_next())

        self.error = text("", "error")
        return self.column(person, machine, self.error)

    def on_enter(self):
        self.filling = True
        self.full_name.set_text(self.choices.full_name)
        self.user.set_text(self.choices.user)
        self.host.set_text(self.choices.hostname)
        self.filling = False
        self.read()

    def name_changed(self, row):
        if self.filling:
            return
        if not self.user_edited:
            self.filling = True
            self.user.set_text(model.suggest_username(row.get_text()))
            self.filling = False
        self.read()

    def user_changed(self, row):
        if self.filling:
            return
        self.user_edited = bool(row.get_text())
        self.read()

    def errors(self):
        c = self.choices
        return [
            (c.full_name, model.full_name_error(c.full_name)),
            (c.user, model.user_error(c.user)),
            (self.password.get_text() and self.again.get_text(),
             model.secret_error(self.password.get_text(), self.again.get_text(), model.MIN_PASSWORD)),
            (True, model.host_error(c.hostname)),
        ]

    def read(self):
        if self.filling:
            return
        c = self.choices
        c.full_name = self.full_name.get_text()
        c.user = self.user.get_text()
        c.hostname = self.host.get_text()
        c.password = self.password.get_text()
        # only complain about fields that have something in them
        shown = next((message for filled, message in self.errors() if filled and message), "")
        self.error.set_label(shown)
        self.changed()

    def ready(self):
        return not any(message for _, message in self.errors())


class Accent(Page):
    name = "accent"
    nav_label = "Colour"
    title = "Pick your colour"
    hint = "It highlights buttons and the active window. You can change it later in Settings."

    def visible(self):
        return self.choices.desktop

    def build(self):
        self.filling = False
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=8,
                           min_children_per_line=4, column_spacing=12, row_spacing=12,
                           halign=Gtk.Align.CENTER)
        self.swatches = {}
        for index, (colour, name) in enumerate(model.ACCENTS):
            swatch = Gtk.ToggleButton(tooltip_text=name)
            swatch.add_css_class("swatch")
            swatch.add_css_class(f"swatch-{index}")
            swatch.connect("clicked", lambda _b, c=colour: self.pick(c))
            flow.append(swatch)
            self.swatches[colour] = swatch

        custom = Adw.PreferencesGroup()
        self.entry = Adw.EntryRow(title="Or type your own, like #0A84FF")
        self.entry.connect("changed", self.typed)
        custom.add(self.entry)

        preview = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        sample = Gtk.Button(label="Sample button", can_target=False, focusable=False)
        sample.add_css_class("suggested-action")
        preview.append(sample)
        preview.append(Gtk.Switch(active=True, can_target=False, focusable=False, valign=Gtk.Align.CENTER))
        return self.column(flow, custom, preview)

    def on_enter(self):
        self.filling = True
        self.entry.set_text(self.choices.accent)
        self.filling = False
        self.mark()

    def mark(self):
        for colour, swatch in self.swatches.items():
            swatch.set_active(colour.lower() == self.choices.accent.lower())

    def pick(self, colour):
        self.choices.accent = colour
        self.on_enter()
        self.wizard.apply_accent()
        self.changed()

    def typed(self, row):
        if self.filling:
            return
        value = row.get_text().strip()
        if model.valid_accent(value):
            self.choices.accent = value
            self.wizard.apply_accent()
            self.mark()
        self.changed()

    def ready(self):
        return model.valid_accent(self.entry.get_text().strip())


class Options(Page):
    name = "options"
    nav_label = "Options"
    title = "Options"

    def build(self):
        self.filling = False
        security = Adw.PreferencesGroup()
        self.encrypt = Adw.SwitchRow(title="Encrypt the drive",
                                     subtitle="Keeps your files private if the computer is lost or stolen.")
        self.phrase = Adw.PasswordEntryRow(title=f"Disk passphrase (at least {model.MIN_PASSPHRASE} characters)")
        self.phrase_again = Adw.PasswordEntryRow(title="Passphrase again")
        for row in (self.encrypt, self.phrase, self.phrase_again):
            security.add(row)
        self.encrypt_note = text("", "dim-label")

        general = Adw.PreferencesGroup()
        self.updates = Adw.SwitchRow(title="Automatic updates", subtitle="Install updates without asking.")
        self.login = Adw.SwitchRow(title="Sign in automatically",
                                   subtitle="Go straight to the desktop after start-up.")
        self.nvidia = Adw.SwitchRow(title="NVIDIA driver",
                                    subtitle="For GeForce GTX 16 series, RTX and newer cards.")
        self.nonfree = Adw.SwitchRow(
            title="Extra drivers and firmware",
            subtitle="Wi-Fi, Bluetooth and camera drivers that are not free software. Change later in Settings.")
        self.remote = Adw.SwitchRow(
            title="Remote access (SSH)",
            subtitle="Log in from another computer. Keys made for this stick are used; with none, your password.")
        self.extras = Adw.SwitchRow(
            title="Everyday apps",
            subtitle="Video player, PDF and picture viewers, clock, camera, calculator, notes, mail and more.")
        for row in (self.extras, self.updates, self.login, self.nonfree, self.nvidia, self.remote):
            general.add(row)

        for row in (self.encrypt, self.extras, self.updates, self.login, self.nonfree, self.nvidia, self.remote):
            row.connect("notify::active", lambda _r, _p: self.read())
        for row in (self.phrase, self.phrase_again):
            row.connect("changed", lambda _r: self.read())
        self.error = text("", "error")
        in_thread(system.nvidia_present, self.detected)
        return self.column(security, self.encrypt_note, general, self.error)

    def detected(self, present):
        if present:
            self.nvidia.set_subtitle("An NVIDIA card was found. Turn this on for GTX 16 series, RTX and newer.")

    def on_enter(self):
        c = self.choices
        self.filling = True
        self.encrypt.set_active(c.encrypt)
        self.extras.set_active(c.extras)
        self.extras.set_visible(c.desktop)
        self.updates.set_active(c.auto_update)
        self.login.set_active(c.auto_login)
        self.nvidia.set_active(c.nvidia)
        self.nonfree.set_active(c.nonfree)
        self.remote.set_active(c.remote)
        self.login.set_visible(c.desktop)
        self.nvidia.set_visible(c.desktop)
        self.filling = False
        self.read()

    def read(self):
        if self.filling:
            return
        c = self.choices
        c.encrypt = self.encrypt.get_active()
        c.extras = self.extras.get_active()
        c.auto_update = self.updates.get_active()
        c.auto_login = self.login.get_active()
        c.nvidia = self.nvidia.get_active()
        c.nonfree = self.nonfree.get_active()
        c.ssh = self.remote.get_active()
        c.passphrase = self.phrase.get_text() if c.encrypt else ""
        self.phrase.set_visible(c.encrypt)
        self.phrase_again.set_visible(c.encrypt)
        notes = []
        if c.encrypt:
            notes.append("If you forget the passphrase, your files cannot be recovered.")
            if c.config != model.DESKTOP:
                notes.append("An encrypted server waits for the passphrase at its own keyboard every time it starts.")
        self.encrypt_note.set_label(" ".join(notes))
        typed = c.encrypt and self.phrase.get_text() and self.phrase_again.get_text()
        self.error.set_label(self.phrase_error() if typed else "")
        self.changed()

    def phrase_error(self):
        return model.secret_error(self.phrase.get_text(), self.phrase_again.get_text(),
                                  model.MIN_PASSPHRASE, "passphrase")

    def ready(self):
        return not self.encrypt.get_active() or not self.phrase_error()


class Review(Page):
    name = "review"
    nav_label = "Review"
    title = "Check your choices"
    next_label = "Install"

    def build(self):
        self.rows = []
        self.group = Adw.PreferencesGroup()
        self.warning = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.warning.add_css_class("erase-warning")
        icon = Gtk.Image.new_from_icon_name("dialog-warning-symbolic")
        icon.set_pixel_size(32)
        self.warning.append(icon)
        self.warning_title = text("", "title-3")
        self.warning.append(self.warning_title)
        self.warning_body = text("")
        self.warning.append(self.warning_body)
        return self.column(self.group, self.warning)

    def on_enter(self):
        for row in self.rows:
            self.group.remove(row)
        self.rows = []
        for title, value in self.choices.summary():
            row = action_row(title)
            label = Gtk.Label(label=value, xalign=1.0, wrap=True, hexpand=True)
            label.add_css_class("dim-label")
            row.add_suffix(label)
            self.group.add(row)
            self.rows.append(row)
        mode = self.choices.disk_mode
        self.warning.set_visible(mode != "free")
        if mode == "shrink":
            self.warning_title.set_label(f"{self.choices.shrink_part['path']} will be made smaller")
            self.warning_body.set_label("Its files stay. Back up first: if the power fails while this happens, "
                                        "the partition can be damaged.")
        elif mode == "partition":
            self.warning_title.set_label(f"{self.choices.partition['path']} will be erased")
            self.warning_body.set_label("Everything on this partition will be gone. This cannot be undone.")
        else:
            self.warning_title.set_label(f"{model.disk_title(self.choices.disk)} will be erased")
            self.warning_body.set_label("All files and every operating system on it will be gone. This cannot be undone.")

    def ready(self):
        return self.choices.disk is not None

    def on_leave(self):
        disk, mode = self.choices.disk, self.choices.disk_mode
        name = f"{model.disk_title(disk)} ({disk['path']})"
        heading, body, action = "Erase the drive and install?", f"{name} will be erased now.", "Erase and install"
        if mode == "partition":
            heading, action = "Replace the partition and install?", "Erase and install"
            body = f"{self.choices.partition['path']} on {name} will be erased now."
        elif mode == "shrink":
            heading, action = "Make room and install?", "Install"
            body = (f"{self.choices.shrink_part['path']} on {name} will be made {self.choices.size_gb} GB smaller. "
                    "What is on it stays. Do not turn the computer off while this happens.")
        elif mode == "free":
            heading, action = "Install alongside?", "Install"
            body = f"HeapOS will use the free space on {name}. What is there now stays."
        dialog = Adw.AlertDialog(heading=heading, body=body)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("erase", action)
        dialog.set_response_appearance("erase", Adw.ResponseAppearance.SUGGESTED if mode in ("free", "shrink")
                                       else Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def answered(_dialog, response):
            if response == "erase":
                self.wizard.start_install()

        dialog.connect("response", answered)
        dialog.present(self.wizard.window)
        return False


class Progress(Page):
    name = "progress"
    nav_label = "Install"
    title = "Installing HeapOS"
    hint = "This can take a while. Do not turn the computer off or remove the USB stick."
    LOG_LINES = 4000

    def build(self):
        self.running = False
        self.step = 0
        self.lines = []
        self.lock = threading.Lock()
        self.status = None
        self.failure = ""
        self.log_path = ""

        group = Adw.PreferencesGroup()
        self.marks = []
        for title in model.ENGINE_STEPS:
            row = action_row(title)
            mark = Gtk.Stack(valign=Gtk.Align.CENTER)
            mark.add_named(Gtk.Box(), "waiting")
            mark.add_named(Gtk.Spinner(spinning=True), "running")
            mark.add_named(Gtk.Image.new_from_icon_name("object-select-symbolic"), "done")
            mark.add_named(Gtk.Image.new_from_icon_name("dialog-error-symbolic"), "failed")
            mark.set_size_request(20, 20)
            row.add_prefix(mark)
            group.add(row)
            self.marks.append(mark)

        self.bar = Gtk.ProgressBar(show_text=True)
        self.tracker = model.InstallProgress()
        self.activity = Gtk.Label(ellipsize=Pango.EllipsizeMode.MIDDLE, max_width_chars=60)
        self.activity.add_css_class("dim-label")

        self.view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True,
                                 wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=8, bottom_margin=8,
                                 left_margin=8, right_margin=8)
        buffer = self.view.get_buffer()
        self.end_mark = buffer.create_mark("end", buffer.get_end_iter(), False)
        scroll = Gtk.ScrolledWindow(min_content_height=220)
        scroll.set_child(self.view)
        expander = Gtk.Expander(label="Show details", child=scroll)

        self.error = text("", "error", "heading")
        buttons = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        buttons.append(button("Back to review", self.back, "pill"))
        buttons.append(button("Restart computer", self.restart, "pill"))
        self.failed_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, visible=False)
        self.failed_box.append(self.error)
        self.failed_box.append(buttons)
        return self.column(self.failed_box, self.bar, group, self.activity, expander)

    def start(self):
        """Begin installing. The secrets are written to 0600 files by system.Install."""
        for mark in self.marks:
            mark.set_visible_child_name("waiting")
        self.failed_box.set_visible(False)
        self.view.get_buffer().set_text("")
        self.lines = []
        self.step = 0
        self.failure = ""
        self.status = None
        self.running = True
        self.tracker = model.InstallProgress()
        self.show_progress()
        try:
            job = system.Install(self.choices)
        except OSError as error:
            self.finished(1, f"The installation could not be started: {error}")
            return
        self.log_path = job.log_path

        def work():
            self.status = job.run(self.add_line)

        threading.Thread(target=work, daemon=True).start()
        GLib.timeout_add(150, self.drain)

    def add_line(self, line):
        with self.lock:
            self.lines.append(line)

    def drain(self):
        status = self.status
        with self.lock:
            lines, self.lines = self.lines, []
        for line in lines:
            self.tracker.feed(line)
            step = model.parse_step(line)
            error = model.parse_error(line)
            if step:
                self.set_step(step[0])
            elif error:
                self.failure = error
            elif line.strip() and not line.startswith("PROGRESS ") and "/dev/log" not in line:  # dracut's harmless "[E]"
                self.activity.set_label(line.strip())
        if lines:
            self.append_log("\n".join(lines) + "\n")
            self.show_progress()
        if status is None:
            return GLib.SOURCE_CONTINUE
        self.finished(status, self.failure)
        return GLib.SOURCE_REMOVE

    def show_progress(self):
        fraction, detail = self.tracker.fraction, self.tracker.detail()
        self.bar.set_fraction(fraction)
        self.bar.set_text(f"{int(fraction * 100)}%" + (f"  ({detail})" if detail else ""))

    def set_step(self, number):
        self.step = number
        for index, mark in enumerate(self.marks, start=1):
            mark.set_visible_child_name("done" if index < number else "running" if index == number else "waiting")

    def append_log(self, chunk):
        buffer = self.view.get_buffer()
        buffer.insert(buffer.get_end_iter(), chunk)
        extra = buffer.get_line_count() - self.LOG_LINES
        if extra > 0:
            _, cut = buffer.get_iter_at_line(extra)
            buffer.delete(buffer.get_start_iter(), cut)
        self.view.scroll_mark_onscreen(self.end_mark)

    def finished(self, status, message):
        self.running = False
        self.activity.set_label("")
        if status == 0:
            self.bar.set_fraction(1.0)
            self.bar.set_text("100%")
            for mark in self.marks:
                mark.set_visible_child_name("done")
            self.wizard.show("done")
            return
        if self.step:
            self.marks[self.step - 1].set_visible_child_name("failed")
        self.error.set_label(message or "The installation failed. Open the details to see why.")
        if self.log_path:
            self.activity.set_label(f"The full log is in {self.log_path}")
        self.failed_box.set_visible(True)

    def back(self):
        self.wizard.show("review")

    def restart(self):
        message = system.reboot()
        if message:
            self.error.set_label(message)


class Done(Page):
    name = "done"
    nav_label = "Finished"

    def build(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.error = text("", "error")
        box.append(button("Restart now", self.restart, "pill", "suggested-action"))
        box.append(self.error)
        self.page = Adw.StatusPage(icon_name="emblem-ok-symbolic", title="HeapOS is installed",
                                   child=box, vexpand=True, hexpand=True)
        return self.page

    def on_enter(self):
        c = self.choices
        lines = ["Press Restart now, then remove the USB stick when the screen goes dark."]
        if c.encrypt:
            lines.append("At start-up, type your disk passphrase.")
        if c.desktop:
            if not c.auto_login:
                lines.append(f"Then sign in as {c.user}.")
        else:
            lines.append(f"Sign in at the console as {c.user}. Remote sign-in works with the SSH key saved in HeapOS.")
        self.page.set_description(GLib.markup_escape_text("\n".join(lines)))

    def restart(self):
        self.error.set_label(system.reboot())


PAGES = [Welcome, Region, Network, Disk, Account, Accent, Options, Review, Progress, Done]
