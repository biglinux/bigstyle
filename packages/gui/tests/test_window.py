"""The main window's journeys: the folded sidebar, banners, editing a theme, focus and ink."""

import os
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import gi
import pytest
from bigstyle.appearance import Appearance
from bigstyle.model import AppearanceProfile, ThemeVariant
from bigstyle.transaction import writer_lock

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from bigstyle_gui.editor import ProfileEditor, SaveTheme  # noqa: E402
from bigstyle_gui.groups import ChoiceTiles, SettingsGroup  # noqa: E402
from bigstyle_gui.i18n import _  # noqa: E402
from bigstyle_gui.window import BigStyleWindow  # noqa: E402
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

pytestmark = pytest.mark.skipif(
    os.environ.get("BIGSTYLE_CONTRACT_DISPLAY") != "1",
    reason="set BIGSTYLE_CONTRACT_DISPLAY=1 under a dedicated display",
)

STYLE_CSS = Path(__file__).parents[1] / "src" / "bigstyle_gui" / "style.css"


def _until(done: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 5
    while not done():
        assert time.monotonic() < deadline, "timed out"
        GLib.MainContext.default().iteration(False)
        time.sleep(0.01)


def _run_until(done: Callable[[], bool]) -> None:
    """Run the main loop as the program does; `_until`'s pauses starve idle
    callbacks while the shade's spinner animates."""
    loop = GLib.MainLoop()
    deadline = time.monotonic() + 5

    def check() -> bool:
        if done() or time.monotonic() > deadline:
            loop.quit()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    GLib.timeout_add(10, check)
    loop.run()
    assert done(), "timed out"


@pytest.fixture
def window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[BigStyleWindow]:
    monkeypatch.setenv("HOME", str(tmp_path))
    for name, folder in (
        ("XDG_CONFIG_HOME", "config"),
        ("XDG_DATA_HOME", "data"),
        ("XDG_STATE_HOME", "state"),
    ):
        monkeypatch.setenv(name, str(tmp_path / folder))
    Adw.init()
    window = BigStyleWindow(Adw.Application(application_id="org.bigstyle.WindowTest"))
    yield window
    # Nothing a test left waiting writes to the desktop afterwards.
    if window._pending:
        GLib.source_remove(window._pending)
        window._pending = 0
    window._style.stop_following()
    window.destroy()


def test_folded_sidebar_reopens_left_page(window: BigStyleWindow) -> None:
    window._split.set_collapsed(True)
    row = window._nav.get_selected_row()
    assert row is not None
    window._split.set_show_content(False)

    row.activate()

    assert window._split.get_show_content()


def test_banner_dismisses(window: BigStyleWindow) -> None:
    window._show_banner("Only local theme files can be imported.")
    assert window._banner.get_button_label()

    window._banner.emit("button-clicked")

    assert not window._banner.get_revealed()


def _saved(window: BigStyleWindow, original: str | None, profile: AppearanceProfile) -> bool:
    """Save as the editor does, and wait for the outcome."""
    outcome: list[Exception | None] = []
    window._save_theme(original, profile, outcome.append)
    _until(lambda: bool(outcome))
    return outcome[0] is None


def test_save_waits_for_lock_in_thread(window: BigStyleWindow) -> None:
    held, release, let_go = threading.Event(), threading.Event(), threading.Event()

    def hold() -> None:
        with writer_lock(window._paths.lock):
            held.set()
            release.wait(2)
        let_go.set()

    holder = threading.Thread(target=hold)
    holder.start()
    held.wait()
    outcome: list[Exception | None] = []
    mine = AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(name="Mine")

    window._save_theme(None, mine, outcome.append)

    returned_while_held = not let_go.is_set()
    release.set()
    holder.join()
    assert returned_while_held
    _until(lambda: bool(outcome))
    assert outcome == [None]
    assert [theme.name for theme in window._library.profiles] == ["Mine"]


def test_saving_rebuilds_only_the_own_themes(window: BigStyleWindow) -> None:
    built_in = [card for card in window._cards if card.entry.is_builtin]
    mine = AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(name="Mine")

    assert _saved(window, None, mine)

    assert [card for card in window._cards if card.entry.is_builtin] == built_in
    assert [card.entry.profile.name for card in window._cards if not card.entry.is_builtin] == [
        "Mine"
    ]
    assert window._own_gallery.get_visible()


def test_save_failure_shows_over_editor(
    window: BigStyleWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*_args: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("bigstyle_gui.window.save_theme", full)
    window.present()
    _until(window.get_mapped)
    window.activate_action("win.create", None)
    editor = window.get_visible_dialog()
    assert isinstance(editor, ProfileEditor)
    _run_until(editor.get_mapped)

    editor._save_button.emit("clicked")
    _run_until(lambda: isinstance(window.get_visible_dialog(), Adw.AlertDialog))

    alert = window.get_visible_dialog()
    assert isinstance(alert, Adw.AlertDialog)
    assert "No space left on device" in alert.get_body()
    assert not window._banner.get_revealed()


def test_failed_apply_cleared_by_next(window: BigStyleWindow) -> None:
    window._hinted = True
    # The sheet an apply writes, which the window then loads.
    user_css = window._paths.config_home / "gtk-4.0" / "gtk.css"
    user_css.parent.mkdir(parents=True)
    user_css.write_text("")
    window._apply_failed(window._draft, PermissionError("denied"))
    assert window._banner.get_revealed()

    window._applied_ok(window._draft)

    assert not window._banner.get_revealed()


def test_choice_after_a_failed_apply_is_written(
    window: BigStyleWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed apply may have published part of its draft: choosing the old look writes it."""
    window._hinted = True
    before = window._applied
    assert before is not None
    window._apply_failed(
        replace(before, profile=before.profile.with_changes(name="Other")), OSError()
    )
    started: list[Appearance] = []
    monkeypatch.setattr(window, "_apply", started.append)

    window._draft = before
    window._apply_draft()

    assert started == [before]


def test_unreadable_import_names_the_reason(
    window: BigStyleWindow, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    theme = tmp_path / "theme.json"
    theme.write_text('{"name": "Mine"}')

    class Chosen:
        def open_finish(self, _result: object) -> Gio.File:
            return Gio.File.new_for_path(str(theme))

    window._import_chosen(Chosen(), None)

    assert window._banner.get_title() == _("The theme could not be read: {detail}").format(
        detail=_("the file is not a valid BigStyle theme")
    )
    assert "invalid appearance profile" in capsys.readouterr().err


def test_refused_apply_names_the_file(window: BigStyleWindow) -> None:
    window._hinted = True
    denied = PermissionError(13, "Permission denied", "/home/me/.config/kdeglobals")

    window._apply_failed(window._draft, denied)

    assert window._banner.get_title() == _("The style could not be applied: {detail}").format(
        detail=_("permission to use {path} was denied").format(path=denied.filename)
    )


def test_edit_renames_own_theme(window: BigStyleWindow, monkeypatch: pytest.MonkeyPatch) -> None:
    opened: list[tuple[AppearanceProfile, SaveTheme]] = []

    def editor(profile: AppearanceProfile, on_save: SaveTheme, _depth: object) -> Adw.Dialog:
        opened.append((profile, on_save))
        return Adw.Dialog()

    monkeypatch.setattr("bigstyle_gui.window.ProfileEditor", editor)
    edit = window.lookup_action("edit")
    assert edit is not None
    assert not edit.get_enabled(), "a built-in theme is copied, never edited"
    mine = AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(name="Mine")
    assert _saved(window, None, mine)
    assert edit.get_enabled()

    window.activate_action("win.edit", None)

    [(profile, on_save)] = opened
    assert profile.name == "Mine"
    outcome: list[Exception | None] = []
    on_save(profile.with_changes(name="Renamed"), outcome.append)
    _until(lambda: bool(outcome))
    assert outcome == [None]
    assert [theme.name for theme in window._library.profiles] == ["Renamed"]


def test_slow_apply_gives_focus_back(
    window: BigStyleWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    release = threading.Event()
    monkeypatch.setattr(
        "bigstyle_gui.window.apply_style", lambda *_args, **_options: release.wait(10)
    )
    window.present()
    _until(window.get_mapped)
    card = next(card for card in window._cards if card.entry.profile != window._draft.profile)
    assert card.grab_focus()

    card.emit("clicked")
    # Shaded once the apply has run past the delay: the content goes insensitive.
    _run_until(lambda: not window._split.get_sensitive())
    release.set()
    _run_until(lambda: not window._writes.busy)

    assert window.get_focus() is card


def test_gallery_cells_leave_names_to_cards(window: BigStyleWindow) -> None:
    assert window._cards
    for card in window._cards:
        cell = card.get_ancestor(Gtk.FlowBoxChild)
        assert isinstance(cell, Gtk.FlowBoxChild)

        # A cell with a role of its own reads both cards of a pair as one name.
        assert Gtk.test_accessible_has_role(cell, Gtk.AccessibleRole.GENERIC)
        assert not cell.get_focusable()


def test_restore_keeps_focus_in_group() -> None:
    Adw.init()
    group = SettingsGroup("Corners", restore=lambda: group.show_changed(False))
    control = Adw.SwitchRow(title="Square corners")
    group.add(control)
    group.show_changed(True)
    window = Gtk.Window(child=group)
    window.present()
    try:
        _until(window.get_mapped)
        button = group.restore_button
        assert button is not None
        assert button.grab_focus()

        # As Enter or Space does: GTK emits clicked once the press is drawn.
        button.activate()
        _until(lambda: not button.get_visible())

        focus = window.get_focus()
        assert focus is control or (focus is not None and focus.is_ancestor(control))
    finally:
        window.destroy()


def test_restore_leaves_focus_on_restored_choice() -> None:
    Adw.init()
    tiles = ChoiceTiles("Finish", ["Flat", "Tonal"])
    tiles.selected = 1

    def restore() -> None:
        tiles.selected = 0
        group.show_changed(False)

    group = SettingsGroup("Finish", restore=restore)
    group.add(tiles)
    group.show_changed(True)
    window = Gtk.Window(child=group)
    window.present()
    try:
        _until(window.get_mapped)
        button = group.restore_button
        assert button is not None
        assert button.grab_focus()

        button.activate()
        _until(lambda: not button.get_visible())

        assert window.get_focus() is tiles.buttons[0]
    finally:
        window.destroy()


def test_restore_is_named_by_its_group() -> None:
    Adw.init()
    group = SettingsGroup("Corners", restore=lambda: None)
    group.show_changed(True)
    window = Gtk.Window(child=group)
    window.present()
    try:
        _until(window.get_mapped)
        button = group.restore_button
        assert button is not None

        # A labelled-by relation outranks the label: the name would be "Restore" alone.
        assert not Gtk.test_accessible_has_relation(button, Gtk.AccessibleRelation.LABELLED_BY)
        assert Gtk.test_accessible_has_property(button, Gtk.AccessibleProperty.LABEL)
    finally:
        window.destroy()


def test_checked_choices_keep_ink() -> None:
    Adw.init()
    display = Gdk.Display.get_default()
    assert display is not None
    # The desktop sheet as the Tonal finish writes it: a checked button in the
    # accent's foreground, over an accent face style.css replaces.
    desktop = Gtk.CssProvider()
    desktop.load_from_string("button:checked, button:checked:hover { color: rgb(255, 255, 255); }")
    own = Gtk.CssProvider()
    own.load_from_path(str(STYLE_CSS))
    Gtk.StyleContext.add_provider_for_display(display, desktop, Gtk.STYLE_PROVIDER_PRIORITY_USER)
    Gtk.StyleContext.add_provider_for_display(display, own, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
    text = Gtk.Label(label="Accent color")
    pill = Gtk.ToggleButton(label="The theme's own", css_classes=["pill-choice"], active=True)
    swatch = Gtk.ToggleButton(css_classes=["swatch"], active=True)
    segments = Gtk.Box(css_classes=["segments"])
    segment = Gtk.ToggleButton(label="Normal", active=True)
    segments.append(segment)
    box = Gtk.Box()
    for widget in (text, pill, swatch, segments):
        box.append(widget)
    window = Gtk.Window(child=box)
    window.present()
    try:
        _until(window.get_mapped)
        for button in (pill, swatch, segment):
            assert button.get_color().equal(text.get_color()), button.get_css_classes()
    finally:
        window.destroy()
        Gtk.StyleContext.remove_provider_for_display(display, own)
        Gtk.StyleContext.remove_provider_for_display(display, desktop)
