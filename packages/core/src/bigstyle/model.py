"""Typed appearance settings shared by every BigStyle adapter."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from bigstyle.color_math import normalize_hex

SCHEMA_VERSION = 1
MAX_PROFILE_NAME = 80
MIN_CORNER_RADIUS = 0
MAX_CORNER_RADIUS = 16
MIN_SURFACE_OPACITY = 0
MAX_SURFACE_OPACITY = 100


class ThemeVariant(StrEnum):
    """Light or dark."""

    LIGHT = "light"
    DARK = "dark"


class ColorRole(StrEnum):
    """What a color is for, by libadwaita's name for it."""

    ACCENT = "accent_color"
    ACCENT_BG = "accent_bg_color"
    ACCENT_FG = "accent_fg_color"
    BLUE = "blue_1"
    BUTTON_BG = "button_bg_color"
    BUTTON_FG = "button_fg_color"
    CARD_BG = "card_bg_color"
    CARD_FG = "card_fg_color"
    DESTRUCTIVE_BG = "destructive_bg_color"
    DIALOG_BG = "dialog_bg_color"
    DIALOG_FG = "dialog_fg_color"
    GREEN = "green_1"
    HEADERBAR_BACKDROP = "headerbar_backdrop_color"
    HEADERBAR_BG = "headerbar_bg_color"
    HEADERBAR_FG = "headerbar_fg_color"
    HIGHLIGHT = "highlight_color"
    ORANGE = "orange_1"
    POPOVER_BG = "popover_bg_color"
    POPOVER_FG = "popover_fg_color"
    PURPLE = "purple_1"
    RED = "red_1"
    SIDEBAR_BG = "sidebar_bg_color"
    SIDEBAR_FG = "sidebar_fg_color"
    SUCCESS_BG = "success_bg_color"
    VIEW_BG = "view_bg_color"
    VIEW_FG = "view_fg_color"
    WARNING_BG = "warning_bg_color"
    WINDOW_BG = "window_bg_color"
    WINDOW_FG = "window_fg_color"
    YELLOW = "yellow_1"


# The default themes, Big Claro and Big Escuro, as `ColorPreset.profile()`
# resolves them; `test_model` holds the two together.
_LIGHT_COLORS: dict[ColorRole, str] = {
    ColorRole.ACCENT: "#2b63cf",
    ColorRole.ACCENT_BG: "#2c64d2",
    ColorRole.ACCENT_FG: "#ffffff",
    ColorRole.BLUE: "#2c64d2",
    ColorRole.BUTTON_BG: "#fcfdff",
    ColorRole.BUTTON_FG: "#202733",
    ColorRole.CARD_BG: "#fcfdff",
    ColorRole.CARD_FG: "#202733",
    ColorRole.DESTRUCTIVE_BG: "#c2272d",
    ColorRole.DIALOG_BG: "#fcfdff",
    ColorRole.DIALOG_FG: "#202733",
    ColorRole.GREEN: "#1d7d3e",
    ColorRole.HEADERBAR_BACKDROP: "#f4f7fc",
    ColorRole.HEADERBAR_BG: "#e4e8f0",
    ColorRole.HEADERBAR_FG: "#202733",
    ColorRole.HIGHLIGHT: "#2c64d2",
    # Presets state no orange, so every one of them takes this.
    ColorRole.ORANGE: "#e66100",
    ColorRole.POPOVER_BG: "#fcfdff",
    ColorRole.POPOVER_FG: "#202733",
    ColorRole.PURPLE: "#8048b6",
    ColorRole.RED: "#c2272d",
    ColorRole.SIDEBAR_BG: "#e7ebf2",
    ColorRole.SIDEBAR_FG: "#202733",
    ColorRole.SUCCESS_BG: "#1d7d3e",
    ColorRole.VIEW_BG: "#fcfdff",
    ColorRole.VIEW_FG: "#202733",
    ColorRole.WARNING_BG: "#e19b1b",
    ColorRole.WINDOW_BG: "#f4f7fc",
    ColorRole.WINDOW_FG: "#202733",
    ColorRole.YELLOW: "#e19b1b",
}

_DARK_COLORS = {
    **_LIGHT_COLORS,
    ColorRole.ACCENT: "#84afff",
    ColorRole.ACCENT_BG: "#84afff",
    ColorRole.ACCENT_FG: "#09152c",
    ColorRole.BUTTON_BG: "#3c434e",
    ColorRole.BUTTON_FG: "#e3e8f0",
    ColorRole.CARD_BG: "#3c434e",
    ColorRole.CARD_FG: "#e3e8f0",
    ColorRole.DESTRUCTIVE_BG: "#d33a3c",
    ColorRole.DIALOG_BG: "#3c434e",
    ColorRole.DIALOG_FG: "#e3e8f0",
    ColorRole.GREEN: "#61cb7c",
    ColorRole.HEADERBAR_BACKDROP: "#282e3a",
    ColorRole.HEADERBAR_BG: "#363e49",
    ColorRole.HEADERBAR_FG: "#e3e8f0",
    ColorRole.POPOVER_BG: "#3c434e",
    ColorRole.POPOVER_FG: "#e3e8f0",
    ColorRole.PURPLE: "#be95ec",
    ColorRole.RED: "#d33a3c",
    ColorRole.SIDEBAR_BG: "#343a46",
    ColorRole.SIDEBAR_FG: "#e3e8f0",
    ColorRole.SUCCESS_BG: "#61cb7c",
    ColorRole.VIEW_BG: "#202731",
    ColorRole.VIEW_FG: "#e3e8f0",
    ColorRole.WARNING_BG: "#eebc4a",
    ColorRole.WINDOW_BG: "#282e3a",
    ColorRole.WINDOW_FG: "#e3e8f0",
    ColorRole.YELLOW: "#eebc4a",
}


@dataclass(frozen=True, slots=True)
class WindowBorder:
    """The color of the line big-compositor draws around the window in use.

    The line's width is the compositor's own `outline_width`, which BigStyle
    shows and changes in place (`bigstyle.compositor.FrameEffects`).
    """

    color: str = _LIGHT_COLORS[ColorRole.ACCENT_BG]

    def __post_init__(self) -> None:
        object.__setattr__(self, "color", normalize_hex(self.color))

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-compatible representation."""
        return {"color": self.color}

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> WindowBorder:
        # A saved theme can hold `is_enabled` and `thickness`, a width the
        # compositor keeps; they are read past.
        if "color" not in value or not set(value) <= {"is_enabled", "thickness", "color"}:
            raise ValueError("window border must contain color")
        return cls(value["color"])


@dataclass(frozen=True, slots=True)
class SurfaceOpacity:
    """How opaque each part of a window is over the desktop.

    The header bar and the sidebar lie on the window's plane, so they are never
    less opaque than it: a lower value, as older themes saved, is raised to it.
    """

    headerbar: int = 100
    sidebar: int = 100
    window: int = 100
    # Menus and popovers, which float over the window rather than lie in it.
    menus: int = 100

    def __post_init__(self) -> None:
        for surface, opacity in self.to_dict().items():
            if type(opacity) is not int or not (
                MIN_SURFACE_OPACITY <= opacity <= MAX_SURFACE_OPACITY
            ):
                raise ValueError(
                    f"{surface} opacity must be from {MIN_SURFACE_OPACITY} "
                    f"to {MAX_SURFACE_OPACITY}: {opacity!r}"
                )
        object.__setattr__(self, "headerbar", max(self.headerbar, self.window))
        object.__setattr__(self, "sidebar", max(self.sidebar, self.window))

    def to_dict(self) -> dict[str, int]:
        """Return a JSON-compatible representation."""
        return {
            "headerbar": self.headerbar,
            "sidebar": self.sidebar,
            "window": self.window,
            "menus": self.menus,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> SurfaceOpacity:
        # Themes saved before menus had a value of their own leave it out.
        if not {"headerbar", "sidebar", "window"} <= set(value) <= set(cls().to_dict()):
            raise ValueError("surface opacity must contain headerbar, sidebar and window")
        return cls(**value)


# Every foreground the toolkits paint directly onto a plane. The accent is read
# both as a label on its own fill and as text on a page.
TEXT_ON_PLANE: tuple[tuple[ColorRole, tuple[ColorRole, ...]], ...] = (
    (ColorRole.WINDOW_FG, (ColorRole.WINDOW_BG,)),
    (ColorRole.VIEW_FG, (ColorRole.VIEW_BG,)),
    (ColorRole.SIDEBAR_FG, (ColorRole.SIDEBAR_BG,)),
    (ColorRole.HEADERBAR_FG, (ColorRole.HEADERBAR_BG,)),
    (ColorRole.CARD_FG, (ColorRole.CARD_BG,)),
    (ColorRole.DIALOG_FG, (ColorRole.DIALOG_BG,)),
    (ColorRole.POPOVER_FG, (ColorRole.POPOVER_BG,)),
    (ColorRole.BUTTON_FG, (ColorRole.BUTTON_BG,)),
    (ColorRole.ACCENT_FG, (ColorRole.ACCENT_BG,)),
    (ColorRole.ACCENT, (ColorRole.WINDOW_BG, ColorRole.VIEW_BG)),
)
TEXT_CONTRAST_FLOOR = 4.5


@dataclass(frozen=True, slots=True)
class AppearanceProfile:
    """Validated appearance intent independent of toolkit configuration."""

    name: str
    variant: ThemeVariant
    colors: Mapping[ColorRole, str]
    corner_radius: int = 9
    window_border: WindowBorder = field(default_factory=WindowBorder)
    surface_opacity: SurfaceOpacity = field(default_factory=SurfaceOpacity)
    # The sixteen colors a terminal paints with, when the theme names its own;
    # without them a terminal wearing it draws them from the roles above.
    terminal_colors: tuple[str, ...] | None = None
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        if not isinstance(self.name, str):
            raise TypeError("profile name must be a string")
        normalized_name = self.name.strip()
        if not normalized_name or len(normalized_name) > MAX_PROFILE_NAME:
            raise ValueError(f"profile name must contain from 1 to {MAX_PROFILE_NAME} characters")
        if any(not character.isprintable() for character in normalized_name):
            raise ValueError("profile name must not contain control characters")
        # JSON's `true` decodes to a bool, which equals 1.
        if type(self.schema_version) is not int or self.schema_version != SCHEMA_VERSION:
            raise ValueError(f"unsupported schema version: {self.schema_version!r}")
        if not isinstance(self.variant, ThemeVariant):
            raise TypeError("variant must be ThemeVariant")
        if not isinstance(self.window_border, WindowBorder):
            raise TypeError("window_border must be WindowBorder")
        if not isinstance(self.surface_opacity, SurfaceOpacity):
            raise TypeError("surface_opacity must be SurfaceOpacity")
        if type(self.corner_radius) is not int or not (
            MIN_CORNER_RADIUS <= self.corner_radius <= MAX_CORNER_RADIUS
        ):
            raise ValueError(
                f"corner radius must be from {MIN_CORNER_RADIUS} "
                f"to {MAX_CORNER_RADIUS}: {self.corner_radius!r}"
            )

        normalized_colors: dict[ColorRole, str] = {}
        if not isinstance(self.colors, Mapping):
            raise TypeError("colors must be a mapping")
        for raw_role, raw_color in self.colors.items():
            try:
                role = raw_role if isinstance(raw_role, ColorRole) else ColorRole(raw_role)
            except ValueError as error:
                raise ValueError(f"unknown color role: {raw_role!r}") from error
            normalized_colors[role] = normalize_hex(raw_color)

        missing_roles = set(ColorRole).difference(normalized_colors)
        if missing_roles:
            names = ", ".join(sorted(role.value for role in missing_roles))
            raise ValueError(f"missing color roles: {names}")

        if self.terminal_colors is not None:
            if len(self.terminal_colors) != 16:
                raise ValueError("terminal colors must be sixteen colors")
            colors = tuple(normalize_hex(color) for color in self.terminal_colors)
            object.__setattr__(self, "terminal_colors", colors)

        object.__setattr__(self, "name", normalized_name)
        object.__setattr__(self, "colors", MappingProxyType(normalized_colors))

    @classmethod
    def defaults(cls, variant: ThemeVariant) -> AppearanceProfile:
        """Return the default theme for `variant`: Big Claro or Big Escuro."""
        colors = _DARK_COLORS if variant is ThemeVariant.DARK else _LIGHT_COLORS
        name = "Big Escuro" if variant is ThemeVariant.DARK else "Big Claro"
        border = WindowBorder(color=colors[ColorRole.HIGHLIGHT])
        return cls(name=name, variant=variant, colors=colors, window_border=border)

    def color(self, role: ColorRole) -> str:
        """Return a semantic color."""
        return self.colors[role]

    def with_changes(self, **changes: Any) -> AppearanceProfile:
        """Return a validated profile with selected fields replaced."""
        values: dict[str, Any] = {
            "name": self.name,
            "variant": self.variant,
            "colors": self.colors,
            "corner_radius": self.corner_radius,
            "window_border": self.window_border,
            "surface_opacity": self.surface_opacity,
            "terminal_colors": self.terminal_colors,
            "schema_version": self.schema_version,
        }
        values.update(changes)
        return AppearanceProfile(**values)

    def to_dict(self) -> dict[str, object]:
        """Return a deterministic JSON-compatible representation."""
        document: dict[str, object] = {
            "schema_version": self.schema_version,
            "name": self.name,
            "variant": self.variant.value,
            "colors": {
                role.value: self.colors[role]
                for role in sorted(self.colors, key=lambda color_role: color_role.value)
            },
            "corner_radius": self.corner_radius,
            "window_border": self.window_border.to_dict(),
            "surface_opacity": self.surface_opacity.to_dict(),
        }
        if self.terminal_colors is not None:
            document["terminal_colors"] = list(self.terminal_colors)
        return document

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> AppearanceProfile:
        """Validate and construct a profile from decoded JSON data."""
        # Profiles may carry LibreOffice palettes, which BigStyle ignores.
        value = {key: item for key, item in value.items() if key != "application_palettes"}
        try:
            required = {
                "schema_version",
                "name",
                "variant",
                "colors",
                "corner_radius",
                "window_border",
                "surface_opacity",
            }
            unknown = set(value) - required - {"terminal_colors"}
            if not required <= set(value) or unknown:
                raise ValueError(f"expected keys {sorted(required)}, optionally terminal_colors")
            for key in ("colors", "window_border", "surface_opacity"):
                if not isinstance(value[key], Mapping):
                    raise TypeError(f"{key} must be an object")
            return cls(
                schema_version=value["schema_version"],
                name=value["name"],
                variant=ThemeVariant(value["variant"]),
                colors=value["colors"],
                corner_radius=value["corner_radius"],
                window_border=WindowBorder.from_dict(value["window_border"]),
                surface_opacity=SurfaceOpacity.from_dict(value["surface_opacity"]),
                terminal_colors=_terminal_colors(value.get("terminal_colors")),
            )
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise ValueError(f"invalid appearance profile: {error}") from error


def _terminal_colors(value: object) -> tuple[str, ...] | None:
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(color, str) for color in value):
        raise TypeError("terminal_colors must be an array of colors")
    return tuple(value)
