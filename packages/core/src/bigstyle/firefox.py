"""Firefox's title bar buttons in the window buttons' shape, size and finish, and its menus.

Firefox draws its title bar buttons with a stylesheet of its own: a 24 pixel
circle whose glyph is the icon's background image, whatever GTK's theme says.
Its menus draw their own shadow in a transparent margin, which big-compositor,
drawing every menu's shadow, would leave around them. A profile's
`chrome/userChrome.css` can restyle both once its `user.js` allows such sheets;
Firefox reads both at start. BigStyle keeps one marked block in each and takes
it back out on restore. Profiles come from `profiles.ini`; a profile directory
outside the Firefox root that lists it, or itself a symbolic link, is left
alone; a profile's file kept as a link is edited where the link points.
"""

import re
from collections.abc import Callable, Iterable
from pathlib import Path

from bigstyle.color_math import css_rgba
from bigstyle.compositor import WindowButtonPaint, window_button_paint
from bigstyle.depth import WINDOW_BUTTON_SIDE, ButtonShape, ButtonSize, DepthPreferences, Look
from bigstyle.keyfile import read_groups, text_lines
from bigstyle.model import AppearanceProfile
from bigstyle.storage import read_text
from bigstyle.transaction import Edit, UserPaths

# The block's marks, as profiles already carry them.
_START = "/* BigStyle window buttons. */"
_END = "/* End of the BigStyle window buttons. */"
_BLOCK = re.compile(rf"\n?{re.escape(_START)}.*?{re.escape(_END)}\n?", re.DOTALL)
_PREF = 'user_pref("toolkit.legacyUserProfileCustomizations.stylesheets", true); // BigStyle'
# Each button and the icon Firefox paints as its glyph.
_GLYPHS = {
    "titlebar-min": "window-minimize-symbolic",
    "titlebar-max": "window-maximize-symbolic",
    "titlebar-restore": "window-restore-symbolic",
    "titlebar-close": "window-close-symbolic",
}
# An integrated button's width per size, as GTK lays it.
_INTEGRATED_WIDTH = {ButtonSize.SMALL: 36, ButtonSize.NORMAL: 44, ButtonSize.LARGE: 52}
_ICON = ".titlebar-button > .toolbarbutton-icon"


def firefox_roots(paths: UserPaths) -> tuple[Path, ...]:
    """Return where Firefox keeps its profiles: the XDG directory and the classic one."""
    roots = [paths.config_home / "mozilla" / "firefox"]
    if paths.firefox_home is not None:
        roots.append(paths.firefox_home)
    return tuple(roots)


def firefox_profiles(paths: UserPaths) -> tuple[Path, ...]:
    """Return the profile directories `profiles.ini` lists inside each root."""
    found: list[Path] = []
    for root in firefox_roots(paths):
        try:
            groups = read_groups(read_text(root / "profiles.ini"))
        except OSError, ValueError:
            # Unreadable, not UTF-8 or too large: that root is left alone.
            continue
        for name, section in groups.items():
            if not name.startswith("Profile") or "Path" not in section:
                continue
            relative = section.get("IsRelative", "1") == "1"
            listed = root / section["Path"] if relative else Path(section["Path"])
            if not listed.is_dir() or listed.is_symlink():
                continue
            # Named under the root as written and without `..`, the only spelling
            # the baseline takes: a symbolic-link root leads an absolute Path
            # through its target.
            resolved, resolved_root = listed.resolve(), root.resolve()
            if not resolved.is_relative_to(resolved_root):
                continue
            directory = root / resolved.relative_to(resolved_root)
            if directory not in found:
                found.append(directory)
    return tuple(found)


def _light(paint: WindowButtonPaint) -> str | None:
    """Return the gradient a finish lays over the face, or None where it has none."""
    if paint.relief == "raised":
        return f"linear-gradient(to bottom, {css_rgba('#ffffff', paint.lit)} 0%, transparent 55%)"
    if paint.relief == "glazed":
        stop = paint.gloss
        return (
            f"linear-gradient(to bottom, {css_rgba('#ffffff', paint.lit)} 0%, "
            f"{css_rgba('#ffffff', max(1, paint.lit // 3))} {stop}%, "
            f"{css_rgba('#000000', 8)} {stop}%, {css_rgba('#000000', 4)} 100%)"
        )
    return None


def _shadow(paint: WindowButtonPaint) -> str:
    """Return a finish's casts and ring around the face."""
    layers = []
    if paint.relief in ("raised", "glazed"):
        layers.append(f"0 1px 3px {css_rgba('#000000', paint.shade)}")
    if paint.relief == "moulded":
        layers.append(f"-2px -2px 4px {css_rgba('#ffffff', paint.lit)}")
        layers.append(f"2px 2px 4px {css_rgba('#000000', paint.shade)}")
    if paint.ring_width:
        layers.append(f"inset 0 0 0 1px {paint.ring}")
    return ", ".join(layers) or "none"


def _integrated_rules(size: ButtonSize) -> list[str]:
    """Return the rules that stretch a flat face to the bar's height and edge."""
    return [
        (
            ".titlebar-buttonbox-container, .titlebar-buttonbox, .titlebar-button"
            " { align-items: stretch !important; }"
        ),
        ".titlebar-button { padding: 0 !important; }",
        (
            f"{_ICON} {{ width: {_INTEGRATED_WIDTH[size]}px !important;"
            " height: auto !important; border-radius: 0 !important;"
            " background-color: transparent !important;"
            " box-shadow: none !important; }"
        ),
        (
            ".titlebar-button:hover > .toolbarbutton-icon { background-color:"
            " color-mix(in srgb, currentColor 10%, transparent) !important; }"
        ),
        (
            ".titlebar-button:hover:active > .toolbarbutton-icon { background-color:"
            " color-mix(in srgb, currentColor 18%, transparent) !important; }"
        ),
    ]


def window_buttons_chrome(profile: AppearanceProfile, depth: DepthPreferences) -> str:
    """Return the userChrome rules for the window buttons; none for Firefox's own look.

    Firefox's own button is the flat finish's: a circular 24 pixel face in a
    tenth of the text color.
    """
    shape, size = depth.button_shape, depth.button_size
    if (shape, size, depth.look) == (ButtonShape.CIRCLE, ButtonSize.NORMAL, Look.FLAT):
        return ""
    side = WINDOW_BUTTON_SIDE[size]
    paint = window_button_paint(profile, depth)
    rules = [f".titlebar-buttonbox {{ --titlebar-button-size: {side}px !important; }}"]
    if shape is ButtonShape.INTEGRATED:
        return "\n".join(rules + _integrated_rules(size))
    radius = "50%" if shape is ButtonShape.CIRCLE else f"{side // 4}px"
    face = "color-mix(in srgb, currentColor 10%, transparent)"
    hover = "color-mix(in srgb, currentColor 15%, transparent)"
    if paint.relief == "tonal":
        face, hover = paint.face, paint.face_hover
        rules.append(f".titlebar-button {{ color: {paint.ink} !important; }}")
    elif paint.relief in ("raised", "glazed"):
        face, hover = paint.face, paint.face_hover
    elif paint.relief == "moulded":
        face = hover = "transparent"
    rules.append(
        f"{_ICON} {{ border-radius: {radius} !important; background-color: {face} !important;"
        f" box-shadow: {_shadow(paint)} !important; }}"
    )
    rules.append(
        f".titlebar-button:hover > .toolbarbutton-icon {{ background-color: {hover} !important; }}"
    )
    light = _light(paint)
    if light is not None:
        # The glyph is the icon's background image: the light goes under it.
        for button, glyph in _GLYPHS.items():
            rules.append(
                f".{button} > .toolbarbutton-icon {{ background-image:"
                f" -moz-symbolic-icon({glyph}), {light} !important;"
                " background-size: 16px, 100% 100% !important; }"
            )
    if shape is ButtonShape.ICON:
        rules.append(
            ".titlebar-button:not(:hover, :active) > .toolbarbutton-icon"
            " { background-color: transparent !important; box-shadow: none !important; }"
        )
        if light is not None:
            for button, glyph in _GLYPHS.items():
                rules.append(
                    f".{button}:not(:hover, :active) > .toolbarbutton-icon"
                    f" {{ background-image: -moz-symbolic-icon({glyph}) !important;"
                    " background-size: 16px !important; }"
                )
    return "\n".join(rules)


# Where the compositor draws a menu's shadow, Firefox draws none and keeps no
# margin for it, as its own popup.css does on macOS.
_MENUS_WITHOUT_SHADOW = (
    ":is(menupopup, panel) { --panel-box-shadow: none !important;"
    " --panel-box-shadow-margin: 0px !important; }"
)


def without_chrome(text: str) -> str:
    """Return a userChrome sheet without BigStyle's block; empty when nothing else was in it."""
    if not _BLOCK.search(text):
        return text
    kept = _BLOCK.sub("\n", text).strip("\n")
    return f"{kept}\n" if kept else ""


def with_chrome(text: str, rules: str) -> str:
    """Return a userChrome sheet holding `rules` in BigStyle's block, or none when empty.

    A sheet without the block that gets none stays byte for byte as it is.
    """
    if not rules and not _BLOCK.search(text):
        return text
    kept = without_chrome(text).strip("\n")
    if not rules:
        return f"{kept}\n" if kept else ""
    block = f"{_START}\n{rules}\n{_END}"
    return f"{kept}\n\n{block}\n" if kept else f"{block}\n"


def without_pref(text: str) -> str:
    """Return a user.js without the line BigStyle added; one without it as it is."""
    lines = text_lines(text)
    if all(line.strip() != _PREF for line in lines):
        return text
    kept = "".join(line for line in lines if line.strip() != _PREF)
    if not kept.strip():
        return ""
    return kept if kept.endswith("\n") else f"{kept}\n"


def with_pref(text: str, wanted: bool) -> str:
    """Return a user.js that lets userChrome sheets load while BigStyle needs one."""
    if not wanted:
        return without_pref(text)
    kept = without_pref(text).rstrip("\n")
    return f"{kept}\n{_PREF}\n" if kept else f"{_PREF}\n"


def firefox_edits(
    paths: UserPaths,
    profile: AppearanceProfile,
    depth: DepthPreferences,
    *,
    compositor_shadows: bool = False,
) -> dict[Path, Edit]:
    """Return the edits that give every Firefox profile the window buttons.

    `compositor_shadows`, in big-compositor's session, leaves the menus' shadow
    to the compositor.
    """
    buttons = window_buttons_chrome(profile, depth)
    menus = _MENUS_WITHOUT_SHADOW if compositor_shadows else ""
    rules = "\n".join(rule for rule in (buttons, menus) if rule)
    edits: dict[Path, Edit] = {}
    for directory in firefox_profiles(paths):
        edits[directory / "chrome" / "userChrome.css"] = Edit(lambda text: with_chrome(text, rules))
        edits[directory / "user.js"] = Edit(lambda text: with_pref(text, bool(rules)))
    return edits


def firefox_undo(roots: Iterable[Path]) -> Callable[[Path], Callable[[str], str] | None]:
    """Return how to take BigStyle's lines back out of a Firefox profile's file, by its path.

    The path alone decides, so a profile dropped from `profiles.ini` since
    the apply is restored too. None for a file outside `roots`, which hold
    the Firefox roots of the apply that wrote it.
    """
    roots = tuple(roots)

    def take_out(path: Path) -> Callable[[str], str] | None:
        # undo_edits, its one caller, refuses a path that climbs first.
        if not any(path.is_relative_to(root) for root in roots):
            return None
        if path.name == "user.js":
            return without_pref
        if path.name == "userChrome.css" and path.parent.name == "chrome":
            return without_chrome
        return None

    return take_out
