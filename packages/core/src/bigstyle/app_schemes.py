"""Which programs wear a palette of their own instead of the system's.

One small file, `~/.config/bigstyle/app-schemes.json`, owned by BigStyle and
read by the programs: ``{"version": 1, "apps": {"bigterminal": "dracula"}}``.
A program that is absent follows the system style. Programs watch the file,
so a choice reaches open windows without a restart.
"""

import json
import re
from collections.abc import Mapping

from bigstyle.profile_library import load_profile_library
from bigstyle.schemes import library
from bigstyle.storage import UnsupportedFormat, atomic_write, load_json_object
from bigstyle.transaction import UserPaths, writer_lock

APP_SCHEMES_VERSION = 1


def _known(paths: UserPaths) -> set[str]:
    """Ids of the built-in palettes and of the themes the person made."""
    try:
        profiles = load_profile_library(paths.profile_library).profiles
    except OSError, ValueError:
        profiles = ()
    return {scheme.id for scheme in library(profiles)}


_APP_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")


def is_app_id(app: str) -> bool:
    """Whether `app` names a program the way set_app_scheme accepts."""
    return _APP_ID.fullmatch(app) is not None


def _saved(paths: UserPaths) -> dict[str, str]:
    """Every well-formed choice in the file, whether its scheme still exists or not.

    A missing file holds none. OSError or ValueError for a file that does not
    read as this format, so a writer never replaces what it could not read.
    """
    document = load_json_object(paths.app_schemes)
    if document is None:
        return {}
    if document.get("version") != APP_SCHEMES_VERSION or not isinstance(document.get("apps"), dict):
        raise UnsupportedFormat(paths.app_schemes)
    apps = document["apps"]
    return {
        app: scheme
        for app, scheme in apps.items()
        if isinstance(app, str) and _APP_ID.fullmatch(app) and isinstance(scheme, str)
    }


def _write(paths: UserPaths, choices: dict[str, str]) -> None:
    document = {"version": APP_SCHEMES_VERSION, "apps": dict(sorted(choices.items()))}
    atomic_write(paths.app_schemes, (json.dumps(document, indent=2) + "\n").encode())


def load_app_schemes(paths: UserPaths) -> dict[str, str]:
    """The saved choices; a missing, unreadable or foreign file means none."""
    try:
        saved = _saved(paths)
    except OSError, ValueError:
        return {}
    known = _known(paths)
    return {app: scheme for app, scheme in saved.items() if scheme in known}


def move_app_schemes(paths: UserPaths, moved: Mapping[str, str]) -> None:
    """Move every program wearing an id in `moved` to the one it maps to.

    The caller holds the writer lock since before the ids changed, so no
    program was given a new id that reads as an old one.
    """
    choices = _saved(paths)
    after = {app: moved.get(scheme, scheme) for app, scheme in choices.items()}
    if after != choices:
        _write(paths, after)


def set_app_scheme(paths: UserPaths, app: str, scheme: str | None) -> dict[str, str]:
    """Give `app` a palette of its own, or (with None) send it back to the system."""
    if not is_app_id(app):
        raise ValueError(f"not a program id: {app!r}")
    with writer_lock(paths.lock):
        if scheme is not None and scheme not in _known(paths):
            raise ValueError(f"unknown scheme: {scheme!r}")
        # Every saved choice, a theme the library cannot show now included.
        choices = _saved(paths)
        if scheme is None:
            choices.pop(app, None)
        else:
            choices[app] = scheme
        _write(paths, choices)
        return choices
