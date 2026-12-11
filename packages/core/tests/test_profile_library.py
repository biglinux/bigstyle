import json
from pathlib import Path

import pytest
from bigstyle.color_math import contrast_ratio, relative_luminance
from bigstyle.depth import DepthPreferences
from bigstyle.model import (
    TEXT_CONTRAST_FLOOR,
    TEXT_ON_PLANE,
    AppearanceProfile,
    ColorRole,
    ThemeVariant,
)
from bigstyle.presets import COLOR_PRESETS, LIGHT_COLOR_PRESETS, ColorPreset
from bigstyle.profile_library import (
    ProfileLibrary,
    load_profile_library,
    save_profile_library,
    unique_profile_name,
    unreadable_library_path,
)
from bigstyle.storage import UnsupportedFormat
from bigstyle.transaction import UserPaths


def _paths(tmp_path: Path) -> UserPaths:
    return UserPaths(tmp_path / "config", tmp_path / "data", tmp_path / "state")


def test_library_round_trip_versioned_atomic(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    path = paths.profile_library
    profile = AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(
        name="My Dark",
    )
    library = ProfileLibrary((profile,))

    assert save_profile_library(paths, lambda _library: library) == library

    assert load_profile_library(path) == library
    encoded = json.loads(path.read_text())
    assert encoded["schema_version"] == 1


def test_missing_profile_library_is_empty(tmp_path: Path) -> None:
    assert load_profile_library(tmp_path / "missing.json") == ProfileLibrary()


def test_library_rejects_duplicate_names() -> None:
    first = AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(name="Accessible")
    second = AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(name=" accessible ")

    with pytest.raises(ValueError, match="duplicate profile name"):
        ProfileLibrary((first, second))


def test_library_rejects_invalid_schema(tmp_path: Path) -> None:
    path = tmp_path / "profiles.json"
    path.write_text('{"schema_version": 9, "profiles": []}')
    with pytest.raises(UnsupportedFormat):
        load_profile_library(path)

    path.write_text("[]")
    with pytest.raises(ValueError, match="root must be an object"):
        load_profile_library(path)


def test_save_keeps_an_unreadable_library(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    path = paths.profile_library
    path.parent.mkdir(parents=True)
    path.write_text('{"schema_version": 9, "profiles": []}')

    mine = AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(name="Mine")
    save_profile_library(paths, lambda library: library.add(mine))

    assert unreadable_library_path(path).read_text() == '{"schema_version": 9, "profiles": []}'
    assert load_profile_library(path) == ProfileLibrary((mine,))

    path.write_text('{"schema_version": 10, "profiles": []}')
    save_profile_library(paths, lambda library: library.add(mine))

    assert unreadable_library_path(path).read_text() == '{"schema_version": 9, "profiles": []}'
    assert path.with_name(f"{path.name}.unreadable-2").read_text() == (
        '{"schema_version": 10, "profiles": []}'
    )


def test_unreadable_library_gives_way_to_a_readable_one(tmp_path: Path) -> None:
    """The library BigStyle writes in its place reads back, whatever mode the old one had."""
    paths = _paths(tmp_path)
    path = paths.profile_library
    path.parent.mkdir(parents=True)
    path.write_text('{"schema_version": 9, "profiles": []}')
    path.chmod(0)
    mine = AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(name="Mine")
    other = mine.with_changes(name="Other")

    save_profile_library(paths, lambda library: library.add(mine))
    save_profile_library(paths, lambda library: library.add(other))

    assert load_profile_library(path) == ProfileLibrary((mine, other))


def test_save_refuses_a_library_too_large_to_read_back(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    mine = AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(name="Mine")
    save_profile_library(paths, lambda library: library.add(mine))
    before = paths.profile_library.read_bytes()
    many = tuple(mine.with_changes(name=f"Mine {number}") for number in range(2000))

    with pytest.raises(ValueError, match="bytes"):
        save_profile_library(paths, lambda library: ProfileLibrary(many))

    assert paths.profile_library.read_bytes() == before


@pytest.mark.parametrize(
    "preset", [*LIGHT_COLOR_PRESETS, *COLOR_PRESETS], ids=lambda preset: preset.name
)
def test_published_text_readable_where_read(preset: ColorPreset) -> None:
    """One floor, driven by the same table the high-contrast pass walks.

    Each pair here is a foreground the toolkit paints directly onto the plane
    beside it: adw-gtk3 spends `sidebar_fg_color` on `.sidebar { color: ... }`,
    which every label and every symbolic icon in a sidebar inherits, and it
    paints `accent_fg_color` on `accent_bg_color` for every suggested action and
    every selection.

    Without the single-ink rule, twelve of the twenty-four presets fail at least
    one of these: sidebars from 2.48:1 (Solarized Light) to 4.37:1, accent labels
    down to 2.26:1 (Dracula), the accent read as text down to 2.04:1 (Ayu Light),
    and Solarized Light's body ink short on three of its own four planes. A fix for
    one role at a time cannot hold: a popover-only resolve turns Tokyo Night Day's
    4.44:1 blue into pure #000000 while the card beside it stays blue, so the rule
    and its table live in one place.
    """
    profile = preset.profile()

    for text, planes in TEXT_ON_PLANE:
        for plane in planes:
            ratio = contrast_ratio(profile.color(text), profile.color(plane))
            assert ratio >= TEXT_CONTRAST_FLOOR, f"{text.value} on {plane.value} is {ratio:.2f}:1"


def _lightness(color: str) -> float:
    """Return CIE L* for one color, which is how a plane step is judged."""
    luminance = relative_luminance(color)
    if luminance > 0.008856:
        return 116 * (luminance ** (1 / 3)) - 16
    return 903.3 * luminance


@pytest.mark.parametrize(
    "preset",
    [*LIGHT_COLOR_PRESETS, *COLOR_PRESETS],
    ids=lambda preset: preset.name,
)
def test_sidebar_is_its_own_plane(preset: ColorPreset) -> None:
    """A sidebar the color of the page is a region the mode cannot separate.

    Publishing `sidebar_bg_color` as the window color would render all
    twenty-two with a sidebar 0.00 L* from the page beside it, told apart only by
    the toolkit's own hairline divider.

    Two L* is the floor rather than a target: it is what the faintest authentic
    palette here already states (Nord Snow, 2.12), and repainting a palette to
    beat its own second tier would be inventing color. adw-gtk3's own step
    between `window_bg_color` and `sidebar_bg_color` is 5.20 L*, and most of these
    land between three and seven.

    Contrast ratio is the wrong instrument for this: two planes a person has to
    tell apart differ by lightness, and 2 L* on a near-white pair is a ratio of
    about 1.05 while the same step on a near-black pair is 1.24. L* is the
    measure that means the same thing at both ends.
    """
    profile = preset.profile()
    step = abs(
        _lightness(profile.color(ColorRole.SIDEBAR_BG))
        - _lightness(profile.color(ColorRole.WINDOW_BG))
    )

    assert step >= 2.0, f"sidebar is {step:.2f} L* from the window"


def test_built_in_set_offers_both_sidebars() -> None:
    """Whether a sidebar shares the chrome tone is taste, so both are shipped.

    adw-gtk3 gives `sidebar_bg_color` and `headerbar_bg_color` the same value, and
    read that way a file manager's chrome is one continuous region with the content
    set apart from it. Three planes instead of two is equally defensible and some
    palettes are built for it: Catppuccin's mantle, Gruvbox's bg0_h and bg2,
    Nord's nord2 and nord4, Kanagawa's waveBlue1, Tokyo Night's bg_highlight are
    all tiers their authors publish for exactly this.

    So the floor is on the variety rather than on either answer: a person picking a
    theme has to find both readings in the list. The counts are loose: this fails
    when the set collapses to one reading, as it does when every preset publishes
    the window color here or every preset publishes the chrome tone.
    """
    generated = [*LIGHT_COLOR_PRESETS, *COLOR_PRESETS]
    apart = [preset.name for preset in generated if preset.sidebar != preset.headerbar]
    shared = [preset.name for preset in generated if preset.sidebar == preset.headerbar]

    assert len(apart) >= 5, apart
    assert len(shared) >= 5, shared
    # And a sidebar told apart from the chrome has to be told apart by something a
    # person can see, in lightness or in hue.
    for preset in generated:
        if preset.sidebar == preset.headerbar:
            continue
        profile = preset.profile()
        sidebar = profile.color(ColorRole.SIDEBAR_BG)
        headerbar = profile.color(ColorRole.HEADERBAR_BG)
        step = abs(_lightness(sidebar) - _lightness(headerbar))
        hue = max(
            abs(int(sidebar[index : index + 2], 16) - int(headerbar[index : index + 2], 16))
            for index in (1, 3, 5)
        )
        assert step >= 1.0 or hue >= 8, f"{preset.name}: {step:.2f} L*, {hue} per channel"


@pytest.mark.parametrize(
    "profile",
    [
        AppearanceProfile.defaults(ThemeVariant.LIGHT),
        AppearanceProfile.defaults(ThemeVariant.DARK),
        *(preset.profile() for preset in (*LIGHT_COLOR_PRESETS, *COLOR_PRESETS)),
    ],
    ids=lambda profile: profile.name,
)
def test_text_stays_readable_on_toolkit_overlays(profile: AppearanceProfile) -> None:
    from bigstyle.color_math import mix
    from bigstyle.palette import dim_opacity

    planes = [profile.color(role) for role in (ColorRole.WINDOW_BG, ColorRole.VIEW_BG)]
    ink = profile.color(ColorRole.WINDOW_FG)
    for plane in planes:
        # Buttons, entries and selected rows lay a 15% ink tint over the plane.
        assert contrast_ratio(ink, mix(ink, plane, 15)) >= TEXT_CONTRAST_FLOOR
        dimmed = mix(ink, plane, dim_opacity(profile, DepthPreferences.defaults()))
        assert contrast_ratio(dimmed, plane) >= TEXT_CONTRAST_FLOOR


def test_unique_profile_name_never_silently_overwrites() -> None:
    existing = ("High Contrast", "High Contrast (2)", "Other")

    assert unique_profile_name("High Contrast", existing) == "High Contrast (3)"
    assert unique_profile_name("high contrast", existing) == "high contrast (3)"
    assert unique_profile_name(" New ", existing) == "New"


def test_numbered_name_fits_a_theme_name() -> None:
    longest = "x" * 80

    numbered = unique_profile_name(longest, (longest,))

    assert numbered == f"{'x' * 76} (2)"
    assert (
        AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(name=numbered).name == numbered
    )
