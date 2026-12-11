"""Which icon sets are installed, and which name to write for one of them.

One entry is offered per family: cursor themes (no `Directories`) and hidden
fallbacks are skipped, and `-dark`/`-light` siblings belong to their base set.
The name written is the sibling that suits the theme.
"""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from bigstyle.keyfile import read_groups
from bigstyle.model import AppearanceProfile, ThemeVariant
from bigstyle.storage import read_regular_file
from bigstyle.transaction import UserPaths

# The suffixes that mark a member of a family rather than a family of its own.
_VARIANT_SUFFIX = re.compile(r"-(dark|light)$", re.IGNORECASE)
# What `icon_accent` appends to the set it copies the accent parts of.
ACCENT_SUFFIX = re.compile(r"-accent-[0-9a-f]{6}$")
_MAX_INDEX_BYTES = 256 * 1024


@dataclass(frozen=True, slots=True)
class IconSet:
    """One offerable icon set: the family name, and what to call it on screen."""

    base: str
    label: str


def icon_set_base(name: str) -> str:
    """Return the family a directory name belongs to.

    ``bigicons-papient-dark`` and ``bigicons-papient-light`` are the same set as
    ``bigicons-papient``, so this is what turns a stored theme name back into
    the thing a person chose.
    """
    return _VARIANT_SUFFIX.sub("", ACCENT_SUFFIX.sub("", name.strip()))


def icon_theme_variant(current: str, profile: AppearanceProfile) -> str:
    """Return the sibling of `current` for this variant: `<base>-dark` or `<base>`.

    Papirus-style sets bake their glyph color, so a dark page needs the dark
    set. The caller checks the name is installed.
    """
    base = icon_set_base(current)
    return f"{base}-dark" if profile.variant is ThemeVariant.DARK else base


def icon_roots(environment: Mapping[str, str] | None = None) -> tuple[Path, ...]:
    """Return the directories an icon set can be installed into, in search order.

    The data home is the one BigStyle writes the accent overlay into.
    """
    source = os.environ if environment is None else environment
    home = Path(source.get("HOME") or Path.home())
    data_home = UserPaths.from_environment(source).data_home
    data_dirs = source.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    system = tuple(Path(part) / "icons" for part in data_dirs.split(":") if part.startswith("/"))
    return (data_home / "icons", home / ".icons", *system)


def find_icon_set(name: str, environment: Mapping[str, str] | None = None) -> Path | None:
    """Return the directory of the icon set `name`, the first in search order.

    None when no root holds it, and for a name that is not one directory name:
    the name comes from `kdeglobals` or GSettings and must not reach outside
    the icon roots.
    """
    if name in ("", ".", "..") or "/" in name or "\0" in name:
        return None
    directories = (root / name for root in icon_roots(environment))
    return next((path for path in directories if (path / "index.theme").is_file()), None)


def icon_set_installed(name: str, environment: Mapping[str, str] | None = None) -> bool:
    """Report whether an icon set of that exact name is on this system."""
    return find_icon_set(name, environment) is not None


def read_index(directory: Path) -> dict[str, dict[str, str]] | None:
    """Return the groups of the `index.theme` in an icon set's directory.

    None when there is none to read: missing, unreadable or larger than any
    index needs.
    """
    try:
        content = read_regular_file(directory / "index.theme", _MAX_INDEX_BYTES)
    except OSError, ValueError:
        return None
    return None if content is None else read_groups(content.decode("utf-8", errors="replace"))


def installed_icon_sets(
    environment: Mapping[str, str] | None = None,
) -> tuple[IconSet, ...]:
    """Return one entry per installed icon set family, sorted by label.

    A family is offered only when its base directory exists: a lone `Foo-dark`
    could not be applied under a light theme.
    """
    families: dict[str, str] = {}
    for root in reversed(icon_roots(environment)):
        if not root.is_dir():
            continue
        try:
            entries = sorted(root.iterdir())
        except OSError:
            continue
        for directory in entries:
            index = read_index(directory)
            section = index.get("Icon Theme") if index else None
            if section is None:
                continue
            if (section.get("Hidden", "") or "").strip().lower() == "true":
                continue
            if not (section.get("Directories") or section.get("ScaledDirectories")):
                continue
            base = icon_set_base(directory.name)
            if base != directory.name:
                continue
            # Later roots are searched first by the icon loader, so a set
            # installed in the home directory replaces the system one of the
            # same name rather than appearing twice.
            families[base] = (section.get("Name") or base).strip() or base
    return tuple(
        IconSet(base=base, label=label)
        for base, label in sorted(families.items(), key=lambda item: item[1].casefold())
    )


def resolve_icon_set(
    base: str,
    profile: AppearanceProfile,
    environment: Mapping[str, str] | None = None,
) -> str | None:
    """Return the directory name to write for this family, or None if unusable.

    The variant that suits the theme first, then the family's own name. Falling
    back matters: ``bigicons-papirus`` ships no light sibling, so a light theme
    has to be given the plain name rather than nothing at all.
    """
    family, variant = icon_set_base(base), icon_theme_variant(base, profile)
    # Papirus spells its dark sibling `-Dark`.
    candidates = (variant, f"{family}-Dark", family) if variant != family else (family,)
    for candidate in candidates:
        if icon_set_installed(candidate, environment):
            return candidate
    return None
