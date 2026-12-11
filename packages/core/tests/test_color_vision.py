"""The default themes keep success, warning and danger apart for color-blind eyes.

Each color is passed through Machado, Oliveira and Fernandes' (2009)
simulation of full protanopia, deuteranopia and tritanopia, in linear light,
and the pairs must stay at least 15 apart in CIELAB: a difference seen at a
glance on a button or a banner, not only side by side. Simulation belongs in
this test only; the desktop corrects with its display filters.
"""

import pytest
from bigstyle.color_math import cie_lab, hex_to_rgb
from bigstyle.model import AppearanceProfile, ColorRole, ThemeVariant

_SIMULATIONS = {
    "protanopia": (
        (0.152286, 1.052583, -0.204868),
        (0.114503, 0.786281, 0.099216),
        (-0.003882, -0.048116, 1.051998),
    ),
    "deuteranopia": (
        (0.367322, 0.860646, -0.227968),
        (0.280085, 0.672501, 0.047413),
        (-0.011820, 0.042940, 0.968881),
    ),
    "tritanopia": (
        (1.255528, -0.076749, -0.178779),
        (-0.078411, 0.930809, 0.147602),
        (0.004733, 0.691367, 0.303900),
    ),
}
_PAIRS = (
    (ColorRole.SUCCESS_BG, ColorRole.DESTRUCTIVE_BG),
    (ColorRole.WARNING_BG, ColorRole.DESTRUCTIVE_BG),
    (ColorRole.SUCCESS_BG, ColorRole.WARNING_BG),
)
_APART = 15.0


def _simulated(color: str, matrix: tuple[tuple[float, ...], ...]) -> str:
    def linear(channel: int) -> float:
        value = channel / 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    def encoded(value: float) -> int:
        value = min(1.0, max(0.0, value))
        value = 12.92 * value if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055
        return round(value * 255)

    rgb = [linear(channel) for channel in hex_to_rgb(color)]
    seen = [
        sum(weight * channel for weight, channel in zip(row, rgb, strict=True)) for row in matrix
    ]
    return "#{:02x}{:02x}{:02x}".format(*(encoded(value) for value in seen))


def _distance(first: str, second: str) -> float:
    return sum((a - b) ** 2 for a, b in zip(cie_lab(first), cie_lab(second), strict=True)) ** 0.5


@pytest.mark.parametrize("variant", list(ThemeVariant))
@pytest.mark.parametrize("deficiency", list(_SIMULATIONS))
def test_default_states_stay_apart(variant: ThemeVariant, deficiency: str) -> None:
    profile = AppearanceProfile.defaults(variant)
    matrix = _SIMULATIONS[deficiency]
    for first, second in _PAIRS:
        seen = _distance(
            _simulated(profile.color(first), matrix), _simulated(profile.color(second), matrix)
        )
        assert seen >= _APART, f"{first.name} and {second.name}: {seen:.1f} apart"


def test_simulation_merges_red_and_green() -> None:
    """A pure red and a green of the same lightness read alike to deuteranopia."""
    red, green = "#d62728", "#7f9f00"
    assert _distance(red, green) > 50
    matrix = _SIMULATIONS["deuteranopia"]
    assert _distance(_simulated(red, matrix), _simulated(green, matrix)) < 15
