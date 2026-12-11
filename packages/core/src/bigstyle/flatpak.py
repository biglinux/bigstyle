"""Read-only access BigStyle asks Flatpak to grant, so sandboxed apps can follow.

A user-scope override in `$XDG_DATA_HOME/flatpak/overrides/global` grants
every Flatpak the folders BigStyle publishes into. `flatpak override
--nofilesystem` would write a negation that also blocks access an application's
own manifest grants, so this module edits the file itself: it decides only
the grants of its own paths and keeps every other line (`bigstyle.keyfile`).

A grant of one of those paths the person wrote, before BigStyle's first edit
or after it, gives way to BigStyle's until restore puts it back. A negation
of one (`!xdg-config/gtk-4.0`) is the person's refusal: it stays, and that
path is not granted while it does.

While Qt apps follow the colors, the `[Environment]` group also gets
`QT_ENVIRONMENT`. A value the person set for one of those names stays as
written, unless it equals BigStyle's, which counts as BigStyle's until
restore puts it back, as a grant does.
"""

from dataclasses import dataclass, replace
from pathlib import Path

from bigstyle.keyfile import edit, read_groups
from bigstyle.storage import read_text

GTK_THEME_PATHS: tuple[str, ...] = ("xdg-config/gtk-3.0", "xdg-config/gtk-4.0")
# Qt reads the scheme's name from `kdeglobals` and its colors from the scheme;
# the Big style reads its relief, layout and opacity from `big-qt-themerc`.
QT_COLOR_PATHS: tuple[str, ...] = (
    "xdg-config/kdeglobals",
    "xdg-data/color-schemes",
    "xdg-config/big-qt-themerc",
)
# Flatpak shares the host's fonts but not the user's fontconfig rules.
FONT_RENDERING_PATHS: tuple[str, ...] = ("xdg-config/fontconfig",)
MANAGED_PATHS: frozenset[str] = frozenset(GTK_THEME_PATHS + QT_COLOR_PATHS + FONT_RENDERING_PATHS)
# Qt in a sandbox picks its platform theme from the host's XDG_CURRENT_DESKTOP,
# which outside Plasma never selects the KDE runtime's theme, the one that reads
# `kdeglobals`. With the portal on, that theme's file dialogs come from the host.
QT_ENVIRONMENT: tuple[tuple[str, str], ...] = (
    ("QT_QPA_PLATFORMTHEME", "kde"),
    ("PLASMA_INTEGRATION_USE_PORTAL", "1"),
)

_CONTEXT_SECTION = "Context"
_ENVIRONMENT_SECTION = "Environment"
_FILESYSTEMS_KEY = "filesystems"
_READ_ONLY = ":ro"


@dataclass(frozen=True, slots=True)
class FlatpakAccess:
    """Which promises are switched on; a bare instance grants nothing."""

    gtk_theme: bool = False
    qt_colors: bool = False
    # The paths of ours the overrides refuse, as `read_flatpak_access` found
    # them; `flatpak_overrides` honors the refusals the file holds when it writes.
    refused: frozenset[str] = frozenset()

    @classmethod
    def defaults(cls) -> FlatpakAccess:
        """Sandboxed apps follow the theme until the person turns it off."""
        return cls(gtk_theme=True, qt_colors=True)

    def switched(self, on: bool) -> FlatpakAccess:
        """Return every promise on or off; one whose paths are all refused stays off."""
        return replace(
            self,
            gtk_theme=on and not self.refused >= set(GTK_THEME_PATHS),
            qt_colors=on and not self.refused >= set(QT_COLOR_PATHS),
        )

    def wanted_paths(self) -> frozenset[str]:
        """Return every path these promises ask for, refused or not."""
        return frozenset(
            (
                *(GTK_THEME_PATHS if self.gtk_theme else ()),
                *(QT_COLOR_PATHS if self.qt_colors else ()),
                *(FONT_RENDERING_PATHS if self.gtk_theme or self.qt_colors else ()),
            )
        )


def _entry_path(entry: str) -> str:
    """Return the path an override entry names, without its mode or negation."""
    stripped = entry.strip().removeprefix("!")
    return stripped.split(":", 1)[0]


def _is_grant(entry: str) -> bool:
    return not entry.strip().startswith("!")


def _groups(text: str) -> dict[str, dict[str, str]]:
    """Return the file's groups; ValueError for a key before any group, as Flatpak."""
    groups = read_groups(text)
    if groups[""]:
        raise ValueError("invalid Flatpak override file: a key comes before any group")
    return groups


def _entries(groups: dict[str, dict[str, str]]) -> list[str]:
    raw = groups.get(_CONTEXT_SECTION, {}).get(_FILESYSTEMS_KEY, "")
    return [entry for entry in raw.split(";") if entry.strip()]


def _refused(entries: list[str]) -> frozenset[str]:
    return (
        frozenset(_entry_path(entry) for entry in entries if not _is_grant(entry)) & MANAGED_PATHS
    )


def read_flatpak_access(path: Path) -> FlatpakAccess:
    """Report which promises the overrides keep, and which paths of ours they refuse.

    A promise is on when every path of it the person did not refuse is
    granted, and at least one is; half a grant counts as off.
    """
    entries = _entries(_groups(read_text(path)))
    granted = {_entry_path(entry) for entry in entries if _is_grant(entry)}
    refused = _refused(entries)

    def holds(paths: tuple[str, ...]) -> bool:
        allowed = set(paths) - refused
        return bool(allowed) and allowed <= granted

    return FlatpakAccess(
        gtk_theme=holds(GTK_THEME_PATHS), qt_colors=holds(QT_COLOR_PATHS), refused=refused
    )


def _is_managed_grant(entry: str) -> bool:
    return _is_grant(entry) and _entry_path(entry) in MANAGED_PATHS


def _with_overrides(text: str, entries: list[str], environment: dict[str, str | None]) -> str:
    value = ";".join(entries) + ";" if entries else None
    changes: dict[str, dict[str, str | None]] = {_CONTEXT_SECTION: {_FILESYSTEMS_KEY: value}}
    if environment:
        changes[_ENVIRONMENT_SECTION] = environment
    return edit(text, changes)


def flatpak_overrides(text: str, access: FlatpakAccess) -> str:
    """Return the overrides file granting exactly `access`, or "" when nothing is left.

    Every grant of BigStyle's paths goes first, the person's too, which
    `displaced_overrides` keeps for restore. A refused path keeps its `!path`
    and gets no grant. A name of `QT_ENVIRONMENT` the person set keeps its
    value while `access.qt_colors` holds; off, a value equal to BigStyle's goes.
    """
    groups = _groups(text)
    current = _entries(groups)
    kept = [entry for entry in current if not _is_managed_grant(entry)]
    granted = sorted(access.wanted_paths() - _refused(current))
    environment = groups.get(_ENVIRONMENT_SECTION, {})
    changes: dict[str, str | None] = {}
    for name, value in QT_ENVIRONMENT:
        if access.qt_colors and name not in environment:
            changes[name] = value
        elif not access.qt_colors and environment.get(name) == value:
            changes[name] = None
    return _with_overrides(text, kept + [f"{path}{_READ_ONLY}" for path in granted], changes)


def displaced_overrides(text: str, recorded: str | None = None) -> str:
    """Return what BigStyle's overrides take the place of in `text`, else "".

    The first line holds the `filesystems` entries when one grants a path of
    BigStyle's, else nothing; each further line is a `NAME=value` the person
    set that equals one of `QT_ENVIRONMENT`. Restore data stored before the
    environment was written is that first line alone.

    `recorded`, what an earlier edit kept, is None before the file's first
    edit. After it, BigStyle's grant of a path is the one it writes, `path:ro`,
    and so is a value equal to its own: another grant of its paths is the
    person's, and goes into `recorded` in place of an earlier one of that path.
    """
    groups = _groups(text)
    entries = _entries(groups)
    if recorded is not None:
        return _with_later_grants(recorded, entries)
    grants = ";".join(entries) if any(_is_managed_grant(entry) for entry in entries) else ""
    environment = groups.get(_ENVIRONMENT_SECTION, {})
    values = [f"{name}={value}" for name, value in QT_ENVIRONMENT if environment.get(name) == value]
    return "\n".join([grants, *values]) if values else grants


def _with_later_grants(recorded: str, entries: list[str]) -> str:
    """Return `recorded` with the person's grants among `entries`, those BigStyle never writes."""
    later = [
        entry.strip()
        for entry in entries
        if _is_managed_grant(entry) and entry.strip() != f"{_entry_path(entry)}{_READ_ONLY}"
    ]
    if not later:
        return recorded
    grants, *values = recorded.split("\n")
    kept = [entry for entry in grants.split(";") if entry.strip()]
    for entry in later:
        path = _entry_path(entry)
        same = next(
            (
                index
                for index, earlier in enumerate(kept)
                if _is_managed_grant(earlier) and _entry_path(earlier) == path
            ),
            None,
        )
        if same is None:
            kept.append(entry)
        else:
            kept[same] = entry
    return "\n".join([";".join(kept), *values])


def without_overrides(text: str, displaced: str = "") -> str:
    """Return the overrides file with BigStyle's grants and environment taken out.

    The grants in `displaced`, what `displaced_overrides` returned, go back
    to the places they had in that list, so a list nothing else changed comes
    back whole; its environment values stay, or come back where they are gone.
    ValueError for a `displaced` line that is not `NAME=value`.
    """
    grants, *lines = displaced.split("\n")
    persons: dict[str, str] = {}
    for line in lines:
        name, separator, value = line.partition("=")
        if not separator:
            raise ValueError(f"invalid Flatpak restore data: {line!r}")
        persons[name] = value
    groups = _groups(text)
    entries = [entry for entry in _entries(groups) if not _is_managed_grant(entry)]
    for index, entry in enumerate(grants.split(";")):
        if _is_managed_grant(entry):
            entries.insert(index, entry)
    environment = groups.get(_ENVIRONMENT_SECTION, {})
    changes: dict[str, str | None] = {}
    for name, value in QT_ENVIRONMENT:
        if name in persons and name not in environment:
            changes[name] = persons[name]
        elif name not in persons and environment.get(name) == value:
            changes[name] = None
    return _with_overrides(text, entries, changes)
