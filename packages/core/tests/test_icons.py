"""What is offered as an icon set, and which directory name gets written."""

from pathlib import Path

import pytest
from bigstyle.depth import DepthPreferences
from bigstyle.desktop import style_plan
from bigstyle.icons import (
    icon_roots,
    icon_set_base,
    icon_set_installed,
    icon_theme_variant,
    installed_icon_sets,
    resolve_icon_set,
)
from bigstyle.model import AppearanceProfile, ThemeVariant
from bigstyle.transaction import UserPaths

LIGHT = AppearanceProfile.defaults(ThemeVariant.LIGHT)
DARK = AppearanceProfile.defaults(ThemeVariant.DARK)


def _write(root: Path, name: str, body: str) -> None:
    (root / name).mkdir(parents=True, exist_ok=True)
    (root / name / "index.theme").write_text(body)


def _icon_set(name: str = "Set", *, hidden: bool = False) -> str:
    return f"[Icon Theme]\nName={name}\nDirectories=16x16/apps,22x22/apps\n" + (
        "Hidden=true\n" if hidden else ""
    )


_CURSOR_THEME = "[Icon Theme]\nName=Pointers\nComment=cursors only\n"


@pytest.fixture
def tree(tmp_path: Path) -> dict[str, object]:
    """A fabricated icon tree with every shape a real system has.

    Cursor themes sit beside icon sets, fallback themes are marked hidden, and
    families ship one, two or three lightnesses. None of that is visible from a
    directory listing, so it is all reproduced here rather than depending on
    what is installed.
    """
    system = tmp_path / "usr" / "share" / "icons"
    home = tmp_path / "home" / ".local" / "share" / "icons"
    _write(system, "Papery", _icon_set("Papery"))
    _write(system, "Papery-dark", _icon_set("Papery Dark"))
    _write(system, "Papery-light", _icon_set("Papery Light"))
    # A family with no light sibling, which is why resolving has to fall back.
    _write(system, "Plainish", _icon_set("Plainish"))
    _write(system, "Plainish-dark", _icon_set("Plainish Dark"))
    # Papirus spells its siblings with a capital.
    _write(system, "Capital", _icon_set("Capital"))
    _write(system, "Capital-Dark", _icon_set("Capital Dark"))
    # The fallback every other set inherits from: not a choice.
    _write(system, "Fallback", _icon_set("Fallback", hidden=True))
    # A cursor theme declares no directories, and that is the only reliable
    # difference between it and an icon set.
    _write(system, "Pointers", _CURSOR_THEME)
    # A directory with no index at all, and one that is not a theme.
    (system / "NotATheme").mkdir(parents=True)
    _write(system, "Broken", "this is not an ini file at all\n")
    # The same name installed in the home directory, which the icon loader
    # searches first.
    _write(home, "Papery", _icon_set("Papery from home"))
    _write(home, "Homely", _icon_set("Homely"))
    return {
        "environment": {
            "HOME": str(tmp_path / "home"),
            "XDG_DATA_HOME": str(home.parent),
            # The machine's own icon directories must not leak into any of
            # this: every shape being tested is fabricated above.
            "XDG_DATA_DIRS": str(system.parent),
        },
        "system": system,
        "home": home,
    }


def _bases(tree: dict[str, object]) -> list[str]:
    return [entry.base for entry in installed_icon_sets(tree["environment"])]  # type: ignore[arg-type]


def test_cursor_theme_hidden_from_icon_sets(tree: dict[str, object]) -> None:
    """It is an icon directory too, and only the missing Directories tells them apart.

    Bibata, breeze_cursors and default all sit beside the icon sets on a real
    system and would otherwise be offered as ones.
    """
    assert "Pointers" not in _bases(tree)


def test_hidden_fallback_theme_never_offered(tree: dict[str, object]) -> None:
    assert "Fallback" not in _bases(tree)


def test_family_is_one_entry(tree: dict[str, object]) -> None:
    """Offering the directories would show one set as three choices.

    And picking the dark one under a light theme would be silently corrected on
    the way out, so the extra entries are not even different answers.
    """
    bases = _bases(tree)

    assert bases.count("Papery") == 1
    assert "Papery-dark" not in bases
    assert "Papery-light" not in bases


def test_bad_index_costs_one_entry(
    tree: dict[str, object],
) -> None:
    bases = _bases(tree)

    assert "Broken" not in bases
    assert "NotATheme" not in bases
    assert bases, "the readable sets are still offered"


def test_home_set_replaces_system_set(
    tree: dict[str, object],
) -> None:
    """The icon loader searches the home first, so the list must not show two."""
    sets = installed_icon_sets(tree["environment"])  # type: ignore[arg-type]
    papery = [entry for entry in sets if entry.base == "Papery"]

    assert len(papery) == 1
    assert papery[0].label == "Papery from home"


def test_the_list_reads_in_label_order(tree: dict[str, object]) -> None:
    labels = [entry.label for entry in installed_icon_sets(tree["environment"])]  # type: ignore[arg-type]

    assert labels == sorted(labels, key=str.casefold)


def test_unnamed_set_offered_by_directory(tmp_path: Path) -> None:
    """Two of the sets shipped here carry no friendlier name than the folder."""
    root = tmp_path / "icons"
    _write(root, "bigicons-papient", "[Icon Theme]\nDirectories=16x16/apps\n")
    environment = {
        "HOME": str(tmp_path),
        "XDG_DATA_HOME": str(tmp_path),
        "XDG_DATA_DIRS": str(tmp_path / "nowhere"),
    }

    assert [entry.label for entry in installed_icon_sets(environment)] == ["bigicons-papient"]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Papery", "Papery"),
        ("Papery-dark", "Papery"),
        ("Papery-light", "Papery"),
        ("Papery-DARK", "Papery"),
        ("  Papery-dark  ", "Papery"),
        ("Papery-darker", "Papery-darker"),
        ("dark", "dark"),
    ],
)
def test_the_family_of_a_directory_name(name: str, expected: str) -> None:
    assert icon_set_base(name) == expected


def test_resolving_picks_the_suiting_sibling(
    tree: dict[str, object],
) -> None:
    environment = tree["environment"]

    assert resolve_icon_set("Papery", LIGHT, environment) == "Papery"  # type: ignore[arg-type]
    assert resolve_icon_set("Papery", DARK, environment) == "Papery-dark"  # type: ignore[arg-type]
    assert resolve_icon_set("Capital", DARK, environment) == "Capital-Dark"  # type: ignore[arg-type]


def test_resolving_falls_back_without_dark_sibling(
    tree: dict[str, object],
) -> None:
    """Giving it the only set it has beats giving it nothing.

    A real family ships this shape: `bigicons-papirus` has a dark sibling and
    `oxygen` has none, and refusing the second would leave a choice that cannot
    be applied.
    """
    assert resolve_icon_set("Homely", DARK, tree["environment"]) == "Homely"  # type: ignore[arg-type]


def test_resolving_refuses_a_missing_family(
    tree: dict[str, object],
) -> None:
    """Naming a set that is not there leaves the session with no icons at all."""
    assert resolve_icon_set("Nothing", LIGHT, tree["environment"]) is None  # type: ignore[arg-type]
    assert not icon_set_installed("Nothing", tree["environment"])  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("current", "profile", "expected"),
    [
        ("Papery", LIGHT, "Papery"),
        ("Papery", DARK, "Papery-dark"),
        ("Papery-light", DARK, "Papery-dark"),
        ("Papery-dark", LIGHT, "Papery"),
    ],
)
def test_set_variant_follows_the_theme(
    current: str, profile: AppearanceProfile, expected: str
) -> None:
    """A Papirus-derived set bakes its glyph color rather than following the palette.

    The light set's #444444 on a #272e25 window measures 1.43:1 and the dark
    set's #dfdfdf measures 10.48:1, so a dark theme has to name the dark sibling
    or the glyphs go missing.
    """
    assert icon_theme_variant(current, profile) == expected


def _planned_icon_theme(
    tree: dict[str, object],
    tmp_path: Path,
    profile: AppearanceProfile,
    chosen: str | None,
    current: str,
) -> str | None:
    paths = UserPaths(tmp_path / "config", tmp_path / "data", tmp_path / "state")
    (paths.config_home).mkdir(parents=True)
    (paths.config_home / "kdeglobals").write_text(f"[Icons]\nTheme={current}\n")
    plan = style_plan(
        paths,
        profile,
        DepthPreferences(),
        icon_set=chosen,
        environment=tree["environment"],  # type: ignore[arg-type]
    )
    return plan.keys[paths.config_home / "kdeglobals"].get("Icons", {}).get("Theme")


@pytest.mark.parametrize(
    ("chosen", "current", "expected"),
    [
        ("Plainish", "Papery", "Plainish-dark"),
        (None, "Papery", "Papery-dark"),
        (None, "Missing", None),
    ],
)
def test_written_icon_theme_suits_the_theme(
    tree: dict[str, object], tmp_path: Path, chosen: str | None, current: str, expected: str | None
) -> None:
    assert _planned_icon_theme(tree, tmp_path, DARK, chosen, current) == expected


@pytest.mark.parametrize("data_home", ["", "relative/share", "{root}/share"])
def test_home_root_is_the_data_home(tmp_path: Path, data_home: str) -> None:
    environment = {"HOME": str(tmp_path), "XDG_DATA_HOME": data_home.format(root=tmp_path)}

    roots = icon_roots(environment)

    assert roots[0] == UserPaths.from_environment(environment).data_home / "icons"
