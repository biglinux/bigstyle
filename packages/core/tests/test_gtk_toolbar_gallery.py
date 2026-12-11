"""Contract checks on the rendered GTK 4 toolbar fixture: faces, focus, glyphs, allocations."""

import itertools
from functools import lru_cache

import pytest
from bigstyle.color_math import contrast_ratio, mix
from bigstyle.depth import DepthPreferences, Layout, Look, derive_depth_tokens
from bigstyle.gtk import generate_gtk4_css
from bigstyle.model import AppearanceProfile, ColorRole, SurfaceOpacity, ThemeVariant
from bigstyle.relief import BAR_ROOM_CSS

gallery = pytest.importorskip("gallery", reason="the contract gallery needs GTK 4 and libadwaita")
toolbar_gallery = pytest.importorskip(
    "toolbar_gallery", reason="the toolbar gallery needs GTK 4 and libadwaita"
)
toolbar_oracles = pytest.importorskip(
    "toolbar_oracles", reason="the toolbar oracles need GTK 4 and libadwaita"
)

pytestmark = pytest.mark.skipif(
    not gallery.display_is_available(),
    reason=f"set {gallery.OPT_IN}=1 under a dedicated display to run the contract gallery",
)


def _toolbar_css(
    level: bool,
    *,
    variant: ThemeVariant = ThemeVariant.LIGHT,
) -> str:
    css = generate_gtk4_css(
        AppearanceProfile.defaults(variant),
        DepthPreferences(look=Look.SOFT if level else Look.FLAT),
    )
    # The flat baseline takes the room depth gives bars, so the two compare
    # material at the same geometry.
    return css if level else css + BAR_ROOM_CSS


def _defined_color(css: str, name: str) -> str:
    """Return a color defined by name in GTK 3, or as a custom property in GTK 4."""
    prefixes = (f"@define-color {name} ", f"--{name.replace('_', '-')}: ")
    matching = [
        line.strip().removeprefix(prefix).removesuffix(";")
        for line in css.splitlines()
        for prefix in prefixes
        if line.strip().startswith(prefix)
    ]
    assert len(matching) == 1
    return matching[0]


@lru_cache(maxsize=128)
def _render_toolbar(
    level: bool,
    state: str = "rest",
    *,
    variant: ThemeVariant = ThemeVariant.LIGHT,
    direction: str = "ltr",
) -> gallery.Gallery:
    return toolbar_gallery.render_toolbar(
        _toolbar_css(level, variant=variant),
        state=state,
        direction=direction,
    )


@pytest.mark.parametrize("location", ["header", "toolbar"])
def test_toolbar_fixture_uses_public_nodes(location: str) -> None:
    rendered = _render_toolbar(True)

    assert {
        f"{location}_text",
        f"{location}_icon",
        f"{location}_flat",
        f"{location}_toggle",
        f"{location}_menu",
        f"{location}_menu_child",
        f"{location}_split",
        f"{location}_split_main",
        f"{location}_split_separator",
        f"{location}_split_menu",
        f"{location}_split_dropdown",
        f"{location}_suggested",
        f"{location}_destructive",
        f"{location}_disabled",
        f"{location}_checked_disabled",
        f"{location}_circular",
    } <= rendered.regions.keys()

    menu_path = rendered.node_paths[f"{location}_menu_child"]
    assert tuple(node.name for node in menu_path[-2:]) == ("menubutton", "button")
    assert "toggle" in menu_path[-1].classes

    split_main = rendered.node_paths[f"{location}_split_main"]
    split_separator = rendered.node_paths[f"{location}_split_separator"]
    split_dropdown = rendered.node_paths[f"{location}_split_dropdown"]
    assert tuple(node.name for node in split_main[-2:]) == ("splitbutton", "button")
    assert tuple(node.name for node in split_separator[-2:]) == ("splitbutton", "separator")
    assert tuple(node.name for node in split_dropdown[-3:]) == (
        "splitbutton",
        "menubutton",
        "button",
    )
    assert "toggle" in split_dropdown[-1].classes

    assert "suggested-action" in rendered.node_paths[f"{location}_suggested"][0].classes
    assert "destructive-action" in rendered.node_paths[f"{location}_destructive"][0].classes
    assert "circular" in rendered.node_paths[f"{location}_circular"][-1].classes

    assert "page_action" in rendered.regions
    assert rendered.node_paths["page_action"][-1].name == "button"
    window_control_path = rendered.node_paths["native_window_control"]
    assert tuple(node.name for node in window_control_path[-2:]) == ("windowcontrols", "button")
    assert {"minimize", "maximize", "close"} & window_control_path[-1].classes
    assert "suggested-action" in rendered.node_paths["native_suggested"][-1].classes
    assert "destructive-action" in rendered.node_paths["native_destructive"][-1].classes


@pytest.mark.parametrize("direction", ["ltr", "rtl"])
def test_nautilus_path_is_one_public_tree(
    direction: str,
) -> None:
    rendered = _render_toolbar(True, direction=direction)

    assert "nautilus-pathbar" in rendered.node_paths["header_path"][-1].classes
    for index in range(3):
        path = rendered.node_paths[f"header_path_{index}"]
        assert tuple(node.name for node in path[-2:]) == ("box", "button")
        assert "nautilus-path-button" in path[-1].classes
    assert "current-dir" in rendered.node_paths["header_path_2"][-1].classes

    root = rendered.regions["header_path"]
    segments = [rendered.regions[f"header_path_{index}"] for index in range(3)]
    ordered = sorted(segments, key=lambda region: region.x)
    assert all(left.x + left.width == right.x for left, right in itertools.pairwise(ordered))
    assert toolbar_oracles.bounding_region(*segments) == root
    if direction == "ltr":
        assert segments[0].x < segments[1].x < segments[2].x
    else:
        assert segments[2].x < segments[1].x < segments[0].x


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_nautilus_path_cast_seam_and_press(
    variant: ThemeVariant,
) -> None:
    flat = _render_toolbar(False, variant=variant)
    rest = _render_toolbar(True, variant=variant)
    active = _render_toolbar(True, "path-active", variant=variant)
    root = rest.regions["header_path"]
    middle = rest.regions["header_path_1"]
    siblings = (rest.regions["header_path_0"], rest.regions["header_path_2"])

    assert toolbar_oracles.mean_perimeter_rgb_delta(flat, rest, root) > 1.0
    active_delta = toolbar_oracles.mean_rgb_delta(rest, active, middle, inset=4)
    assert active_delta > 1.0
    assert all(
        toolbar_oracles.mean_rgb_delta(rest, active, sibling, inset=4) < active_delta * 0.20
        for sibling in siblings
    )

    face = toolbar_oracles.median_rgb(rest, middle, inset=6)
    seam_columns = [
        [rest.pixels.getpixel((x, y))[:3] for y in range(middle.y + 6, middle.bottom - 6)]
        for x in (middle.x - 1, middle.x, middle.x + 1)
    ]
    seam_contrast = max(
        toolbar_oracles.pixel_contrast(pixel, face) for column in seam_columns for pixel in column
    )
    assert 1.01 < seam_contrast < 2.0


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_location_entry_keeps_inset_role(
    variant: ThemeVariant,
) -> None:
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parent))
    from material import measure_role

    flat = _render_toolbar(False, variant=variant)
    elevated = _render_toolbar(True, variant=variant)
    region = elevated.regions["header_location_entry"]
    measured = measure_role(
        lambda x, y: elevated.pixels.getpixel((x, y))[:3],
        x=region.x,
        y=region.y,
        width=region.width,
        height=region.height,
        inset=8,
    )

    # The walls decide: around the field the bar's own light falls from top
    # to bottom, which the cast reading would take for a raised control.
    assert measured.wall_signal > 0
    assert flat.regions["header_location_entry"] == region


@pytest.mark.parametrize("location", ["header", "toolbar"])
def test_toolbar_fixture_names_its_children(location: str) -> None:
    rendered = _render_toolbar(True)

    expected = {
        f"{location}_icon_glyph": ("button", "image"),
        f"{location}_suggested_glyph": ("button", "box", "image"),
        f"{location}_destructive_main": ("splitbutton", "button"),
        f"{location}_destructive_label": ("splitbutton", "button", "label"),
        f"{location}_destructive_dropdown": ("splitbutton", "menubutton", "button"),
    }
    for probe, suffix in expected.items():
        assert probe in rendered.regions
        assert tuple(node.name for node in rendered.node_paths[probe][-len(suffix) :]) == suffix


@pytest.mark.parametrize("location", ["header", "toolbar"])
@pytest.mark.parametrize("direction", ["ltr", "rtl"])
@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_icon_glyph_stays_crisp_and_centered(
    location: str,
    direction: str,
    variant: ThemeVariant,
) -> None:
    for state in ("rest", "hover", "active", "icon-focus-visible"):
        flat = _render_toolbar(
            False,
            state,
            variant=variant,
            direction=direction,
        )
        rendered = _render_toolbar(
            True,
            state,
            variant=variant,
            direction=direction,
        )
        flat_carrier = flat.regions[f"{location}_icon"]
        flat_glyph = flat.regions[f"{location}_icon_glyph"]
        assert rendered.regions[f"{location}_icon"] == flat_carrier
        assert rendered.regions[f"{location}_icon_glyph"] == flat_glyph
        if state == "icon-focus-visible" and location == "header":
            assert {"focused", "focus-visible"} <= rendered.state_flags[f"{location}_icon"]
        assert toolbar_oracles.foreground_cluster_passes(
            rendered,
            glyph=rendered.regions[f"{location}_icon_glyph"],
            face=toolbar_oracles.median_rgb(
                rendered, rendered.regions[f"{location}_icon"], inset=6
            ),
            minimum=3.0,
        ), (location, direction, variant, state)
        failures = toolbar_oracles.glyph_signature_failures(
            toolbar_oracles.glyph_signature(
                flat,
                carrier=flat_carrier,
                glyph=flat_glyph,
            ),
            toolbar_oracles.glyph_signature(
                rendered,
                carrier=rendered.regions[f"{location}_icon"],
                glyph=rendered.regions[f"{location}_icon_glyph"],
            ),
        )
        assert not failures, (location, direction, variant, state, failures)


@pytest.mark.parametrize("location", ["header", "toolbar"])
@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_icon_glyph_centroid_ignores_direction(
    location: str,
    variant: ThemeVariant,
) -> None:
    ltr = _render_toolbar(
        True,
        variant=variant,
        direction="ltr",
    )
    rtl = _render_toolbar(
        True,
        variant=variant,
        direction="rtl",
    )
    ltr_signature = toolbar_oracles.glyph_signature(
        ltr,
        carrier=ltr.regions[f"{location}_icon"],
        glyph=ltr.regions[f"{location}_icon_glyph"],
    )
    rtl_signature = toolbar_oracles.glyph_signature(
        rtl,
        carrier=rtl.regions[f"{location}_icon"],
        glyph=rtl.regions[f"{location}_icon_glyph"],
    )
    assert not toolbar_oracles.glyph_signature_failures(ltr_signature, rtl_signature)


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_icon_backplate_stays_quiet(
    variant: ThemeVariant,
) -> None:
    profile = AppearanceProfile.defaults(variant)
    # The baseline is the flat stylesheet: an elevated one compares the render
    # against itself, every energy is zero and the ratio below divides by it.
    flat = toolbar_gallery.render_toolbar(
        generate_gtk4_css(
            profile,
            DepthPreferences(look=Look.FLAT),
        )
        + BAR_ROOM_CSS
    )
    elevated = _render_toolbar(True, variant=variant)

    for location in ("header", "toolbar"):
        icon_energy = toolbar_oracles.backplate_energy(
            flat,
            elevated,
            elevated.regions[f"{location}_icon"],
        )
        full_energy = toolbar_oracles.backplate_energy(
            flat,
            elevated,
            elevated.regions[f"{location}_text"],
        )
        ratio = icon_energy / full_energy
        assert full_energy > 0.25, (location, variant, full_energy)
        assert 0.85 <= ratio <= 1.15, (location, variant, ratio)


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_focus_token_is_minimal_accent_mix(
    variant: ThemeVariant,
) -> None:
    profile = AppearanceProfile.defaults(variant)
    preferences = DepthPreferences(look=Look.SOFT)
    tokens = derive_depth_tokens(profile, preferences)
    # An accent-filled face rings in its label's tone instead.
    faces = (
        tokens.tools_surface,
        tokens.tools_raised_surface,
        tokens.tools_inset_surface,
        profile.color(ColorRole.DESTRUCTIVE_BG),
    )
    resolved = _defined_color(
        generate_gtk4_css(profile, preferences),
        "bigstyle_depth_toolbar_focus",
    )

    assert resolved not in {"#000000", "#ffffff"}
    assert all(contrast_ratio(resolved, face) >= 3.25 for face in faces)
    for weight in range(101):
        passing = [
            candidate
            for candidate in (
                mix("#000000", tokens.focus_ring, weight),
                mix("#ffffff", tokens.focus_ring, weight),
            )
            if all(contrast_ratio(candidate, face) >= 3.28 for face in faces)
        ]
        if passing:
            assert resolved in passing
            break
    else:
        pytest.fail("no qualifying black/white accent mix")


@pytest.mark.parametrize(
    "mutation",
    [
        "filter: blur(1px);",
        "transform: translateX(1px);",
    ],
)
@pytest.mark.parametrize("location", ["header", "toolbar"])
def test_glyph_oracle_rejects_blur_and_displacement(
    mutation: str,
    location: str,
) -> None:
    css = _toolbar_css(True)
    baseline = toolbar_gallery.render_toolbar(css)
    mutated = toolbar_gallery.render_toolbar(
        css + f"\n{'headerbar' if location == 'header' else '.toolbar'} "
        "button.image-button:not(.toggle):not(.flat)"
        f" > image {{ {mutation} }}"
    )
    carrier = baseline.regions[f"{location}_icon"]
    glyph = baseline.regions[f"{location}_icon_glyph"]

    assert mutated.regions[f"{location}_icon"] == carrier
    expected = toolbar_oracles.glyph_signature(baseline, carrier=carrier, glyph=glyph)
    mutated_glyph = mutated.regions[f"{location}_icon_glyph"]
    failures = (
        [f"glyph bounds {mutated_glyph} != {glyph}"]
        if mutated_glyph != glyph
        else toolbar_oracles.glyph_signature_failures(
            expected,
            toolbar_oracles.glyph_signature(mutated, carrier=carrier, glyph=mutated_glyph),
        )
    )
    assert failures, (location, mutation)


def test_split_segments_mirror_in_rtl() -> None:
    ltr = _render_toolbar(True, direction="ltr")
    rtl = _render_toolbar(True, direction="rtl")

    for location in ("header", "toolbar"):
        ltr_root = ltr.regions[f"{location}_split"]
        ltr_main = ltr.regions[f"{location}_split_main"]
        ltr_dropdown = ltr.regions[f"{location}_split_dropdown"]
        rtl_root = rtl.regions[f"{location}_split"]
        rtl_main = rtl.regions[f"{location}_split_main"]
        rtl_dropdown = rtl.regions[f"{location}_split_dropdown"]

        assert ltr_main.x < ltr_dropdown.x
        assert rtl_dropdown.x < rtl_main.x
        assert ltr_root.width == rtl_root.width
        assert ltr_main.width == rtl_main.width
        assert ltr_dropdown.width == rtl_dropdown.width
        assert ltr_main.x - ltr_root.x == rtl_root.width - (
            rtl_main.x - rtl_root.x + rtl_main.width
        )
        assert ltr_dropdown.x - ltr_root.x == rtl_root.width - (
            rtl_dropdown.x - rtl_root.x + rtl_dropdown.width
        )


@pytest.mark.parametrize("direction", ["ltr", "rtl"])
@pytest.mark.parametrize("active_segment", ["main", "dropdown"])
def test_split_activation_stays_on_one_segment(
    direction: str,
    active_segment: str,
) -> None:
    rest = _render_toolbar(True, direction=direction)
    active = _render_toolbar(
        True,
        f"split-{active_segment}-active",
        direction=direction,
    )
    passive_segment = "dropdown" if active_segment == "main" else "main"

    for location in ("header", "toolbar"):
        active_region = rest.regions[f"{location}_split_{active_segment}"]
        passive_region = rest.regions[f"{location}_split_{passive_segment}"]
        active_delta = toolbar_oracles.mean_rgb_delta(rest, active, active_region, inset=3)
        passive_delta = toolbar_oracles.mean_rgb_delta(rest, active, passive_region, inset=3)

        assert active_delta > 1.0
        assert passive_delta < active_delta * 0.40


@pytest.mark.parametrize(
    ("state", "probe"),
    [
        ("text-focus-visible", "text"),
        ("menu-focus-visible", "menu"),
        ("toggle-checked-focus-visible", "toggle"),
        ("split-focus-visible", "split"),
    ],
)
@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_focus_renders_two_pixel_collar(
    state: str,
    probe: str,
    variant: ThemeVariant,
) -> None:
    rest = _render_toolbar(
        True,
        variant=variant,
    )
    focused = _render_toolbar(
        True,
        state,
        variant=variant,
    )

    if probe == "menu":
        region = rest.regions["header_menu_child"]
    elif probe == "split":
        region = rest.regions["header_split"]
        assert region == toolbar_oracles.split_face_region(rest, "header")
    else:
        region = rest.regions[f"header_{probe}"]
    if probe == "split":
        assert focused.state_flags["header_split"] == frozenset({"focus-visible", "focus-within"})
        assert {"focused", "focus-visible"} <= focused.state_flags["header_split_main"]
    failures = (
        toolbar_oracles.split_collar_failures(rest, focused, region)
        if probe == "split"
        else toolbar_oracles.straight_collar_failures(rest, focused, region)
    )
    assert not failures, failures


@pytest.mark.parametrize(
    ("state", "root_probe", "neighbor_probes"),
    [
        (
            "split-focus-visible",
            "split",
            ("menu_child", "suggested_child"),
        ),
    ],
)
@pytest.mark.parametrize("direction", ["ltr", "rtl"])
@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_focus_loop_stays_off_neighbors(
    state: str,
    root_probe: str,
    neighbor_probes: tuple[str, str],
    direction: str,
    variant: ThemeVariant,
) -> None:
    rest = _render_toolbar(
        True,
        variant=variant,
        direction=direction,
    )
    focused = _render_toolbar(
        True,
        state,
        variant=variant,
        direction=direction,
    )
    failures = toolbar_oracles.split_neighbor_bleed_failures(
        rest,
        focused,
        rest.regions[f"header_{root_probe}"],
        tuple(rest.regions[f"header_{probe}"] for probe in neighbor_probes),
    )
    assert not failures, failures


def test_focus_oracles_reject_weak_bleeding_collars() -> None:
    css = _toolbar_css(True)
    rest = toolbar_gallery.render_toolbar(css)
    focused = toolbar_gallery.render_toolbar(css, state="split-focus-visible")
    root = rest.regions["header_split"]
    root_selector = (
        "headerbar splitbutton.text-button"
        ":not(.titlebutton):not(.circular):not(.minimize):not(.maximize):not(.close)"
        ":not(.suggested-action):not(.destructive-action)"
        ":focus-within:focus-visible"
    )

    weak = toolbar_gallery.render_toolbar(
        css + f"\n{root_selector} {{"
        " outline: 1px solid @bigstyle_depth_toolbar_focus;"
        " outline-offset: 0;"
        " box-shadow: none;"
        " }",
        state="split-focus-visible",
    )
    assert toolbar_oracles.split_collar_failures(rest, weak, root)

    bleeding = toolbar_gallery.render_toolbar(
        css + f"\n{root_selector} {{"
        " outline: 4px solid @bigstyle_depth_toolbar_focus;"
        " outline-offset: 0;"
        " box-shadow: none;"
        " }",
        state="split-focus-visible",
    )
    assert not toolbar_oracles.split_neighbor_bleed_failures(
        rest,
        focused,
        root,
        (
            rest.regions["header_menu_child"],
            rest.regions["header_suggested_child"],
        ),
    )
    assert toolbar_oracles.split_neighbor_bleed_failures(
        rest,
        bleeding,
        root,
        (
            rest.regions["header_menu_child"],
            rest.regions["header_suggested_child"],
        ),
    )


@pytest.mark.parametrize(
    "state",
    [
        "rest",
        "hover",
        "active",
        "focus-visible",
        "active-focus-visible",
        "disabled",
        "backdrop",
        "checked",
        "checked-focus-visible",
        "checked-disabled",
        "checked-backdrop",
    ],
)
def test_allocations_ignore_depth_and_state(
    state: str,
) -> None:
    flat = _render_toolbar(False, state)
    elevated = _render_toolbar(True, state)

    assert not toolbar_oracles.allocation_failures(flat, elevated)


def test_allocation_oracle_rejects_one_pixel_shift() -> None:
    css = _toolbar_css(True)
    baseline = toolbar_gallery.render_toolbar(css)
    mutated = toolbar_gallery.render_toolbar(
        css + "\nheaderbar button.image-button:not(.toggle):not(.flat)"
        ":not(.titlebutton):not(.circular):not(.minimize):not(.maximize):not(.close)"
        ":not(.suggested-action):not(.destructive-action)"
        " { margin-right: 1px; }"
    )
    failures = toolbar_oracles.allocation_failures(baseline, mutated)

    assert failures
    assert any("header_" in failure for failure in failures)


def test_terminal_pixels_keep_raised_and_inset() -> None:
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).parent))
    from material import measure_role

    rest = _render_toolbar(True)
    hover = _render_toolbar(True, "hover")
    active = _render_toolbar(True, "active")
    checked = _render_toolbar(True, "checked")

    def measure(rendered: gallery.Gallery, probe: str):
        region = rendered.regions[probe]
        return measure_role(
            lambda x, y: rendered.pixels.getpixel((x, y))[:3],
            x=region.x,
            y=region.y,
            width=region.width,
            height=region.height,
            inset=8,
        )

    for location in ("header", "toolbar"):
        resting = measure(rest, f"{location}_text")
        hovered = measure(hover, f"{location}_text")
        pressed = measure(active, f"{location}_text")
        toggled = measure(checked, f"{location}_toggle")

        assert resting.direction == "raised"
        assert hovered.direction == "raised"
        assert pressed.direction == "inset"
        assert toggled.direction == "inset"
        assert pressed.contact_depth <= resting.contact_depth
        assert (
            toolbar_oracles.mean_perimeter_rgb_delta(
                rest,
                hover,
                rest.regions[f"{location}_text"],
            )
            > 0.25
        )


@pytest.mark.parametrize(
    ("terminal", "focused_terminal", "segment"),
    [
        ("split-main-active", "split-main-active-focus-visible", "main"),
        (
            "split-dropdown-checked",
            "split-dropdown-checked-focus-visible",
            "dropdown",
        ),
    ],
)
def test_split_focus_keeps_pressed_segment_material(
    terminal: str,
    focused_terminal: str,
    segment: str,
) -> None:
    baseline = _render_toolbar(True, terminal)
    focused = _render_toolbar(True, focused_terminal)
    root = baseline.regions["header_split"]
    segment_region = baseline.regions[f"header_split_{segment}"]

    baseline_face = toolbar_oracles.median_rgb(baseline, segment_region, inset=6)
    focused_face = toolbar_oracles.median_rgb(focused, segment_region, inset=6)
    assert (
        max(abs(before - after) for before, after in zip(baseline_face, focused_face, strict=True))
        <= 1
    )
    failures = toolbar_oracles.split_collar_failures(baseline, focused, root)
    assert not failures, failures


def test_cast_oracle_rejects_second_child_cast() -> None:
    css = _toolbar_css(True)
    baseline = toolbar_gallery.render_toolbar(css)
    dropdown = (
        "headerbar splitbutton.text-button"
        ":not(.titlebutton):not(.circular):not(.minimize):not(.maximize):not(.close)"
        ":not(.suggested-action):not(.destructive-action)"
        " > menubutton.popup > button.toggle"
        ":not(.titlebutton):not(.circular):not(.minimize):not(.maximize):not(.close)"
    )
    mutated = toolbar_gallery.render_toolbar(
        css + f"\n{dropdown} {{ box-shadow: 0 3px 4px rgba(0, 0, 0, 0.85); }}"
    )
    main_signal = toolbar_oracles.outside_bottom_band_delta(
        baseline,
        mutated,
        baseline.regions["header_split_main"],
    )
    dropdown_signal = toolbar_oracles.outside_bottom_band_delta(
        baseline,
        mutated,
        baseline.regions["header_split_dropdown"],
    )

    assert dropdown_signal > 2.0
    assert dropdown_signal > main_signal * 3


@pytest.mark.parametrize("probe", ["page_action", "header_text"])
def test_styles_differ_where_a_person_looks(probe: str) -> None:
    """Each look is a different object, on a page button and on a bar button.

    `page_action` is a button on the page, `header_text` one on the bar; the
    looks have to stay told apart on both. Rows are compared by color: the
    tonal look differs from flat by the accent's hue more than by lightness.
    """
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)

    def row_color(rendered: gallery.Gallery, y: int, start: int, end: int) -> tuple[float, ...]:
        pixels = [rendered.pixels.getpixel((x, y))[:3] for x in range(start, end)]
        return tuple(sum(channel) / len(pixels) / 255 for channel in zip(*pixels, strict=True))

    def signature(look: Look) -> tuple[float, ...]:
        rendered = toolbar_gallery.render_toolbar(
            generate_gtk4_css(profile, DepthPreferences(look=look))
        )
        region = rendered.regions[probe]
        span = (region.x + 6, region.x + region.width - 6)
        height = region.bottom - region.y
        return tuple(
            round(channel, 4)
            for dy in (
                0,
                1,
                2,
                3,
                4,
                5,
                height // 2,
                height - 5,
                height - 4,
                height - 2,
                height - 1,
            )
            for channel in row_color(rendered, region.y + dy, *span)
        )

    signatures = {look: signature(look) for look in Look}

    def apart(left: tuple[float, ...], right: tuple[float, ...]) -> float:
        return max(abs(a - b) for a, b in zip(left, right, strict=True))

    looks = list(Look)
    close = [
        (left.value, right.value, round(distance, 4))
        for index, left in enumerate(looks)
        for right in looks[index + 1 :]
        if (distance := apart(signatures[left], signatures[right])) < 0.04
    ]
    assert not close, close


def test_distinctness_oracle_rejects_repeated_setting() -> None:
    """The guard above is only worth its runtime if it can fail.

    Two renders of one setting differ by nothing, so a comparison of a setting
    with itself has to land under the floor. Written down because two vacuous
    tests were shipped in this area before either was caught.
    """
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)
    preferences = DepthPreferences(look=Look.GLAZED)
    twice = [
        toolbar_oracles.relief_signature(
            toolbar_gallery.render_toolbar(generate_gtk4_css(profile, preferences))
        )
        for _ in range(2)
    ]

    assert max(abs(a - b) for a, b in zip(*twice, strict=True)) < 0.04


def test_radius_rounds_controls_and_spares_discs() -> None:
    """A slider named "corner radius" has to round something.

    The layer refuses to emit geometry, for a reason worth keeping: a radius on
    the navigation sidebar detaches it into a floating card, which reads as wrong
    spacing with no color involved. But the profile carries a `corner_radius`,
    and the Qt side obeys it through big-qt-theme; on GTK, a radius that shapes
    only the focus ring does nothing a person can see at rest.

    Measured at the button's own corner: how much of the plane behind it shows
    through inside its bounding box. A square corner shows none; a rounded one
    shows the corner bitten out of it.
    """
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)

    def corner_bite(radius: int) -> int:
        rendered = toolbar_gallery.render_toolbar(
            generate_gtk4_css(
                profile.with_changes(corner_radius=radius),
                DepthPreferences(look=Look.SOFT),
            )
        )
        # The toolbar's button: the header's sits in the window's own corner,
        # which the radius rounds too. The plane is read on each row, since the
        # bar's light changes from row to row.
        region = rendered.regions["toolbar_text"]

        def shows_plane(dx: int, dy: int) -> bool:
            plane = rendered.pixels.getpixel((region.x - 3, region.y + dy))[:3]
            pixel = rendered.pixels.getpixel((region.x + dx, region.y + dy))[:3]
            return max(abs(a - b) for a, b in zip(plane, pixel, strict=True)) <= 2

        return sum(shows_plane(dx, dy) for dy in range(6) for dx in range(6))

    assert corner_bite(16) > corner_bite(0), (corner_bite(0), corner_bite(16))


def test_untouched_bar_stays_on_the_page() -> None:
    """Both halves, because either one alone passes for the wrong reason.

    What Elevated does to a bar is push it away from the page: a plane stepped
    off, tinted, swept and folded. Switching that off has to collapse the step
    and leave the buttons standing on it alone; asserting only the first would
    pass with the whole mode turned off.

    The comparison is with Elevated and the switch on, not with Flat: Flat is a
    treatment of its own, whose compatibility block fills these nodes and
    renders the widest step of the three.
    """
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)

    def rendered(layout: Layout) -> gallery.Gallery:
        return toolbar_gallery.render_toolbar(
            generate_gtk4_css(profile, DepthPreferences(look=Look.SOFT, layout=layout))
        )

    def region_step(shot: gallery.Gallery) -> float:
        bar, page = shot.regions["toolbar"], shot.regions["page_action"]
        return abs(
            shot.row_lightness(bar.y + 2, bar.x + 4, bar.x + 40)
            - shot.row_lightness(page.bottom + 8, page.x, page.x + 60)
        )

    def button_stands_off(shot: gallery.Gallery) -> float:
        """Return how far a button's face sits from the bar it stands on.

        Against its own bar, not against a fixed number. The face's weights are
        the same either way (highlight 70, edge 43 against 42), but an
        unpainted bar is the lighter of the two planes, and the same white over
        a lighter surface climbs less. Reading the band alone therefore says the
        relief halved when what changed was the room above it.
        """
        bar = shot.regions["toolbar"]
        region = shot.regions["header_text"]
        span = (region.x + 6, region.x + region.width - 6)
        middle = region.y + (region.bottom - region.y) // 2
        return abs(
            shot.row_lightness(middle, *span) - shot.row_lightness(bar.y + 2, bar.x + 4, bar.x + 40)
        )

    painted = rendered(Layout.INTEGRATED)
    left_alone = rendered(Layout.FLOATING)

    assert region_step(left_alone) < region_step(painted) * 0.75, (
        region_step(left_alone),
        region_step(painted),
    )
    assert button_stands_off(left_alone) >= button_stands_off(painted) * 0.65, (
        button_stands_off(left_alone),
        button_stands_off(painted),
    )


@pytest.mark.parametrize("look", list(Look))
def test_percentage_reaches_translucent_window_pixels(
    look: Look,
) -> None:
    """The window opacity reaches the pixels in every depth mode."""
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)

    def page_pixel(window: int) -> tuple[int, ...]:
        shot = gallery.render(
            generate_gtk4_css(
                profile.with_changes(surface_opacity=SurfaceOpacity(window=window)),
                DepthPreferences(look=look),
            ),
            backdrop="#ff00ff",
        )
        region = shot.regions["content"]
        return shot.pixels.getpixel((region.x + 20, region.bottom - 20))[:3]

    assert page_pixel(60) != page_pixel(100), (page_pixel(60), page_pixel(100))
