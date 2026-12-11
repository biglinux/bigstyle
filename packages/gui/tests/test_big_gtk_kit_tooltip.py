"""The copied big_gtk_kit tooltip card; it needs a display."""

from __future__ import annotations

import os
import time
import weakref

import gi
import pytest

gi.require_version("Gtk", "4.0")

from big_gtk_kit import tooltip  # noqa: E402
from gi.repository import GLib, Gtk  # noqa: E402

pytestmark = pytest.mark.skipif(
    os.environ.get("BIGSTYLE_CONTRACT_DISPLAY") != "1",
    reason="set BIGSTYLE_CONTRACT_DISPLAY=1 under a dedicated display",
)


def pump() -> None:
    context = GLib.MainContext.default()
    for _ in range(50):
        while context.iteration(False):
            pass
        time.sleep(0.002)


def test_card_geometry_is_the_card() -> None:
    """The compositor frames a popup's window geometry: space round the card
    would show as a second box under big-compositor."""
    tooltip.install()
    owner = Gtk.Button(label="Save", tooltip_text="Save the document")
    window = Gtk.Window(child=owner)
    window.present()
    pump()
    engine = getattr(window, tooltip._ENGINE)
    tooltip._silence(owner)
    engine.owner = weakref.ref(owner)
    engine.show(instant=True)
    pump()
    card = engine.card
    surface = card.get_surface()
    assert card.get_visible()
    # GTK keeps the card's shadow outside the geometry itself; padding on the
    # popover would widen the surface past the widget.
    assert (surface.get_width(), surface.get_height()) == (
        card.get_width(),
        card.get_height(),
    )
    window.destroy()
