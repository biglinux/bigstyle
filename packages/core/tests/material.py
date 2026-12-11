"""Measure one rendered material role so two toolkits can be compared.

GTK and Qt legitimately differ in radius, padding, and antialiasing, so pixel
equality is the wrong contract. The contract is a perceptual one instead: the
same physical role must land on the same plane, point its light the same way,
and place its contact at the same distance. These helpers turn a rendered region
into those numbers.
"""

from collections.abc import Callable
from dataclasses import dataclass

Pixel = tuple[int, int, int]
Sampler = Callable[[int, int], Pixel]

# How far two toolkits may differ on one role: in relative luminance, as a fraction
# of the larger edge amplitude, and in logical pixels.
CENTER_LUMINANCE_TOLERANCE = 0.04
AMPLITUDE_RATIO_TOLERANCE = 0.25
CENTROID_TOLERANCE = 1.0


def relative_luminance(pixel: Pixel) -> float:
    """Return the WCAG relative luminance of one pixel."""

    def channel(value: int) -> float:
        scaled = value / 255
        return scaled / 12.92 if scaled <= 0.04045 else ((scaled + 0.055) / 1.055) ** 2.4

    red, green, blue = pixel[:3]
    return 0.2126 * channel(red) + 0.7152 * channel(green) + 0.0722 * channel(blue)


def _band(sample: Sampler, left: int, right: int, top: int, bottom: int) -> float:
    """Return the median luminance of one band.

    Labels and icons cross the middle of a control, and their glyphs drag a
    mean far enough to invert the measured light direction; a median reports
    the painted surface instead.
    """
    values = sorted(
        relative_luminance(sample(x, y)) for y in range(top, bottom) for x in range(left, right)
    )
    if not values:
        raise ValueError("an empty band cannot be measured")
    return values[len(values) // 2]


def _strongest_row(
    sample: Sampler, left: int, right: int, top: int, bottom: int, center: float
) -> float:
    """Return the row of a band that departs furthest from the center."""
    rows = [_band(sample, left, right, y, y + 1) for y in range(top, bottom)]
    if not rows:
        raise ValueError("an empty band cannot be measured")
    return max(rows, key=lambda value: abs(value - center))


@dataclass(frozen=True, slots=True)
class RoleMeasurement:
    """The perceptual signature of one painted role."""

    center: float
    top_amplitude: float
    bottom_amplitude: float
    wall_signal: float
    cast_signal: float
    contact_depth: float
    contact_centroid: float

    @property
    def direction(self) -> str:
        """Return which way the role reads under an overhead light.

        A raised face is lit along its top edge and occluded along its bottom;
        a cavity is the mirror, dark at the top wall and lit at the bottom. So
        the sign of ``wall_signal`` (bottom minus top) tells the two apart
        wherever the evidence is inside the box, which under skeuomorphic
        geometry is where most of it lives: the edges carry the light and only
        a short contact shadow leaves the control at all.

        Where the outside evidence is the stronger one, the cast decides. The
        face's own top and bottom edges are the same color under the soft
        model, so comparing them reads only the one-pixel boundary line.
        """
        if abs(self.wall_signal) >= abs(self.cast_signal):
            return "inset" if self.wall_signal > 0 else "raised"
        return "raised" if self.cast_signal > 0 else "inset"


def measure_role(
    sample: Sampler,
    *,
    x: int,
    y: int,
    width: int,
    height: int,
    band: int = 3,
    inset: int = 12,
    reach: int = 6,
) -> RoleMeasurement:
    """Measure one role occupying the given logical rectangle."""
    if width <= 2 * inset or height <= 2 * (band + 2):
        raise ValueError("the role is too small to separate its edges from its center")
    left, right = x + inset, x + width - inset
    center = _band(sample, left, right, y + height // 2 - 1, y + height // 2 + 2)

    # Inner relief and outer contact are different claims and must not be mixed:
    # a band straddling the edge reports whichever of the two deviates more, so
    # the relief is measured inside the role and the contact against the parent.
    top = _strongest_row(sample, left, right, y, y + band, center)
    bottom = _strongest_row(sample, left, right, y + height - band, y + height, center)

    parent = _band(sample, left, right, y + height + reach, y + height + reach + 2)

    # The walls of a cavity, measured clear of the drawn boundary. Starting at
    # the role's own first row samples the hairline every control carries and
    # reports it as relief: on a rendered button that read as -0.33 of the
    # face's own luminance, swamping a face that is in fact uniform.
    wall_inset = band - 1
    wall_top = _band(sample, left, right, y + wall_inset, y + wall_inset + band + 1)
    wall_bottom = _band(
        sample, left, right, y + height - wall_inset - band - 1, y + height - wall_inset
    )
    wall_signal = wall_bottom - wall_top

    # The pair a raised role casts onto the plane around it.
    above = _band(sample, left, right, max(0, y - reach + 2), max(1, y - reach + 4))
    below = _band(sample, left, right, y + height + 2, y + height + 4)
    cast_signal = (above - parent) - (below - parent)
    below = [
        (offset, _band(sample, left, right, y + height + offset, y + height + offset + 1))
        for offset in range(reach)
    ]
    weights = [(offset, max(0.0, parent - value)) for offset, value in below]
    total = sum(weight for _offset, weight in weights)
    centroid = sum(offset * weight for offset, weight in weights) / total if total else 0.0
    depth = max(weight for _offset, weight in weights) if weights else 0.0

    return RoleMeasurement(
        center=center,
        top_amplitude=top - center,
        bottom_amplitude=bottom - center,
        wall_signal=wall_signal,
        cast_signal=cast_signal,
        contact_depth=depth,
        contact_centroid=centroid,
    )


@dataclass(frozen=True, slots=True)
class ContactSpread:
    """Where a shadow layer sits and how far it spreads, in logical pixels."""

    centroid: float
    radius: float
    weight: float


def blur_equivalent(with_layer: list[float], without_layer: list[float]) -> ContactSpread:
    """Return the spread of the layer that separates two identical renderings.

    Toolkits expose incompatible blur parameters, so the design compares the
    visible result instead: difference the two renderings, weight each sample by
    how much the layer changed it, and describe that profile by its centroid and
    its second central moment.
    """
    if len(with_layer) != len(without_layer):
        raise ValueError("both cross-sections must cover the same offsets")
    # One 8-bit step is the smallest change a display can show; below that the
    # difference is arithmetic noise rather than a painted layer.
    floor = 1 / 255
    weights = [
        abs(present - absent) if abs(present - absent) >= floor else 0.0
        for present, absent in zip(with_layer, without_layer, strict=True)
    ]
    total = sum(weights)
    if total <= 0:
        return ContactSpread(centroid=0.0, radius=0.0, weight=0.0)
    centroid = sum(offset * weight for offset, weight in enumerate(weights)) / total
    variance = sum(weight * (offset - centroid) ** 2 for offset, weight in enumerate(weights))
    return ContactSpread(centroid=centroid, radius=(variance / total) ** 0.5, weight=total)


def compare(first: RoleMeasurement, second: RoleMeasurement) -> list[str]:
    """Return every way two toolkits disagree about the same role."""
    problems: list[str] = []
    if abs(first.center - second.center) > CENTER_LUMINANCE_TOLERANCE:
        problems.append(
            f"center luminance differs by {abs(first.center - second.center):.3f}"
            f" (limit {CENTER_LUMINANCE_TOLERANCE})"
        )
    if first.direction != second.direction:
        problems.append(f"light direction differs: {first.direction} against {second.direction}")
    for name, left, right in (
        ("top", first.top_amplitude, second.top_amplitude),
        ("bottom", first.bottom_amplitude, second.bottom_amplitude),
    ):
        reference = max(abs(left), abs(right))
        if reference < 0.005:
            continue
        # A sign flip means one toolkit lights that edge and the other shades
        # it; comparing magnitudes alone would call the two equivalent.
        if (left > 0) != (right > 0):
            problems.append(
                f"{name} edge points the opposite way: {left:+.3f} against {right:+.3f}"
            )
            continue
        if abs(abs(left) - abs(right)) / reference > AMPLITUDE_RATIO_TOLERANCE:
            problems.append(
                f"{name} amplitude differs by "
                f"{abs(abs(left) - abs(right)) / reference:.0%} (limit "
                f"{AMPLITUDE_RATIO_TOLERANCE:.0%})"
            )
    if (first.contact_depth > 0.01) != (second.contact_depth > 0.01):
        problems.append(
            f"only one toolkit casts a contact shadow: {first.contact_depth:.3f}"
            f" against {second.contact_depth:.3f}"
        )
    elif abs(first.contact_centroid - second.contact_centroid) > CENTROID_TOLERANCE:
        problems.append(
            f"contact centroid differs by "
            f"{abs(first.contact_centroid - second.contact_centroid):.2f} logical pixels"
        )
    return problems
