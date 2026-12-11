"""Pure color validation and derivation for BigStyle."""

import math
import re
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from functools import lru_cache

_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


@lru_cache(maxsize=16384, typed=True)
def normalize_hex(value: str) -> str:
    """Return a normalized six-digit color or raise ``ValueError``."""
    if not isinstance(value, str) or not _HEX_COLOR.fullmatch(value):
        raise ValueError(f"invalid color: {value!r}")
    return value.lower()


@lru_cache(maxsize=16384, typed=True)
def hex_to_rgb(value: str) -> tuple[int, int, int]:
    """Convert a validated ``#rrggbb`` color to integer channels."""
    color = normalize_hex(value)
    return (
        int(color[1:3], 16),
        int(color[3:5], 16),
        int(color[5:7], 16),
    )


@lru_cache(maxsize=16384, typed=True)
def rgb_to_hex(red: int, green: int, blue: int) -> str:
    """Convert integer channels to ``#rrggbb`` after range validation."""
    channels = (red, green, blue)
    if any(
        isinstance(channel, bool) or not isinstance(channel, int) or not 0 <= channel <= 255
        for channel in channels
    ):
        raise ValueError(f"RGB channels must be integers from 0 to 255: {channels!r}")
    return f"#{red:02x}{green:02x}{blue:02x}"


def gtk_alpha(color: str, percent: int) -> str:
    """Return a GTK CSS color, a hex or a ``@name``, at `percent` opacity."""
    return color if percent == 100 else f"alpha({color}, {percent / 100:.2f})"


def bar_layer(color: str, opacity: int, plane: str, plane_opacity: int) -> str:
    """Return the paint that shows `color` at `opacity` over the window plane.

    A bar lies on the translucent window plane (`window_plane_css`), and its
    own alpha over it lets through only the product of both: two 70% layers
    show 9% of the desktop. The bar paints what the plane lacks, so it can be
    no more see-through than the window.
    """
    if opacity == 100 or plane_opacity == 100:
        return color
    if opacity <= plane_opacity:
        return "transparent"
    alpha = (opacity - plane_opacity) / (100 - plane_opacity)
    under = (1 - alpha) * plane_opacity / 100
    channels = (
        round(min(255, max(0, (opacity / 100 * own - under * behind) / alpha)))
        for own, behind in zip(hex_to_rgb(color), hex_to_rgb(plane), strict=True)
    )
    return gtk_alpha(rgb_to_hex(*channels), round(alpha * 100))


def rgb_to_kde(value: str) -> str:
    """Convert a hex color to KDE's comma-separated RGB representation."""
    return ",".join(str(channel) for channel in hex_to_rgb(value))


def css_rgba(value: str, percent: float) -> str:
    """Return a hex color at `percent` opacity as CSS `rgba()`, the percent held to 0..100."""
    red, green, blue = hex_to_rgb(value)
    return f"rgba({red}, {green}, {blue}, {max(0, min(100, percent)) / 100:.2f})"


def is_dark(value: str) -> bool:
    """Return whether perceptual integer luma is below 128."""
    red, green, blue = hex_to_rgb(value)
    return (299 * red + 587 * green + 114 * blue) // 1000 < 128


@lru_cache(maxsize=8192, typed=True)
def mix(foreground: str, background: str, weight: int) -> str:
    """Mix foreground into background with a foreground weight from 0 to 100."""
    if isinstance(weight, bool) or not 0 <= weight <= 100:
        raise ValueError(f"weight must be from 0 to 100: {weight!r}")
    foreground_rgb = hex_to_rgb(foreground)
    background_rgb = hex_to_rgb(background)
    inverse = 100 - weight
    channels = tuple(
        (front * weight + back * inverse) // 100
        for front, back in zip(foreground_rgb, background_rgb, strict=True)
    )
    return rgb_to_hex(*channels)


def mix_toward(foreground: str, background: str, weight: int, toward: str) -> str:
    """Mix as `mix` does, each channel rounded toward the one of `toward`.

    Renderers round the exact mix either way (GSK's GL renderer to the nearest
    channel, Cairo down), so text held against this fill reads however it is drawn.
    """
    if isinstance(weight, bool) or not 0 <= weight <= 100:
        raise ValueError(f"weight must be from 0 to 100: {weight!r}")
    channels = []
    for front, back, near in zip(
        hex_to_rgb(foreground), hex_to_rgb(background), hex_to_rgb(toward), strict=True
    ):
        exact = front * weight + back * (100 - weight)
        channels.append(-(-exact // 100) if near * 100 > exact else exact // 100)
    return rgb_to_hex(*channels)


def lighten(value: str, amount: int) -> str:
    """Mix a color with white."""
    return mix("#ffffff", value, amount)


def darken(value: str, amount: int) -> str:
    """Mix a color with black."""
    return mix("#000000", value, amount)


def composite(foreground: str, background: str, opacity: int) -> str:
    """Composite an opaque foreground color over a background by percentage."""
    if type(opacity) is not int or not 0 <= opacity <= 100:
        raise ValueError(f"opacity must be from 0 to 100: {opacity!r}")
    return mix(foreground, background, opacity)


def _linear_channel(channel: int) -> float:
    normalized = channel / 255
    if normalized <= 0.04045:
        return normalized / 12.92
    return ((normalized + 0.055) / 1.055) ** 2.4


@lru_cache(maxsize=16384, typed=True)
def lightness(value: str) -> float:
    """Return HSL lightness."""
    channels = [channel / 255 for channel in hex_to_rgb(value)]
    return (max(channels) + min(channels)) / 2


# Contrast searches ask the same few colors thousands of times.
@lru_cache(maxsize=4096, typed=True)
def relative_luminance(value: str) -> float:
    """Return WCAG relative luminance for an opaque color."""
    red, green, blue = (_linear_channel(channel) for channel in hex_to_rgb(value))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


# D65, the white point sRGB is defined against.
_WHITE_POINT = (0.95047, 1.0, 1.08883)


@lru_cache(maxsize=4096, typed=True)
def cie_lab(value: str) -> tuple[float, float, float]:
    red, green, blue = (_linear_channel(channel) for channel in hex_to_rgb(value))
    x = (0.4124 * red + 0.3576 * green + 0.1805 * blue) / _WHITE_POINT[0]
    y = (0.2126 * red + 0.7152 * green + 0.0722 * blue) / _WHITE_POINT[1]
    z = (0.0193 * red + 0.1192 * green + 0.9505 * blue) / _WHITE_POINT[2]

    def transfer(component: float) -> float:
        # The linear segment near zero is what keeps L* finite and well behaved
        # on the near-black planes several presets use.
        return component ** (1 / 3) if component > 216 / 24389 else (841 / 108) * component + 4 / 29

    fx, fy, fz = (transfer(component) for component in (x, y, z))
    return (116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz))


@lru_cache(maxsize=16384, typed=True)
def perceptual_lightness(value: str) -> float:
    """Return CIE L*, an evenly spaced 0-100 lightness.

    Every elevation step is measured in it: relative luminance compresses at
    the dark end, and HSL lightness ignores how bright each channel looks.
    """
    return cie_lab(value)[0]


@lru_cache(maxsize=16384, typed=True)
def chroma(value: str) -> float:
    """Return CIE C*, how far a color sits from the neutral axis."""
    _, a_axis, b_axis = cie_lab(value)
    return (a_axis**2 + b_axis**2) ** 0.5


def _first_weight(weights: range, overlay: str, passes: Callable[[int], bool]) -> int:
    """The first of `weights` that `passes`, else 100.

    White or black moves every channel the same way, so what is measured grows
    with the weight and bisection finds the first; any other overlay can turn
    back and is walked in order.
    """
    if normalize_hex(overlay) in ("#ffffff", "#000000"):
        first = bisect_left(weights, True, key=passes)
        return weights[first] if first < len(weights) else 100
    return next((weight for weight in weights if passes(weight)), 100)


@lru_cache(maxsize=16384, typed=True)
def identifying_edge_alpha(overlay: str, face: str, minimum: float = 3.0) -> int:
    """Return the weight `overlay` needs on `face` to clear `minimum` against it.

    WCAG 2.2 SC 1.4.11: a component's boundary clears 3:1 against its
    surroundings. The edge is painted as translucent white or black, so the
    answer is a weight rather than a tone.
    """
    return _first_weight(
        range(1, 101),
        overlay,
        lambda weight: contrast_ratio(mix(overlay, face, weight), face) >= minimum,
    )


@lru_cache(maxsize=16384, typed=True)
def overlay_weight_for_shift(overlay: str, face: str, delta: float) -> int:
    """Return the weight of `overlay` on `face` that moves it `delta` L*.

    White lifts a dark plane far more per point of alpha than a light one, so
    the weight is derived per plane.
    """
    face = normalize_hex(face)
    target = abs(delta)
    start = perceptual_lightness(face)
    return _first_weight(
        range(101),
        overlay,
        lambda weight: abs(perceptual_lightness(mix(overlay, face, weight)) - start) >= target,
    )


@lru_cache(maxsize=16384, typed=True)
def shift_lightness(value: str, delta: float) -> str:
    """Return the tone nearest `delta` L* away from `value`, within sRGB."""
    value = normalize_hex(value)
    if not delta:
        return value
    target = perceptual_lightness(value) + delta
    toward = "#ffffff" if delta > 0 else "#000000"

    # L* moves one way as the weight grows, so the nearest tone is beside the
    # first weight that reaches the target; equal L* means the same color.
    def reached(weight: int) -> bool:
        lightness = perceptual_lightness(mix(toward, value, weight))
        return lightness >= target if delta > 0 else lightness <= target

    first = bisect_left(range(101), True, key=reached)
    candidates = [mix(toward, value, weight) for weight in (first - 1, first) if 0 <= weight <= 100]
    return min(candidates, key=lambda candidate: abs(perceptual_lightness(candidate) - target))


def _lab_to_hex(lightness: float, a_axis: float, b_axis: float) -> str | None:
    """Return the sRGB color at CIE L*a*b*, or None outside the gamut."""

    def inverse(component: float) -> float:
        return component**3 if component > 6 / 29 else (108 / 841) * (component - 4 / 29)

    fy = (lightness + 16) / 116
    x, y, z = (
        inverse(fy + a_axis / 500) * _WHITE_POINT[0],
        inverse(fy) * _WHITE_POINT[1],
        inverse(fy - b_axis / 200) * _WHITE_POINT[2],
    )
    linear = (
        3.2406 * x - 1.5372 * y - 0.4986 * z,
        -0.9689 * x + 1.8758 * y + 0.0415 * z,
        0.0557 * x - 0.2040 * y + 1.0570 * z,
    )
    if any(channel < -0.001 or channel > 1.001 for channel in linear):
        return None
    encoded = (
        12.92 * channel if channel <= 0.0031308 else 1.055 * channel ** (1 / 2.4) - 0.055
        for channel in (min(1.0, max(0.0, channel)) for channel in linear)
    )
    return rgb_to_hex(*(round(channel * 255) for channel in encoded))


def shadow_tone(plane: str) -> str:
    """Return the color a shadow on `plane` is cast in: the plane's own hue, deep.

    A shadow in the plane's hue reads as less light on that plane; grey or black
    reads as dirt on any tinted one. The tone stays at least 15 L* below the
    plane so a dark plane still shows it, and its chroma grows with the plane's.
    """
    plane_lightness = perceptual_lightness(plane)
    depth = max(2.0, min(18.0, plane_lightness - 15.0))
    tone_chroma = min(16.0, chroma(plane) * 3)
    _, a_axis, b_axis = cie_lab(normalize_hex(plane))
    current = (a_axis**2 + b_axis**2) ** 0.5
    if current < 0.5:
        return with_cie_lightness(plane, depth, 0.0)
    scale = tone_chroma / current
    found = _lab_to_hex(depth, a_axis * scale, b_axis * scale)
    return found if found is not None else with_cie_lightness(plane, depth, tone_chroma)


@lru_cache(maxsize=4096, typed=True)
def with_cie_lightness(value: str, lightness: float, max_chroma: float) -> str:
    """Return `value` moved to L* `lightness`, its hue kept and its C* at most `max_chroma`.

    L* stops at black and white; chroma gives way first where the hue cannot
    reach that lightness in sRGB.
    """
    lightness = min(100.0, max(0.0, lightness))
    _, a_axis, b_axis = cie_lab(normalize_hex(value))
    current = (a_axis**2 + b_axis**2) ** 0.5
    scale = min(1.0, max_chroma / current) if current else 0.0
    while scale > 0:
        found = _lab_to_hex(lightness, a_axis * scale, b_axis * scale)
        if found is not None:
            return found
        scale = max(0.0, scale - 0.05)
    neutral = _lab_to_hex(lightness, 0.0, 0.0)
    assert neutral is not None, "every L* from 0 to 100 has a grey in sRGB"
    return neutral


@lru_cache(maxsize=16384, typed=True)
def contrast_ratio(foreground: str, background: str) -> float:
    """Return the WCAG contrast ratio between two opaque colors."""
    lighter, darker = sorted(
        (relative_luminance(foreground), relative_luminance(background)),
        reverse=True,
    )
    return (lighter + 0.05) / (darker + 0.05)


# APCA-W3 0.0.98G-4g, the constants of https://github.com/Myndex/apca-w3
# (src/apca-w3.js): screen luminance with a plain 2.4 power, a soft clamp near
# black, and separate exponents for dark-on-light and light-on-dark.
_APCA_COEFFICIENTS = (0.2126729, 0.7151522, 0.0721750)
_APCA_BLACK_THRESHOLD, _APCA_BLACK_CLAMP = 0.022, 1.414
_APCA_NORMAL = (0.56, 0.57)  # background, text exponents
_APCA_REVERSE = (0.65, 0.62)
_APCA_SCALE, _APCA_OFFSET, _APCA_LOW_CLIP, _APCA_MIN_DELTA = 1.14, 0.027, 0.1, 0.0005


def _apca_luminance(value: str) -> float:
    luminance = sum(
        weight * (channel / 255) ** 2.4
        for weight, channel in zip(_APCA_COEFFICIENTS, hex_to_rgb(value), strict=True)
    )
    if luminance < _APCA_BLACK_THRESHOLD:
        luminance += (_APCA_BLACK_THRESHOLD - luminance) ** _APCA_BLACK_CLAMP
    return luminance


@lru_cache(maxsize=16384, typed=True)
def apca_contrast(text: str, background: str) -> float:
    """Return APCA lightness contrast Lc of `text` on `background`: negative for light on dark."""
    text_y, background_y = _apca_luminance(text), _apca_luminance(background)
    if abs(background_y - text_y) < _APCA_MIN_DELTA:
        return 0.0
    if background_y > text_y:
        contrast = (background_y ** _APCA_NORMAL[0] - text_y ** _APCA_NORMAL[1]) * _APCA_SCALE
        return 0.0 if contrast < _APCA_LOW_CLIP else (contrast - _APCA_OFFSET) * 100
    contrast = (background_y ** _APCA_REVERSE[0] - text_y ** _APCA_REVERSE[1]) * _APCA_SCALE
    return 0.0 if contrast > -_APCA_LOW_CLIP else (contrast + _APCA_OFFSET) * 100


def _validate_contrast_request(minimum: float, max_mix: int) -> None:
    if isinstance(minimum, bool) or not 1 < minimum <= 21:
        raise ValueError(f"minimum contrast must be greater than 1 and at most 21: {minimum!r}")
    if type(max_mix) is not int or not 0 <= max_mix <= 100:
        raise ValueError(f"maximum mix must be from 0 to 100: {max_mix!r}")


def _first_passing_mix(
    foreground: str,
    background: str,
    minimum: float,
    max_mix: int,
) -> str | None:
    background_luminance = relative_luminance(background)
    for weight in range(1, max_mix + 1):
        passing = [
            candidate
            for candidate in (
                mix("#000000", background, weight),
                mix("#ffffff", background, weight),
            )
            if contrast_ratio(foreground, candidate) >= minimum
        ]
        if passing:
            return min(
                passing,
                key=lambda candidate: (
                    abs(relative_luminance(candidate) - background_luminance),
                    -contrast_ratio(foreground, candidate),
                    candidate,
                ),
            )
    return None


def resolve_semantic_pair(
    foreground: str,
    background: str,
    minimum: float = 4.5,
    max_background_mix: int = 12,
) -> tuple[str, str]:
    """Return the nearest deterministic foreground/background pair that passes."""
    foreground = normalize_hex(foreground)
    background = normalize_hex(background)
    _validate_contrast_request(minimum, max_background_mix)
    if contrast_ratio(foreground, background) >= minimum:
        return foreground, background
    adjusted = _first_passing_mix(
        foreground,
        background,
        minimum,
        max_background_mix,
    )
    if adjusted is not None:
        return foreground, adjusted
    replacement = max(
        ("#000000", "#ffffff"),
        key=lambda candidate: (contrast_ratio(candidate, background), candidate),
    )
    return replacement, background


def legible_text(foreground: str, *backgrounds: str, minimum: float = 4.5) -> str:
    """Return `foreground` moved the least it can to be readable on every background.

    The color walks toward black or white along its own axis, darker first
    when any plane is light, and stops at the first step that clears `minimum`
    everywhere. Unlike `resolve_semantic_pair`, the color stays recognizably
    the same; pure black or white comes back only when no step clears.
    """
    foreground = normalize_hex(foreground)
    planes = [normalize_hex(background) for background in backgrounds]
    if not planes:
        raise ValueError("at least one background is required")
    _validate_contrast_request(minimum, 100)
    nearer = "#000000" if any(not is_dark(plane) for plane in planes) else "#ffffff"
    edges = (nearer, "#ffffff" if nearer == "#000000" else "#000000")
    # contrast_ratio's own arithmetic. The plane nearest in luminance on each
    # side of a candidate clears it least, so it clears every plane once those
    # two do: building the palette library runs this walk thousands of times,
    # over two dozen planes each.
    lights = sorted(relative_luminance(plane) + 0.05 for plane in planes)
    for target in edges:
        for share in range(100, -1, -1):
            candidate = mix(foreground, target, share)
            light = relative_luminance(candidate) + 0.05
            above = bisect_right(lights, light)
            if (above == 0 or light / lights[above - 1] >= minimum) and (
                above == len(lights) or lights[above] / light >= minimum
            ):
                return candidate
    return max(edges, key=lambda edge: min(contrast_ratio(edge, plane) for plane in planes))


def nearest_contrast_edge(surface: str, minimum: float = 3.0) -> str:
    """Return the smallest opaque black/white mix that identifies a surface edge."""
    surface = normalize_hex(surface)
    _validate_contrast_request(minimum, 100)
    edge = _first_passing_mix(surface, surface, minimum, 100)
    if edge is None:  # Black or white always passes for a valid WCAG ratio.
        raise RuntimeError("no accessible edge color exists")
    return edge


def _oklch(value: str) -> tuple[float, float, float]:
    red, green, blue = (_linear_channel(channel) for channel in hex_to_rgb(value))
    long_cone = (0.4122214708 * red + 0.5363325363 * green + 0.0514459929 * blue) ** (1 / 3)
    medium = (0.2119034982 * red + 0.6806995451 * green + 0.1073969566 * blue) ** (1 / 3)
    short = (0.0883024619 * red + 0.2817188376 * green + 0.6299787005 * blue) ** (1 / 3)
    lightness = 0.2104542553 * long_cone + 0.7936177850 * medium - 0.0040720468 * short
    a_axis = 1.9779984951 * long_cone - 2.4285922050 * medium + 0.4505937099 * short
    b_axis = 0.0259040371 * long_cone + 0.7827717662 * medium - 0.8086757660 * short
    return lightness, (a_axis**2 + b_axis**2) ** 0.5, math.atan2(b_axis, a_axis)


def _oklch_to_hex(lightness: float, chroma_: float, hue: float) -> str | None:
    a_axis, b_axis = chroma_ * math.cos(hue), chroma_ * math.sin(hue)
    long_cone = (lightness + 0.3963377774 * a_axis + 0.2158037573 * b_axis) ** 3
    medium = (lightness - 0.1055613458 * a_axis - 0.0638541728 * b_axis) ** 3
    short = (lightness - 0.0894841775 * a_axis - 1.2914855480 * b_axis) ** 3
    linear = (
        4.0767416621 * long_cone - 3.3077115913 * medium + 0.2309699292 * short,
        -1.2684380046 * long_cone + 2.6097574011 * medium - 0.3413193965 * short,
        -0.0041960863 * long_cone - 0.7034186147 * medium + 1.7076147010 * short,
    )
    if any(channel < -0.0001 or channel > 1.0001 for channel in linear):
        return None
    encoded = (
        12.92 * channel if channel <= 0.0031308 else 1.055 * channel ** (1 / 2.4) - 0.055
        for channel in (min(1.0, max(0.0, channel)) for channel in linear)
    )
    return rgb_to_hex(*(round(channel * 255) for channel in encoded))


def oklch(value: str) -> tuple[float, float, float]:
    """Return OKLCH lightness (0-1), chroma and hue in degrees."""
    lightness, chroma_, hue = _oklch(normalize_hex(value))
    return lightness, chroma_, math.degrees(hue) % 360


@lru_cache(maxsize=4096)
def oklch_tone(hue: float, chroma_: float, tone: float) -> str:
    """Return tone `tone` (OKLCH lightness x 100) at `hue` degrees.

    Its chroma is `chroma_`, or the most sRGB holds at that tone and hue.
    """
    lightness, radians = min(1.0, max(0.0, tone / 100)), math.radians(hue)
    found = _oklch_to_hex(lightness, chroma_, radians)
    if found is not None:
        return found
    # The gamut at one lightness and hue is a chroma interval from zero.
    inside, outside = 0.0, chroma_
    for _ in range(24):
        middle = (inside + outside) / 2
        if _oklch_to_hex(lightness, middle, radians) is None:
            outside = middle
        else:
            inside = middle
    found = _oklch_to_hex(lightness, inside, radians)
    assert found is not None, "every OKLCH lightness has a grey in sRGB"
    return found


@lru_cache(maxsize=4096, typed=True)
def with_oklch_lightness(value: str, lightness: float, max_chroma: float = 0.4) -> str:
    """Return `value` at OKLCH `lightness`, its hue kept and its chroma at most its own.

    OKLCH keeps a blue blue as it lightens, where CIE L*a*b* turns it violet.
    """
    _, source_chroma, hue = _oklch(normalize_hex(value))
    source_chroma = min(source_chroma, max_chroma)
    lightness = min(1.0, max(0.0, lightness))
    for step in range(100, -1, -1):
        found = _oklch_to_hex(lightness, source_chroma * step / 100, hue)
        if found is not None:
            return found
    raise AssertionError("every OKLCH lightness has a grey in sRGB")


def legible_tone(value: str, *backgrounds: str, minimum: float = 4.5, lighter: bool) -> str:
    """Return the tone of `value`, moved the least in OKLCH lightness, that clears `minimum`."""
    value = normalize_hex(value)
    start = _oklch(value)[0]
    stop = 1.0 if lighter else 0.0
    for step in range(101):
        candidate = with_oklch_lightness(value, start + (stop - start) * step / 100)
        if all(contrast_ratio(candidate, plane) >= minimum for plane in backgrounds):
            return candidate
    return "#ffffff" if lighter else "#000000"
