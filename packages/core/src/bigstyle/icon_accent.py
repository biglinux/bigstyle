"""An icon set whose accent parts wear the theme's accent, for GTK.

Papirus-style sets draw folders and devices with the `ColorScheme-Highlight`
class and a stock blue. KDE paints that class in the scheme's accent; GTK draws
the blue. The overlay holds those icons in the accent and inherits the rest
from the set it was made from. Its name carries the accent, so a running GTK
program sees a new icon theme and draws its icons again.
"""

import contextlib
import re
from collections.abc import Mapping
from pathlib import Path

from bigstyle.icons import ACCENT_SUFFIX, find_icon_set, read_index
from bigstyle.keyfile import edit
from bigstyle.storage import read_regular_file

_CONTEXTS = frozenset({"places", "devices", "mimetypes"})
_HIGHLIGHT = re.compile(r"(\.ColorScheme-Highlight\s*\{\s*color:\s*)#[0-9a-fA-F]{3,8}")
_MAX_ICON_BYTES = 256 * 1024


def overlay_name(icon_theme: str, accent: str) -> str:
    return f"{icon_theme}-accent-{accent.removeprefix('#').lower()}"


def accent_overlay(
    icon_theme: str, accent: str, data_home: Path, environment: Mapping[str, str]
) -> dict[Path, bytes]:
    """Return the overlay's files, or nothing when the set has no accent parts."""
    source = find_icon_set(icon_theme, environment)
    index = read_index(source) if source is not None else None
    if source is None or index is None or "Icon Theme" not in index:
        return {}
    theme = index["Icon Theme"]
    target = data_home / "icons" / overlay_name(icon_theme, accent)
    files: dict[Path, bytes] = {}
    used: dict[str, list[str]] = {"Directories": [], "ScaledDirectories": []}
    for key, kept in used.items():
        for directory in filter(None, theme.get(key, "").split(",")):
            # Each lies inside the set, and its copy inside the overlay.
            relative = Path(directory)
            if relative.is_absolute() or ".." in relative.parts:
                continue
            if relative.name not in _CONTEXTS or "symbolic" in directory:
                continue
            for icon in sorted((source / directory).glob("*.svg")):
                # Sets link one icon under many names; anything but a file
                # (a FIFO would block the apply) or too large is passed over.
                try:
                    text = (read_regular_file(icon, _MAX_ICON_BYTES) or b"").decode("utf-8")
                except OSError, ValueError:
                    continue
                recolored = _HIGHLIGHT.sub(rf"\g<1>{accent}", text)
                if recolored != text:
                    files[target / directory / icon.name] = recolored.encode()
            if any(path.parent == target / directory for path in files):
                kept.append(directory)
    if not files:
        return {}
    # KDE recolors monochrome icons only when the active theme follows the color
    # scheme, and the overlay is the active theme.
    follows = {key: theme[key] for key in ("FollowsColorScheme",) if key in theme}
    overlay: dict[str, dict[str, str | None]] = {
        "Icon Theme": {
            "Name": overlay_name(icon_theme, accent),
            "Inherits": icon_theme,
            "Hidden": "true",
            **follows,
            **{key: ",".join(directories) for key, directories in used.items() if directories},
        }
    }
    for directory in (*used["Directories"], *used["ScaledDirectories"]):
        if directory in index:
            overlay[directory] = dict(index[directory])
    try:
        files[target / "index.theme"] = edit("", overlay).encode()
    except ValueError:
        # A value with a control character, which no index line can carry.
        return {}
    return files


def stale_overlays(data_home: Path, keep: Path | None) -> dict[Path, None]:
    """Return the files of every other overlay BigStyle made, to be removed."""
    root = data_home / "icons"
    if not root.is_dir():
        return {}
    stale: dict[Path, None] = {}
    for directory in root.iterdir():
        if directory == keep or not ACCENT_SUFFIX.search(directory.name) or directory.is_symlink():
            continue
        # An overlay names itself and hides from pickers; a set a person
        # installed under such a name is not BigStyle's to remove.
        section = (read_index(directory) or {}).get("Icon Theme", {})
        if section.get("Name") != directory.name or section.get("Hidden") != "true":
            continue
        files = directory.rglob("*")
        stale.update(
            dict.fromkeys(path for path in files if path.is_file() and not path.is_symlink())
        )
    return stale


def prune_overlays(data_home: Path) -> None:
    """Remove the directories that removed overlay files leave empty."""
    root = data_home / "icons"
    if not root.is_dir():
        return
    for overlay in root.iterdir():
        if not ACCENT_SUFFIX.search(overlay.name) or overlay.is_symlink():
            continue
        for directory in sorted(
            (path for path in overlay.rglob("*") if path.is_dir() and not path.is_symlink()),
            key=lambda path: len(path.parts),
            reverse=True,
        ):
            with contextlib.suppress(OSError):
                directory.rmdir()
        with contextlib.suppress(OSError):
            overlay.rmdir()
