"""Crash-safe profile and transaction storage."""

import errno
import json
import os
import stat
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from bigstyle.model import SCHEMA_VERSION, AppearanceProfile

MAX_PROFILE_BYTES = 1024 * 1024
# A configuration file BigStyle reads or edits, its own and those it shares.
# Anything larger is not something this program should be rewriting, and
# refusing is better than truncating.
MAX_CONFIG_BYTES = 8 * 1024 * 1024


class UnsupportedFormat(ValueError):
    """A file of BigStyle's own whose layout this version does not read."""

    def __init__(self, path: Path) -> None:
        super().__init__(f"{path} has an unsupported format")
        self.path = path


def require_schema(path: Path, document: Mapping[str, Any], version: int) -> None:
    """Refuse a document another version of BigStyle wrote; one naming no version
    is left to its own validation."""
    found = document.get("schema_version", version)
    # JSON's `true` decodes to a bool, which equals 1.
    if type(found) is not int or found != version:
        raise UnsupportedFormat(path)


def read_regular_file(path: Path, max_bytes: int = MAX_PROFILE_BYTES) -> bytes | None:
    """Read a bounded regular file, through symbolic links, None when there is none.

    ValueError for anything else: a FIFO or a device, which is never waited
    on, or a file past `max_bytes`.
    """
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK | os.O_NOCTTY)
    except FileNotFoundError:
        return None
    try:
        file_stat = os.fstat(descriptor)
        if not stat.S_ISREG(file_stat.st_mode):
            raise ValueError(f"expected a regular file: {path}")
        if file_stat.st_size > max_bytes:
            raise ValueError(f"file is larger than {max_bytes} bytes: {path}")
        with os.fdopen(descriptor, "rb", closefd=True) as stream:
            descriptor = -1
            content = stream.read(max_bytes + 1)
        if len(content) > max_bytes:
            raise ValueError(f"file is larger than {max_bytes} bytes: {path}")
        return content
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def read_text(path: Path) -> str:
    """Return a configuration file's text, "" when there is no file.

    ValueError for one larger than `MAX_CONFIG_BYTES` or not UTF-8: a file
    BigStyle edits must come back whole.
    """
    content = read_regular_file(path, MAX_CONFIG_BYTES) or b""
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"{path} is not UTF-8 text") from error


def atomic_write(
    path: Path, content: bytes, *, mode: int | None = None, durable: bool = False
) -> None:
    """Replace a regular file atomically, keeping its mode unless one is given.

    A symbolic link keeps pointing where it did and the file it names is
    replaced, so a configuration file kept in a dotfile manager's tree stays
    there. A link to nothing is refused: what it named may be a volume not
    mounted, where a write would land unseen. A loop is an OSError.

    A new file gets the mode the umask allows, as one created with open(2).

    `durable` syncs the file and its directory: only for records whose write
    order recovery depends on. Everything else is settings, BigStyle's and those
    it edits in shared files: a power cut may bring back the text a write replaced.
    What a restore or a rollback writes is the exception: it then removes the only
    record that could write it again.
    """
    target = Path(os.path.realpath(path, strict=os.path.ALLOW_MISSING))
    if path.is_symlink() and not target.exists():
        raise ValueError(f"refusing a symbolic link to nothing: {path}")
    if mode is None:
        try:
            mode = stat.S_IMODE(target.stat().st_mode)
        except FileNotFoundError:
            # What open(2) would create: mkstemp's file is 0600 whatever the umask.
            mode = 0o666 & ~_umask()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
        temporary = Path(temporary_name)
        with os.fdopen(descriptor, "wb", closefd=True) as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(content)
            if durable:
                stream.flush()
                os.fsync(stream.fileno())
        os.replace(temporary, target)
        if durable:
            sync_directory(target.parent)
    except BaseException as error:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        if isinstance(error, OSError) and error.errno is not None:
            # The temporary file's random name means nothing to the person.
            raise OSError(error.errno, error.strerror, str(path)) from error
        raise


def _umask() -> int:
    """Return the process umask.

    `os.umask` can only read it by setting it, which races the GLib threads
    creating files meanwhile; Linux reports it in /proc instead.
    """
    # Bytes: the process name on the first line need not be text.
    with open("/proc/self/status", "rb") as status:
        for line in status:
            if line.startswith(b"Umask:"):
                return int(line.split()[1], 8)
    raise OSError("/proc/self/status does not report the umask")


def sync_directory(directory: Path) -> None:
    """Make the files created, replaced and removed in `directory` so far survive a power cut."""
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def atomic_remove(path: Path, *, durable: bool = False) -> None:
    """Remove a file, or a symbolic link itself and never the file it names; `durable`
    syncs its directory."""
    try:
        path.unlink()
    except FileNotFoundError:
        return
    if durable:
        sync_directory(path.parent)


def save_profile(path: Path, profile: AppearanceProfile) -> None:
    """Save a validated profile atomically."""
    atomic_write(path, encode_profile(profile))


def encode_json_document(document: dict[str, Any]) -> bytes:
    """Encode one of BigStyle's JSON documents: sorted keys, so one value gives one file.

    ValueError for one `load_json_object` would refuse to read back.
    """
    encoded = json.dumps(document, indent=2, sort_keys=True).encode() + b"\n"
    if len(encoded) > MAX_PROFILE_BYTES:
        raise ValueError(f"the document would pass {MAX_PROFILE_BYTES} bytes")
    return encoded


def encode_profile(profile: AppearanceProfile) -> bytes:
    """Encode a validated profile deterministically."""
    return encode_json_document(profile.to_dict())


def load_json_object(path: Path, max_bytes: int = MAX_PROFILE_BYTES) -> dict[str, Any] | None:
    """Return the JSON object in a bounded regular file, or None when there is no file.

    ValueError names the file when its text is not JSON, nests deeper than
    the parser goes, or holds something other than an object.
    """
    encoded = read_regular_file(path, max_bytes)
    return None if encoded is None else _json_object(path, encoded)


def _json_object(path: Path, encoded: bytes) -> dict[str, Any]:
    try:
        decoded = json.loads(encoded)
    except (ValueError, RecursionError) as error:
        raise ValueError(f"{path} is not valid JSON: {error}") from error
    if not isinstance(decoded, dict):
        raise ValueError(f"{path}: the root must be an object")  # noqa: TRY004  # malformed file
    return decoded


def load_profile(path: Path) -> AppearanceProfile:
    """Load and validate a bounded profile."""
    encoded = read_regular_file(path)
    if encoded is None:
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(path))
    return parse_profile(path, encoded)


def parse_profile(path: Path, encoded: bytes) -> AppearanceProfile:
    """Validate the text of a profile; `path` names it in the ValueError it may raise."""
    if len(encoded) > MAX_PROFILE_BYTES:
        raise ValueError(f"file is larger than {MAX_PROFILE_BYTES} bytes: {path}")
    decoded = _json_object(path, encoded)
    require_schema(path, decoded, SCHEMA_VERSION)
    return AppearanceProfile.from_dict(decoded)
