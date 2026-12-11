import re

import pytest
from bigstyle.corners import STOCK_RADIUS, corners_css, window_radius
from bigstyle.depth import ButtonShape, DepthPreferences
from bigstyle.gtk import generate_gtk4_css, generate_reduced_css, root_declarations
from bigstyle.model import AppearanceProfile, ThemeVariant

STOCK = """
:root { --window-radius: 15px; }
button { border-radius: 9px; min-height: 24px; }
.linked > button:first-child { border-radius: 9px 0 0 9px; }
entry.flat { border-radius: 0; }
button.pill { border-radius: 9999px; }
switch { border-radius: 14px; }
@media (prefers-contrast: more) { button { border-radius: 9px; } }
"""


def test_square_corners_reach_every_rounded_rule() -> None:
    css = corners_css(lambda: STOCK, 0)

    assert "--window-radius: 0px;" in css
    assert ".linked > button:first-child {\n  border-radius: 0px 0 0 0px;\n}" in css
    assert "min-height" not in css
    assert "switch {\n  border-radius: 14px;\n}" in css


def test_the_theme_cascade_is_kept_whole() -> None:
    """A user stylesheet outranks the theme, so the zeros and pills come along."""
    css = corners_css(lambda: STOCK, 12)

    assert "entry.flat {\n  border-radius: 0;\n}" in css
    assert "button.pill {\n  border-radius: 9999px;\n}" in css
    assert "button {\n  border-radius: 12px;\n}" in css


def _unread() -> str:
    raise AssertionError("the stock stylesheet was read at the stock radius")


def test_the_stock_radius_writes_nothing() -> None:
    assert corners_css(_unread, STOCK_RADIUS) == ""


@pytest.mark.parametrize("gtk4", [True, False])
def test_reduced_layer_squares_window_outlines_alone(gtk4: bool) -> None:
    """Menus, popovers, tooltips, cards and controls keep their corners."""
    css = generate_reduced_css(DepthPreferences(), gtk4=gtk4)
    selectors = [
        part.strip() for rule in re.findall(r"([^{}]+)\{", css) for part in rule.split(",")
    ]

    assert set(re.findall(r"(?:radius|--window-radius): ([^;]+);", css)) <= {"0", "0px"}
    assert ("window.csd" if gtk4 else "window:not(.popup) > decoration") in selectors
    kept = r"popover|menu|tooltip|button|card|switch|(?<!:not\()\.popup"
    # A dialog's sheet squares the parts libadwaita rounds along its top.
    assert not [part for part in selectors if re.search(kept, part.split("sheet > stack")[0])]


@pytest.mark.parametrize("gtk4", [True, False])
def test_reduced_layer_squares_integrated_window_buttons(gtk4: bool) -> None:
    """An integrated button's outer corner is the window's."""
    css = generate_reduced_css(DepthPreferences(button_shape=ButtonShape.INTEGRATED), gtk4=gtk4)

    assert re.search(r"button[^{]*\{\n  border-radius: 0;", css)


# The radius series of each Corners step: control, card, window, float. Each is
# libadwaita 1.10's own (button 9, card 12, window 15, popover 12) scaled by the
# step's control radius over 9 and rounded, as corners_css scales the theme.
@pytest.mark.parametrize(
    ("radius", "series"),
    [(0, (0, 0, 0, 0)), (6, (6, 8, 10, 8)), (9, (9, 12, 15, 12)), (14, (14, 19, 23, 19))],
)
def test_corners_scale_radius_series(radius: int, series: tuple[int, ...]) -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(corner_radius=radius)
    root = root_declarations(generate_gtk4_css(profile))
    names = ("--r-ctl", "--r-card", "--r-window", "--r-float", "--r-pill")
    assert tuple(root[name] for name in names) == (*(f"{r}px" for r in series), "999px")
    assert root["--r-ctl"] == root["--bigstyle-corner-radius"]
    # The compositor and libadwaita draw the window at the same radius.
    assert window_radius(radius) == series[2]
    if radius != STOCK_RADIUS:
        assert f"--window-radius: {series[2]}px;" in corners_css(lambda: STOCK, radius)
