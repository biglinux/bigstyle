import fcntl
import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from bigstyle.compositor import without_decorations
from bigstyle.depth import DepthPreferences
from bigstyle.desktop import (
    GTK3_MODULE,
    _ending_signals_held,
    capture_icon_set,
    capture_typography,
    notify_desktop,
    pango_font,
    scheme_path,
    style_plan,
    sync_frame,
)
from bigstyle.gtk import remove_import
from bigstyle.keyfile import read_groups
from bigstyle.model import AppearanceProfile, SurfaceOpacity, ThemeVariant
from bigstyle.operations import apply_style, restore_style
from bigstyle.storage import read_text
from bigstyle.transaction import UserPaths
from bigstyle.typography import (
    FontFace,
    FontRendering,
    FontRole,
    FontSpec,
    HintStyle,
    SubpixelOrder,
    Typography,
)

DARK = AppearanceProfile.defaults(ThemeVariant.DARK)
# The variables each session sets: bigshell-session, Plasma's and GNOME's.
SESSIONS = {
    "big-on-kwin": {
        "XDG_CURRENT_DESKTOP": "big:KDE",
        "XDG_SESSION_DESKTOP": "bigshell",
        "DESKTOP_SESSION": "bigshell",
        "KDE_FULL_SESSION": "true",
    },
    "big-on-big-compositor": {
        "XDG_CURRENT_DESKTOP": "big-compositor:big",
        "XDG_SESSION_DESKTOP": "bigshell",
        "DESKTOP_SESSION": "bigshell",
    },
    "plasma": {
        "XDG_CURRENT_DESKTOP": "KDE",
        "XDG_SESSION_DESKTOP": "KDE",
        "DESKTOP_SESSION": "plasma",
        "KDE_FULL_SESSION": "true",
    },
    "gnome": {
        "XDG_CURRENT_DESKTOP": "GNOME",
        "XDG_SESSION_DESKTOP": "gnome",
        "DESKTOP_SESSION": "gnome",
    },
}
KDEGLOBALS = """\
[General]
font=Noto Sans Nerd Font,10,-1,5,500,0,0,0,0,0,0,0,0,0,0,1,Medium
fixed=Noto Sans Mono,11,-1,5,400,0,0,0,0,0,0,0,0,0,0,1
XftHintStyle=hintfull
XftSubPixel=rgb
forceFontDPI=120

[Icons]
Theme=bigicons-papient-dark
"""


@pytest.fixture
def paths(tmp_path: Path) -> UserPaths:
    paths = UserPaths(tmp_path / "config", tmp_path / "data", tmp_path / "state")
    paths.config_home.mkdir(parents=True)
    (paths.config_home / "kdeglobals").write_text(KDEGLOBALS)
    gtk3 = paths.config_home / "gtk-3.0"
    gtk3.mkdir()
    (gtk3 / "settings.ini").write_text("[Settings]\ngtk-modules=appmenu-gtk-module\n")
    return paths


@pytest.fixture
def decoration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Install big-qt-theme's decoration plugin where BigStyle looks for it."""
    plugin = tmp_path / "plugins" / "org.biglinux.big-decoration.so"
    plugin.parent.mkdir()
    plugin.write_bytes(b"")
    monkeypatch.setattr("bigstyle.qt_theme.DECORATION_PLUGIN", plugin)
    return plugin


@pytest.mark.parametrize(
    ("session", "picked"),
    [("big-on-kwin", True), ("big-on-big-compositor", False), ("plasma", False), ("gnome", False)],
)
def test_decoration_only_in_big_on_kwin(
    paths: UserPaths, decoration: Path, session: str, picked: bool
) -> None:
    plan = style_plan(paths, DARK, DepthPreferences(), environment=SESSIONS[session])

    kwinrc = plan.keys.get(paths.config_home / "kwinrc")
    if picked:
        assert kwinrc == {
            "org.kde.kdecoration2": {"library": "org.biglinux.big-decoration", "theme": "Big"}
        }
    else:
        assert kwinrc is None


def test_missing_decoration_goes_unnamed(paths: UserPaths, decoration: Path) -> None:
    decoration.unlink()

    plan = style_plan(paths, DARK, DepthPreferences(), environment=SESSIONS["big-on-kwin"])

    assert paths.config_home / "kwinrc" not in plan.keys


def test_scheme_reaches_kdeglobals_with_its_hash(paths: UserPaths) -> None:
    plan = style_plan(paths, DARK, DepthPreferences())
    scheme = plan.files[scheme_path(paths)]
    assert scheme is not None
    kde = plan.keys[paths.config_home / "kdeglobals"]

    assert kde["General"]["ColorScheme"] == "BigStyle"
    assert (
        kde["General"]["ColorSchemeHash"] == hashlib.sha1(scheme, usedforsecurity=False).hexdigest()
    )
    assert kde["KDE"]["widgetStyle"] == "Big"
    groups = read_groups(scheme.decode())
    for group in ("Colors:Window", "Colors:View", "Colors:Header][Inactive", "WM"):
        assert kde[group] == groups[group]


def test_translucent_themes_ask_for_blur(paths: UserPaths) -> None:
    """Whether it is drawn is the compositor's switch, never the theme's."""
    qt_themerc = paths.config_home / "big-qt-themerc"
    translucent = DARK.with_changes(surface_opacity=SurfaceOpacity(window=85))

    solid = style_plan(paths, DARK, DepthPreferences())
    glass = style_plan(paths, translucent, DepthPreferences())

    assert solid.files[paths.blur] is None
    assert glass.files[paths.blur] == b"[Blur]\nRadius=15\n"
    for plan in (solid, glass):
        assert plan.keys[qt_themerc]["TitleBarOpacity"]["BlurTransparentTitleBars"] == "true"


def test_translucent_menus_are_blurred_too(paths: UserPaths) -> None:
    menus = DARK.with_changes(surface_opacity=SurfaceOpacity(menus=85))

    plan = style_plan(paths, menus, DepthPreferences())

    assert plan.files[paths.blur] == b"[Blur]\nRadius=15\nWindows=false\nMenus=true\n"


def test_fonts_are_left_alone_without_typography(paths: UserPaths) -> None:
    plan = style_plan(paths, DARK, DepthPreferences())

    assert "font" not in plan.keys[paths.config_home / "kdeglobals"]["General"]
    assert "font-name" not in plan.settings
    assert paths.config_home / "fontconfig" / "fonts.conf" not in plan.edits


def test_typography_reaches_every_toolkit(paths: UserPaths) -> None:
    typography = Typography(
        faces={
            FontRole.INTERFACE: FontFace("Cantarell", 11),
            FontRole.MONOSPACE: FontFace("Fira Mono", 10),
        },
        rendering=FontRendering(hint_style=HintStyle.SLIGHT, subpixel=SubpixelOrder.RGB),
    )

    plan = style_plan(paths, DARK, DepthPreferences(), typography)

    general = plan.keys[paths.config_home / "kdeglobals"]["General"]
    # The stored weight and style name stay with the record.
    assert general["font"] == "Cantarell,11,-1,5,500,0,0,0,0,0,0,0,0,0,0,1,Medium"
    assert general["smallestReadableFont"] is not None
    assert general["smallestReadableFont"].startswith("Cantarell,10,")
    assert general["fixed"] == "Fira Mono,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1"
    assert general["XftHintStyle"] == "hintslight"
    gtk = plan.keys[paths.config_home / "gtk-4.0" / "settings.ini"]["Settings"]
    assert gtk["gtk-font-name"] == "Cantarell, Medium 11"
    assert gtk["gtk-xft-rgba"] == "rgb"
    assert gtk["gtk-xft-dpi"] is None
    assert plan.settings["font-name"] == "'Cantarell, Medium 11'"
    assert plan.settings["font-antialiasing"] == "'rgba'"
    assert paths.config_home / "fontconfig" / "fonts.conf" in plan.edits


@pytest.mark.parametrize("installed", [False, True])
def test_qt_platform_theme_when_installed(
    paths: UserPaths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, installed: bool
) -> None:
    plugin = tmp_path / "big-platform-theme6.so"
    if installed:
        plugin.touch()
    monkeypatch.setattr("bigstyle.qt_theme.PLATFORM_THEME_PLUGIN", plugin)

    environment = style_plan(paths, DARK, DepthPreferences()).files[
        paths.config_home / "environment.d" / "60-bigstyle.conf"
    ]

    # A value the session or the person set wins; Plasma's own desktop is
    # declined by the plugin, so Qt goes on to the KDE theme there.
    line = b"QT_QPA_PLATFORMTHEME=${QT_QPA_PLATFORMTHEME:-big}\n"
    assert (line in environment.splitlines(keepends=True)) is installed


def test_gtk3_module_enabled_for_session(
    paths: UserPaths, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("bigstyle.qt_theme.PLATFORM_THEME_PLUGIN", tmp_path / "absent.so")
    plan = style_plan(paths, DARK, DepthPreferences())

    environment = plan.files[paths.config_home / "environment.d" / "60-bigstyle.conf"]
    assert environment == f"GTK3_MODULES=${{GTK3_MODULES:+$GTK3_MODULES:}}{GTK3_MODULE}\n".encode()
    assert (
        plan.keys[paths.config_home / "gtk-3.0" / "settings.ini"]["Settings"]["gtk-theme-name"]
        == "adw-gtk3-dark"
    )


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        ("Noto Sans,10,-1,5,400,0,0,0,0,0,0,0,0,0,0,1", "Noto Sans, 10"),
        ("Noto Sans,10,-1,5,700,0,0,0,0,0,0,0,0,0,0,1", "Noto Sans, Bold 10"),
        ("Inter,9,-1,5,500,1,0,0,0,0,0,0,0,0,0,1,Medium Italic", "Inter, Medium Italic 9"),
        ("DejaVu Sans,10,-1,5,75,0,0,0,0,0", "DejaVu Sans, Bold 10"),
    ],
)
def test_pango_font_keeps_the_style(record: str, expected: str) -> None:
    assert pango_font(FontSpec.parse(record)) == expected


def test_capture_reads_kdeglobals(paths: UserPaths) -> None:
    typography = capture_typography(paths)

    assert typography.interface == FontFace("Noto Sans Nerd Font", 10)
    assert typography.monospace == FontFace("Noto Sans Mono", 11)
    assert typography.face(FontRole.MENU) == FontFace("Noto Sans Nerd Font", 10)
    assert typography.rendering == FontRendering(
        hint_style=HintStyle.FULL, subpixel=SubpixelOrder.RGB, force_dpi=120
    )
    assert capture_icon_set(paths) == "bigicons-papient"


def test_capture_without_kdeglobals_is_stock(tmp_path: Path) -> None:
    paths = UserPaths(tmp_path / "config", tmp_path / "data", tmp_path / "state")

    assert capture_typography(paths) == Typography.defaults()
    assert capture_icon_set(paths) == ""


def test_capture_falls_back_to_toolkit_choice(tmp_path: Path) -> None:
    paths = UserPaths(tmp_path / "config", tmp_path / "data", tmp_path / "state")

    typography = capture_typography(paths, FontFace("Adwaita Sans", 11))

    assert typography.interface == FontFace("Adwaita Sans", 11)
    assert typography.face(FontRole.SMALL) == FontFace("Adwaita Sans", 10)
    assert capture_icon_set(paths, "Papirus-Dark") == "Papirus"


def test_kdeglobals_outranks_the_toolkit(paths: UserPaths) -> None:
    assert capture_typography(paths, FontFace("Adwaita Sans", 11)).interface.family == (
        "Noto Sans Nerd Font"
    )
    assert capture_icon_set(paths, "Adwaita") == "bigicons-papient"


@pytest.fixture
def private_bus(tmp_path: Path) -> Iterator[str]:
    """Start a session bus of the test's own; yield its address."""
    config = tmp_path / "bus.conf"
    # A socket path is capped at 108 bytes; let the daemon pick a short one.
    runtime = os.environ.get("XDG_RUNTIME_DIR", "/tmp")
    config.write_text(
        "<busconfig><type>session</type>"
        f"<listen>unix:tmpdir={runtime}</listen>"
        '<policy context="default"><allow send_destination="*" eavesdrop="true"/>'
        '<allow eavesdrop="true"/><allow own="*"/></policy></busconfig>'
    )
    daemon = subprocess.Popen(
        ["dbus-daemon", f"--config-file={config}", "--nofork", "--print-address"],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert daemon.stdout is not None
        yield daemon.stdout.readline().strip()
    finally:
        daemon.terminate()
        daemon.wait()


def test_kwin_hears_kdeglobals_change(paths: UserPaths, private_bus: str) -> None:
    """KWin rereads the title bar palette only on KConfigWatcher's signal."""
    from gi.repository import Gio, GLib

    address = private_bus
    listener = Gio.DBusConnection.new_for_address_sync(
        address,
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
        | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None,
        None,
    )
    received: list[dict[str, list[list[int]]]] = []
    listener.signal_subscribe(
        None,
        "org.kde.kconfig.notify",
        "ConfigChanged",
        "/kdeglobals",
        None,
        Gio.DBusSignalFlags.NONE,
        lambda *args: received.append(args[5].unpack()[0]),
    )

    assert notify_desktop(
        paths, fonts=False, icons=False, environment={"DBUS_SESSION_BUS_ADDRESS": address}
    )
    context = GLib.MainContext.default()
    deadline = time.monotonic() + 5
    while not received and time.monotonic() < deadline:
        context.iteration(False)
        time.sleep(0.01)

    assert received
    assert list(b"Theme") in received[0]["Icons"]


def test_icons_reload_before_palette(paths: UserPaths, private_bus: str) -> None:
    """Dolphin redraws its view icons only on a palette change, so the set loads first.

    KIconLoader takes the set's name from the Qt platform theme, which rereads
    it on KGlobalSettings' IconChanged (4), not on iconChanged.
    """
    from gi.repository import Gio, GLib

    listener = Gio.DBusConnection.new_for_address_sync(
        private_bus,
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
        | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None,
        None,
    )
    received: list[tuple[str, tuple[int, ...]]] = []
    for interface in ("org.kde.KGlobalSettings", "org.kde.KIconLoader"):
        listener.signal_subscribe(
            None,
            interface,
            None,
            None,
            None,
            Gio.DBusSignalFlags.NONE,
            lambda *args: received.append((args[4], args[5].unpack())),
        )

    assert notify_desktop(
        paths, fonts=False, icons=True, environment={"DBUS_SESSION_BUS_ADDRESS": private_bus}
    )
    context = GLib.MainContext.default()
    deadline = time.monotonic() + 5
    while len(received) < 4 and time.monotonic() < deadline:
        context.iteration(False)
        time.sleep(0.01)

    assert received[:3] == [
        ("notifyChange", (4, 0)),
        ("iconChanged", (0,)),
        ("notifyChange", (0, 0)),
    ]


def test_gtk4_renders_with_the_hinting_set(paths: UserPaths) -> None:
    plan = style_plan(paths, DARK, DepthPreferences())

    gtk4 = plan.keys[paths.config_home / "gtk-4.0" / "settings.ini"]["Settings"]
    gtk3 = plan.keys[paths.config_home / "gtk-3.0" / "settings.ini"]["Settings"]
    assert gtk4["gtk-font-rendering"] == "manual"
    assert "gtk-font-rendering" not in gtk3


def test_plan_writes_the_reduced_layers(paths: UserPaths) -> None:
    """The GTK 3 module loads one, and GTK 4's frame holds the other, under reduced effects."""
    plan = style_plan(paths, DARK, DepthPreferences())

    for version in ("3.0", "4.0"):
        assert (
            b"border-radius: 0;"
            in plan.files[paths.config_home / f"gtk-{version}" / "bigstyle-reduced.css"]
        )


def test_apply_keeps_the_desktops_line_width(paths: UserPaths) -> None:
    """The line around the window in use is as wide as the desktop's settings set it."""
    config = paths.config_home / "big-compositor" / "config.toml"
    config.parent.mkdir()
    config.write_text("[decorations]\noutline_width = 7\n")

    edit = style_plan(paths, DARK, DepthPreferences()).edits[config]
    applied = edit.apply(config.read_text())

    assert "outline_width = 7\n" in applied
    assert without_decorations(applied) == "[decorations]\noutline_width = 7\n"


def test_gtk4_imports_frame_after_theme(paths: UserPaths) -> None:
    plan = style_plan(paths, DARK, DepthPreferences(), environment=SESSIONS["big-on-kwin"])
    gtk4 = plan.edits[paths.config_home / "gtk-4.0" / "gtk.css"].apply("")
    gtk3 = plan.edits[paths.config_home / "gtk-3.0" / "gtk.css"].apply("")

    assert gtk4.index('@import url("bigstyle.css");') < gtk4.index("bigstyle-frame.css")
    assert "bigstyle-frame.css" not in gtk3
    assert remove_import(gtk4) == ""


@pytest.mark.parametrize(
    ("session", "framed"), [("big-on-big-compositor", True), ("big-on-kwin", False)]
)
def test_frame_follows_the_session_compositor(paths: UserPaths, session: str, framed: bool) -> None:
    config = paths.config_home / "big-compositor" / "config.toml"
    config.parent.mkdir()
    config.write_text("[decorations]\nshadow_size = 0\n")

    plan = style_plan(paths, DARK, DepthPreferences(), environment=SESSIONS[session])

    frame = plan.files[paths.config_home / "gtk-4.0" / "bigstyle-frame.css"]
    assert (b"0 0 0 20px transparent" in frame) is framed
    assert framed or frame == b""


def _applied(paths: UserPaths, session: str, config: str) -> Path:
    """Apply the dark theme in `session` with big-compositor's `config`; return the frame."""
    compositor = paths.config_home / "big-compositor" / "config.toml"
    compositor.parent.mkdir(exist_ok=True)
    compositor.write_text(config)
    apply_style(paths, DARK, environment={**SESSIONS[session], "XDG_DATA_DIRS": "/nonexistent"})
    return paths.config_home / "gtk-4.0" / "bigstyle-frame.css"


def test_frame_sync_rewrites_only_changes(paths: UserPaths) -> None:
    session = SESSIONS["big-on-big-compositor"]
    config = paths.config_home / "big-compositor" / "config.toml"
    config.parent.mkdir()
    config.write_text("[decorations]\ncorner_radius = 10\n")
    # Before an apply nothing imports the frame.
    assert sync_frame(paths, session) is None

    frame = _applied(paths, "big-on-big-compositor", "[decorations]\ncorner_radius = 10\n")
    assert sync_frame(paths, session) is False
    config.write_text("[decorations]\ncorner_radius = 6\n")
    # Without a session bus the running programs cannot be told: the frame is
    # written all the same, and the failure is reported.
    with pytest.raises(OSError, match="session bus"):
        sync_frame(paths, session)

    assert "--window-radius: 6px;" in frame.read_text()
    assert sync_frame(paths, session) is False


def test_frame_waits_for_drag_unlocked(paths: UserPaths, monkeypatch: pytest.MonkeyPatch) -> None:
    """An apply or restore meanwhile takes the lock while the frame waits for `config.toml`."""
    session = SESSIONS["big-on-big-compositor"]
    _applied(paths, "big-on-big-compositor", "[decorations]\ncorner_radius = 10\n")
    (paths.config_home / "big-compositor" / "config.toml").write_text(
        "[decorations]\ncorner_radius = 6\n"
    )
    free: list[bool] = []

    def wait_quiet(_path: Path) -> None:
        descriptor = os.open(paths.lock, os.O_RDWR | os.O_CLOEXEC)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            free.append(True)
        except BlockingIOError:
            free.append(False)
        finally:
            os.close(descriptor)

    monkeypatch.setattr("bigstyle.desktop._wait_quiet", wait_quiet)
    with pytest.raises(OSError, match="session bus"):
        sync_frame(paths, session)

    assert free == [True]


def test_fewer_effects_square_unthemed_windows(paths: UserPaths) -> None:
    """Fewer effects squares GTK 4 windows with no theme applied, and an apply
    and its restore leave one import of the frame, then none."""
    session = SESSIONS["big-on-big-compositor"]
    config = paths.config_home / "big-compositor" / "config.toml"
    config.parent.mkdir()
    config.write_text("[effects]\nreduced = true\n")
    # The sandboxed unit cannot create GTK 4's folder.
    assert sync_frame(paths, session) is None

    gtk4 = paths.config_home / "gtk-4.0"
    gtk4.mkdir()
    (gtk4 / "gtk.css").write_text("label { color: red; }\n")
    with pytest.raises(OSError, match="session bus"):
        sync_frame(paths, session)
    assert "--window-radius: 0px;" in (gtk4 / "bigstyle-frame.css").read_text()
    user = (gtk4 / "gtk.css").read_text()
    assert user.startswith("label { color: red; }\n")
    assert user.count('@import url("bigstyle-frame.css");') == 1
    assert sync_frame(paths, session) is False

    _applied(paths, "big-on-big-compositor", "[effects]\nreduced = true\n")
    assert (gtk4 / "gtk.css").read_text().count('@import url("bigstyle-frame.css");') == 1
    assert restore_style(paths, environment=session) == []
    assert "bigstyle-frame.css" not in (gtk4 / "gtk.css").read_text()


def test_round_frames_leave_unthemed_windows(paths: UserPaths) -> None:
    """With the compositor's corners round and no theme applied, GTK 4 is left alone."""
    config = paths.config_home / "big-compositor" / "config.toml"
    config.parent.mkdir()
    config.write_text("[effects]\nreduced = false\n")
    (paths.config_home / "gtk-4.0").mkdir()
    assert sync_frame(paths, SESSIONS["big-on-big-compositor"]) is None
    assert sync_frame(paths, {**SESSIONS["big-on-kwin"]}) is None
    assert not (paths.config_home / "gtk-4.0" / "gtk.css").exists()


def test_frame_sync_waits_out_drag(paths: UserPaths) -> None:
    """A drag writes `config.toml` at each step: the frame waits for the last,
    so running GTK 4 programs reread their styles once, not once a step."""
    import threading

    session = SESSIONS["big-on-big-compositor"]
    frame = _applied(paths, "big-on-big-compositor", "[decorations]\ncorner_radius = 10\n")
    config = paths.config_home / "big-compositor" / "config.toml"

    def drag() -> None:
        for radius in range(9, 1, -1):
            config.write_text(f"[decorations]\ncorner_radius = {radius}\n")
            time.sleep(0.05)

    config.write_text("[decorations]\ncorner_radius = 10\n\n")
    dragging = threading.Thread(target=drag)
    dragging.start()
    with pytest.raises(OSError, match="session bus"):
        sync_frame(paths, session)
    dragging.join()
    assert "--window-radius: 2px;" in frame.read_text()


@pytest.mark.parametrize(("writes", "radius"), [(1, 7), (100, None)])
def test_frame_sync_rereads_a_meanwhile_change(
    paths: UserPaths, monkeypatch: pytest.MonkeyPatch, writes: int, radius: int | None
) -> None:
    """The path unit sees no change made while its run reads the file.

    One change meanwhile is read again; a file that never settles still ends
    the run.
    """
    frame = _applied(paths, "big-on-big-compositor", "[decorations]\ncorner_radius = 10\n")
    config = paths.config_home / "big-compositor" / "config.toml"
    config.write_text("[decorations]\ncorner_radius = 12\n")
    reads = []

    def read_then_change(path: Path) -> str:
        text = read_text(path)
        if path == config and len(reads) < writes:
            reads.append(path)
            replacement = config.with_name("config.toml.new")
            replacement.write_text(f"[decorations]\ncorner_radius = {6 + len(reads) % 2}\n")
            replacement.replace(config)
        return text

    monkeypatch.setattr("bigstyle.desktop.read_text", read_then_change)
    with pytest.raises(OSError, match="session bus"):
        sync_frame(paths, SESSIONS["big-on-big-compositor"])

    if radius is not None:
        assert f"--window-radius: {radius}px;" in frame.read_text()
    assert len(reads) <= 4


def test_frame_sync_gives_firefox_session_menus(paths: UserPaths) -> None:
    """Logging into KWin after an apply under big-compositor gives Firefox its menu shadow back."""
    root = paths.config_home / "mozilla" / "firefox"
    profile = root / "abc.default"
    profile.mkdir(parents=True)
    (root / "profiles.ini").write_text("[Profile0]\nName=p\nIsRelative=1\nPath=abc.default\n")
    (profile / "user.js").write_text('user_pref("browser.startup.page", 3);\n')
    chrome = profile / "chrome" / "userChrome.css"
    frame = _applied(paths, "big-on-big-compositor", "[decorations]\ncorner_radius = 10\n")
    assert "--panel-box-shadow: none" in chrome.read_text()

    # The frame empties there too, and no session bus can say so. The flat
    # finish keeps Firefox's own window buttons, so nothing is left to write.
    with pytest.raises(OSError, match="session bus"):
        sync_frame(paths, SESSIONS["big-on-kwin"])
    assert not chrome.exists()
    assert frame.read_text() == ""

    with pytest.raises(OSError, match="session bus"):
        sync_frame(paths, SESSIONS["big-on-big-compositor"])
    assert "--panel-box-shadow: none" in chrome.read_text()

    assert restore_style(paths, environment=SESSIONS["big-on-big-compositor"]) == []
    assert not chrome.exists()
    assert (profile / "user.js").read_text() == 'user_pref("browser.startup.page", 3);\n'


def test_frame_sync_ignores_another_bus(
    paths: UserPaths, private_bus: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GSettings writes go to this process's bus, whatever desktop the environment names."""
    _applied(paths, "big-on-big-compositor", "[decorations]\ncorner_radius = 10\n")
    (paths.config_home / "big-compositor" / "config.toml").write_text(
        "[decorations]\ncorner_radius = 6\n"
    )
    asked = []
    monkeypatch.setattr("bigstyle.desktop._portal_contrast", asked.append)
    session = {**SESSIONS["big-on-big-compositor"], "DBUS_SESSION_BUS_ADDRESS": private_bus}

    assert sync_frame(paths, session) is True
    assert asked == []


def test_flip_defers_an_interrupt() -> None:
    """A stop in the middle of the high-contrast flip waits for the value to be put back."""
    finished = []
    # A process started in the background inherits SIGINT ignored.
    inherited = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        with pytest.raises(KeyboardInterrupt), _ending_signals_held():
            os.kill(os.getpid(), signal.SIGINT)
            time.sleep(0.05)
            finished.append(True)
        held_back = signal.getsignal(signal.SIGINT)
    finally:
        signal.signal(signal.SIGINT, inherited)

    assert finished == [True]
    assert held_back is signal.default_int_handler


def test_gtk4_caret_is_twice_stock(paths: UserPaths) -> None:
    """GTK 4 reads the caret's width from a setting once, at start: it stays wide."""
    plan = style_plan(paths, DARK, DepthPreferences())

    gtk4 = plan.keys[paths.config_home / "gtk-4.0" / "settings.ini"]["Settings"]
    gtk3 = plan.keys[paths.config_home / "gtk-3.0" / "settings.ini"]["Settings"]
    # GTK's stock aspect ratio is 0.04.
    assert gtk4["gtk-cursor-aspect-ratio"] == "0.08"
    assert "gtk-cursor-aspect-ratio" not in gtk3


# Run in a process of its own: GSettings picks its backend once per process, and
# only the memory backend keeps the flip off the desktop running the tests.
_FLIP = """
import fcntl, json, os, sys
from pathlib import Path
from gi.repository import Gio
from bigstyle import desktop, operations
from bigstyle.model import AppearanceProfile, ThemeVariant
from bigstyle.transaction import UserPaths

root = Path(sys.argv[1])
paths = UserPaths(root / "config", root / "data", root / "state")
settings = Gio.Settings.new(desktop.A11Y_SCHEMA)
answers, writer_free, marks = iter([0, 0, 1]), [], []

def portal(_bus):
    marks.append(paths.contrast_flip.read_text() if paths.contrast_flip.exists() else None)
    descriptor = os.open(paths.lock, os.O_CREAT | os.O_RDWR)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        writer_free.append(True)
    except BlockingIOError:
        writer_free.append(False)
    finally:
        os.close(descriptor)
    return next(answers)

desktop._portal_contrast = portal
if sys.argv[2] == "flip":
    desktop._reread_gtk4_stylesheet(None, paths, None)
else:
    settings.set_boolean("high-contrast", True)
    settings.sync()
    paths.state.mkdir(parents=True)
    paths.contrast_flip.write_text("unset")
    environment = {"HOME": str(root), "XDG_CURRENT_DESKTOP": "KDE"}
    if sys.argv[2] == "left behind":
        assert desktop.sync_frame(paths, environment) is None
    elif sys.argv[2] == "left behind, then apply":
        dark = AppearanceProfile.defaults(ThemeVariant.DARK)
        operations.apply_style(paths, dark, environment=environment)
    else:
        operations.restore_style(paths, environment=environment)
print(json.dumps({
    "chosen": settings.get_user_value("high-contrast") is not None,
    "left behind": paths.contrast_flip.exists(),
    "writer free": all(writer_free),
    # What a kill during the flip would leave for the next run to put back.
    "marked": all(mark == "unset" for mark in marks[1:]),
}))
"""


@pytest.mark.parametrize(
    "case", ["flip", "left behind", "left behind, then apply", "left behind, then restore"]
)
def test_high_contrast_flip_leaves_setting_unchosen(tmp_path: Path, case: str) -> None:
    """A flip never turns the default into a chosen value, even one a kill ended early,
    and an apply never waits on it for the writer lock."""
    source = Path(__file__).parents[1] / "src"
    environment = {
        **os.environ,
        "GSETTINGS_BACKEND": "memory",
        "DBUS_SESSION_BUS_ADDRESS": "disabled:",
        "PYTHONPATH": str(source),
    }
    run = subprocess.run(
        [sys.executable, "-c", _FLIP, str(tmp_path), case],
        env=environment,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )

    assert json.loads(run.stdout) == {
        "chosen": False,
        "left behind": False,
        "writer free": True,
        "marked": True,
    }
