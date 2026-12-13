"""The Plasma color scheme and big-qt-theme's settings BigStyle writes for KDE and Qt."""

import re

import pytest
from bigstyle.accessibility import accessibility_css
from bigstyle.color_math import contrast_ratio, mix, perceptual_lightness, rgb_to_kde
from bigstyle.depth import DepthPreferences, Look, derive_depth_tokens
from bigstyle.kde import generate_kde_scheme
from bigstyle.model import AppearanceProfile, ColorRole, SurfaceOpacity, ThemeVariant
from bigstyle.palette import gtk4_color_variables
from bigstyle.presets import COLOR_PRESETS, LIGHT_COLOR_PRESETS
from bigstyle.qt_theme import qt_theme_changes
from gtk4_named import generate_gtk4_css

FLAT = DepthPreferences(look=Look.FLAT)


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_kde_header_matches_gtk_region(
    variant: ThemeVariant,
) -> None:
    profile = AppearanceProfile.defaults(variant)
    depth = DepthPreferences(look=Look.SOFT)
    tokens = derive_depth_tokens(profile, depth)
    scheme = generate_kde_scheme(profile, depth=depth)
    css = generate_gtk4_css(profile, depth)

    header_section = scheme.split("[Colors:Header]\n", 1)[1].split("\n\n", 1)[0]
    header = next(
        line.split("=", 1)[1]
        for line in header_section.splitlines()
        if line.startswith("BackgroundNormal=")
    )
    expected = ",".join(
        str(int(tokens.tools_surface[index : index + 2], 16)) for index in (1, 3, 5)
    )

    # Both toolkits publish the semantic chrome color; depth is painted at its
    # boundaries rather than by replacing that plane.
    assert f"@define-color bigstyle_depth_tools_surface {tokens.tools_surface};" in css
    assert header == expected


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_kde_titlebar_shares_tools_plane(
    variant: ThemeVariant,
) -> None:
    profile = AppearanceProfile.defaults(variant)
    depth = DepthPreferences(look=Look.SOFT)
    scheme = generate_kde_scheme(profile, depth=depth)
    lines = scheme.splitlines()
    header = lines[lines.index("[Colors:Header]") + 1].split("=", 1)[1]
    active = next(line.split("=", 1)[1] for line in lines if line.startswith("activeBackground="))

    # The decoration and the application tools area form one continuous top
    # region, so a titlebar left on the raw profile color breaks the stack.
    assert active == header


def _hex_from_kde(value: str) -> str:
    return "#" + "".join(f"{int(part):02x}" for part in value.split(","))


def _scheme_groups(scheme: str) -> dict[str, dict[str, str]]:
    """Return one generated ``.colors`` file as its groups and their keys."""
    groups: dict[str, dict[str, str]] = {}
    current = ""
    for line in scheme.splitlines():
        if line.startswith("["):
            current = line.strip("[]")
            groups[current] = {}
        elif "=" in line and current:
            key, value = line.split("=", 1)
            groups[current][key] = value
    return groups


# Every key a Plasma color group states, taken from `BreezeLight.colors`. The
# set is the assertion: `KColorScheme` answers an absent key from a compiled
# Breeze default rather than from anywhere in the file, so a group that omits
# one is a group that publishes Breeze for it.
_COLOR_GROUP_KEYS = frozenset(
    {
        "BackgroundNormal",
        "BackgroundAlternate",
        "DecorationFocus",
        "DecorationHover",
        "ForegroundActive",
        "ForegroundInactive",
        "ForegroundLink",
        "ForegroundNegative",
        "ForegroundNeutral",
        "ForegroundNormal",
        "ForegroundPositive",
        "ForegroundVisited",
    }
)


_SEMANTIC_FOREGROUND_KEYS = (
    "ForegroundActive",
    "ForegroundLink",
    "ForegroundVisited",
    "ForegroundNegative",
    "ForegroundNeutral",
    "ForegroundPositive",
)


@pytest.mark.parametrize(
    "preset", [*LIGHT_COLOR_PRESETS, *COLOR_PRESETS], ids=lambda preset: preset.name
)
def test_kde_color_groups_state_every_key(preset: object) -> None:
    """One floor for the Qt half, the same one the GTK palette already keeps.

    A key a group leaves out falls back to Breeze. With `[Colors:Window]` at five
    keys of twelve, a negative label on a window, a link in a header bar and the
    whole of Plasma's Complementary group render Breeze's colors (`218,68,83`,
    `41,128,185`, a `42,46,50` plane under a light profile) on every one of
    these palettes.

    Legibility comes with it rather than after it: a status color is picked to
    stand out on a window, so five of the six fail 4.5:1 on an accent fill or a
    dark chrome plane unless they are resolved against the plane they land on.
    """
    scheme = generate_kde_scheme(preset.profile())  # type: ignore[attr-defined]
    groups = {
        name: keys for name, keys in _scheme_groups(scheme).items() if name.startswith("Colors:")
    }

    assert len(groups) == 8, sorted(groups)
    for name, keys in groups.items():
        missing = _COLOR_GROUP_KEYS - set(keys)
        assert set(keys) == _COLOR_GROUP_KEYS, f"{name} is missing {missing}"
        background = _hex_from_kde(keys["BackgroundNormal"])
        for key in _SEMANTIC_FOREGROUND_KEYS:
            ratio = contrast_ratio(_hex_from_kde(keys[key]), background)
            assert ratio >= 4.5, f"{name}/{key} is {ratio:.2f}:1"


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_kde_scheme_publishes_readable_inactive_foregrounds(variant: ThemeVariant) -> None:
    scheme = generate_kde_scheme(AppearanceProfile.defaults(variant))
    groups = _scheme_groups(scheme)

    colored = {
        name: keys
        for name, keys in groups.items()
        if name.startswith("Colors:") and "BackgroundNormal" in keys
    }
    assert colored

    for name, keys in colored.items():
        # Plasma components ask for the inactive role for section headers and
        # secondary labels; leaving it unpublished hands them an unvalidated
        # KColorScheme fallback.
        assert "ForegroundInactive" in keys, f"{name} publishes no inactive foreground"
        background = _hex_from_kde(keys["BackgroundNormal"])
        inactive = _hex_from_kde(keys["ForegroundInactive"])
        normal = _hex_from_kde(keys["ForegroundNormal"])
        normal_contrast = contrast_ratio(normal, background)
        inactive_contrast = contrast_ratio(inactive, background)

        assert inactive_contrast >= min(4.5, normal_contrast), f"{name} inactive text is unreadable"
        assert inactive_contrast <= normal_contrast + 0.01, f"{name} secondary text is louder"


@pytest.mark.parametrize("preset", COLOR_PRESETS, ids=lambda preset: preset.name)
def test_kde_inactive_text_reads_in_fields(preset: object) -> None:
    """Qt Quick fields draw their placeholder in the View group's inactive role,
    on the field fill both toolkits paint: a tenth of the text over the plane,
    a window's as well as a view's."""
    scheme = generate_kde_scheme(preset.profile())  # type: ignore[attr-defined]
    groups = _scheme_groups(scheme)

    def field(name: str) -> str:
        keys = groups[name]
        return mix(
            _hex_from_kde(keys["ForegroundNormal"]), _hex_from_kde(keys["BackgroundNormal"]), 10
        )

    for name, fields in (
        ("Colors:Window", (field("Colors:Window"),)),
        ("Colors:View", (field("Colors:Window"), field("Colors:View"))),
    ):
        keys = groups[name]
        normal = _hex_from_kde(keys["ForegroundNormal"])
        inactive = _hex_from_kde(keys["ForegroundInactive"])
        for fill in fields:
            ratio = contrast_ratio(inactive, fill)
            assert ratio >= min(4.5, contrast_ratio(normal, fill)), (
                f"{name} on {fill}: {ratio:.2f}:1"
            )


def test_kde_header_keeps_color_without_depth() -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)
    scheme = generate_kde_scheme(profile, depth=FLAT)

    assert "[Colors:Header]\nBackgroundNormal=228,232,240" in scheme


def test_kde_scheme_uses_profile_roles() -> None:
    scheme = generate_kde_scheme(AppearanceProfile.defaults(ThemeVariant.DARK), depth=FLAT)

    assert "[Colors:Window]" in scheme
    assert "BackgroundNormal=40,46,58" in scheme
    assert "[Colors:Selection]" in scheme
    assert "BackgroundNormal=132,175,255" in scheme
    assert "[ColorEffects:Inactive]" in scheme
    assert "Enable=false" in scheme
    assert "ChangeSelectionColor=false" in scheme


@pytest.mark.parametrize(
    ("variant", "expected_alternate"),
    [
        # Four percent of the ink over the view, rounded down.
        (ThemeVariant.LIGHT, "BackgroundAlternate=243,244,246"),
        (ThemeVariant.DARK, "BackgroundAlternate=39,46,56"),
    ],
)
def test_kde_alternate_background_stays_near_view(
    variant: ThemeVariant,
    expected_alternate: str,
) -> None:
    scheme = generate_kde_scheme(AppearanceProfile.defaults(variant))

    view_section = scheme.split("[Colors:View]\n", 1)[1].split("\n\n", 1)[0]

    assert expected_alternate in view_section


@pytest.mark.parametrize(("corner_radius", "window_radius"), [(0, "0"), (9, "15")])
def test_qt_theme_follows_the_profile(corner_radius: int, window_radius: str) -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(
        corner_radius=corner_radius
    )

    changes = qt_theme_changes(profile, DepthPreferences(look=Look.SOFT))

    assert changes["Style"]["FrameCustomCornerRadius"] == str(corner_radius)
    assert changes["Windeco"]["WindowCornerRadius"] == window_radius


def test_qt_theme_relief_follows_the_palette() -> None:
    elevated = DepthPreferences(look=Look.SOFT)
    light = qt_theme_changes(AppearanceProfile.defaults(ThemeVariant.LIGHT), elevated)["Style"]
    dark = qt_theme_changes(AppearanceProfile.defaults(ThemeVariant.DARK), elevated)["Style"]
    flat = qt_theme_changes(AppearanceProfile.defaults(ThemeVariant.LIGHT), FLAT)

    assert light["DepthMode"] == "1"
    assert (light["DepthEdgeLit"], dark["DepthEdgeLit"]) == ("false", "true")
    assert flat["Style"]["DepthMode"] == "0"
    assert flat["Style"]["DepthCastAlpha"] is None


@pytest.mark.parametrize(
    "preset", [*LIGHT_COLOR_PRESETS, *COLOR_PRESETS], ids=lambda preset: preset.name
)
@pytest.mark.parametrize("look", list(Look))
def test_qt_sidebar_text_stays_legible(preset: object, look: Look) -> None:
    profile = preset.profile()  # type: ignore[attr-defined]
    depth = DepthPreferences(look=look)
    fill = qt_theme_changes(profile, depth)["Style"]["SidebarBackground"]
    # The color itself; under Glass its alpha lets the desktop through.
    sidebar = _hex_from_kde(",".join(fill.split(",")[:3]))
    ink = _hex_from_kde(
        _scheme_groups(generate_kde_scheme(profile, depth=depth))["Colors:Window"][
            "ForegroundNormal"
        ]
    )

    assert contrast_ratio(ink, sidebar) >= 4.5


@pytest.mark.parametrize(
    "preset", [*LIGHT_COLOR_PRESETS, *COLOR_PRESETS], ids=lambda preset: preset.name
)
@pytest.mark.parametrize("look", list(Look))
def test_qt_sidebar_current_row_stays_legible(preset: object, look: Look) -> None:
    """The tint the Qt style lays on the painted sidebar keeps its text and its bar readable."""
    profile = preset.profile()  # type: ignore[attr-defined]
    depth = DepthPreferences(look=look)
    style = qt_theme_changes(profile, depth)["Style"]
    groups = _scheme_groups(generate_kde_scheme(profile, depth=depth))
    sidebar = _hex_from_kde(",".join(style["SidebarBackground"].split(",")[:3]))
    face = mix(
        _hex_from_kde(groups["Colors:Selection"]["BackgroundNormal"]),
        sidebar,
        int(style["SidebarCurrentTint"]),
    )

    assert contrast_ratio(_hex_from_kde(groups["Colors:Window"]["ForegroundNormal"]), face) >= 4.5
    assert contrast_ratio(_hex_from_kde(groups["Colors:Window"]["ForegroundLink"]), face) >= 3.0


def test_qt_transparency_makes_windows_translucent() -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)
    translucent = profile.with_changes(surface_opacity=SurfaceOpacity(80, 80, 80, 100))

    glass = qt_theme_changes(translucent, DepthPreferences(look=Look.SOFT))
    solid = qt_theme_changes(profile, FLAT)

    assert glass["TitleBarOpacity"]["TitleBarOpacityActive"] == "80"
    assert glass["Style"]["WindowOpacity"] == "80"
    assert glass["Style"]["SidebarBackground"].endswith(",204")
    assert solid["TitleBarOpacity"]["TitleBarOpacityActive"] == "100"
    assert solid["Style"]["WindowOpacity"] == "100"
    assert solid["Style"]["SidebarBackground"].count(",") == 2


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_qt_palette_raises_control_faces(variant: ThemeVariant) -> None:
    """A raised control is lighter than its plane, in Qt as in GTK.

    Only the structural planes and the control face move; views, selection and
    every foreground keep the profile's own semantic colors.
    """
    profile = AppearanceProfile.defaults(variant)
    preferences = DepthPreferences(look=Look.SOFT)
    tokens = derive_depth_tokens(profile, preferences)

    scheme = generate_kde_scheme(profile, depth=preferences)

    published = re.search(r"\[Colors:Button\]\n(?:.*\n)*?BackgroundNormal=(\d+,\d+,\d+)", scheme)
    assert published is not None
    assert published.group(1) == rgb_to_kde(tokens.raised_surface)
    assert perceptual_lightness(tokens.raised_surface) > perceptual_lightness(tokens.base_surface)
    view = re.search(r"\[Colors:View\]\n(?:.*\n)*?BackgroundNormal=(\d+,\d+,\d+)", scheme)
    assert view is not None
    assert view.group(1) == rgb_to_kde(profile.color(ColorRole.VIEW_BG))


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_qt_entries_take_gtk_entry_edge(variant: ThemeVariant) -> None:
    profile = AppearanceProfile.defaults(variant)
    sheet = accessibility_css(profile, FLAT, gtk4=True)
    rule = re.search(r"entry:not\(\.flat\):not\(:focus-within\) \{[^}]*currentColor (\d+)%", sheet)
    assert rule is not None
    assert qt_theme_changes(profile, FLAT)["Style"]["EntryEdgeAlpha"] == rule.group(1)
    elevated = DepthPreferences(look=Look.SOFT)
    assert qt_theme_changes(profile, elevated)["Style"]["EntryEdgeAlpha"] == "0"


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_qt_destructive_answer_takes_gtk_tint(variant: ThemeVariant) -> None:
    profile = AppearanceProfile.defaults(variant)
    tint = re.search(
        r"button\.destructive-action:not\(\.flat\) \{\s*background-color: "
        r"color-mix\(in srgb, (#[0-9a-f]{6}) 15%",
        accessibility_css(profile, FLAT, gtk4=True),
    )
    label = re.search(
        r"--destructive-color: (#[0-9a-f]{6});", gtk4_color_variables(profile, FLAT, "")
    )
    assert tint is not None and label is not None
    style = qt_theme_changes(profile, FLAT)["Style"]
    assert style["DestructiveTint"] == rgb_to_kde(tint.group(1))
    assert style["DestructiveTintText"] == rgb_to_kde(label.group(1))
