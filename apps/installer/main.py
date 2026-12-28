"""HeapOS installer: a full-screen wizard around scripts/install.sh."""
import os
import sys

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, Gtk  # noqa: E402

import model  # noqa: E402
import pages  # noqa: E402
import system  # noqa: E402

STYLE = """
.erase-warning { background-color: alpha(@error_bg_color, 0.18); border: 1px solid @error_bg_color;
                 border-radius: 12px; padding: 18px; }
button.swatch { min-width: 40px; min-height: 40px; padding: 0; border-radius: 999px; }
button.swatch:checked { outline: 3px solid white; outline-offset: 3px; }
.sidebar { background-color: alpha(white, 0.04); border-right: 1px solid alpha(white, 0.08); padding: 24px 14px; }
.brand { font-size: 19px; font-weight: 700; }
.step { padding: 7px 10px; border-radius: 10px; }
.step .mark { min-width: 24px; min-height: 24px; border-radius: 999px; background-color: alpha(white, 0.12);
              font-size: 12px; font-weight: bold; }
.step.current { background-color: alpha(white, 0.08); font-weight: bold; }
.step.current .mark, .step.done .mark { background-color: var(--accent-bg-color); color: var(--accent-fg-color); }
.step.waiting { opacity: 0.55; }
progressbar trough, progressbar progress { min-height: 12px; border-radius: 999px; }
"""


class Wizard:
    def __init__(self, app, kiosk):
        self.app = app
        self.kiosk = kiosk
        self.choices = model.Choices()
        state = system.take_saved_state() if kiosk else None
        if state:
            self.choices.load_state(state)
        self.current = "welcome"
        self.css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.apply_accent()

        self.window = Adw.ApplicationWindow(application=app, title="installer")
        self.window.set_default_size(1100, 720)
        self.window.connect("close-request", self.close_request)

        self.heading = Adw.WindowTitle(title="install heapos", subtitle="")
        header = Adw.HeaderBar(show_start_title_buttons=False, show_end_title_buttons=False)
        header.add_css_class("keep")   # holds the step's name: not a mere title bar
        header.set_title_widget(self.heading)

        self.back_button = pages.button("Back", self.go_back, "pill", center=False)
        self.next_button = pages.button("Continue", self.go_next, "pill", center=False)
        self.bar = Gtk.CenterBox(margin_top=10, margin_bottom=14, margin_start=18, margin_end=18)
        self.bar.set_start_widget(self.back_button)
        self.bar.set_end_widget(self.next_button)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        self.pages = {}
        for page_class in pages.PAGES:
            page = page_class(self)
            self.pages[page.name] = page
            self.stack.add_named(page.widget, page.name)

        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.set_content(self.stack)
        view.add_bottom_bar(self.bar)
        view.set_hexpand(True)

        self.sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.sidebar.add_css_class("sidebar")
        self.sidebar.set_size_request(236, -1)
        lockup = Gtk.Box(spacing=11, margin_start=10, margin_bottom=20, margin_top=4)
        logo = Gtk.Image.new_from_file(os.path.join(os.path.dirname(os.path.abspath(__file__)), "logo.svg"))
        logo.set_pixel_size(34)
        lockup.append(logo)
        brand = Gtk.Label(label="HeapOS", xalign=0, valign=Gtk.Align.CENTER)
        brand.add_css_class("brand")
        lockup.append(brand)
        self.sidebar.append(lockup)
        self.step_rows = []

        body = Gtk.Box()
        body.append(self.sidebar)
        body.append(view)
        self.window.set_content(body)

        start = state.get("page") if state else None
        self.show(start if start in self.pages else "welcome")
        if kiosk:
            self.window.fullscreen()
        self.window.present()

    # -- navigation --------------------------------------------------------------------------

    def flow(self):
        return [name for name, page in self.pages.items()
                if name not in ("progress", "done") and page.visible()]

    def show(self, name):
        self.current = name
        self.stack.set_visible_child_name(name)
        self.pages[name].on_enter()
        self.update_nav()

    def steps(self):
        flow = self.flow()
        return flow + ["progress", "done"]

    def update_sidebar(self):
        names = self.steps()
        for row in self.step_rows:
            self.sidebar.remove(row)
        self.step_rows = []
        at = names.index(self.current) if self.current in names else 0
        for index, name in enumerate(names):
            done = index < at or self.current == "done"
            row = Gtk.Box(spacing=12)
            row.add_css_class("step")
            row.add_css_class("done" if done else "current" if index == at else "waiting")
            mark = Gtk.Label(label="\u2713" if done else str(index + 1), valign=Gtk.Align.CENTER)
            mark.add_css_class("mark")
            row.append(mark)
            row.append(Gtk.Label(label=self.pages[name].nav_label, xalign=0))
            self.sidebar.append(row)
            self.step_rows.append(row)

    def update_nav(self):
        if not hasattr(self, "pages") or self.current not in self.pages:
            return
        self.update_sidebar()
        flow = self.flow()
        page = self.pages[self.current]
        in_flow = self.current in flow
        self.bar.set_visible(in_flow)
        if not in_flow:
            self.heading.set_subtitle("")
            return
        index = flow.index(self.current)
        self.back_button.set_visible(index > 0)
        self.next_button.set_label(page.next_label)
        erase = self.current == "review" and self.choices.disk_mode not in ("free", "shrink")
        self.next_button.remove_css_class("suggested-action" if erase else "destructive-action")
        self.next_button.add_css_class("destructive-action" if erase else "suggested-action")
        self.next_button.set_sensitive(page.ready())

    def go_next(self):
        flow = self.flow()
        page = self.pages[self.current]
        if self.current not in flow or not page.ready() or not page.on_leave():
            return
        index = flow.index(self.current)
        if index + 1 < len(flow):
            self.show(flow[index + 1])

    def go_back(self):
        flow = self.flow()
        if self.current in flow and flow.index(self.current) > 0:
            self.show(flow[flow.index(self.current) - 1])

    # -- actions -----------------------------------------------------------------------------

    def apply_accent(self):
        accent = self.choices.accent if model.valid_accent(self.choices.accent) else "#0A84FF"
        foreground = model.accent_foreground(accent)
        swatches = "".join(
            f"button.swatch-{index} {{ background-image: none; background-color: {colour}; }}\n"
            for index, (colour, _) in enumerate(model.ACCENTS))
        self.css.load_from_string(
            f":root {{ --accent-bg-color: {accent}; --accent-color: {accent}; --accent-fg-color: {foreground}; }}\n"
            f"@define-color accent_bg_color {accent};\n@define-color accent_color {accent};\n"
            f"@define-color accent_fg_color {foreground};\n" + STYLE + swatches)

    def restart_with_keyboard(self, page):
        state = self.choices.to_state()
        state["page"] = page
        system.apply_keyboard(state, self.choices.keyboard)
        self.app.quit()

    def start_install(self):
        self.show("progress")
        self.pages["progress"].start()

    def close_request(self, _window):
        # True keeps the window open: always on the live system, and never close mid-install
        return self.kiosk or self.pages["progress"].running


class InstallerApp(Adw.Application):
    def __init__(self, kiosk):
        # NON_UNIQUE: the live system has no reason to look for another copy on the session bus
        super().__init__(application_id="org.heapos.Installer", flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.kiosk = kiosk
        self.wizard = None

    def do_activate(self):
        if self.wizard:
            self.wizard.window.present()
            return
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        Gtk.Settings.get_default().set_property("gtk-font-name", "Inter 11")
        self.wizard = Wizard(self, self.kiosk)


if __name__ == "__main__":
    InstallerApp("--kiosk" in sys.argv[1:]).run([sys.argv[0]])
