"""GTK 4 windows wear big-compositor's corners from BigStyle's frame stylesheet.

Rendered: each configuration's stylesheet (`window_frame_css`) is loaded at
user priority, as `gtk.css` imports it, and the windows report the alpha of a
top corner and what they draw past their sides, where the compositor draws
the shadow.
"""

import os
import time

import pytest
from bigstyle.compositor import window_frame
from bigstyle.depth import DepthPreferences
from bigstyle.gtk import generate_reduced_css, window_frame_css

pytestmark = pytest.mark.skipif(
    os.environ.get("BIGSTYLE_CONTRACT_DISPLAY") != "1",
    reason="set BIGSTYLE_CONTRACT_DISPLAY=1 under a dedicated display",
)

REDUCED = "[effects]\nreduced = true\n"
ROUND = "[effects]\nreduced = false\n"
ALWAYS = '[decorations]\nsquare_corners = "always"\n'
# Keys of the shadow and sides, which the frame reads none of.
SHADOW = "[decorations]\nshadow_size = 38\nborder_width = 4\n"
# How far from the window's side the shadow's alpha is read.
OUTSIDE = 3


def radius(pixels: int) -> str:
    return f"[decorations]\ncorner_radius = {pixels}\n"


@pytest.fixture
def wear():
    """Give the display one configuration's frame stylesheet at a time."""
    from gi.repository import Adw, Gdk, Gtk

    Adw.init()
    provider = Gtk.CssProvider()
    display = Gdk.Display.get_default()
    Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_USER)
    reduced = generate_reduced_css(DepthPreferences.defaults(), gtk4=True)

    def load(text: str) -> None:
        provider.load_from_string(window_frame_css(window_frame(text), reduced))
        settle()

    yield load
    Gtk.StyleContext.remove_provider_for_display(display, provider)


def settle(seconds: float = 0.4) -> None:
    from gi.repository import GLib

    context = GLib.MainContext.default()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        context.iteration(False)
        time.sleep(0.005)


def window(title: str):
    from gi.repository import Adw, Gtk

    view = Adw.ToolbarView(content=Gtk.Label(label=title))
    view.add_top_bar(Adw.HeaderBar())
    return Adw.Window(content=view, default_width=300, default_height=200, title=title)


def corner(window) -> int:
    """Return the alpha of the window's drawing at its top-left pixel."""
    from gi.repository import Gdk, Graphene, Gtk

    width, height = window.get_width(), window.get_height()
    snapshot = Gtk.Snapshot()
    Gtk.WidgetPaintable(widget=window).snapshot(snapshot, width, height)
    texture = window.get_renderer().render_texture(
        snapshot.to_node(), Graphene.Rect().init(0, 0, width, height)
    )
    downloader = Gdk.TextureDownloader.new(texture)
    downloader.set_format(Gdk.MemoryFormat.R8G8B8A8)
    data, _ = downloader.download_bytes()
    return data.get_data()[3]


def shadow_of(window) -> tuple[int, int]:
    """Return how wide the window's shadow is and its alpha OUTSIDE pixels from its side."""
    from gi.repository import Gdk, Graphene, Gsk, Gtk

    width = round(window.get_surface_transform()[0])
    height = window.get_height()
    snapshot = Gtk.Snapshot()
    Gtk.WidgetPaintable(widget=window).snapshot(snapshot, window.get_width(), height)
    node = snapshot.to_node()
    # The paintable clips the window's drawing to its bounds; the shadow lies past them.
    if isinstance(node, Gsk.ClipNode):
        node = node.get_child()
    texture = window.get_renderer().render_texture(
        node, Graphene.Rect().init(-width, 0, width, height)
    )
    downloader = Gdk.TextureDownloader.new(texture)
    downloader.set_format(Gdk.MemoryFormat.R8G8B8A8)
    data, stride = downloader.download_bytes()
    return width, data.get_data()[(height // 2) * stride + (width - OUTSIDE) * 4 + 3]


@pytest.mark.parametrize(
    ("configurations", "square"),
    [
        ([ROUND, REDUCED, ROUND], [False, True, False]),
        ([ROUND, ALWAYS, ROUND], [False, True, False]),
        ([radius(0), radius(40)], [True, False]),
    ],
)
def test_window_corners_follow_the_compositor(wear, configurations, square) -> None:
    shown = window("corners")
    shown.present()
    try:
        corners = []
        for text in configurations:
            wear(text)
            corners.append(corner(shown) == 255)
    finally:
        shown.destroy()

    assert corners == square


def test_compositor_draws_window_shadows(wear) -> None:
    behind, in_use = window("behind"), window("in use")
    behind.present()
    settle()
    in_use.present()
    settle(1.0)
    try:
        # The window presented last is the one in use.
        assert in_use.is_active() and not behind.is_active()
        drawn = {}
        for text in (SHADOW, REDUCED):
            wear(text)
            drawn[text] = (shadow_of(behind), shadow_of(in_use))
    finally:
        behind.destroy()
        in_use.destroy()

    # Only the transparent band GTK resizes from, whatever the shadow and sides.
    assert all(pair == ((20, 0), (20, 0)) for pair in drawn.values()), drawn
