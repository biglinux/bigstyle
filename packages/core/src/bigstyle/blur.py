"""The blur behind translucent windows: the theme's part and the desktop's switch.

A translucent program asks the compositor for blur behind what it lets
through, and the compositor decides whether to draw it. BigStyle writes the
theme's part to `UserPaths.blur` while any part of the theme is translucent:
the corner radius that keeps the blur inside the corners, whether the windows
are translucent, and whether menus are. The GTK 3 module asks for nothing
without it; big-compositor blurs GTK 4 windows by their alpha unasked.

Whether the blur is drawn is the compositor's own switch: big-compositor's
`[effects] blur`, which its settings change too, or KWin's blur effect.
BigStyle reads and changes it where the compositor keeps it, and keeps no
copy of its own. Until somebody switches it, big-compositor decides by its
renderer and only says what it decided (`bigstyle.background_effect`), so the
switch shows that and the key is written only when the switch is turned.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from bigstyle.compositor import (
    compositor_config_path,
    effects_blur,
    session_compositor,
    with_effects_blur,
)
from bigstyle.keyfile import edit, read_value
from bigstyle.storage import atomic_write, read_text
from bigstyle.transaction import UserPaths, writer_lock


def blur_settings(radius: int, *, windows: bool, menus: bool) -> bytes:
    """Return the theme's part of the blur.

    The corner radius keeps it inside the corners. `windows` blurs behind the
    windows, which only pays while their content is translucent: the bars are
    never clearer than it. `menus` blurs menus and popovers on the same terms.
    """
    text = f"[Blur]\nRadius={radius}\n"
    if not windows:
        text += "Windows=false\n"
    if menus:
        text += "Menus=true\n"
    return text.encode()


@dataclass(frozen=True, slots=True)
class BlurSwitch:
    """The desktop's blur switch, as its compositor keeps it."""

    # The file that holds it, which the compositor's own settings write too.
    path: Path
    on: bool
    # "Reduce visual effects" keeps the blur off whatever `on` says.
    held: bool = False


def _kwinrc(paths: UserPaths) -> Path:
    return paths.config_home / "kwinrc"


def read_blur_switch(
    paths: UserPaths,
    environment: Mapping[str, str] | None = None,
    announced: Callable[[], bool] | None = None,
) -> BlurSwitch | None:
    """Return the blur switch of the compositor running, or None for one without it.

    A blur nobody switched is what `announced` says the compositor decided,
    asked of the session's compositor when not given; ConnectionError when it
    cannot be asked.
    """
    compositor = session_compositor(environment)
    if compositor == "big-compositor":
        path = compositor_config_path(paths)
        on, held = effects_blur(read_text(path))
        if on is None:
            if announced is None:
                from bigstyle.background_effect import announced_blur

                announced = announced_blur
            on = announced()
        return BlurSwitch(path, on, held)
    if compositor == "kwin":
        path = _kwinrc(paths)
        # KWin loads its blur effect unless told not to.
        return BlurSwitch(path, read_value(read_text(path), "Plugins", "blurEnabled") != "false")
    return None


def set_blur_switch(
    paths: UserPaths, on: bool, environment: Mapping[str, str] | None = None
) -> None:
    """Switch the running compositor's blur; it follows at once.

    Only the switch changes: every other line of its file stays as it was.
    """
    compositor = session_compositor(environment)
    if compositor is None:
        raise ValueError("this desktop's compositor has no blur switch BigStyle can change")
    path = compositor_config_path(paths) if compositor == "big-compositor" else _kwinrc(paths)
    with writer_lock(paths.lock):
        text = read_text(path)
        if compositor == "big-compositor":
            edited = with_effects_blur(text, on)
        else:
            edited = edit(text, {"Plugins": {"blurEnabled": "true" if on else "false"}})
        if edited != text:
            atomic_write(path, edited.encode())
    if compositor == "kwin":
        _switch_kwin_effect(on, environment)


def _switch_kwin_effect(on: bool, environment: Mapping[str, str] | None) -> None:
    """Load or unload KWin's blur effect, as its own settings do after writing `kwinrc`."""
    from gi.repository import Gio, GLib

    from bigstyle.desktop import session_bus

    bus = session_bus(environment)
    if bus is None:
        # KWin reads `kwinrc` when it starts.
        return
    try:
        bus.call_sync(
            "org.kde.KWin",
            "/Effects",
            "org.kde.kwin.Effects",
            "loadEffect" if on else "unloadEffect",
            GLib.Variant("(s)", ("blur",)),
            None,
            Gio.DBusCallFlags.NONE,
            5000,
            None,
        )
    except GLib.Error as error:
        raise RuntimeError(f"KWin did not switch its blur: {error.message}") from error
    finally:
        bus.close_sync(None)
