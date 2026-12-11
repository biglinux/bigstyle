"""Typography, in the formats the desktop's own stores use.

BigStyle keeps no font file of its own: the faces live in `kdeglobals`, where
Plasma's font settings write them too. Rendering choices are written to
`kdeglobals` for Qt, to the GTK settings for GTK 3 and to fontconfig for
everything else (`bigstyle.fontconfig`). GTK 4 chooses its own rasterization
and reads none of them.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from bigstyle.tokens import roles_file

# Point sizes a person can choose; above the ceiling a header bar cannot lay out
# its buttons.
MIN_FONT_SIZE = 6
MAX_FONT_SIZE = 24
# Small text sits two points under the interface font, as in Plasma's defaults.
SMALL_FONT_OFFSET = 1

# A forced DPI from unscaled to double; beyond it the display scale is the tool.
MIN_FONT_DPI = 96
MAX_FONT_DPI = 192
# Plasma's value for no forced DPI.
FONT_DPI_UNSET = 0

# A QFont tail for a key that holds nothing to carry over: pixel size, style
# hint, weight, then flags.
_DEFAULT_TAIL: tuple[str, ...] = ("-1", "5", "400", *("0",) * 10, "1")
# Qt prefers a positive pixel size over the point size, so it is always cleared.
_PIXEL_SIZE_UNSET = "-1"


class FontRole(StrEnum):
    """One place the desktop draws text, and the `kdeglobals` key that holds its face."""

    INTERFACE = "interface"
    SMALL = "small"
    TOOLBAR = "toolbar"
    MENU = "menu"
    WINDOW_TITLE = "window_title"
    MONOSPACE = "monospace"

    @property
    def config_key(self) -> tuple[str, str]:
        """Return the ``kdeglobals`` group and key this role is stored in."""
        return _ROLE_KEYS[self]


_ROLE_KEYS: Mapping[FontRole, tuple[str, str]] = MappingProxyType(
    {
        FontRole.INTERFACE: ("General", "font"),
        FontRole.SMALL: ("General", "smallestReadableFont"),
        FontRole.TOOLBAR: ("General", "toolBarFont"),
        FontRole.MENU: ("General", "menuFont"),
        FontRole.WINDOW_TITLE: ("WM", "activeFont"),
        FontRole.MONOSPACE: ("General", "fixed"),
    }
)

# The roles that follow the interface font unless chosen separately.
DERIVED_ROLES: tuple[FontRole, ...] = (
    FontRole.SMALL,
    FontRole.TOOLBAR,
    FontRole.MENU,
    FontRole.WINDOW_TITLE,
)


class HintStyle(StrEnum):
    """How hard a glyph is pulled onto the pixel grid; fontconfig's names without `hint`."""

    NONE = "none"
    SLIGHT = "slight"
    MEDIUM = "medium"
    FULL = "full"

    @property
    def xft_value(self) -> str:
        """Return the value ``kdeglobals [General] XftHintStyle`` holds."""
        return f"hint{self.value}"

    @classmethod
    def from_xft(cls, value: str) -> HintStyle:
        """Read one ``XftHintStyle`` value, or fall back to the stock style."""
        cleaned = value.strip().lower().removeprefix("hint")
        try:
            return cls(cleaned)
        except ValueError:
            return cls.SLIGHT


class SubpixelOrder(StrEnum):
    """The order of the colored stripes in one pixel; NONE asks for grey antialiasing."""

    NONE = "none"
    RGB = "rgb"
    BGR = "bgr"
    VRGB = "vrgb"
    VBGR = "vbgr"

    @classmethod
    def parse(cls, value: str) -> SubpixelOrder:
        """Read one `XftSubPixel` value, or fall back to plain antialiasing."""
        try:
            return cls(value.strip().lower())
        except ValueError:
            return cls.NONE


# The FreeType filter that goes with subpixel rendering, derived rather than offered.
LCD_FILTER_DEFAULT = "lcddefault"
LCD_FILTER_NONE = "lcdnone"


def _validated_family(family: str) -> str:
    """Return a family name that cannot corrupt the record it is written into.

    A serialized QFont is comma-separated with no escaping, so a comma in the
    family would shift every field after it.
    """
    cleaned = family.strip()
    if not cleaned or len(cleaned) > 128:
        raise ValueError(f"font family must contain from 1 to 128 characters: {family!r}")
    if any(character == "," or ord(character) < 32 for character in cleaned):
        raise ValueError(f"font family must not contain a comma or a control character: {family!r}")
    return cleaned


def _validated_size(size: float) -> float:
    """Return a size in tenths of a point, whole sizes as integers so they print as `10`."""
    if isinstance(size, bool) or not isinstance(size, int | float):
        raise TypeError(f"font size must be a number: {size!r}")
    if not MIN_FONT_SIZE <= size <= MAX_FONT_SIZE:
        raise ValueError(
            f"font size must be from {MIN_FONT_SIZE} to {MAX_FONT_SIZE} points: {size!r}"
        )
    tenths = round(size * 10)
    if abs(size * 10 - tenths) > 1e-6:
        raise ValueError(f"font size must be in tenths of a point: {size!r}")
    return tenths // 10 if tenths % 10 == 0 else tenths / 10


def _validated_dpi(dpi: int) -> int:
    if isinstance(dpi, bool) or not isinstance(dpi, int):
        raise TypeError(f"forced font DPI must be an integer: {dpi!r}")
    if dpi != FONT_DPI_UNSET and not MIN_FONT_DPI <= dpi <= MAX_FONT_DPI:
        raise ValueError(
            f"forced font DPI must be {FONT_DPI_UNSET} or from "
            f"{MIN_FONT_DPI} to {MAX_FONT_DPI}: {dpi!r}"
        )
    return dpi


# BigLinux ships this build of Noto Sans; its own fontconfig rule serves Medium.
STOCK_INTERFACE_FAMILY = "Noto Sans Nerd Font"
STOCK_MONOSPACE_FAMILY = "Noto Sans Mono"
STOCK_SIZE = 10


@dataclass(frozen=True, slots=True)
class FontFace:
    """One family drawn at one size, which is all a person chooses here."""

    family: str
    size: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "family", _validated_family(self.family))
        object.__setattr__(self, "size", _validated_size(self.size))


@dataclass(frozen=True, slots=True)
class FontSpec:
    """One serialized QFont, with everything but family and size kept verbatim.

    The tail holds weight and style name, and Qt 6 writes a variable number of
    fields, so it is carried through rather than rebuilt.
    """

    family: str
    size: float
    tail: tuple[str, ...] = _DEFAULT_TAIL

    def __post_init__(self) -> None:
        object.__setattr__(self, "family", _validated_family(self.family))
        object.__setattr__(self, "size", _validated_size(self.size))
        tail = tuple(str(field) for field in self.tail)
        if any("," in field or "\n" in field for field in tail):
            raise ValueError(f"font fields must not contain a comma or a newline: {self.tail!r}")
        object.__setattr__(self, "tail", tail)

    @classmethod
    def parse(cls, text: str) -> FontSpec:
        """Read one `kdeglobals` font value.

        Sizes are rounded to the tenth of a point; a size stored in pixels cannot
        be converted without the screen, so the stock size stands in.
        """
        fields = text.strip().split(",")
        if len(fields) < 2:
            raise ValueError(f"not a serialized font: {text!r}")
        try:
            size = round(float(fields[1]) * 10) / 10
        except (ValueError, OverflowError) as error:
            raise ValueError(f"font size is not a finite number: {text!r}") from error
        if not MIN_FONT_SIZE <= size <= MAX_FONT_SIZE:
            size = STOCK_SIZE
        return cls(family=fields[0], size=size, tail=tuple(fields[2:]) or _DEFAULT_TAIL)

    def serialize(self) -> str:
        """Return the value to write, in the form Qt reads it back from."""
        return ",".join((self.family, str(self.size), *self.tail))

    def with_face(self, family: str, size: float) -> FontSpec:
        """Return this record wearing another family and size."""
        tail = (_PIXEL_SIZE_UNSET, *self.tail[1:]) if self.tail else _DEFAULT_TAIL
        return replace(self, family=family, size=size, tail=tail)


@dataclass(frozen=True, slots=True)
class FontRendering:
    """How glyphs are rasterized, for Qt, GTK and fontconfig alike."""

    antialias: bool = True
    hint_style: HintStyle = HintStyle.SLIGHT
    subpixel: SubpixelOrder = SubpixelOrder.NONE
    force_dpi: int = FONT_DPI_UNSET

    def __post_init__(self) -> None:
        if not isinstance(self.antialias, bool):
            raise TypeError(f"antialias must be a boolean: {self.antialias!r}")
        object.__setattr__(self, "hint_style", HintStyle(self.hint_style))
        object.__setattr__(self, "subpixel", SubpixelOrder(self.subpixel))
        object.__setattr__(self, "force_dpi", _validated_dpi(self.force_dpi))

    @property
    def uses_subpixel(self) -> bool:
        """Report whether subpixel rendering is in use; never without antialiasing."""
        return self.antialias and self.subpixel is not SubpixelOrder.NONE

    @property
    def lcd_filter(self) -> str:
        """Return the FreeType filter that belongs with this subpixel choice."""
        return LCD_FILTER_DEFAULT if self.uses_subpixel else LCD_FILTER_NONE


def _small_face(interface: FontFace) -> FontFace:
    """Return the face small interface text is drawn in under this one."""
    return FontFace(interface.family, max(interface.size - SMALL_FONT_OFFSET, MIN_FONT_SIZE))


def derived_face(role: FontRole, interface: FontFace) -> FontFace:
    """Return what one role wears when nobody chose a face for it.

    Menus, toolbars and window titles wear the interface face, small text the
    same family one point down; monospace is its own choice.
    """
    if role is FontRole.SMALL:
        return _small_face(interface)
    if role is FontRole.MONOSPACE:
        return FontFace(STOCK_MONOSPACE_FAMILY, STOCK_SIZE)
    return interface


def _default_faces() -> Mapping[FontRole, FontFace]:
    interface = FontFace(STOCK_INTERFACE_FAMILY, STOCK_SIZE)
    return {role: derived_face(role, interface) for role in FontRole}


@dataclass(frozen=True, slots=True)
class Typography:
    """Every typography decision, with all six roles always filled.

    A role missing from `faces` takes the face derived from the interface font.
    """

    faces: Mapping[FontRole, FontFace] = field(default_factory=_default_faces)
    rendering: FontRendering = FontRendering()
    # Whether `sans-serif` and `monospace` in documents and web pages point at the
    # chosen faces; off by default, since it changes content others designed.
    document_families: bool = False

    def __post_init__(self) -> None:
        provided = dict(self.faces or {})
        unknown = set(provided) - set(FontRole)
        if unknown:
            raise ValueError(f"unknown font roles: {sorted(role for role in unknown)}")
        interface = provided.get(FontRole.INTERFACE, FontFace(STOCK_INTERFACE_FAMILY, STOCK_SIZE))
        filled = {role: provided.get(role) or derived_face(role, interface) for role in FontRole}
        object.__setattr__(self, "faces", MappingProxyType(filled))
        if not isinstance(self.document_families, bool):
            raise TypeError(f"document families must be a boolean: {self.document_families!r}")

    @classmethod
    def defaults(cls) -> Typography:
        """Return the faces and the rendering this desktop ships with."""
        return cls(faces=_default_faces())

    def face(self, role: FontRole) -> FontFace:
        """Return the face one role is drawn in."""
        return self.faces[role]

    @property
    def interface(self) -> FontFace:
        return self.faces[FontRole.INTERFACE]

    @property
    def monospace(self) -> FontFace:
        return self.faces[FontRole.MONOSPACE]

    def with_face(self, role: FontRole, face: FontFace) -> Typography:
        """Return this typography with one role wearing another face."""
        return replace(self, faces={**self.faces, role: face})

    def following_interface(self) -> Typography:
        """Return this typography with the derived roles back on the interface font."""
        interface = self.interface
        return replace(
            self,
            faces={
                **self.faces,
                **{role: derived_face(role, interface) for role in DERIVED_ROLES},
            },
        )


def rendering_targets(rendering: FontRendering) -> tuple[tuple[str, str, str], ...]:
    """Return the `kdeglobals` rendering keys, spelled as Plasma's font settings write them."""
    return (
        ("General", "XftAntialias", "true" if rendering.antialias else "false"),
        ("General", "XftHintStyle", rendering.hint_style.xft_value),
        ("General", "XftSubPixel", rendering.subpixel.value),
        ("General", "forceFontDPI", str(rendering.force_dpi)),
    )


def _percent(part: float, whole: float) -> str:
    return f"{round(part / whole * 100, 2):g}%"


def type_scale() -> dict[str, Any]:
    """Return the type section of `roles.json`."""
    return roles_file()["type"]


def type_scale_css() -> str:
    """Redefine libadwaita's named text classes on the scale in `roles.json`.

    Sizes are relative to body text, so the size a person picks scales every
    class. Titles take 700: Noto Sans has no 800, the weight libadwaita asks
    of its two largest titles, and fontconfig serves Black for it.
    """
    scale = type_scale()
    body = scale["body_size"]
    blocks = []
    for style in scale["styles"].values():
        if not style["classes"]:
            continue
        size = style["size"]
        declarations = [] if size == body else [f"font-size: {_percent(size, body)}"]
        declarations += [
            f"line-height: {_percent(style['line'], size)}",
            f"font-weight: {style['weight']}",
        ]
        if style["tracking"]:
            declarations.append(f"letter-spacing: {style['tracking']:g}em")
        selectors = ",\n".join(f".{name}" for name in style["classes"])
        body_lines = "".join(f"  {line};\n" for line in declarations)
        blocks.append(f"{selectors} {{\n{body_lines}}}\n")
    return "\n" + "\n".join(blocks)
