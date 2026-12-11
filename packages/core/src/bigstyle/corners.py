"""Corner radii: the themes' own rounding rules, rescaled to the radius chosen.

libadwaita and adw-gtk3 write every radius as a literal, derived at build time
from one button radius, so no variable reaches them. The rules that set a
radius are copied from the stylesheet in use with each radius rescaled, all of
them, zeros and pills included: a user stylesheet outranks the theme whatever
the specificity, so copying only the rounded rules would round the flat entry
and the inner edges of linked buttons the theme squares off.
"""

import re
from collections.abc import Callable
from functools import cache
from pathlib import Path

from bigstyle.model import ThemeVariant
from bigstyle.tokens import corner_radii

# The button radius both themes derive their other radii from, and the
# window's, which windows, popovers and sheets wear.
STOCK_RADIUS = 9
STOCK_WINDOW_RADIUS = 15
# The radii that follow it: from a check box to a dialog. Pills and circles,
# which are larger, keep their shape.
_SCALED = (4.0, 20.0)
_RADIUS_PROPERTY = re.compile(
    r"^\s*(border(?:-[a-z]+)*-radius|--window-radius)\s*:\s*([^;]+);?\s*$"
)
_LENGTH = re.compile(r"(\d+(?:\.\d+)?)px")
# A switch is a pill whatever the corners: a square one does not read as a
# switch. Matched on the node a selector part ends in.
_KEEPS_SHAPE = re.compile(r"(?:^|[\s>+~])switch(?![\w-])[^\s>+~]*$")
_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)


def window_radius(radius: int) -> int:
    """Return a window's corner radius for a control radius, from `roles.json`."""
    return corner_radii(radius)["window"]


def _rescaled(value: str, radius: int) -> str:
    def length(match: re.Match[str]) -> str:
        stock = float(match.group(1))
        if stock == STOCK_WINDOW_RADIUS:
            return f"{window_radius(radius)}px"
        if not _SCALED[0] <= stock <= _SCALED[1]:
            return match.group(0)
        return f"{round(stock * radius / STOCK_RADIUS, 1):g}px"

    return _LENGTH.sub(length, value)


def _rules(css: str) -> list[tuple[str, str]]:
    """Return the top-level rules of a stylesheet as (selector, body) pairs."""
    rules = []
    depth = start = 0
    prelude = ""
    for index, character in enumerate(css):
        if character == "{":
            if depth == 0:
                prelude, start = css[start:index].strip(), index + 1
            depth += 1
        elif character == "}":
            depth -= 1
            if depth == 0:
                # At-rules hold media variants that change no radius.
                if not prelude.startswith("@"):
                    rules.append((prelude, css[start:index]))
                start = index + 1
            depth = max(depth, 0)
    return rules


def corners_css(stock_stylesheet: Callable[[], str], radius: int) -> str:
    """Return the theme's radius rules, rescaled to `radius`.

    `stock_stylesheet` is read only away from the stock radius: loading
    libadwaita for its stylesheet takes longer than building the rest.
    """
    if radius == STOCK_RADIUS:
        return ""
    stock = stock_stylesheet()
    if not stock:
        return ""
    blocks = []
    for selector, body in _rules(_COMMENT.sub("", stock)):
        keeps = all(_KEEPS_SHAPE.search(part.strip()) for part in selector.split(","))
        scale = STOCK_RADIUS if keeps else radius
        declarations = [
            f"  {match.group(1)}: {_rescaled(match.group(2).strip(), scale)};"
            for match in (_RADIUS_PROPERTY.match(line) for line in body.split(";"))
            if match
        ]
        if declarations:
            blocks.append(f"{selector} {{\n" + "\n".join(declarations) + "\n}")
    return "\n\n" + "\n\n".join(blocks) + "\n" if blocks else ""


@cache
def libadwaita_stylesheet() -> str:
    """Return the stylesheet the installed libadwaita applies, or "" without it."""
    try:
        import gi

        gi.require_version("Adw", "1")
        from gi.repository import Adw, Gio, GLib
    except ImportError, ValueError:
        return ""
    # The library registers its resources once it is loaded.
    Adw.get_major_version()
    try:
        data = Gio.resources_lookup_data(
            "/org/gnome/Adwaita/styles/gtk.css", Gio.ResourceLookupFlags.NONE
        )
    except GLib.Error:
        return ""
    return bytes(data.get_data() or b"").decode("utf-8", errors="replace")


@cache
def adw_gtk3_stylesheet(variant: ThemeVariant) -> str:
    """Return the adw-gtk3 stylesheet BigStyle selects for `variant`, or ""."""
    name = "adw-gtk3-dark" if variant is ThemeVariant.DARK else "adw-gtk3"
    for root in (Path("/usr/share/themes"), Path("/usr/local/share/themes")):
        path = root / name / "gtk-3.0" / "gtk.css"
        if path.is_file():
            return path.read_text(encoding="utf-8", errors="replace")
    return ""
