import pytest
from bigstyle.color_math import contrast_ratio, mix
from bigstyle.depth import DepthPreferences, Look, derive_depth_tokens
from bigstyle.gtk import generate_gtk4_css
from bigstyle.model import AppearanceProfile, ColorRole, ThemeVariant
from bigstyle.palette import BANNER_INK, CHROME_BANNER
from bigstyle.presets import COLOR_PRESETS, LIGHT_COLOR_PRESETS

_PROFILES = [
    *(AppearanceProfile.defaults(variant) for variant in ThemeVariant),
    *(preset.profile() for preset in (*COLOR_PRESETS, *LIGHT_COLOR_PRESETS)),
]


@pytest.mark.parametrize("profile", _PROFILES, ids=lambda profile: profile.name)
@pytest.mark.parametrize("look", [Look.FLAT, Look.SOFT])
def test_banner_text_stays_legible(profile: AppearanceProfile, look: Look) -> None:
    """The bar's text on the banner's step darker tone still clears 4.5:1."""
    ink = profile.color(ColorRole.HEADERBAR_FG)
    tokens = derive_depth_tokens(profile, DepthPreferences(look=look))
    bar = tokens.tools_surface if tokens.enabled else profile.color(ColorRole.HEADERBAR_BG)
    banner = mix(ink, bar, BANNER_INK)
    assert contrast_ratio(ink, banner) >= 4.5, (ink, banner)


def test_gtk4_sheet_carries_the_banner() -> None:
    assert CHROME_BANNER in generate_gtk4_css(AppearanceProfile.defaults(ThemeVariant.LIGHT))
