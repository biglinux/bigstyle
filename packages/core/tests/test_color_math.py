import itertools
import math

import pytest
from bigstyle.color_math import (
    apca_contrast,
    cie_lab,
    composite,
    contrast_ratio,
    css_rgba,
    darken,
    hex_to_rgb,
    is_dark,
    legible_text,
    lighten,
    mix,
    nearest_contrast_edge,
    normalize_hex,
    oklch,
    oklch_tone,
    resolve_semantic_pair,
    with_cie_lightness,
)


# Channels by hand: 0x2c = 44, 0x64 = 100, 0xd2 = 210.
@pytest.mark.parametrize(
    ("color", "percent", "css"),
    [
        ("#ffffff", 7, "rgba(255, 255, 255, 0.07)"),
        ("#2c64d2", 55.5, "rgba(44, 100, 210, 0.56)"),
        ("#000000", 150, "rgba(0, 0, 0, 1.00)"),
        ("#000000", -5, "rgba(0, 0, 0, 0.00)"),
    ],
)
def test_css_rgba_from_hex(color: str, percent: float, css: str) -> None:
    assert css_rgba(color, percent) == css


@pytest.mark.parametrize("color", ["", "#fff", "white"])
def test_css_rgba_refuses_non_hex(color: str) -> None:
    with pytest.raises(ValueError):
        css_rgba(color, 50)


@pytest.mark.parametrize(
    ("raw", "normalized"),
    [("#ABCDEF", "#abcdef"), ("#000000", "#000000"), ("#ffffff", "#ffffff")],
)
def test_normalize_hex_accepts_six_digits(raw: str, normalized: str) -> None:
    assert normalize_hex(raw) == normalized


@pytest.mark.parametrize("raw", ["fff", "#fff", "#gggggg", "#1234567", "", None])
def test_normalize_hex_rejects_noncanonical_colors(raw: object) -> None:
    with pytest.raises(ValueError, match="invalid color"):
        normalize_hex(raw)  # type: ignore[arg-type]


def test_conversions_and_luma_match_legacy() -> None:
    assert hex_to_rgb("#3584e4") == (53, 132, 228)
    assert is_dark("#242424") is True
    assert is_dark("#efefef") is False


def test_mix_endpoints_and_derivations() -> None:
    assert mix("#ffffff", "#000000", 0) == "#000000"
    assert mix("#ffffff", "#000000", 100) == "#ffffff"
    assert lighten("#000000", 50) == "#7f7f7f"
    assert darken("#ffffff", 50) == "#7f7f7f"


@pytest.mark.parametrize("weight", [-1, 101, True])
def test_mix_rejects_invalid_weights(weight: int) -> None:
    with pytest.raises(ValueError, match="weight"):
        mix("#ffffff", "#000000", weight)


def test_composite_and_contrast_use_rendered_colors() -> None:
    assert composite("#ffffff", "#000000", 50) == "#7f7f7f"
    assert contrast_ratio("#ffffff", "#000000") == pytest.approx(21.0)
    assert contrast_ratio("#777777", "#ffffff") == pytest.approx(4.478, abs=0.001)


def test_semantic_pair_minimally_darkens_accent() -> None:
    foreground, background = resolve_semantic_pair("#ffffff", "#3584e4")

    assert foreground == "#ffffff"
    assert background == "#2f76cd"
    assert contrast_ratio(foreground, background) >= 4.5


def test_semantic_pair_changes_foreground_last() -> None:
    foreground, background = resolve_semantic_pair("#777777", "#777777", max_background_mix=0)

    assert background == "#777777"
    assert foreground == "#000000"
    assert contrast_ratio(foreground, background) >= 4.5


def test_semantic_pair_supports_disabled_text_floor() -> None:
    foreground, background = resolve_semantic_pair("#777777", "#888888", minimum=3.0)

    assert contrast_ratio(foreground, background) >= 3.0


@pytest.mark.parametrize("surface", ["#ffffff", "#fafafb", "#222226", "#1d1d20"])
def test_contrast_edge_reaches_non_text_floor(surface: str) -> None:
    edge = nearest_contrast_edge(surface)

    assert contrast_ratio(edge, surface) >= 3.0


def test_legible_text_keeps_readable_color() -> None:
    assert legible_text("#3c3836", "#fbf1c7", "#f9f5d7") == "#3c3836"


def test_legible_text_nudges_a_near_miss() -> None:
    """The difference from `resolve_semantic_pair`, and the whole reason this exists.

    Tokyo Night Day's popover text was #3760bf on #dfe0e5 (4.44:1, sixty
    thousandths short), and the pair resolver answered #000000, because it may
    only move the *background* and a near-white plane has no headroom. A menu
    then rendered in a color the palette does not contain, beside a card whose
    text was still the blue. One percent of the same blue clears the floor.
    """
    nudged = legible_text("#3760bf", "#dfe0e5")

    assert nudged != "#000000"
    assert contrast_ratio(nudged, "#dfe0e5") >= 4.5
    assert resolve_semantic_pair("#3760bf", "#dfe0e5", max_background_mix=0)[0] == "#000000"


def test_legible_text_moves_toward_open_end() -> None:
    """Dark text on a light plane, light text on a dark one, decided by the plane."""
    on_light = legible_text("#8da101", "#fafafa")
    on_dark = legible_text("#4b6c95", "#1e1e2e")

    assert is_dark(on_light) and not is_dark("#8da101")
    assert contrast_ratio(on_light, "#fafafa") >= 4.5
    assert contrast_ratio(on_dark, "#1e1e2e") >= 4.5


def test_legible_text_satisfies_every_surface() -> None:
    """Solarized Light's ink: it clears its window but not the plane its cards use."""
    planes = ("#fdf6e3", "#eee8d5")
    assert contrast_ratio("#657b83", planes[1]) < 4.5

    ink = legible_text("#657b83", *planes)

    assert all(contrast_ratio(ink, plane) >= 4.5 for plane in planes)


def test_legible_text_requires_a_surface() -> None:
    with pytest.raises(ValueError, match="at least one background"):
        legible_text("#000000")


def test_lightness_moves_keep_the_hue() -> None:
    moved = with_cie_lightness("#282a36", 97, 100)

    lightness, a_axis, b_axis = cie_lab(moved)
    _, source_a, source_b = cie_lab("#282a36")
    assert abs(lightness - 97) < 0.5
    assert abs(math.atan2(b_axis, a_axis) - math.atan2(source_b, source_a)) < 0.1
    assert with_cie_lightness("#282a36", 140, 100) == "#ffffff"


# CSS Color 4, section "OkLCh": sRGB blue and yellow.
@pytest.mark.parametrize(
    ("color", "expected"),
    [("#0000ff", (0.452, 0.313, 264.1)), ("#ffff00", (0.968, 0.211, 109.8))],
)
def test_oklch_matches_css_color_4(color: str, expected: tuple[float, float, float]) -> None:
    lightness, chroma, hue = oklch(color)
    assert lightness == pytest.approx(expected[0], abs=0.0005)
    assert chroma == pytest.approx(expected[1], abs=0.0005)
    assert hue == pytest.approx(expected[2], abs=0.05)


def test_oklch_tones_round_trip() -> None:
    for red, green, blue in itertools.product(range(0, 256, 17), repeat=3):
        color = f"#{red:02x}{green:02x}{blue:02x}"
        lightness, chroma, hue = oklch(color)
        assert oklch_tone(hue, chroma, lightness * 100) == color


def test_oklch_tone_clamps_chroma_to_srgb() -> None:
    lightness, chroma, hue = oklch(oklch_tone(152, 1.0, 90))
    assert lightness == pytest.approx(0.90, abs=0.005)
    assert hue == pytest.approx(152, abs=1)
    # One step more chroma leaves sRGB.
    assert oklch_tone(152, chroma + 0.01, 90) == oklch_tone(152, chroma, 90)


# The pairs of apca-w3's own test suite (test/index.js): text, background, Lc.
@pytest.mark.parametrize(
    ("text", "background", "lc"),
    [
        ("#888888", "#ffffff", 63.056469930209424),
        ("#ffffff", "#888888", -68.54146436644962),
        ("#000000", "#aaaaaa", 58.146262578561334),
        ("#aaaaaa", "#000000", -56.24113336839742),
        ("#112233", "#ddeeff", 91.66830811481631),
        ("#ddeeff", "#112233", -93.06770049484275),
        ("#112233", "#444444", 8.32326136957393),
        ("#444444", "#112233", -7.526878460278154),
    ],
)
def test_apca_matches_apca_w3(text: str, background: str, lc: float) -> None:
    assert apca_contrast(text, background) == pytest.approx(lc, abs=1e-9)
