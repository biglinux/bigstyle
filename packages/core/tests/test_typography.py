"""Typography reaches every toolkit, and never corrupts the record it rides in."""

from itertools import product

import pytest
from bigstyle.desktop import pango_font
from bigstyle.typography import (
    MAX_FONT_DPI,
    MAX_FONT_SIZE,
    MIN_FONT_SIZE,
    FontFace,
    FontRendering,
    FontRole,
    FontSpec,
    HintStyle,
    SubpixelOrder,
    Typography,
    rendering_targets,
)


def _typography(
    interface_family: str,
    interface_size: int,
    monospace_family: str,
    monospace_size: int,
    **rest: object,
) -> Typography:
    """Build the two-face typography the page's simple path produces."""
    return Typography(
        faces={
            FontRole.INTERFACE: FontFace(interface_family, interface_size),
            FontRole.MONOSPACE: FontFace(monospace_family, monospace_size),
        },
        **rest,  # type: ignore[arg-type]
    )


# A record as Plasma writes it. The weight and the trailing style name are the
# part a rebuilt record loses.
HOST_INTERFACE_FONT = "Noto Sans Nerd Font,10,-1,5,500,0,0,0,0,0,0,0,0,0,0,1,Medium"


def _generated_font_values() -> list[str]:
    """Every serialized shape a Plasma desktop is known to produce, crossed.

    Qt 6 emits a variable number of trailing fields and a style name only for
    some faces, so the generator crosses the tails with families and sizes
    rather than testing one string and calling the format covered.
    """
    families = ("Noto Sans", "Noto Sans Nerd Font", "DejaVu Sans Mono", "Iosevka Term SS09")
    sizes = (MIN_FONT_SIZE, 8, 10, 11, MAX_FONT_SIZE)
    tails = (
        "-1,5,400,0,0,0,0,0,0,0,0,0,0,1",
        "-1,5,500,0,0,0,0,0,0,0,0,0,0,1,Medium",
        "-1,5,700,1,0,0,0,0,0,0,0,0,0,1,Bold Italic",
        "-1,5,50,0,0,0,0,0,0,0",
    )
    return [f"{family},{size},{tail}" for family, size, tail in product(families, sizes, tails)]


def test_serialized_font_round_trips() -> None:
    """Parse then serialize has to be the identity, or an apply rewrites fonts.

    Every write in this module reads the current value first so the fields it
    does not own survive. That only holds if the pair is lossless: a tail that
    comes back reordered, padded or shortened is a font whose weight, slant or
    style name changed because BigStyle looked at it.
    """
    for text in _generated_font_values():
        assert FontSpec.parse(text).serialize() == text


def test_face_change_keeps_weight_and_style() -> None:
    changed = FontSpec.parse(HOST_INTERFACE_FONT).with_face("Cantarell", 12)

    assert changed.serialize() == "Cantarell,12,-1,5,500,0,0,0,0,0,0,0,0,0,0,1,Medium"


def test_face_change_clears_pixel_size() -> None:
    """Qt reads a positive pixel size in preference to the point size.

    A font stored in pixels would ignore the size chosen on the page entirely,
    so the choice only takes effect if the pixel field goes back to -1.
    """
    changed = FontSpec.parse("Fixed,-1,14,5,400,0,0,0,0,0").with_face("Noto Sans", 11)

    assert changed.serialize().split(",")[:3] == ["Noto Sans", "11", "-1"]


@pytest.mark.parametrize(
    "family",
    ["Noto Sans,9,-1", "", "   ", "x" * 129, "Noto\nSans", "Noto\tSans"],
)
def test_corrupting_family_is_refused(family: str) -> None:
    """A serialized QFont is comma-separated with no escaping.

    A comma in the family moves every field after it, so the size would be read
    out of the second half of a name. This is the trust boundary for a string
    that arrives from a font chooser or a hand-edited config file.
    """
    with pytest.raises(ValueError):
        FontSpec(family, 10)


@pytest.mark.parametrize("size", [MIN_FONT_SIZE - 1, MAX_FONT_SIZE + 1, 0, -10])
def test_unlayable_size_is_refused(size: int) -> None:
    with pytest.raises(ValueError):
        FontSpec("Noto Sans", size)


@pytest.mark.parametrize("size", [True, "10", None])
def test_non_numeric_size_is_refused(size: object) -> None:
    with pytest.raises(TypeError):
        FontSpec("Noto Sans", size)  # type: ignore[arg-type]


def test_a_size_between_tenths_is_refused() -> None:
    with pytest.raises(ValueError, match="tenths of a point"):
        FontSpec("Noto Sans", 10.25)


def test_tenth_point_sizes_reach_toolkits() -> None:
    spec = FontSpec.parse("Noto Sans Nerd Font,10.3,-1,5,500,0,0,0,0,0,0,0,0,0,0,1,Medium")

    assert spec.size == 10.3
    assert spec.serialize().startswith("Noto Sans Nerd Font,10.3,")
    assert pango_font(spec) == "Noto Sans Nerd Font, Medium 10.3"
    assert FontSpec.parse("Noto Sans,10.0,-1,5").serialize().startswith("Noto Sans,10,")
    assert FontSpec.parse("Noto Sans,10.26,-1,5").size == 10.3


@pytest.mark.parametrize(
    "text", ["", "Noto Sans", "Noto Sans,ten,-1,5", "Noto Sans,inf,-1,5", "Noto Sans,nan,-1,5"]
)
def test_non_font_value_is_refused(text: str) -> None:
    with pytest.raises(ValueError):
        FontSpec.parse(text)


def test_inexpressible_size_falls_back() -> None:
    """A pixel-sized record carries -1 points, which is not a size to refuse.

    Failing here would fail the whole apply over a font that was legal for Qt to
    write, so the stock size stands in until the person chooses one.
    """
    assert FontSpec.parse("Fixed,-1,14,5,400,0").size == 10
    assert FontSpec.parse("Huge,900,-1,5,400,0").size == 10


def test_small_text_stays_readable() -> None:
    typography = _typography("Noto Sans", MIN_FONT_SIZE, "Noto Sans Mono", 10)

    assert typography.face(FontRole.SMALL).size == MIN_FONT_SIZE


def test_following_faces_move_with_interface_font() -> None:
    """Menus, toolbars and titles are one decision, not four.

    A desktop wearing this month's interface font with last month's menu font is
    what a partial write looks like from the outside, so the page's simple path
    fills every derived role and the small face keeps its two-point drop.
    """
    typography = _typography("Cantarell", 12, "Fira Mono", 11)

    assert typography.face(FontRole.MENU) == FontFace("Cantarell", 12)
    assert typography.face(FontRole.TOOLBAR) == FontFace("Cantarell", 12)
    assert typography.face(FontRole.WINDOW_TITLE) == FontFace("Cantarell", 12)
    assert typography.face(FontRole.SMALL) == FontFace("Cantarell", 11)
    assert typography.monospace == FontFace("Fira Mono", 11)


def test_chosen_face_stays_until_interface_moves() -> None:
    """The fine-tuning is real, and losing it is announced rather than silent.

    A menu font somebody set by hand survives every other change on the page;
    changing the interface font is the one action that takes it back, which is
    what the row that offers it says out loud.
    """
    chosen = _typography("Cantarell", 12, "Fira Mono", 11).with_face(
        FontRole.MENU, FontFace("Inter", 9)
    )

    assert chosen.face(FontRole.MENU) == FontFace("Inter", 9)
    assert chosen.following_interface().face(FontRole.MENU) == FontFace("Cantarell", 12)


@pytest.mark.parametrize(
    ("rendering", "expected"),
    [
        (
            FontRendering(),
            {
                "XftAntialias": "true",
                "XftHintStyle": "hintslight",
                "XftSubPixel": "none",
                "forceFontDPI": "0",
            },
        ),
        (
            FontRendering(
                antialias=False,
                hint_style=HintStyle.FULL,
                subpixel=SubpixelOrder.VBGR,
                force_dpi=144,
            ),
            {
                "XftAntialias": "false",
                "XftHintStyle": "hintfull",
                "XftSubPixel": "vbgr",
                "forceFontDPI": "144",
            },
        ),
    ],
)
def test_rendering_keys_use_plasma_spelling(
    rendering: FontRendering, expected: dict[str, str]
) -> None:
    """These four keys are read back by Plasma's own font module.

    A hint style without fontconfig's `hint` prefix, or a boolean written as
    `1`, is a value System Settings shows as its own default, so the page and
    the desktop would disagree about a setting the page had just written.
    """
    assert {key: value for _group, key, value in rendering_targets(rendering)} == expected


def test_subpixel_order_ignored_without_smoothing() -> None:
    """Stripes are an antialiasing technique, so one cannot outlive the other."""
    rendering = FontRendering(antialias=False, subpixel=SubpixelOrder.RGB)

    assert not rendering.uses_subpixel
    assert rendering.lcd_filter == "lcdnone"
    assert FontRendering(subpixel=SubpixelOrder.RGB).lcd_filter == "lcddefault"


@pytest.mark.parametrize("dpi", [95, MAX_FONT_DPI + 1, -1])
def test_implausible_forced_resolution_refused(dpi: int) -> None:
    with pytest.raises(ValueError):
        FontRendering(force_dpi=dpi)
