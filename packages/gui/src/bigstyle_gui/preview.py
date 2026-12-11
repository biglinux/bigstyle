"""Scoped live preview built from real GTK widgets."""

from collections.abc import Callable
from functools import partial
from string import Template
from typing import Any

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from bigstyle.color_math import gtk_alpha, mix, resolve_semantic_pair
from bigstyle.depth import DepthPreferences, DepthTokens, Look, derive_depth_tokens, tonal_button
from bigstyle.model import AppearanceProfile, ColorRole
from bigstyle.palette import sidebar_current_tint
from bigstyle.relief import resolve_relief, toolbar_focus_color
from gi.repository import Gtk

from bigstyle_gui.profile_state import COLOR_TITLES

_DEFAULT_DEPTH = DepthPreferences.defaults()
PREVIEW_STYLE_PRIORITY = Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 100

_PREVIEW_CSS = Template(
    """
    $scope {
        background: $window_bg;
        color: $window_fg;
        border-radius: $radius;
    }
    $scope .preview-tools {
        background: $chrome_cap_surface;
        background-image: none;
        color: $header_fg;
    }
    $scope .preview-header {
        background: $chrome_cap_surface;
        padding: 10px;
    }
    $scope .preview-menubar {
        background: $chrome_cap_surface;
        background-image: none;
        padding: 3px 10px;
    }
    $scope .preview-toolbar {
        background: $chrome_command_surface;
        background-image: none;
        padding: 5px 10px 8px;
        $tools_shadow
    }
    $scope .preview-window-control {
        background: alpha(currentColor, 0.07);
        border-radius: 999px;
        padding: 9px;
    }
    $scope .preview-sidebar {
        background: $sidebar_bg;
        color: $sidebar_fg;
        padding: 12px;
    }
    $scope .preview-sidebar:dir(ltr) {
        $sidebar_shadow_ltr
    }
    $scope .preview-sidebar:dir(rtl) {
        $sidebar_shadow_rtl
    }
    $scope .preview-navigation { padding: 6px 10px; border-radius: 8px; }
    $scope .preview-navigation.selected {
        background-color: $current_bg;
        background-image: linear-gradient($accent, $accent);
        background-size: 3px 50%;
        background-position: left center;
        background-repeat: no-repeat;
        color: $sidebar_fg;
        font-weight: 700;
        box-shadow: __RAISED__;
    }
    $scope .preview-navigation.selected:dir(rtl) { background-position: right center; }
    $scope .preview-content {
        background: $view_bg;
        color: $view_fg;
        padding: 16px;
    }
    $scope .preview-statusbar {
        background: $status_surface;
        color: $window_fg;
        padding: 5px 10px;
        $status_shadow
    }
    $scope .preview-card {
        background: $card_bg;
        color: $card_fg;
        border-radius: $radius;
        padding: 14px;
        $region_border
        $region_shadow
    }
    $scope .preview-tabs { border-bottom: $separator_width solid $separator; }
    $scope .preview-tab { padding: 5px 10px; border-radius: $radius $radius 0 0; }
    $scope .preview-tab.selected {
        background: $raised_surface;
        border: none;
        border-bottom: none;
    }
    $scope .preview-button {
        background: $button_face;
        color: $button_ink;
        border-radius: $radius;
        border: none;
        $control_shadow
        font-weight: bold;
        padding: 8px 16px;
    }
    $scope .preview-button.suggested-action {
        background: $accent_bg;
        color: $accent_fg;
    }
    $scope .preview-button.destructive-action {
        background: $destructive_bg;
        color: $destructive_fg;
    }
    $scope .preview-button.pressed { $pressed_shadow }
    $default_action
    $scope .preview-button.disabled {
        opacity: 0.45;
        box-shadow: none;
    }
    $scope .preview-field {
        background: $inset_surface;
        border-radius: $radius;
        border: none;
        $inset_shadow
        padding: 7px 10px;
    }
    $scope .preview-dropdown { $control_shadow }
    $scope .preview-spin { $inset_shadow }
    $scope .preview-check,
    $scope .preview-switch,
    $scope .preview-range trough { $inset_shadow }
    $scope .preview-switch slider,
    $scope .preview-range slider { $control_shadow }
    $scope .preview-overlay {
        background: $card_bg;
        color: $card_fg;
        border-radius: $radius;
        padding: 7px 10px;
        $region_shadow
    }
    $scope .preview-selection {
        background: alpha($accent_bg, 0.25);
        border-radius: $radius;
        padding: 5px 8px;
    }
    $selection_marker
    $focus_states
    """
)


def _region_fragments(tokens: DepthTokens) -> dict[str, str]:
    """The preview sheet's region and control rules, flat or raised."""
    if not tokens.enabled:
        return {
            "region_border": "border: none;",
            "region_shadow": "box-shadow: none;",
            "control_shadow": "box-shadow: none;",
            "pressed_shadow": "box-shadow: none;",
            "inset_shadow": "box-shadow: none;",
            "tools_shadow": "box-shadow: none;",
            "sidebar_shadow_ltr": "background-image: none; box-shadow: none;",
            "sidebar_shadow_rtl": "background-image: none; box-shadow: none;",
            "status_shadow": "box-shadow: none;",
        }
    return {
        "region_border": (
            f"border: 1px solid alpha({tokens.separator}, {tokens.separator_alpha / 100:.2f});"
        ),
        "region_shadow": "box-shadow: __RAISED__;",
        "control_shadow": "box-shadow: __RAISED__;",
        "pressed_shadow": "box-shadow: __INSET__;",
        "inset_shadow": "box-shadow: __INSET__;",
        "tools_shadow": "box-shadow: __REGION_BOTTOM__;",
        "sidebar_shadow_ltr": (
            "background-image: none; "
            "margin: 8px 0 8px 6px; "
            "border-radius: 0 10px 10px 0; "
            "box-shadow: __REGION_END__;"
        ),
        "sidebar_shadow_rtl": (
            "background-image: none; "
            "margin: 8px 6px 8px 0; "
            "border-radius: 10px 0 0 10px; "
            "box-shadow: __REGION_START__;"
        ),
        "status_shadow": "box-shadow: __REGION_TOP__;",
    }


def _accent_fragments(
    scope: str, tokens: DepthTokens, selection_foreground: str, selection_background: str
) -> dict[str, str]:
    """The preview sheet's selection, focus and default-action rules, flat or raised."""
    if not tokens.enabled:
        return {
            "selection_marker": "",
            "focus_states": f"{scope} .preview-focus {{ outline: none; }}",
            "default_action": "",
        }
    raised_focus = "box-shadow: __RAISED_FOCUS__; outline: none;"
    return {
        "selection_marker": (
            f"{scope} .preview-selection:dir(ltr) {{ "
            f"color: {selection_foreground}; "
            f"box-shadow: inset 3px 0 {selection_background}; }}\n"
            f"{scope} .preview-selection:dir(rtl) {{ "
            f"color: {selection_foreground}; "
            f"box-shadow: inset -3px 0 {selection_background}; }}"
        ),
        "focus_states": (
            f"{scope} .preview-button.preview-focus {{ {raised_focus} }}\n"
            f"{scope} .preview-field.preview-focus {{ "
            "box-shadow: __INSET_FOCUS__; outline: none; }"
        ),
        "default_action": (
            f"{scope} .preview-button.default-action {{ "
            "background-image: linear-gradient("
            f"alpha({selection_background}, 0.08), "
            f"alpha({selection_background}, 0.08)); "
            f"{raised_focus} }}"
        ),
    }


def profile_css(
    profile: AppearanceProfile,
    scope: str,
    depth: DepthPreferences = _DEFAULT_DEPTH,
) -> str:
    """Render the CSS used only inside one preview scope."""
    tokens = derive_depth_tokens(profile, depth)
    elevated = tokens.enabled
    raised_surface = tokens.raised_surface if elevated else "alpha(currentColor, 0.10)"
    tonal = tonal_button(profile, tokens.base_surface) if depth.look is Look.TONAL else None
    opacity = profile.surface_opacity
    selection_foreground, selection_background = resolve_semantic_pair(
        profile.color(ColorRole.ACCENT_FG), profile.color(ColorRole.ACCENT_BG)
    )
    fragments = _region_fragments(tokens) | _accent_fragments(
        scope, tokens, selection_foreground, selection_background
    )
    # The preview shows the desktop's own material, resolved by the same
    # emitters the stylesheet uses, so the preview cannot drift from the theme
    # it is about to apply.
    resolved = resolve_relief(
        _PREVIEW_CSS.substitute(
            fragments,
            scope=scope,
            window_bg=profile.color(ColorRole.WINDOW_BG),
            window_fg=profile.color(ColorRole.WINDOW_FG),
            radius=f"{profile.corner_radius}px",
            header_bg=gtk_alpha(profile.color(ColorRole.HEADERBAR_BG), opacity.headerbar),
            header_fg=profile.color(ColorRole.HEADERBAR_FG),
            chrome_cap_surface=gtk_alpha(profile.color(ColorRole.HEADERBAR_BG), opacity.headerbar),
            chrome_command_surface=gtk_alpha(
                (
                    tokens.chrome_command_surface
                    if elevated
                    else profile.color(ColorRole.HEADERBAR_BG)
                ),
                opacity.headerbar,
            ),
            sidebar_bg=gtk_alpha(profile.color(ColorRole.SIDEBAR_BG), opacity.sidebar),
            sidebar_fg=profile.color(ColorRole.SIDEBAR_FG),
            accent_bg=profile.color(ColorRole.ACCENT_BG),
            accent_fg=profile.color(ColorRole.ACCENT_FG),
            accent=profile.color(ColorRole.ACCENT),
            current_bg=mix(
                profile.color(ColorRole.ACCENT_BG),
                profile.color(ColorRole.SIDEBAR_BG),
                sidebar_current_tint(profile, depth),
            ),
            control_highlight=tokens.highlight,
            control_near_shadow=tokens.region_shadow,
            destructive_bg=profile.color(ColorRole.DESTRUCTIVE_BG),
            destructive_fg=profile.color(ColorRole.ACCENT_FG),
            view_bg=profile.color(ColorRole.VIEW_BG),
            view_fg=profile.color(ColorRole.VIEW_FG),
            status_surface=tokens.status_surface,
            card_bg=tokens.card_surface,
            card_fg=profile.color(ColorRole.CARD_FG),
            separator=tokens.separator,
            separator_width="1px" if elevated else "0",
            raised_surface=raised_surface,
            button_face=tonal.rest if tonal else raised_surface,
            button_ink=tonal.ink if tonal else "inherit",
            inset_surface=(tokens.inset_surface if elevated else "alpha(currentColor, 0.08)"),
        ),
        tokens,
    )
    # The preview provider is scoped to one widget, so it cannot rely on the
    # desktop stylesheet's named colors: resolve them to literals here rather
    # than publishing @define-color globally from a preview.
    return (
        resolved.replace("@bigstyle_depth_region_edge", tokens.region_edge)
        # The collar's tone before the plain focus name, so the longer one is not
        # left half-substituted.
        .replace("@bigstyle_depth_toolbar_focus", toolbar_focus_color(profile, tokens))
        .replace("@bigstyle_depth_focus", tokens.focus_ring)
    )


# The regions of the preview that stand for one color each, in the order a
# person reads the window: the bar at the top, the pane at the side, the page,
# the panel on it, the button that acts. Five of the thirty roles, and the five
# that account for nearly every pixel; the rest keep the list below the map.
EDITABLE_REGIONS: tuple[tuple[str, ColorRole], ...] = (
    ("preview-header", ColorRole.HEADERBAR_BG),
    ("preview-sidebar", ColorRole.SIDEBAR_BG),
    ("preview-content", ColorRole.VIEW_BG),
    ("preview-card", ColorRole.CARD_BG),
    ("preview-button", ColorRole.ACCENT_BG),
)


class _Region(Gtk.Box):
    """A painted box that takes keyboard focus, keeping its `box` CSS node.

    ``set_focusable(True)`` is not enough on a ``GtkBox`` and the difference is
    invisible until you press Tab: a box's focus vfunc is `focus_child`, which
    descends into its children and never offers the box itself, so a focusable
    box with no focusable children is skipped by the focus chain entirely.

    A `Gtk.Button` would come with the right vfuncs and the wrong node: the sheet
    this program writes is installed at ``GTK_STYLE_PROVIDER_PRIORITY_USER``,
    above anything an application can load, so a `button` here would wear the
    desktop's own face and collar and the map would stop being a map. One
    override is cheaper than losing that.

    It is a button to assistive technology, named by the color it edits: a
    box's own role takes no name, and a screen reader would find an empty panel.
    """

    def __init__(self, **properties: Any) -> None:
        super().__init__(accessible_role=Gtk.AccessibleRole.BUTTON, **properties)

    # GTK calls the vfunc with the enum; the stub also admits the names a
    # caller may pass to Gtk.Widget.child_focus.
    def do_focus(self, direction: Gtk.DirectionType) -> bool:  # type: ignore[override]
        # Self first, then whatever is nested inside: the page holds the panel
        # and the button drawn on it. `get_focus_child` is set while focus is
        # already somewhere inside, where grabbing again would bounce between
        # the parent and its first child forever.
        if self.get_focus_child() is None and self.get_focusable() and not self.is_focus():
            return self.grab_focus()
        return Gtk.Box.do_focus(self, direction)


def _region_clicked(
    gesture: Gtk.GestureClick, _presses: int, _x: float, _y: float, role: ColorRole
) -> None:
    # Claimed, or the panel drawn on the page counts as a click on both and
    # two color choosers open one behind the other. The innermost region is
    # the one being pointed at.
    gesture.set_state(Gtk.EventSequenceState.CLAIMED)
    # `focus-on-click` is a button property and does nothing on a box, so the
    # clicked region takes focus here; otherwise Tab resumes from where it was
    # before the click.
    region = gesture.get_widget()
    if region is not None:
        region.grab_focus()
        _activate_region(region, role)


def _region_shortcut(region: Gtk.Widget, _args: object, *, role: ColorRole) -> bool:
    return _activate_region(region, role)


def _activate_region(region: Gtk.Widget, role: ColorRole) -> bool:
    preview = region.get_ancestor(ThemePreview)
    if isinstance(preview, ThemePreview) and preview.on_region is not None:
        preview.on_region(role)
    return True


class ThemePreview(Gtk.Box):
    """Compact preview of one theme, optionally a map you can click to edit it."""

    def __init__(
        self,
        profile: AppearanceProfile,
        depth: DepthPreferences = _DEFAULT_DEPTH,
        *,
        on_region: Callable[[ColorRole], None] | None = None,
        size: tuple[int, int] = (176, 116),
        large: bool = False,
        shared_style: bool = False,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self._scope = f"bigstyle-theme-{id(self)}"
        # A gallery loads every card's sheet into one provider of its own:
        # one style recalculation instead of one per card.
        self._provider = None if shared_style else Gtk.CssProvider()
        self.on_region = on_region
        self._large = large or on_region is not None
        self.add_css_class(self._scope)
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self.set_size_request(*size)
        # A size request is a minimum, never a cap, and the regions inside this
        # box ask to expand so they fill whatever height it is given. Vertical
        # expansion propagates from a child up through every ancestor, so without
        # this flag a thumbnail, its shelf, its clamp and the page would grow
        # with a taller window. The preview takes the height it asked for.
        self.set_vexpand(False)
        if on_region is None:
            self.update_state([Gtk.AccessibleState.HIDDEN], [True])
        self._build_compact_widgets()
        if self._provider is not None:
            self.connect("realize", self._attach_style)
            self.connect("unrealize", self._detach_style)
        self.update_profile(profile, depth)

    def _attach_style(self, _widget: Gtk.Widget) -> None:
        assert self._provider is not None
        Gtk.StyleContext.add_provider_for_display(
            self.get_display(), self._provider, PREVIEW_STYLE_PRIORITY
        )

    def _detach_style(self, _widget: Gtk.Widget) -> None:
        assert self._provider is not None
        Gtk.StyleContext.remove_provider_for_display(self.get_display(), self._provider)

    def _region(self, widget: Gtk.Widget, css_class: str, label: str) -> Gtk.Widget:
        """Give one painted box the semantics of a button, without a button node.

        A box, and that is the whole reason it works. The desktop sheet this
        program writes is installed at ``GTK_STYLE_PROVIDER_PRIORITY_USER``,
        which outranks anything an application can load, so a real ``button``
        here would take the desktop's own face, bands and focus collar and no
        reset of ours could win the cascade. The preview has been built from
        boxes since it existed for exactly that reason; what it lacked was the
        keyboard and the screen reader, and those are eight lines.
        """
        widget.add_css_class(css_class)
        if self.on_region is None:
            return widget
        role = dict(EDITABLE_REGIONS)[css_class]
        widget.add_css_class("preview-region")
        widget.set_focusable(True)
        widget.set_tooltip_text(label)
        widget.update_property([Gtk.AccessibleProperty.LABEL], [label])
        # The handlers find the preview from the region they run on: one that
        # held the preview would keep it, and the dialog around it, alive.
        click = Gtk.GestureClick()
        click.connect("released", _region_clicked, role)
        widget.add_controller(click)
        shortcuts = Gtk.ShortcutController()
        shortcuts.add_shortcut(
            Gtk.Shortcut(
                trigger=Gtk.ShortcutTrigger.parse_string("Return|KP_Enter|space"),
                action=Gtk.CallbackAction.new(partial(_region_shortcut, role=role)),
            )
        )
        widget.add_controller(shortcuts)
        return widget

    def _build_compact_widgets(self) -> None:
        if not self._large:
            self._build_thumbnail()
            return
        box = _Region if self.on_region is not None else Gtk.Box
        header = box(spacing=3)
        header.set_size_request(-1, 46)
        title = Gtk.Box()
        title.set_hexpand(True)
        header.append(title)
        for _index in range(2):
            dot = Gtk.Box()
            dot.add_css_class("preview-window-control")
            header.append(dot)
        self.append(self._region(header, "preview-header", COLOR_TITLES[ColorRole.HEADERBAR_BG]))

        body = Gtk.Box()
        body.set_vexpand(True)
        sidebar = box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        sidebar.set_size_request(140, -1)
        for _index in range(3):
            row = Gtk.Box()
            row.add_css_class("preview-navigation")
            sidebar.append(row)
        body.append(self._region(sidebar, "preview-sidebar", COLOR_TITLES[ColorRole.SIDEBAR_BG]))
        content = box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        content.set_hexpand(True)
        card = box()
        card.set_vexpand(True)
        content.append(self._region(card, "preview-card", COLOR_TITLES[ColorRole.CARD_BG]))
        action = box()
        action.add_css_class("suggested-action")
        action.set_halign(Gtk.Align.END)
        action.set_size_request(96, 30)
        content.append(self._region(action, "preview-button", COLOR_TITLES[ColorRole.ACCENT_BG]))
        body.append(self._region(content, "preview-content", COLOR_TITLES[ColorRole.VIEW_BG]))
        self.append(body)

    def _build_thumbnail(self) -> None:
        """A small window: a titled header, a sidebar with its current row, text,
        a card holding a switch, and a plain and an accent button."""

        def line(width: int, *classes: str) -> Gtk.Box:
            bar = Gtk.Box(halign=Gtk.Align.START, css_classes=["thumb-line", *classes])
            bar.set_size_request(width, -1)
            return bar

        header = Gtk.Box(spacing=4, css_classes=["preview-header"])
        header.append(Gtk.Box(hexpand=True))
        title = line(54, "thumb-title")
        title.set_halign(Gtk.Align.CENTER)
        title.set_valign(Gtk.Align.CENTER)
        header.append(title)
        header.append(Gtk.Box(hexpand=True))
        for _index in range(2):
            header.append(Gtk.Box(valign=Gtk.Align.CENTER, css_classes=["preview-window-control"]))
        self.append(header)

        body = Gtk.Box(vexpand=True)
        sidebar = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["preview-sidebar"]
        )
        sidebar.set_size_request(56, -1)
        for index, width in enumerate((30, 24, 32, 22)):
            row = Gtk.Box(css_classes=["preview-navigation"])
            if index == 0:
                row.add_css_class("selected")
            row.append(line(width, "thumb-row"))
            sidebar.append(row)
        body.append(sidebar)

        content = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=5,
            hexpand=True,
            css_classes=["preview-content"],
        )
        content.append(line(48, "thumb-heading"))
        content.append(line(80))
        content.append(line(60))
        card = Gtk.Box(spacing=6, css_classes=["preview-card"])
        text = line(40)
        text.set_hexpand(True)
        text.set_valign(Gtk.Align.CENTER)
        card.append(text)
        switch = Gtk.Box(valign=Gtk.Align.CENTER, css_classes=["thumb-switch"])
        switch.append(Gtk.Box(halign=Gtk.Align.END, hexpand=True, css_classes=["thumb-knob"]))
        # The knob's appetite stops here, or the switch takes the card's width.
        switch.set_hexpand(False)
        card.append(switch)
        card.set_margin_top(4)
        content.append(card)
        content.append(Gtk.Box(vexpand=True))
        actions = Gtk.Box(spacing=5, halign=Gtk.Align.END)
        for classes in (("preview-button",), ("preview-button", "suggested-action")):
            button = Gtk.Box(css_classes=list(classes))
            button.set_size_request(34, 12)
            actions.append(button)
        content.append(actions)
        body.append(content)
        self.append(body)

    def update_profile(
        self,
        profile: AppearanceProfile,
        depth: DepthPreferences = _DEFAULT_DEPTH,
    ) -> None:
        """Update only this preview's scoped colors."""
        if self._provider is not None:
            self._provider.load_from_string(self.stylesheet(profile, depth))

    def stylesheet(self, profile: AppearanceProfile, depth: DepthPreferences) -> str:
        """Return the sheet that paints this preview, scoped to it."""
        compact = profile_css(profile, f".{self._scope}", depth)
        if not self._large:
            # The thumbnail's own paddings. At map size the sheet's own are
            # already right, and these would flatten every region to its border.
            scope = f".{self._scope}"
            compact += f"""
            {scope} .preview-header {{ padding: 6px 8px; }}
            {scope} .preview-window-control {{ padding: 4px; }}
            {scope} .preview-sidebar {{ padding: 8px 6px; }}
            {scope} .preview-navigation {{ padding: 4px 5px; border-radius: 5px; }}
            {scope} .preview-content {{ padding: 9px 10px; }}
            {scope} .preview-card {{ padding: 7px 8px; }}
            {scope} .preview-button {{ padding: 0; }}
            {scope} .thumb-line {{
                min-height: 4px;
                border-radius: 9999px;
                background-color: alpha(currentColor, 0.28);
            }}
            {scope} .thumb-title {{ background-color: alpha(currentColor, 0.45); }}
            {scope} .thumb-heading {{
                min-height: 6px;
                background-color: alpha(currentColor, 0.85);
            }}
            {scope} .preview-navigation.selected .thumb-row {{ background-color: currentColor; }}
            {scope} .thumb-switch {{
                min-width: 20px;
                padding: 2px;
                border-radius: 9999px;
                background-color: {profile.color(ColorRole.ACCENT_BG)};
            }}
            {scope} .thumb-knob {{
                min-width: 8px;
                min-height: 8px;
                border-radius: 9999px;
                background-color: {profile.color(ColorRole.ACCENT_FG)};
            }}
        """
        elif self.on_region is not None:
            # Drawn here rather than borrowed from the desktop sheet, and inset
            # rather than outside: the map clips its children, so a ring at a
            # positive offset would be cut off on every region that touches an
            # edge, which is all five of them.
            # Only the region with the focus is ringed, not the regions it sits
            # in. The button is filled with the accent, so its ring takes the
            # color of the text on it: a shadow, since the desktop's sheet
            # colors every focus outline and outranks this one.
            accent = profile.color(ColorRole.ACCENT_BG)
            compact += f"""
            .{self._scope} .preview-region:hover {{
                outline: 2px solid alpha({accent}, 0.55);
                outline-offset: -2px;
            }}
            .{self._scope} .preview-region:focus:focus-visible {{
                outline: 3px solid {accent};
                outline-offset: -3px;
            }}
            .{self._scope} .preview-button.preview-region:focus:focus-visible {{
                outline: none;
                box-shadow: inset 0 0 0 3px {profile.color(ColorRole.ACCENT_FG)};
            }}
            """
        return compact
