"""Which buttons a finish faces, and the secondary ink on rows and titles it leaves.

Each check resolves the generated sheet's cascade on one path of nodes, as GTK
would, rather than searching the sheet for a selector.
"""

import configparser
import re

import cascade
import pytest
from bigstyle.color_math import contrast_ratio, mix
from bigstyle.depth import DepthPreferences, Look, derive_depth_tokens, tonal_button
from bigstyle.gtk import generate_gtk3_css
from bigstyle.kde import generate_kde_scheme
from bigstyle.model import TEXT_CONTRAST_FLOOR, AppearanceProfile, ColorRole, ThemeVariant
from bigstyle.palette import STOCK_DIM_OPACITY
from bigstyle.presets import COLOR_PRESETS, LIGHT_COLOR_PRESETS, ColorPreset
from bigstyle.qt_theme import qt_theme_changes
from gtk4_named import generate_gtk4_css

_FLAT = DepthPreferences(look=Look.FLAT)
_RELIEF_LOOKS = [Look.SOFT, Look.MOULDED, Look.GLAZED]
_BAR_POPOVER = [
    cascade.node("headerbar"),
    cascade.node("menubutton.flat"),
    cascade.node("popover"),
    cascade.node("box"),
]


def _faceless(css: str, path: list[cascade.Node]) -> bool:
    """Report whether the sheet leaves the node's background and shadow to the toolkit."""
    return (
        cascade.resolve(css, path, "background-color") is None
        and cascade.resolve(css, path, "background-image") in (None, "none")
        and cascade.resolve(css, path, "box-shadow") in (None, "none")
    )


@pytest.mark.parametrize("look", [*_RELIEF_LOOKS, Look.TONAL])
@pytest.mark.parametrize("variant", list(ThemeVariant))
@pytest.mark.parametrize("state", ["", "active", "checked", "backdrop"])
def test_popover_rows_stay_flat_under_bars(look: Look, variant: ThemeVariant, state: str) -> None:
    """A popover's node is a child of the button that opens it; the bar rules must stop there."""
    css = generate_gtk4_css(AppearanceProfile.defaults(variant), DepthPreferences(look=look))
    states = (state,) if state else ()
    rows = (
        [cascade.node("button.flat", *states)],
        [cascade.node("menubutton.flat"), cascade.node("button", *states)],
    )
    for bar in ("headerbar", "box.toolbar"):
        for row in rows:
            path = [cascade.node(bar), *_BAR_POPOVER[1:], *row]
            assert _faceless(css, path), (bar, row)
            if look is Look.TONAL:
                assert cascade.resolve(css, path, "color") == "inherit", (bar, row)


@pytest.mark.parametrize("look", [*_RELIEF_LOOKS, Look.TONAL])
def test_popover_row_hover_matches_menus(look: Look) -> None:
    css = generate_gtk4_css(
        AppearanceProfile.defaults(ThemeVariant.LIGHT), DepthPreferences(look=look)
    )
    row = [*_BAR_POPOVER, cascade.node("button.flat", "hover")]
    item = [cascade.node("popover.menu"), cascade.node("box"), cascade.node("modelbutton", "hover")]

    # A menu is one surface: a hovered row is highlighted, never carved.
    for path in (row, item):
        assert cascade.resolve(css, path, "box-shadow") in (None, "none"), path
    assert cascade.resolve(css, row, "color") == cascade.resolve(css, item, "color")
    if look is Look.TONAL:
        tint = cascade.resolve(css, item, "background-color")
        assert cascade.resolve(css, row, "background-image") == f"linear-gradient({tint}, {tint})"


@pytest.mark.parametrize("look", _RELIEF_LOOKS)
def test_gtk3_menu_items_hover_uncarved(look: Look) -> None:
    css = generate_gtk3_css(
        AppearanceProfile.defaults(ThemeVariant.LIGHT), DepthPreferences(look=look)
    )
    item = [cascade.node("window.popup"), cascade.node("menu"), cascade.node("menuitem", "hover")]
    assert cascade.resolve(css, item, "box-shadow") in (None, "none")
    # A menu bar's item is pressed into its bar.
    bar = [cascade.node("menubar"), cascade.node("menuitem", "hover")]
    assert cascade.resolve(css, bar, "box-shadow") not in (None, "none")


@pytest.mark.parametrize("look", [*_RELIEF_LOOKS, Look.TONAL])
@pytest.mark.parametrize("state", ["", "hover", "active"])
def test_column_titles_take_no_face(look: Look, state: str) -> None:
    css = generate_gtk4_css(
        AppearanceProfile.defaults(ThemeVariant.LIGHT), DepthPreferences(look=look)
    )
    states = (state,) if state else ()
    for header in (
        [cascade.node("columnview"), cascade.node("header")],
        [cascade.node("itemheader")],
    ):
        path = [cascade.node("window"), *header, cascade.node("button", *states)]
        assert _faceless(css, path), header
        assert cascade.resolve(css, path, "color") in (None, "inherit")


@pytest.mark.parametrize("look", [*_RELIEF_LOOKS, Look.TONAL])
@pytest.mark.parametrize("state", ["", "hover", "active"])
def test_gtk3_tree_titles_take_no_face(look: Look, state: str) -> None:
    css = generate_gtk3_css(
        AppearanceProfile.defaults(ThemeVariant.LIGHT), DepthPreferences(look=look)
    )
    states = (state,) if state else ()
    path = [
        cascade.node("window"),
        cascade.node("treeview.view"),
        cascade.node("header"),
        cascade.node("button", *states),
    ]
    assert _faceless(css, path)
    # The titles take the view's text, never the tonal label's accent.
    assert cascade.resolve(css, path, "color").startswith(("mix(@view_fg_color", "@view_fg_color"))


@pytest.mark.parametrize("look", [*_RELIEF_LOOKS, Look.TONAL])
def test_breadcrumbs_take_no_face(look: Look) -> None:
    css = generate_gtk4_css(
        AppearanceProfile.defaults(ThemeVariant.LIGHT), DepthPreferences(look=look)
    )
    for bar in ("headerbar", "box.toolbar", "box"):
        path = [cascade.node(bar), cascade.node("box.path-bar"), cascade.node("button.flat")]
        assert _faceless(css, path), bar


@pytest.mark.parametrize("look", [*_RELIEF_LOOKS, Look.TONAL])
def test_flat_menu_button_faced_on_bars(look: Look) -> None:
    """`.flat` sits on a menu button's node: flat in content, a bar button on a bar."""
    css = generate_gtk4_css(
        AppearanceProfile.defaults(ThemeVariant.LIGHT), DepthPreferences(look=look)
    )
    for state in ((), ("hover",), ("focus-visible",)):
        inner = cascade.node("button", *state)
        assert _faceless(css, [cascade.node("window"), cascade.node("menubutton.flat"), inner])
        for bar in ("headerbar", "box.toolbar"):
            on_bar = [cascade.node(bar), cascade.node("menubutton.flat"), inner]
            assert cascade.resolve(css, on_bar, "background-image") not in (None, "none"), (
                bar,
                state,
            )
            assert cascade.resolve(css, on_bar, "background-image") == cascade.resolve(
                css, [cascade.node(bar), cascade.node("button.flat", *state)], "background-image"
            )


def _gtk4_dim(css: str, path: list[cascade.Node]) -> int:
    """Return the `--dim-opacity` the path's last node holds, set on it or on `:root`."""
    value = (
        cascade.resolve(css, path, "--dim-opacity")
        or re.findall(r"--dim-opacity: (\d+%);", css)[-1]
    )
    return int(value.rstrip("%"))


def _gtk3_accelerator_dim(css: str, path: list[cascade.Node]) -> int:
    """Return the weight a GTK 3 accelerator takes of its item's ink; adw-gtk3's own unset."""
    value = cascade.resolve(css, path, "color")
    if value is None:
        return STOCK_DIM_OPACITY
    return round(float(re.fullmatch(r"alpha\(currentColor, ([\d.]+)\)", value)[1]) * 100)


def _reads(ink: str, plane: str, opacity: int) -> bool:
    return contrast_ratio(mix(ink, plane, opacity), plane) >= TEXT_CONTRAST_FLOOR


_ALL_PRESETS = [*LIGHT_COLOR_PRESETS, *COLOR_PRESETS]


def _defined(css: str, name: str) -> str:
    return re.findall(rf"@define-color {name} (#[0-9a-f]{{6}});", css)[-1]


@pytest.mark.parametrize("look", [Look.FLAT, Look.TONAL, Look.MOULDED])
@pytest.mark.parametrize("preset", _ALL_PRESETS, ids=lambda preset: preset.name)
def test_dim_text_reads_on_hovered_rows(preset: ColorPreset, look: Look) -> None:
    """A hovered menu row lies on its own plane; its shortcut must still read there."""
    profile = preset.profile()
    depth = DepthPreferences(look=look)
    tonal = tonal_button(profile, profile.color(ColorRole.POPOVER_BG))
    gtk4 = generate_gtk4_css(profile, depth)
    gtk3 = generate_gtk3_css(profile, depth)
    if look is Look.TONAL:
        gtk4_row = gtk3_row = (tonal.ink, tonal.hover)
    else:
        # libadwaita's hover overlay, and the accent fill GTK 3 menus take.
        ink = profile.color(ColorRole.POPOVER_FG)
        gtk4_row = (ink, mix(ink, profile.color(ColorRole.POPOVER_BG), 10))
        gtk3_row = (_defined(gtk3, "accent_fg_color"), _defined(gtk3, "accent_bg_color"))
    for row in (
        [cascade.node("popover.menu"), cascade.node("box"), cascade.node("modelbutton", "hover")],
        [*_BAR_POPOVER, cascade.node("button.flat", "hover")],
    ):
        assert _reads(*gtk4_row, _gtk4_dim(gtk4, row)), row
    accelerator = [
        cascade.node("menu"),
        cascade.node("menuitem", "hover"),
        cascade.node("box"),
        cascade.node("accelerator"),
    ]
    assert _reads(*gtk3_row, _gtk3_accelerator_dim(gtk3, accelerator))


def _kde_hex(value: str) -> str:
    return "#{:02x}{:02x}{:02x}".format(*map(int, value.split(",")[:3]))


@pytest.mark.parametrize("look", [Look.FLAT, Look.TONAL, Look.MOULDED])
@pytest.mark.parametrize("preset", _ALL_PRESETS, ids=lambda preset: preset.name)
def test_qt_menu_shortcuts_read(preset: ColorPreset, look: Look) -> None:
    """big-qt-theme paints a menu in the button color and dims shortcuts by `DimOpacity`."""
    profile = preset.profile()
    depth = DepthPreferences(look=look)
    scheme = configparser.ConfigParser()
    scheme.read_string(generate_kde_scheme(profile, depth=depth))
    ink = _kde_hex(scheme["Colors:Window"]["ForegroundNormal"])
    plane = _kde_hex(scheme["Colors:Button"]["BackgroundNormal"])
    dim = int(qt_theme_changes(profile, depth)["Style"]["DimOpacity"])
    for ground in (plane, mix(ink, plane, 10)):
        # Where the menu's own text falls short no weight helps; that is the scheme's.
        if _reads(ink, ground, 100):
            assert _reads(ink, ground, dim), ground


@pytest.mark.parametrize("preset", _ALL_PRESETS, ids=lambda preset: preset.name)
def test_gtk3_accelerators_read(preset: ColorPreset) -> None:
    profile = preset.profile()
    css = generate_gtk3_css(profile, _FLAT)
    accelerator = [
        cascade.node("menu"),
        cascade.node("menuitem"),
        cascade.node("box"),
        cascade.node("accelerator"),
    ]
    ink, plane = profile.color(ColorRole.POPOVER_FG), profile.color(ColorRole.POPOVER_BG)
    assert _reads(ink, plane, _gtk3_accelerator_dim(css, accelerator))


# The toolkits' own title weights where the sheet sets none, in percent of the
# ink: libadwaita's and big-item-view's on the title's box, adw-gtk3's on the
# button; and libadwaita's fill under a column view title.
_GTK4_TITLE_WEIGHTS = {"": 40, "hover": 70, "active": 100}
_GTK3_TITLE_WEIGHTS = {"": 40, "hover": 70, "active": 75}
_TITLE_FILLS = {"": 0, "hover": 15, "active": 30}


def _gtk4_title_weight(css: str, path: list[cascade.Node], state: str) -> int:
    value = cascade.resolve(css, path, "color")
    if value is None:
        return _GTK4_TITLE_WEIGHTS[state]
    if value == "currentColor":
        return 100
    return int(re.fullmatch(r"color-mix\(in srgb, currentColor (\d+)%, transparent\)", value)[1])


def _gtk3_title_weight(css: str, path: list[cascade.Node], state: str) -> int:
    value = cascade.resolve(css, path, "color")
    if value is None:
        return _GTK3_TITLE_WEIGHTS[state]
    if value == "@view_fg_color":
        return 100
    share = re.fullmatch(r"mix\(@view_fg_color, @view_bg_color, ([\d.]+)\)", value)[1]
    return round(100 - float(share) * 100)


def _assert_title_hierarchy(rest: int, hover: int, pressed: int) -> None:
    """Each state reads stronger than the last, unless the palette dims nothing."""
    assert rest <= hover <= pressed == 100, (rest, hover, pressed)
    assert rest < hover or rest >= 99, (rest, hover)


def _reads_if_ink_can(ink: str, plane: str, opacity: int) -> bool:
    """Where the ink itself falls short of 4.5:1 no weight helps; that is the palette's."""
    return not _reads(ink, plane, 100) or _reads(ink, plane, opacity)


@pytest.mark.parametrize("look", list(Look))
@pytest.mark.parametrize("preset", _ALL_PRESETS, ids=lambda preset: preset.name)
def test_column_titles_read(preset: ColorPreset, look: Look) -> None:
    """A title reads in every state, on the view or a bar, and rests quieter than cells."""
    profile = preset.profile()
    depth = DepthPreferences(look=look)
    css = generate_gtk4_css(profile, depth)
    ink, view = _defined(css, "view_fg_color"), _defined(css, "view_bg_color")
    bar = (_defined(css, "headerbar_fg_color"), derive_depth_tokens(profile, depth).tools_surface)
    weights = []
    for state in ("", "hover", "active"):
        states = (state,) if state else ()
        column = [
            cascade.node("columnview"),
            cascade.node("header"),
            cascade.node("button", *states),
            cascade.node("box"),
        ]
        weight = _gtk4_title_weight(css, column, state)
        assert _reads_if_ink_can(ink, mix(ink, view, _TITLE_FILLS[state]), weight), state
        item = [cascade.node("itemheader"), cascade.node("button", *states), cascade.node("box")]
        assert _gtk4_title_weight(css, item, state) == weight, state
        assert _reads_if_ink_can(*bar, weight), state
        weights.append(weight)
    _assert_title_hierarchy(*weights)


@pytest.mark.parametrize("look", list(Look))
@pytest.mark.parametrize("preset", _ALL_PRESETS, ids=lambda preset: preset.name)
def test_gtk3_tree_titles_read(preset: ColorPreset, look: Look) -> None:
    profile = preset.profile()
    css = generate_gtk3_css(profile, DepthPreferences(look=look))
    ink, view = _defined(css, "view_fg_color"), _defined(css, "view_bg_color")
    weights = []
    for state in ("", "hover", "active"):
        states = (state,) if state else ()
        path = [
            cascade.node("window"),
            cascade.node("treeview.view"),
            cascade.node("header"),
            cascade.node("button", *states),
        ]
        weight = _gtk3_title_weight(css, path, state)
        assert _reads_if_ink_can(ink, view, weight), state
        weights.append(weight)
    _assert_title_hierarchy(*weights)
