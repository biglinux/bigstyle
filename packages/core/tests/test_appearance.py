from dataclasses import replace
from pathlib import Path

import pytest
from bigstyle.appearance import (
    Appearance,
    ProfileEntry,
    all_profile_entries,
    read_appearance,
    toolkit_font,
    with_chosen_intensity,
    with_theme,
    with_variant,
)
from bigstyle.color_math import contrast_ratio, perceptual_lightness
from bigstyle.depth import DepthPreferences, Layout, Look
from bigstyle.flatpak import FlatpakAccess
from bigstyle.model import AppearanceProfile, ColorRole, ThemeVariant
from bigstyle.presets import Intensity, intensity_of, with_accent, with_intensity
from bigstyle.storage import save_profile
from bigstyle.transaction import UserPaths
from bigstyle.typography import FontFace, Typography


def _draft() -> Appearance:
    return Appearance(
        AppearanceProfile.defaults(ThemeVariant.LIGHT),
        DepthPreferences(),
        Typography.defaults(),
        FlatpakAccess(),
        "",
    )


def test_changes_are_counted_per_setting() -> None:
    applied = _draft()
    draft = replace(
        applied,
        profile=AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(
            corner_radius=0, window_border=applied.profile.window_border
        ),
        depth=DepthPreferences(look=Look.GLAZED, layout=Layout.LAYERS),
    )

    assert draft.changed(applied) == ("theme", "corners", "depth")
    assert applied.changed(applied) == ()


def test_toolkit_font_outside_range_is_none() -> None:
    assert toolkit_font("Noto Sans Bold 11") == FontFace("Noto Sans", 11)
    assert toolkit_font("Noto Sans 30") is None
    assert toolkit_font("") is None


def _dark() -> Appearance:
    return replace(_draft(), profile=AppearanceProfile.defaults(ThemeVariant.DARK))


def _entry(name: str) -> ProfileEntry:
    return next(entry for entry in all_profile_entries(()) if entry.profile.name == name)


def test_intensity_moves_the_worn_scheme() -> None:
    soft = with_chosen_intensity(_dark(), ThemeVariant.DARK, Intensity.SOFT, ())

    window = soft.profile.color(ColorRole.WINDOW_BG)
    assert abs(perceptual_lightness(window) - 26) < 0.5
    assert contrast_ratio(soft.profile.color(ColorRole.WINDOW_FG), window) >= 4.5
    assert intensity_of(soft.profile, _entry("Big Escuro").profile) is Intensity.SOFT
    assert soft.changed(_dark()) == ("theme", "intensity")


def test_intensity_follows_a_theme_change() -> None:
    soft = with_chosen_intensity(_dark(), ThemeVariant.DARK, Intensity.SOFT, ())

    dracula = with_theme(soft, _entry("Dracula"))

    assert abs(perceptual_lightness(dracula.profile.color(ColorRole.WINDOW_BG)) - 26) < 0.5


def test_other_scheme_waits_its_turn() -> None:
    bright = with_chosen_intensity(_dark(), ThemeVariant.LIGHT, Intensity.STRONG, ())

    assert bright.profile == _dark().profile
    light = with_variant(bright, ThemeVariant.LIGHT, ())
    assert abs(perceptual_lightness(light.profile.color(ColorRole.WINDOW_BG)) - 99) < 0.5


def _paths(root: Path) -> UserPaths:
    return UserPaths(root / "config", root / "data", root / "state")


def test_unreadable_parts_are_named(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    paths.state.mkdir(parents=True)
    paths.profile.write_text("{not json", encoding="utf-8")
    paths.config_home.mkdir()
    (paths.config_home / "kdeglobals").write_bytes("[Icons]\nTheme=Papirús\n".encode("latin-1"))

    appearance, problems = read_appearance(paths, (), dark=True, font=None, icon_theme="breeze")

    assert sorted(problems) == ["fonts", "icons", "theme"]
    assert appearance.profile == AppearanceProfile.defaults(ThemeVariant.DARK)


def test_missing_files_are_no_problem(tmp_path: Path) -> None:
    _appearance, problems = read_appearance(
        _paths(tmp_path), (), dark=False, font=None, icon_theme=""
    )

    assert problems == {}


@pytest.mark.parametrize(
    ("accent", "intensity", "read"),
    [
        ("#123456", Intensity.NORMAL, "#123456"),
        ("#c88800", Intensity.NORMAL, "#c88800"),
        (None, Intensity.STRONG, None),
        ("#123456", Intensity.SOFT, "#123456"),
    ],
)
def test_accent_reads_back_as_chosen(
    tmp_path: Path, accent: str | None, intensity: Intensity, read: str | None
) -> None:
    paths = _paths(tmp_path)
    theme = AppearanceProfile.defaults(ThemeVariant.DARK)
    worn = with_intensity(theme, intensity)
    save_profile(paths.profile, worn if accent is None else with_accent(worn, accent))

    appearance, problems = read_appearance(paths, (), dark=True, font=None, icon_theme="")

    assert problems == {}
    assert appearance.accent == read
    assert appearance.depth.dark_intensity is intensity
