"""Contract checks that render real GTK 4 widget trees instead of CSS strings."""

import pytest
from bigstyle.depth import DepthPreferences, Layout, Look
from bigstyle.gtk import generate_gtk4_css, generate_gtk4_sheet
from bigstyle.layout import panel_tokens
from bigstyle.model import AppearanceProfile, ColorRole, SurfaceOpacity, ThemeVariant
from bigstyle.presets import LIGHT_COLOR_PRESETS, counterpart

gallery = pytest.importorskip("gallery", reason="the contract gallery needs GTK 4 and libadwaita")

pytestmark = pytest.mark.skipif(
    not gallery.display_is_available(),
    reason=f"set {gallery.OPT_IN}=1 under a dedicated display to run the contract gallery",
)


def _render(
    regions: bool = False,
    controls: bool = False,
    *,
    variant: ThemeVariant = ThemeVariant.DARK,
) -> gallery.Gallery:
    return gallery.render(
        generate_gtk4_css(
            AppearanceProfile.defaults(variant),
            DepthPreferences(look=Look.SOFT if regions or controls else Look.FLAT),
        )
    )


def _loose_tray_lightness(rendered: gallery.Gallery) -> float:
    region = rendered.regions["loose_tabbar"]
    return rendered.row_lightness(region.y + 2, region.x + 40, region.x + region.width - 40)


def test_tab_tray_paints_the_visible_node() -> None:
    # A standalone AdwTabBar keeps an opaque `.box` child, so styling the outer
    # `tabbar` node produces valid CSS that never reaches a pixel.
    flat = _loose_tray_lightness(_render())
    styled = _loose_tray_lightness(_render(regions=True))

    assert abs(styled - flat) > 0.01


def test_top_stack_owns_one_content_contact() -> None:
    rendered = _render(regions=True, controls=True)
    tab_bar = rendered.regions["tabbar"]
    start, end = 300, 600
    tray_edge = rendered.row_lightness(tab_bar.bottom - 2, start, end)
    content = rendered.row_lightness(tab_bar.bottom + 12, start, end)
    contact = min(
        rendered.row_lightness(y, start, end) for y in range(tab_bar.bottom, tab_bar.bottom + 6)
    )

    # The stacked bars own their junction relief; the revealer owns the single
    # contact that separates the whole top region from the page.
    assert tray_edge > content
    assert contact < content


def test_bottom_bar_receives_content_shadow() -> None:
    rendered = _render(regions=True, controls=True)
    bottom = rendered.regions["bottom_bar"]
    start, end = 300, 600
    top_band = rendered.row_lightness(bottom.y + 1, start, end)
    face = rendered.row_lightness(bottom.y + bottom.height // 2, start, end)

    # A bottom bar sits under the content, so it receives a shadow instead of
    # casting one downwards.
    assert top_band < face


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_regions_separate_top_plane_from_window(
    variant: ThemeVariant,
) -> None:
    rendered = _render(regions=True, variant=variant)
    toolbar = rendered.regions["toolbar"]
    content = rendered.regions["content"]
    chrome = rendered.row_lightness(
        toolbar.y + toolbar.height // 2, toolbar.x + 300, toolbar.x + 600
    )
    page = rendered.row_lightness(content.bottom - 4, content.x + 300, content.x + 600)

    assert abs(chrome - page) > 0.03


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_elevated_controls_keep_one_light_direction(variant: ThemeVariant) -> None:
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parent))
    from material import measure_role

    rendered = _render(regions=True, controls=True, variant=variant)

    def sample(x: int, y: int) -> tuple[int, int, int]:
        return rendered.pixels.getpixel((x, y))[:3]

    for probe in ("button", "suggested"):
        region = rendered.regions[probe]
        measured = measure_role(
            sample, x=region.x, y=region.y, width=region.width, height=region.height
        )

        # An upper-left light source lights the top of a raised control and
        # shades its bottom; the reverse reads as a hole in the surface.
        assert measured.direction == "raised", f"{probe} reads as {measured.direction}"


def test_named_colors_carry_the_theme() -> None:
    from gi.repository import Adw, Gdk, Gtk

    profile = next(preset for preset in LIGHT_COLOR_PRESETS if preset.name == "Gruvbox Light")
    profile = profile.profile()
    Adw.init()
    display = Gdk.Display.get_default()
    theme, app = Gtk.CssProvider(), Gtk.CssProvider()
    theme.load_from_string(generate_gtk4_css(profile))
    app.load_from_string(".probe { color: @accent_bg_color; }")
    Gtk.StyleContext.add_provider_for_display(display, theme, Gtk.STYLE_PROVIDER_PRIORITY_USER)
    Gtk.StyleContext.add_provider_for_display(display, app, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    label = Gtk.Label(css_classes=["probe"])
    window = Gtk.Window(child=label)
    window.realize()
    try:
        color = label.get_color()
    finally:
        window.destroy()
        Gtk.StyleContext.remove_provider_for_display(display, theme)
        Gtk.StyleContext.remove_provider_for_display(display, app)

    rendered = "#" + "".join(
        f"{round(part * 255):02x}" for part in (color.red, color.green, color.blue)
    )
    assert rendered == profile.color(ColorRole.ACCENT_BG)


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_each_scheme_wears_its_own_palette(scheme: str) -> None:
    from gi.repository import Adw, Gdk, Gtk

    chosen = next(preset for preset in LIGHT_COLOR_PRESETS if preset.name == "Gruvbox Light")
    profile = chosen.profile()
    expected = profile if scheme == "light" else counterpart(profile)
    Adw.init()
    display = Gdk.Display.get_default()
    sheet = Gtk.CssProvider()
    errors: list[str] = []
    sheet.connect("parsing-error", lambda _provider, _section, error: errors.append(error.message))
    sheet.set_property(
        "prefers-color-scheme",
        Gtk.InterfaceColorScheme.LIGHT if scheme == "light" else Gtk.InterfaceColorScheme.DARK,
    )
    sheet.load_from_string(generate_gtk4_sheet(profile))
    probe = Gtk.CssProvider()
    probe.load_from_string(".probe { color: var(--window-fg-color); }")
    Gtk.StyleContext.add_provider_for_display(display, sheet, Gtk.STYLE_PROVIDER_PRIORITY_USER)
    Gtk.StyleContext.add_provider_for_display(
        display, probe, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
    label = Gtk.Label(css_classes=["probe"])
    window = Gtk.Window(child=label)
    window.realize()
    try:
        color = label.get_color()
    finally:
        window.destroy()
        Gtk.StyleContext.remove_provider_for_display(display, sheet)
        Gtk.StyleContext.remove_provider_for_display(display, probe)

    rendered = "#" + "".join(
        f"{round(part * 255):02x}" for part in (color.red, color.green, color.blue)
    )
    assert errors == []
    assert rendered == expected.color(ColorRole.WINDOW_FG)


@pytest.mark.parametrize("kind", ["navigation", "overlay"])
def test_floating_sidebar_is_a_card(kind: str) -> None:
    """The sidebar's body stands in from the window by the gap in either split view.

    A navigation split view holds each pane's toolbar view in a page, which the
    overlay split view does not, and the floating rules have to reach both.
    """
    from gi.repository import Adw, Gdk, GLib, Gtk

    Adw.init()
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)
    gap = panel_tokens(profile, DepthPreferences(layout=Layout.FLOATING)).gap
    sheet = Gtk.CssProvider()
    sheet.load_from_string(generate_gtk4_css(profile, DepthPreferences(layout=Layout.FLOATING)))
    display = Gdk.Display.get_default()
    Gtk.StyleContext.add_provider_for_display(display, sheet, Gtk.STYLE_PROVIDER_PRIORITY_USER)

    def pane(child: Gtk.Widget) -> Adw.ToolbarView:
        view = Adw.ToolbarView(content=child)
        view.add_top_bar(Adw.HeaderBar())
        return view

    body = Gtk.ScrolledWindow(child=Gtk.ListBox(css_classes=["navigation-sidebar"]))
    content = pane(Gtk.Label(label="content"))
    if kind == "navigation":
        split = Adw.NavigationSplitView(
            sidebar=Adw.NavigationPage(title="sidebar", child=pane(body)),
            content=Adw.NavigationPage(title="content", child=content),
        )
    else:
        split = Adw.OverlaySplitView(sidebar=pane(body), content=content)
    window = Adw.Window(content=split, default_width=900, default_height=600)
    window.present()
    try:
        context = GLib.MainContext.default()
        for _ in range(200):
            context.iteration(False)
            if body.get_width() > 0:
                break
        for _ in range(20):
            context.iteration(False)
        found, bounds = body.compute_bounds(window)
        assert found
        assert bounds.get_x() >= gap, (kind, bounds.get_x(), gap)
    finally:
        window.destroy()
        Gtk.StyleContext.remove_provider_for_display(display, sheet)


def test_view_toolbar_view_keeps_plane() -> None:
    """A window whose toolbar view is itself a view still shows the window's plane.

    Lists on the plane are cleared so they do not paint it twice; the plane
    itself must not be cleared with them, or the window shows what is under it.
    """
    from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk
    from PIL import Image

    Adw.init()
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(
        surface_opacity=SurfaceOpacity(86, 86, 86, 100)
    )
    sheet = Gtk.CssProvider()
    # In the floating layout the toolbar view itself is the content plane.
    sheet.load_from_string(generate_gtk4_css(profile, DepthPreferences(layout=Layout.FLOATING)))
    display = Gdk.Display.get_default()
    Gtk.StyleContext.add_provider_for_display(display, sheet, Gtk.STYLE_PROVIDER_PRIORITY_USER)
    content = Adw.ToolbarView(css_classes=["view"], content=Gtk.Label(label="review"))
    content.add_top_bar(Adw.HeaderBar())
    window = Adw.Window(content=content, default_width=400, default_height=300)
    window.present()
    try:
        context = GLib.MainContext.default()
        for _ in range(200):
            context.iteration(False)
            if content.get_height() > 0:
                break
        for _ in range(20):
            context.iteration(False)
        snapshot = Gtk.Snapshot()
        Gtk.WidgetPaintable(widget=window).snapshot(snapshot, 400, 300)
        renderer = Gsk.CairoRenderer.new()
        renderer.realize_for_display(display)
        texture = renderer.render_texture(snapshot.to_node(), Graphene.Rect().init(0, 0, 400, 300))
        renderer.unrealize()
        found, bounds = content.compute_bounds(window)
        assert found
        import io

        image = Image.open(io.BytesIO(texture.save_to_png_bytes().get_data())).convert("RGBA")
        bottom = int(bounds.get_y() + bounds.get_height()) - 20
        alpha = image.getpixel((int(bounds.get_x()) + 20, bottom))[3]
    finally:
        window.destroy()
        Gtk.StyleContext.remove_provider_for_display(display, sheet)

    assert alpha >= round(255 * 0.86) - 2, alpha


def test_nested_split_view_paints_once() -> None:
    """GNOME Text Editor's layout: a header over a split view whose content is a slot.

    The toolbar view's content is painted already, so neither the slot nor the
    sidebar paints again: each lets the desktop through at the window's opacity.
    """
    import io

    from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk
    from PIL import Image

    Adw.init()
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(
        surface_opacity=SurfaceOpacity(80, 80, 80, 80)
    )
    display = Gdk.Display.get_default()
    alphas = {}
    for look in (Look.FLAT, Look.SOFT):
        sheet = Gtk.CssProvider()
        sheet.load_from_string(generate_gtk4_css(profile, DepthPreferences(look=look)))
        Gtk.StyleContext.add_provider_for_display(display, sheet, Gtk.STYLE_PROVIDER_PRIORITY_USER)
        page = Adw.ToolbarView(content=Gtk.Label(label="text", vexpand=True))
        sidebar = Adw.Bin(child=Gtk.Label(label="properties"), width_request=150)
        split = Adw.OverlaySplitView(sidebar=sidebar, content=Adw.Bin(child=page))
        outer = Adw.ToolbarView(content=split)
        outer.add_top_bar(Adw.HeaderBar())
        window = Adw.Window(content=outer, default_width=600, default_height=400)
        window.present()
        try:
            context = GLib.MainContext.default()
            for _ in range(200):
                context.iteration(False)
                if page.get_height() > 0:
                    break
            for _ in range(20):
                context.iteration(False)
            snapshot = Gtk.Snapshot()
            Gtk.WidgetPaintable(widget=window).snapshot(snapshot, 600, 400)
            renderer = Gsk.CairoRenderer.new()
            renderer.realize_for_display(display)
            texture = renderer.render_texture(
                snapshot.to_node(), Graphene.Rect().init(0, 0, 600, 400)
            )
            renderer.unrealize()
            image = Image.open(io.BytesIO(texture.save_to_png_bytes().get_data())).convert("RGBA")
            for name, part in (("content", page), ("sidebar", sidebar)):
                found, bounds = part.compute_bounds(window)
                assert found
                corner = (int(bounds.get_x()) + 10, int(bounds.get_y() + bounds.get_height()) - 10)
                alphas[look.value, name] = image.getpixel(corner)[3]
        finally:
            window.destroy()
            Gtk.StyleContext.remove_provider_for_display(display, sheet)

    assert all(abs(alpha - 204) <= 3 for alpha in alphas.values()), alphas


def _plane_deviation(css: str, *, dark: bool) -> dict[str, int]:
    """Return how far each probe button strays from how a flat button looks there, per channel.

    Every probe is empty and at rest. On a page or in a menu a flat button is its
    plane, read six pixels to its right on each row; on a bar it is the bar's
    flat button. A popover is rendered from its child, which paints nothing
    behind the item.
    """
    import io

    from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk
    from PIL import Image

    Adw.init()
    gallery.force_color_scheme(dark)
    display = Gdk.Display.get_default()
    Gtk.Settings.get_for_display(display).props.gtk_enable_animations = False
    sheet = Gtk.CssProvider()
    sheet.load_from_string(css)
    Gtk.StyleContext.add_provider_for_display(display, sheet, Gtk.STYLE_PROVIDER_PRIORITY_USER)

    def sized(widget: Gtk.Widget) -> Gtk.Widget:
        widget.set_size_request(120, 34)
        return widget

    def held(widget: Gtk.Widget) -> Gtk.Box:
        for side in ("start", "end", "top", "bottom"):
            widget.set_property(f"margin-{side}", 12)
        holder = Gtk.Box()
        holder.append(sized(widget))
        return holder

    def flat_menu_button() -> Gtk.MenuButton:
        return sized(Gtk.MenuButton(css_classes=["flat"], child=Gtk.Box(), popover=Gtk.Popover()))

    menu_item = Gtk.Button(css_classes=["flat"])
    menu = held(menu_item)
    popover = Gtk.Popover(child=menu, autohide=False)
    bar_button = sized(Gtk.Button(css_classes=["flat"]))
    bar_menu_button = flat_menu_button()
    header = Adw.HeaderBar()
    header.pack_start(Gtk.MenuButton(popover=popover))
    header.pack_end(bar_button)
    header.pack_end(bar_menu_button)
    columns = Gtk.ColumnView(
        model=Gtk.NoSelection(model=Gtk.StringList()),
        width_request=400,
        margin_start=12,
        margin_top=12,
    )
    columns.append_column(Gtk.ColumnViewColumn(title="", fixed_width=120))
    page_menu_button = flat_menu_button()
    crumb = Gtk.Button(css_classes=["flat"])
    crumb_menu_button = flat_menu_button()
    trail = Gtk.Box(css_classes=["path-bar"])
    trail.append(held(crumb))
    trail.append(held(crumb_menu_button))
    location_bar = Gtk.Box(css_classes=["toolbar"])
    location_bar.append(trail)
    page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True)
    page.append(columns)
    page.append(held(page_menu_button))
    page.append(location_bar)
    view = Adw.ToolbarView(content=page)
    view.add_top_bar(header)
    window = Adw.Window(content=view, default_width=600, default_height=400)

    def settle(widgets: tuple[Gtk.Widget, ...]) -> None:
        # A style change is drawn on the next frame, so let frames pass.
        context = GLib.MainContext.default()
        deadline = GLib.get_monotonic_time() + 3_000_000
        while not all(widget.get_width() > 0 for widget in widgets):
            assert GLib.get_monotonic_time() < deadline, "the probes were never allocated"
            context.iteration(False)
        quiet = GLib.get_monotonic_time() + 200_000
        while GLib.get_monotonic_time() < quiet:
            context.iteration(False)

    def pixels(surface: Gtk.Widget) -> Image.Image:
        width, height = surface.get_width(), surface.get_height()
        snapshot = Gtk.Snapshot()
        Gtk.WidgetPaintable(widget=surface).snapshot(snapshot, width, height)
        node = snapshot.to_node()
        if node is None:
            return Image.new("RGBA", (width, height))
        renderer = Gsk.CairoRenderer.new()
        renderer.realize_for_display(display)
        try:
            texture = renderer.render_texture(node, Graphene.Rect().init(0, 0, width, height))
        finally:
            renderer.unrealize()
        return Image.open(io.BytesIO(texture.save_to_png_bytes().get_data())).convert("RGBA")

    def origin(widget: Gtk.Widget, surface: Gtk.Widget) -> tuple[int, int, int, int]:
        found, bounds = widget.compute_bounds(surface)
        assert found, widget.get_css_name()
        return (
            round(bounds.get_x()),
            round(bounds.get_y()),
            round(bounds.get_width()),
            round(bounds.get_height()),
        )

    try:
        window.present()
        popover.popup()
        settle((menu_item, columns, page_menu_button, crumb, crumb_menu_button))
        # The session's pointer can rest where the popover opens.
        menu_item.unset_state_flags(Gtk.StateFlags.PRELIGHT)
        settle(())
        column_header = columns.get_first_child()
        assert column_header.get_css_name() == "header"
        probes = {
            "menu_item": (menu_item, menu, None),
            "column_title": (column_header.get_first_child(), window, None),
            "page_menu_button": (page_menu_button.get_first_child(), window, None),
            "bar_menu_button": (bar_menu_button.get_first_child(), window, bar_button),
            "crumb": (crumb, window, None),
            "crumb_menu_button": (crumb_menu_button.get_first_child(), window, None),
        }
        deviation = {}
        for name, (button, surface, reference) in probes.items():
            assert button.get_mapped(), name
            image = pixels(surface)
            left, top, width, height = origin(button, surface)
            area = [(x, y) for x in range(left, left + width) for y in range(top, top + height)]
            if reference is None:
                wanted = [image.getpixel((left + width + 6, y)) for _, y in area]
            else:
                ref_left, ref_top, ref_width, ref_height = origin(reference, surface)
                assert (ref_width, ref_height) == (width, height), name
                wanted = [image.getpixel((x + ref_left - left, y + ref_top - top)) for x, y in area]
            deviation[name] = max(
                abs(channel - target)
                for point, expected in zip(area, wanted, strict=True)
                for channel, target in zip(image.getpixel(point), expected, strict=True)
            )
        return deviation
    finally:
        popover.popdown()
        window.destroy()
        Gtk.StyleContext.remove_provider_for_display(display, sheet)


@pytest.mark.parametrize("variant", list(ThemeVariant))
@pytest.mark.parametrize("look", [Look.TONAL, Look.SOFT, Look.MOULDED, Look.GLAZED])
def test_flat_drawn_buttons_take_no_face(look: Look, variant: ThemeVariant) -> None:
    """A button libadwaita draws flat stays flat where the faced rules reach it.

    A popover's node is the child of the header button that opens it, so the
    header's button rules reach the popover's flat items. A column title, and
    the button inside a flat menu button, carry no `.flat`; on a bar the flat
    menu button is faced as the bar's flat buttons are. A `.path-bar` trail's
    crumbs (big-relm4-components' breadcrumb bar) sit in a `.toolbar`.
    """
    css = generate_gtk4_css(AppearanceProfile.defaults(variant), DepthPreferences(look=look))

    deviation = _plane_deviation(css, dark=variant is ThemeVariant.DARK)

    assert all(value <= 2 for value in deviation.values()), deviation
