"""One locked change to the files BigStyle writes, and its undo.

A change touches three kinds of file:

- files BigStyle owns whole (its stylesheets, its color scheme, its state);
- keys inside files other programs share (`kdeglobals`, `big-qt-themerc`, the GTK
  `settings.ini` files), changed one key at a time;
- blocks BigStyle adds to shared files and can take out again by subtraction
  (its fontconfig rules, its GTK 4 import, its Flatpak grants).

The baseline remembers what each owned file and each shared key held before
BigStyle first touched it, so a restore puts back exactly that. An apply writes
it before the first file and a restore removes it after the last one, so a
change a crash cut short is a change like any other: the next apply writes over
it, and the next restore takes it out.
"""

import base64
import fcntl
import json
import os
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, NoReturn, Protocol

from bigstyle.keyfile import Changes, edit, key_of, locked_changes, read_entries, validate_value
from bigstyle.storage import (
    MAX_CONFIG_BYTES,
    UnsupportedFormat,
    atomic_remove,
    atomic_write,
    load_json_object,
    read_regular_file,
    read_text,
    sync_directory,
)

RECORD_VERSION = 2
MAX_RECORD_BYTES = 32 * 1024 * 1024
_NEEDS_SESSION = "restoring the desktop settings needs a graphical session"


@dataclass(frozen=True, slots=True)
class UserPaths:
    """XDG paths owned or updated by BigStyle."""

    config_home: Path
    data_home: Path
    state_home: Path
    # Firefox's classic profile root, `~/.mozilla/firefox`, for its title bar
    # buttons (`bigstyle.firefox`); None leaves Firefox's own files alone.
    firefox_home: Path | None = None

    def __post_init__(self) -> None:
        for name in ("config_home", "data_home", "state_home"):
            if not getattr(self, name).is_absolute():
                raise ValueError(f"{name} must be an absolute path")
        if self.firefox_home is not None and not self.firefox_home.is_absolute():
            raise ValueError("firefox_home must be an absolute path")

    @classmethod
    def from_environment(cls, environment: Mapping[str, str] | None = None) -> UserPaths:
        """Resolve XDG paths from the environment."""
        source = os.environ if environment is None else environment
        configured_home = Path(source.get("HOME", ""))
        home = configured_home if configured_home.is_absolute() else Path.home()

        def xdg_path(variable: str, fallback: Path) -> Path:
            candidate = Path(source.get(variable) or fallback)
            return candidate if candidate.is_absolute() else fallback

        return cls(
            config_home=xdg_path("XDG_CONFIG_HOME", home / ".config"),
            data_home=xdg_path("XDG_DATA_HOME", home / ".local/share"),
            state_home=xdg_path("XDG_STATE_HOME", home / ".local/state"),
            firefox_home=home / ".mozilla" / "firefox",
        )

    @property
    def state(self) -> Path:
        return self.state_home / "bigstyle"

    @property
    def journal(self) -> Path:
        """The undo record an earlier version's apply left when a crash cut it short."""
        return self.state / "journal.json"

    @property
    def unfinished(self) -> Path:
        """Exists while an apply or a restore writes, so one cut short leaves it."""
        return self.state / "unfinished"

    @property
    def baseline(self) -> Path:
        return self.state / "baseline.json"

    @property
    def lock(self) -> Path:
        return self.state / "lock"

    @property
    def contrast_lock(self) -> Path:
        return self.state / "contrast-lock"

    @property
    def contrast_flip(self) -> Path:
        return self.state / "contrast-flip"

    @property
    def profile(self) -> Path:
        return self.state / "profile.json"

    @property
    def profile_library(self) -> Path:
        return self.data_home / "bigstyle" / "profiles.json"

    @property
    def depth_preferences(self) -> Path:
        return self.config_home / "bigstyle" / "depth.json"

    @property
    def blur(self) -> Path:
        return self.config_home / "bigstyle" / "blur.ini"

    @property
    def flatpak_declined(self) -> Path:
        return self.config_home / "bigstyle" / "flatpak-declined"

    @property
    def app_schemes(self) -> Path:
        return self.config_home / "bigstyle" / "app-schemes.json"

    @property
    def flatpak_overrides(self) -> Path:
        return self.data_home / "flatpak" / "overrides" / "global"

    @property
    def roots(self) -> tuple[Path, ...]:
        """Return the XDG roots and Firefox's: every file BigStyle writes lies under one."""
        homes = (self.config_home, self.data_home, self.state_home, self.firefox_home)
        return tuple(root for root in homes if root is not None)


def _lies_under(name: str, roots: Iterable[str]) -> bool:
    """Report whether the file `name` lies under one of `roots`, as written.

    One that climbs out with `..` is outside whatever root it starts from. It
    runs once per name a record holds, thousands with an icon overlay, so it
    compares text: a record names its files as `str(Path)` spells them.
    """
    return (
        name.startswith("/")
        and "/../" not in f"{name}/"
        and any(name.startswith(f"{root.rstrip('/')}/") for root in roots)
    )


class ApplyState(StrEnum):
    NOT_APPLIED = "not-applied"
    APPLIED = "applied"
    RECOVERY_NEEDED = "recovery-needed"


class DesktopSettings(Protocol):
    """The desktop's GSettings keys, read and written as GVariant text."""

    @property
    def available(self) -> bool:
        """Report whether the keys can be reached at all."""
        ...

    def read(self, key: str) -> str | None:
        """Return the user's value, or None when the key is at its default."""

    def write(self, key: str, value: str | None) -> None:
        """Set a value, or reset the key to its default for None."""


@dataclass(frozen=True, slots=True)
class Edit:
    """A change to a shared file that can be undone by subtraction."""

    apply: Callable[[str], str]
    # What restore needs to put back the text `apply` takes out that BigStyle
    # did not write, given the file's text and what the baseline keeps of it
    # (None before the file's first edit); returns what the baseline keeps next.
    displaced: Callable[[str, str | None], str] | None = None


@dataclass(frozen=True, slots=True)
class Plan:
    """Everything one apply writes."""

    files: Mapping[Path, bytes | None] = field(default_factory=dict)
    keys: Mapping[Path, Changes] = field(default_factory=dict)
    edits: Mapping[Path, Edit] = field(default_factory=dict)
    settings: Mapping[str, str | None] = field(default_factory=dict)


@contextmanager
def writer_lock(path: Path) -> Iterator[None]:
    """Hold the per-user BigStyle lock."""
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


def _read(path: Path) -> bytes | None:
    return read_regular_file(path, MAX_CONFIG_BYTES)


def _encode_bytes(content: bytes | None) -> str | None:
    return None if content is None else base64.b64encode(content).decode("ascii")


def _decode_bytes(value: str | None) -> bytes | None:
    return None if value is None else base64.b64decode(value, validate=True)


def _check_record(path: Path, record: Mapping[str, Any]) -> None:
    """Refuse a record restore or recovery could not use whole, naming `path`.

    A journal holds only roots, files and settings; a missing part is empty.
    """

    def refuse(problem: str) -> NoReturn:
        raise ValueError(f"{path}: {problem}")

    def is_map(value: object, kinds: type | tuple[type, ...]) -> bool:
        return isinstance(value, dict) and all(isinstance(item, kinds) for item in value.values())

    roots, edits, created = (
        record.get("roots", []),
        record.get("edits", []),
        record.get("created", []),
    )
    files, displaced = record.get("files", {}), record.get("displaced", {})
    keys, names = record.get("keys", {}), record.get("names", {})
    if not isinstance(roots, list) or not all(
        isinstance(root, str) and Path(root).is_absolute() and ".." not in Path(root).parts
        for root in roots
    ):
        refuse("roots must be absolute paths")
    if not is_map(files, (str, type(None))) or not is_map(
        record.get("settings", {}), (str, type(None))
    ):
        refuse("files and settings must map names to text or null")
    if not is_map(displaced, str):
        refuse("displaced must map files to text")
    if not isinstance(edits, list) or not all(isinstance(name, str) for name in edits):
        refuse("edits must list files")
    if not isinstance(created, list) or not all(isinstance(name, str) for name in created):
        refuse("created must list files")
    if not is_map(keys, dict) or not all(
        is_map(values, (str, type(None))) for groups in keys.values() for values in groups.values()
    ):
        refuse("keys must map files and groups to values or null")
    if not is_map(names, dict) or not all(
        is_map(spelled, str) and all(key_of(name) == key for key, name in spelled.items())
        for groups in names.values()
        for spelled in groups.values()
    ):
        refuse("names must map files and groups to each key's name as written")
    # Restore knows a file by its place under a root: an apply never records
    # one it could not take back.
    for name in (*files, *keys, *edits, *created, *displaced, *names):
        if not _lies_under(name, roots):
            refuse(f"{name!r} lies under none of the record's roots")


def _encoded(record: Mapping[str, Any]) -> bytes:
    content = json.dumps({**record, "version": RECORD_VERSION}, indent=1, sort_keys=True)
    return content.encode() + b"\n"


def _record_bytes(path: Path, record: Mapping[str, Any]) -> bytes:
    """Return `record` as `_load_record` reads it back from `path`, or refuse it."""
    _check_record(path, record)
    encoded = _encoded(record)
    if len(encoded) > MAX_RECORD_BYTES:
        raise ValueError(f"{path} would pass the {MAX_RECORD_BYTES} bytes BigStyle reads back")
    return encoded


def _write_record(path: Path, content: bytes | None) -> None:
    """Write or remove a record, synced: the baseline reaches the disk before the
    files it can restore change."""
    if content is None:
        atomic_remove(path, durable=True)
    else:
        atomic_write(path, content, mode=0o600, durable=True)


def _load_record(path: Path) -> dict[str, Any]:
    """Return a baseline or a journal; every part is present, empty where it holds nothing."""
    record = load_json_object(path, MAX_RECORD_BYTES)
    if record is None:
        raise FileNotFoundError(path)
    if record.pop("version", None) != RECORD_VERSION:
        raise UnsupportedFormat(path)
    _check_record(path, record)
    for name in ("files", "keys", "names", "settings", "displaced"):
        record.setdefault(name, {})
    record.setdefault("roots", [])
    record.setdefault("edits", [])
    record.setdefault("created", [])
    return record


def _write(path: Path, content: bytes | None, *, durable: bool = False) -> None:
    """Write or remove a file; `durable` leaves a removal to `_sync_directories`."""
    if content is None:
        atomic_remove(path)
    else:
        atomic_write(path, content, durable=durable)


def _sync_directories(files: Iterable[Path]) -> None:
    """Sync each directory that holds, or held, one of `files`, once: an icon overlay
    has hundreds of files in a few directories."""
    for directory in dict.fromkeys(Path(os.path.realpath(path)).parent for path in files):
        if directory.is_dir():
            sync_directory(directory)


def _publish(
    paths: UserPaths,
    contents: Mapping[Path, bytes | None],
    settings: Mapping[str, str | None],
    desktop: DesktopSettings,
    baseline: Mapping[str, Any] | None,
) -> None:
    """Write `contents`, `settings` and `baseline`; a failure puts all three back.

    The baseline is written before anything it can restore changes, and removed,
    for a `baseline` of None, once everything restored is on the disk.
    """
    restoring = baseline is None
    record = None if baseline is None else _record_bytes(paths.baseline, baseline)
    previous_record = read_regular_file(paths.baseline, MAX_RECORD_BYTES)
    held = {path: _read(path) for path in contents}
    changed = [path for path, content in contents.items() if held[path] != content]
    previous_settings = {key: desktop.read(key) for key in settings}
    changed_settings = [key for key, value in settings.items() if previous_settings[key] != value]
    if changed or changed_settings or record != previous_record:
        was_unfinished = paths.unfinished.exists()
        try:
            if not was_unfinished:
                atomic_write(paths.unfinished, b"", durable=True)
            if record is not None and record != previous_record:
                _write_record(paths.baseline, record)
            for path in changed:
                _write(path, contents[path], durable=restoring)
            for key in changed_settings:
                desktop.write(key, settings[key])
            if restoring:
                # All of them: a restore cut short synced no removal it made.
                _sync_directories(contents)
                _write_record(paths.baseline, None)
        except BaseException:
            # The baseline is there whenever a file is not as restore leaves it.
            if restoring:
                _put_back(paths, {paths.baseline: previous_record}, {}, desktop)
            _put_back(
                paths,
                {path: held[path] for path in changed},
                {key: previous_settings[key] for key in changed_settings},
                desktop,
            )
            if not restoring:
                _put_back(paths, {paths.baseline: previous_record}, {}, desktop)
            if not was_unfinished:
                atomic_remove(paths.unfinished)
            raise
    # All of it is published: a mark that stays only has the next change write it again.
    with suppress(OSError):
        atomic_remove(paths.unfinished)


def _put_back(
    paths: UserPaths,
    files: Mapping[Path, bytes | None],
    settings: Mapping[str, str | None],
    desktop: DesktopSettings,
) -> None:
    """Write back every file and setting that can be, then raise the first error.

    Synced: the caller then removes the baseline or journal that could write them again.
    """
    errors: list[Exception] = []
    for path, before in files.items():
        try:
            unchanged = _read(path) == before
        except OSError, ValueError:
            unchanged = False
        # A file the change never got to, one it could not write among them.
        if unchanged:
            continue
        try:
            if path == paths.baseline:
                _write_record(path, before)
            else:
                _write(path, before, durable=True)
        except (OSError, ValueError) as error:
            errors.append(error)
    for key, value in settings.items():
        desktop.write(key, value)
    if errors:
        raise errors[0]
    _sync_directories(files)


def _undo_journal(paths: UserPaths, desktop: DesktopSettings) -> None:
    """Undo the apply an earlier version's journal describes, which wrote its baseline last.

    The journal stays until every part is undone. No version that writes the
    baseline first writes a journal.
    """
    try:
        journal = _load_record(paths.journal)
    except FileNotFoundError:
        return
    if journal["settings"] and not desktop.available:
        raise RuntimeError(_NEEDS_SESSION)
    files = {Path(name): _decode_bytes(content) for name, content in journal["files"].items()}
    _put_back(paths, files, journal["settings"], desktop)
    atomic_remove(paths.journal, durable=True)


def status(paths: UserPaths) -> ApplyState:
    """Report whether BigStyle is applied, without changing anything."""
    if paths.journal.exists():
        return ApplyState.RECOVERY_NEEDED
    if not paths.baseline.exists():
        return ApplyState.NOT_APPLIED
    return ApplyState.RECOVERY_NEEDED if paths.unfinished.exists() else ApplyState.APPLIED


def _edited(path: Path, changes: Changes) -> str:
    """Return the text of `path` with `changes`; ValueError names the file."""
    text = read_text(path)
    try:
        return edit(text, changes)
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error


def _contents(plan: Plan) -> dict[Path, bytes | None]:
    """Return what each file `plan` names holds once it is published; None for none."""
    contents: dict[Path, bytes | None] = dict(plan.files)
    for path, changes in plan.keys.items():
        contents[path] = _edited(path, changes).encode()
    for path, change in plan.edits.items():
        text = read_text(path)
        try:
            edited = change.apply(text)
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from error
        contents[path] = edited.encode() if edited else None
    # Restore reads each shared file back as `read_text` does.
    for path in [*plan.keys, *plan.edits]:
        if len(contents[path] or b"") > MAX_CONFIG_BYTES:
            raise ValueError(f"{path} would pass the {MAX_CONFIG_BYTES} bytes restore reads back")
    return contents


def pending_changes(
    plan: Plan, desktop: DesktopSettings
) -> tuple[tuple[Path, ...], dict[str, str | None]]:
    """Return the files and the settings publishing `plan` would change, changing nothing."""
    files = tuple(path for path, content in _contents(plan).items() if _read(path) != content)
    settings = {key: value for key, value in plan.settings.items() if desktop.read(key) != value}
    return files, settings


def _remember_files(
    baseline: dict[str, Any], plan: Plan, contents: Mapping[Path, bytes | None]
) -> None:
    """Record what each file `plan` replaces held, the first time it does."""
    for path in plan.files:
        baseline["files"].setdefault(str(path), _encode_bytes(_read(path)))
    # A file absent before BigStyle, absent now and not written by this apply
    # has nothing to restore. Forgetting it keeps the baseline from holding
    # every accent overlay any apply wrote; one this apply removes is
    # forgotten by the next, so a restore after a cut before the removal still
    # takes it out.
    for name in [name for name, original in baseline["files"].items() if original is None]:
        path = Path(name)
        if contents.get(path) is not None:
            continue
        try:
            os.lstat(path)
        except FileNotFoundError:
            del baseline["files"][name]


def _remember_keys(baseline: dict[str, Any], plan: Plan) -> None:
    """Record the shared files BigStyle creates and the values `plan`'s keys replace."""
    # A shared file BigStyle creates goes at restore; one it found, empty or not, stays.
    for path in [*plan.keys, *plan.edits]:
        name = str(path)
        first = name not in baseline["keys"] and name not in baseline["edits"]
        if first and not os.path.lexists(path) and name not in baseline["created"]:
            baseline["created"].append(name)
    for path, changes in plan.keys.items():
        originals = baseline["keys"].setdefault(str(path), {})
        entries = read_entries(read_text(path))
        for group, values in changes.items():
            saved = originals.setdefault(group, {})
            # A plan key may carry its flags (`Theme[$e]`): the original is the key's.
            for key in map(key_of, values):
                if key in saved:
                    continue
                name, value = entries.get(group, {}).get(key, (key, None))
                if value is not None:
                    try:
                        validate_value(value)
                    except ValueError as error:
                        raise ValueError(
                            f"{path}: [{group}] {key} holds a value restore could not "
                            f"write back: {error}"
                        ) from error
                saved[key] = value
                if name != key:
                    spelled = baseline["names"].setdefault(str(path), {})
                    spelled.setdefault(group, {})[key] = name


def _remember_edits(baseline: dict[str, Any], plan: Plan) -> None:
    """Record the files `plan` edits and the text each edit displaces."""
    for path, change in plan.edits.items():
        first = str(path) not in baseline["edits"]
        if first:
            baseline["edits"].append(str(path))
        if change.displaced is None:
            continue
        recorded = None if first else baseline["displaced"].get(str(path), "")
        displaced = change.displaced(read_text(path), recorded)
        if displaced:
            baseline["displaced"][str(path)] = displaced


def apply(paths: UserPaths, plan: Plan, desktop: DesktopSettings) -> None:
    """Publish `plan`, remembering what it replaced the first time it did."""
    with writer_lock(paths.lock):
        _undo_journal(paths, desktop)
        try:
            baseline = _load_record(paths.baseline)
        except FileNotFoundError:
            baseline = {
                "roots": [],
                "files": {},
                "keys": {},
                "names": {},
                "edits": [],
                "created": [],
                "settings": {},
                "displaced": {},
            }
        # Files written under a root an earlier session named stay restorable.
        roots = list(dict.fromkeys([*baseline["roots"], *(str(root) for root in paths.roots)]))

        contents = _contents(plan)
        _remember_files(baseline, plan, contents)
        _remember_keys(baseline, plan)
        _remember_edits(baseline, plan)
        for key in plan.settings:
            if key not in baseline["settings"]:
                baseline["settings"][key] = desktop.read(key)

        named = [*baseline["files"], *baseline["keys"], *baseline["edits"]]
        baseline["roots"] = [
            root for root in roots if any(_lies_under(name, [root]) for name in named)
        ]
        _publish(paths, contents, plan.settings, desktop, baseline)


def reapply_edits(paths: UserPaths, edits: Mapping[Path, Edit]) -> None:
    """Apply `edits` again to the files an earlier apply edited; the caller holds the lock.

    The baseline already names each of those files, so a restore takes the
    new text back out as it took the old. A file it does not name is left
    alone, and so is the text the baseline kept of what apply displaced.
    Nothing is edited while a change that was cut short waits to be finished or undone.
    """
    if status(paths) is not ApplyState.APPLIED:
        return
    baseline = _load_record(paths.baseline)
    for path, change in edits.items():
        if str(path) not in baseline["edits"]:
            continue
        text = read_text(path)
        edited = change.apply(text)
        if edited != text:
            _write(path, edited.encode() if edited else None)


def restore(
    paths: UserPaths,
    undo: Callable[
        [tuple[Path, ...]], Callable[[Path], Callable[[str, str, bool], str | None] | None]
    ],
    desktop: DesktopSettings,
    also: Callable[[], None] = lambda: None,
) -> list[str] | None:
    """Put back everything the baseline remembers; None when there is nothing to restore.

    A key KConfig locks now with another value stays as it is: the list names
    each one, as `path: [group] name`, and restore puts back the rest.
    `undo`, given the roots the baseline names its files under, names by its
    path how to take BigStyle's block back out of a shared file that holds one,
    given its text, what the baseline kept of the text apply displaced ("" for
    none) and whether BigStyle created the file; None removes the file. A file it
    does not know stops the restore before anything is written. `also` runs
    under the same lock once the baseline is restored, or when there is none.
    """
    with writer_lock(paths.lock):
        _undo_journal(paths, desktop)
        try:
            baseline = _load_record(paths.baseline)
        except FileNotFoundError:
            also()
            return None
        if baseline["settings"] and not desktop.available:
            raise RuntimeError(_NEEDS_SESSION)
        contents: dict[Path, bytes | None] = {
            Path(name): _decode_bytes(content) for name, content in baseline["files"].items()
        }
        # A record from before `created` names none: a file it emptied stays.
        # One that is gone is not made again only to be empty.
        shared = [*baseline["keys"], *baseline["edits"]]
        created = {*baseline["created"], *(name for name in shared if not os.path.lexists(name))}
        kept: list[str] = []
        for name, originals in baseline["keys"].items():
            path = Path(name)
            spelled = baseline["names"].get(name, {})
            changes = {
                group: {
                    spelled.get(group, {}).get(key, key): value for key, value in values.items()
                }
                for group, values in originals.items()
            }
            for group, locked_name in locked_changes(read_text(path), changes):
                kept.append(f"{path}: [{group}] {locked_name}")
                changes[group] = {
                    key: value
                    for key, value in changes[group].items()
                    if key_of(key) != key_of(locked_name)
                }
            restored = _edited(path, changes)
            contents[path] = None if not restored and name in created else restored.encode()
        take_out_of = undo(tuple(Path(root) for root in baseline["roots"]))
        for name in baseline["edits"]:
            path = Path(name)
            take_out = take_out_of(path)
            if take_out is None:
                raise ValueError(f"{path}: restore does not know how to take BigStyle's lines out")
            displaced = baseline["displaced"].get(name, "")
            text = read_text(path)
            try:
                edited = take_out(text, displaced, name in created)
            except ValueError as error:
                raise ValueError(f"{path}: {error}") from error
            contents[path] = None if edited is None else edited.encode()
        _publish(paths, contents, baseline["settings"], desktop, None)
        also()
        return kept
