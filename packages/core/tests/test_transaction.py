import errno
import json
import os
from collections.abc import Callable
from dataclasses import replace
from functools import partial
from pathlib import Path
from xml.etree import ElementTree

import pytest
from bigstyle import transaction
from bigstyle.desktop import undo_edits
from bigstyle.fontconfig import SKELETON, render_block, with_block
from bigstyle.keyfile import read_groups
from bigstyle.storage import UnsupportedFormat
from bigstyle.transaction import ApplyState, Edit, Plan, UserPaths, apply, restore, status
from bigstyle.typography import FontFace, FontRole, Typography


class FakeSettings:
    def __init__(self, values: dict[str, str] | None = None, *, available: bool = True) -> None:
        self.values = dict(values or {})
        self.available = available

    def read(self, key: str) -> str | None:
        return self.values.get(key)

    def write(self, key: str, value: str | None) -> None:
        if value is None:
            self.values.pop(key, None)
        else:
            self.values[key] = value


def _append(line: str) -> Edit:
    return Edit(lambda text: text if line in text else text + line)


def _take_out(line: str) -> Callable[[str, str, bool], str | None]:
    def take_back(text: str, _displaced: str, created: bool) -> str | None:
        kept = text.replace(line, "")
        return None if created and not kept else kept

    return take_back


@pytest.fixture
def paths(tmp_path: Path) -> UserPaths:
    return UserPaths(tmp_path / "config", tmp_path / "data", tmp_path / "state")


@pytest.fixture
def home(paths: UserPaths) -> dict[str, Path]:
    """A desktop with settings of its own before BigStyle arrives."""
    kdeglobals = paths.config_home / "kdeglobals"
    kdeglobals.parent.mkdir(parents=True)
    kdeglobals.write_text("[General]\nColorScheme=Breeze\nfont=Noto Sans,10\n\n[KDE]\nmine=1\n")
    shared = paths.config_home / "fonts.conf"
    shared.write_text("<fontconfig/>\n")
    return {"kdeglobals": kdeglobals, "shared": shared, "owned": paths.data_home / "owned.css"}


def _plan(home: dict[str, Path], scheme: str, owned: bytes = b"ours") -> Plan:
    return Plan(
        files={home["owned"]: owned},
        keys={home["kdeglobals"]: {"General": {"ColorScheme": scheme, "widgetStyle": "Big"}}},
        edits={home["shared"]: _append("<!-- ours -->\n")},
        settings={"color-scheme": "'prefer-dark'"},
    )


def _snapshot(home: dict[str, Path]) -> dict[str, bytes | None]:
    return {name: path.read_bytes() if path.exists() else None for name, path in home.items()}


def test_restore_returns_every_byte(paths: UserPaths, home: dict[str, Path]) -> None:
    before = _snapshot(home)
    settings = FakeSettings({"color-scheme": "'default'"})

    apply(paths, _plan(home, "BigStyle"), settings)
    apply(paths, _plan(home, "BigStyle", owned=b"second"), settings)

    assert status(paths) is ApplyState.APPLIED
    assert "ColorScheme=BigStyle" in home["kdeglobals"].read_text()
    assert home["owned"].read_bytes() == b"second"
    assert settings.values == {"color-scheme": "'prefer-dark'"}

    assert (
        restore(paths, lambda _roots: {home["shared"]: _take_out("<!-- ours -->\n")}.get, settings)
        == []
    )

    assert _snapshot(home) == before
    assert settings.values == {"color-scheme": "'default'"}
    assert status(paths) is ApplyState.NOT_APPLIED


def test_restore_keeps_foreign_changes(paths: UserPaths, home: dict[str, Path]) -> None:
    apply(paths, _plan(home, "BigStyle"), FakeSettings())
    text = home["kdeglobals"].read_text().replace("mine=1", "mine=2")
    home["kdeglobals"].write_text(text)

    restore(
        paths, lambda _roots: {home["shared"]: _take_out("<!-- ours -->\n")}.get, FakeSettings()
    )

    restored = home["kdeglobals"].read_text()
    assert "mine=2" in restored
    assert "ColorScheme=Breeze" in restored
    assert "widgetStyle" not in restored


def test_unchanged_apply_writes_nothing(paths: UserPaths, home: dict[str, Path]) -> None:
    apply(paths, _plan(home, "BigStyle"), FakeSettings())
    stamps = {path: path.stat().st_mtime_ns for path in home.values()}

    apply(paths, _plan(home, "BigStyle"), FakeSettings({"color-scheme": "'prefer-dark'"}))

    assert {path: path.stat().st_mtime_ns for path in home.values()} == stamps


def test_failed_write_rolls_back(
    paths: UserPaths, home: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    before = _snapshot(home)
    real_write = transaction._write
    failures = [home["shared"]]

    def failing_write(path: Path, content: bytes | None) -> None:
        if path in failures:
            failures.remove(path)
            raise OSError("disk full")
        real_write(path, content)

    monkeypatch.setattr(transaction, "_write", failing_write)
    with pytest.raises(OSError, match="disk full"):
        apply(paths, _plan(home, "BigStyle"), FakeSettings())

    assert _snapshot(home) == before
    assert status(paths) is ApplyState.NOT_APPLIED


def test_failed_undo_keeps_journal(
    paths: UserPaths, home: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    before = _snapshot(home)
    settings = FakeSettings({"color-scheme": "'default'"})
    real_write = transaction._write
    # The apply's write of its last file fails, then the undo's of its first.
    calls: list[Path] = []

    def failing_write(path: Path, content: bytes | None) -> None:
        calls.append(path)
        if path == home["shared"] or calls.count(home["owned"]) == 2:
            raise OSError("disk full")
        real_write(path, content)

    monkeypatch.setattr(transaction, "_write", failing_write)
    with pytest.raises(OSError, match="disk full"):
        apply(paths, _plan(home, "BigStyle"), settings)

    assert status(paths) is ApplyState.RECOVERY_NEEDED
    assert transaction.recover(paths, settings)
    assert _snapshot(home) == before
    assert settings.values == {"color-scheme": "'default'"}
    assert status(paths) is ApplyState.NOT_APPLIED


class FailingSettings(FakeSettings):
    def write(self, key: str, value: str | None) -> None:
        if value == "'prefer-dark'":
            raise OSError("dconf unreachable")
        super().write(key, value)


def test_failed_setting_rolls_back_files(paths: UserPaths, home: dict[str, Path]) -> None:
    before = _snapshot(home)
    settings = FailingSettings({"color-scheme": "'default'"})

    with pytest.raises(OSError, match="dconf unreachable"):
        apply(paths, _plan(home, "BigStyle"), settings)

    assert _snapshot(home) == before
    assert settings.values == {"color-scheme": "'default'"}
    assert status(paths) is ApplyState.NOT_APPLIED


def test_interrupted_apply_is_undone_next_time(paths: UserPaths, home: dict[str, Path]) -> None:
    before = _snapshot(home)
    settings = FakeSettings({"color-scheme": "'default'"})
    apply(paths, _plan(home, "BigStyle"), settings)
    applied = _snapshot(home)
    # A crash after the journal of a second apply and after one of its writes.
    paths.journal.write_text(
        json.dumps(
            {
                "version": 2,
                "roots": [str(paths.data_home)],
                "files": {str(home["owned"]): "b3Vycw=="},
                "settings": {"color-scheme": "'prefer-dark'"},
            }
        )
    )
    home["owned"].write_bytes(b"half")
    settings.values["color-scheme"] = "'prefer-light'"
    assert status(paths) is ApplyState.RECOVERY_NEEDED

    assert transaction.recover(paths, settings)

    assert _snapshot(home) == applied
    assert settings.values == {"color-scheme": "'prefer-dark'"}
    restore(paths, lambda _roots: {home["shared"]: _take_out("<!-- ours -->\n")}.get, settings)
    assert _snapshot(home) == before


def test_settings_restore_needs_a_session(paths: UserPaths, home: dict[str, Path]) -> None:
    apply(paths, _plan(home, "BigStyle"), FakeSettings())

    with pytest.raises(RuntimeError, match="graphical session"):
        restore(paths, lambda _roots: {}.get, FakeSettings(available=False))
    assert status(paths) is ApplyState.APPLIED


def test_baseline_forgets_files_absent_throughout(paths: UserPaths) -> None:
    first, second = paths.data_home / "icons" / "a.svg", paths.data_home / "icons" / "b.svg"

    apply(paths, Plan(files={first: b"a"}), FakeSettings())
    # As each accent's overlay replaces the last one's.
    apply(paths, Plan(files={first: None, second: b"b"}), FakeSettings())
    apply(paths, Plan(files={second: b"b"}), FakeSettings())

    assert set(json.loads(paths.baseline.read_text())["files"]) == {str(second)}
    assert restore(paths, lambda _roots: {}.get, FakeSettings()) == []
    assert not first.exists() and not second.exists()


@pytest.mark.parametrize("before", [b"", None])
@pytest.mark.parametrize("kind", ["keys", "edits"])
def test_restore_leaves_shared_file_as_found(
    paths: UserPaths, kind: str, before: bytes | None
) -> None:
    shared = paths.config_home / "gtk-3.0" / "settings.ini"
    shared.parent.mkdir(parents=True)
    if before is not None:
        shared.write_bytes(before)
    line = "[Settings]\ngtk-theme-name=adw-gtk3\n"
    if kind == "keys":
        plan = Plan(keys={shared: {"Settings": {"gtk-theme-name": "adw-gtk3"}}})
    else:
        plan = Plan(edits={shared: _append(line)})

    apply(paths, plan, FakeSettings())
    assert shared.read_text() == line
    assert restore(paths, lambda _roots: {shared: _take_out(line)}.get, FakeSettings()) == []

    assert (shared.read_bytes() if shared.exists() else None) == before


@pytest.mark.parametrize(
    ("before", "old_record", "after"),
    [
        (None, False, None),
        # A record from before `created`: the file stays, and fontconfig still parses it.
        (None, True, SKELETON),
        (SKELETON, False, SKELETON),
    ],
)
def test_restore_leaves_fonts_conf_parsable(
    paths: UserPaths, before: str | None, old_record: bool, after: str | None
) -> None:
    fonts = paths.config_home / "fontconfig" / "fonts.conf"
    if before is not None:
        fonts.parent.mkdir(parents=True)
        fonts.write_text(before)
    block = render_block(Typography(faces={FontRole.INTERFACE: FontFace("Cantarell", 11)}))
    apply(
        paths,
        Plan(edits={fonts: Edit(lambda text: with_block(text, block))}),
        FakeSettings(),
    )
    if old_record:
        record = json.loads(paths.baseline.read_text())
        del record["created"]
        paths.baseline.write_text(json.dumps(record))

    assert restore(paths, partial(undo_edits, paths), FakeSettings()) == []

    assert (fonts.read_text() if fonts.exists() else None) == after
    if after is not None:
        assert ElementTree.fromstring(after).tag == "fontconfig"


def test_restore_follows_the_apply_roots(
    paths: UserPaths, home: dict[str, Path], tmp_path: Path
) -> None:
    before = _snapshot(home)
    apply(paths, _plan(home, "BigStyle"), FakeSettings())
    elsewhere = UserPaths(tmp_path / "other-config", paths.data_home, paths.state_home)

    assert (
        restore(
            elsewhere,
            lambda _roots: {home["shared"]: _take_out("<!-- ours -->\n")}.get,
            FakeSettings(),
        )
        == []
    )
    assert _snapshot(home) == before


def test_restore_refuses_an_irremovable_edit(paths: UserPaths, home: dict[str, Path]) -> None:
    apply(paths, _plan(home, "BigStyle"), FakeSettings())
    applied = _snapshot(home)

    with pytest.raises(ValueError, match="fonts.conf: restore does not know"):
        restore(paths, lambda _roots: {}.get, FakeSettings())

    assert _snapshot(home) == applied
    assert status(paths) is ApplyState.APPLIED


def test_apply_refuses_an_unrestorable_value(paths: UserPaths, home: dict[str, Path]) -> None:
    home["kdeglobals"].write_text("[General]\nColorScheme=Bree\tze\n")
    before = _snapshot(home)

    with pytest.raises(ValueError, match="ColorScheme"):
        apply(paths, _plan(home, "BigStyle"), FakeSettings())

    assert _snapshot(home) == before
    assert status(paths) is ApplyState.NOT_APPLIED


def test_restore_keeps_a_key_flags(paths: UserPaths) -> None:
    kdeglobals = paths.config_home / "kdeglobals"
    kdeglobals.parent.mkdir(parents=True)
    kdeglobals.write_text("[Icons]\nTheme[$e]=$HOME/icons\n")

    apply(paths, Plan(keys={kdeglobals: {"Icons": {"Theme": "bigicons"}}}), FakeSettings())
    assert kdeglobals.read_text() == "[Icons]\nTheme=bigicons\n"
    assert restore(paths, lambda _roots: {}.get, FakeSettings()) == []

    assert kdeglobals.read_text() == "[Icons]\nTheme[$e]=$HOME/icons\n"


def test_restore_puts_back_a_flagged_key(paths: UserPaths) -> None:
    kdeglobals = paths.config_home / "kdeglobals"
    kdeglobals.parent.mkdir(parents=True)
    kdeglobals.write_text("[Icons]\nTheme=breeze\n")

    apply(paths, Plan(keys={kdeglobals: {"Icons": {"Theme[$e]": "$HOME/icons"}}}), FakeSettings())
    assert restore(paths, lambda _roots: {}.get, FakeSettings()) == []

    assert kdeglobals.read_text() == "[Icons]\nTheme=breeze\n"


def test_baseline_keeps_only_covering_roots(paths: UserPaths, home: dict[str, Path]) -> None:
    apply(paths, _plan(home, "BigStyle"), FakeSettings())

    roots = json.loads(paths.baseline.read_text())["roots"]
    assert roots == [str(paths.config_home), str(paths.data_home)]


def test_apply_refuses_a_locked_key(paths: UserPaths) -> None:
    kdeglobals = paths.config_home / "kdeglobals"
    kdeglobals.parent.mkdir(parents=True)
    kdeglobals.write_text("[Icons]\nTheme[$i]=breeze\n")

    with pytest.raises(ValueError, match=r"kdeglobals: \[Icons\] Theme\[\$i\] is locked"):
        apply(paths, Plan(keys={kdeglobals: {"Icons": {"Theme": "bigicons"}}}), FakeSettings())
    apply(paths, Plan(keys={kdeglobals: {"Icons": {"Theme": "breeze"}}}), FakeSettings())

    assert kdeglobals.read_text() == "[Icons]\nTheme[$i]=breeze\n"


def test_restore_leaves_a_newly_locked_key(paths: UserPaths) -> None:
    kdeglobals = paths.config_home / "kdeglobals"
    kdeglobals.parent.mkdir(parents=True)
    kdeglobals.write_text("[General]\nColorScheme=Breeze\n\n[Icons]\nTheme=breeze\n")
    changes = {"General": {"ColorScheme": "Big"}, "Icons": {"Theme": "bigicons"}}
    apply(paths, Plan(keys={kdeglobals: changes}), FakeSettings())
    kdeglobals.write_text(kdeglobals.read_text().replace("Theme=", "Theme[$i]=mine\nTheme="))

    kept = restore(paths, lambda _roots: {}.get, FakeSettings())

    assert kept == [f"{kdeglobals}: [Icons] Theme[$i]"]
    assert read_groups(kdeglobals.read_text()) == {
        "": {},
        "General": {"ColorScheme": "Breeze"},
        "Icons": {"Theme": "mine"},
    }
    assert status(paths) is ApplyState.NOT_APPLIED


def test_oversized_record_is_never_written(
    paths: UserPaths, home: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    before = _snapshot(home)
    monkeypatch.setattr(transaction, "MAX_RECORD_BYTES", 64)

    with pytest.raises(ValueError, match="64 bytes"):
        apply(paths, _plan(home, "BigStyle"), FakeSettings())

    assert _snapshot(home) == before
    assert status(paths) is ApplyState.NOT_APPLIED


def test_record_past_cap_never_written(paths: UserPaths, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transaction, "MAX_RECORD_BYTES", 64)
    record = {"version": 2, "roots": [str(paths.config_home)], "settings": {"k": "x" * 64}}

    with pytest.raises(ValueError, match="BigStyle reads back"):
        transaction._save_record(paths.baseline, record)

    assert not paths.baseline.exists()


def test_unreadable_recorded_file_counts_at_cap(
    paths: UserPaths, home: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = FakeSettings()
    apply(paths, Plan(files={home["owned"]: b"ours"}), settings)
    # Something replaced the file BigStyle wrote with a FIFO, which is never read.
    home["owned"].unlink()
    os.mkfifo(home["owned"])
    plan = Plan(keys={home["kdeglobals"]: {"General": {"ColorScheme": "Big"}}})

    monkeypatch.setattr(transaction, "MAX_RECORD_BYTES", transaction.MAX_CONFIG_BYTES)
    with pytest.raises(ValueError, match="restore can journal"):
        apply(paths, plan, settings)
    monkeypatch.undo()
    apply(paths, plan, settings)

    assert "ColorScheme=Big" in home["kdeglobals"].read_text()


def test_baseline_past_a_shared_file_limit_still_reads(
    paths: UserPaths, home: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The baseline is a record, read up to MAX_RECORD_BYTES like the journal."""
    settings = FakeSettings()
    apply(paths, _plan(home, "BigStyle"), settings)
    monkeypatch.setattr(transaction, "MAX_CONFIG_BYTES", len(paths.baseline.read_bytes()) - 1)

    apply(paths, _plan(home, "Other"), settings)
    restore(paths, lambda _roots: {home["shared"]: _take_out("<!-- ours -->\n")}.get, settings)

    assert status(paths) is ApplyState.NOT_APPLIED


def test_edit_past_what_restore_reads_is_refused(
    paths: UserPaths, home: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    before = _snapshot(home)
    monkeypatch.setattr(transaction, "MAX_CONFIG_BYTES", len(home["shared"].read_bytes()))

    with pytest.raises(ValueError, match="restore reads back"):
        apply(paths, Plan(edits={home["shared"]: _append("<!-- ours -->\n")}), FakeSettings())

    assert _snapshot(home) == before
    assert status(paths) is ApplyState.NOT_APPLIED


@pytest.mark.parametrize(
    "record",
    [
        {"roots": ["{config}"], "files": {"{config}/a": 1}},
        {"roots": ["{config}"], "keys": {"{config}/kdeglobals": "x"}},
        {"roots": ["{config}"], "keys": {"{config}/kdeglobals": {"General": ["x"]}}},
        {"roots": ["{config}"], "edits": {"{config}/a": 1}},
        {"roots": ["{config}"], "settings": {"color-scheme": 1}},
        {"version": 2, "roots": "{config}"},
        {"version": 2, "roots": ["{config}"], "names": {"{config}/k": {"G": {"Theme": "Other"}}}},
        {"version": 2, "roots": ["{config}"], "displaced": {"{config}/fonts.conf": 1}},
        {"version": 3, "roots": ["{config}"]},
        {"version": 2, "roots": ["{config}"], "created": "{config}/kdeglobals"},
        {"version": 2, "roots": ["{config}"], "created": {"{config}/kdeglobals": 1}},
        {"version": 2, "roots": ["{config}"], "created": 5},
    ],
)
def test_malformed_record_is_refused(
    paths: UserPaths, home: dict[str, Path], record: dict[str, object]
) -> None:
    paths.state.mkdir(parents=True)
    text = json.dumps({"version": 2, **record}).replace("{config}", str(paths.config_home))
    paths.baseline.write_text(text)
    paths.journal.write_text(text)

    with pytest.raises(ValueError, match=str(paths.journal)):
        transaction.recover(paths, FakeSettings())
    paths.journal.unlink()
    with pytest.raises(ValueError, match=str(paths.baseline)):
        restore(paths, lambda _roots: {}.get, FakeSettings())


def test_reapply_waits_for_recovery(paths: UserPaths, home: dict[str, Path]) -> None:
    apply(paths, _plan(home, "BigStyle"), FakeSettings())
    shared = home["shared"].read_text()
    paths.journal.write_text(json.dumps({"version": 2, "files": {}, "settings": {}}))

    transaction.reapply_edits(paths, {home["shared"]: _append("<!-- again -->\n")})

    assert home["shared"].read_text() == shared


@pytest.mark.parametrize(
    "relative",
    [
        {"config_home": Path("config")},
        {"firefox_home": Path(".mozilla/firefox")},
    ],
)
def test_user_paths_must_be_absolute(tmp_path: Path, relative: dict[str, Path]) -> None:
    homes = {"config_home": tmp_path, "data_home": tmp_path, "state_home": tmp_path}

    with pytest.raises(ValueError, match="must be an absolute path"):
        UserPaths(**{**homes, **relative})


def test_newer_record_names_its_format(paths: UserPaths) -> None:
    paths.state.mkdir(parents=True)
    paths.baseline.write_text(json.dumps({"version": 99}))

    with pytest.raises(UnsupportedFormat):
        restore(paths, lambda _roots: {}.get, FakeSettings())


def test_recovery_without_session_keeps_journal(paths: UserPaths, home: dict[str, Path]) -> None:
    apply(paths, _plan(home, "BigStyle"), FakeSettings({"color-scheme": "'default'"}))
    paths.journal.write_text(
        json.dumps(
            {
                "version": 2,
                "roots": [str(paths.data_home)],
                "files": {str(home["owned"]): "b3Vycw=="},
                "settings": {"color-scheme": "'prefer-dark'"},
            }
        )
    )
    home["owned"].write_bytes(b"half")

    with pytest.raises(RuntimeError, match="graphical session"):
        transaction.recover(paths, FakeSettings(available=False))

    assert paths.journal.exists()
    assert home["owned"].read_bytes() == b"half"


def test_crash_in_the_first_apply_leaves_none_applied(
    paths: UserPaths, home: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    before = _snapshot(home)
    settings = FakeSettings({"color-scheme": "'default'"})
    write = transaction._write
    written: list[Path] = []

    def crash_on_the_second(path: Path, content: bytes | None) -> None:
        written.append(path)
        if len(written) == 2:
            os._exit(9)
        write(path, content)

    child = os.fork()
    if child == 0:
        monkeypatch.setattr(transaction, "_write", crash_on_the_second)
        apply(paths, _plan(home, "BigStyle"), settings)
        os._exit(0)
    assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 9
    assert status(paths) is ApplyState.RECOVERY_NEEDED

    assert transaction.recover(paths, settings)

    assert status(paths) is ApplyState.NOT_APPLIED
    assert _snapshot(home) == before


def test_crash_before_the_first_journal_leaves_none_applied(
    paths: UserPaths, home: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The baseline is written under the journal, so it never stands alone for an apply."""
    save = transaction._save_record

    def crash_at_the_journal(path: Path, record: dict[str, object]) -> None:
        if path == paths.journal:
            os._exit(9)
        save(path, record)

    child = os.fork()
    if child == 0:
        monkeypatch.setattr(transaction, "_save_record", crash_at_the_journal)
        apply(paths, _plan(home, "BigStyle"), FakeSettings())
        os._exit(0)
    assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 9

    assert status(paths) is ApplyState.NOT_APPLIED


def test_failed_reapply_keeps_the_baseline_it_found(
    paths: UserPaths, home: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = FakeSettings()
    apply(paths, _plan(home, "BigStyle"), settings)
    baseline = paths.baseline.read_bytes()
    write = transaction._write

    def refuse_the_new_file(path: Path, content: bytes | None) -> None:
        if path == home["owned"].with_name("new"):
            raise PermissionError(13, "Permission denied", str(path))
        write(path, content)

    monkeypatch.setattr(transaction, "_write", refuse_the_new_file)
    plan = _plan(home, "BigStyle")
    with pytest.raises(PermissionError):
        apply(
            paths,
            replace(plan, files={**plan.files, home["owned"].with_name("new"): b"x"}),
            settings,
        )

    assert paths.baseline.read_bytes() == baseline


def test_crash_after_restore_leaves_none_applied(
    paths: UserPaths, home: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Restore removes the baseline under its journal: once the journal goes, so has it."""
    settings = FakeSettings()
    apply(paths, _plan(home, "BigStyle"), settings)
    remove = transaction.atomic_remove

    def crash_once_the_journal_goes(path: Path, *, durable: bool = False) -> None:
        remove(path, durable=durable)
        if path == paths.journal:
            os._exit(9)

    child = os.fork()
    if child == 0:
        monkeypatch.setattr(transaction, "atomic_remove", crash_once_the_journal_goes)
        restore(paths, lambda _roots: {home["shared"]: _take_out("<!-- ours -->\n")}.get, settings)
        os._exit(0)
    assert os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]) == 9

    assert status(paths) is ApplyState.NOT_APPLIED


def test_unjournaled_first_apply_leaves_none_applied(
    paths: UserPaths, home: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A first apply that fails before its journal takes its baseline with it."""
    before = _snapshot(home)
    save = transaction._save_record

    def refuse_the_journal(path: Path, record: dict[str, object]) -> None:
        if path == paths.journal:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(path))
        save(path, record)

    monkeypatch.setattr(transaction, "_save_record", refuse_the_journal)

    with pytest.raises(OSError) as refused:
        apply(paths, _plan(home, "BigStyle"), FakeSettings({"color-scheme": "'default'"}))

    assert refused.value.errno == errno.ENOSPC
    assert status(paths) is ApplyState.NOT_APPLIED
    assert _snapshot(home) == before


@pytest.mark.parametrize("name", ["{config}/p1/../p1/user.js", "/etc/passwd"])
def test_apply_refuses_an_unnameable_file(
    paths: UserPaths, home: dict[str, Path], name: str
) -> None:
    """Restore knows a file by its place under a root, so apply never records one it could
    not take back."""
    before = _snapshot(home)
    outside = Path(name.format(config=paths.config_home))

    with pytest.raises(ValueError, match="none of the record's roots"):
        apply(paths, Plan(files={home["owned"]: b"ours", outside: b"x"}), FakeSettings())

    assert _snapshot(home) == before
    assert status(paths) is ApplyState.NOT_APPLIED


def test_unreadable_journal_file_is_written_back(paths: UserPaths, home: dict[str, Path]) -> None:
    """A file recovery cannot read is written back, and the rest of the journal with it."""
    apply(paths, _plan(home, "BigStyle"), FakeSettings())
    paths.journal.write_text(
        json.dumps(
            {
                "version": 2,
                "roots": [str(paths.data_home), str(paths.config_home)],
                "files": {
                    str(home["owned"]): "b3Vycw==",
                    str(home["shared"]): "PGZvbnRjb25maWcvPgo=",
                },
            }
        )
    )
    home["owned"].unlink()
    os.mkfifo(home["owned"])
    home["shared"].write_text("half")

    assert transaction.recover(paths, FakeSettings())

    assert home["owned"].read_bytes() == b"ours"
    assert home["shared"].read_text() == "<fontconfig/>\n"


def test_unwritable_file_never_blocks_the_undo(
    paths: UserPaths, home: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file apply could not write still holds its old bytes: recovery leaves it be."""
    before = _snapshot(home)
    write = transaction._write

    def read_only_kdeglobals(path: Path, content: bytes | None) -> None:
        if path == home["kdeglobals"]:
            raise PermissionError(13, "Permission denied", str(path))
        write(path, content)

    monkeypatch.setattr(transaction, "_write", read_only_kdeglobals)
    with pytest.raises(PermissionError):
        apply(paths, _plan(home, "BigStyle"), FakeSettings())

    assert status(paths) is ApplyState.NOT_APPLIED
    assert _snapshot(home) == before


def test_link_to_nothing_is_refused_before_writing(paths: UserPaths, home: dict[str, Path]) -> None:
    """Restore could not tell a file written through a dangling link from the person's."""
    before = _snapshot(home)
    home["kdeglobals"].unlink()
    home["kdeglobals"].symlink_to(paths.config_home / "dotfiles" / "kdeglobals")

    with pytest.raises(ValueError, match="symbolic link to nothing"):
        apply(paths, _plan(home, "BigStyle"), FakeSettings())

    assert home["kdeglobals"].is_symlink()
    assert {name: value for name, value in _snapshot(home).items() if name != "kdeglobals"} == {
        name: value for name, value in before.items() if name != "kdeglobals"
    }
    assert status(paths) is ApplyState.NOT_APPLIED


def test_restore_through_link_to_nothing_keeps_the_record(
    paths: UserPaths, home: dict[str, Path]
) -> None:
    """A dotfile tree on a volume not mounted: restore writes nothing at its mount point."""
    dotfiles = paths.config_home.parent / "dotfiles"
    dotfiles.mkdir()
    home["kdeglobals"].rename(dotfiles / "kdeglobals")
    home["kdeglobals"].symlink_to(dotfiles / "kdeglobals")
    apply(paths, _plan(home, "BigStyle"), FakeSettings())
    (dotfiles / "kdeglobals").unlink()

    with pytest.raises(ValueError, match="symbolic link to nothing"):
        restore(
            paths, lambda _roots: {home["shared"]: _take_out("<!-- ours -->\n")}.get, FakeSettings()
        )

    assert list(dotfiles.iterdir()) == []
    assert status(paths) is ApplyState.APPLIED


def test_refused_edit_names_its_file(paths: UserPaths, home: dict[str, Path]) -> None:
    def refuse(_text: str) -> str:
        raise ValueError("not a fontconfig file")

    with pytest.raises(ValueError, match=f"^{home['shared']}: not a fontconfig file"):
        apply(paths, Plan(edits={home["shared"]: Edit(refuse)}), FakeSettings())
