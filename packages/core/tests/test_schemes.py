import fcntl
import json
import os
import re
from xml.etree import ElementTree

import pytest
from bigstyle import operations, schemes
from bigstyle.app_schemes import load_app_schemes, move_app_schemes, set_app_scheme
from bigstyle.contrast import role_refusals
from bigstyle.depth import DepthPreferences, Look
from bigstyle.model import AppearanceProfile, ColorRole, ThemeVariant
from bigstyle.operations import import_terminal_palette, save_theme
from bigstyle.profile_library import ProfileLibrary, load_profile_library, save_profile_library
from bigstyle.schemes import (
    kate_theme,
    library,
    publish_library,
    schemes_css,
    schemes_json,
    sourceview_scheme,
)
from bigstyle.transaction import UserPaths

# What libadwaita derives every surface from; a scheme without one of these
# leaves that part of the window on the system's color.
_REQUIRED = (
    "--window-bg-color",
    "--window-fg-color",
    "--view-bg-color",
    "--view-fg-color",
    "--headerbar-bg-color",
    "--headerbar-fg-color",
    "--sidebar-bg-color",
    "--sidebar-fg-color",
    "--card-bg-color",
    "--card-fg-color",
    "--dialog-bg-color",
    "--dialog-fg-color",
    "--popover-bg-color",
    "--popover-fg-color",
    "--accent-bg-color",
    "--accent-fg-color",
    "--accent-color",
)


_DRACULA_ANSI = (
    "#000000",
    "#ff5555",
    "#50fa7b",
    "#f1fa8c",
    "#bd93f9",
    "#ff79c6",
    "#8be9fd",
    "#bfbfbf",
    "#4d4d4d",
    "#ff6e67",
    "#5af78e",
    "#f4f99d",
    "#caa9fa",
    "#ff92d0",
    "#9aedfe",
    "#e6e6e6",
)


def _paths(root) -> UserPaths:  # type: ignore[no-untyped-def]
    return UserPaths(
        config_home=root / "config", data_home=root / "data", state_home=root / "state"
    )


def test_library_ids_are_unique() -> None:
    schemes = library()
    assert schemes
    ids = [scheme.id for scheme in schemes]
    assert len(set(ids)) == len(ids)
    assert "rose-pine-dawn" in ids and "dracula" in ids


def test_own_themes_join_under_own_ids() -> None:
    mine = AppearanceProfile.defaults(ThemeVariant.DARK)
    made = (mine.with_changes(name="Café"), mine.with_changes(name="Cafe"))
    own = [scheme for scheme in library(made) if scheme.id.startswith("user-")]
    assert [scheme.id for scheme in own] == ["user-cafe", "user-cafe-2"]
    assert json.loads(schemes_json(library(made)))["schemes"][-1]["user"] is True


@pytest.mark.parametrize(
    "depth", [DepthPreferences(look=Look.FLAT), DepthPreferences(look=Look.SOFT)]
)
def test_scheme_blocks_set_libadwaita_sources(depth: DepthPreferences) -> None:
    css = schemes_css(depth)
    blocks = dict(
        re.findall(r"^\.big-scheme-([a-z0-9-]+) \{\n(.*?)\n\}", css, re.DOTALL | re.MULTILINE)
    )
    assert set(blocks) == {scheme.id for scheme in library()}
    for block in blocks.values():
        for variable in _REQUIRED:
            assert f"  {variable}: " in block
    # Only scheme classes: the file is loaded above the user's own gtk.css.
    selectors = re.findall(r"^([^\s/}][^{}]*)\{", css, re.MULTILINE)
    assert all(selector.startswith(".big-scheme-") for selector in selectors)
    assert "@" not in re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)


def test_own_theme_checked_at_more_contrast(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the built-in palettes are known to clear at more contrast; a person's theme
    short there publishes no roles, as its own sheet does."""

    def short_at_more_contrast(roles: dict[str, str], *, more_contrast: bool) -> list[str]:
        return ["ink on base"] if more_contrast else role_refusals(roles, more_contrast=False)

    monkeypatch.setattr("bigstyle.gtk.role_refusals", short_at_more_contrast)
    monkeypatch.setattr("bigstyle.schemes._last_schemes_css", None)
    mine = AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(name="Mine")

    css = schemes_css(DepthPreferences(), library((mine,)))

    blocks = dict(
        re.findall(r"^\.big-scheme-([a-z0-9-]+) \{\n(.*?)\n\}", css, re.DOTALL | re.MULTILINE)
    )
    assert "  --ink: " in blocks["dracula"]
    assert "  --ink: " not in blocks["user-mine"]


def test_the_catalogue_says_what_css_cannot() -> None:
    document = json.loads(schemes_json())
    assert document["version"] == 1
    for entry, scheme in zip(document["schemes"], library(), strict=True):
        assert entry["id"] == scheme.id
        assert len(entry["ansi"]) == 16
        assert all(re.fullmatch(r"#[0-9a-f]{6}", color) for color in entry["ansi"])
        assert entry["sourceview"] == f"bigstyle-{entry['id']}"


def test_terminal_colors_drawn_from_roles() -> None:
    by_name = {scheme.profile.name: scheme for scheme in library()}
    assert by_name["Dracula"].ansi == _DRACULA_ANSI
    derived = by_name["Mint Breeze"]
    colors = derived.ansi
    assert colors[1] == derived.profile.color(ColorRole.RED)
    assert colors[4] == derived.profile.color(ColorRole.ACCENT_BG)
    # A copy of a palette keeps its sixteen: they belong to the theme, not its name.
    copy = by_name["Dracula"].profile.with_changes(name="My Dracula")
    assert copy.terminal_colors == _DRACULA_ANSI
    assert AppearanceProfile.from_dict(copy.to_dict()).terminal_colors == _DRACULA_ANSI


def test_source_view_schemes_inherit_adwaita() -> None:
    for scheme in library():
        root = ElementTree.fromstring(sourceview_scheme(scheme))
        assert root.tag == "style-scheme"
        assert root.get("id") == scheme.sourceview_id
        assert root.get("parent-scheme") in {"Adwaita", "Adwaita-dark"}
        text = root.find("style[@name='text']")
        assert text is not None and text.get("background") == scheme.profile.color(
            ColorRole.VIEW_BG
        )


def test_publishing_drops_deleted_themes(tmp_path) -> None:  # type: ignore[no-untyped-def]
    mine = AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(name="Mine")
    publish_library(tmp_path, DepthPreferences.defaults(), (mine,))
    styles = tmp_path / "gtksourceview-5" / "styles"
    assert (styles / "bigstyle-user-mine.xml").is_file()
    assert (styles / "bigstyle-dracula.xml").is_file()
    stranger = styles / "someone-else.xml"
    stranger.write_text("<style-scheme/>")
    publish_library(tmp_path, DepthPreferences.defaults())
    assert not (styles / "bigstyle-user-mine.xml").exists()
    assert stranger.exists()
    published = json.loads((tmp_path / "bigstyle" / "schemes.json").read_text())
    assert "user-mine" not in [entry["id"] for entry in published["schemes"]]


def test_republishing_leaves_files_alone(tmp_path) -> None:  # type: ignore[no-untyped-def]
    publish_library(tmp_path, DepthPreferences.defaults())
    files = [path for path in tmp_path.rglob("*") if path.is_file()]
    inodes = {path: path.stat().st_ino for path in files}

    publish_library(tmp_path, DepthPreferences.defaults())

    assert {path: path.stat().st_ino for path in files} == inodes


def test_terminal_palette_becomes_one_theme(tmp_path) -> None:  # type: ignore[no-untyped-def]
    paths = _paths(tmp_path)
    first = import_terminal_palette(paths, "Night", "#101010", "#e0e0e0", _DRACULA_ANSI)
    again = import_terminal_palette(paths, "Night", "#101010", "#e0e0e0", _DRACULA_ANSI)
    assert first == again == "user-night"
    (profile,) = load_profile_library(paths.profile_library).profiles
    assert profile.variant is ThemeVariant.DARK
    assert profile.terminal_colors == _DRACULA_ANSI
    assert profile.color(ColorRole.WINDOW_BG) == "#101010"
    published = json.loads((paths.data_home / "bigstyle" / "schemes.json").read_text())
    entry = next(item for item in published["schemes"] if item["id"] == "user-night")
    assert entry["ansi"] == list(_DRACULA_ANSI)
    other = import_terminal_palette(paths, "Night", "#fafafa", "#101010", _DRACULA_ANSI[::-1])
    assert other == "user-night-2"
    with pytest.raises(ValueError):
        import_terminal_palette(paths, "Short", "#000000", "#ffffff", _DRACULA_ANSI[:8])


@pytest.mark.parametrize("name", ["dracula", "Big Claro"])
def test_palette_named_like_built_in(tmp_path, name: str) -> None:  # type: ignore[no-untyped-def]
    """`set theme=` finds a built-in or default theme before a person's own of the same name."""
    paths = _paths(tmp_path)

    import_terminal_palette(paths, name, "#101010", "#e0e0e0", _DRACULA_ANSI)

    (profile,) = load_profile_library(paths.profile_library).profiles
    assert profile.name == f"{name} (2)"


def test_program_keeps_scheme_until_sent_back(tmp_path) -> None:  # type: ignore[no-untyped-def]
    paths = _paths(tmp_path)
    assert load_app_schemes(paths) == {}
    set_app_scheme(paths, "bigterminal", "dracula")
    set_app_scheme(paths, "bigeditor", "solarized-light")
    assert load_app_schemes(paths) == {"bigterminal": "dracula", "bigeditor": "solarized-light"}
    set_app_scheme(paths, "bigterminal", None)
    assert load_app_schemes(paths) == {"bigeditor": "solarized-light"}
    with pytest.raises(ValueError):
        set_app_scheme(paths, "bigterminal", "no-such-scheme")
    paths.app_schemes.write_text('{"version": 1, "apps": {"bigfiles": "gone", "../x": "dracula"}}')
    assert load_app_schemes(paths) == {}


def test_invalid_program_id_refused(tmp_path) -> None:  # type: ignore[no-untyped-def]
    paths = _paths(tmp_path)

    with pytest.raises(ValueError, match="not a program id"):
        set_app_scheme(paths, "../bigterminal", None)

    assert not paths.app_schemes.exists()


def test_programs_follow_their_theme_through_rename(tmp_path) -> None:  # type: ignore[no-untyped-def]
    paths = _paths(tmp_path)
    mine = AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(name="Mine")
    save_profile_library(paths, lambda _library: ProfileLibrary((mine,)))
    set_app_scheme(paths, "bigterminal", "user-mine")
    set_app_scheme(paths, "bigeditor", "user-mine")
    save_profile_library(paths, lambda _library: ProfileLibrary((mine.with_changes(name="Ours"),)))
    assert load_app_schemes(paths) == {}
    move_app_schemes(paths, {"user-mine": "user-ours"})
    assert load_app_schemes(paths) == {"bigeditor": "user-ours", "bigterminal": "user-ours"}


def test_programs_follow_every_moved_id(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """A renamed theme frees the id a numbered one then takes."""
    paths = _paths(tmp_path)
    mine = AppearanceProfile.defaults(ThemeVariant.DARK)
    first = save_theme(paths, None, mine.with_changes(name="A B")).scheme
    second = save_theme(paths, None, mine.with_changes(name="A-B")).scheme
    assert (first, second) == ("user-a-b", "user-a-b-2")
    set_app_scheme(paths, "bigterminal", first)
    set_app_scheme(paths, "bigeditor", second)

    save_theme(paths, "A B", mine.with_changes(name="X"))

    assert load_app_schemes(paths) == {"bigterminal": "user-x", "bigeditor": "user-a-b"}


def test_choices_move_with_the_theme(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """No program is given a new id between the rename and the move of the choices."""
    paths = _paths(tmp_path)
    mine = AppearanceProfile.defaults(ThemeVariant.DARK)
    save_theme(paths, None, mine.with_changes(name="Mine"))
    set_app_scheme(paths, "bigterminal", "user-mine")

    def move(*args) -> None:  # type: ignore[no-untyped-def]
        with paths.lock.open() as other, pytest.raises(BlockingIOError):
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        move_app_schemes(*args)

    monkeypatch.setattr(operations, "move_app_schemes", move)
    save_theme(paths, "Mine", mine.with_changes(name="Ours"))

    assert load_app_schemes(paths) == {"bigterminal": "user-ours"}


def test_unreadable_library_keeps_choices(tmp_path) -> None:  # type: ignore[no-untyped-def]
    paths = _paths(tmp_path)
    mine = AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(name="Mine")
    save_profile_library(paths, lambda _library: ProfileLibrary((mine,)))
    set_app_scheme(paths, "bigterminal", "user-mine")
    readable = paths.profile_library.read_bytes()
    paths.profile_library.write_text("{broken", encoding="utf-8")

    set_app_scheme(paths, "bigeditor", "dracula")

    paths.profile_library.write_bytes(readable)
    assert load_app_schemes(paths) == {"bigterminal": "user-mine", "bigeditor": "dracula"}


@pytest.mark.parametrize("unreadable", ["{broken", "[]", '{"version": 2, "apps": {}}'])
def test_unreadable_choices_stay_on_disk(tmp_path, unreadable: str) -> None:  # type: ignore[no-untyped-def]
    paths = _paths(tmp_path)
    paths.app_schemes.parent.mkdir(parents=True)
    paths.app_schemes.write_text(unreadable)
    before = paths.app_schemes.read_bytes()

    assert load_app_schemes(paths) == {}
    with pytest.raises(ValueError):
        set_app_scheme(paths, "bigeditor", "dracula")
    with pytest.raises(ValueError):
        move_app_schemes(paths, {"dracula": "nord"})
    assert paths.app_schemes.read_bytes() == before


def test_source_view_scheme_escapes_the_name() -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(name="A & <b>B</b>")
    scheme = library((profile,))[-1]

    root = ElementTree.fromstring(sourceview_scheme(scheme))

    assert root.get("name") == "A & <b>B</b>"
    assert root.findtext("description", "").startswith("A & <b>B</b>")


def test_translucent_editor_page_shows_plane() -> None:
    """KTextEditor fills a line's background twice: laid twice, the page shows 80%."""
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)
    view = profile.color(ColorRole.VIEW_BG)[1:]
    ink = profile.color(ColorRole.VIEW_FG)[1:]

    clear = json.loads(kate_theme(profile, 80))["editor-colors"]
    opaque = json.loads(kate_theme(profile, 100))["editor-colors"]

    page = int(clear["BackgroundColor"][1:3], 16) / 255
    assert clear["BackgroundColor"][3:] == view
    assert abs(1 - (1 - page) ** 2 - 0.80) < 0.005
    assert clear["IconBorder"] == f"#cc{view}"
    assert clear["CurrentLine"] == f"#0f{ink}"
    assert opaque["BackgroundColor"] == opaque["IconBorder"] == f"#ff{view}"


def test_publish_replaces_library_fifo(tmp_path) -> None:
    library_file = tmp_path / "bigstyle" / "schemes.css"
    library_file.parent.mkdir(parents=True)
    os.mkfifo(library_file)

    publish_library(tmp_path, DepthPreferences.defaults())

    assert library_file.is_file()
    assert library_file.stat().st_size > 0


def test_publish_writes_through_library_link(tmp_path) -> None:  # type: ignore[no-untyped-def]
    library_file = tmp_path / "bigstyle" / "schemes.css"
    library_file.parent.mkdir(parents=True)
    (tmp_path / "elsewhere.css").write_text("")
    library_file.symlink_to(tmp_path / "elsewhere.css")

    publish_library(tmp_path, DepthPreferences.defaults())

    assert library_file.is_symlink()
    assert (tmp_path / "elsewhere.css").read_text().startswith("/* Generated by BigStyle ")


def test_library_cut_short_is_finished_by_the_next_publish(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The stylesheet's header stands for the whole library, so it is written last."""
    catalog = tmp_path / "bigstyle" / "schemes.json"
    catalog.mkdir(parents=True)
    with pytest.raises(OSError):
        publish_library(tmp_path, DepthPreferences.defaults())
    catalog.rmdir()

    published = publish_library(tmp_path, DepthPreferences.defaults())

    assert catalog.read_text() == schemes_json(published)


def test_unchanged_library_is_not_derived_again(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """A library made from the same inputs is kept; another depth makes it again."""
    publish_library(tmp_path, DepthPreferences.defaults())
    derived: list[object] = []
    monkeypatch.setattr(schemes, "_last_schemes_css", None)
    monkeypatch.setattr(schemes, "generate_gtk4_css", lambda *args: derived.append(args) or "")

    publish_library(tmp_path, DepthPreferences.defaults())
    assert derived == []

    publish_library(tmp_path, DepthPreferences(look=Look.SOFT))
    assert derived != []
