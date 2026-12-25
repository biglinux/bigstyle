"""A change a crash cut short is finished by the next apply or taken out by the next restore."""

import base64
import json
import os
import shutil
import stat
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from itertools import count
from pathlib import Path

import pytest
from bigstyle import operations, transaction
from bigstyle.depth import ButtonShape, DepthPreferences
from bigstyle.desktop import undo_edits
from bigstyle.flatpak import FlatpakAccess
from bigstyle.model import AppearanceProfile, ThemeVariant
from bigstyle.operations import apply_style, restore_style
from bigstyle.transaction import ApplyState, Plan, UserPaths, apply, restore, status
from bigstyle.typography import FontFace, FontRole, Typography

LEGACY = "/* Current mode fallback */\nrow { color: red; }\n"
FONTS = '<?xml version="1.0"?>\n<fontconfig>\n</fontconfig>\n'
GRANTS = "[Context]\nfilesystems=~/Projects;xdg-config/gtk-3.0:rw;\n"
FOUND_SETTINGS = {"color-scheme": "'default'"}


class Cut(BaseException):
    """The process ends here: nothing after it runs, a rollback included."""


class Settings:
    available = True

    def __init__(self) -> None:
        self.values = dict(FOUND_SETTINGS)

    def read(self, key: str) -> str | None:
        return self.values.get(key)

    def write(self, key: str, value: str | None) -> None:
        if value is None:
            self.values.pop(key, None)
        else:
            self.values[key] = value


def _stopped_at(
    step: int, error: BaseException, settings: Settings, run: Callable[[], object]
) -> bool:
    """Run `run` with `error` raised in place of its write number `step`; whether it had so many.

    Every write after a `Cut` raises it again: a dead process rolls nothing back.
    """
    made = 0

    def counted(write: Callable[..., None]) -> Callable[..., None]:
        def stopping(*args: object, **options: object) -> None:
            nonlocal made
            made += 1
            if made == step + 1 or (made > step and isinstance(error, Cut)):
                raise error
            write(*args, **options)

        return stopping

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(transaction, "atomic_write", counted(transaction.atomic_write))
        patch.setattr(transaction, "atomic_remove", counted(transaction.atomic_remove))
        patch.setattr(settings, "write", counted(settings.write))
        try:
            run()
        except type(error) as raised:
            assert raised is error
    return made > step


def _append(line: str) -> Callable[[str], str]:
    return lambda text: text + line


# What each shared file holds before BigStyle (None: no file), and an unrelated change to it.
SHARED: dict[str, tuple[str | None, Callable[[str], str]]] = {
    "config/kdeglobals": (
        "[General]\nColorScheme=Breeze\n\n[Icons]\nTheme[$e]=$HOME/icons\n",
        _append("[Mine]\nx=2\n"),
    ),
    "config/big-qt-themerc": (None, _append("[Mine]\nx=2\n")),
    "config/gtk-3.0/settings.ini": (
        "[Settings]\ngtk-theme-name=Breeze\n",
        _append("[Mine]\nx=2\n"),
    ),
    "config/gtk-4.0/settings.ini": (None, _append("[Mine]\nx=2\n")),
    "config/gtk-3.0/gtk.css": (None, _append("button { color: red; }\n")),
    "config/gtk-4.0/gtk.css": (
        f"{LEGACY}@import 'colors.css';\n",
        _append("button { color: red; }\n"),
    ),
    "config/fontconfig/fonts.conf": (
        FONTS,
        lambda text: (text or FONTS).replace("</font", "  <dir>~/mine</dir>\n</font"),
    ),
    "config/big-compositor/config.toml": (
        "[input]\nrepeat = 30\n",
        _append("[mine]\nx = 2\n"),
    ),
    # A grant revoked.
    "data/flatpak/overrides/global": (GRANTS, lambda text: text.replace("~/Projects;", "")),
    "mozilla/a.default/user.js": (
        'user_pref("browser.startup.page", 3);\n',
        _append('user_pref("mine", 2);\n'),
    ),
    "mozilla/a.default/chrome/userChrome.css": (None, _append("#mine { color: red; }\n")),
}


def _desktop(root: Path) -> UserPaths:
    """Return a desktop as it was before BigStyle, over whatever `root` held."""
    if root.exists():
        shutil.rmtree(root)
    (root / "mozilla").mkdir(parents=True)
    (root / "mozilla" / "profiles.ini").write_text(
        "[Profile0]\nName=a\nIsRelative=1\nPath=a.default\n"
    )
    for name, (text, _change) in SHARED.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        if text is not None:
            (root / name).write_text(text)
    return UserPaths(root / "config", root / "data", root / "state", root / "mozilla")


def _environment(root: Path) -> dict[str, str]:
    return {"HOME": str(root), "XDG_DATA_DIRS": str(root / "usr")}


def _style_plan(paths: UserPaths, variant: ThemeVariant, *, everything: bool) -> Plan:
    """Return what a real apply publishes, with two of the files only BigStyle writes.

    Without `everything` the fonts and the Flatpak grants stay out of it.
    """
    plan = operations._restorable_plan(
        paths,
        AppearanceProfile.defaults(variant),
        DepthPreferences(button_shape=ButtonShape.SQUARE),
        Typography(faces={FontRole.INTERFACE: FontFace("Cantarell", 11)}) if everything else None,
        None,
        FlatpakAccess.defaults() if everything else None,
        _environment(paths.config_home.parent),
        Settings(),
        (),
    )
    owned = (paths.profile, paths.config_home / "gtk-3.0" / "bigstyle.css")
    return replace(plan, files={path: plan.files[path] for path in owned})


def _restore(paths: UserPaths, settings: Settings) -> None:
    assert restore(paths, partial(undo_edits, paths), settings) == []


def _tree(root: Path) -> dict[str, bytes]:
    """Return every file but the lock BigStyle keeps."""
    return {
        name: path.read_bytes()
        for path in root.rglob("*")
        if path.is_file() and (name := str(path.relative_to(root))) != "state/bigstyle/lock"
    }


def _lines(content: bytes | str) -> list[str]:
    text = content if isinstance(content, str) else content.decode()
    return [line for line in text.splitlines() if line.strip()]


@pytest.mark.parametrize("changed_since", [False, True])
@pytest.mark.parametrize("apply_between", [False, True])
@pytest.mark.parametrize("interrupted", ["first apply", "second apply", "restore"])
def test_cut_change_restores(
    tmp_path: Path, interrupted: str, apply_between: bool, changed_since: bool
) -> None:
    """A cut at each write in turn, then others' changes, then a restore."""
    root = tmp_path / "home"
    paths = _desktop(root)
    found = _tree(root)
    whole = _style_plan(paths, ThemeVariant.DARK, everything=True)
    partly = _style_plan(paths, ThemeVariant.LIGHT, everything=False)
    for step in count():
        _desktop(root)
        settings = Settings()
        if interrupted != "first apply":
            apply(paths, whole, settings)
        change = {
            "first apply": partial(apply, paths, whole, settings),
            "second apply": partial(apply, paths, partly, settings),
            "restore": partial(_restore, paths, settings),
        }[interrupted]
        if not _stopped_at(step, Cut(), settings, change):
            break
        if changed_since:
            for name, (_text, edited) in SHARED.items():
                path = root / name
                path.write_text(edited(path.read_text() if path.exists() else ""))
            settings.values["cursor-size"] = "48"

        if apply_between:
            apply(paths, partly, settings)
            assert status(paths) is ApplyState.APPLIED, step
        restore(paths, partial(undo_edits, paths), settings)

        assert status(paths) is ApplyState.NOT_APPLIED, step
        left = _tree(root)
        left.pop("state/bigstyle/unfinished", None)
        if changed_since:
            assert settings.values == {**FOUND_SETTINGS, "cursor-size": "48"}, step
            assert set(left) == {*found, *SHARED}, step
            for name, (text, edited) in SHARED.items():
                assert _lines(left[name]) == _lines(edited(text or "")), (step, name)
        else:
            assert settings.values == FOUND_SETTINGS, step
            assert left == found, step
    assert step > 10


def test_cut_change_is_reported_until_finished(tmp_path: Path) -> None:
    paths, settings = _desktop(tmp_path / "home"), Settings()
    plan = _style_plan(paths, ThemeVariant.DARK, everything=True)
    assert _stopped_at(5, Cut(), settings, partial(apply, paths, plan, settings))
    assert status(paths) is ApplyState.RECOVERY_NEEDED

    apply(paths, plan, settings)

    assert status(paths) is ApplyState.APPLIED
    assert _stopped_at(5, Cut(), settings, partial(_restore, paths, settings))
    assert status(paths) is ApplyState.RECOVERY_NEEDED


@pytest.mark.parametrize("failing", ["first apply", "second apply", "restore"])
def test_failed_write_puts_everything_back(tmp_path: Path, failing: str) -> None:
    """An error at each write in turn, files, settings and baseline alike."""
    root = tmp_path / "home"
    paths = _desktop(root)
    whole = _style_plan(paths, ThemeVariant.DARK, everything=True)
    partly = _style_plan(paths, ThemeVariant.LIGHT, everything=False)
    for step in count():
        _desktop(root)
        settings = Settings()
        if failing != "first apply":
            apply(paths, whole, settings)
        before, values = _tree(root), dict(settings.values)
        change = {
            "first apply": partial(apply, paths, whole, settings),
            "second apply": partial(apply, paths, partly, settings),
            "restore": partial(_restore, paths, settings),
        }[failing]
        if not _stopped_at(step, OSError("disk full"), settings, change):
            break
        after = _tree(root)
        if after == before:
            assert settings.values == values, step
            continue
        # Only the marker's own removal, the last write, fails with the change done.
        assert "state/bigstyle/unfinished" in after, step
        last = step
    assert last == step - 1 > 9


def test_restore_syncs_before_baseline_goes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A power cut after a restore never finds BigStyle's files alone."""
    root = tmp_path / "home"
    paths, settings = _desktop(root), Settings()
    files = [root / name for name in SHARED]
    synced: dict[int, list[str]] = {}
    real_sync, real_remove = os.fsync, transaction.atomic_remove

    def record_sync(descriptor: int) -> None:
        found = os.fstat(descriptor)
        listed = stat.S_ISDIR(found.st_mode)
        synced[found.st_ino] = sorted(os.listdir(descriptor)) if listed else []
        real_sync(descriptor)

    def check_at_the_baseline(path: Path, *, durable: bool = False) -> None:
        if path == paths.baseline:
            checked.append(path)
            for file in files:
                if file.exists():
                    assert file.stat().st_ino in synced, file
                directory = file.parent
                assert synced[directory.stat().st_ino] == sorted(os.listdir(directory)), file
        real_remove(path, durable=durable)

    checked: list[Path] = []
    monkeypatch.setattr(os, "fsync", record_sync)
    monkeypatch.setattr(transaction, "atomic_remove", check_at_the_baseline)
    apply(paths, _style_plan(paths, ThemeVariant.DARK, everything=True), settings)
    # The marker and the baseline, in the one directory they share.
    assert {paths.baseline.stat().st_ino, paths.state.stat().st_ino} < set(synced)
    assert len(synced) == 3

    _restore(paths, settings)

    assert checked == [paths.baseline]


def test_marker_syncs_before_anything_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second change leaves the baseline as it is, so the marker alone tells of a power cut."""
    paths, settings = _desktop(tmp_path / "home"), Settings()
    apply(paths, _style_plan(paths, ThemeVariant.DARK, everything=True), settings)
    synced: set[int] = set()
    real_sync, real_write = os.fsync, transaction._write

    def record_sync(descriptor: int) -> None:
        synced.add(os.fstat(descriptor).st_ino)
        real_sync(descriptor)

    def check_the_marker(path: Path, content: bytes | None, *, durable: bool = False) -> None:
        checked.append(path)
        assert {paths.unfinished.stat().st_ino, paths.state.stat().st_ino} <= synced
        real_write(path, content, durable=durable)

    checked: list[Path] = []
    monkeypatch.setattr(os, "fsync", record_sync)
    monkeypatch.setattr(transaction, "_write", check_the_marker)

    apply(paths, _style_plan(paths, ThemeVariant.LIGHT, everything=False), settings)

    assert checked


def test_restore_ends_despite_its_marker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The desktop is told and the library goes though the marker cannot be removed."""
    paths, settings = _desktop(tmp_path / "home"), Settings()
    apply(paths, _style_plan(paths, ThemeVariant.DARK, everything=True), settings)
    real_remove = transaction.atomic_remove

    def refuse_the_marker(path: Path, *, durable: bool = False) -> None:
        if path == paths.unfinished:
            raise PermissionError("the marker stays")
        real_remove(path, durable=durable)

    monkeypatch.setattr(transaction, "atomic_remove", refuse_the_marker)
    ended: list[bool] = []

    kept = restore(paths, partial(undo_edits, paths), settings, lambda: ended.append(True))

    assert (kept, ended, status(paths)) == ([], [True], ApplyState.NOT_APPLIED)


def test_rollback_syncs_before_baseline_goes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A power cut after a failed first apply never finds its files alone."""
    root = tmp_path / "home"
    paths, settings = _desktop(root), Settings()
    found = _tree(root)
    synced: set[int] = set()
    real_sync, real_remove = os.fsync, transaction.atomic_remove

    def record_sync(descriptor: int) -> None:
        synced.add(os.fstat(descriptor).st_ino)
        real_sync(descriptor)

    def check_at_the_baseline(path: Path, *, durable: bool = False) -> None:
        if path == paths.baseline:
            checked.append(path)
            for file in (root / name for name in SHARED if name in found):
                assert {file.stat().st_ino, file.parent.stat().st_ino} <= synced, file
        real_remove(path, durable=durable)

    def refuse(_key: str, _value: str | None) -> None:
        monkeypatch.setattr(settings, "write", lambda _key, _value: None)
        raise OSError("no settings")

    checked: list[Path] = []
    monkeypatch.setattr(os, "fsync", record_sync)
    monkeypatch.setattr(transaction, "atomic_remove", check_at_the_baseline)
    monkeypatch.setattr(settings, "write", refuse)
    with pytest.raises(OSError, match="no settings"):
        apply(paths, _style_plan(paths, ThemeVariant.DARK, everything=True), settings)

    assert checked == [paths.baseline]
    assert _tree(root) == found


def _cut_in_the_rollback(step: int, paths: UserPaths, settings: Settings) -> bool:
    """Fail a restore as it syncs the baseline's removal, and cut the rollback before its
    write number `step`; whether the rollback had so many."""
    made = -1

    def counted(write: Callable[..., None]) -> Callable[..., None]:
        def stopping(*args: object, **options: object) -> None:
            nonlocal made
            if made >= 0:
                made += 1
                if made > step:
                    raise Cut
            write(*args, **options)
            if made < 0 and args[0] == paths.baseline:
                made = 0
                raise OSError("directory not synced")

        return stopping

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(transaction, "atomic_write", counted(transaction.atomic_write))
        patch.setattr(transaction, "atomic_remove", counted(transaction.atomic_remove))
        patch.setattr(settings, "write", counted(settings.write))
        with pytest.raises((Cut, OSError)):
            _restore(paths, settings)
    return made > step


def test_cut_rollback_of_restore_restores(tmp_path: Path) -> None:
    """The baseline goes back before any file a rollback changes."""
    root = tmp_path / "home"
    paths = _desktop(root)
    found = _tree(root)
    plan = _style_plan(paths, ThemeVariant.DARK, everything=True)
    for step in count():
        _desktop(root)
        settings = Settings()
        apply(paths, plan, settings)
        cut = _cut_in_the_rollback(step, paths, settings)

        restore(paths, partial(undo_edits, paths), settings)

        left = _tree(root)
        left.pop("state/bigstyle/unfinished", None)
        assert left == found, step
        assert settings.values == FOUND_SETTINGS, step
        if not cut:
            break
    assert step > 10


def test_rollback_keeps_an_earlier_marker(tmp_path: Path) -> None:
    paths, settings = _desktop(tmp_path / "home"), Settings()
    plan = _style_plan(paths, ThemeVariant.DARK, everything=True)
    change = partial(apply, paths, plan, settings)
    assert _stopped_at(5, Cut(), settings, change)

    assert _stopped_at(3, OSError("disk full"), settings, change)

    assert status(paths) is ApplyState.RECOVERY_NEEDED


def test_removed_file_returns_only_with_values(tmp_path: Path) -> None:
    root = tmp_path / "home"
    paths, settings = _desktop(root), Settings()
    apply(paths, _style_plan(paths, ThemeVariant.DARK, everything=True), settings)
    for name in SHARED:
        (root / name).unlink()

    _restore(paths, settings)

    assert {name: (root / name).read_text() for name in SHARED if (root / name).exists()} == {
        "config/kdeglobals": "[General]\nColorScheme=Breeze\n",
        "config/gtk-3.0/settings.ini": "[Settings]\ngtk-theme-name=Breeze\n",
        "config/gtk-4.0/gtk.css": LEGACY,
        "data/flatpak/overrides/global": "[Context]\nfilesystems=xdg-config/gtk-3.0:rw;\n",
    }


def test_refused_restore_names_its_file(tmp_path: Path) -> None:
    paths, settings = _desktop(tmp_path / "home"), Settings()
    apply(paths, _style_plan(paths, ThemeVariant.DARK, everything=True), settings)
    record = json.loads(paths.baseline.read_text())
    record["displaced"][str(paths.flatpak_overrides)] = "\nno value"
    paths.baseline.write_text(json.dumps(record))

    with pytest.raises(ValueError, match=f"^{paths.flatpak_overrides}: "):
        _restore(paths, settings)


@pytest.mark.parametrize("step", [3, 12, 24])
def test_cut_apply_style_restores(tmp_path: Path, step: int) -> None:
    """The command's own path, its palette library included."""
    root = tmp_path / "home"
    paths, settings, environment = _desktop(root), Settings(), _environment(root)
    found = _tree(root)
    style = partial(
        apply_style,
        paths,
        AppearanceProfile.defaults(ThemeVariant.DARK),
        flatpak=FlatpakAccess.defaults(),
        environment=environment,
        desktop=settings,
    )
    assert _stopped_at(step, Cut(), settings, style)
    assert status(paths) is ApplyState.RECOVERY_NEEDED

    style()

    assert status(paths) is ApplyState.APPLIED
    assert restore_style(paths, settings, environment) == []
    assert _tree(root) == found
    assert settings.values == FOUND_SETTINGS


@pytest.mark.parametrize("baseline_written", [False, True])
@pytest.mark.parametrize("then_apply", [False, True])
def test_earlier_version_journal_is_undone_whole(
    tmp_path: Path, then_apply: bool, baseline_written: bool
) -> None:
    """A journal of files first and baseline last, from an upgrade."""
    root = tmp_path / "home"
    paths, settings = _desktop(root), Settings()
    found = _tree(root)
    plan = _style_plan(paths, ThemeVariant.DARK, everything=True)
    apply(paths, plan, settings)
    written = {name for name, content in _tree(root).items() if found.get(name) != content}
    journal = {
        "version": 2,
        "roots": [str(path) for path in paths.roots],
        "files": {
            str(root / name): base64.b64encode(found[name]).decode() if name in found else None
            for name in written
        },
        "settings": {key: FOUND_SETTINGS.get(key) for key in plan.settings},
    }
    paths.journal.write_text(json.dumps(journal))
    if not baseline_written:
        paths.baseline.unlink()
    assert status(paths) is ApplyState.RECOVERY_NEEDED

    if then_apply:
        apply(paths, plan, settings)
        assert status(paths) is ApplyState.APPLIED
        _restore(paths, settings)
    else:
        assert restore(paths, partial(undo_edits, paths), settings) is None

    assert _tree(root) == found
    assert settings.values == FOUND_SETTINGS
    assert status(paths) is ApplyState.NOT_APPLIED
