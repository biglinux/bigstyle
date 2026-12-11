"""Every numeric preference control must stay reachable by assistive technology."""

import os
import re
import tempfile
from pathlib import Path

import gi
import pytest
from bigstyle.model import AppearanceProfile, ThemeVariant
from bigstyle.transaction import UserPaths

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from bigstyle_gui.editor import ProfileEditor  # noqa: E402
from bigstyle_gui.style_page import StylePage  # noqa: E402
from bigstyle_gui.text_page import TextPage  # noqa: E402
from bigstyle_gui.writes import BackgroundWrites  # noqa: E402
from gi.repository import Adw, Gtk  # noqa: E402

# Without the opt-in GDK falls back to wayland-0, the desktop of whoever runs
# the suite.
needs_display = pytest.mark.skipif(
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


def _numeric_controls(root: Gtk.Widget) -> list[Gtk.Widget]:
    return [widget for widget in _walk(root) if isinstance(widget, Gtk.SpinButton)]


def _pages() -> Gtk.Widget:
    """Every page that holds a numeric setting."""
    Adw.init()
    box = Gtk.Box()
    # Read only, and never written: nothing here switches the blur.
    home = Path(tempfile.gettempdir(), "bigstyle-no-home")
    paths = UserPaths(home / "config", home / "data", home / "state")
    style = StylePage(
        lambda _change: None, paths, lambda _message: None, BackgroundWrites(lambda: None)
    )
    for page in (style, TextPage(lambda _change: None)):
        box.append(page.widget)
    return box


def _editor() -> Gtk.Widget:
    Adw.init()
    dialog = ProfileEditor(AppearanceProfile.defaults(ThemeVariant.DARK), lambda *_: None)
    return dialog.get_child()


@needs_display
@pytest.mark.parametrize(
    ("name", "factory", "expected"),
    [("pages", _pages, 3), ("editor", _editor, 0)],
)
def test_numeric_preferences_expose_a_spin_button(
    name: str, factory: object, expected: int
) -> None:
    root = factory()
    controls = _numeric_controls(root)

    assert len(controls) == expected, f"{name} exposes {len(controls)} numeric controls"
    for control in controls:
        assert Gtk.test_accessible_has_role(control, Gtk.AccessibleRole.SPIN_BUTTON)
        assert Gtk.test_accessible_has_property(control, Gtk.AccessibleProperty.LABEL)
        # A spin button delegates keyboard focus to its internal text node.
        assert any(child.get_focusable() for child in _walk(control))


@needs_display
@pytest.mark.parametrize("factory", [_pages, _editor])
def test_numeric_preferences_avoid_spin_rows(factory: object) -> None:
    # Adw.SpinRow publishes no accessible node in this stack, so its value,
    # bounds, and actions disappear from assistive technology entirely.
    assert not [widget for widget in _walk(factory()) if isinstance(widget, Adw.SpinRow)]


def test_no_module_builds_spin_rows() -> None:
    # Guards the modules whose widgets the inventory above does not build.
    import bigstyle_gui

    package = Path(bigstyle_gui.__file__).parent
    offenders = [
        module.name
        for module in sorted(package.glob("*.py"))
        if re.search(r"Adw\.SpinRow\b", module.read_text())
    ]

    assert offenders == []
