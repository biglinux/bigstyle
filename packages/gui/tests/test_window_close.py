"""Closing the window while it writes to the desktop."""

import os
import signal
import threading
import time
from pathlib import Path

import gi
import pytest

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from bigstyle_gui.app import BigStyleApplication  # noqa: E402
from bigstyle_gui.editor import ProfileEditor  # noqa: E402
from gi.repository import Adw, GLib, Gtk  # noqa: E402

pytestmark = pytest.mark.skipif(
    os.environ.get("BIGSTYLE_CONTRACT_DISPLAY") != "1",
    reason="set BIGSTYLE_CONTRACT_DISPLAY=1 under a dedicated display",
)


def _until(done) -> None:
    deadline = time.monotonic() + 5
    while not done():
        assert time.monotonic() < deadline, "timed out"
        GLib.MainContext.default().iteration(False)
        time.sleep(0.01)


def _catches(number: int) -> bool:
    """Whether this process has a handler for signal `number` (SigCgt in /proc)."""
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("SigCgt:"):
            return bool(int(line.split()[1], 16) >> (number - 1) & 1)
    raise AssertionError("no SigCgt in /proc/self/status")


@pytest.fixture(scope="module")
def application() -> BigStyleApplication:
    application = BigStyleApplication()
    application.register(None)
    return application


@pytest.mark.parametrize("close", ["window", "quit", "signal"])
def test_closing_waits_for_a_shadow_write(
    close: str, application: BigStyleApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, folder in (
        ("HOME", ""),
        ("XDG_CONFIG_HOME", "config"),
        ("XDG_DATA_HOME", "data"),
        ("XDG_STATE_HOME", "state"),
    ):
        monkeypatch.setenv(name, str(tmp_path / folder))
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "big-compositor:big")
    config = tmp_path / "config" / "big-compositor" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text("[decorations]\nshadow_size = 30\n")
    release = threading.Event()
    written: list[dict] = []

    def slow_write(_paths: object, changes: dict) -> None:
        release.wait(5)
        written.append(changes)

    monkeypatch.setattr("bigstyle_gui.style_page.set_frame_effects", slow_write)
    application.activate()
    window = application.get_active_window()
    _until(window.get_mapped)
    # Whether the write had landed when the window went away.
    destroyed: list[bool] = []
    window.connect("unrealize", lambda _window: destroyed.append(bool(written)))
    window._style._menu_shadow.set_value(20)

    if close == "window":
        window.close()
    elif close == "quit":
        application.activate_action("quit", None)
    else:
        # Uncaught, SIGTERM would end the test run itself.
        assert _catches(signal.SIGTERM)
        signal.raise_signal(signal.SIGTERM)
        # GLib hands the signal to the main loop a moment later.
        _until(lambda: not window.get_visible())
    GLib.MainContext.default().iteration(False)
    assert destroyed == []

    release.set()
    _until(lambda: bool(destroyed))
    assert destroyed == [True]
    assert written == [{"menu_shadow_size": 20}]


def _press_quit_keys(dialog: Adw.Dialog) -> None:
    """Run what Ctrl+Q does inside `dialog`, whose keys never reach the window."""
    controllers = dialog.observe_controllers()
    for index in range(controllers.get_n_items()):
        controller = controllers.get_item(index)
        if not isinstance(controller, Gtk.ShortcutController):
            continue
        for position in range(controller.get_n_items()):
            shortcut = controller.get_item(position)
            if shortcut.get_trigger().to_string() == "<Control>q":
                assert shortcut.get_action().activate(Gtk.ShortcutActionFlags(0), dialog, None)
                return
    raise AssertionError("Ctrl+Q does nothing inside the dialog")


@pytest.mark.parametrize(
    ("close", "editor_state"), [("quit", "untouched"), ("quit", "saving"), ("signal", "edited")]
)
def test_quitting_closes_the_editor_first(
    close: str,
    editor_state: str,
    application: BigStyleApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name, folder in (
        ("HOME", ""),
        ("XDG_CONFIG_HOME", "config"),
        ("XDG_DATA_HOME", "data"),
        ("XDG_STATE_HOME", "state"),
    ):
        monkeypatch.setenv(name, str(tmp_path / folder))
    release = threading.Event()
    saved: list[str] = []

    def slow_save(_paths: object, _original: object, profile: object) -> None:
        release.wait(5)
        saved.append(profile.name)
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("bigstyle_gui.window.save_theme", slow_save)
    application.activate()
    window = application.get_active_window()
    _until(window.get_mapped)
    window.activate_action("win.create", None)
    editor = window.get_visible_dialog()
    assert isinstance(editor, ProfileEditor)
    name = editor._name.get_text()
    if editor_state == "edited":
        editor._name.set_text("Mine")
    elif editor_state == "saving":
        editor._save_button.emit("clicked")

    if close == "quit":
        _press_quit_keys(editor)
    else:
        signal.raise_signal(signal.SIGTERM)
    _until(lambda: not window.get_visible())

    assert window.get_visible_dialog() is None
    release.set()
    _until(lambda: window not in application.get_windows())
    assert saved == ([name] if editor_state == "saving" else [])


@pytest.mark.parametrize("answer", ["keep", "discard"])
def test_quit_asks_before_throwing_edits_away(
    answer: str,
    application: BigStyleApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name, folder in (
        ("HOME", ""),
        ("XDG_CONFIG_HOME", "config"),
        ("XDG_DATA_HOME", "data"),
        ("XDG_STATE_HOME", "state"),
    ):
        monkeypatch.setenv(name, str(tmp_path / folder))
    application.activate()
    window = application.get_active_window()
    _until(window.get_mapped)
    window.activate_action("win.create", None)
    editor = window.get_visible_dialog()
    assert isinstance(editor, ProfileEditor)
    editor._name.set_text("Mine")

    _press_quit_keys(editor)

    try:
        ask = window.get_visible_dialog()
        assert isinstance(ask, Adw.AlertDialog)
        if answer == "keep":
            # Escape or the close button answer "keep", the close response.
            ask.close()
            _until(lambda: window.get_visible_dialog() is editor)
            assert window.get_visible()
            # A save closes the editor later: the quit was called off.
            editor.force_close()
            _until(lambda: window.get_visible_dialog() is None)
            for _ in range(20):
                GLib.MainContext.default().iteration(False)
                time.sleep(0.01)
            assert window in application.get_windows()
        else:
            ask.emit(f"response::{answer}", answer)
            _until(lambda: window not in application.get_windows())
    finally:
        window.destroy()
