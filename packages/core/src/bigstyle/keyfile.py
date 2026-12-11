"""Read and edit KConfig and GKeyFile files one key at a time, and the lines of any file.

`kdeglobals`, `big-qt-themerc`, the GTK `settings.ini` files and Flatpak overrides
are shared with other programs, so an edit replaces only the keys it names and
carries every other line through unchanged: comments, unknown keys, localized
variants and groups this program never reads. A line ends at "\\n" alone: a form
feed, U+2028 or "\\r" before it stays part of the line.
"""

import re
from collections.abc import Mapping

# group -> key -> new value, or None to delete the key. A key may carry its
# KConfig flags (`Theme[$e]`), and is written with them.
Changes = Mapping[str, Mapping[str, str | None]]
# A line with the "\n" that ends it, the last one without where the file
# lacks it.
_LINE = re.compile(r"[^\n]*\n|[^\n]+")
# A KConfig flag set after a key's name: `[$e]`, `[$i]`, `[$ie]`.
_FLAGS = re.compile(r"\[\$([^\]]*)\]")
# The lock that ends a group header: `[General][$i]` locks General. KConfig
# takes no other flag there, and `[$Version]` is a group.
_HEADER_LOCK = re.compile(r"\[\$i\]$")
# group -> key -> (name as written, value, locked).
_Entries = dict[str, dict[str, tuple[str, str, bool]]]


def text_lines(text: str) -> list[str]:
    """Return the lines of a file the person owns, each with the "\\n" that ends it.

    KConfig, TOML, CSS and Firefox's `user.js` end a line at "\\n" alone. A
    form feed, U+2028 or a "\\r" before the "\\n" stays in its line, where
    `str.splitlines` would end the line there or drop the "\\r". Joined, the
    lines are the text again.
    """
    return _LINE.findall(text)


def _group_header(line: str) -> tuple[str, bool] | None:
    """Return the group a header line opens and whether KConfig's `[$i]` locks it.

    `[General][$i]` opens General, locked. `[$i]` alone locks the whole file
    and opens no named group (""). None for a line that is no header.
    """
    stripped = line.strip()
    if not (stripped.startswith("[") and stripped.endswith("]")):
        return None
    lock = _HEADER_LOCK.search(stripped)
    if lock is None:
        return stripped[1:-1], False
    return stripped[1 : max(lock.start() - 1, 1)], True


def _key_name(line: str) -> str | None:
    """Return the key a line assigns, or None for a comment, a blank or a localized value.

    `key[$e]=` carries KConfig flags and is the same key; `key[de]=` is a
    translation and is left alone.
    """
    stripped = line.strip()
    if not stripped or stripped.startswith(("#", ";", "[")) or "=" not in stripped:
        return None
    name = stripped.split("=", 1)[0].strip()
    if "[" in name:
        base, _, suffix = name.partition("[")
        if not suffix.startswith("$"):
            return None
        name = base.strip()
    return name


def key_of(name: str) -> str:
    """Return the key a name as written assigns: `Theme[$e]` assigns `Theme`."""
    return name.partition("[")[0].strip()


def locked(name: str) -> bool:
    """Report whether a key's name as written carries KConfig's immutable flag, `[$i]`."""
    return any("i" in flags for flags in _FLAGS.findall(name))


def validate_value(value: str) -> str:
    """Refuse a value that would move other keys.

    Values are kept as written, escapes included, so one read back is written
    back unchanged.
    """
    if any(ord(character) < 32 for character in value):
        raise ValueError(f"unsupported character in configuration value: {value!r}")
    if value != value.strip():
        raise ValueError(f"configuration value has surrounding spaces: {value!r}")
    return value


def _parse(text: str) -> tuple[_Entries, set[str], bool]:
    """Return every group's plain keys, the groups `[$i]` locks and whether it locks the file.

    A later duplicate wins, except over a locked entry: KConfig keeps the first
    value a lock reaches, whether the key, its group or the file carries the flag.
    """
    groups: _Entries = {"": {}}
    locked_groups: set[str] = set()
    file_locked = False
    current, block_locked = "", False
    for line in text_lines(text):
        header = _group_header(line)
        if header is not None:
            current, block_locked = header
            if block_locked and not current:
                file_locked = True
            elif block_locked:
                locked_groups.add(current)
            groups.setdefault(current, {})
            continue
        key = _key_name(line)
        if key is None:
            continue
        held = groups[current].get(key)
        if held is not None and held[2]:
            continue
        name, value = (part.strip() for part in line.split("=", 1))
        groups[current][key] = (name, value, file_locked or block_locked or locked(name))
    return groups, locked_groups, file_locked


def read_entries(text: str) -> dict[str, dict[str, tuple[str, str]]]:
    """Return every group's plain keys as (name as written, value), as KConfig reads them.

    The name keeps its KConfig flags (`Theme[$e]`), which change what the value means.
    """
    return {
        group: {key: (name, value) for key, (name, value, _locked) in entries.items()}
        for group, entries in _parse(text)[0].items()
    }


def locked_changes(text: str, changes: Changes) -> list[tuple[str, str]]:
    """Return the (group, name) of each change a KConfig lock in `text` refuses.

    A change is refused when the key, its group or the file is locked and the
    value it holds differs from the one wanted.
    """
    entries, locked_groups, file_locked = _parse(text)
    refused: list[tuple[str, str]] = []
    for group, values in changes.items():
        held = entries.get(group, {})
        for name, value in values.items():
            written_name, written_value, is_locked = held.get(key_of(name), (name, None, False))
            if (file_locked or group in locked_groups or is_locked) and written_value != value:
                refused.append((group, written_name))
    return refused


def read_groups(text: str) -> dict[str, dict[str, str]]:
    """Return every group's plain keys as written; later duplicates win, as in KConfig."""
    return {
        group: {key: value for key, (_name, value) in entries.items()}
        for group, entries in read_entries(text).items()
    }


def read_value(text: str, group: str, key: str) -> str | None:
    return read_groups(text).get(group, {}).get(key)


def _blocks(lines: list[str]) -> list[tuple[str, int, int]]:
    """Return (group, first line, end line) for every group block, in file order."""
    blocks: list[tuple[str, int, int]] = []
    current, start = "", 0
    for index, line in enumerate(lines):
        header = _group_header(line)
        if header is not None:
            blocks.append((current, start, index))
            current, start = header[0], index
    blocks.append((current, start, len(lines)))
    return blocks


def _edit_block(
    block: list[str],
    group: str,
    wanted: dict[str, tuple[str, str | None]],
    last: bool,
    done: set[str],
) -> list[str]:
    """Return one block of `group` with `wanted` applied; `done` gathers the keys written.

    Only the group's last block takes a value; every block loses the key.
    """
    edited: list[str] = []
    for line in block:
        key = _key_name(line)
        if key is None or key not in wanted:
            edited.append(line)
            continue
        name, value = wanted[key]
        if locked(line.split("=", 1)[0]):
            # Already holds the wanted value: `locked_changes` refused any other.
            edited.append(line)
            done.add(key)
        elif last and value is not None and key not in done:
            edited.append(f"{name}={value}")
            done.add(key)
    if last:
        additions = [
            f"{name}={value}"
            for key, (name, value) in wanted.items()
            if value is not None and key not in done
        ]
        body_end = len(edited)
        while body_end > (1 if group else 0) and not edited[body_end - 1].strip():
            body_end -= 1
        edited[body_end:body_end] = additions
    if group and not any(_key_name(line) or line.strip() for line in edited[1:]):
        # Our deletions emptied the group: drop its header too.
        edited = [line for line in edited[1:] if line.strip()]
    return edited


def edit(text: str, changes: Changes) -> str:
    """Return `text` with `changes` applied and every other line untouched.

    A key is written in the last block of its group, where KConfig and GKeyFile
    read it, and leaves every other block. ValueError for a change a KConfig
    lock refuses (`locked_changes`); a locked group or file is left as it is.
    """
    for values in changes.values():
        for value in values.values():
            if value is not None:
                validate_value(value)
    refused = locked_changes(text, changes)
    if refused:
        group, name = refused[0]
        raise ValueError(f"[{group}] {name} is locked")
    _entries, locked_groups, file_locked = _parse(text)
    if file_locked:
        return text
    lines = text.split("\n")
    blocks = _blocks(lines)
    last_block = {group: index for index, (group, _first, _end) in enumerate(blocks)}

    output: list[str] = []
    # group -> key -> (name to write, value).
    pending = {
        group: {key_of(name): (name, value) for name, value in values.items()}
        for group, values in changes.items()
        if group not in locked_groups
    }
    # group -> the keys already written or kept locked.
    written: dict[str, set[str]] = {}
    for index, (group, first, end) in enumerate(blocks):
        block = lines[first:end]
        wanted = pending.get(group)
        if wanted is None:
            output.extend(block)
            continue
        last = last_block[group] == index
        output.extend(_edit_block(block, group, wanted, last, written.setdefault(group, set())))

    while output and not output[-1].strip():
        output.pop()
    for group, entries in pending.items():
        additions = [f"{name}={value}" for name, value in entries.values() if value is not None]
        if group in last_block or not additions:
            continue
        while output and not output[-1].strip():
            output.pop()
        if output:
            output.append("")
        output.append(f"[{group}]")
        output.extend(additions)
    return "\n".join(output) + "\n" if output else ""
