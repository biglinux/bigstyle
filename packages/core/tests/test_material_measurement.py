"""The cross-toolkit comparator must be trustworthy before it judges toolkits."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from material import (
    RoleMeasurement,
    compare,
    measure_role,
    relative_luminance,
)


def _synthetic(*, top: int, center: int, bottom: int, contact: int, contact_row: int):
    def sample(x: int, y: int) -> tuple[int, int, int]:
        del x
        if y < 4:
            value = top
        elif y < 36:
            value = center
        elif y < 40:
            value = bottom
        elif y == 40 + contact_row:
            value = contact
        else:
            value = center
        return (value, value, value)

    return sample


def test_lit_top_edge_reads_raised() -> None:
    sample = _synthetic(top=230, center=200, bottom=170, contact=140, contact_row=2)

    measured = measure_role(sample, x=0, y=0, width=120, height=40)

    assert measured.direction == "raised"
    assert measured.top_amplitude > 0
    assert measured.bottom_amplitude < 0


def test_dark_top_edge_reads_inset() -> None:
    sample = _synthetic(top=170, center=200, bottom=230, contact=200, contact_row=0)

    measured = measure_role(sample, x=0, y=0, width=120, height=40)

    assert measured.direction == "inset"


def test_equivalent_renderings_agree() -> None:
    first = measure_role(
        _synthetic(top=230, center=200, bottom=170, contact=140, contact_row=2),
        x=0,
        y=0,
        width=120,
        height=40,
    )
    second = measure_role(
        _synthetic(top=228, center=201, bottom=172, contact=142, contact_row=2),
        x=0,
        y=0,
        width=120,
        height=40,
    )

    assert compare(first, second) == []


def test_an_inverted_light_direction_is_reported() -> None:
    raised = measure_role(
        _synthetic(top=230, center=200, bottom=170, contact=140, contact_row=2),
        x=0,
        y=0,
        width=120,
        height=40,
    )
    inset = measure_role(
        _synthetic(top=170, center=200, bottom=230, contact=200, contact_row=2),
        x=0,
        y=0,
        width=120,
        height=40,
    )

    problems = compare(raised, inset)

    assert any("light direction" in problem for problem in problems)


def test_a_different_plane_is_reported() -> None:
    dark = RoleMeasurement(
        center=0.20,
        top_amplitude=0.05,
        bottom_amplitude=-0.05,
        contact_depth=0.05,
        contact_centroid=2,
        wall_signal=0.0,
        cast_signal=0.0,
    )
    light = RoleMeasurement(
        center=0.40,
        top_amplitude=0.05,
        bottom_amplitude=-0.05,
        contact_depth=0.05,
        contact_centroid=2,
        wall_signal=0.0,
        cast_signal=0.0,
    )

    assert any("center luminance" in problem for problem in compare(dark, light))


def test_a_displaced_contact_is_reported() -> None:
    near = RoleMeasurement(
        center=0.2,
        top_amplitude=0.05,
        bottom_amplitude=-0.05,
        contact_depth=0.05,
        contact_centroid=1,
        wall_signal=0.0,
        cast_signal=0.0,
    )
    far = RoleMeasurement(
        center=0.2,
        top_amplitude=0.05,
        bottom_amplitude=-0.05,
        contact_depth=0.05,
        contact_centroid=4,
        wall_signal=0.0,
        cast_signal=0.0,
    )

    assert any("contact centroid" in problem for problem in compare(near, far))


def test_relative_luminance_matches_the_wcag_anchors() -> None:
    assert relative_luminance((0, 0, 0)) == 0
    assert relative_luminance((255, 255, 255)) == 1


def test_centered_label_keeps_the_direction() -> None:
    def sample(x: int, y: int) -> tuple[int, int, int]:
        if 10 <= y < 30 and 40 <= x < 90:
            return (60, 60, 60)  # a dark glyph crossing the middle
        if y < 4:
            value = 230
        elif y < 36:
            value = 200
        else:
            value = 170
        return (value, value, value)

    measured = measure_role(sample, x=0, y=0, width=120, height=40)

    # A mean would report the glyph, not the surface, and flip the direction.
    assert measured.direction == "raised"


def test_toolkit_disagreement_on_an_edge_reported() -> None:
    with_contact = RoleMeasurement(
        center=0.5,
        top_amplitude=0.15,
        bottom_amplitude=-0.20,
        contact_depth=0.05,
        contact_centroid=1,
        wall_signal=0.0,
        cast_signal=0.0,
    )
    without_contact = RoleMeasurement(
        center=0.5,
        top_amplitude=0.15,
        bottom_amplitude=0.17,
        contact_depth=0.05,
        contact_centroid=1,
        wall_signal=0.0,
        cast_signal=0.0,
    )

    problems = compare(with_contact, without_contact)

    assert any("opposite way" in problem for problem in problems)


def test_an_absent_layer_has_no_spread() -> None:
    from material import blur_equivalent

    flat = [0.5] * 12

    spread = blur_equivalent(flat, list(flat))

    assert spread.weight == 0
    assert spread.radius == 0


def test_tight_layer_reports_smaller_radius() -> None:
    from material import blur_equivalent

    parent = [0.9] * 12
    tight = [0.9 - 0.3 * (1 if offset in (2, 3) else 0) for offset in range(12)]
    soft = [0.9 - 0.3 * max(0.0, 1 - abs(offset - 3) / 4) for offset in range(12)]

    tight_spread = blur_equivalent(tight, parent)
    soft_spread = blur_equivalent(soft, parent)

    assert tight_spread.radius < soft_spread.radius
    assert abs(tight_spread.centroid - 2.5) < 0.1


def test_sub_step_differences_ignored() -> None:
    from material import blur_equivalent

    parent = [0.5] * 8
    noise = [0.5 + 0.0005 * (-1) ** offset for offset in range(8)]

    assert blur_equivalent(noise, parent).weight == 0
