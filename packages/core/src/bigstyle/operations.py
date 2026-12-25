"""Apply and restore a style, and keep the palette library current."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Literal

from bigstyle.app_schemes import move_app_schemes
from bigstyle.appearance import all_profile_entries
from bigstyle.color_math import is_dark, mix
from bigstyle.depth import DepthPreferences, load_depth_preferences
from bigstyle.desktop import (
    GSettings,
    notify_desktop,
    style_plan,
    undo_contrast_flip,
    undo_edits,
)
from bigstyle.flatpak import (
    FlatpakAccess,
    displaced_overrides,
    flatpak_overrides,
    read_flatpak_access,
)
from bigstyle.icon_accent import prune_overlays
from bigstyle.model import AppearanceProfile, ThemeVariant
from bigstyle.presets import ColorPreset
from bigstyle.profile_library import (
    ProfileLibrary,
    load_profile_library,
    save_profile_library,
    unique_profile_name,
)
from bigstyle.schemes import Scheme, library_files, publish_library, remove_library
from bigstyle.schemes import library as scheme_library
from bigstyle.transaction import (
    DesktopSettings,
    Edit,
    Plan,
    UserPaths,
    pending_changes,
    writer_lock,
)
from bigstyle.transaction import apply as apply_plan
from bigstyle.transaction import restore as restore_plan
from bigstyle.typography import Typography


def stored_depth(paths: UserPaths) -> DepthPreferences:
    """Return the saved depth preferences, or the defaults when none can be read."""
    try:
        return load_depth_preferences(paths.depth_preferences)
    except OSError, ValueError:
        return DepthPreferences.defaults()


# GNOME Text Editor draws its text, and by default its window, from a
# GtkSourceView scheme. The theme's own replaces a stock one, never a scheme
# the person picked.
EDITOR_SCHEME = "org.gnome.TextEditor/style-scheme"
_STOCK_EDITOR_SCHEMES = frozenset({"'Adwaita'", "'Adwaita-dark'", "'classic'", "'classic-dark'"})


# Kept while the person has turned Flatpak access off; without it, access
# that was never granted is still the default waiting to be applied.
_FLATPAK_DECLINED = b"Flatpak apps were set not to read BigStyle's files.\n"


def wanted_flatpak_access(paths: UserPaths, granted: FlatpakAccess) -> FlatpakAccess:
    """Return the access the person wants: what is granted, else the default until declined.

    The default leaves out what the overrides refuse.
    """
    if granted.gtk_theme or granted.qt_colors or paths.flatpak_declined.exists():
        return granted
    return granted.switched(True)


def _flatpak_edit(paths: UserPaths, access: FlatpakAccess | None) -> Edit:
    """Return the edit granting `access`, or what the person wants when it is written."""

    def grant(text: str) -> str:
        if access is not None:
            return flatpak_overrides(text, access)
        granted = read_flatpak_access(paths.flatpak_overrides)
        return flatpak_overrides(text, wanted_flatpak_access(paths, granted))

    return Edit(grant, displaced_overrides)


def apply_style(
    paths: UserPaths,
    profile: AppearanceProfile,
    *,
    depth: DepthPreferences | None = None,
    typography: Typography | None = None,
    icon_set: str | None = None,
    flatpak: FlatpakAccess | Literal["wanted"] | None = None,
    environment: Mapping[str, str] | None = None,
    desktop: DesktopSettings | None = None,
) -> bool:
    """Apply a style; return whether running programs could be told about it.

    Each argument left at None leaves that part of the desktop as it is. A
    `flatpak` of "wanted" grants what `wanted_flatpak_access` says under the
    writer's lock, so an opt-out made meanwhile holds.
    Raises ValueError, and writes nothing, when `depth` is None and the saved
    depth settings cannot be read: applying would replace them with defaults.
    """
    if depth is None:
        try:
            depth = load_depth_preferences(paths.depth_preferences)
        except FileNotFoundError:
            depth = DepthPreferences.defaults()
        except (OSError, ValueError) as error:
            raise ValueError(
                f"the depth settings in {paths.depth_preferences} could not be read: {error}"
            ) from error
    undo_contrast_flip(paths)
    desktop = desktop or GSettings(environment)
    schemes = scheme_library(_user_profiles(paths) or ())
    plan = _restorable_plan(
        paths, profile, depth, typography, icon_set, flatpak, environment, desktop, schemes
    )
    apply_plan(paths, plan, desktop)
    # Outside the plan: an apply that fails leaves the library as it was,
    # and one the library fails is still told to the desktop before the error.
    unpublished: OSError | ValueError | None = None
    try:
        publish_schemes(paths, depth)
    except (OSError, ValueError) as error:
        unpublished = error
    with writer_lock(paths.lock):
        prune_overlays(paths.data_home)
    told = notify_desktop(paths, fonts=typography is not None, icons=True, environment=environment)
    if unpublished is not None:
        raise unpublished
    return told


def preview_style(
    paths: UserPaths,
    profile: AppearanceProfile,
    desktop: DesktopSettings | None = None,
    environment: Mapping[str, str] | None = None,
) -> tuple[tuple[Path, ...], dict[str, str | None]]:
    """Return the files and desktop settings `apply_style(paths, profile)` would change."""
    depth = stored_depth(paths)
    desktop = desktop or GSettings(environment)
    user_profiles = _user_profiles(paths)
    schemes = scheme_library(user_profiles or ())
    plan = _restorable_plan(paths, profile, depth, None, None, None, environment, desktop, schemes)
    # As `publish_schemes`: a library whose themes do not read stays as it is.
    library = {} if user_profiles is None else library_files(paths.data_home, depth, schemes)
    return pending_changes(replace(plan, files={**plan.files, **library}), desktop)


def _restorable_plan(
    paths: UserPaths,
    profile: AppearanceProfile,
    depth: DepthPreferences,
    typography: Typography | None,
    icon_set: str | None,
    flatpak: FlatpakAccess | Literal["wanted"] | None,
    environment: Mapping[str, str] | None,
    desktop: DesktopSettings,
    schemes: tuple[Scheme, ...],
) -> Plan:
    """Return what `apply_style` publishes and restore takes back: all but the palette library."""
    plan = style_plan(paths, profile, depth, typography, icon_set, environment)
    files = dict(plan.files)
    edits = dict(plan.edits)
    if flatpak == "wanted":
        edits[paths.flatpak_overrides] = _flatpak_edit(paths, None)
    elif flatpak is not None:
        edits[paths.flatpak_overrides] = _flatpak_edit(paths, flatpak)
        # Nothing to decline where the overrides refuse every path the switch grants.
        declined = not flatpak.wanted_paths() and flatpak.switched(True).wanted_paths()
        files[paths.flatpak_declined] = _FLATPAK_DECLINED if declined else None
    # Without the keys, nothing about them is recorded either: a restore in a
    # later session must not reset values it never saw.
    settings: dict[str, str | None] = dict(plan.settings) if desktop.available else {}
    # The palette itself, else the library's theme of that name: a profile
    # applied before a preset was retuned still names the preset.
    named = [scheme for scheme in schemes if scheme.profile.name == profile.name]
    editor = next(
        (scheme.sourceview_id for scheme in named if scheme.profile.colors == profile.colors),
        named[0].sourceview_id if named else None,
    )
    chosen = desktop.read(EDITOR_SCHEME)
    ours = desktop.available and chosen is not None and chosen.startswith("'bigstyle-")
    if desktop.available and editor and (chosen is None or chosen in _STOCK_EDITOR_SCHEMES or ours):
        settings[EDITOR_SCHEME] = f"'{editor}'"
    elif ours:
        # The default themes have none: the editor's own scheme follows light and dark.
        settings[EDITOR_SCHEME] = None
    return replace(plan, files=files, edits=edits, settings=settings)


def restore_style(
    paths: UserPaths,
    desktop: DesktopSettings | None = None,
    environment: Mapping[str, str] | None = None,
) -> list[str] | None:
    """Put back what the desktop held before BigStyle; None when it was never applied.

    Returns the keys a KConfig lock kept as they are, as `transaction.restore` names them.
    The palette library goes either way: saving a theme writes it before any apply.
    """
    # A library file restore cannot remove is reported once the restore,
    # already published, has told the desktop.
    failed: list[OSError] = []

    def remove_written_library() -> None:
        try:
            remove_library(paths.data_home)
        except OSError as error:
            failed.append(error)
        prune_overlays(paths.data_home)

    undo_contrast_flip(paths)
    kept = restore_plan(
        paths, partial(undo_edits, paths), desktop or GSettings(environment), remove_written_library
    )
    if kept is not None:
        notify_desktop(paths, fonts=True, icons=True, environment=environment)
    if failed:
        raise failed[0]
    return kept


def publish_schemes(paths: UserPaths, depth: DepthPreferences | None = None) -> None:
    """Write the palette library with the person's own themes.

    While their themes do not read, the library stays as it was last
    published: an empty set would take every one of them out of it.
    """
    with writer_lock(paths.lock):
        _publish_schemes_locked(paths, depth or stored_depth(paths))


def _publish_schemes_locked(paths: UserPaths, depth: DepthPreferences) -> None:
    user_profiles = _user_profiles(paths)
    if user_profiles is not None:
        publish_library(paths.data_home, depth, user_profiles)


def _user_profiles(paths: UserPaths) -> tuple[AppearanceProfile, ...] | None:
    """Return the person's own themes; None while their library does not read."""
    try:
        return load_profile_library(paths.profile_library).profiles
    except OSError, ValueError:
        return None


@dataclass(frozen=True, slots=True)
class SavedTheme:
    """A theme of the person's own as saved, and what could not follow it."""

    name: str
    scheme: str
    # What kept the palette library from being republished.
    unpublished: Exception | None = None
    # What kept the programs wearing a renamed theme from following it.
    unmoved: Exception | None = None


def save_theme(paths: UserPaths, original: str | None, profile: AppearanceProfile) -> SavedTheme:
    """Save `profile` as a new theme, or in place of the one named `original`, and
    republish the palette library so programs can wear it.

    The name is made unique among every theme in the library on disk first.
    Raises OSError or ValueError when the theme itself cannot be written.
    """
    saved = profile
    unpublished: Exception | None = None
    unmoved: Exception | None = None

    def put(library: ProfileLibrary) -> ProfileLibrary:
        nonlocal saved
        taken = tuple(
            entry.profile.name
            for entry in all_profile_entries(library.profiles)
            if original is None or entry.profile.name.casefold() != original.casefold()
        )
        saved = profile.with_changes(name=unique_profile_name(profile.name, taken))
        return library.add(saved) if original is None else library.replace(original, saved)

    def follow(before: ProfileLibrary, after: ProfileLibrary) -> None:
        nonlocal unpublished, unmoved
        try:
            _publish_schemes_locked(paths, stored_depth(paths))
        except (OSError, ValueError) as error:
            unpublished = error
        if original is None:
            return
        # A name that frees or takes an id moves the numbered ones that share it too.
        olds, news = scheme_library(before.profiles), scheme_library(after.profiles)
        moved = {old.id: new.id for old, new in zip(olds, news, strict=True) if old.id != new.id}
        try:
            if moved:
                move_app_schemes(paths, moved)
        except (OSError, ValueError) as error:
            unmoved = error

    updated = save_profile_library(paths, put, follow)
    return SavedTheme(saved.name, _own_scheme_id(updated, saved.name), unpublished, unmoved)


def _own_scheme_id(library: ProfileLibrary, name: str) -> str:
    return next(
        scheme.id
        for scheme in scheme_library(library.profiles)
        if scheme.id.startswith("user-") and scheme.profile.name.casefold() == name.casefold()
    )


def import_terminal_palette(
    paths: UserPaths,
    name: str,
    background: str,
    foreground: str,
    colors: tuple[str, ...],
    headerbar: str | None = None,
) -> str:
    """Keep a terminal's palette as a theme of the person's own; return its scheme id.

    Importing the same palette again finds the theme made the first time.
    """
    if len(colors) != 16:
        raise ValueError("a terminal palette has sixteen colors")
    chrome = headerbar or mix(foreground, background, 6)
    profile = (
        ColorPreset(
            name=name,
            variant=ThemeVariant.DARK if is_dark(background) else ThemeVariant.LIGHT,
            accent=colors[4],
            accent_foreground="#ffffff",
            window=background,
            foreground=foreground,
            view=background,
            headerbar=chrome,
            sidebar=chrome,
            surface=mix(foreground, background, 10),
            status_colors=(colors[1], colors[2], colors[3], colors[4], colors[5]),
        )
        .profile()
        .with_changes(terminal_colors=colors)
    )
    kept = profile

    def keep(library: ProfileLibrary) -> ProfileLibrary:
        nonlocal kept
        same = next(
            (
                item
                for item in library.profiles
                if item.name.casefold() == profile.name.casefold()
                and item.terminal_colors == profile.terminal_colors
            ),
            None,
        )
        if same is not None:
            kept = same
            return library
        # The default themes are in no library, and `set theme=` picks them first.
        defaults = (AppearanceProfile.defaults(variant).name for variant in ThemeVariant)
        taken = (*defaults, *(scheme.profile.name for scheme in scheme_library(library.profiles)))
        kept = profile.with_changes(name=unique_profile_name(profile.name, taken))
        return library.add(kept)

    library = save_profile_library(paths, keep)
    publish_schemes(paths)
    schemes = scheme_library(library.profiles)
    return next(scheme.id for scheme in schemes if scheme.profile.name == kept.name)


def export_schemes(directory: Path) -> int:
    """Write the built-in palette library under `directory`; return how many schemes."""
    return len(publish_library(directory, DepthPreferences.defaults()))
