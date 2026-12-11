"""The window that gives one program a palette of its own."""

import os
import threading
import time
from pathlib import Path

import gi
import pytest
from bigstyle.app_schemes import load_app_schemes
from bigstyle.depth import DepthPreferences
from bigstyle.model import ColorRole
from bigstyle.presets import COLOR_PRESETS, counterpart
from bigstyle.storage import save_profile
from bigstyle.transaction import UserPaths, writer_lock

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from bigstyle_gui.app import AppSchemeApplication  # noqa: E402
from bigstyle_gui.app_scheme import AppSchemeWindow  # noqa: E402
from bigstyle_gui.editor import ProfileEditor  # noqa: E402
from bigstyle_gui.i18n import _  # noqa: E402
from gi.repository import Adw, Gdk, GLib, Gtk  # noqa: E402

pytestmark = pytest.mark.skipif(
    os.environ.get("BIGSTYLE_CONTRACT_DISPLAY") != "1",
    reason="set BIGSTYLE_CONTRACT_DISPLAY=1 under a dedicated display",
)


def _walk(widget: Gtk.Widget) -> list[Gtk.Widget]:
    found = [widget]
    child = widget.get_first_child()
    while child is not None:
        found.extend(_walk(child))
        child = child.get_next_sibling()
    return found


def _settle(window: AppSchemeWindow) -> None:
    """Run the main loop until the window's writes are done."""
    context = GLib.MainContext.default()
    deadline = time.monotonic() + 10
    while window._writes.busy and time.monotonic() < deadline:
        context.iteration(False)
        time.sleep(0.002)
    assert not window._writes.busy


def _run(milliseconds: int) -> None:
    """Run the main loop as the program does, for `milliseconds`."""
    loop = GLib.MainLoop()
    GLib.timeout_add(milliseconds, loop.quit)
    loop.run()


def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> UserPaths:
    monkeypatch.setenv("HOME", str(tmp_path))
    for name, folder in (
        ("XDG_CONFIG_HOME", "config"),
        ("XDG_DATA_HOME", "data"),
        ("XDG_STATE_HOME", "state"),
    ):
        monkeypatch.setenv(name, str(tmp_path / folder))
    Adw.init()
    return UserPaths.from_environment()


def test_unreadable_files_are_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    paths = _home(tmp_path, monkeypatch)
    for path in (paths.profile_library, paths.app_schemes):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("not JSON")
    window = AppSchemeWindow(
        Adw.Application(application_id="org.bigstyle.AppSchemeTest"), "bigterminal", "Terminal"
    )
    try:
        banners = [widget for widget in _walk(window) if isinstance(widget, Adw.Banner)]
        assert [banner.get_revealed() for banner in banners] == [True]
        _chosen, card = window._cards[0]
        card.emit("clicked")
        _settle(window)

        assert isinstance(window.get_visible_dialog(), Adw.AlertDialog)
        assert not any(card.has_css_class("selected") for _id, card in window._cards)
        assert paths.app_schemes.read_text() == "not JSON"
    finally:
        window.destroy()


def test_foreign_choice_file_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    paths = _home(tmp_path, monkeypatch)
    paths.app_schemes.parent.mkdir(parents=True, exist_ok=True)
    paths.app_schemes.write_text('{"version": 99, "apps": {}}')
    window = _window()
    try:
        _chosen, card = window._cards[0]
        card.emit("clicked")
        _settle(window)

        alert = window.get_visible_dialog()
        assert isinstance(alert, Adw.AlertDialog)
        assert alert.get_body() == _(
            "{path} is in a format this version of BigStyle does not read"
        ).format(path=paths.app_schemes)
    finally:
        window.destroy()


def test_choosing_a_card_saves_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _home(tmp_path, monkeypatch)
    window = AppSchemeWindow(
        Adw.Application(application_id="org.bigstyle.AppSchemeTest"), "bigterminal", "Terminal"
    )
    try:
        assert window._cards, "the window offers no palette"
        assert not any(card.has_css_class("selected") for _id, card in window._cards)

        window.present()
        chosen, card = window._cards[0]
        card.grab_focus()
        card.emit("clicked")
        _settle(window)

        assert load_app_schemes(UserPaths.from_environment()) == {"bigterminal": chosen}
        assert window.get_focus() is card, "the card held still lost the focus"
        selected = [card_id for card_id, card in window._cards if card.has_css_class("selected")]
        assert selected == [chosen]
        assert not window._system.get_active()
    finally:
        window.destroy()


def _window() -> AppSchemeWindow:
    return AppSchemeWindow(
        Adw.Application(application_id="org.bigstyle.AppSchemeTest"), "bigterminal", "Terminal"
    )


def test_every_card_wears_its_theme(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _home(tmp_path, monkeypatch)
    window = _window()
    try:
        assert window._cards
        for _id, card in window._cards:
            # The preview's own text is the theme's: its sheet reached the display.
            expected = Gdk.RGBA()
            assert expected.parse(card.entry.profile.color(ColorRole.WINDOW_FG))
            assert card._preview.get_color().equal(expected), card.entry.profile.name
    finally:
        window.destroy()


def test_startup_matches_main_window() -> None:
    application = AppSchemeApplication("bigterminal", "Terminal", False)
    application.register(None)

    assert application.lookup_action("quit") is not None
    assert application.get_accels_for_action("app.quit") == ["<Control>q"]


def test_system_choice_stays_checked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _home(tmp_path, monkeypatch)
    window = _window()
    try:
        assert window._system.get_active()

        window._system.set_active(False)

        assert window._system.get_active()
        assert load_app_schemes(UserPaths.from_environment()) == {}
    finally:
        window.destroy()


@pytest.mark.parametrize(
    "scheme", [Adw.ColorScheme.FORCE_DARK, Adw.ColorScheme.FORCE_LIGHT], ids=["dark", "light"]
)
def test_create_copies_system_theme(
    scheme: Adw.ColorScheme, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _home(tmp_path, monkeypatch)
    dracula = next(preset for preset in COLOR_PRESETS if preset.name == "Dracula").profile()
    paths.profile.parent.mkdir(parents=True, exist_ok=True)
    save_profile(paths.profile, dracula)
    manager = Adw.StyleManager.get_default()
    shown = manager.get_color_scheme()
    manager.set_color_scheme(scheme)
    window = _window()
    try:
        window.present()
        window._create()
        editor = window.get_visible_dialog()
        assert isinstance(editor, ProfileEditor)
        opened, title, action = editor._profile, editor.get_title(), editor._save_button.get_label()
    finally:
        window.destroy()
        manager.set_color_scheme(shown)

    depth = DepthPreferences.defaults()
    worn = (
        dracula
        if scheme is Adw.ColorScheme.FORCE_DARK
        else counterpart(dracula, depth.light_intensity, depth.dark_intensity)
    )
    assert opened.variant is worn.variant
    assert opened.colors == worn.colors
    # As the main window words a theme made from another.
    assert title == _("New Theme From {name}").format(name=worn.name)
    assert action == _("Create Theme")


def test_choice_waits_for_lock_in_thread(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A library publish holds the writer lock for about a second after a save."""
    paths = _home(tmp_path, monkeypatch)
    window = _window()
    held, release, let_go = threading.Event(), threading.Event(), threading.Event()

    def hold() -> None:
        with writer_lock(paths.lock):
            held.set()
            release.wait(2)
        let_go.set()

    holder = threading.Thread(target=hold)
    holder.start()
    try:
        held.wait()
        chosen, card = window._cards[0]

        card.emit("clicked")

        returned_while_held = not let_go.is_set()
        release.set()
        holder.join()
        assert returned_while_held
        _settle(window)
        assert load_app_schemes(paths) == {"bigterminal": chosen}
    finally:
        release.set()
        holder.join()
        window.destroy()


def test_choice_waiting_for_lock_shows_busy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = _home(tmp_path, monkeypatch)
    window = _window()
    release = threading.Event()
    held = threading.Event()

    def hold() -> None:
        with writer_lock(paths.lock):
            held.set()
            release.wait(5)

    holder = threading.Thread(target=hold)
    holder.start()
    try:
        held.wait()
        window.present()
        _chosen, card = window._cards[0]
        card.grab_focus()

        card.emit("clicked")
        _run(1500)

        focus = window.get_focus()
        assert focus is not None
        assert Gtk.test_accessible_has_role(focus, Gtk.AccessibleRole.STATUS)
        assert Gtk.test_accessible_has_property(focus, Gtk.AccessibleProperty.LABEL)
        release.set()
        _run(1000)
        assert not window._writes.busy
        assert window.get_focus() is card
    finally:
        release.set()
        holder.join()
        window.destroy()


def test_failed_save_keeps_save_focused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _home(tmp_path, monkeypatch)

    def refused(*_args: object) -> None:
        raise PermissionError(13, "Permission denied", "/home/me/themes.json")

    monkeypatch.setattr("bigstyle_gui.app_scheme.save_theme", refused)
    window = _window()
    try:
        window.present()
        window._create()
        editor = window.get_visible_dialog()
        assert isinstance(editor, ProfileEditor)
        _run(300)

        editor._save_button.emit("clicked")
        _run(300)
        alert = window.get_visible_dialog()
        assert isinstance(alert, Adw.AlertDialog)
        alert.close()
        _run(300)

        assert window.get_visible_dialog() is editor
        assert window.get_focus() is editor._save_button
    finally:
        window.destroy()


def test_closing_new_editor_leaves_focus(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """With --new, the editor opens before anything in the window had focus."""
    _home(tmp_path, monkeypatch)
    window = AppSchemeWindow(
        Adw.Application(application_id="org.bigstyle.AppSchemeTest"),
        "bigterminal",
        "Terminal",
        create=True,
    )
    try:
        window.present()
        context = GLib.MainContext.default()
        deadline = time.monotonic() + 5
        while window.get_visible_dialog() is None and time.monotonic() < deadline:
            context.iteration(False)
        editor = window.get_visible_dialog()
        assert isinstance(editor, ProfileEditor)

        editor.force_close()
        while context.iteration(False):
            pass

        assert window.get_focus() is window._system
    finally:
        window.destroy()
