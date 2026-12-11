import errno
import os
from functools import partial
from pathlib import Path

import pytest
from bigstyle.depth import ButtonShape, ButtonSize, DepthPreferences, Look
from bigstyle.desktop import undo_edits
from bigstyle.firefox import (
    firefox_edits,
    firefox_profiles,
    firefox_roots,
    firefox_undo,
    window_buttons_chrome,
    with_chrome,
    with_pref,
    without_chrome,
    without_pref,
)
from bigstyle.gtk import ensure_import
from bigstyle.model import AppearanceProfile, ThemeVariant
from bigstyle.storage import MAX_CONFIG_BYTES, read_text
from bigstyle.transaction import Edit, Plan, UserPaths, apply, restore

_LIGHT = AppearanceProfile.defaults(ThemeVariant.LIGHT)


def _paths(tmp_path: Path) -> UserPaths:
    return UserPaths(
        tmp_path / "config", tmp_path / "data", tmp_path / "state", tmp_path / "mozilla"
    )


def _profiles_ini(root: Path, *entries: tuple[str, str]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    sections = [
        f"[Profile{index}]\nName=p{index}\nIsRelative={relative}\nPath={path}\n"
        for index, (path, relative) in enumerate(entries)
    ]
    (root / "profiles.ini").write_text("\n".join(sections))


def test_profiles_stay_inside_their_root(tmp_path: Path) -> None:
    root = tmp_path / "mozilla"
    (root / "abc.default").mkdir(parents=True)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (root / "linked").symlink_to(outside)
    _profiles_ini(
        root,
        ("abc.default", "1"),
        ("missing.default", "1"),
        ("linked", "1"),
        (str(outside), "0"),
        ("../elsewhere", "1"),
    )

    assert firefox_profiles(_paths(tmp_path)) == (root / "abc.default",)


@pytest.mark.parametrize("damage", ["link loop", "not UTF-8", "past the cap", "EACCES"])
def test_unreadable_profiles_ini_skips_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    """profiles.ini is Firefox's: one BigStyle cannot read skips its root, never the other."""
    readable = tmp_path / "config" / "mozilla" / "firefox"
    (readable / "abc.default").mkdir(parents=True)
    _profiles_ini(readable, ("abc.default", "1"))
    root = tmp_path / "mozilla"
    (root / "xyz.default").mkdir(parents=True)
    _profiles_ini(root, ("xyz.default", "1"))
    unreadable = root / "profiles.ini"
    if damage == "link loop":
        unreadable.unlink()
        unreadable.symlink_to(unreadable)
    elif damage == "not UTF-8":
        unreadable.write_bytes(b"[Profile0]\nName=\xff\nPath=xyz.default\n")
    elif damage == "past the cap":
        with unreadable.open("r+b") as ini:
            ini.truncate(MAX_CONFIG_BYTES + 1)
    else:
        # Root, as in the CI container, opens a file whatever its mode.
        def refuse(path: Path) -> str:
            if path == unreadable:
                raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(path))
            return read_text(path)

        monkeypatch.setattr("bigstyle.firefox.read_text", refuse)

    assert firefox_profiles(_paths(tmp_path)) == (readable / "abc.default",)


def test_linked_profile_left_alone(tmp_path: Path) -> None:
    root = tmp_path / "mozilla"
    (root / "abc.default").mkdir(parents=True)
    (root / "linked").symlink_to(root / "abc.default")
    _profiles_ini(root, ("linked", "1"))

    assert firefox_profiles(_paths(tmp_path)) == ()


def test_flat_round_buttons_write_nothing() -> None:
    assert window_buttons_chrome(_LIGHT, DepthPreferences(look=Look.FLAT)) == ""


def test_large_square_restyles_titlebar_buttons() -> None:
    rules = window_buttons_chrome(
        _LIGHT, DepthPreferences(button_shape=ButtonShape.SQUARE, button_size=ButtonSize.LARGE)
    )

    assert "--titlebar-button-size: 28px !important;" in rules
    assert "border-radius: 7px !important;" in rules


def test_raised_finish_keeps_glyph_on_top() -> None:
    rules = window_buttons_chrome(_LIGHT, DepthPreferences(look=Look.SOFT))

    assert "-moz-symbolic-icon(window-close-symbolic), linear-gradient(" in rules
    assert "box-shadow: 0 1px 3px rgba(0, 0, 0," in rules


def test_integrated_buttons_fill_the_bar() -> None:
    rules = window_buttons_chrome(
        _LIGHT, DepthPreferences(look=Look.FLAT, button_shape=ButtonShape.INTEGRATED)
    )

    assert "align-items: stretch !important;" in rules
    assert "width: 44px !important;" in rules


def test_chrome_block_keeps_the_person_rules() -> None:
    mine = "#nav-bar { color: red; }\n"
    applied = with_chrome(mine, ".titlebar-button { }")

    assert applied.startswith(mine.rstrip("\n"))
    assert with_chrome(applied, ".titlebar-button { }") == applied
    assert without_chrome(applied) == mine
    assert with_chrome("", "") == ""


def test_pref_line_comes_and_goes() -> None:
    mine = 'user_pref("browser.startup.page", 3);\n'
    applied = with_pref(mine, True)

    assert applied.count("legacyUserProfileCustomizations") == 1
    assert with_pref(applied, True) == applied
    assert without_pref(applied) == mine
    assert with_pref(mine, False) == mine
    assert with_pref("", False) == ""


@pytest.mark.parametrize("mine", ["\n#nav-bar { color: red; }\n\n", "#nav-bar { color: red; }"])
def test_files_needing_nothing_stay_as_found(mine: str) -> None:
    """Restore takes out only what apply added, so apply changes no byte where it adds nothing."""
    assert with_chrome(mine, "") == mine
    assert with_pref(mine, False) == mine


def test_every_profile_gets_both_files(tmp_path: Path) -> None:
    root = tmp_path / "mozilla"
    (root / "abc.default").mkdir(parents=True)
    _profiles_ini(root, ("abc.default", "1"))
    depth = DepthPreferences(look=Look.FLAT, button_shape=ButtonShape.ICON)

    edits = firefox_edits(_paths(tmp_path), _LIGHT, depth)

    profile = root / "abc.default"
    assert set(edits) == {profile / "chrome" / "userChrome.css", profile / "user.js"}
    assert "background-color: transparent" in edits[profile / "chrome" / "userChrome.css"].apply("")
    assert "legacyUserProfileCustomizations" in edits[profile / "user.js"].apply("")


class _NoDesktop:
    available = False

    def read(self, key: str) -> str | None:
        return None

    def write(self, key: str, value: str | None) -> None:
        raise AssertionError("no desktop settings in this test")


def test_restore_leaves_profile_as_found(tmp_path: Path) -> None:
    root = tmp_path / "mozilla"
    profile = root / "abc.default"
    profile.mkdir(parents=True)
    _profiles_ini(root, ("abc.default", "1"))
    (profile / "user.js").write_text('user_pref("browser.startup.page", 3);\n')
    paths = _paths(tmp_path)
    depth = DepthPreferences(button_shape=ButtonShape.SQUARE)

    apply(paths, Plan(edits=firefox_edits(paths, _LIGHT, depth)), _NoDesktop())
    assert "border-radius: 6px" in (profile / "chrome" / "userChrome.css").read_text()
    assert "legacyUserProfileCustomizations" in (profile / "user.js").read_text()

    assert restore(paths, partial(undo_edits, paths), _NoDesktop()) == []
    assert not (profile / "chrome" / "userChrome.css").exists()
    assert (profile / "user.js").read_text() == 'user_pref("browser.startup.page", 3);\n'


def test_profile_dropped_from_list_restored(tmp_path: Path) -> None:
    root = tmp_path / "mozilla"
    profile = root / "abc.default"
    profile.mkdir(parents=True)
    _profiles_ini(root, ("abc.default", "1"))
    (profile / "user.js").write_text('user_pref("browser.startup.page", 3);\n')
    paths = _paths(tmp_path)
    apply(
        paths,
        Plan(edits=firefox_edits(paths, _LIGHT, DepthPreferences(button_shape=ButtonShape.SQUARE))),
        _NoDesktop(),
    )
    _profiles_ini(root)

    assert restore(paths, partial(undo_edits, paths), _NoDesktop()) == []

    assert not (profile / "chrome" / "userChrome.css").exists()
    assert (profile / "user.js").read_text() == 'user_pref("browser.startup.page", 3);\n'


def test_restore_removes_another_sessions_edits(tmp_path: Path) -> None:
    """A session with other XDG directories restores the files the first one edited."""
    root = tmp_path / "mozilla"
    profile = root / "abc.default"
    profile.mkdir(parents=True)
    _profiles_ini(root, ("abc.default", "1"))
    first = _paths(tmp_path)
    gtk_css = first.config_home / "gtk-3.0" / "gtk.css"
    gtk_css.parent.mkdir(parents=True)
    gtk_css.write_text("/* mine */\n")
    edits = {
        **firefox_edits(first, _LIGHT, DepthPreferences(button_shape=ButtonShape.SQUARE)),
        gtk_css: Edit(ensure_import),
    }
    apply(first, Plan(edits=edits), _NoDesktop())
    second = UserPaths(tmp_path / "other", first.data_home, first.state_home, tmp_path / "gone")

    assert restore(second, partial(undo_edits, second), _NoDesktop()) == []

    assert gtk_css.read_text() == "/* mine */\n"
    assert not (profile / "user.js").exists()
    assert not (profile / "chrome" / "userChrome.css").exists()


def test_firefox_undo_knows_its_files(tmp_path: Path) -> None:
    root = tmp_path / "mozilla"
    take_out = firefox_undo(firefox_roots(_paths(tmp_path)))

    assert take_out(root / "abc.default" / "user.js") is without_pref
    assert take_out(tmp_path / "elsewhere" / "user.js") is None


@pytest.mark.parametrize("compositor_shadows", [True, False])
def test_menus_leave_shadow_to_compositor(tmp_path: Path, compositor_shadows: bool) -> None:
    root = tmp_path / "mozilla"
    (root / "abc.default").mkdir(parents=True)
    _profiles_ini(root, ("abc.default", "1"))
    # Firefox's own buttons: only the menus can need a sheet.
    depth = DepthPreferences(look=Look.FLAT)

    edits = firefox_edits(_paths(tmp_path), _LIGHT, depth, compositor_shadows=compositor_shadows)

    profile = root / "abc.default"
    chrome = edits[profile / "chrome" / "userChrome.css"].apply("")
    # Firefox's popup.css draws a menu's shadow from these two, in a margin of the second.
    assert ("--panel-box-shadow: none" in chrome) is compositor_shadows
    assert ("--panel-box-shadow-margin: 0px" in chrome) is compositor_shadows
    allowed = "legacyUserProfileCustomizations" in edits[profile / "user.js"].apply("")
    assert allowed is compositor_shadows


def test_profiles_are_named_under_their_root(tmp_path: Path) -> None:
    target = tmp_path / "home-mozilla"
    (target / "abc.default").mkdir(parents=True)
    (tmp_path / "mozilla").symlink_to(target)
    root = tmp_path / "mozilla"
    _profiles_ini(root, (str(target / "abc.default"), "0"), ("abc.default/../abc.default", "1"))
    paths = _paths(tmp_path)

    assert firefox_profiles(paths) == (root / "abc.default",)
    depth = DepthPreferences(button_shape=ButtonShape.SQUARE)
    apply(paths, Plan(edits=firefox_edits(paths, _LIGHT, depth)), _NoDesktop())
    apply(paths, Plan(edits=firefox_edits(paths, _LIGHT, depth)), _NoDesktop())
    assert restore(paths, partial(undo_edits, paths), _NoDesktop()) == []
    assert not (target / "abc.default" / "user.js").exists()
