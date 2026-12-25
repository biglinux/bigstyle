"""The person's own themes, saved in one versioned document."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bigstyle.model import MAX_PROFILE_NAME, AppearanceProfile
from bigstyle.storage import (
    atomic_write,
    encode_json_document,
    load_json_object,
    require_schema,
)
from bigstyle.transaction import UserPaths, writer_lock

PROFILE_LIBRARY_SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class ProfileLibrary:
    """The person's own themes, no two with one name."""

    profiles: tuple[AppearanceProfile, ...] = ()

    def __post_init__(self) -> None:
        normalized = tuple(self.profiles)
        observed: set[str] = set()
        for profile in normalized:
            key = profile.name.casefold()
            if key in observed:
                raise ValueError(f"duplicate profile name: {profile.name}")
            observed.add(key)
        object.__setattr__(self, "profiles", normalized)

    def add(self, profile: AppearanceProfile) -> ProfileLibrary:
        """Return a library containing a newly named profile."""
        return ProfileLibrary((*self.profiles, profile))

    def replace(self, original_name: str, profile: AppearanceProfile) -> ProfileLibrary:
        """Replace exactly one existing profile without changing its position."""
        key = original_name.casefold()
        matches = tuple(
            index for index, item in enumerate(self.profiles) if item.name.casefold() == key
        )
        if len(matches) != 1:
            raise ValueError(f"profile does not exist: {original_name}")
        updated = list(self.profiles)
        updated[matches[0]] = profile
        return ProfileLibrary(tuple(updated))

    def to_dict(self) -> dict[str, object]:
        """Return a deterministic JSON-compatible representation."""
        return {
            "schema_version": PROFILE_LIBRARY_SCHEMA_VERSION,
            "profiles": [profile.to_dict() for profile in self.profiles],
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> ProfileLibrary:
        """Validate a decoded library document."""
        try:
            schema_version = value["schema_version"]
            if schema_version != PROFILE_LIBRARY_SCHEMA_VERSION:
                raise ValueError(f"unsupported profile library schema: {schema_version!r}")
            raw_profiles = value["profiles"]
            if not isinstance(raw_profiles, list):
                raise TypeError("profiles must be an array")
            profiles = tuple(
                AppearanceProfile.from_dict(item)
                for item in raw_profiles
                if isinstance(item, Mapping)
            )
            if len(profiles) != len(raw_profiles):
                raise TypeError("every profile must be an object")
            return cls(profiles)
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"invalid profile library: {error}") from error


def save_profile_library(
    paths: UserPaths,
    change: Callable[[ProfileLibrary], ProfileLibrary],
    then: Callable[[ProfileLibrary, ProfileLibrary], None] | None = None,
) -> ProfileLibrary:
    """Write the library `change` makes of the one on disk, under the writer lock; return it.

    Reading it again under the lock keeps a theme another writer added since
    the caller read it (`bigstyle import-palette` while the window is open).
    A library that cannot be read is themes somebody made, not an empty one:
    `change` starts from an empty library, and the file is kept beside the new
    one under the first free `unreadable_library_path` name. `then` gets the
    library before and after, once it is written and still under the lock.
    """
    path = paths.profile_library
    with writer_lock(paths.lock):
        try:
            current, readable = load_profile_library(path), True
        except OSError, ValueError:
            current, readable = ProfileLibrary(), False
        updated = change(current)
        if updated is current:
            return current
        encoded = encode_json_document(updated.to_dict())
        if not readable:
            kept = unreadable_library_path(path)
            number = 1
            while kept.exists():
                number += 1
                kept = path.with_name(f"{path.name}.unreadable-{number}")
            path.rename(kept)
        atomic_write(path, encoded)
        if then is not None:
            then(current, updated)
        return updated


def unique_profile_name(name: str, existing_names: tuple[str, ...]) -> str:
    """Return `name`, numbered when another theme already uses it.

    `existing_names` holds every name in use, the built-in themes' too, so a
    new theme never shadows another. The name is cut to fit the longest a
    theme can carry, number included."""
    base = name.strip()[:MAX_PROFILE_NAME].rstrip()
    observed = {existing.casefold() for existing in existing_names}
    candidate, suffix = base, 1
    while candidate.casefold() in observed:
        suffix += 1
        number = f" ({suffix})"
        candidate = f"{base[: MAX_PROFILE_NAME - len(number)].rstrip()}{number}"
    return candidate


def unreadable_library_path(path: Path) -> Path:
    return path.with_name(f"{path.name}.unreadable")


def load_profile_library(path: Path) -> ProfileLibrary:
    """Load a bounded library, treating an absent file as an empty library."""
    decoded = load_json_object(path)
    if decoded is None:
        return ProfileLibrary()
    require_schema(path, decoded, PROFILE_LIBRARY_SCHEMA_VERSION)
    return ProfileLibrary.from_dict(decoded)
