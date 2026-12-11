"""The person's themes: saving them, and the names and marks the window shows; no GTK."""

from bigstyle.app_schemes import rename_app_scheme
from bigstyle.appearance import ACCENTS, all_profile_entries
from bigstyle.model import AppearanceProfile, ColorRole
from bigstyle.operations import publish_schemes
from bigstyle.profile_library import ProfileLibrary, save_profile_library, unique_profile_name
from bigstyle.schemes import library as scheme_library
from bigstyle.transaction import UserPaths

from bigstyle_gui.i18n import _


def _scheme_id(library: ProfileLibrary, name: str) -> str:
    return next(
        scheme.id
        for scheme in scheme_library(library.profiles)
        if scheme.id.startswith("user-") and scheme.profile.name == name
    )


def save_theme(
    paths: UserPaths, original: str | None, profile: AppearanceProfile
) -> tuple[ProfileLibrary, AppearanceProfile, Exception | None, Exception | None]:
    """Save `profile` as a new theme, or in place of the one named `original`, and
    republish the palette library so programs can wear it.

    The name is made unique among every theme in the library on disk first.
    Returns the library and the profile as saved, the error that kept the
    palette library from being republished, and the one that kept the programs
    wearing a renamed theme from following it to its new palette id. Raises
    OSError or ValueError when the theme itself cannot be written.
    """
    saved, before = profile, ProfileLibrary()

    def put(library: ProfileLibrary) -> ProfileLibrary:
        nonlocal saved, before
        before = library
        taken = tuple(
            entry.profile.name
            for entry in all_profile_entries(library.profiles)
            if original is None or entry.profile.name.casefold() != original.casefold()
        )
        saved = profile.with_changes(name=unique_profile_name(profile.name, taken))
        return library.add(saved) if original is None else library.replace(original, saved)

    updated = save_profile_library(paths, put)
    profile = saved
    unpublished: Exception | None = None
    try:
        publish_schemes(paths)
    except (OSError, ValueError) as error:
        unpublished = error
    if original is None:
        return updated, profile, unpublished, None
    old, new = _scheme_id(before, original), _scheme_id(updated, profile.name)
    try:
        if old != new:
            rename_app_scheme(paths, old, new)
    except (OSError, ValueError) as error:
        return updated, profile, unpublished, error
    return updated, profile, unpublished, None


# The names the accent fills are shown by, in the order they are offered.
ACCENT_COLORS: tuple[tuple[str, str], ...] = tuple(
    zip(
        (
            _("Blue"),
            _("Teal"),
            _("Green"),
            _("Yellow"),
            _("Orange"),
            _("Red"),
            _("Pink"),
            _("Purple"),
            _("Slate"),
        ),
        (color for _name, color in ACCENTS),
        strict=True,
    )
)


# What each color role is called wherever it is shown: the map in the editor
# names a region with the words the list below it uses.
COLOR_TITLES = {
    ColorRole.ACCENT: _("Accent"),
    ColorRole.ACCENT_BG: _("Accent background"),
    ColorRole.ACCENT_FG: _("Accent foreground"),
    ColorRole.WINDOW_BG: _("Window background"),
    ColorRole.WINDOW_FG: _("Window foreground"),
    ColorRole.VIEW_BG: _("Content background"),
    ColorRole.VIEW_FG: _("Content foreground"),
    ColorRole.CARD_BG: _("Card background"),
    ColorRole.CARD_FG: _("Card foreground"),
    ColorRole.DIALOG_BG: _("Dialog background"),
    ColorRole.DIALOG_FG: _("Dialog foreground"),
    ColorRole.POPOVER_BG: _("Popover background"),
    ColorRole.POPOVER_FG: _("Popover foreground"),
    ColorRole.HEADERBAR_BG: _("Header bar background"),
    ColorRole.HEADERBAR_FG: _("Header bar foreground"),
    ColorRole.HEADERBAR_BACKDROP: _("Inactive header bar"),
    ColorRole.SIDEBAR_BG: _("Sidebar background"),
    ColorRole.SIDEBAR_FG: _("Sidebar foreground"),
    ColorRole.BUTTON_BG: _("Button background"),
    ColorRole.BUTTON_FG: _("Button foreground"),
    ColorRole.DESTRUCTIVE_BG: _("Destructive"),
    ColorRole.SUCCESS_BG: _("Success"),
    ColorRole.WARNING_BG: _("Warning"),
    ColorRole.HIGHLIGHT: _("Highlight"),
    ColorRole.RED: _("Red"),
    ColorRole.GREEN: _("Green"),
    ColorRole.YELLOW: _("Yellow"),
    ColorRole.BLUE: _("Blue"),
    ColorRole.ORANGE: _("Orange"),
    ColorRole.PURPLE: _("Purple"),
}
