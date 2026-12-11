import json
from pathlib import Path

import pytest
from bigstyle.color_math import (
    chroma,
    composite,
    contrast_ratio,
    perceptual_lightness,
)
from bigstyle.depth import (
    PLANE_MAX_LIGHTNESS,
    REGION_PLANE_STEP,
    DepthPreferences,
    Layout,
    Look,
    derive_depth_tokens,
    encode_depth_preferences,
    is_elevated,
    load_depth_preferences,
    plane_with_headroom,
    region_plane_for,
    relief_for,
    relief_recipe,
    tinted_region_plane,
)
from bigstyle.gtk import generate_gtk3_css
from bigstyle.model import AppearanceProfile, ColorRole, SurfaceOpacity, ThemeVariant
from bigstyle.presets import COLOR_PRESETS, LIGHT_COLOR_PRESETS, ColorPreset, Intensity
from bigstyle.relief import moulded_casts, raised_relief
from bigstyle.transaction import UserPaths
from gtk4_named import generate_gtk4_css

_ELEVATED = DepthPreferences(look=Look.SOFT)
# Eleven of the twelve shipped presets are dark, and a dark button lifts under
# any derivation, so presets alone never exercise the case that broke: a light
# profile whose button is already near white and has nowhere left to go.
_LADDER_PROFILES = [
    *((preset.name, preset.profile()) for preset in COLOR_PRESETS),
    *(
        (f"defaults {variant.value}", AppearanceProfile.defaults(variant))
        for variant in ThemeVariant
    ),
]
_LADDER_IDS = [name for name, _ in _LADDER_PROFILES]
_LADDER_CASES = [profile for _, profile in _LADDER_PROFILES]


def test_depth_preferences_default_is_flat_integrated() -> None:
    assert DepthPreferences.defaults().to_dict() == {
        "schema_version": 3,
        "look": "flat",
        "layout": "integrated",
        "button_shape": "circle",
        "button_size": "normal",
        "light_intensity": "normal",
        "dark_intensity": "normal",
    }


def test_depth_preferences_round_trip(tmp_path: Path) -> None:
    stored = DepthPreferences(
        look=Look.GLAZED, layout=Layout.LAYERS, light_intensity=Intensity.SOFT
    )
    path = tmp_path / "depth.json"
    path.write_bytes(encode_depth_preferences(stored))

    assert load_depth_preferences(path) == stored


def test_depth_without_intensities_reads_normal(tmp_path: Path) -> None:
    path = tmp_path / "depth.json"
    document = {"schema_version": 3, "look": "glazed", "layout": "layers"}
    path.write_text(json.dumps({**document, "button_shape": "circle", "button_size": "normal"}))

    read = load_depth_preferences(path)

    assert (read.look, read.layout) == (Look.GLAZED, Layout.LAYERS)
    assert (read.light_intensity, read.dark_intensity) == (Intensity.NORMAL, Intensity.NORMAL)


@pytest.mark.parametrize(
    "document",
    [
        {"schema_version": 1, "elevated": True},
        {
            "schema_version": 1,
            "mode": "glass",
            "relief": "soft",
            "amount": "subtle",
            "paint_top_bar": True,
            "paint_sidebar": False,
        },
        {"schema_version": 2, "look": "glazed", "layout": "layers"},
        {**DepthPreferences().to_dict(), "schema_version": 4},
        {**DepthPreferences().to_dict(), "button_shape": "hexagon"},
        {**DepthPreferences().to_dict(), "layout": "stacked"},
        {**DepthPreferences().to_dict(), "look": "engraved"},
        {**DepthPreferences().to_dict(), "light_intensity": "bright"},
    ],
)
def test_depth_preferences_reject_bad_documents(document: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        DepthPreferences.from_dict(document)


def test_depth_preferences_reject_bad_input(
    tmp_path: Path,
) -> None:
    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{")
    with pytest.raises(ValueError, match="not valid JSON"):
        load_depth_preferences(corrupt)

    unknown = tmp_path / "unknown.json"
    unknown.write_text(json.dumps({**DepthPreferences.defaults().to_dict(), "surprise": 1}))
    with pytest.raises(ValueError, match="depth preferences must contain"):
        load_depth_preferences(unknown)


def test_global_depth_lives_outside_library(tmp_path: Path) -> None:
    paths = UserPaths(
        config_home=tmp_path / "config",
        data_home=tmp_path / "data",
        state_home=tmp_path / "state",
    )

    assert paths.depth_preferences == tmp_path / "config/bigstyle/depth.json"
    assert paths.depth_preferences.parent != paths.profile_library.parent


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_elevated_tokens_safe_in_both_schemes(
    variant: ThemeVariant,
) -> None:
    profile = AppearanceProfile.defaults(variant)
    preferences = DepthPreferences(look=Look.SOFT)

    tokens = derive_depth_tokens(profile, preferences)

    assert tokens.enabled
    assert tokens.region_shadow_alpha > 0
    assert tokens.control_shadow_alpha > 0
    assert contrast_ratio(tokens.focus_ring, profile.color(ColorRole.WINDOW_BG)) >= 3.0


def test_disabled_depth_adds_no_decoration() -> None:
    tokens = derive_depth_tokens(
        AppearanceProfile.defaults(ThemeVariant.LIGHT), DepthPreferences(look=Look.FLAT)
    )

    assert not tokens.enabled
    assert tokens.separator_alpha == 0


def test_translucent_surfaces_composited_before_depth() -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(
        surface_opacity=SurfaceOpacity(headerbar=60, sidebar=70, window=60)
    )

    tokens = derive_depth_tokens(
        profile,
        DepthPreferences(look=Look.SOFT),
    )

    assert tokens.tools_surface == tinted_region_plane(
        region_plane_for(
            composite(profile.color(ColorRole.HEADERBAR_BG), tokens.base_surface, 60),
            tokens.base_surface,
            _ELEVATED,
        ),
        profile.color(ColorRole.ACCENT_BG),
    )
    # The sidebar is a region, and it has to be told apart from the window it
    # touches: it arrived 1.04:1 from that window, which is two surfaces that
    # measure as one.
    assert tokens.sidebar_surface == tinted_region_plane(
        region_plane_for(
            composite(profile.color(ColorRole.SIDEBAR_BG), tokens.base_surface, 70),
            tokens.base_surface,
            _ELEVATED,
        ),
        profile.color(ColorRole.ACCENT_BG),
    )


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_insets_follow_their_receiving_substrate(
    variant: ThemeVariant,
) -> None:
    profile = AppearanceProfile.defaults(variant)
    preferences = DepthPreferences(look=Look.SOFT)
    baseline = derive_depth_tokens(profile, preferences)
    changed_color = "#d8e4f0" if variant is ThemeVariant.LIGHT else "#162d45"
    window_fields = ("window_inset_surface",)
    tools_fields = ("tools_inset_surface",)
    sidebar_fields = ("sidebar_inset_surface",)
    # Moving the window moves the chrome with it: a chrome plane is positioned
    # relative to the planes it meets, so that it stays visible against a window
    # Adwaita paints the same color as the page. Everything else still follows
    # only its own substrate.
    contexts = (
        # The sidebar is separated from the window it touches, so moving the
        # window moves it too. That is the point: the two have to stay apart.
        (
            ColorRole.WINDOW_BG,
            "base_surface",
            window_fields,
            {window_fields, tools_fields, sidebar_fields},
        ),
        (ColorRole.HEADERBAR_BG, "tools_surface", tools_fields, {tools_fields}),
        (ColorRole.SIDEBAR_BG, "sidebar_surface", sidebar_fields, {sidebar_fields}),
    )
    baseline_materials = {
        fields: tuple(getattr(baseline, field) for field in fields) for _, _, fields, _ in contexts
    }

    for role, substrate_field, fields, allowed in contexts:
        changed = derive_depth_tokens(
            profile.with_changes(colors={**profile.colors, role: changed_color}), preferences
        )
        (surface,) = (getattr(changed, field) for field in fields)
        substrate = getattr(changed, substrate_field)

        assert (surface,) != baseline_materials[fields]
        assert all(
            tuple(getattr(changed, field) for field in other_fields)
            == baseline_materials[other_fields]
            for _, _, other_fields, _ in contexts
            if other_fields not in allowed
        )
        # A cavity sits a definite step below its plane and no further: the
        # inverted bands are what say "recessed", and a face any deeper would be
        # as dark as the shadow it is supposed to be catching.
        drop = perceptual_lightness(substrate) - perceptual_lightness(surface)
        assert 2.0 <= drop <= 6.0


def test_dark_inset_surfaces_stay_distinct() -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(
        colors={
            **AppearanceProfile.defaults(ThemeVariant.DARK).colors,
            ColorRole.WINDOW_BG: "#202530",
            ColorRole.HEADERBAR_BG: "#283140",
            ColorRole.SIDEBAR_BG: "#30384a",
        }
    )
    tokens = derive_depth_tokens(
        profile,
        DepthPreferences(look=Look.SOFT),
    )
    surfaces = (
        tokens.window_inset_surface,
        tokens.tools_inset_surface,
        tokens.sidebar_inset_surface,
    )

    assert len(set(surfaces)) == 3


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_translucent_insets_follow_composited_substrates(
    variant: ThemeVariant,
) -> None:
    profile = AppearanceProfile.defaults(variant).with_changes(
        surface_opacity=SurfaceOpacity(headerbar=60, sidebar=70, window=60)
    )
    preferences = DepthPreferences(look=Look.SOFT)
    baseline = derive_depth_tokens(profile, preferences)
    changed_color = "#d8e4f0" if variant is ThemeVariant.LIGHT else "#162d45"
    materials = {
        "window": (baseline.window_inset_surface,),
        "tools": (baseline.tools_inset_surface,),
        "sidebar": (baseline.sidebar_inset_surface,),
    }

    assert baseline.tools_surface == tinted_region_plane(
        region_plane_for(
            composite(profile.color(ColorRole.HEADERBAR_BG), baseline.base_surface, 60),
            baseline.base_surface,
            preferences,
        ),
        profile.color(ColorRole.ACCENT_BG),
    )
    assert baseline.sidebar_surface == tinted_region_plane(
        region_plane_for(
            composite(profile.color(ColorRole.SIDEBAR_BG), baseline.base_surface, 70),
            baseline.base_surface,
            preferences,
        ),
        profile.color(ColorRole.ACCENT_BG),
    )

    for role, changed_materials in (
        (ColorRole.WINDOW_BG, {"window", "tools", "sidebar"}),
        (ColorRole.HEADERBAR_BG, {"tools"}),
        (ColorRole.SIDEBAR_BG, {"sidebar"}),
    ):
        changed = derive_depth_tokens(
            profile.with_changes(colors={**profile.colors, role: changed_color}), preferences
        )
        current = {
            "window": (changed.window_inset_surface,),
            "tools": (changed.tools_inset_surface,),
            "sidebar": (changed.sidebar_inset_surface,),
        }

        for name, values in current.items():
            assert (values != materials[name]) is (name in changed_materials)


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_toolbar_control_stands_above_its_shelf(variant: ThemeVariant) -> None:
    """A control on the frame is an object, not a hole in it.

    A face equal to its plane, with the shadows doing all the separating,
    renders a Nautilus header button that reads as an icon floating on the
    shelf.
    """
    tokens = derive_depth_tokens(AppearanceProfile.defaults(variant), _ELEVATED)

    assert perceptual_lightness(tokens.tools_raised_surface) > perceptual_lightness(
        tokens.tools_surface
    )


@pytest.mark.parametrize("profile", _LADDER_CASES, ids=_LADDER_IDS)
def test_raised_face_stands_above_its_plane(profile: AppearanceProfile) -> None:
    """Every palette, not only the one the numbers were chosen against."""
    tokens = derive_depth_tokens(profile, _ELEVATED)
    step = perceptual_lightness(tokens.raised_surface) - perceptual_lightness(tokens.base_surface)

    assert step >= 3.0


@pytest.mark.parametrize(
    "preset", [*LIGHT_COLOR_PRESETS, *COLOR_PRESETS], ids=lambda preset: preset.name
)
def test_an_elevated_card_keeps_its_tint(preset: ColorPreset) -> None:
    """A card raised to near white looks the same under every light theme."""
    profile = preset.profile()
    card = derive_depth_tokens(profile, _ELEVATED).card_surface

    if chroma(profile.color(ColorRole.CARD_BG)) >= 5:
        assert chroma(card) >= 1.5
    assert contrast_ratio(profile.color(ColorRole.CARD_FG), card) >= 4.5


@pytest.mark.parametrize("profile", _LADDER_CASES, ids=_LADDER_IDS)
def test_plane_keeps_room_for_its_controls(profile: AppearanceProfile) -> None:
    """Near white there is nowhere for a control to rise to.

    Ten of the eleven light presets put their window within four L* of white.
    Every skeuomorphic theme answers this the same way: its light background is
    a light grey rather than a near-white one.
    """
    tokens = derive_depth_tokens(profile, _ELEVATED)

    text = contrast_ratio(profile.color(ColorRole.WINDOW_FG), tokens.base_surface)

    assert perceptual_lightness(tokens.base_surface) <= PLANE_MAX_LIGHTNESS + 0.5 or text <= 4.6


@pytest.mark.parametrize("profile", _LADDER_CASES, ids=_LADDER_IDS)
def test_elevation_uses_the_open_gamut_side(
    profile: AppearanceProfile,
) -> None:
    """A symmetric pair of shadows is not obtainable, so nothing asks for one.

    The shipped presets put window planes near either end of the lightness
    range, and each end has a dead side: black barely darkens a dark plane and
    white barely lightens a light one, so one figure matched in both directions
    produces no visible relief anywhere.

    So a light plane elevates by casting a shadow and a dark one by growing
    lighter, and this is the assertion that keeps the two from being averaged
    back together into something that works on neither.
    """
    tokens = derive_depth_tokens(profile, _ELEVATED)
    light_plane = perceptual_lightness(tokens.base_surface) > 50

    if light_plane:
        assert tokens.control_shadow_alpha < tokens.control_highlight_alpha
    else:
        assert tokens.control_shadow_alpha > tokens.control_highlight_alpha


@pytest.mark.parametrize("profile", _LADDER_CASES, ids=_LADDER_IDS)
def test_every_plane_carries_its_relief(profile: AppearanceProfile) -> None:
    """The rung must move the plane it lands on, on every palette."""
    tokens = derive_depth_tokens(profile, _ELEVATED)
    for plane in (tokens.base_surface, tokens.tools_surface):
        rung = relief_for(plane, "raised")
        lit = composite("#ffffff", plane, rung.highlight_alpha)
        occluded = composite("#000000", plane, rung.contact_alpha)
        moved = max(
            abs(perceptual_lightness(lit) - perceptual_lightness(plane)),
            abs(perceptual_lightness(occluded) - perceptual_lightness(plane)),
        )
        assert moved >= 3.0


@pytest.mark.parametrize("profile", _LADDER_CASES, ids=_LADDER_IDS)
def test_cavity_differs_from_its_plane(profile: AppearanceProfile) -> None:
    """The place a person types must not be the same color as its surroundings.

    A view at #ffffff has no relative luminance left to spend, so a cavity
    derived in luminance alone lands on its own plane with no face and no relief.
    """
    tokens = derive_depth_tokens(profile, _ELEVATED)

    assert tokens.inset_surface != profile.color(ColorRole.VIEW_BG)
    assert tokens.window_inset_surface != tokens.base_surface
    assert tokens.tools_inset_surface != tokens.tools_surface


@pytest.mark.parametrize("profile", _LADDER_CASES, ids=_LADDER_IDS)
def test_frame_is_its_own_region(
    profile: AppearanceProfile,
) -> None:
    """Header bar, sidebar and status bar all step away from the window.

    The sidebar is the boundary people name first when they say they cannot
    tell one part of a window from another. At 1.04:1 from the window and
    1.09:1 from the view, the three surfaces measure as one.
    """
    tokens = derive_depth_tokens(profile, _ELEVATED)
    page = perceptual_lightness(tokens.base_surface)

    # One L* of slack: the step is reached by searching integer sRGB mixes, and
    # near either end of the gamut the available moves are coarse.
    for region in (tokens.tools_surface, tokens.sidebar_surface, tokens.status_surface):
        assert abs(perceptual_lightness(region) - page) >= REGION_PLANE_STEP - 1.0


@pytest.mark.parametrize("profile", _LADDER_CASES, ids=_LADDER_IDS)
def test_depth_never_dims_the_text_plane(profile: AppearanceProfile) -> None:
    """Depth is paint; it does not get to spend legibility."""
    tokens = derive_depth_tokens(profile, _ELEVATED)
    foreground = profile.color(ColorRole.WINDOW_FG)
    before = contrast_ratio(foreground, profile.color(ColorRole.WINDOW_BG))

    assert contrast_ratio(foreground, tokens.base_surface) >= min(4.5, before)


def test_plane_at_ceiling_steps_back() -> None:
    """Pure white has nothing above it, so nothing can rise off it."""
    stepped = plane_with_headroom("#ffffff", _ELEVATED)

    assert perceptual_lightness(stepped) <= PLANE_MAX_LIGHTNESS + 0.5
    assert perceptual_lightness(relief_for(stepped, "raised").surface) > perceptual_lightness(
        stepped
    )


def test_dark_plane_keeps_its_color() -> None:
    """A dark palette has all the room it needs and is never moved.

    Lifting it was tried and rejected: it took Adwaita Dark's #2e2e32 to
    #57575b, a mid grey, which is not a dark theme any more.
    """
    assert plane_with_headroom("#2e2e32", _ELEVATED) == "#2e2e32"


def test_frame_tint_reaches_only_grey_presets() -> None:
    """Hue is the cheapest cue a region can carry, and only some need it.

    A reader does not have to resolve an edge to notice that the bar is a
    different color from the page. Gruvbox Light already carries C* 21.8 of
    its own and fighting that would be vandalism; Adwaita carries 0.0 and this
    is the only hue its frame will ever have.
    """
    accent = "#3584e4"

    tinted = tinted_region_plane("#e0e0e0", accent)
    assert chroma(tinted) > chroma("#e0e0e0")
    assert abs(perceptual_lightness(tinted) - perceptual_lightness("#e0e0e0")) <= 1.0

    assert tinted_region_plane("#ebdbb2", accent) == "#ebdbb2"


def test_translucent_toplevel_is_a_theme_property() -> None:
    """Every style paints the percentage the profile asks for.

    A translucent bar over an opaque window has only that window's own
    background behind it, and the two are nearly the same color: the header
    bar and sidebar percentages look ignored. Rendered over an opaque toplevel,
    the bar moves from rgb(216, 220, 225) at a hundred percent to rgb(217, 220,
    223) at sixty, one unit, which reads as the setting not applying at all.
    With the toplevel translucent the same sixty takes it to rgb(142, 144,
    146).
    """
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(
        surface_opacity=SurfaceOpacity(window=70)
    )

    for generate in (generate_gtk3_css, generate_gtk4_css):
        for look in Look:
            sheet = generate(profile, DepthPreferences(look=look))
            assert "window.background:not(.popup)" in sheet
            assert "alpha(@window_bg_color, 0.70)" in sheet
            # Ten rules inside the window borrow this name for panes that must
            # stay solid, so the alpha may never reach the definition itself.
            assert "@define-color window_bg_color #" in sheet

        # And an opaque profile still paints no plane at all, in any style.
        opaque = AppearanceProfile.defaults(ThemeVariant.LIGHT)
        assert "window.background:not(.popup)" not in generate(
            opaque, DepthPreferences(look=Look.SOFT)
        )


def test_window_without_background_keeps_no_plane() -> None:
    """A window that drops GTK's `background` class (a layer-shell OSD, a
    capture overlay) draws only what it paints itself: GTK adds the class to
    every window and its own theme paints a window only through it, so a plane
    on a bare `window` filled the shadow room around the shell's OSD.
    """
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(
        surface_opacity=SurfaceOpacity(window=70)
    )
    for generate in (generate_gtk3_css, generate_gtk4_css):
        sheet = generate(profile, DepthPreferences(look=Look.SOFT))
        rules = [rule for rule in sheet.split("}") if "alpha(@window_bg_color, 0.70)" in rule]
        assert rules
        for rule in rules:
            # Inside an @media block the selector is what precedes the last brace.
            selectors = rule.split("{")[-2]
            assert "window:not(.popup)" not in selectors, selectors
            if generate is generate_gtk4_css:
                # AdwDialog's own node, which libadwaita leaves unpainted.
                listed = [selector.strip() for selector in selectors.split(",")]
                assert "dialog" not in listed, selectors


def test_each_look_draws_its_own_object() -> None:
    """Soft a shaded face, moulded twin casts, glazed a gloss; flat and tonal no relief."""
    reliefs = [look for look in Look if is_elevated(DepthPreferences(look=look))]
    shapes = {
        look: (
            bool(relief_recipe(look).face_lit),
            bool(relief_recipe(look).gloss_stop),
            relief_recipe(look).moulded,
        )
        for look in reliefs
    }

    assert set(Look) - set(reliefs) == {Look.FLAT, Look.TONAL}
    assert len(set(shapes.values())) == len(reliefs), shapes


def test_flat_switch_keeps_hover_and_press() -> None:
    """libadwaita deepens an unchecked switch's trough by 5 on hover and 10
    pressed (its `$trough_*_color`); the flat look's deeper trough, set at a
    higher priority than libadwaita's, keeps those steps over it."""
    import re

    sheet = generate_gtk4_css(
        AppearanceProfile.defaults(ThemeVariant.LIGHT), DepthPreferences(look=Look.FLAT)
    )
    weights = {}
    for state in ("", ":hover", ":active"):
        found = re.search(
            rf"switch:not\(:checked\){re.escape(state)} \{{\s*background-color: "
            r"color-mix\(in srgb, currentColor (\d+)%",
            sheet,
        )
        assert found, state
        weights[state] = int(found.group(1))
    assert weights[":hover"] == min(weights[""] + 5, 100)
    assert weights[":active"] == min(weights[""] + 10, 100)


def test_raised_controls_keep_libadwaita_transitions() -> None:
    """A `transition` replaces libadwaita's whole list, whose focus ring and
    background fade (`$focus_transition`, `$button_transition`) the relief's
    own rules must keep, or the ring snaps on a raised button."""
    import re

    sheet = generate_gtk4_css(
        AppearanceProfile.defaults(ThemeVariant.LIGHT), DepthPreferences(look=Look.SOFT)
    )
    lists = re.findall(r"transition: ([^;]+);", sheet)
    assert lists
    for found in lists:
        for prop in ("outline-color", "outline-width", "outline-offset", "box-shadow"):
            assert prop in found, found


def test_moulded_controls_mute_their_casts() -> None:
    """A disabled moulded button stands off its plane less, as every other look's does."""
    tokens = derive_depth_tokens(
        AppearanceProfile.defaults(ThemeVariant.LIGHT), DepthPreferences(look=Look.MOULDED)
    )

    assert raised_relief(tokens, muted=True) == moulded_casts(tokens, muted=True)
    assert raised_relief(tokens, muted=True) != raised_relief(tokens)
