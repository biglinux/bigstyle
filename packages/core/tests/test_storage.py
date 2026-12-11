import errno
import json
import os
from collections.abc import Callable
from pathlib import Path

import pytest
from bigstyle import storage
from bigstyle.depth import load_depth_preferences
from bigstyle.model import AppearanceProfile, ThemeVariant
from bigstyle.profile_library import load_profile_library
from bigstyle.storage import (
    UnsupportedFormat,
    atomic_remove,
    atomic_write,
    load_json_object,
    load_profile,
    read_regular_file,
    read_text,
    save_profile,
)


def test_profile_storage_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "profile.json"
    profile = AppearanceProfile.defaults(ThemeVariant.DARK)

    save_profile(path, profile)

    assert load_profile(path) == profile


# open(2) creates a file with the mode it asks for less the umask's bits.
@pytest.mark.parametrize(("umask", "expected"), [(0o022, 0o644), (0o077, 0o600), (0o002, 0o664)])
def test_new_file_follows_the_umask(tmp_path: Path, umask: int, expected: int) -> None:
    path = tmp_path / "theme.json"
    previous = os.umask(umask)
    try:
        atomic_write(path, b"{}")
    finally:
        os.umask(previous)

    assert path.stat().st_mode & 0o777 == expected


def test_rewrite_keeps_the_file_mode(tmp_path: Path) -> None:
    path = tmp_path / "fonts.conf"
    path.write_text("old")
    path.chmod(0o600)

    atomic_write(path, b"new")

    assert path.read_bytes() == b"new"
    assert path.stat().st_mode & 0o777 == 0o600


def test_profile_storage_rejects_bad_input(tmp_path: Path) -> None:
    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{")
    with pytest.raises(ValueError, match="not valid JSON"):
        load_profile(corrupt)

    oversized = tmp_path / "oversized.json"
    oversized.write_bytes(b"x" * (1024 * 1024 + 1))
    with pytest.raises(ValueError, match="larger"):
        load_profile(oversized)


@pytest.mark.parametrize(
    "load", [load_profile, load_depth_preferences, load_profile_library, load_json_object]
)
def test_deep_nesting_is_invalid_json(tmp_path: Path, load: Callable[[Path], object]) -> None:
    path = tmp_path / "deep.json"
    # Deeper than the parser recurses, within the smallest bound (depth.json).
    path.write_text("[" * 65_000)

    with pytest.raises(ValueError, match="not valid JSON"):
        load(path)


def test_read_text_is_utf8_or_refused(tmp_path: Path) -> None:
    text = tmp_path / "kdeglobals"
    text.write_text("[General]\nName=Café\n", encoding="utf-8")
    latin = tmp_path / "latin"
    latin.write_bytes("Name=Café\n".encode("latin-1"))
    link = tmp_path / "link"
    link.symlink_to(text)

    assert read_text(text) == "[General]\nName=Café\n"
    assert read_text(link) == "[General]\nName=Café\n"
    assert read_text(tmp_path / "missing") == ""
    with pytest.raises(ValueError):
        read_text(latin)


def test_write_through_link_keeps_the_link(tmp_path: Path) -> None:
    dotfiles = tmp_path / "dotfiles"
    dotfiles.mkdir()
    kept = dotfiles / "kdeglobals"
    kept.write_text("mine\n")
    kept.chmod(0o640)
    link = tmp_path / "kdeglobals"
    link.symlink_to(kept)

    atomic_write(link, b"ours\n")

    assert link.readlink() == kept
    assert kept.read_text() == "ours\n"
    assert kept.stat().st_mode & 0o777 == 0o640
    assert sorted(entry.name for entry in dotfiles.iterdir()) == ["kdeglobals"]


def test_dangling_link_creates_no_folders(tmp_path: Path) -> None:
    """A link into a volume that is not mounted leaves the mount point alone."""
    link = tmp_path / "kdeglobals"
    link.symlink_to(tmp_path / "mnt" / "dotfiles" / "kdeglobals")

    with pytest.raises(ValueError, match="symbolic link to nothing"):
        atomic_write(link, b"ours\n")

    assert not (tmp_path / "mnt").exists()


def test_link_loop_is_never_replaced(tmp_path: Path) -> None:
    loop = tmp_path / "kdeglobals"
    loop.symlink_to(loop)

    with pytest.raises(OSError):
        atomic_write(loop, b"ours\n", mode=0o600)

    assert loop.is_symlink()


def test_profile_rejects_non_object_root(tmp_path: Path) -> None:
    path = tmp_path / "profile.json"
    path.write_text(json.dumps([]))

    with pytest.raises(ValueError, match="root must be an object"):
        load_profile(path)


def test_failed_replace_keeps_original(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "kdeglobals"
    path.write_bytes(b"mine\n")

    def failing_replace(source: object, destination: object) -> None:
        raise OSError("read-only file system")

    monkeypatch.setattr(storage.os, "replace", failing_replace)
    with pytest.raises(OSError, match="read-only"):
        atomic_write(path, b"ours\n")

    assert path.read_bytes() == b"mine\n"
    assert [entry.name for entry in tmp_path.iterdir()] == ["kdeglobals"]


def test_refused_write_names_the_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "gtk-4.0" / "gtk.css"
    path.parent.mkdir()

    # A folder's mode refuses no one under root, as in the CI container.
    def refuse(*, prefix: str, dir: Path) -> tuple[int, str]:
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), f"{dir}/{prefix}x1y2")

    monkeypatch.setattr(storage.tempfile, "mkstemp", refuse)
    with pytest.raises(PermissionError) as refused:
        atomic_write(path, b"ours\n")

    assert refused.value.filename == str(path)


def test_fifo_is_refused(tmp_path: Path) -> None:
    fifo = tmp_path / "profile.json"
    os.mkfifo(fifo)

    with pytest.raises(ValueError, match="regular file"):
        read_regular_file(fifo)


def test_remove_takes_the_link_not_its_target(tmp_path: Path) -> None:
    """A file BigStyle created that someone replaced with a link: the link goes, the
    file it names stays."""
    target = tmp_path / "mine.xml"
    target.write_text("theirs")
    link = tmp_path / "bigstyle-mine.xml"
    link.symlink_to(target)

    atomic_remove(link)

    assert not link.is_symlink()
    assert target.read_text() == "theirs"


@pytest.mark.parametrize("name", ["profile", "depth"])
def test_newer_document_names_its_format(tmp_path: Path, name: str) -> None:
    path = tmp_path / f"{name}.json"
    path.write_text('{"schema_version": 99}')
    load = load_profile if name == "profile" else load_depth_preferences

    with pytest.raises(UnsupportedFormat):
        load(path)
