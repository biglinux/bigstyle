from dataclasses import replace
from pathlib import Path

import pytest
from bigstyle.flatpak import (
    FONT_RENDERING_PATHS,
    GTK_THEME_PATHS,
    MANAGED_PATHS,
    QT_COLOR_PATHS,
    FlatpakAccess,
    displaced_overrides,
    flatpak_overrides,
    read_flatpak_access,
    without_overrides,
)
from bigstyle.keyfile import read_groups

# Another program's overrides: its own paths, the person's refusal of one of
# ours, other keys and a D-Bus name a careless parser would lower-case.
FOREIGN = (
    "[Context]\n"
    "filesystems=~/Projetos;!xdg-config/gtk-4.0;xdg-download:rw;\n"
    "sockets=wayland;\n"
    "\n"
    "[Session Bus Policy]\n"
    "org.kde.KGlobalSettings=talk\n"
)
EVERYTHING = FlatpakAccess(gtk_theme=True, qt_colors=True)


def _entries(text: str) -> list[str]:
    for line in text.splitlines():
        if line.startswith("filesystems="):
            return [entry for entry in line.removeprefix("filesystems=").split(";") if entry]
    return []


def _environment(text: str) -> dict[str, str]:
    return read_groups(text).get("Environment", {})


def _read(tmp_path: Path, text: str) -> FlatpakAccess:
    path = tmp_path / "global"
    path.write_text(text)
    return read_flatpak_access(path)


def test_missing_file_grants_nothing(tmp_path: Path) -> None:
    assert read_flatpak_access(tmp_path / "global") == FlatpakAccess()


def test_grant_keeps_foreign_entries(tmp_path: Path) -> None:
    text = flatpak_overrides(FOREIGN, EVERYTHING)

    entries = _entries(text)
    assert entries[:3] == ["~/Projetos", "!xdg-config/gtk-4.0", "xdg-download:rw"]
    assert set(entries[3:]) == {
        f"{managed}:ro" for managed in MANAGED_PATHS - {"xdg-config/gtk-4.0"}
    }
    assert "sockets=wayland;" in text
    assert "org.kde.KGlobalSettings=talk" in text
    assert _read(tmp_path, text) == FlatpakAccess(
        gtk_theme=True, qt_colors=True, refused=frozenset({"xdg-config/gtk-4.0"})
    )


@pytest.mark.parametrize("access", [EVERYTHING, FlatpakAccess()])
def test_refusal_stays_and_is_never_granted(access: FlatpakAccess) -> None:
    text = flatpak_overrides(
        "[Context]\nfilesystems=xdg-config/gtk-4.0:rw;!xdg-config/gtk-4.0;\n", access
    )

    assert "!xdg-config/gtk-4.0" in _entries(text)
    assert not {"xdg-config/gtk-4.0:ro", "xdg-config/gtk-4.0:rw"} & set(_entries(text))
    assert "!xdg-config/gtk-4.0" in _entries(without_overrides(text))


@pytest.mark.parametrize(
    ("entries", "expected"),
    [
        # What is not refused is granted: the promise holds as far as it may.
        ("xdg-config/gtk-3.0:ro;!xdg-config/gtk-4.0", FlatpakAccess(gtk_theme=True)),
        # Every path refused: a grant beside its refusal counts for nothing.
        ("xdg-config/gtk-3.0:ro;!xdg-config/gtk-3.0;!xdg-config/gtk-4.0", FlatpakAccess()),
    ],
)
def test_refusal_is_reported(tmp_path: Path, entries: str, expected: FlatpakAccess) -> None:
    access = _read(tmp_path, f"[Context]\nfilesystems={entries};\n")

    refused = {entry.removeprefix("!") for entry in entries.split(";") if entry.startswith("!")}
    assert access == replace(expected, refused=frozenset(refused))


def test_fully_refused_promise_stays_off() -> None:
    access = FlatpakAccess(refused=frozenset(GTK_THEME_PATHS))

    assert access.switched(True) == replace(access, qt_colors=True)
    assert FlatpakAccess(refused=MANAGED_PATHS).switched(True) == FlatpakAccess(
        refused=MANAGED_PATHS
    )


def test_withdraw_removes_only_managed_paths() -> None:
    granted = flatpak_overrides(FOREIGN, EVERYTHING)

    text = flatpak_overrides(granted, FlatpakAccess(qt_colors=True))

    assert _entries(text) == [
        "~/Projetos",
        "!xdg-config/gtk-4.0",
        "xdg-download:rw",
        *sorted(f"{managed}:ro" for managed in (*QT_COLOR_PATHS, *FONT_RENDERING_PATHS)),
    ]


def test_withdrawing_everything_empties_the_file() -> None:
    assert flatpak_overrides(flatpak_overrides("", EVERYTHING), FlatpakAccess()) == ""


def test_half_a_grant_reads_as_off(tmp_path: Path) -> None:
    text = f"[Context]\nfilesystems={QT_COLOR_PATHS[0]}:ro;\n"
    assert _read(tmp_path, text) == FlatpakAccess()


@pytest.mark.parametrize("mode", ["", ":ro", ":rw", ":create"])
def test_any_grant_mode_counts(tmp_path: Path, mode: str) -> None:
    entries = ";".join(f"{managed}{mode}" for managed in GTK_THEME_PATHS)
    assert _read(tmp_path, f"[Context]\nfilesystems={entries};\n").gtk_theme


def test_malformed_file_is_a_value_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        _read(tmp_path, "filesystems=xdg-config/gtk-4.0:ro;\n")


MINE = (
    "# Written by hand.\n"
    "[Context]\n"
    "filesystems=~/Projetos;xdg-download:rw;\n"
    "; why wayland\n"
    "sockets=wayland;\n"
    "\n"
    "[Session Bus Policy]\n"
    "org.kde.KGlobalSettings=talk\n"
)


@pytest.mark.parametrize(
    "access", [EVERYTHING, FlatpakAccess(gtk_theme=True), FlatpakAccess(qt_colors=True)]
)
def test_grant_then_withdraw_round_trip(tmp_path: Path, access: FlatpakAccess) -> None:
    granted = flatpak_overrides(MINE, access)

    assert "# Written by hand.\n" in granted
    assert "; why wayland\n" in granted
    assert _read(tmp_path, granted) == access
    assert flatpak_overrides(granted, FlatpakAccess()) == MINE
    assert flatpak_overrides(granted, access) == granted


def test_duplicate_key_later_wins(tmp_path: Path) -> None:
    text = "[Context]\nfilesystems=xdg-download;\nfilesystems=~/Projetos;\n"

    assert flatpak_overrides(text, FlatpakAccess()) == "[Context]\nfilesystems=~/Projetos;\n"
    assert _read(tmp_path, text) == FlatpakAccess()


# The KDE runtime's platform theme and plasma-integration's portal switch.
QT_VALUES = {"QT_QPA_PLATFORMTHEME": "kde", "PLASMA_INTEGRATION_USE_PORTAL": "1"}


def test_qt_colors_set_environment() -> None:
    assert _environment(flatpak_overrides(FOREIGN, EVERYTHING)) == QT_VALUES
    assert _environment(flatpak_overrides(FOREIGN, FlatpakAccess(gtk_theme=True))) == {}


def test_qt_colors_share_the_style_settings() -> None:
    # The Big style reads its relief, layout and opacity from big-qt-themerc.
    granted = _entries(flatpak_overrides(FOREIGN, FlatpakAccess(qt_colors=True)))
    assert "xdg-config/big-qt-themerc:ro" in granted


# A value of the person's that differs from BigStyle's, one equal to it before
# another of theirs, and both equal to it.
@pytest.mark.parametrize(
    ("environment", "granted"),
    [
        (
            "QT_QPA_PLATFORMTHEME=gtk3\n",
            {"QT_QPA_PLATFORMTHEME": "gtk3", "PLASMA_INTEGRATION_USE_PORTAL": "1"},
        ),
        (
            "PLASMA_INTEGRATION_USE_PORTAL=1\nGTK_THEME=Adwaita\n",
            {**QT_VALUES, "GTK_THEME": "Adwaita"},
        ),
        ("QT_QPA_PLATFORMTHEME=kde\nPLASMA_INTEGRATION_USE_PORTAL=1\n", QT_VALUES),
    ],
)
def test_person_environment_kept_and_restored(environment: str, granted: dict[str, str]) -> None:
    original = f"{MINE}\n[Environment]\n{environment}"
    displaced = displaced_overrides(original)

    text = flatpak_overrides(original, EVERYTHING)
    withdrawn = flatpak_overrides(text, FlatpakAccess())

    assert _environment(text) == granted
    assert without_overrides(text, displaced) == original
    assert read_groups(without_overrides(withdrawn, displaced)) == read_groups(original)


def test_old_grants_snapshot_restores() -> None:
    original = "[Context]\nfilesystems=~/Projetos;xdg-config/gtk-3.0:rw;\n"
    # What restore data held before the environment was written: the entries alone.
    snapshot = "~/Projetos;xdg-config/gtk-3.0:rw"

    text = flatpak_overrides(original, EVERYTHING)

    assert _environment(text) == QT_VALUES
    assert without_overrides(text, snapshot) == original


def test_malformed_restore_data_refused() -> None:
    with pytest.raises(ValueError):
        without_overrides(flatpak_overrides("", EVERYTHING), "\nQT_QPA_PLATFORMTHEME")
