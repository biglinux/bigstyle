"""big-compositor draws the frame of the windows it decorates and the line around the one in use.

The compositor watches `config.toml` and applies an edit at once. BigStyle
changes a few `[decorations]` keys there and notes the value it found beside
each, so restore can put that value back; every other line is left as it is.

Its `[effects] blur` is the desktop's blur switch, and the width of the line
around the window in use, its neon glow and the windows' shadows are its
`[decorations]` too: BigStyle shows and changes them as the compositor's own
settings do, in place (`bigstyle.blur`, `FrameEffects`), and never writes
them at apply.
"""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from bigstyle.color_math import identifying_edge_alpha, mix
from bigstyle.depth import (
    WINDOW_BUTTON_SIDE,
    DepthPreferences,
    Look,
    derive_depth_tokens,
    tonal_button,
)
from bigstyle.keyfile import text_lines
from bigstyle.model import AppearanceProfile, ColorRole
from bigstyle.relief import mould_weights
from bigstyle.storage import atomic_write, read_text
from bigstyle.transaction import UserPaths, writer_lock

_SECTION = "[decorations]"
_EFFECTS = "[effects]"
_MARK = "# BigStyle, was "
_UNSET = "unset"
# A value is a TOML basic or literal string, which can hold `#`, or anything
# else up to the comment. One opening a multiline string matches none, so an
# edit of its key adds a second one, which `_readable` refuses. A key is bare
# or quoted, which TOML reads as the same key.
_VALUE = r"""(?P<value>"(?:[^"\\\n]|\\.)*"|'[^'\n]*'|(?!\s*(?:\"\"\"|\'\'\'))[^#\n]*?)"""
_NAME = r"""(?P<quote>["']?)(?P<key>[a-z_]+)(?P=quote)"""
_KEY = re.compile(rf"^\s*{_NAME}\s*=\s*{_VALUE}\s*(?:#.*)?$")
# Any assignment, a value `_VALUE` does not follow included.
_ANY_KEY = re.compile(rf"^\s*{_NAME}\s*=")
# The same line in parts, so a value can be replaced and nothing else.
_ASSIGNMENT = re.compile(rf"^(?P<head>\s*{_NAME}\s*=\s*){_VALUE}(?P<tail>\s*(?:#.*)?\n?)$")


def compositor_config_path(paths: UserPaths) -> Path:
    return paths.config_home / "big-compositor" / "config.toml"


def session_compositor(environment: Mapping[str, str] | None = None) -> str | None:
    """Return `big-compositor` or `kwin` for the session's compositor, None for another."""
    desktops = (os.environ if environment is None else environment).get("XDG_CURRENT_DESKTOP", "")
    names = desktops.split(":")
    if "big-compositor" in names:
        return "big-compositor"
    if "KDE" in names:
        return "kwin"
    return None


def decorations(
    profile: AppearanceProfile, corner_radius: int, depth: DepthPreferences | None = None
) -> dict[str, str]:
    """Return the `[decorations]` keys BigStyle sets, as TOML literals."""
    return {
        "corner_radius": str(corner_radius),
        "outline_color": f'"{profile.window_border.color}"',
        "outline_color_inactive": f'"{inactive_outline_color(profile)}"',
        **_buttons(profile, depth or DepthPreferences.defaults()),
    }


def inactive_outline_color(profile: AppearanceProfile) -> str:
    """Return the line around a window not in use: the window's text, 30 to 70 over its color."""
    return mix(profile.colors[ColorRole.WINDOW_FG], profile.colors[ColorRole.WINDOW_BG], 30)


@dataclass(frozen=True, slots=True)
class WindowButtonPaint:
    """How window buttons drawn outside GTK wear the look, as GTK draws its own.

    `relief` names the shape of the light: `flat` and `tonal` fill the face,
    `raised` lights it from above with a short cast, `moulded` lifts the bar's
    own color with a lit cast above left and a shaded one below right, and
    `glazed` is a raised face whose light ends on a line at `gloss` percent.
    `lit` and `shade` are percent of white and of black; `ring` is drawn where
    `ring_width` is 1.
    """

    relief: str
    face: str
    face_hover: str
    ink: str
    ring: str
    ring_width: int
    lit: int
    shade: int
    gloss: int


def window_button_paint(profile: AppearanceProfile, depth: DepthPreferences) -> WindowButtonPaint:
    """Return the paint of a window button on the header bar, for the look in `depth`."""
    tokens = derive_depth_tokens(profile, depth)
    bar = tokens.tools_surface
    ink = profile.color(ColorRole.HEADERBAR_FG)
    recipe = tokens.recipe
    lit = shade = 0
    if depth.look is Look.TONAL:
        tonal = tonal_button(profile, bar)
        relief, face, hover, ink = "tonal", tonal.rest, tonal.hover, tonal.ink
    elif not tokens.enabled:
        relief, face, hover = "flat", mix(ink, bar, 10), mix(ink, bar, 15)
    elif recipe.moulded:
        relief, face, hover = "moulded", bar, bar
        lit, shade = mould_weights(tokens)
    else:
        relief = "glazed" if recipe.gloss_stop else "raised"
        face, hover = tokens.tools_raised_surface, tokens.tools_hover_surface
        lit = min(100, tokens.tools_highlight_alpha + recipe.face_lit)
        shade = tokens.tools_shadow_alpha
    return WindowButtonPaint(
        relief=relief,
        face=face,
        face_hover=hover,
        ink=ink,
        ring=mix(ink, bar, identifying_edge_alpha(ink, bar)),
        ring_width=1 if tokens.enabled and recipe.ring else 0,
        lit=lit,
        shade=shade,
        gloss=recipe.gloss_stop if tokens.enabled else 0,
    )


def _buttons(profile: AppearanceProfile, depth: DepthPreferences) -> dict[str, str]:
    """Return the bar's window buttons as `[decorations]` keys (`WindowButtonPaint`).

    `button_shape` is `circle`, `square` (corners a quarter of the side),
    `icon` (the shape only under the pointer) or `integrated` (the bar's full
    height against its top and outer edge, a soft fill only under the
    pointer), and `button_size` the side in pixels around a glyph of two
    thirds of the normal side.
    """
    paint = window_button_paint(profile, depth)
    return {
        "button_relief": f'"{paint.relief}"',
        "button_face": f'"{paint.face}"',
        "button_face_hover": f'"{paint.face_hover}"',
        "button_ink": f'"{paint.ink}"',
        "button_ring": f'"{paint.ring}"',
        "button_ring_width": str(paint.ring_width),
        "button_lit": str(paint.lit),
        "button_shade": str(paint.shade),
        "button_gloss": str(paint.gloss),
        "button_shape": f'"{depth.button_shape.value}"',
        "button_size": str(WINDOW_BUTTON_SIDE[depth.button_size]),
    }


def _header(line: str) -> str:
    """Return a table's header line as `[name]`, as TOML reads it: blanks around the name go."""
    text = line.split("#", 1)[0].strip()
    if text.startswith("[") and text.endswith("]"):
        name = text[1:-1].strip()
        if len(name) > 1 and name[0] == name[-1] and name[0] in "\"'":
            name = name[1:-1]
        return f"[{name}]"
    return text


def _readable(original: str, edited: str) -> str:
    """Return `edited`, refusing it when TOML reads `original` but not it.

    The line editor knows only the shapes BigStyle writes; a table or value
    it cannot follow must not cost the compositor its whole configuration.
    """
    import tomllib  # only on a write: every apply imports this module

    try:
        tomllib.loads(original)
    except tomllib.TOMLDecodeError:
        return edited
    try:
        tomllib.loads(edited)
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"the edit would leave the configuration unreadable: {error}") from error
    return edited


def _section(lines: list[str], header: str = _SECTION) -> tuple[int, int] | None:
    """Return where the lines of the table under `header` start and end."""
    for index, line in enumerate(lines):
        if _header(line) == header:
            end = next(
                (
                    after
                    for after in range(index + 1, len(lines))
                    if lines[after].lstrip().startswith("[")
                ),
                len(lines),
            )
            return index + 1, end
    return None


def with_decorations(text: str, values: Mapping[str, str]) -> str:
    """Return the configuration with `values` set in its decorations table."""
    lines = text.removesuffix("\n").split("\n")
    bounds = _section(lines)
    if bounds is None:
        body = text.rstrip("\n")
        block = "\n".join(
            [f"{_SECTION} {_MARK}{_UNSET}"]
            + [f"{key} = {value} {_MARK}{_UNSET}" for key, value in values.items()]
        )
        return _readable(text, f"{body}\n\n{block}\n" if body else f"{block}\n")
    start, end = bounds
    for key, value in values.items():
        for index in range(start, end):
            match = _KEY.match(lines[index])
            if match and match.group("key") == key:
                line = lines[index]
                found = line.split(_MARK, 1)[1] if _MARK in line else match.group("value")
                lines[index] = f"{key} = {value} {_MARK}{found}"
                break
        else:
            lines.insert(start, f"{key} = {value} {_MARK}{_UNSET}")
            end += 1
    return _readable(text, "\n".join(lines) + "\n")


def without_decorations(text: str) -> str:
    """Return the configuration with the values BigStyle found put back.

    The table BigStyle added goes, unless a key it did not set is in it.
    """
    kept: list[str] = []
    added: int | None = None  # where the table BigStyle added is, while it holds no key
    for line in text.removesuffix("\n").split("\n"):
        head, mark, found = line.partition(_MARK)
        match = _KEY.match(line)
        if line.lstrip().startswith("["):
            if added is not None:
                del kept[added]
            added = len(kept) if mark else None
            kept.append(head.rstrip() if mark else line)
            continue
        if mark and match:
            if found.strip() != _UNSET:
                kept.append(f"{match.group('key')} = {found.strip()}")
            continue
        kept.append(head.rstrip() if mark else line)
        if _ANY_KEY.match(line):
            added = None
    if added is not None:
        del kept[added]
    body = "\n".join(kept).rstrip("\n")
    return _readable(text, f"{body}\n" if body else "")


def _table(text: str, header: str) -> dict[str, str]:
    """Return the keys of the table under `header`, each with its value as written."""
    found = text_lines(text)
    bounds = _section(found, header)
    values = {}
    if bounds is not None:
        for line in found[bounds[0] : bounds[1]]:
            match = _KEY.match(line)
            if match:
                values[match.group("key")] = match.group("value")
    return values


def _with_values(text: str, header: str, values: Mapping[str, str | None]) -> str:
    """Return the configuration with `values` set in the table under `header`.

    None takes a key away. Every other byte stays as it was, the comment after
    a changed value too; a missing key is added at the top of its table.
    """
    lines = text_lines(text)
    bounds = _section(lines, header)
    if bounds is None:
        added = "".join(f"{key} = {value}\n" for key, value in values.items() if value is not None)
        if not added:
            return text
        body = text if not text or text.endswith("\n") else f"{text}\n"
        return _readable(text, f"{body}\n{header}\n{added}" if body else f"{header}\n{added}")
    start, end = bounds
    missing = []
    for key, value in values.items():
        for index in range(start, end):
            match = _ASSIGNMENT.match(lines[index])
            if match and match.group("key") == key:
                changed = f"{match.group('head')}{value}{match.group('tail')}"
                lines[index] = "" if value is None else changed
                break
        else:
            if value is not None:
                missing.append(f"{key} = {value}\n")
    if missing:
        if not lines[start - 1].endswith("\n"):
            lines[start - 1] += "\n"
        lines[start:start] = missing
    return _readable(text, "".join(lines))


def effects_blur(text: str) -> tuple[bool | None, bool]:
    """Return whether blur is switched on, and whether "Reduce visual effects" holds it off.

    Blur is None while nobody switched it: the compositor decides by its
    renderer then. A missing `reduced` holds nothing.
    """
    values = _table(text, _EFFECTS)
    blur = values.get("blur")
    return None if blur is None else blur == "true", values.get("reduced", "false") == "true"


def with_effects_blur(text: str, on: bool) -> str:
    """Return the configuration with blur switched, and every other byte as it was."""
    return _with_values(text, _EFFECTS, {"blur": "true" if on else "false"})


# The ranges big-compositor reads each key within.
OUTLINE_WIDTHS = (0, 8)
GLOW_SIZES = (2, 32)
GLOW_OPACITIES = (10, 100)
SHADOW_SIZES = (0, 48)
SHADOW_STRENGTHS = (0, 200)
# The frame's own key, which the compositor's settings write.
CORNER_RADII = (0, 64)
# A TOML integer in decimal that is not negative, as big-compositor's
# unsigned keys take: no leading zero, `_` only between digits. The GTK 3
# module reads the same (`number` in window-frame.c).
_WHOLE = re.compile(r"\+?(?P<digits>0|[1-9](?:_?[0-9])*)|-0")
# TOML holds no integer past a signed 64-bit one, of 19 digits.
_LARGEST_INTEGER = 2**63 - 1
# The shadows' color, a TOML basic or literal string of six hex digits.
_COLOR = re.compile(r"""(?P<quote>["'])(?P<color>#[0-9a-fA-F]{6})(?P=quote)""")
# `square_corners = "always"`, as a basic or a literal string.
_ALWAYS = ('"always"', "'always'")
FRAME_EFFECT_RANGES = {
    "outline_width": OUTLINE_WIDTHS,
    "outline_width_inactive": OUTLINE_WIDTHS,
    "outline_glow_size": GLOW_SIZES,
    "outline_glow_opacity": GLOW_OPACITIES,
    "shadow_size": SHADOW_SIZES,
    "shadow_size_inactive": SHADOW_SIZES,
    "shadow_strength": SHADOW_STRENGTHS,
    "shadow_strength_inactive": SHADOW_STRENGTHS,
    "menu_shadow_size": SHADOW_SIZES,
    "menu_shadow_strength": SHADOW_STRENGTHS,
}


@dataclass(frozen=True, slots=True)
class FrameEffects:
    """The outline of the window in use and the windows' shadows, as big-compositor's keys.

    The line is `outline_width` pixels wide, 0 for none, and the other
    windows' `outline_width_inactive`, without a glow. The glow is in the
    line's color, around it or alone when the line is 0. Strengths are
    percent of libadwaita's shadow, a menu's of libadwaita's popover shadow.
    While `shadow_size_inactive` is None the other windows' shadow reaches as
    far as the window in use's. While `shadow_color` is None the shadows take
    the scheme's shade.
    """

    outline_width: int = 0
    outline_width_inactive: int = 0
    outline_glow: bool = False
    outline_glow_size: int = 10
    outline_glow_opacity: int = 85
    shadow_size: int = 14
    shadow_size_inactive: int | None = None
    shadow_strength: int = 100
    shadow_strength_inactive: int = 50
    shadow_color: str | None = None
    menu_shadow_size: int = 14
    menu_shadow_strength: int = 100
    # "Reduce visual effects" takes the shadows and the glow away whatever
    # the keys say, and draws a 2 px line where a width is 0.
    held: bool = False


def frame_effects(text: str, by_default: bool = False) -> FrameEffects:
    """Return the outline and shadows in the configuration, the compositor's defaults for the rest.

    "Reduce visual effects" holds while `[effects] reduced` is true, or unset
    on a GPU where the compositor reduces by default (`by_default`,
    [`reduced_by_default`]). A number past its range is read at its end, as
    the compositor reads it; ValueError for a value the compositor would not
    read at all.
    """
    values = _table(text, _SECTION)
    read: dict[str, Any] = {}
    for field in fields(FrameEffects):
        value = values.get(field.name)
        if value is None or field.name == "held":
            continue
        if field.name == "outline_glow":
            if value not in ("true", "false"):
                raise ValueError(f"outline_glow is not true or false: {value}")
            read[field.name] = value == "true"
            continue
        if field.name == "shadow_color":
            color = _COLOR.fullmatch(value)
            if color is None:
                raise ValueError(f"shadow_color is not a #rrggbb string: {value}")
            read[field.name] = color.group("color").lower()
            continue
        lowest, highest = FRAME_EFFECT_RANGES[field.name]
        number = _whole(value, highest)
        if number is None:
            raise ValueError(f"{field.name} is not a whole number: {value}")
        read[field.name] = max(number, lowest)
    reduced = _table(text, _EFFECTS).get("reduced")
    held = by_default if reduced is None else reduced == "true"
    return FrameEffects(**read, held=held)


def read_frame_effects(
    paths: UserPaths, environment: Mapping[str, str] | None = None
) -> FrameEffects | None:
    """Return the outline and shadows in big-compositor's session, None in any other.

    ValueError for a file that does not read.
    """
    if session_compositor(environment) != "big-compositor":
        return None
    return frame_effects(read_text(compositor_config_path(paths)), reduced_by_default(environment))


def set_frame_effects(paths: UserPaths, changes: Mapping[str, bool | int | str | None]) -> None:
    """Change the outline and shadow keys in `changes`; the compositor follows at once.

    None takes `shadow_size_inactive` away, so the other windows follow the
    window in use again, and `shadow_color`, so the shadows take the scheme's
    shade again. Every other line of the file stays as it was.
    """
    values: dict[str, str | None] = {}
    for key, value in changes.items():
        if key == "outline_glow" and isinstance(value, bool):
            values[key] = "true" if value else "false"
        elif key in ("shadow_size_inactive", "shadow_color") and value is None:
            values[key] = None
        elif key == "shadow_color" and isinstance(value, str) and _COLOR.fullmatch(f'"{value}"'):
            values[key] = f'"{value.lower()}"'
        elif (
            key in FRAME_EFFECT_RANGES
            and type(value) is int
            and FRAME_EFFECT_RANGES[key][0] <= value <= FRAME_EFFECT_RANGES[key][1]
        ):
            values[key] = str(value)
        else:
            raise ValueError(f"not an outline or shadow setting: {key} = {value!r}")
    path = compositor_config_path(paths)
    with writer_lock(paths.lock):
        text = read_text(path)
        edited = _with_values(text, _SECTION, values)
        if edited != text:
            atomic_write(path, edited.encode())


@dataclass(frozen=True, slots=True)
class WindowFrame:
    """What big-compositor draws around GTK 4's windows and menus, for them to fit.

    The compositor draws every window's shadow and sides itself, around the
    window's geometry; GTK 4 windows draw their own corners, so BigStyle gives
    them the compositor's (`gtk.window_frame_css`). None is a key the file
    leaves to the theme; a value that does not read is left to it too, as the
    compositor's own frame leaves it.
    """

    # `[effects] reduced`, or `[decorations] square_corners = "always"`.
    square: bool = False
    radius: int | None = None
    # Whether it draws the shadow of a menu: under reduced effects, or at size
    # or strength 0, the menu's own is the only one.
    menu_shadow: bool = True


def _whole(value: str | None, highest: int) -> int | None:
    """Return a whole number read as the compositor reads it, at most `highest`.

    None for a value that is not one, or past what TOML holds.
    """
    whole = None if value is None else _WHOLE.fullmatch(value)
    if whole is None:
        return None
    digits = (whole.group("digits") or "0").replace("_", "")
    if len(digits) > len(str(_LARGEST_INTEGER)) or int(digits) > _LARGEST_INTEGER:
        return None
    return min(int(digits), highest)


def reduced_by_default(environment: Mapping[str, str] | None = None) -> bool:
    """Return whether big-compositor reduces effects on this GPU while nobody switched them.

    It marks that in the session's runtime directory, as `ReducedByDefault`
    on D-Bus says, for readers that cannot wait on the bus.
    """
    runtime = (os.environ if environment is None else environment).get("XDG_RUNTIME_DIR")
    if not runtime:
        return False
    return (Path(runtime) / "big-compositor-reduced-by-default").exists()


def window_frame(text: str, by_default: bool = False) -> WindowFrame:
    """Return the frame the compositor draws with the configuration `text`.

    `by_default` is whether it reduces effects while `[effects] reduced` is
    unset ([`reduced_by_default`]).
    """
    values = _table(text, _SECTION)
    switched = _table(text, _EFFECTS).get("reduced")
    reduced = by_default if switched is None else switched == "true"
    return WindowFrame(
        square=reduced or values.get("square_corners") in _ALWAYS,
        radius=_whole(values.get("corner_radius"), CORNER_RADII[1]),
        menu_shadow=not reduced
        and all(
            _whole(values.get(key), FRAME_EFFECT_RANGES[key][1]) != 0
            for key in ("menu_shadow_size", "menu_shadow_strength")
        ),
    )
