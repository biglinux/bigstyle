import itertools
import math
import re
from collections.abc import Callable

import pytest
from bigstyle.color_math import (
    bar_layer,
    cie_lab,
    contrast_ratio,
    hex_to_rgb,
    perceptual_lightness,
    rgb_to_kde,
)
from bigstyle.corners import window_radius
from bigstyle.depth import ButtonShape, ButtonSize, DepthPreferences, Look, derive_depth_tokens
from bigstyle.gtk import ensure_import, generate_gtk3_css
from bigstyle.kde import generate_kde_scheme
from bigstyle.model import AppearanceProfile, ColorRole, SurfaceOpacity, ThemeVariant
from bigstyle.presets import COLOR_PRESETS, LIGHT_COLOR_PRESETS, counterpart, with_accent
from bigstyle.qt_theme import qt_theme_changes
from bigstyle.typography import type_scale_css
from gtk4_named import generate_gtk4_css

FLAT = DepthPreferences(look=Look.FLAT)

_GTK4_CONTENT_BUTTON_SELECTORS = tuple(
    f"button.{style_class}:not(.toggle):not(.flat):not(.titlebutton):not(.circular)"
    ":not(.minimize):not(.maximize):not(.close)"
    for style_class in ("text-button", "image-button")
)
_GTK4_CONTENT_BUTTON_GROUP = ",\n".join(_GTK4_CONTENT_BUTTON_SELECTORS)


def test_opaque_defaults_keep_symbolic_colors() -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)

    gtk4 = generate_gtk4_css(profile)

    assert "@define-color headerbar_bg_color #e4e8f0;" in gtk4
    assert "@define-color sidebar_bg_color #e7ebf2;" in gtk4
    assert "@define-color sidebar_backdrop_color #e7ebf2;" in gtk4


def test_gtk4_publishes_libadwaita_hard_coded_surfaces() -> None:
    """The names libadwaita fills from a literal rather than from a palette.

    Read out of the installed `libadwaita-1.so.0`: `--active-toggle-bg-color`
    is `#ffffff` and `--overview-bg-color` is `#f3f3f5`, with no
    `@define-color` behind either, so no palette this project publishes could
    ever reach them: an AdwToggleGroup's active pill and an AdwTabOverview
    stayed stock on every profile. `--thumbnail-*` and
    `--scrollbar-outline-color` do map off a named color, and this project had
    no role for the name.

    GTK 3 must not see any of it: its parser predates custom properties and
    aborts the whole file on the first one, taking every rule after it along.
    """
    profile = AppearanceProfile.defaults(ThemeVariant.DARK)

    gtk4 = generate_gtk4_css(profile)
    gtk3 = generate_gtk3_css(profile)

    view = profile.color(ColorRole.VIEW_BG)
    assert f"--thumbnail-bg-color: {view};" in gtk4
    assert f"--scrollbar-outline-color: {view};" in gtk4
    assert f"--overview-bg-color: {profile.color(ColorRole.WINDOW_BG)};" in gtk4
    assert f"--active-toggle-fg-color: {profile.color(ColorRole.BUTTON_FG)};" in gtk4
    assert "--secondary-sidebar-backdrop-color:" in gtk4
    assert ":root" not in gtk3
    assert "--thumbnail-bg-color" not in gtk3


@pytest.mark.parametrize("variant", [ThemeVariant.LIGHT, ThemeVariant.DARK])
def test_active_toggle_stands_out_on_surfaces(variant: ThemeVariant) -> None:
    """A toggle group's track is a 10% tint of the text over the surface holding it.

    libadwaita lays a white pill on it in light and a 20% white one in dark: both
    differ from every surface. The dark button face is the card and dialog color
    itself, so a pill painted with it vanished into a dialog.
    """
    profile = AppearanceProfile.defaults(variant)

    gtk4 = generate_gtk4_css(profile)

    face = profile.color(ColorRole.BUTTON_BG)
    if variant is ThemeVariant.DARK:
        expected = f"alpha({profile.color(ColorRole.BUTTON_FG)}, 0.20)"
    else:
        expected = face
    assert f"--active-toggle-bg-color: {expected};" in gtk4


@pytest.mark.parametrize("generator", [generate_gtk3_css, generate_gtk4_css])
def test_active_toolbar_buttons_press_neutrally(
    generator: Callable[..., str],
) -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)
    depth = DepthPreferences(look=Look.SOFT)

    css = generator(profile, depth)

    assert "bigstyle_depth_toolbar_active_" not in css
    assert ":checked" in css
    assert "inset 0 -1px 0 rgba(255, 255, 255," in css
    assert "inset 0 1px 0 rgba(0, 0, 0," in css


def test_gtk3_classic_chrome_uses_headerbar_colors() -> None:
    """A file manager's top bar is chrome, rendered whole from the header color.

    adw-gtk3 paints Thunar's entire bar from `@headerbar_bg_color`, the same
    grey as the sidebar and distinct from the white page, and the window-control
    capsule (min/max/close) is a separate node the toolkit also leaves on that
    color. The bar has to carry the chrome color or the capsule floats a shade
    off the rest of the bar, which is the wrong-tone region reported with the
    generated palettes.
    """
    gtk3 = generate_gtk3_css(AppearanceProfile.defaults(ThemeVariant.LIGHT), FLAT)
    gtk4 = generate_gtk4_css(AppearanceProfile.defaults(ThemeVariant.LIGHT), FLAT)

    assert "toolbar:not(.inline-toolbar):not(.osd)" in gtk3
    assert "background-color: @headerbar_bg_color;" in gtk3
    assert "background-color: @headerbar_backdrop_color;" in gtk3
    assert "toolbar:not(.inline-toolbar):not(.osd)" not in gtk4


def test_gtk3_skips_shared_libreoffice_palette() -> None:
    gtk3 = generate_gtk3_css(AppearanceProfile.defaults(ThemeVariant.LIGHT))

    assert "soffice" not in gtk3.casefold()


def test_gtk3_nemo_places_use_sidebar_colors() -> None:
    gtk3 = generate_gtk3_css(AppearanceProfile.defaults(ThemeVariant.LIGHT), FLAT)
    gtk4 = generate_gtk4_css(AppearanceProfile.defaults(ThemeVariant.LIGHT), FLAT)

    assert "scrolledwindow.nemo-places-sidebar" in gtk3
    assert "treeview.view.places-treeview" in gtk3
    assert "background-color: @sidebar_bg_color;" in gtk3
    assert "background-color: @sidebar_backdrop_color;" in gtk3
    # A flat fill, never a gradient: GTK 3 renders a tree view one row at a
    # time, so a gradient repaints inside every row and bands the pane. Nor
    # transparency: nothing behind this node paints, so it renders black.
    assert "background-image: image(@sidebar_bg_color);" in gtk3
    assert "linear-gradient" not in gtk3[gtk3.index("treeview.view.places-treeview") :][:200]
    assert "scrolledwindow.nemo-places-sidebar" not in gtk4


def test_gtk3_thunar_shortcuts_use_sidebar_colors() -> None:
    gtk3 = generate_gtk3_css(AppearanceProfile.defaults(ThemeVariant.LIGHT), FLAT)
    gtk4 = generate_gtk4_css(AppearanceProfile.defaults(ThemeVariant.LIGHT), FLAT)

    assert ".shortcuts-pane" in gtk3
    assert ".shortcuts-pane treeview.view" in gtk3
    assert "background-color: @sidebar_bg_color;" in gtk3
    assert "background-color: @sidebar_backdrop_color;" in gtk3
    # See the Nemo case above: flat fill, never a gradient.
    assert "background-image: image(@sidebar_backdrop_color);" in gtk3
    assert ".shortcuts-pane" not in gtk4


def test_gtk3_file_manager_sidebars_keep_the_elevated_plane_out_of_focus() -> None:
    """Elevated lifts the sidebar plane; a window losing focus must not drop it back."""
    gtk3 = generate_gtk3_css(
        AppearanceProfile.defaults(ThemeVariant.LIGHT), DepthPreferences(look=Look.SOFT)
    )
    sidebars = gtk3[gtk3.index("scrolledwindow.nemo-places-sidebar") :]
    sidebars = sidebars[: sidebars.index(".shortcuts-pane treeview.view:backdrop") + 200]

    assert "@sidebar_backdrop_color" not in sidebars
    assert "@sidebar_bg_color" not in sidebars


def test_gtk3_paints_no_file_manager_divider() -> None:
    """The sidebar/content divider is the toolkit's, not a painted line of ours.

    A derived separator was a third tone between two planes that already differ,
    and on a custom dark palette it read as a stray colored strip beside the
    status bar. The tone step separates the regions; nothing of ours paints the
    join.
    """
    for variant in ThemeVariant:
        gtk3 = generate_gtk3_css(AppearanceProfile.defaults(variant))
        assert "file_manager_separator_color" not in gtk3
        assert "paned.horizontal > separator" not in gtk3
        assert "scrolledwindow.standard-view.frame" not in gtk3


@pytest.mark.parametrize("generator", [generate_gtk3_css, generate_gtk4_css])
def test_depth_overlay_rules_stay_bounded(
    generator: Callable[..., str],
) -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.DARK)
    depth = DepthPreferences(look=Look.SOFT)

    # The type scale sizes text on purpose; the depth layer never does.
    css = generator(profile, depth).replace(type_scale_css(), "")

    assert "@define-color bigstyle_depth_tools_surface" in css
    assert "@define-color bigstyle_depth_control_outline" in css
    assert "box-shadow:" in css
    assert "\nbutton {" not in css
    assert "\nentry {" not in css
    for layout_property in ("padding:", "min-width:", "min-height:", "font-size:"):
        assert layout_property not in css
    margins = re.findall(r"^\s*margin:\s*([^;]+);", css, flags=re.MULTILINE)
    assert set(margins) <= {
        "3px 2px 4px",
        "8px",
        "8px 0 8px 6px",
        "8px 6px 8px 0",
    }


@pytest.mark.parametrize("generator", [generate_gtk3_css, generate_gtk4_css])
def test_elevated_enables_region_and_control_depth(
    generator: Callable[..., str],
) -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.DARK)
    css = generator(
        profile,
        DepthPreferences(look=Look.SOFT),
    )

    assert "bigstyle_depth_region_shadow" in css
    assert "bigstyle_depth_control_shadow" in css
    assert "bigstyle_depth_ambient_shadow" in css


@pytest.mark.parametrize("generator", [generate_gtk3_css, generate_gtk4_css])
def test_elevated_depth_layers_neumorphic_shadows(
    generator: Callable[..., str],
) -> None:
    elevated = generator(
        AppearanceProfile.defaults(ThemeVariant.LIGHT),
        DepthPreferences(look=Look.SOFT),
    )
    adwaita = generator(
        AppearanceProfile.defaults(ThemeVariant.LIGHT),
        FLAT,
    )

    # Elevated is a lit band, a shaded band and one short occlusion below.
    # Flat emits none of the depth paint.
    for signature in (
        "inset 0 1px 0 rgba(255, 255, 255,",
        "inset 0 -1px 0 rgba(0, 0, 0,",
        "px rgba(0, 0, 0,",
    ):
        assert signature in elevated
        assert signature not in adwaita


@pytest.mark.parametrize(
    ("generator", "affected_selector"),
    [
        (generate_gtk3_css, "toolbar"),
        (generate_gtk4_css, "grid >"),
    ],
)
def test_depth_keeps_button_geometry(generator: Callable[..., str], affected_selector: str) -> None:
    preferences = DepthPreferences(look=Look.SOFT)
    css = generator(AppearanceProfile.defaults(ThemeVariant.LIGHT), preferences)

    # Depth is paint-only: these two paths are especially easy to get wrong
    # because a shadow can be made visible by reserving layout room. Exercise
    # each depth mode against the generated stylesheet so an Elevated-only
    # margin or padding cannot alter the allocation or hit target.
    blocks = re.findall(r"([^{}]+)\{([^{}]+)\}", css)
    geometry_rules = [
        (selectors, declarations)
        for selectors, declarations in blocks
        if affected_selector in selectors
        and re.search(r"(?:^|\n)\s*(?:margin|padding|min-width|min-height):", declarations)
    ]

    assert not geometry_rules, geometry_rules


@pytest.mark.parametrize("generator", [generate_gtk3_css, generate_gtk4_css])
def test_toolbar_material_publishes_raised_tokens(
    generator: Callable[..., str],
) -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.DARK)
    preferences = DepthPreferences(look=Look.SOFT)
    tokens = derive_depth_tokens(profile, preferences)

    css = generator(profile, preferences)

    assert (
        f"@define-color bigstyle_depth_tools_raised_surface {tokens.tools_raised_surface};" in css
    )
    for field in ("tools_raised_near_shadow", "tools_raised_contact", "tools_raised_ambient"):
        assert f"@define-color bigstyle_depth_{field} rgba(0, 0, 0, 1.00);" in css
    assert "@define-color bigstyle_depth_tools_raised_highlight rgba(255, 255, 255, 1.00);" in css
    painted_outline = (
        tokens.tools_raised_outline
        if tokens.outline_alpha == 100
        else f"alpha({tokens.tools_raised_outline}, {tokens.outline_alpha / 100:.2f})"
    )
    assert f"@define-color bigstyle_depth_tools_raised_outline {painted_outline};" in css


@pytest.mark.parametrize("generator", [generate_gtk3_css, generate_gtk4_css])
def test_gtk_elevated_defines_complete_material_layers(
    generator: Callable[..., str],
) -> None:
    css = generator(
        AppearanceProfile.defaults(ThemeVariant.DARK),
        DepthPreferences(look=Look.SOFT),
    )

    for token in (
        "bigstyle_depth_control_highlight",
        "bigstyle_depth_control_near_shadow",
        "bigstyle_depth_control_ambient",
        "bigstyle_depth_structural_highlight",
        "bigstyle_depth_structural_near_shadow",
        "bigstyle_depth_structural_contact",
    ):
        assert f"@define-color {token} " in css


@pytest.mark.parametrize("generator", [generate_gtk3_css, generate_gtk4_css])
def test_gtk_elevated_regions_cover_tooltip_overlays(
    generator: Callable[..., str],
) -> None:
    css = generator(
        AppearanceProfile.defaults(ThemeVariant.LIGHT),
        DepthPreferences(look=Look.SOFT),
    )
    tooltip_rule = next(
        declarations
        for selectors, declarations in re.findall(r"([^{}]+)\{([^{}]+)\}", css)
        if "tooltip.background" in selectors and "box-shadow:" in declarations
    )

    assert re.search(r"\d+px rgba\(\d+, \d+, \d+, 0\.\d\d\)", tooltip_rule)


def test_gtk4_tab_bar_stays_flat() -> None:
    css = generate_gtk4_css(
        AppearanceProfile.defaults(ThemeVariant.DARK),
        DepthPreferences(look=Look.SOFT),
    )

    # Adwaita already owns the bar plane. BigStyle only adds depth to the
    # selected tab, otherwise the whole strip reads as a recessed control.
    assert "tabbar .box" not in css
    assert "\ntabbar,\n" not in css
    assert "\ntabbar {" not in css


def test_gtk4_dialogs_paint_no_inner_frame() -> None:
    css = generate_gtk4_css(
        AppearanceProfile.defaults(ThemeVariant.LIGHT),
        DepthPreferences(look=Look.SOFT),
    )

    # GTK 4 exposes no dialog > contents node; the rule only painted a fake frame.
    assert "dialog > contents" not in css


def test_gtk_import_idempotent_keeps_css() -> None:
    original = "button { color: red; }\n"
    once = ensure_import(original)

    assert once.startswith(original)
    assert ensure_import(once) == once
    assert once.count('@import url("bigstyle.css");') == 1


def _rule_keys(css: str) -> set[tuple[str, str]]:
    css = re.sub(r"/\*.*?\*/|@[^{};]*;", "", css, flags=re.DOTALL)
    keys: set[tuple[str, str]] = set()
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        properties = {part.split(":", 1)[0].strip() for part in body.split(";") if ":" in part}
        for selector in selectors.split(","):
            keys.update((" ".join(selector.split()), name) for name in properties)
    return keys


@pytest.mark.parametrize("look", list(Look))
def test_gtk3_styles_cover_the_flat_one(look: Look) -> None:
    """`gtk.css` imports the flat style for good; the module's must override all of it."""
    light, dark = (AppearanceProfile.defaults(variant) for variant in ThemeVariant)
    flat = _rule_keys(generate_gtk3_css(light, FLAT))

    assert flat <= _rule_keys(generate_gtk3_css(dark, DepthPreferences(look=look)))


@pytest.mark.parametrize("generator", [generate_gtk3_css, generate_gtk4_css])
def test_selectors_keep_compounds_on_one_line(
    generator: Callable[..., str],
) -> None:
    css = generator(
        AppearanceProfile.defaults(ThemeVariant.LIGHT),
        DepthPreferences(look=Look.SOFT),
    )

    # A comment sitting above a rule is not a selector, and reading it as one
    # would flag every documented rule as a wrapped compound.
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)

    for selectors, _declarations in re.findall(r"([^{}]+)\{([^{}]+)\}", css):
        lines = [
            line.strip()
            for line in selectors.strip().splitlines()
            # Everything since the previous block is captured here, including
            # the color definitions that precede a rule.
            if line.strip() and not line.strip().endswith(";")
        ]
        for previous, line in itertools.pairwise(lines):
            if previous.endswith(","):
                continue
            # Without a comma the newline is a descendant combinator, so a
            # continuation starting with a class or pseudo-class silently
            # retargets the rule at a child node.
            assert not line.startswith((":", ".")), (
                f"selector continues a compound on a new line: {previous!r} then {line!r}"
            )


def test_depth_lifts_only_the_sidebar_module() -> None:
    """Depth keeps the semantic planes and lifts the sidebar module."""
    adwaita = next(preset for preset in LIGHT_COLOR_PRESETS if preset.name == "Adwaita").profile()
    profile = adwaita.with_changes(
        colors={
            **adwaita.colors,
            ColorRole.BUTTON_BG: "#ffffff",
            ColorRole.HEADERBAR_BG: "#dce0e8",
            ColorRole.SIDEBAR_BG: "#eff1f5",
            ColorRole.WINDOW_BG: "#eff1f5",
        }
    )
    preferences = DepthPreferences(look=Look.SOFT)
    tokens = derive_depth_tokens(profile, preferences)

    # Every frame region steps away from the window it meets until the two can
    # be told apart: the profile hands the sidebar the very color of the
    # window, and three surfaces that measure as one is the complaint this mode
    # exists to answer. The status bar belongs to the frame: giving it the page
    # color is what made it read as a strip of window rather than a region.
    assert tokens.tools_surface == "#dce0e8"
    assert tokens.sidebar_surface == "#dce2eb"
    assert tokens.status_surface == tokens.tools_surface

    for css in (generate_gtk3_css(profile, preferences), generate_gtk4_css(profile, preferences)):
        assert "@define-color bigstyle_depth_tools_surface #dce0e8;" in css
        assert "@define-color bigstyle_depth_sidebar_surface #dce2eb;" in css
        assert "@define-color bigstyle_depth_status_surface #dce0e8;" in css

    scheme = generate_kde_scheme(profile, depth=preferences)
    assert f"[Colors:Button]\nBackgroundNormal={rgb_to_kde(tokens.raised_surface)}" in scheme
    assert "[Colors:Header]\nBackgroundNormal=220,224,232" in scheme
    assert "[WM]\nactiveBackground=220,224,232" in scheme


def test_gtk3_colors_use_parser_syntax() -> None:
    """A space-separated color aborts the GTK3 parse and drops every later rule."""
    modern = re.compile(r"rgba?\([0-9]+ [0-9]+ [0-9]+ /")

    for variant in ThemeVariant:
        for look in Look:
            css = generate_gtk3_css(
                AppearanceProfile.defaults(variant), DepthPreferences(look=look)
            )
            assert not modern.search(css)


@pytest.mark.parametrize("generator", [generate_gtk3_css, generate_gtk4_css])
def test_selection_repainted_whole(generator: Callable[..., str]) -> None:
    """Both halves of the pair, or neither. Painting one is what breaks a selection.

    GTK 3 draws a selection from two independent sources. A cell renderer, and any
    widget calling `gtk_render_background` itself, uses the named color
    `theme_selected_bg_color` -- the full accent, as adw-gtk3 defines it. The
    stylesheet says something else for the same state: `alpha(@accent_bg_color,
    0.25)` with `color: @window_fg_color`. Whichever source a widget uses, the
    other's foreground lands on it.

    Replacing only the fill fails the same way, under the application's own
    label. So a rule touching one half states the other, and the pair it states
    is one the profile resolved together.
    """
    css = generator(
        AppearanceProfile.defaults(ThemeVariant.LIGHT),
        DepthPreferences(look=Look.SOFT),
    )

    for selectors, declarations in re.findall(r"([^{}]+)\{([^{}]+)\}", css):
        # `:not(:selected)` is the *unselected* row, and a fill there is what the
        # sidebar rule exists to provide (see `places-treeview`).
        asserted = re.sub(r":not\([^)]*\)", "", selectors)
        if ":selected" not in asserted or "tab" in asserted:
            continue
        paints_plane = "background-color:" in declarations or "background-image:" in declarations
        paints_ink = re.search(r"(?m)^\s*color:", declarations) is not None
        assert paints_plane == paints_ink, selectors
        if paints_plane:
            accent = "@accent_bg_color" in declarations and "@accent_fg_color" in declarations
            neutral = re.search(r"alpha\(@(\w+_fg_color), 0\.1\);\s*color: @\1;", declarations)
            # A sidebar's current row: an accent tint weighed against the pane's ink.
            current = re.search(
                r"(alpha\(@accent_bg_color, 0\.\d+\)|@bigstyle_sidebar_current);"
                r".*color: @sidebar_fg_color;",
                declarations,
                re.DOTALL,
            )
            assert accent or neutral or current, selectors


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_gtk4_colors_are_replaceable_properties(
    variant: ThemeVariant,
) -> None:
    """No rule in the GTK 4 file reads a named color.

    A named color is resolved once for the display, so a rule citing one could
    never follow a `.big-scheme-*` class set on a single window: the header bar
    of a Dracula terminal kept the system's text, and its border stayed blue.
    """
    from bigstyle import gtk as published

    profile = AppearanceProfile.defaults(variant)
    for depth in (FLAT, DepthPreferences(look=Look.SOFT)):
        css = published.generate_gtk4_css(profile, depth)
        root = re.match(r":root \{\n.*?\n\}\n", css, re.DOTALL)
        rules = css[root.end() :] if root else css
        rules, _, named = rules.partition("@define-color")
        assert re.findall(r"@(?!import|media|keyframes|font-face|supports)[a-z_]+", rules) == []
        # libadwaita's own names, published for stylesheets that read them.
        properties = published.root_declarations(css)
        for line in f"@define-color{named}".splitlines():
            name = line.split()[1]
            value = properties["--" + name.replace("_", "-")]
            assert line == f"@define-color {name} {value};"


@pytest.mark.parametrize(("bar", "window"), [(80, 70), (90, 60), (75, 50)])
def test_bar_shows_its_own_opacity(bar: int, window: int) -> None:
    sidebar, plane = "#efebd4", "#fdf6e3"
    layer_css = bar_layer(sidebar, bar, plane, window)
    match = re.fullmatch(r"alpha\((#[0-9a-f]{6}), ([0-9.]+)\)", layer_css)
    assert match is not None
    layer, alpha = hex_to_rgb(match[1]), float(match[2])

    shown = alpha + (1 - alpha) * window / 100
    assert shown == pytest.approx(bar / 100, abs=0.01)
    for own, under, wanted in zip(layer, hex_to_rgb(plane), hex_to_rgb(sidebar), strict=True):
        premultiplied = alpha * own + (1 - alpha) * window / 100 * under
        assert premultiplied / shown == pytest.approx(wanted, abs=1.5)


def test_bar_never_clearer_than_window() -> None:
    assert bar_layer("#efebd4", 70, "#fdf6e3", 70) == "transparent"
    assert bar_layer("#efebd4", 60, "#fdf6e3", 100) == "#efebd4"


def test_only_split_view_pane_compensated() -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(
        surface_opacity=SurfaceOpacity(headerbar=70, sidebar=70, window=70)
    )

    css = generate_gtk4_css(profile)

    sidebar = profile.color(ColorRole.SIDEBAR_BG)
    assert f"--sidebar-bg-color: alpha({sidebar}, 0.70);" in css
    pane = css.index("window.background:not(.popup) overlay-split-view > .sidebar-pane")
    assert css[pane:].split("}")[0].strip().endswith("background-color: transparent;")


def test_menus_take_their_own_opacity() -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(
        surface_opacity=SurfaceOpacity(menus=85)
    )

    assert "background-color: alpha(@popover_bg_color, 0.85);" in generate_gtk4_css(profile)
    assert "background-color: alpha(@popover_bg_color, 0.85);" in generate_gtk3_css(profile)
    assert qt_theme_changes(profile, FLAT)["Style"]["MenuOpacity"] == "85"


def test_translucent_bars_stay_translucent() -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(
        surface_opacity=SurfaceOpacity(80, 80, 80, 100)
    )
    css = generate_gtk4_css(profile, DepthPreferences(look=Look.SOFT))

    for name in ("--headerbar-bg-color", "--sidebar-bg-color"):
        values = re.findall(rf"{name}: ([^;]+);", css)
        assert values and all(value.endswith(", 0.80)") for value in values), values
    chrome = css[css.index("tabbar > revealer > box.box {") :].split("}")[0]
    assert "0 1px 0" not in chrome


def test_high_contrast_keeps_libadwaitas_own_weights() -> None:
    css = generate_gtk4_css(
        AppearanceProfile.defaults(ThemeVariant.LIGHT), DepthPreferences(look=Look.SOFT)
    )

    for name in ("--dim-opacity", "--border-opacity", "columnview > header > button > box"):
        starts = [found.start() for found in re.finditer(f"{name}[:,]", css)]
        assert starts, name
        for start in starts:
            block = css.rindex("@media", 0, start)
            assert css[block:start].startswith("@media (prefers-contrast: no-preference) {"), name


def test_family_answers_with_its_sibling() -> None:
    latte = next(preset for preset in LIGHT_COLOR_PRESETS if preset.name == "Catppuccin Latte")
    profile = latte.profile().with_changes(corner_radius=4)

    other = counterpart(profile)

    assert (other.name, other.variant) == ("Catppuccin Mocha", ThemeVariant.DARK)
    assert other.corner_radius == 4
    assert counterpart(AppearanceProfile.defaults(ThemeVariant.DARK)).name == "Big Claro"


@pytest.mark.parametrize("variant", list(ThemeVariant))
@pytest.mark.parametrize("accent", ["#c88800", "#3a944a", "#6f8396"])
def test_a_chosen_accent_stays_readable(variant: ThemeVariant, accent: str) -> None:
    profile = with_accent(AppearanceProfile.defaults(variant), accent)

    assert profile.color(ColorRole.HIGHLIGHT) == accent
    fill = profile.color(ColorRole.ACCENT_BG)
    assert contrast_ratio(profile.color(ColorRole.ACCENT_FG), fill) >= 4.5
    for plane in (ColorRole.WINDOW_BG, ColorRole.VIEW_BG):
        assert contrast_ratio(profile.color(ColorRole.ACCENT), profile.color(plane)) >= 4.5


def test_lone_theme_gets_other_scheme() -> None:
    dracula = next(preset for preset in COLOR_PRESETS if preset.name == "Dracula").profile()

    other = counterpart(dracula)

    assert other.name == "Dracula Claro"
    assert other.variant is ThemeVariant.LIGHT
    assert other.color(ColorRole.HIGHLIGHT) == dracula.color(ColorRole.HIGHLIGHT)
    # Big Claro's window lightness, in Dracula's own hue.
    window, source = other.color(ColorRole.WINDOW_BG), dracula.color(ColorRole.WINDOW_BG)
    big = AppearanceProfile.defaults(ThemeVariant.LIGHT).color(ColorRole.WINDOW_BG)
    assert abs(perceptual_lightness(window) - perceptual_lightness(big)) < 0.5

    def hue(color: str) -> float:
        _, a_axis, b_axis = cie_lab(color)
        return math.degrees(math.atan2(b_axis, a_axis))

    assert abs(hue(window) - hue(source)) < 5
    assert counterpart(other).name == "Dracula"


@pytest.mark.parametrize("generator", [generate_gtk3_css, generate_gtk4_css])
def test_window_buttons_take_chosen_shape(generator: Callable[..., str]) -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)
    default = generator(profile, DepthPreferences())
    chosen = generator(
        profile, DepthPreferences(button_shape=ButtonShape.ICON, button_size=ButtonSize.SMALL)
    )

    assert "border-radius: 5px;" in chosen and "border-radius: 5px;" not in default
    assert "20px" in chosen
    assert "background-color: transparent;\n  background-image: none;" in chosen


@pytest.mark.parametrize("generator", [generate_gtk3_css, generate_gtk4_css])
def test_integrated_buttons_reach_bar_edge(generator: Callable[..., str]) -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(corner_radius=9)
    css = generator(profile, DepthPreferences(button_shape=ButtonShape.INTEGRATED))

    # GTK 4 pulls the buttons over the bar's padding; GTK 3 drops the padding.
    edge = r"margin-right: -\d+px;" if generator is generate_gtk4_css else r"padding-right: 0;"
    assert re.search(edge, css)
    assert f"border-top-right-radius: {window_radius(9)}px;" in css


@pytest.mark.parametrize("radius", [0, 9, 14])
def test_gtk4_publishes_corner_radius(radius: int) -> None:
    """A program's own sheet, such as Pamac's, scales its radii from this one."""
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(corner_radius=radius)

    assert f"--bigstyle-corner-radius: {radius}px;" in generate_gtk4_css(profile)
