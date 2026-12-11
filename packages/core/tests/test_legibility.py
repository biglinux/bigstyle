import re

import pytest
from bigstyle.color_math import contrast_ratio, mix
from bigstyle.depth import DepthPreferences, Layout, Look, derive_depth_tokens
from bigstyle.gtk import generate_gtk4_css
from bigstyle.layout import panel_tokens
from bigstyle.model import TEXT_CONTRAST_FLOOR, ColorRole
from bigstyle.presets import COLOR_PRESETS, LIGHT_COLOR_PRESETS, ColorPreset

_PRESETS = [*LIGHT_COLOR_PRESETS, *COLOR_PRESETS]


def _value(css: str, name: str) -> str:
    return re.findall(rf"{name}:\s*([^;]+);", css)[-1].strip()


@pytest.mark.parametrize("layout", list(Layout))
@pytest.mark.parametrize("preset", _PRESETS, ids=lambda preset: preset.name)
def test_dim_text_reads_on_painted_planes(preset: ColorPreset, layout: Layout) -> None:
    # Secondary text lies on the path bar's well and on a layout's plane too.
    profile = preset.profile()
    depth = DepthPreferences(look=Look.SOFT, layout=layout)
    css = generate_gtk4_css(profile, depth)
    dim = int(_value(css, "--dim-opacity").rstrip("%"))
    tokens = derive_depth_tokens(profile, depth)
    header = profile.color(ColorRole.HEADERBAR_FG)
    pairs = [(header, tokens.tools_inset_surface), (header, tokens.tools_surface)]
    panels = panel_tokens(profile, depth)
    if panels is not None:
        pairs.append((_value(css, "--headerbar-fg-color"), panels.plane))
    for ink, plane in pairs:
        assert contrast_ratio(ink, plane) >= TEXT_CONTRAST_FLOOR, (ink, plane)
        assert contrast_ratio(mix(ink, plane, dim), plane) >= TEXT_CONTRAST_FLOOR, (ink, plane)


@pytest.mark.parametrize("look", [Look.SOFT, Look.GLAZED])
@pytest.mark.parametrize("preset", _PRESETS, ids=lambda preset: preset.name)
def test_checked_button_label_stays_legible(preset: ColorPreset, look: Look) -> None:
    # Pressing pulls the face toward the label; a light label must still read.
    profile = preset.profile()
    css = generate_gtk4_css(profile, DepthPreferences(look=look))
    face = _value(css, "--bigstyle-depth-control-inset-surface")
    label = profile.color(ColorRole.BUTTON_FG)
    assert contrast_ratio(label, face) >= TEXT_CONTRAST_FLOOR, (label, face)


@pytest.mark.parametrize("preset", _PRESETS, ids=lambda preset: preset.name)
def test_accent_focus_ring_reads_on_fill(preset: ColorPreset) -> None:
    profile = preset.profile()
    css = generate_gtk4_css(profile, DepthPreferences(look=Look.SOFT))
    ring = _value(css, "--bigstyle-depth-accent-focus")
    assert contrast_ratio(ring, profile.color(ColorRole.ACCENT_BG)) >= 3.0
