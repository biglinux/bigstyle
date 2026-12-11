"""The icon overlay that gives GTK the accent KDE paints itself."""

import os
from pathlib import Path

from bigstyle.depth import DepthPreferences
from bigstyle.desktop import capture_icon_set, style_plan
from bigstyle.icon_accent import accent_overlay, overlay_name, prune_overlays, stale_overlays
from bigstyle.icons import icon_set_installed
from bigstyle.model import AppearanceProfile, ColorRole, ThemeVariant
from bigstyle.transaction import UserPaths

FOLDER = (
    '<svg><defs><style id="current-color-scheme" type="text/css">'
    ".ColorScheme-Highlight {color:#3584e4;}</style></defs>"
    '<rect class="ColorScheme-Highlight" style="fill:currentColor"/></svg>'
)
PLAIN = '<svg><rect style="fill:#808080"/></svg>'
INDEX = """\
[Icon Theme]
Name=Folders
Inherits=hicolor
Directories=16x16/places,16x16/actions,16x16/symbolic/places

[16x16/places]
Size=16
Context=Places
Type=Fixed
"""


def _icon_set(root: Path) -> Path:
    theme = root / "usr/share/icons/Folders"
    for directory, name, body in (
        ("16x16/places", "folder.svg", FOLDER),
        ("16x16/places", "user-trash.svg", PLAIN),
        ("16x16/actions", "go-home.svg", FOLDER),
        ("16x16/symbolic/places", "folder-symbolic.svg", FOLDER),
    ):
        (theme / directory).mkdir(parents=True, exist_ok=True)
        (theme / directory / name).write_text(body)
    (theme / "index.theme").write_text(INDEX)
    return theme


def _environment(root: Path) -> dict[str, str]:
    return {"HOME": str(root / "home"), "XDG_DATA_DIRS": str(root / "usr/share")}


def test_folders_take_the_accent(tmp_path: Path) -> None:
    _icon_set(tmp_path)
    data_home = tmp_path / "home/.local/share"

    files = accent_overlay("Folders", "#076678", data_home, _environment(tmp_path))

    overlay = data_home / "icons" / overlay_name("Folders", "#076678")
    assert set(files) == {overlay / "16x16/places/folder.svg", overlay / "index.theme"}
    assert b"color:#076678" in files[overlay / "16x16/places/folder.svg"]
    index = files[overlay / "index.theme"].decode()
    assert "Inherits=Folders" in index
    assert "Directories=16x16/places" in index
    assert "[16x16/places]\nSize=16" in index


def test_accent_follows_links_skips_fifos(tmp_path: Path) -> None:
    """A FIFO named like an icon would block the apply; a linked icon is a real one."""
    theme = _icon_set(tmp_path)
    places = theme / "16x16/places"
    (places / "folder-open.svg").symlink_to("folder.svg")
    os.mkfifo(places / "folder-remote.svg")
    data_home = tmp_path / "home/.local/share"

    files = accent_overlay("Folders", "#076678", data_home, _environment(tmp_path))

    overlay = data_home / "icons" / overlay_name("Folders", "#076678") / "16x16/places"
    assert {path.name for path in files if path.parent == overlay} == {
        "folder.svg",
        "folder-open.svg",
    }


def test_overlay_keeps_follows_color_scheme(tmp_path: Path) -> None:
    theme = _icon_set(tmp_path)
    (theme / "index.theme").write_text(
        INDEX.replace("Inherits=hicolor\n", "Inherits=hicolor\nFollowsColorScheme=true\n")
    )
    data_home = tmp_path / "home/.local/share"

    files = accent_overlay("Folders", "#076678", data_home, _environment(tmp_path))

    index = files[data_home / "icons" / overlay_name("Folders", "#076678") / "index.theme"]
    assert "FollowsColorScheme=true" in index.decode()


def test_accentless_set_gets_no_overlay(tmp_path: Path) -> None:
    theme = _icon_set(tmp_path)
    (theme / "16x16/places/folder.svg").write_text(PLAIN)

    files = accent_overlay("Folders", "#076678", tmp_path / "data", _environment(tmp_path))

    assert files == {}


def test_directories_stay_inside_overlay(tmp_path: Path) -> None:
    theme = _icon_set(tmp_path)
    outside = tmp_path / "outside" / "places"
    outside.mkdir(parents=True)
    (outside / "folder.svg").write_text(FOLDER)
    climbing = "/".join([".."] * 4 + ["outside", "places"])
    (theme / "index.theme").write_text(INDEX.replace("16x16/actions", f"{climbing},{outside}"))
    data_home = tmp_path / "home/.local/share"

    files = accent_overlay("Folders", "#076678", data_home, _environment(tmp_path))

    overlay = data_home / "icons" / overlay_name("Folders", "#076678")
    assert set(files) == {overlay / "16x16/places/folder.svg", overlay / "index.theme"}
    assert "outside" not in files[overlay / "index.theme"].decode()


def test_theme_name_is_one_directory(tmp_path: Path) -> None:
    _icon_set(tmp_path)
    environment = _environment(tmp_path)
    data_home = tmp_path / "home/.local/share"
    names = (str(tmp_path / "usr/share/icons/Folders"), "../icons/Folders", "Folders/..", ".", "")

    for name in names:
        assert not icon_set_installed(name, environment), name
        assert accent_overlay(name, "#076678", data_home, environment) == {}, name


def test_other_overlays_are_removed(tmp_path: Path) -> None:
    """An overlay names itself and hides; a set a person installed under such a name does not."""
    icons = tmp_path / "icons"
    for name in ("Folders-accent-076678", "Folders-accent-3584e4", "Folders"):
        (icons / name).mkdir(parents=True)
        (icons / name / "index.theme").write_text(f"[Icon Theme]\nName={name}\nHidden=true\n")
    for name, index in (
        ("Mine-accent-123456", "Name=Mine\nHidden=true\n"),
        ("Shown-accent-654321", "Name=Shown-accent-654321\n"),
    ):
        (icons / name).mkdir()
        (icons / name / "index.theme").write_text(f"[Icon Theme]\n{index}")

    stale = stale_overlays(tmp_path, keep=icons / "Folders-accent-076678")

    assert set(stale) == {icons / "Folders-accent-3584e4/index.theme"}


def test_linked_overlay_is_never_stale(tmp_path: Path) -> None:
    """Apply removes the stale files: none may be reached through a link."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "index.theme").write_text("[Icon Theme]\n")
    icons = tmp_path / "icons"
    icons.mkdir()
    (icons / "Folders-accent-3584e4").symlink_to(elsewhere)

    assert stale_overlays(tmp_path, keep=None) == {}


def test_both_toolkits_name_the_overlay(tmp_path: Path) -> None:
    _icon_set(tmp_path)
    environment = _environment(tmp_path)
    paths = UserPaths.from_environment(environment)
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)

    plan = style_plan(
        paths, profile, DepthPreferences(), icon_set="Folders", environment=environment
    )

    overlay = overlay_name("Folders", profile.color(ColorRole.ACCENT_BG))
    assert plan.keys[paths.config_home / "kdeglobals"]["Icons"]["Theme"] == overlay
    gtk = plan.keys[paths.config_home / "gtk-4.0/settings.ini"]["Settings"]
    assert gtk["gtk-icon-theme-name"] == overlay
    assert plan.settings["icon-theme"] == f"'{overlay}'"


def test_overlay_reads_back_as_its_set(tmp_path: Path) -> None:
    _icon_set(tmp_path)
    environment = _environment(tmp_path)
    paths = UserPaths.from_environment(environment)
    dark = AppearanceProfile.defaults(ThemeVariant.DARK)
    kdeglobals = paths.config_home / "kdeglobals"
    kdeglobals.parent.mkdir(parents=True)
    kdeglobals.write_text("[Icons]\nTheme=Folders-accent-076678\n")

    plan = style_plan(paths, dark, DepthPreferences(), environment=environment)

    assert capture_icon_set(paths) == "Folders"
    assert plan.keys[kdeglobals]["Icons"]["Theme"] == overlay_name(
        "Folders", dark.color(ColorRole.HIGHLIGHT)
    )


def test_emptied_overlays_leave_no_directories(tmp_path: Path) -> None:
    icons = tmp_path / "icons"
    (icons / "Folders-accent-3584e4/16x16/places").mkdir(parents=True)
    (icons / "Folders-accent-076678/16x16/places").mkdir(parents=True)
    (icons / "Folders-accent-076678/index.theme").write_text("[Icon Theme]\n")
    (icons / "Folders/16x16").mkdir(parents=True)

    prune_overlays(tmp_path)

    assert sorted(path.name for path in icons.iterdir()) == ["Folders", "Folders-accent-076678"]


def test_prune_leaves_linked_overlay_alone(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "16x16/places").mkdir(parents=True)
    icons = tmp_path / "icons"
    icons.mkdir()
    (icons / "Folders-accent-3584e4").symlink_to(elsewhere)

    prune_overlays(tmp_path)

    assert (elsewhere / "16x16/places").is_dir()
