"""Where a window's sidebar and content sit: the plane and the cards each layout paints.

The integrated layout is the toolkits' own: header and sidebar each a region of
their own, joined to the content. The other two take the sidebar and the
content apart, and every toolkit adapter draws them from these values so a GTK
window and a Qt window wear the same plane and the same cards.
"""

from dataclasses import dataclass

from bigstyle.color_math import (
    bar_layer,
    css_rgba,
    gtk_alpha,
    is_dark,
    legible_text,
    mix,
    perceptual_lightness,
    shift_lightness,
)
from bigstyle.corners import window_radius
from bigstyle.depth import DepthPreferences, Layout, window_surface
from bigstyle.model import AppearanceProfile, ColorRole

# Between the window's edge and a card, and between two cards, in pixels.
GAP = 6
# How far the plane sits under the lighter card, in L*: enough to read as the
# ground the cards stand on, little enough that the header text on it reads.
_PLANE_STEP = 7.0
# The floating sidebar's cast in the layers layout, in percent of black: a
# dark plane needs more of it to show at all.
_CAST_LIGHT = 18
_CAST_DARK = 35


@dataclass(frozen=True, slots=True)
class PanelTokens:
    """The colors and measures of a layout that takes sidebar and content apart."""

    layout: Layout
    #: What lies around the cards: the header bars, the gaps, the other bars.
    plane: str
    #: The sidebar card.
    sidebar: str
    #: The content card when floating; in layers the content is the plane.
    view: str
    gap: int
    #: A card's outer corners, concentric with the window's.
    radius: int
    #: The corners where two cards face each other.
    inner_radius: int
    #: The sidebar's cast in percent; 0 where nothing floats.
    cast: int


def panel_tokens(profile: AppearanceProfile, depth: DepthPreferences) -> PanelTokens | None:
    """Return what the layout paints, or None for the integrated one."""
    if depth.layout is Layout.INTEGRATED:
        return None
    dark = is_dark(profile.color(ColorRole.WINDOW_BG))
    view = profile.color(ColorRole.VIEW_BG)
    sidebar = profile.color(ColorRole.SIDEBAR_BG)
    header = profile.color(ColorRole.HEADERBAR_BG)
    radius = max(window_radius(profile.corner_radius) - GAP, 4)
    inner = max(radius // 2, 3)
    if depth.layout is Layout.LAYERS:
        return PanelTokens(
            layout=depth.layout,
            plane=view,
            sidebar=sidebar,
            view=view,
            gap=GAP,
            radius=radius,
            inner_radius=radius,
            cast=_CAST_DARK if dark else _CAST_LIGHT,
        )
    # A light sidebar card sits between the page and the sidebar's own tone, so
    # it reads as a card and not as a hole in the plane.
    card = sidebar if dark else mix(sidebar, view, 50)
    floor = min(perceptual_lightness(view), perceptual_lightness(card))
    # A palette near black leaves the plane no room below: the cards rise instead.
    if floor < _PLANE_STEP:
        card = shift_lightness(card, _PLANE_STEP - floor)
        view = shift_lightness(view, _PLANE_STEP - floor)
        floor = _PLANE_STEP
    # The header's hue, so the plane stays of the palette's family.
    plane = shift_lightness(header, floor - _PLANE_STEP - perceptual_lightness(header))
    return PanelTokens(
        layout=depth.layout,
        plane=plane,
        sidebar=card,
        view=view,
        gap=GAP,
        radius=radius,
        inner_radius=inner,
        cast=0,
    )


def plane_ink(profile: AppearanceProfile, panels: PanelTokens) -> str:
    """Return the header bars' text, walked until it reads on the plane they lie on."""
    return legible_text(profile.color(ColorRole.HEADERBAR_FG), panels.plane)


@dataclass(frozen=True, slots=True)
class _Paint:
    """A layout's tokens as CSS values, at each surface's own opacity."""

    panels: PanelTokens
    plane: str
    #: The text on the plane.
    ink: str
    sidebar: str
    view: str
    #: The floating sidebar's inner highlight: bright in light palettes, faint in dark.
    ring: str
    #: The floating sidebar's cast and its ring.
    cast: str


# Under a card in the floating layout: present, never a line.
_SOFT = "0 1px 3px rgba(0, 0, 0, 0.12)"
_CLEAR = "background: none; box-shadow: none; border: none;"


def panels_css(profile: AppearanceProfile, depth: DepthPreferences, *, gtk4: bool) -> str:
    """Return the rules that take the sidebar and the content apart, empty when integrated.

    GTK 4: every libadwaita split view, which paints the plane over the
    window's own, and BigFiles, whose sidebar is a band of its own. GTK 3 has
    no common split view, so Nemo's nodes are named, and the default title bar
    lies low on the plane.
    """
    panels = panel_tokens(profile, depth)
    if panels is None:
        return ""
    opacity = profile.surface_opacity
    floating = panels.layout is Layout.FLOATING
    dark = is_dark(profile.color(ColorRole.WINDOW_BG))
    ring = f"inset 0 0 0 1px {css_rgba('#ffffff', 7 if dark else 70)}"
    paint = _Paint(
        panels=panels,
        # The bars lie on the plane: the frame's when floating, the content's in layers.
        plane=gtk_alpha(panels.plane, opacity.headerbar if floating else opacity.window),
        ink=plane_ink(profile, panels),
        sidebar=gtk_alpha(panels.sidebar, opacity.sidebar),
        view=gtk_alpha(panels.view, opacity.window),
        ring=ring,
        cast=f"2px 3px 12px {css_rgba('#000000', panels.cast)}, {ring}",
    )
    if not gtk4:
        return _gtk3_panels(paint)
    # A split view lies on the window's translucent plane, so it paints only
    # what that plane lacks; BigFiles' window paints the plane itself.
    over_window = bar_layer(
        panels.plane,
        opacity.headerbar if floating else opacity.window,
        window_surface(profile, depth),
        opacity.window,
    )
    return _gtk4_panels(paint, over_window)


# The split views whose panes the layouts part. The window prefix outranks the
# sidebar plane the window keeps (`window_plane_css`) and the elevated sweep.
_SPLIT_VIEWS = tuple(
    f"window.background:not(.popup) {view}"
    for view in ("navigation-split-view", "overlay-split-view")
)


def _in_split(node: str) -> str:
    return ",\n".join(f"{view} {node}" for view in _SPLIT_VIEWS)


def _gtk4_panels(paint: _Paint, split_plane: str) -> str:
    panels = paint.panels
    plane, sidebar, view = paint.plane, paint.sidebar, paint.view
    gap, half = panels.gap, panels.gap // 2
    outer, inner = panels.radius, panels.inner_radius
    split = ",\n".join(_SPLIT_VIEWS)
    files = "window.bigfiles-window.background:not(.popup)"
    head = f"""
/* {panels.layout.value} layout: the header bars lie on the plane. */
:root {{
  --headerbar-bg-color: {panels.plane};
  --headerbar-backdrop-color: {panels.plane};
  --headerbar-fg-color: {paint.ink};
  --headerbar-shade-color: transparent;
  --bigstyle-sweep-lit: transparent;
  --bigstyle-sweep-shade: transparent;
}}

{split} {{
  background-color: {split_plane};
  background-image: none;
}}

{files} {{
  background-color: {plane};
  background-image: none;
}}

{_in_split(".content-pane")},
{_in_split(".content-pane:backdrop")},
window.background:not(.popup) overlay-split-view > border,
{files} .bigfiles-footer {{
  {_CLEAR}
}}
"""
    if panels.layout is Layout.FLOATING:
        # The body of a pane's toolbar view: a navigation split view holds the
        # toolbar view in a page, an overlay split view holds it directly.
        def body(pane: str, inside: str = "") -> str:
            bars = ":not(.top-bar):not(.bottom-bar)"
            return ",\n".join(
                _in_split(f".{pane}-pane > {page}toolbarview > {bars}{inside}")
                for page in ("", "navigation-view-page > ")
            )

        return (
            head
            + f"""
{_in_split(".sidebar-pane")},
{_in_split(".sidebar-pane:backdrop")} {{
  {_CLEAR}
}}

/* The sidebar and the content are cards below their header bars. */
{body("sidebar")},
{files} .bigfiles-places-band,
{files} .bigfiles-places-band:backdrop {{
  margin: 0 {half}px {gap}px {gap}px;
  border-radius: {outer}px {inner}px {inner}px {outer}px;
  background-color: {sidebar};
  box-shadow: {_SOFT};
}}

{body("content")},
{files} .bigfiles-content-plane {{
  margin: 0 {gap}px {gap}px {half}px;
  border-radius: {inner}px {outer}px {outer}px {inner}px;
  background-color: {view};
  box-shadow: {_SOFT};
}}

/* Inside a card nothing paints its own square of the card's color. */
{body("sidebar", " .navigation-sidebar")},
{body("sidebar", " scrolledwindow")},
{body("content", " .view")},
{files} .bigfiles-content-plane .view {{
  background: none;
}}
"""
        )
    return (
        head
        + f"""
/* The content is the plane; the sidebar floats over it, its header with it. */
{_in_split(".sidebar-pane")},
{files} .bigfiles-places-band {{
  margin: {gap}px 0 {gap}px {gap}px;
  border-radius: {outer}px;
  background-color: {sidebar};
  background-image: none;
  box-shadow: {paint.cast};
  border: none;
}}

{_in_split(".sidebar-pane:backdrop")},
{files} .bigfiles-places-band:backdrop {{
  background-color: {sidebar};
  box-shadow: {paint.ring};
}}

{_in_split(".sidebar-pane headerbar")},
{_in_split(".sidebar-pane .top-bar")},
{_in_split(".sidebar-pane toolbarview")},
{_in_split(".sidebar-pane .navigation-sidebar")},
{_in_split(".sidebar-pane scrolledwindow")},
{files} .bigfiles-content-plane {{
  {_CLEAR}
}}
"""
    )


def _gtk3_panels(paint: _Paint) -> str:
    panels = paint.panels
    plane, sidebar, view = paint.plane, paint.sidebar, paint.view
    gap = panels.gap
    outer, inner = panels.radius, panels.inner_radius
    # GTK 3 reads only @define-color in its own syntax; a more specific window
    # prefix than BigStyle's region rules, which paint the same nodes.
    nemo = "window.background.nemo-window"
    bars = ",\n".join(
        f"{nemo} {node}"
        for node in (
            "headerbar",
            ".titlebar",
            "menubar",
            ".menubar",
            "toolbar:not(.inline-toolbar):not(.osd)",
            ".toolbar:not(.inline-toolbar):not(.osd)",
            ".primary-toolbar",
            "statusbar",
            "statusbar > frame",
            "statusbar > frame > box",
            ".nemo-window-pane",
            "paned",
            "notebook",
            "paned > box",
        )
    )
    sidebar_card = f"{nemo} paned > box:first-child"
    within = f"""{sidebar_card} scrolledwindow.nemo-places-sidebar,
{sidebar_card} scrolledwindow.nemo-places-sidebar > viewport,
{sidebar_card} treeview.view.places-treeview:not(:selected)"""
    css = f"""
/* {panels.layout.value} layout: one plane for the window and every bar, painted
   once on the window so a translucent plane is not laid over itself. The title
   bar lies outside the window's own background and paints its own. */
{nemo} {{
  background-color: {plane};
  background-image: none;
  color: {paint.ink};
}}

{bars},
{nemo} notebook > stack .view {{
  background-color: transparent;
  background-image: none;
  box-shadow: none;
  border-color: transparent;
}}

/* The default title bar lies low, on the plane. */
window.background.csd > .titlebar.default-decoration,
window.background.csd > headerbar.default-decoration {{
  min-height: 0;
  padding: 3px 6px;
  background-color: {plane};
  background-image: none;
  box-shadow: none;
  border: none;
}}

window.background.csd > .titlebar.default-decoration button.titlebutton {{
  min-height: 18px;
  min-width: 18px;
  padding: 2px;
  margin: 0 1px;
}}

{nemo} separator.horizontal {{
  background: none;
  min-height: 0;
}}

{nemo} paned > separator,
{nemo} paned > separator.wide {{
  background: none;
  border: none;
  min-width: 0;
  margin: 0;
  padding: 0;
  box-shadow: none;
}}

/* The view column starts at the separator: the gap is the separator's. */
{nemo} paned > box:last-child > *,
{nemo} paned > box:last-child > * > * {{
  margin-left: 0;
  padding-left: 0;
}}

{nemo} notebook,
{nemo} notebook > stack > *,
{nemo} notebook > stack scrolledwindow,
{nemo} .nemo-window-pane {{
  box-shadow: none;
  border: none;
}}

{within} {{
  background-color: transparent;
  background-image: none;
  border: none;
  box-shadow: none;
}}
"""
    # The view's own paned, for a second pane, is no sidebar.
    nested = f"""
{nemo} paned paned > box:first-child {{
  margin: 0;
  border-radius: 0;
  background: none;
  box-shadow: none;
}}
"""
    if panels.layout is Layout.FLOATING:
        return (
            css
            + f"""
{sidebar_card} {{
  margin: 0 0 {gap}px {gap}px;
  border-radius: {outer}px {inner}px {inner}px {outer}px;
  background-color: {sidebar};
  box-shadow: {_SOFT};
}}

{nemo} notebook > stack {{
  margin: 0 {gap}px 0 1px;
  border-radius: {inner}px {outer}px {outer}px {inner}px;
  background-color: {view};
  box-shadow: {_SOFT};
}}
"""
            + nested
        )
    return (
        css
        + f"""
{sidebar_card} {{
  margin: {gap}px 0 {gap}px {gap}px;
  border-radius: {outer}px;
  background-color: {sidebar};
  box-shadow: {paint.cast};
}}
"""
        + nested
    )
