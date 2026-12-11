"""BigStyle GUI application entry point."""

import signal
import sys
from collections.abc import Sequence
from pathlib import Path

import big_gtk_kit
import gi
from bigstyle.app_schemes import is_app_id

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GLibUnix", "2.0")
from gi.repository import Adw, Gdk, Gio, GLib, GLibUnix, Gtk

from bigstyle_gui.editor import ProfileEditor
from bigstyle_gui.i18n import _
from bigstyle_gui.window import BigStyleWindow


class StyledApplication(Adw.Application):
    """What both of BigStyle's instances share: the kit, the program's own sheet,
    Ctrl+Q, and a close through each window on logout or from the terminal."""

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        self._dialog_lists: dict[Gtk.Window, Gio.ListModel] = {}
        big_gtk_kit.install()
        display = Gdk.Display.get_default()
        if display is not None:
            style = Gtk.CssProvider()
            style.load_from_path(str(Path(__file__).with_name("style.css")))
            # Above the desktop's own sheet, which BigStyle writes at the user
            # priority: every rule names a component of this program alone.
            Gtk.StyleContext.add_provider_for_display(
                display, style, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1
            )
        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", lambda *_args: self._close_windows(ask=True))
        self.add_action(quit_action)
        self.set_accels_for_action("app.quit", ["<Control>q"])
        # Logout and the terminal end the program through each window's close
        # too, so a write in progress, high contrast's flip among them, is never
        # cut off.
        for ending in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, ending, self._on_ending_signal)

    def do_window_added(self, window: Gtk.Window) -> None:
        Adw.Application.do_window_added(self, window)
        if isinstance(window, Adw.ApplicationWindow):
            # Held: the window hands out the list without keeping it.
            dialogs = window.get_dialogs()
            dialogs.connect("items-changed", self._on_dialogs_changed)
            self._dialog_lists[window] = dialogs

    def do_window_removed(self, window: Gtk.Window) -> None:
        self._dialog_lists.pop(window, None)
        Adw.Application.do_window_removed(self, window)

    def _on_dialogs_changed(
        self, dialogs: Gio.ListModel, position: int, _removed: int, added: int
    ) -> None:
        """Let Ctrl+Q quit from each dialog presented: libadwaita keeps a dialog's
        keys from the window, whose shortcuts hold the application's."""
        for index in range(position, position + added):
            quit_keys = Gtk.ShortcutController()
            for accelerator in self.get_accels_for_action("app.quit"):
                quit_keys.add_shortcut(
                    Gtk.Shortcut(
                        trigger=Gtk.ShortcutTrigger.parse_string(accelerator),
                        action=Gtk.NamedAction.new("app.quit"),
                    )
                )
            dialog = dialogs.get_item(index)
            assert isinstance(dialog, Adw.Dialog)
            dialog.add_controller(quit_keys)

    def _close_windows(self, *, ask: bool) -> None:
        """Quit through each window's close, which first writes what is still waiting.

        A window with a dialog open would close only the dialog, so its dialogs
        close first. With `ask`, an editor holding unsaved changes asks whether
        to throw them away: discarding them goes on with the quit, keeping them
        calls it off. A signal throws them away.
        """
        for window in self.get_windows():
            while isinstance(window, Adw.ApplicationWindow) and (
                dialog := window.get_visible_dialog()
            ):
                if ask and isinstance(dialog, ProfileEditor) and dialog.unsaved:
                    if dialog.quit_on_close is None:
                        dialog.connect("closed", self._editor_closed)
                    dialog.quit_on_close = True
                    dialog.close()
                    break
                # An editor still saving goes too: the window's close waits for the write.
                dialog.force_close()
            else:
                window.close()

    def _editor_closed(self, editor: ProfileEditor) -> None:
        if editor.quit_on_close:
            self._close_windows(ask=True)

    def _on_ending_signal(self) -> bool:
        self._close_windows(ask=False)
        # Kept: a repeated signal waits for the same writes.
        return GLib.SOURCE_CONTINUE


class BigStyleApplication(StyledApplication):
    """Single-window BigStyle application."""

    def __init__(self) -> None:
        super().__init__(
            application_id="com.biglinux.BigStyle",
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )
        # How a program offers "a theme of its own": only the palette choice
        # for that program, in a window and an instance of its own.
        self.add_main_option(
            "app",
            0,
            GLib.OptionFlags.NONE,
            GLib.OptionArg.STRING,
            _("Open only the palette choice of the program with this id"),
            _("ID"),
        )
        self.add_main_option(
            "app-name",
            0,
            GLib.OptionFlags.NONE,
            GLib.OptionArg.STRING,
            _("The program's name for that window to show, its id when absent"),
            _("NAME"),
        )
        self.add_main_option(
            "new",
            0,
            GLib.OptionFlags.NONE,
            GLib.OptionArg.NONE,
            _("Open the theme editor at once on a copy of what the program wears"),
            None,
        )

    def do_handle_local_options(self, options: GLib.VariantDict) -> int:
        app = options.lookup_value("app", GLib.VariantType("s"))
        if app is None:
            if options.contains("app-name") or options.contains("new"):
                print(
                    _("--app-name and --new need --app ID, the program to choose for."),
                    file=sys.stderr,
                )
                return 1
            # Go on as the one BigStyle window.
            return -1
        app_id = app.get_string()
        # The window could save no choice for an id set_app_scheme refuses.
        if not is_app_id(app_id):
            print(_("Not a program id: {app}").format(app=repr(app_id)), file=sys.stderr)
            return 1
        name = options.lookup_value("app-name", GLib.VariantType("s"))
        return AppSchemeApplication(
            app_id,
            app_id if name is None else name.get_string(),
            options.contains("new"),
        ).run(None)

    def do_activate(self) -> None:
        window = self.get_active_window()
        if window is None:
            window = BigStyleWindow(self)
        window.present()


class AppSchemeApplication(StyledApplication):
    """One program's palette, opened by that program: its own instance."""

    def __init__(self, app: str, app_name: str, create: bool) -> None:
        super().__init__(
            application_id="com.biglinux.BigStyle.AppScheme",
            flags=Gio.ApplicationFlags.NON_UNIQUE,
        )
        self._app = app
        self._app_name = app_name
        self._create = create

    def do_activate(self) -> None:
        from bigstyle_gui.app_scheme import AppSchemeWindow

        AppSchemeWindow(self, self._app, self._app_name, self._create).present()


def main(argv: Sequence[str] | None = None) -> int:
    """Run the graphical application; `bigstyle-gui --help` lists its options."""
    return BigStyleApplication().run(list(sys.argv if argv is None else argv))


if __name__ == "__main__":
    raise SystemExit(main())
