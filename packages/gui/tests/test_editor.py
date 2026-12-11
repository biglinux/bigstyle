"""The theme editor: what closing it does."""

import gc
import os
from collections.abc import Callable

import big_gtk_kit
import gi
import pytest
from bigstyle.appearance import all_profile_entries
from bigstyle.model import AppearanceProfile, ColorRole, ThemeVariant

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from bigstyle_gui.editor import ProfileEditor  # noqa: E402
from bigstyle_gui.i18n import _  # noqa: E402
from gi.repository import Adw, Gdk, GLib  # noqa: E402

pytestmark = pytest.mark.skipif(
    os.environ.get("BIGSTYLE_CONTRACT_DISPLAY") != "1",
    reason="set BIGSTYLE_CONTRACT_DISPLAY=1 under a dedicated display",
)


def _settle(milliseconds: int = 300) -> None:
    """Run the main loop long enough for a dialog to open or close."""
    loop = GLib.MainLoop()
    GLib.timeout_add(milliseconds, loop.quit)
    loop.run()


def _window() -> Adw.Window:
    Adw.init()
    # As the program does: a dialog over a window with no focus kept its sheet.
    big_gtk_kit.install()
    window = Adw.Window(default_width=800, default_height=600)
    window.present()
    _settle()
    return window


def test_untouched_editor_holds_its_theme() -> None:
    Adw.init()
    for entry in all_profile_entries(()):
        editor = ProfileEditor(entry.profile, lambda _profile, finished: finished(None))
        assert editor._current_profile() == entry.profile, entry.profile.name


def test_closing_asks_only_after_changes() -> None:
    window = _window()
    profile = AppearanceProfile.defaults(ThemeVariant.DARK)
    try:
        untouched = ProfileEditor(profile, lambda _profile, finished: finished(None))
        untouched.present(window)
        _settle()
        untouched.close()
        _settle()
        assert not untouched.get_mapped()

        edited = ProfileEditor(profile, lambda _profile, finished: finished(None))
        edited.present(window)
        _settle()
        red = Gdk.RGBA(red=1, green=0, blue=0, alpha=1)
        edited._color_buttons[ColorRole.ACCENT_BG].set_rgba(red)
        edited.close()
        _settle()
        assert edited.get_mapped()
        assert isinstance(window.get_visible_dialog(), Adw.AlertDialog)
    finally:
        window.destroy()


def test_closed_editors_are_freed() -> None:
    # Each editor closed held about 5 MB until the program quit.
    window = _window()
    opened = 5
    freed: list[int] = []
    try:
        for index in range(opened):
            editor = ProfileEditor(
                AppearanceProfile.defaults(ThemeVariant.DARK),
                lambda _profile, finished: finished(None),
            )
            editor.weak_ref(freed.append, index)
            # The map and the color rows held handlers that kept the dialog.
            editor._map.weak_ref(freed.append, 100 + index)
            editor._color_buttons[ColorRole.ACCENT_BG].weak_ref(freed.append, 200 + index)
            editor.present(window)
            _settle()
            assert editor.get_mapped()
            editor.close()
            del editor
            _settle()
        # The last one finishes closing, and letting go, after its animation.
        for _attempt in range(10):
            gc.collect()
            _settle()
    finally:
        window.destroy()

    assert sorted(freed) == [*range(opened), *range(100, 100 + opened), *range(200, 200 + opened)]


def test_editor_waits_for_the_save() -> None:
    window = _window()
    pending: list[Callable[[Exception | None], None]] = []
    editor = ProfileEditor(
        AppearanceProfile.defaults(ThemeVariant.DARK),
        lambda _profile, finished: pending.append(finished),
    )
    try:
        editor.present(window)
        _settle()

        editor._save_button.emit("clicked")
        editor.close()
        _settle()

        assert editor.get_mapped() and not editor._content.get_sensitive()
        pending.pop()(PermissionError(13, "Permission denied", "/home/me/themes.json"))
        assert editor._content.get_sensitive()
        alert = window.get_visible_dialog()
        assert isinstance(alert, Adw.AlertDialog)
        assert alert.get_body() == _(
            "Your changes are still in the editor. Reason: {detail}"
        ).format(
            detail=_("permission to use {path} was denied").format(path="/home/me/themes.json")
        )
        _settle()
        alert.close()
        _settle()
        # Closing the alert leaves the person on Save, to try again.
        assert window.get_focus() is editor._save_button

        editor._save_button.emit("clicked")
        pending.pop()(None)
        _settle()
        assert not editor.get_mapped()
    finally:
        window.destroy()
