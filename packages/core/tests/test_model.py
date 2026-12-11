import json
from copy import deepcopy

import pytest
from bigstyle.model import (
    AppearanceProfile,
    ColorRole,
    SurfaceOpacity,
    ThemeVariant,
    WindowBorder,
)
from bigstyle.presets import COLOR_PRESETS, LIGHT_COLOR_PRESETS, ColorPreset


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_defaults_contain_every_semantic_role(variant: ThemeVariant) -> None:
    profile = AppearanceProfile.defaults(variant)

    assert set(profile.colors) == set(ColorRole)
    assert profile.variant is variant
    assert profile.corner_radius == 9
    assert profile.surface_opacity == SurfaceOpacity()
    assert profile.window_border.color == profile.color(ColorRole.HIGHLIGHT)


def test_profile_round_trip_is_deterministic() -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(
        name="My dark style",
        corner_radius=6,
        surface_opacity=SurfaceOpacity(headerbar=72, sidebar=84),
        window_border=WindowBorder(color="#ff00AA"),
    )

    encoded = profile.to_dict()
    decoded = AppearanceProfile.from_dict(encoded)

    assert decoded == profile
    assert decoded.to_dict() == encoded
    assert decoded.window_border.color == "#ff00aa"
    assert decoded.surface_opacity == SurfaceOpacity(headerbar=72, sidebar=84)


_ROUND_TRIPS = (
    *(preset.profile() for preset in (*LIGHT_COLOR_PRESETS, *COLOR_PRESETS)),
    AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(
        name="Café <&> ç",
        corner_radius=0,
        surface_opacity=SurfaceOpacity(70, 70, 70, menus=70),
        terminal_colors=tuple(f"#{index:02x}{index:02x}{index:02x}" for index in range(16)),
    ),
)


@pytest.mark.parametrize("profile", _ROUND_TRIPS, ids=lambda profile: profile.name)
def test_profile_survives_json(profile: AppearanceProfile) -> None:
    saved = json.loads(json.dumps(profile.to_dict()))

    assert AppearanceProfile.from_dict(saved) == profile


def test_saved_libreoffice_palettes_are_ignored() -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)
    saved = profile.to_dict() | {"application_palettes": {"libreoffice": {}}}

    assert AppearanceProfile.from_dict(saved) == profile


def test_themes_without_menu_opacity_still_load() -> None:
    saved = {"headerbar": 72, "sidebar": 84, "window": 90}

    assert SurfaceOpacity.from_dict(saved) == SurfaceOpacity(72, 84, 90, menus=100)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("headerbar", -1),
        ("headerbar", 101),
        ("headerbar", True),
        ("headerbar", 72.5),
        ("headerbar", "72"),
        ("sidebar", -1),
        ("sidebar", 101),
        ("sidebar", False),
        ("sidebar", 84.5),
        ("sidebar", "84"),
    ],
)
def test_surface_opacity_rejects_bad_values(field: str, value: object) -> None:
    values = {"headerbar": 100, "sidebar": 100, field: value}

    with pytest.raises(ValueError, match=f"{field} opacity"):
        SurfaceOpacity(**values)


@pytest.mark.parametrize("surface", ["headerbar", "sidebar", "window"])
def test_surface_allows_full_transparency(surface: str) -> None:
    """Zero is a real answer.

    A floor of 60 would put a third of the range out of reach of somebody who
    wants a window they can see through, and nothing depends on one. A fully
    transparent surface shows what is behind it and nothing of its own, which
    is a thing a person is allowed to ask for.
    """
    # A bar can be as see-through as the window it lies on.
    opacity = SurfaceOpacity(**{"window": 0, surface: 0})

    assert getattr(opacity, surface) == 0


def test_bars_never_clearer_than_window() -> None:
    """Older themes saved a bar clearer than the window; it lies on that plane."""
    opacity = SurfaceOpacity(headerbar=60, sidebar=90, window=80, menus=50)

    assert opacity == SurfaceOpacity(headerbar=80, sidebar=90, window=80, menus=50)
    assert opacity.to_dict() == {"headerbar": 80, "sidebar": 90, "window": 80, "menus": 50}


@pytest.mark.parametrize("corner_radius", [-1, 17, True])
def test_profile_rejects_invalid_corner_radius(corner_radius: int) -> None:
    with pytest.raises(ValueError, match="corner radius"):
        AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(corner_radius=corner_radius)


def test_saved_border_width_is_read_past() -> None:
    saved = {"is_enabled": True, "thickness": 3, "color": "#FF00AA"}

    assert WindowBorder.from_dict(saved) == WindowBorder(color="#ff00aa")
    with pytest.raises(ValueError, match="window border"):
        WindowBorder.from_dict({"thickness": 3})


def test_profile_rejects_missing_and_unknown_roles() -> None:
    encoded = AppearanceProfile.defaults(ThemeVariant.LIGHT).to_dict()
    missing = deepcopy(encoded)
    colors = missing["colors"]
    assert isinstance(colors, dict)
    colors.pop(ColorRole.ACCENT.value)
    with pytest.raises(ValueError, match="missing color roles"):
        AppearanceProfile.from_dict(missing)

    unknown = deepcopy(encoded)
    unknown_colors = unknown["colors"]
    assert isinstance(unknown_colors, dict)
    unknown_colors["surprise_color"] = "#ffffff"
    with pytest.raises(ValueError, match="unknown color role"):
        AppearanceProfile.from_dict(unknown)


def test_profile_colors_are_immutable() -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)

    with pytest.raises(TypeError):
        profile.colors[ColorRole.ACCENT] = "#000000"  # type: ignore[index]


@pytest.mark.parametrize("preset", COLOR_PRESETS, ids=lambda preset: preset.name)
def test_color_preset_round_trips(preset: ColorPreset) -> None:
    profile = preset.profile()

    assert set(profile.colors) == set(ColorRole)
    assert AppearanceProfile.from_dict(profile.to_dict()) == profile


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("name", 7),
        ("name", "two\nlines"),
        ("name", "   "),
        ("name", "x" * 81),
        ("terminal_colors", ["#000000"] * 15),
        ("variant", "sepia"),
        ("schema_version", 9),
        ("schema_version", True),
        ("colors", []),
        ("corner_radius", "9"),
        ("legacy_key", True),
    ],
)
def test_profile_document_rejects_bad_fields(key: str, value: object) -> None:
    document = AppearanceProfile.defaults(ThemeVariant.LIGHT).to_dict()
    document[key] = value

    with pytest.raises(ValueError, match="invalid appearance profile"):
        AppearanceProfile.from_dict(document)


@pytest.mark.parametrize(
    "preset",
    [
        ColorPreset(
            "Big Claro",
            ThemeVariant.LIGHT,
            "#2c64d2",
            "#ffffff",
            "#f4f7fc",
            "#202733",
            "#fcfdff",
            "#e4e8f0",
            "#e7ebf2",
            "#fcfdff",
            ("#c2272d", "#1d7d3e", "#e19b1b", "#2c64d2", "#8048b6"),
        ),
        ColorPreset(
            "Big Escuro",
            ThemeVariant.DARK,
            "#2c64d2",
            "#ffffff",
            "#282e3a",
            "#e3e8f0",
            "#202731",
            "#363e49",
            "#343a46",
            "#3c434e",
            ("#d33a3c", "#61cb7c", "#eebc4a", "#2c64d2", "#be95ec"),
        ),
    ],
    ids=lambda preset: preset.name,
)
def test_defaults_are_the_big_palettes_resolved(preset: ColorPreset) -> None:
    """The defaults are stored resolved; the design system states them as eight values."""
    assert AppearanceProfile.defaults(preset.variant).colors == preset.profile().colors
