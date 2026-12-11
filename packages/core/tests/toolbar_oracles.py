"""Pixel oracles over a rendered toolbar: deltas, focus collars, glyphs and allocations.

Each returns what it measured or the failures it found: a test states the
bound, and a test that feeds a broken render shows the oracle rejects it.
"""

from statistics import median

import gallery


def mean_rgb_delta(
    first: gallery.Gallery,
    second: gallery.Gallery,
    region: gallery.Region,
    *,
    inset: int = 0,
) -> float:
    samples = [
        abs(left - right)
        for y in range(region.y + inset, region.bottom - inset)
        for x in range(region.x + inset, region.x + region.width - inset)
        for left, right in zip(
            first.pixels.getpixel((x, y))[:3],
            second.pixels.getpixel((x, y))[:3],
            strict=True,
        )
    ]
    return sum(samples) / len(samples)


def maximum_rgb_delta(
    first: gallery.Gallery,
    second: gallery.Gallery,
    region: gallery.Region,
    *,
    inset: int = 0,
) -> int:
    return max(
        abs(left - right)
        for y in range(region.y + inset, region.bottom - inset)
        for x in range(region.x + inset, region.x + region.width - inset)
        for left, right in zip(
            first.pixels.getpixel((x, y))[:3],
            second.pixels.getpixel((x, y))[:3],
            strict=True,
        )
    )


def mean_perimeter_rgb_delta(
    first: gallery.Gallery,
    second: gallery.Gallery,
    region: gallery.Region,
    *,
    thickness: int = 2,
) -> float:
    """Compare the collar straddling a chip's boundary, inside and outside.

    Sampling only the inside of the boundary assumes the material lives on the
    chip's own face. Under the soft model it does not: a raised control is the
    color of the plane it sits on and what separates it is the pair it casts
    *outside* itself, so an inside-only band reported 0.000 for every composite
    chip while the cast was plainly there, two pixels further out.
    """
    width, height = first.pixels.size
    samples = []
    for y in range(region.y - thickness, region.bottom + thickness):
        for x in range(region.x - thickness, region.x + region.width + thickness):
            if not (0 <= x < width and 0 <= y < height):
                continue
            horizontal = max(region.x - x, x - (region.x + region.width - 1), 0)
            vertical = max(region.y - y, y - (region.bottom - 1), 0)
            outside = max(horizontal, vertical)
            inside = min(
                x - region.x,
                region.x + region.width - 1 - x,
                y - region.y,
                region.bottom - 1 - y,
            )
            if outside >= thickness or (outside == 0 and inside >= thickness):
                continue
            samples.extend(
                abs(left - right)
                for left, right in zip(
                    first.pixels.getpixel((x, y))[:3],
                    second.pixels.getpixel((x, y))[:3],
                    strict=True,
                )
            )
    return sum(samples) / len(samples)


def backplate_energy(
    flat: gallery.Gallery,
    elevated: gallery.Gallery,
    region: gallery.Region,
) -> float:
    """Measure material bands and contact without counting glyph geometry."""
    margin = 8
    points = [
        point
        for x in range(region.x + margin, region.x + region.width - margin)
        for point in (
            (x, region.y),
            (x, region.y + 1),
            (x, region.bottom - 2),
            (x, region.bottom - 1),
            (x, region.bottom),
            (x, region.bottom + 1),
            (x, region.bottom + 2),
        )
    ]
    samples = [
        abs(before - after)
        for point in points
        for before, after in zip(
            flat.pixels.getpixel(point)[:3],
            elevated.pixels.getpixel(point)[:3],
            strict=True,
        )
    ]
    return sum(samples) / len(samples)


def median_rgb(
    rendered: gallery.Gallery,
    region: gallery.Region,
    *,
    inset: int = 3,
) -> tuple[int, int, int]:
    pixels = [
        rendered.pixels.getpixel((x, y))[:3]
        for y in range(region.y + inset, region.bottom - inset)
        for x in range(region.x + inset, region.x + region.width - inset)
    ]
    return tuple(round(median(pixel[channel] for pixel in pixels)) for channel in range(3))


def bounding_region(*regions: gallery.Region) -> gallery.Region:
    start_x = min(region.x for region in regions)
    start_y = min(region.y for region in regions)
    end_x = max(region.x + region.width for region in regions)
    end_y = max(region.bottom for region in regions)
    return gallery.Region(start_x, start_y, end_x - start_x, end_y - start_y)


def split_face_region(rendered: gallery.Gallery, location: str, role: str = "split"):
    return bounding_region(
        rendered.regions[f"{location}_{role}_main"],
        rendered.regions[f"{location}_{role}_dropdown"],
    )


def pixel_contrast(first: tuple[int, int, int], second: tuple[int, int, int]) -> float:
    def relative_luminance(pixel: tuple[int, int, int]) -> float:
        def channel(value: int) -> float:
            scaled = value / 255
            return scaled / 12.92 if scaled <= 0.04045 else ((scaled + 0.055) / 1.055) ** 2.4

        red, green, blue = pixel
        return 0.2126 * channel(red) + 0.7152 * channel(green) + 0.0722 * channel(blue)

    first_luminance = relative_luminance(first)
    second_luminance = relative_luminance(second)
    lighter, darker = sorted((first_luminance, second_luminance), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def foreground_cluster_passes(
    rendered: gallery.Gallery,
    *,
    glyph: gallery.Region,
    face: tuple[int, int, int],
    minimum: float,
    minimum_pixels: int = 8,
) -> bool:
    qualifying = sum(
        pixel_contrast(face, rendered.pixels.getpixel((x, y))[:3]) >= minimum
        for y in range(glyph.y, glyph.bottom)
        for x in range(glyph.x, glyph.x + glyph.width)
    )
    return qualifying >= minimum_pixels


def straight_collar_failures(
    rest: gallery.Gallery,
    focused: gallery.Gallery,
    region: gallery.Region,
    *,
    minimum: float = 3.25,
    depths: tuple[int, ...] = (2, 3),
) -> list[str]:
    """Require the requested continuous logical pixels on every straight edge."""
    face = median_rgb(rest, region, inset=6)
    margin = 8
    failures: list[str] = []
    for depth in depths:
        sides = {
            "top": (
                (x, region.y + depth - 1)
                for x in range(region.x + margin, region.x + region.width - margin)
            ),
            "bottom": (
                (x, region.bottom - depth)
                for x in range(region.x + margin, region.x + region.width - margin)
            ),
            "start": (
                (region.x + depth - 1, y) for y in range(region.y + margin, region.bottom - margin)
            ),
            "end": (
                (region.x + region.width - depth, y)
                for y in range(region.y + margin, region.bottom - margin)
            ),
        }
        for side_name, side in sides.items():
            samples = [
                (
                    pixel_contrast(
                        focused.pixels.getpixel(point)[:3],
                        rest.pixels.getpixel(point)[:3],
                    ),
                    pixel_contrast(focused.pixels.getpixel(point)[:3], face),
                )
                for point in side
            ]
            if not samples:
                failures.append(f"{side_name}/{depth}: no samples")
                continue
            # Rounded raster corners are excluded above. Permit one remaining
            # antialiased outlier, but not a broken edge or a one-pixel collar.
            passing = sum(surface >= minimum and control >= minimum for surface, control in samples)
            if passing < len(samples) - 1:
                failures.append(
                    f"{side_name}/{depth}: {passing}/{len(samples)} pass, "
                    f"surface-min={min(surface for surface, _control in samples):.2f}, "
                    f"face-min={min(control for _surface, control in samples):.2f}"
                )
    return failures


def split_collar_failures(
    rest: gallery.Gallery,
    focused: gallery.Gallery,
    region: gallery.Region,
    *,
    minimum: float = 3.25,
    depths: tuple[int, int] = (1, 2),
) -> list[str]:
    """Require a qualifying, connected focus loop outside a composite."""
    face = median_rgb(rest, region, inset=6)
    margin = 8
    failures: list[str] = []
    for depth in depths:
        sides = {
            "top": (
                (x, region.y - depth)
                for x in range(region.x + margin, region.x + region.width - margin)
            ),
            "bottom": (
                (x, region.bottom - 1 + depth)
                for x in range(region.x + margin, region.x + region.width - margin)
            ),
            "start": (
                (region.x - depth, y) for y in range(region.y + margin, region.bottom - margin)
            ),
            "end": (
                (region.x + region.width - 1 + depth, y)
                for y in range(region.y + margin, region.bottom - margin)
            ),
        }
        for side_name, side in sides.items():
            samples = [
                (
                    pixel_contrast(
                        focused.pixels.getpixel(point)[:3],
                        rest.pixels.getpixel(point)[:3],
                    ),
                    pixel_contrast(focused.pixels.getpixel(point)[:3], face),
                )
                for point in side
            ]
            passing = sum(surface >= minimum and control >= minimum for surface, control in samples)
            if passing < len(samples) - 1:
                failures.append(
                    f"{side_name}/{depth}: {passing}/{len(samples)} pass, "
                    f"surface-min={min(surface for surface, _control in samples):.2f}, "
                    f"face-min={min(control for _surface, control in samples):.2f}"
                )

    hard_minimum = 3.0
    left = region.x
    right = region.x + region.width
    top = region.y
    bottom = region.bottom
    width, height = focused.pixels.size
    shell = {
        (x, y)
        for y in range(max(0, top - 3), min(height, bottom + 3))
        for x in range(max(0, left - 3), min(width, right + 3))
        if not (left + 3 <= x < right - 3 and top + 3 <= y < bottom - 3)
        and pixel_contrast(
            focused.pixels.getpixel((x, y))[:3],
            rest.pixels.getpixel((x, y))[:3],
        )
        >= hard_minimum
        and pixel_contrast(focused.pixels.getpixel((x, y))[:3], face) >= hard_minimum
    }
    components: list[set[tuple[int, int]]] = []
    remaining = set(shell)
    while remaining:
        seed = remaining.pop()
        component = {seed}
        pending = [seed]
        while pending:
            x, y = pending.pop()
            for offset_y in (-1, 0, 1):
                for offset_x in (-1, 0, 1):
                    neighbor = (x + offset_x, y + offset_y)
                    if neighbor in remaining:
                        remaining.remove(neighbor)
                        component.add(neighbor)
                        pending.append(neighbor)
        components.append(component)
    if not components:
        failures.append("connected loop: no qualifying external pixels")
        return failures

    loop = max(components, key=len)
    required_straights = {
        f"{side}/{depth}": set(points)
        for depth in depths
        for side, points in {
            "top": ((x, top - depth) for x in range(left + margin, right - margin)),
            "bottom": ((x, bottom - 1 + depth) for x in range(left + margin, right - margin)),
            "start": ((left - depth, y) for y in range(top + margin, bottom - margin)),
            "end": ((right - 1 + depth, y) for y in range(top + margin, bottom - margin)),
        }.items()
    }
    for name, straight in required_straights.items():
        if not loop.intersection(straight):
            failures.append(f"connected loop misses {name}")

    corner_windows = {
        "top-start": {(x, y) for y in range(top - 3, top + 5) for x in range(left - 3, left + 5)},
        "top-end": {(x, y) for y in range(top - 3, top + 5) for x in range(right - 5, right + 3)},
        "bottom-start": {
            (x, y) for y in range(bottom - 5, bottom + 3) for x in range(left - 3, left + 5)
        },
        "bottom-end": {
            (x, y) for y in range(bottom - 5, bottom + 3) for x in range(right - 5, right + 3)
        },
    }
    for name, window in corner_windows.items():
        connected = len(loop.intersection(window))
        if connected < 4:
            failures.append(f"connected {name} arc has {connected}/4 qualifying pixels")
    return failures


def split_neighbor_bleed_failures(
    rest: gallery.Gallery,
    focused: gallery.Gallery,
    root: gallery.Region,
    neighbors: tuple[gallery.Region, gallery.Region],
) -> list[str]:
    """Keep the three-pixel focus loop inside the four-pixel control gap."""
    failures: list[str] = []
    right = root.x + root.width
    for index, neighbor in enumerate(neighbors):
        neighbor_delta = maximum_rgb_delta(rest, focused, neighbor, inset=2)
        if neighbor_delta > 1:
            failures.append(f"neighbor {index} changed by {neighbor_delta} channels")

        neighbor_right = neighbor.x + neighbor.width
        if neighbor_right <= root.x:
            gap = root.x - neighbor_right
            point = (root.x - 4, root.y + root.height // 2)
        elif right <= neighbor.x:
            gap = neighbor.x - right
            point = (right + 3, root.y + root.height // 2)
        else:
            failures.append(f"neighbor {index} overlaps focused allocation")
            continue
        if gap < 3:
            failures.append(f"neighbor {index} leaves only {gap}px for the collar")
            continue
        delta = max(
            abs(left - changed)
            for left, changed in zip(
                rest.pixels.getpixel(point)[:3],
                focused.pixels.getpixel(point)[:3],
                strict=True,
            )
        )
        if delta > 3:
            failures.append(f"neighbor {index} fourth gap pixel changed by {delta}")
    return failures


def outside_bottom_band_delta(
    baseline: gallery.Gallery,
    mutated: gallery.Gallery,
    region: gallery.Region,
) -> float:
    samples = [
        abs(before - after)
        for y in range(region.bottom, region.bottom + 5)
        for x in range(region.x + 4, region.x + region.width - 4)
        for before, after in zip(
            baseline.pixels.getpixel((x, y))[:3],
            mutated.pixels.getpixel((x, y))[:3],
            strict=True,
        )
    ]
    return sum(samples) / len(samples)


def allocation_failures(
    expected: gallery.Gallery,
    actual: gallery.Gallery,
) -> list[str]:
    failures: list[str] = []
    if expected.regions.keys() != actual.regions.keys():
        failures.append("probe keys changed")
    for probe in expected.regions.keys() & actual.regions.keys():
        if actual.regions[probe] != expected.regions[probe]:
            failures.append(f"{probe}: {actual.regions[probe]} != {expected.regions[probe]}")
    return failures


def glyph_signature(
    rendered: gallery.Gallery,
    *,
    carrier: gallery.Region,
    glyph: gallery.Region,
) -> tuple[
    frozenset[tuple[int, int]],
    tuple[int, int, int, int],
    tuple[float, float],
    int,
    int,
]:
    """Describe a symbolic glyph independently from its material backplate."""
    face = median_rgb(rendered, carrier, inset=6)
    mask = frozenset(
        (x - glyph.x, y - glyph.y)
        for y in range(glyph.y, glyph.bottom)
        for x in range(glyph.x, glyph.x + glyph.width)
        if pixel_contrast(face, rendered.pixels.getpixel((x, y))[:3]) >= 2.0
    )
    assert len(mask) >= 8
    minimum_x = min(x for x, _y in mask)
    maximum_x = max(x for x, _y in mask)
    minimum_y = min(y for _x, y in mask)
    maximum_y = max(y for _x, y in mask)
    centroid = (
        sum(x for x, _y in mask) / len(mask),
        sum(y for _x, y in mask) / len(mask),
    )
    edge_count = sum(
        any((x + offset_x, y + offset_y) not in mask for offset_x, offset_y in CARDINAL_STEPS)
        for x, y in mask
    )
    strong_count = sum(
        pixel_contrast(face, rendered.pixels.getpixel((glyph.x + x, glyph.y + y))[:3]) >= 3.0
        for x, y in mask
    )
    return (
        mask,
        (minimum_x, minimum_y, maximum_x + 1, maximum_y + 1),
        centroid,
        edge_count,
        strong_count,
    )


CARDINAL_STEPS = ((-1, 0), (1, 0), (0, -1), (0, 1))


def glyph_signature_failures(
    expected: tuple[
        frozenset[tuple[int, int]],
        tuple[int, int, int, int],
        tuple[float, float],
        int,
        int,
    ],
    actual: tuple[
        frozenset[tuple[int, int]],
        tuple[int, int, int, int],
        tuple[float, float],
        int,
        int,
    ],
) -> list[str]:
    expected_mask, expected_bounds, expected_centroid, expected_edges, expected_strong = expected
    actual_mask, actual_bounds, actual_centroid, actual_edges, actual_strong = actual
    union = expected_mask | actual_mask
    intersection = expected_mask & actual_mask
    jaccard = len(intersection) / len(union)
    failures: list[str] = []
    if actual_bounds != expected_bounds:
        failures.append(f"bounds {actual_bounds} != {expected_bounds}")
    if max(abs(actual_centroid[index] - expected_centroid[index]) for index in range(2)) > 0.20:
        failures.append(f"centroid {actual_centroid} != {expected_centroid}")
    if jaccard < 0.94:
        failures.append(f"mask Jaccard {jaccard:.3f} < 0.94")
    if abs(actual_edges - expected_edges) > 2:
        failures.append(f"edge count {actual_edges} != {expected_edges}")
    if not 0.90 <= actual_strong / expected_strong <= 1.10:
        failures.append(f"strong pixels {actual_strong} != {expected_strong}")
    return failures


def relief_signature(rendered: gallery.Gallery) -> tuple[float, ...]:
    """Return what a raised control looks like, down its own height."""
    region = rendered.regions["header_text"]
    span = (region.x + 6, region.x + region.width - 6)
    height = region.bottom - region.y
    return tuple(
        round(rendered.row_lightness(region.y + dy, *span), 4)
        for dy in (0, 1, 2, 3, 4, 5, height // 2, height - 5, height - 4, height - 2, height - 1)
    )
