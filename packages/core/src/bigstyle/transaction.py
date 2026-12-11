"""One locked, journaled change to the files BigStyle writes, and its undo.

A change touches three kinds of file:

- files BigStyle owns whole (its stylesheets, its color scheme, its state);
- keys inside files other programs share (`kdeglobals`, `big-qt-themerc`, the GTK
  `settings.ini` files), changed one key at a time;
- blocks BigStyle adds to shared files and can take out again by subtraction
  (its fontconfig rules, its GTK 4 import, its Flatpak grants).

The baseline remembers what each owned file and each shared key held before
BigStyle first touched it, so a restore puts back exactly that. The journal
holds the bytes of every file one apply is about to change, so a crash in the
middle is undone on the next run.
"""

import base64
import fcntl
import json
import os
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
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
        return self.state / "journal.json"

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
    """Write or remove a record, synced: recovery depends on the order records change in."""
    if content is None:
        atomic_remove(path, durable=True)
    else:
        atomic_write(path, content, mode=0o600, durable=True)


def _save_record(path: Path, record: Mapping[str, Any]) -> None:
    """Write a record `_load_record` reads back, or refuse before changing anything."""
    _write_record(path, _record_bytes(path, record))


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


def _write(path: Path, content: bytes | None) -> None:
    if content is None:
        atomic_remove(path)
    else:
        atomic_write(path, content)


def _publish(
    paths: UserPaths,
    roots: list[str],
    contents: Mapping[Path, bytes | None],
    settings: Mapping[str, str | None],
    desktop: DesktopSettings,
    baseline: Mapping[str, Any] | None,
) -> None:
    """Write `contents`, `settings` and `baseline` under a journal that can undo all three.

    The journal names its files under `roots`, the roots of the record they
    come from. A `baseline` of None removes the one on disk.
    """
    record = None if baseline is None else _record_bytes(paths.baseline, baseline)
    previous_record = read_regular_file(paths.baseline, MAX_RECORD_BYTES)
    changed = {path: content for path, content in contents.items() if _read(path) != content}
    previous_settings = {key: desktop.read(key) for key in settings}
    changed_settings = {
        key: value for key, value in settings.items() if previous_settings[key] != value
    }
    if not changed and not changed_settings and record == previous_record:
        return
    before = {str(path): _encode_bytes(_read(path)) for path in changed}
    if record != previous_record:
        before[str(paths.baseline)] = _encode_bytes(previous_record)
    _save_record(
        paths.journal,
        {
            "roots": [*roots, str(paths.state_home)],
            "files": before,
            "settings": {key: previous_settings[key] for key in changed_settings},
        },
    )
    try:
        for path, content in changed.items():
            _write(path, content)
        for key, value in changed_settings.items():
            desktop.write(key, value)
        if record != previous_record:
            _write_record(paths.baseline, record)
    except BaseException:
        _recover(paths, desktop)
        raise
    atomic_remove(paths.journal, durable=True)


def _recover(paths: UserPaths, desktop: DesktopSettings) -> bool:
    """Undo the apply the journal describes; the journal stays until every part is undone."""
    try:
        journal = _load_record(paths.journal)
    except FileNotFoundError:
        return False
    if journal["settings"] and not desktop.available:
        raise RuntimeError(_NEEDS_SESSION)
    errors: list[Exception] = []
    for name, content in journal["files"].items():
        path, before = Path(name), _decode_bytes(content)
        try:
            unchanged = _read(path) == before
        except OSError, ValueError:
            unchanged = False
        # A file the apply never got to, one it could not write among them.
        if unchanged:
            continue
        try:
            (_write_record if path == paths.baseline else _write)(path, before)
        except (OSError, ValueError) as error:
            errors.append(error)
    for key, value in journal["settings"].items():
        desktop.write(key, value)
    if errors:
        raise errors[0]
    atomic_remove(paths.journal, durable=True)
    return True


def status(paths: UserPaths) -> ApplyState:
    """Report whether BigStyle is applied, without changing anything."""
    if paths.journal.exists():
        return ApplyState.RECOVERY_NEEDED
    if paths.baseline.exists():
        return ApplyState.APPLIED
    return ApplyState.NOT_APPLIED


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


def _check_restore_journal(
    paths: UserPaths,
    baseline: Mapping[str, Any],
    contents: Mapping[Path, bytes | None],
    settings: Mapping[str, str | None],
) -> None:
    """Refuse an apply whose files restore could not journal, so restore never refuses for good.

    Restore's journal holds the bytes of every file it changes, as this apply
    leaves them, and the baseline it removes.
    """
    files: dict[str, str | None] = {str(paths.baseline): _encode_bytes(_encoded(baseline))}
    unreadable = 0
    for name in dict.fromkeys([*baseline["files"], *baseline["keys"], *baseline["edits"]]):
        path = Path(name)
        if path in contents:
            files[name] = _encode_bytes(contents[path])
            continue
        try:
            files[name] = _encode_bytes(_read(path))
        except OSError, ValueError:
            # A file this apply leaves alone may be readable again by restore:
            # count it at the most restore would journal of it.
            files[name] = ""
            unreadable += 1
    journal = {
        "roots": [*baseline["roots"], str(paths.state_home)],
        "files": files,
        "settings": {**baseline["settings"], **settings},
    }
    largest_entry = 4 * ((MAX_CONFIG_BYTES + 2) // 3)  # base64 of the largest file
    if len(_encoded(journal)) + unreadable * largest_entry > MAX_RECORD_BYTES:
        raise ValueError(
            f"the files BigStyle changes would pass the {MAX_RECORD_BYTES} bytes "
            "restore can journal"
        )


def _remember_files(
    baseline: dict[str, Any], plan: Plan, contents: Mapping[Path, bytes | None]
) -> None:
    """Record what each file `plan` replaces held, the first time it does."""
    for path in plan.files:
        baseline["files"].setdefault(str(path), _encode_bytes(_read(path)))
    # A file absent before BigStyle, absent now and not written by this apply
    # has nothing to restore. Forgetting it keeps the baseline from holding
    # every accent overlay any apply wrote; one this apply removes is
    # forgotten by the next, so a rollback of this one still restores it.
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
        _recover(paths, desktop)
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
        _check_restore_journal(paths, baseline, contents, plan.settings)
        _publish(paths, baseline["roots"], contents, dict(plan.settings), desktop, baseline)


def reapply_edits(paths: UserPaths, edits: Mapping[Path, Edit]) -> None:
    """Apply `edits` again to the files an earlier apply edited; the caller holds the lock.

    The baseline already names each of those files, so a restore takes the
    new text back out as it took the old. A file it does not name is left
    alone, and so is the text the baseline kept of what apply displaced.
    Nothing is edited while an interrupted apply waits for recovery.
    """
    if paths.journal.exists():
        return
    try:
        baseline = _load_record(paths.baseline)
    except FileNotFoundError:
        return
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
        _recover(paths, desktop)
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
        created = set(baseline["created"])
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
            edited = take_out(read_text(path), displaced, name in created)
            contents[path] = None if edited is None else edited.encode()
        _publish(paths, baseline["roots"], contents, baseline["settings"], desktop, None)
        also()
        return kept


def recover(paths: UserPaths, desktop: DesktopSettings) -> bool:
    """Undo an apply a crash interrupted; False when there was none."""
    with writer_lock(paths.lock):
        return _recover(paths, desktop)
