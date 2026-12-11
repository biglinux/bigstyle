"""Render real GTK 4 widget trees so selectors are checked against live nodes.

String assertions on generated CSS cannot tell a selector that styles the wrong
node from one that styles nothing, because both produce valid output. This
harness builds the actual libadwaita widget trees, applies the generated
stylesheet at user priority, and renders the result to pixels.
"""

import os
from dataclasses import dataclass, field
from io import BytesIO

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk  # noqa: E402

WIDTH = 900
HEIGHT = 620


# Presenting a window is how this harness gets real pixels, so it must never
# run against a session someone is using: the windows would appear on their
# desktop. A caller on a private compositor opts in explicitly.
OPT_IN = "BIGSTYLE_CONTRACT_DISPLAY"


def force_color_scheme(dark: bool) -> None:
    """Make libadwaita agree with the palette being measured.

    Without this every "dark" render in this harness is libadwaita's *light*
    stylesheet with dark planes painted over it: the generated CSS moves the
    surfaces and libadwaita keeps supplying a near-black foreground, so labels
    come out dark on dark and the image looks like a contrast defect in the
    product.
    """
    Adw.StyleManager.get_default().set_color_scheme(
        Adw.ColorScheme.FORCE_DARK if dark else Adw.ColorScheme.FORCE_LIGHT
    )


def display_is_available() -> bool:
    """Report whether a Wayland display dedicated to this harness is reachable.

    The measurements hold for pixels as a Wayland session draws them; under
    Xvfb they fail, so an X11 display alone skips.
    """
    if os.environ.get(OPT_IN) != "1":
        return False
    return bool(os.environ.get("WAYLAND_DISPLAY"))


@dataclass(frozen=True, slots=True)
class Region:
    """Pixel bounds of one named widget inside the rendered gallery."""

    x: int
    y: int
    width: int
    height: int

    @property
    def bottom(self) -> int:
        return self.y + self.height

    @property
    def center_x(self) -> int:
        return self.x + self.width // 2


@dataclass(frozen=True, slots=True)
class NodeSignature:
    """One observed public CSS node name and its live style classes."""

    name: str
    classes: frozenset[str]


@dataclass(frozen=True, slots=True)
class Gallery:
    """One rendered gallery plus the bounds of every probed widget."""

    pixels: object
    regions: dict[str, Region]
    scale_factor: int = 1
    node_paths: dict[str, tuple[NodeSignature, ...]] = field(default_factory=dict)
    state_flags: dict[str, frozenset[str]] = field(default_factory=dict)

    def lightness(self, x: int, y: int) -> float:
        """Return the perceived lightness of one pixel."""
        red, green, blue = self.pixels.getpixel((x, y))[:3]
        return (max(red, green, blue) + min(red, green, blue)) / 510

    def row_lightness(self, y: int, start: int, end: int) -> float:
        """Return the mean lightness of one horizontal span."""
        samples = [self.lightness(x, y) for x in range(start, end)]
        return sum(samples) / len(samples)


def _build_window() -> tuple[Gtk.Window, dict[str, Gtk.Widget]]:
    window = Adw.ApplicationWindow(title="BigStyle contract gallery")
    window.set_default_size(WIDTH, HEIGHT)

    view = Adw.ToolbarView()
    header = Adw.HeaderBar()
    view.add_top_bar(header)

    toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    toolbar.add_css_class("toolbar")
    for label in ("Open", "Save"):
        toolbar.append(Gtk.Button(label=label))
    view.add_top_bar(toolbar)

    tab_view = Adw.TabView()
    tab_bar = Adw.TabBar(view=tab_view)
    view.add_top_bar(tab_bar)
    for title in ("First", "Second"):
        page = tab_view.append(Gtk.Label(label=f"page {title}"))
        page.set_title(title)

    notebook = Gtk.Notebook()
    for title in ("Alpha", "Beta"):
        notebook.append_page(Gtk.Label(label=f"body {title}"), Gtk.Label(label=title))

    entry = Gtk.Entry()
    button = Gtk.Button(label="Raised")
    # A semantic action carries its own hue, so it needs its own fixture: the
    # neutral raised rules must not wash its fill out.
    suggested = Gtk.Button(label="Suggested")
    suggested.add_css_class("suggested-action")

    # A tab bar outside AdwToolbarView keeps an opaque `.box` child, so it is
    # the only place where styling the outer `tabbar` node stays invisible.
    loose_view = Adw.TabView()
    loose_tab_bar = Adw.TabBar(view=loose_view)
    for title in ("Loose one", "Loose two"):
        page = loose_view.append(Gtk.Label(label=f"loose {title}"))
        page.set_title(title)

    content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    content.set_margin_top(12)
    content.set_margin_bottom(12)
    content.set_margin_start(12)
    content.set_margin_end(12)
    content.append(loose_tab_bar)
    content.append(tab_view)
    content.append(notebook)
    content.append(entry)
    content.append(button)
    content.append(suggested)
    view.set_content(content)

    bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    bottom.add_css_class("toolbar")
    bottom.append(Gtk.Label(label="Bottom bar"))
    view.add_bottom_bar(bottom)

    window.set_content(view)
    probes: dict[str, Gtk.Widget] = {
        "window": window,
        "headerbar": header,
        "toolbar": toolbar,
        "tabbar": tab_bar,
        "loose_tabbar": loose_tab_bar,
        "notebook": notebook,
        "entry": entry,
        "button": button,
        "suggested": suggested,
        "bottom_bar": bottom,
        "content": content,
    }
    return window, probes


def _region_of(widget: Gtk.Widget, window: Gtk.Widget) -> Region | None:
    found, bounds = widget.compute_bounds(window)
    if not found:
        return None
    return Region(
        x=round(bounds.origin.x),
        y=round(bounds.origin.y),
        width=round(bounds.size.width),
        height=round(bounds.size.height),
    )


def _children(widget: Gtk.Widget) -> tuple[Gtk.Widget, ...]:
    children: list[Gtk.Widget] = []
    child = widget.get_first_child()
    while child is not None:
        children.append(child)
        child = child.get_next_sibling()
    return tuple(children)


def _descendants(widget: Gtk.Widget) -> tuple[Gtk.Widget, ...]:
    descendants: list[Gtk.Widget] = []
    pending = list(_children(widget))
    while pending:
        child = pending.pop(0)
        descendants.append(child)
        pending[0:0] = _children(child)
    return tuple(descendants)


def _node_signature(widget: Gtk.Widget) -> NodeSignature:
    return NodeSignature(
        name=widget.get_css_name(),
        classes=frozenset(widget.get_css_classes()),
    )


def _node_path(root: Gtk.Widget, target: Gtk.Widget) -> tuple[NodeSignature, ...]:
    def find(widget: Gtk.Widget) -> tuple[Gtk.Widget, ...] | None:
        if widget is target:
            return (widget,)
        for child in _children(widget):
            suffix = find(child)
            if suffix is not None:
                return (widget, *suffix)
        return None

    path = find(root)
    if path is None:
        raise AssertionError(f"{target.get_css_name()} is not below {root.get_css_name()}")
    return tuple(_node_signature(widget) for widget in path)


def render(css: str, backdrop: str | None = None) -> Gallery:
    """Render the gallery with one generated stylesheet applied.

    With `backdrop`, translucent pixels are composited over that color, so a
    surface's alpha shows in the result.
    """
    from PIL import Image

    Adw.init()
    display = Gdk.Display.get_default()
    if display is None:
        raise RuntimeError("no GDK display for the contract gallery")
    # A state change eases in; a frame taken mid-transition is not the state.
    Gtk.Settings.get_for_display(display).props.gtk_enable_animations = False

    provider = Gtk.CssProvider()
    errors: list[str] = []
    provider.connect(
        "parsing-error",
        lambda _provider, _section, error: errors.append(error.message),
    )
    provider.load_from_string(css)
    Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_USER)

    window, probes = _build_window()
    paintable = Gtk.WidgetPaintable(widget=window)
    window.present()

    result: dict[str, object] = {}
    watchdog_id: int | None = None

    def quit_loop() -> None:
        nonlocal watchdog_id
        if watchdog_id is not None:
            GLib.source_remove(watchdog_id)
            watchdog_id = None
        loop.quit()

    def capture() -> bool:
        snapshot = Gtk.Snapshot()
        paintable.snapshot(snapshot, WIDTH, HEIGHT)
        node = snapshot.to_node()
        if node is None:
            result["error"] = "the gallery produced no render node"
            quit_loop()
            return False
        renderer = Gsk.CairoRenderer.new()
        renderer.realize_for_display(display)
        texture = renderer.render_texture(node, Graphene.Rect().init(0, 0, WIDTH, HEIGHT))
        result["png"] = texture.save_to_png_bytes().get_data()
        result["regions"] = {
            name: region
            for name, widget in probes.items()
            if (region := _region_of(widget, window)) is not None
        }
        renderer.unrealize()
        quit_loop()
        return False

    def timeout() -> bool:
        nonlocal watchdog_id
        watchdog_id = None
        result["error"] = "the gallery timed out"
        loop.quit()
        return False

    loop = GLib.MainLoop()
    GLib.timeout_add(300, capture)
    watchdog_id = GLib.timeout_add(8000, timeout)
    loop.run()

    window.destroy()
    Gtk.StyleContext.remove_provider_for_display(display, provider)

    if errors:
        raise AssertionError(f"generated CSS failed to parse: {errors[0]}")
    if "png" not in result:
        raise AssertionError(result.get("error", "the gallery never rendered"))

    image = Image.open(BytesIO(result["png"])).convert("RGBA")
    if backdrop is not None:
        image = Image.alpha_composite(Image.new("RGBA", image.size, backdrop), image)
    return Gallery(pixels=image.convert("RGB"), regions=result["regions"])
