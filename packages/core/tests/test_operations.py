import fcntl
import json
import os
import re
from pathlib import Path

import pytest
from bigstyle import operations, transaction
from bigstyle.appearance import read_appearance, with_chosen_intensity
from bigstyle.color_math import perceptual_lightness
from bigstyle.depth import DepthPreferences, Look
from bigstyle.flatpak import (
    GTK_THEME_PATHS,
    MANAGED_PATHS,
    QT_COLOR_PATHS,
    FlatpakAccess,
    read_flatpak_access,
)
from bigstyle.model import AppearanceProfile, SurfaceOpacity, ThemeVariant
from bigstyle.operations import (
    EDITOR_SCHEME,
    apply_style,
    preview_style,
    publish_schemes,
    restore_style,
    stored_depth,
    wanted_flatpak_access,
)
from bigstyle.presets import LIGHT_COLOR_PRESETS, Intensity
from bigstyle.profile_library import save_profile_library
from bigstyle.transaction import ApplyState, UserPaths, status
from bigstyle.typography import Typography


class FakeSettings:
    available = True

    def __init__(self) -> None:
        self.values: dict[str, str] = {"color-scheme": "'default'"}

    def read(self, key: str) -> str | None:
        return self.values.get(key)

    def write(self, key: str, value: str | None) -> None:
        if value is None:
            self.values.pop(key, None)
        else:
            self.values[key] = value


@pytest.fixture
def home(tmp_path: Path) -> tuple[UserPaths, dict[str, str]]:
    paths = UserPaths(tmp_path / "config", tmp_path / "data", tmp_path / "state")
    system = tmp_path / "usr" / "share"
    system.mkdir(parents=True)
    files = {
        "kdeglobals": "[General]\nColorScheme=Breeze\n\n[KFileDialog Settings]\nx=1\n",
        "gtk-3.0/settings.ini": "[Settings]\ngtk-theme-name=Breeze\n",
        "gtk-4.0/gtk.css": "window { border: none; }\n",
        "fontconfig/fonts.conf": '<?xml version="1.0"?>\n<fontconfig>\n</fontconfig>\n',
    }
    for name, text in files.items():
        path = paths.config_home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    environment = {"HOME": str(tmp_path), "XDG_DATA_DIRS": str(system)}
    return paths, environment


def _tree(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file() and "state" not in path.relative_to(root).parts[:1]
    }


def test_preview_lists_what_apply_changes(home: tuple[UserPaths, dict[str, str]]) -> None:
    paths, environment = home
    profile = AppearanceProfile.defaults(ThemeVariant.DARK)
    settings = FakeSettings()
    root = paths.config_home.parent
    before, values_before = _tree(root), dict(settings.values)

    files, keys = preview_style(paths, profile, settings, environment)
    apply_style(paths, profile, environment=environment, desktop=settings)

    after = _tree(root)
    changed = {name for name in {*before, *after} if before.get(name) != after.get(name)}
    assert paths.profile in files
    # The tree leaves the state out: the baseline and the lock are the apply's own.
    unstated = {path for path in files if not path.is_relative_to(paths.state_home)}
    assert {str(path.relative_to(root)) for path in unstated} == changed
    assert keys == {
        key: value for key, value in settings.values.items() if values_before.get(key) != value
    }
    assert preview_style(paths, profile, settings, environment) == ((), {})


def test_restore_leaves_the_home_as_found(
    home: tuple[UserPaths, dict[str, str]],
) -> None:
    paths, environment = home
    root = paths.config_home.parent
    before = _tree(root)
    settings = FakeSettings()

    told = apply_style(
        paths,
        AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(
            surface_opacity=SurfaceOpacity(window=90)
        ),
        depth=DepthPreferences(look=Look.SOFT),
        typography=Typography.defaults(),
        flatpak=FlatpakAccess(gtk_theme=True),
        environment=environment,
        desktop=settings,
    )

    assert not told
    assert status(paths) is ApplyState.APPLIED
    assert stored_depth(paths).look is Look.SOFT
    assert paths.blur.read_text() == "[Blur]\nRadius=15\n"
    assert read_flatpak_access(paths.flatpak_overrides).gtk_theme
    assert "BigStyle" in (paths.config_home / "fontconfig" / "fonts.conf").read_text()
    assert (
        (paths.config_home / "gtk-4.0" / "gtk.css")
        .read_text()
        .endswith('@import url("bigstyle.css");\n@import url("bigstyle-frame.css");\n')
    )
    assert (paths.data_home / "bigstyle" / "schemes.css").exists()
    assert settings.values["color-scheme"] == "'prefer-dark'"

    assert restore_style(paths, settings, environment) == []

    assert _tree(root) == before
    assert settings.values == {"color-scheme": "'default'"}
    assert status(paths) is ApplyState.NOT_APPLIED


def test_flatpak_access_is_wanted_until_declined(
    home: tuple[UserPaths, dict[str, str]],
) -> None:
    paths, environment = home
    granted = read_flatpak_access(paths.flatpak_overrides)
    assert wanted_flatpak_access(paths, granted) == FlatpakAccess.defaults()

    for access in (FlatpakAccess(), FlatpakAccess.defaults()):
        apply_style(
            paths,
            AppearanceProfile.defaults(ThemeVariant.LIGHT),
            flatpak=access,
            environment=environment,
            desktop=FakeSettings(),
        )
        granted = read_flatpak_access(paths.flatpak_overrides)
        assert wanted_flatpak_access(paths, granted) == access


@pytest.mark.parametrize(
    "refused",
    [
        ("xdg-config/gtk-4.0",),
        ("xdg-config/gtk-3.0", "xdg-config/gtk-4.0"),
        tuple(sorted(MANAGED_PATHS)),
    ],
)
def test_refused_paths_stay_refused(
    home: tuple[UserPaths, dict[str, str]], refused: tuple[str, ...]
) -> None:
    paths, environment = home
    paths.flatpak_overrides.parent.mkdir(parents=True)
    paths.flatpak_overrides.write_text(
        "[Context]\nfilesystems=" + "".join(f"!{path};" for path in refused) + "\n"
    )
    wanted = wanted_flatpak_access(paths, read_flatpak_access(paths.flatpak_overrides))

    apply_style(
        paths,
        AppearanceProfile.defaults(ThemeVariant.LIGHT),
        flatpak=wanted,
        environment=environment,
        desktop=FakeSettings(),
    )

    # Applying what is wanted grants all of it, so the window has nothing left to apply.
    assert read_flatpak_access(paths.flatpak_overrides) == wanted
    assert wanted.refused == frozenset(refused)
    assert wanted.gtk_theme == (not {*GTK_THEME_PATHS} <= {*refused})
    assert wanted.qt_colors == (not {*QT_COLOR_PATHS} <= {*refused})
    assert not paths.flatpak_declined.exists()
    assert restore_style(paths, FakeSettings(), environment) == []
    assert paths.flatpak_overrides.read_text() == (
        "[Context]\nfilesystems=" + "".join(f"!{path};" for path in refused) + "\n"
    )


# The person's own overrides: a comment, a grant of a path BigStyle manages,
# a refusal of another, and entries that are not BigStyle's at all.
OVERRIDES_BY_HAND = """\
# The GTK 3 theme, granted by hand.
[Context]
filesystems=~/Projetos;xdg-config/gtk-3.0:rw;!xdg-config/gtk-4.0;xdg-download:rw;
sockets=wayland;
"""


@pytest.mark.parametrize(
    "original",
    [
        OVERRIDES_BY_HAND,
        "[Context]\nfilesystems=~/Projetos;\n",
        # The person's own Qt environment, one value equal to BigStyle's.
        f"{OVERRIDES_BY_HAND}\n[Environment]\nPLASMA_INTEGRATION_USE_PORTAL=1\nGTK_THEME=Adwaita\n",
    ],
)
def test_restore_returns_the_flatpak_overrides(
    home: tuple[UserPaths, dict[str, str]], original: str
) -> None:
    paths, environment = home
    paths.flatpak_overrides.parent.mkdir(parents=True)
    paths.flatpak_overrides.write_text(original)
    settings = FakeSettings()

    # The second apply finds BigStyle's own grants, which restore must not keep.
    for _ in range(2):
        apply_style(
            paths,
            AppearanceProfile.defaults(ThemeVariant.LIGHT),
            flatpak=FlatpakAccess.defaults(),
            environment=environment,
            desktop=settings,
        )
    assert "xdg-config/gtk-3.0:ro" in paths.flatpak_overrides.read_text()
    assert "QT_QPA_PLATFORMTHEME=kde" in paths.flatpak_overrides.read_text()

    assert restore_style(paths, settings, environment) == []
    assert paths.flatpak_overrides.read_bytes() == original.encode()


def test_restore_returns_a_later_grant(
    home: tuple[UserPaths, dict[str, str]],
) -> None:
    paths, environment = home
    paths.flatpak_overrides.parent.mkdir(parents=True)
    paths.flatpak_overrides.write_text(OVERRIDES_BY_HAND)
    settings = FakeSettings()

    def apply_with_flatpak() -> None:
        apply_style(
            paths,
            AppearanceProfile.defaults(ThemeVariant.LIGHT),
            flatpak=FlatpakAccess.defaults(),
            environment=environment,
            desktop=settings,
        )

    apply_with_flatpak()
    # Flatseal, or flatpak override, gives kdeglobals write access meanwhile.
    text = paths.flatpak_overrides.read_text()
    paths.flatpak_overrides.write_text(
        text.replace("xdg-config/kdeglobals:ro", "xdg-config/kdeglobals")
    )
    apply_with_flatpak()
    assert "xdg-config/kdeglobals:ro" in paths.flatpak_overrides.read_text()

    assert restore_style(paths, settings, environment) == []
    assert paths.flatpak_overrides.read_text() == OVERRIDES_BY_HAND.replace(
        "xdg-download:rw;", "xdg-download:rw;xdg-config/kdeglobals;"
    )


def test_old_displaced_snapshot_restores(home: tuple[UserPaths, dict[str, str]]) -> None:
    paths, environment = home
    paths.flatpak_overrides.parent.mkdir(parents=True)
    paths.flatpak_overrides.write_text(OVERRIDES_BY_HAND)
    settings = FakeSettings()
    apply_style(
        paths,
        AppearanceProfile.defaults(ThemeVariant.LIGHT),
        flatpak=FlatpakAccess.defaults(),
        environment=environment,
        desktop=settings,
    )
    assert "PLASMA_INTEGRATION_USE_PORTAL=1" in paths.flatpak_overrides.read_text()
    # A baseline from before the environment was written keeps the entries alone.
    baseline = json.loads(paths.baseline.read_text())
    baseline["displaced"] = {
        str(paths.flatpak_overrides): "~/Projetos;xdg-config/gtk-3.0:rw;!xdg-config/gtk-4.0;"
        "xdg-download:rw"
    }
    paths.baseline.write_text(json.dumps(baseline))

    assert restore_style(paths, settings, environment) == []
    assert paths.flatpak_overrides.read_text() == OVERRIDES_BY_HAND


def test_baseline_without_the_record_still_restores(
    home: tuple[UserPaths, dict[str, str]],
) -> None:
    paths, environment = home
    paths.flatpak_overrides.parent.mkdir(parents=True)
    paths.flatpak_overrides.write_text(OVERRIDES_BY_HAND)
    settings = FakeSettings()
    apply_style(
        paths,
        AppearanceProfile.defaults(ThemeVariant.LIGHT),
        flatpak=FlatpakAccess.defaults(),
        environment=environment,
        desktop=settings,
    )
    # A baseline written before restore put Flatpak grants back records none.
    baseline = json.loads(paths.baseline.read_text())
    del baseline["displaced"]
    paths.baseline.write_text(json.dumps(baseline))

    assert restore_style(paths, settings, environment) == []
    assert paths.flatpak_overrides.read_text() == OVERRIDES_BY_HAND.replace(
        "xdg-config/gtk-3.0:rw;", ""
    )


# The window L* each intensity sets, as presets defines them: soft is a lighter
# grey in a dark scheme and a darker one in a light scheme, strong near black.
@pytest.mark.parametrize(
    ("worn", "other", "intensity", "window_lightness"),
    [
        (ThemeVariant.DARK, ThemeVariant.LIGHT, Intensity.SOFT, 87.0),
        (ThemeVariant.LIGHT, ThemeVariant.DARK, Intensity.SOFT, 26.0),
        (ThemeVariant.LIGHT, ThemeVariant.DARK, Intensity.STRONG, 7.0),
    ],
)
def test_the_other_schemes_intensity_is_kept(
    home: tuple[UserPaths, dict[str, str]],
    worn: ThemeVariant,
    other: ThemeVariant,
    intensity: Intensity,
    window_lightness: float,
) -> None:
    paths, environment = home
    shown, _problems = read_appearance(
        paths, (), dark=worn is ThemeVariant.DARK, font=None, icon_theme=""
    )
    chosen = with_chosen_intensity(shown, other, intensity, ())

    apply_style(
        paths, chosen.profile, depth=chosen.depth, environment=environment, desktop=FakeSettings()
    )
    reopened, problems = read_appearance(
        paths, (), dark=worn is ThemeVariant.DARK, font=None, icon_theme=""
    )

    assert problems == {}
    assert reopened.profile == chosen.profile
    assert reopened.depth.intensity(other) is intensity
    assert reopened.depth.intensity(worn) is Intensity.NORMAL
    sheet = (paths.config_home / "gtk-4.0" / "bigstyle.css").read_text()
    scheme = sheet.split(f"@media (prefers-color-scheme: {other.value}) {{", 1)[1]
    window = re.search(r"^@define-color window_bg_color (#\w+);", scheme, re.MULTILINE)
    assert window is not None
    assert abs(perceptual_lightness(window.group(1)) - window_lightness) < 0.5


def test_apply_keeps_unreadable_depth_settings(
    home: tuple[UserPaths, dict[str, str]],
) -> None:
    paths, environment = home
    paths.depth_preferences.parent.mkdir(parents=True)
    paths.depth_preferences.write_text('{"schema_version": 2, "look": "glazed"}\n')

    with pytest.raises(ValueError, match="could not be read"):
        apply_style(
            paths,
            AppearanceProfile.defaults(ThemeVariant.DARK),
            environment=environment,
            desktop=FakeSettings(),
        )

    assert paths.depth_preferences.read_text() == '{"schema_version": 2, "look": "glazed"}\n'
    assert status(paths) is ApplyState.NOT_APPLIED


# The shape BigLinux's earlier theme tool left, then kde-gtk-config's import.
LEGACY_GTK4 = """\
/* Current mode fallback */
@define-color window_bg_color #191724;
@media (prefers-color-scheme: dark) {
  @define-color window_bg_color #191724;
}
row.activatable:hover:not(:selected) { background-color: alpha(@accent_bg_color, 0.08); }
"""


def test_earlier_theme_waits_for_restore(
    home: tuple[UserPaths, dict[str, str]],
) -> None:
    paths, environment = home
    gtk_css = paths.config_home / "gtk-4.0" / "gtk.css"
    original = f"{LEGACY_GTK4}@import 'colors.css';\n"
    gtk_css.write_text(original)
    settings = FakeSettings()
    profile = AppearanceProfile.defaults(ThemeVariant.DARK)

    apply_style(paths, profile, environment=environment, desktop=settings)
    apply_style(paths, profile, environment=environment, desktop=settings)

    assert gtk_css.read_text() == (
        "@import 'colors.css';\n\n/* Managed by BigStyle. */\n@import url(\"bigstyle.css\");\n"
        '@import url("bigstyle-frame.css");\n'
    )
    assert restore_style(paths, settings, environment) == []
    assert gtk_css.read_text() == original


def test_late_legacy_block_restored(
    home: tuple[UserPaths, dict[str, str]],
) -> None:
    paths, environment = home
    gtk_css = paths.config_home / "gtk-4.0" / "gtk.css"
    settings = FakeSettings()
    profile = AppearanceProfile.defaults(ThemeVariant.DARK)
    apply_style(paths, profile, environment=environment, desktop=settings)

    # The earlier theme tool rewrites the whole file after BigStyle's first apply.
    rewritten = f"{LEGACY_GTK4}@import 'colors.css';\n"
    gtk_css.write_text(rewritten)
    apply_style(paths, profile, environment=environment, desktop=settings)

    assert LEGACY_GTK4 not in gtk_css.read_text()
    assert restore_style(paths, settings, environment) == []
    assert gtk_css.read_text() == rewritten


KWINRC = """\
# the person's own
[Plugins]
blurEnabled=false

[Wayland]
InputMethod[$e]=/usr/share/applications/org.kde.plasma.keyboard.desktop

[org.kde.kdecoration2]
BorderSize=None
BorderSizeAuto=false
ButtonsOnRight=IAX
library=org.kde.klassy
theme=Klassy

[Windows]
Placement=Centered
"""


def test_decoration_leaves_the_rest_of_kwinrc(
    home: tuple[UserPaths, dict[str, str]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths, environment = home
    plugin = tmp_path / "plugins" / "org.biglinux.big-decoration.so"
    plugin.parent.mkdir()
    plugin.write_bytes(b"")
    monkeypatch.setattr("bigstyle.qt_theme.DECORATION_PLUGIN", plugin)
    kwinrc = paths.config_home / "kwinrc"
    kwinrc.write_text(KWINRC)
    settings = FakeSettings()
    big_on_kwin = {**environment, "XDG_CURRENT_DESKTOP": "big:KDE"}
    profile = AppearanceProfile.defaults(ThemeVariant.DARK)

    apply_style(paths, profile, environment=big_on_kwin, desktop=settings)

    assert kwinrc.read_text() == KWINRC.replace(
        "library=org.kde.klassy\ntheme=Klassy", "library=org.biglinux.big-decoration\ntheme=Big"
    )
    assert restore_style(paths, settings, big_on_kwin) == []
    assert kwinrc.read_text() == KWINRC


def test_restore_without_apply_reports_nothing(home: tuple[UserPaths, dict[str, str]]) -> None:
    paths, environment = home

    assert restore_style(paths, FakeSettings(), environment) is None


def test_restore_without_apply_removes_the_library(
    home: tuple[UserPaths, dict[str, str]],
) -> None:
    paths, environment = home
    publish_schemes(paths)

    assert restore_style(paths, FakeSettings(), environment) is None

    assert not (paths.data_home / "bigstyle" / "schemes.css").exists()
    assert not list((paths.data_home / "gtksourceview-5" / "styles").glob("bigstyle-*.xml"))


def test_unreadable_themes_keep_their_published_schemes(
    home: tuple[UserPaths, dict[str, str]],
) -> None:
    """An apply goes ahead while the person's themes do not read, and leaves their schemes."""
    paths, environment = home
    mine = AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(name="Mine")
    save_profile_library(paths, lambda library: library.add(mine))
    publish_schemes(paths)
    styles = paths.data_home / "gtksourceview-5" / "styles"
    published = sorted(styles.glob("bigstyle-user-*.xml"))
    paths.profile_library.write_text("{")
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)

    files, _settings = preview_style(paths, profile, FakeSettings(), environment)
    apply_style(paths, profile, environment=environment, desktop=FakeSettings())

    assert published
    assert not set(published) & set(files)
    assert sorted(styles.glob("bigstyle-user-*.xml")) == published


@pytest.mark.parametrize("applied", [True, False])
def test_restore_drops_library_under_its_lock(
    home: tuple[UserPaths, dict[str, str]], monkeypatch: pytest.MonkeyPatch, applied: bool
) -> None:
    """An apply in another process between the restore and the library's
    removal would lose the library the new theme reads."""
    paths, environment = home
    if applied:
        apply_style(
            paths,
            AppearanceProfile.defaults(ThemeVariant.DARK),
            environment=environment,
            desktop=FakeSettings(),
        )
    else:
        publish_schemes(paths)
    taken: list[str] = []
    real_lock = transaction.writer_lock

    def counted_lock(path: Path):  # type: ignore[no-untyped-def]
        taken.append("lock")
        return real_lock(path)

    real_remove = operations.remove_library

    def remove(data_home: Path) -> None:
        descriptor = os.open(paths.lock, os.O_RDWR | os.O_CLOEXEC)
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(descriptor)
        taken.append("remove")
        real_remove(data_home)

    monkeypatch.setattr(transaction, "writer_lock", counted_lock)
    monkeypatch.setattr(operations, "writer_lock", counted_lock)
    monkeypatch.setattr(operations, "remove_library", remove)
    restore_style(paths, FakeSettings(), environment)

    assert taken == ["lock", "remove"]
    assert not (paths.data_home / "bigstyle" / "schemes.css").exists()


def test_refused_restore_keeps_the_library(home: tuple[UserPaths, dict[str, str]]) -> None:
    paths, environment = home
    apply_style(
        paths,
        AppearanceProfile.defaults(ThemeVariant.DARK),
        environment=environment,
        desktop=FakeSettings(),
    )
    unavailable = FakeSettings()
    unavailable.available = False  # type: ignore[misc]

    with pytest.raises(RuntimeError, match="graphical session"):
        restore_style(paths, unavailable, environment)

    assert (paths.data_home / "bigstyle" / "schemes.css").is_file()


def test_restore_reports_kept_library_after_notifying(
    home: tuple[UserPaths, dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The restore itself is done: programs hear of it before the error."""
    paths, environment = home
    apply_style(
        paths,
        AppearanceProfile.defaults(ThemeVariant.DARK),
        environment=environment,
        desktop=FakeSettings(),
    )
    told: list[bool] = []
    monkeypatch.setattr(operations, "notify_desktop", lambda *_args, **_kwargs: told.append(True))
    styles = paths.data_home / "gtksourceview-5" / "styles"
    styles.mkdir(parents=True, exist_ok=True)
    # A folder where a scheme file should be: unlink(2) refuses it.
    (styles / "bigstyle-folder.xml").mkdir()

    with pytest.raises(IsADirectoryError):
        restore_style(paths, FakeSettings(), environment)

    assert told == [True]
    assert status(paths) is ApplyState.NOT_APPLIED


def test_apply_prunes_overlays_under_lock(
    home: tuple[UserPaths, dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    paths, environment = home
    held: list[bool] = []

    def prune(_data_home: Path) -> None:
        descriptor = os.open(paths.lock, os.O_RDWR | os.O_CLOEXEC)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            held.append(True)
        else:
            held.append(False)
        finally:
            os.close(descriptor)

    monkeypatch.setattr("bigstyle.operations.prune_overlays", prune)
    apply_style(
        paths,
        AppearanceProfile.defaults(ThemeVariant.DARK),
        environment=environment,
        desktop=FakeSettings(),
    )

    assert held == [True]


def test_unreachable_settings_go_unrecorded(home: tuple[UserPaths, dict[str, str]]) -> None:
    paths, environment = home
    settings = FakeSettings()
    settings.available = False  # type: ignore[misc]

    apply_style(
        paths,
        AppearanceProfile.defaults(ThemeVariant.LIGHT),
        environment=environment,
        desktop=settings,
    )

    assert restore_style(paths, settings, environment) == []
    assert settings.values == {"color-scheme": "'default'"}


def test_unreachable_settings_skip_editor_scheme(home: tuple[UserPaths, dict[str, str]]) -> None:
    """A library theme names an editor scheme too; without a session it stays unrecorded."""
    paths, environment = home
    settings = FakeSettings()
    settings.available = False  # type: ignore[misc]
    gruvbox = next(preset for preset in LIGHT_COLOR_PRESETS if preset.name == "Gruvbox Light")

    apply_style(paths, gruvbox.profile(), environment=environment, desktop=settings)

    assert json.loads(paths.baseline.read_text())["settings"] == {}
    assert restore_style(paths, settings, environment) == []


@pytest.mark.parametrize(
    ("chosen", "expected"),
    [
        (None, "'bigstyle-gruvbox-light'"),
        ("'Adwaita'", "'bigstyle-gruvbox-light'"),
        ("'kate'", "'kate'"),
    ],
)
def test_editor_wears_theme_unless_chosen(
    home: tuple[UserPaths, dict[str, str]], chosen: str | None, expected: str
) -> None:
    paths, environment = home
    settings = FakeSettings()
    if chosen:
        settings.values[EDITOR_SCHEME] = chosen
    gruvbox = next(preset for preset in LIGHT_COLOR_PRESETS if preset.name == "Gruvbox Light")

    apply_style(paths, gruvbox.profile(), environment=environment, desktop=settings)

    assert settings.values[EDITOR_SCHEME] == expected


def test_default_theme_resets_editor_scheme(
    home: tuple[UserPaths, dict[str, str]],
) -> None:
    """The default themes have no editor scheme; the one an earlier theme set goes."""
    paths, environment = home
    settings = FakeSettings()
    gruvbox = next(preset for preset in LIGHT_COLOR_PRESETS if preset.name == "Gruvbox Light")
    apply_style(paths, gruvbox.profile(), environment=environment, desktop=settings)

    apply_style(
        paths,
        AppearanceProfile.defaults(ThemeVariant.LIGHT),
        environment=environment,
        desktop=settings,
    )

    assert EDITOR_SCHEME not in settings.values


def test_linked_kdeglobals_keeps_its_link(
    home: tuple[UserPaths, dict[str, str]],
) -> None:
    """A dotfile manager's link stays a link through apply and restore."""
    paths, environment = home
    dotfiles = paths.config_home.parent / "stow"
    dotfiles.mkdir()
    kept = dotfiles / "kdeglobals"
    (paths.config_home / "kdeglobals").rename(kept)
    (paths.config_home / "kdeglobals").symlink_to(kept)
    before = kept.read_text()
    settings = FakeSettings()

    apply_style(
        paths,
        AppearanceProfile.defaults(ThemeVariant.DARK),
        environment=environment,
        desktop=settings,
    )
    assert "ColorScheme=" in kept.read_text()
    restore_style(paths, settings, environment)

    assert (paths.config_home / "kdeglobals").readlink() == kept
    assert kept.read_text() == before


def test_failed_apply_leaves_the_library_alone(
    home: tuple[UserPaths, dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    paths, environment = home

    def refuse(*_args: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(operations, "apply_plan", refuse)
    with pytest.raises(OSError):
        apply_style(
            paths,
            AppearanceProfile.defaults(ThemeVariant.DARK),
            environment=environment,
            desktop=FakeSettings(),
        )

    assert not (paths.data_home / "bigstyle" / "schemes.css").exists()


def test_unpublished_library_still_tells_the_desktop(
    home: tuple[UserPaths, dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    paths, environment = home
    told: list[bool] = []

    def refuse(*_args: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(operations, "publish_schemes", refuse)
    monkeypatch.setattr(operations, "notify_desktop", lambda *_a, **_k: told.append(True))
    with pytest.raises(OSError):
        apply_style(
            paths,
            AppearanceProfile.defaults(ThemeVariant.DARK),
            environment=environment,
            desktop=FakeSettings(),
        )

    assert told == [True]
    assert status(paths) is ApplyState.APPLIED
