from pathlib import Path

import pytest
from bigstyle.app_schemes import load_app_schemes, set_app_scheme
from bigstyle.appearance import (
    CORNER_STEPS,
    all_profile_entries,
    entries_for_variant,
    nearest_step,
)
from bigstyle.model import (
    MAX_CORNER_RADIUS,
    MIN_CORNER_RADIUS,
    AppearanceProfile,
    ThemeVariant,
)
from bigstyle.operations import import_terminal_palette
from bigstyle.profile_library import ProfileLibrary, load_profile_library, save_profile_library
from bigstyle.transaction import UserPaths
from bigstyle_gui.profile_state import save_theme


def _profiles(count: int) -> tuple[AppearanceProfile, ...]:
    return tuple(
        AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(name=f"Theme {index}")
        for index in range(count)
    )


def test_library_has_big_and_adwaita_variants() -> None:
    entries = all_profile_entries(())

    light_entries = entries_for_variant(entries, ThemeVariant.LIGHT)
    dark_entries = entries_for_variant(entries, ThemeVariant.DARK)

    # 18 themes published light and 8 dark-only ones with their derived light scheme.
    assert len(light_entries) == 26
    assert len({entry.profile.name for entry in light_entries}) == 26
    for name, variant_entries in (
        ("Big Claro", light_entries),
        ("Adwaita", light_entries),
        ("Big Escuro", dark_entries),
        ("Adwaita Dark", dark_entries),
    ):
        assert sum(entry.profile.name == name for entry in variant_entries) == 1
    assert len(dark_entries) >= 5


def test_every_radius_has_a_nearest_step() -> None:
    """The list has to be able to show a value it does not contain.

    The theme editor writes exact figures and a settings file can be edited by
    hand, so a corner radius of eleven has to land somewhere rather than
    throwing or silently showing the first entry. Nearest, and never a failure.
    """
    for value in range(MIN_CORNER_RADIUS, MAX_CORNER_RADIUS + 1):
        index = nearest_step(CORNER_STEPS, value)
        assert 0 <= index < len(CORNER_STEPS)
        chosen = CORNER_STEPS[index].value
        assert all(abs(chosen - value) <= abs(step.value - value) for step in CORNER_STEPS)


def test_every_step_is_a_valid_radius() -> None:
    """A word on screen that the model would reject is a control that throws."""
    for step in CORNER_STEPS:
        assert MIN_CORNER_RADIUS <= step.value <= MAX_CORNER_RADIUS
        AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(corner_radius=step.value)


def test_the_steps_are_ordered_and_distinct() -> None:
    """A person has to tell named steps apart.

    Corners run square to very round, so the list reads in one direction and no
    two entries resolve to the same number.
    """
    corners = [step.value for step in CORNER_STEPS]

    assert corners == sorted(corners)
    assert len(set(corners)) == len(corners)


def test_renamed_theme_keeps_its_programs(tmp_path: Path) -> None:
    paths = UserPaths(tmp_path / "config", tmp_path / "data", tmp_path / "state")
    mine = AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(name="Mine")
    save_profile_library(paths, lambda _library: ProfileLibrary((mine,)))
    set_app_scheme(paths, "bigterminal", "user-mine")

    # "Big Claro" is a built-in theme's name, so the saved one takes the next.
    saved, profile, unpublished, unmoved = save_theme(
        paths, "Mine", mine.with_changes(name="Big Claro")
    )

    assert (profile.name, unpublished, unmoved) == ("Big Claro (2)", None, None)
    assert "user-big-claro-2" in (paths.data_home / "bigstyle" / "schemes.json").read_text()
    assert load_profile_library(paths.profile_library) == saved
    assert load_app_schemes(paths) == {"bigterminal": "user-big-claro-2"}


def test_save_keeps_concurrently_imported_palette(tmp_path: Path) -> None:
    """The window saves over the library on disk, not over the one it read at start."""
    paths = UserPaths(tmp_path / "config", tmp_path / "data", tmp_path / "state")
    palette = tuple(f"#{index:02x}{index:02x}{index:02x}" for index in range(16))
    import_terminal_palette(paths, "Imported", "#101010", "#f0f0f0", palette)

    saved, _profile, _unpublished, _unmoved = save_theme(
        paths, None, AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(name="Mine")
    )

    names = [profile.name for profile in load_profile_library(paths.profile_library).profiles]
    assert names == ["Imported", "Mine"]
    assert load_profile_library(paths.profile_library) == saved


def test_saved_theme_survives_an_unwritable_library(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = UserPaths(tmp_path / "config", tmp_path / "data", tmp_path / "state")

    def refuse(_paths: UserPaths) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("bigstyle_gui.profile_state.publish_schemes", refuse)
    saved, _profile, unpublished, unmoved = save_theme(
        paths, None, AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(name="Mine")
    )

    assert isinstance(unpublished, OSError)
    assert unmoved is None
    assert load_profile_library(paths.profile_library) == saved
