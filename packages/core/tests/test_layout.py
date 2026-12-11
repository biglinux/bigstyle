import pytest
from bigstyle.color_math import perceptual_lightness
from bigstyle.depth import DepthPreferences, Layout
from bigstyle.layout import panel_tokens
from bigstyle.presets import COLOR_PRESETS, ColorPreset


@pytest.mark.parametrize("preset", COLOR_PRESETS, ids=lambda preset: preset.name)
def test_floating_plane_sits_under_both_cards(preset: ColorPreset) -> None:
    panels = panel_tokens(preset.profile(), DepthPreferences(layout=Layout.FLOATING))
    assert panels is not None
    plane = perceptual_lightness(panels.plane)
    lighter = min(perceptual_lightness(panels.sidebar), perceptual_lightness(panels.view))
    # The plane steps 7 L* under the lighter card.
    assert lighter - plane >= 6.5, (panels.plane, panels.sidebar, panels.view)
