"""The appearance BigStyle sets: read from the desktop, and changed one setting at a time.

The window and the command line read the desktop and change it through these
functions, so a choice made in one is the choice the other shows.
"""

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, fields, replace

from bigstyle.color_math import normalize_hex
from bigstyle.compositor import FRAME_EFFECT_RANGES, FrameEffects
from bigstyle.depth import (
    ButtonShape,
    ButtonSize,
    DepthPreferences,
    Layout,
    Look,
    load_depth_preferences,
)
from bigstyle.desktop import capture_icon_set, capture_typography
from bigstyle.flatpak import FlatpakAccess, read_flatpak_access
from bigstyle.model import (
    MAX_SURFACE_OPACITY,
    MIN_SURFACE_OPACITY,
    AppearanceProfile,
    ColorRole,
    SurfaceOpacity,
    ThemeVariant,
    WindowBorder,
)
from bigstyle.presets import (
    COLOR_PRESETS,
    LIGHT_COLOR_PRESETS,
    Intensity,
    counterpart,
    intensity_of,
    with_accent,
    with_intensity,
)
from bigstyle.storage import load_profile
from bigstyle.transaction import UserPaths
from bigstyle.typography import (
    FONT_DPI_UNSET,
    MAX_FONT_DPI,
    MAX_FONT_SIZE,
    MIN_FONT_DPI,
    MIN_FONT_SIZE,
    FontFace,
    FontRole,
    HintStyle,
    SubpixelOrder,
    Typography,
)

# One entry per setting the window offers, plus the theme itself: the units
# the window marks while a change to them is being written.
SETTINGS = (
    "theme",
    "accent",
    "intensity",
    "icons",
    "corners",
    "depth",
    "transparency",
    "border",
    "interface_font",
    "monospace_font",
    "rendering",
    "flatpak",
)


@dataclass(frozen=True, slots=True)
class Appearance:
    profile: AppearanceProfile
    depth: DepthPreferences
    typography: Typography
    flatpak: FlatpakAccess
    icon_set: str
    # The accent fill chosen over the theme's own, or None to wear the theme's.
    accent: str | None = None

    def setting(self, name: str) -> object:
        """Return the value one setting compares by."""
        profile, depth, typography = self.profile, self.depth, self.typography
        if name == "theme":
            return (
                profile.name,
                profile.variant,
                dict(profile.colors),
                profile.terminal_colors,
            )
        if name == "interface_font":
            return tuple(
                typography.face(role) for role in FontRole if role is not FontRole.MONOSPACE
            )
        values: dict[str, object] = {
            "accent": self.accent,
            "intensity": (depth.light_intensity, depth.dark_intensity),
            "icons": self.icon_set,
            "corners": profile.corner_radius,
            "depth": (depth.look, depth.layout, depth.button_shape, depth.button_size),
            "transparency": profile.surface_opacity,
            "border": profile.window_border,
            "monospace_font": typography.face(FontRole.MONOSPACE),
            "rendering": (typography.rendering, typography.document_families),
            "flatpak": self.flatpak,
        }
        return values[name]

    def changed(self, other: Appearance) -> tuple[str, ...]:
        """Return the settings that differ from `other`, in sidebar order."""
        return tuple(name for name in SETTINGS if self.setting(name) != other.setting(name))


@dataclass(frozen=True, slots=True)
class ProfileEntry:
    """One selectable theme and whether it can be edited in place."""

    profile: AppearanceProfile
    is_builtin: bool


def all_profile_entries(
    user_profiles: tuple[AppearanceProfile, ...],
) -> tuple[ProfileEntry, ...]:
    """Combine built-in defaults, presets, and user profiles without duplicates."""
    builtins = (
        AppearanceProfile.defaults(ThemeVariant.LIGHT),
        AppearanceProfile.defaults(ThemeVariant.DARK),
        *(preset.profile() for preset in COLOR_PRESETS),
        *(preset.profile() for preset in LIGHT_COLOR_PRESETS),
    )
    entries: list[ProfileEntry] = []
    observed: set[str] = set()
    for profile, is_builtin in (
        *((profile, True) for profile in builtins),
        *((profile, False) for profile in user_profiles),
    ):
        key = profile.name.casefold()
        if key in observed:
            continue
        observed.add(key)
        entries.append(ProfileEntry(profile, is_builtin))
    return tuple(entries)


def entries_for_variant(
    entries: tuple[ProfileEntry, ...], variant: ThemeVariant
) -> tuple[ProfileEntry, ...]:
    """Return profiles classified in one library section."""
    return tuple(entry for entry in entries if entry.profile.variant is variant)


def entry_for(
    profile: AppearanceProfile, user_profiles: tuple[AppearanceProfile, ...]
) -> ProfileEntry | None:
    """Return the library entry `profile` was chosen from, if it is still there."""
    return next(
        (
            entry
            for entry in all_profile_entries(user_profiles)
            if entry.profile.name == profile.name and entry.profile.variant is profile.variant
        ),
        None,
    )


@dataclass(frozen=True, slots=True)
class NamedStep:
    """One rung of a numeric setting, with a word for it."""

    label: str
    value: float


# Corner radius, as the decision is made rather than as the field is declared.
# The number carries nothing until you have seen the result, so the list leads
# with the word and the theme editor keeps the exact figure for whoever wants
# it. The values are the ones the profile already accepts, 0 to 16.
CORNER_STEPS: tuple[NamedStep, ...] = (
    NamedStep("square", 0),
    NamedStep("soft", 6),
    NamedStep("round", 9),
    NamedStep("very-round", 14),
)

# Interface font sizes, two points apart: a single point on a 10 pt face is
# too small a change to see.
TEXT_SIZE_STEPS: tuple[NamedStep, ...] = (
    NamedStep("normal", 10),
    NamedStep("large", 12),
    NamedStep("larger", 14),
    NamedStep("largest", 16),
)

# The accent fills offered by name, libadwaita's own nine.
ACCENTS: tuple[tuple[str, str], ...] = (
    ("blue", "#3584e4"),
    ("teal", "#2190a4"),
    ("green", "#3a944a"),
    ("yellow", "#c88800"),
    ("orange", "#ed5b00"),
    ("red", "#e62d42"),
    ("pink", "#d56199"),
    ("purple", "#9141ac"),
    ("slate", "#6f8396"),
)

# The roles an accent sets; the theme's own come back from its library entry.
ACCENT_ROLES = (ColorRole.ACCENT, ColorRole.ACCENT_BG, ColorRole.ACCENT_FG, ColorRole.HIGHLIGHT)


def nearest_step(steps: tuple[NamedStep, ...], value: float) -> int:
    """Return the index of the step a stored number belongs to.

    A profile can carry any number in range (the editor writes exact figures,
    and a file can be edited by hand), so the list has to show one it does not
    contain: the nearest step, never a failure.
    """
    return min(range(len(steps)), key=lambda index: abs(steps[index].value - value))


def installed_families() -> tuple[str, ...]:
    """Return the font families installed, as fontconfig names them."""
    import gi

    gi.require_version("PangoCairo", "1.0")
    from gi.repository import PangoCairo

    return tuple(family.get_name() for family in PangoCairo.FontMap.get_default().list_families())


def toolkit_font(description: str) -> FontFace | None:
    """Return the face a Pango font description names, or None when it names none."""
    import gi

    gi.require_version("Pango", "1.0")
    from gi.repository import Pango

    parsed = Pango.FontDescription.from_string(description)
    family = (parsed.get_family() or "").split(",")[0].strip()
    size = parsed.get_size() // Pango.SCALE
    return FontFace(family, size) if family and MIN_FONT_SIZE <= size <= MAX_FONT_SIZE else None


def read_appearance(
    paths: UserPaths,
    user_profiles: tuple[AppearanceProfile, ...],
    *,
    dark: bool,
    font: FontFace | None,
    icon_theme: str,
) -> tuple[Appearance, dict[str, Exception]]:
    """Read what the desktop wears now, with what could not be read by part.

    An unreadable part takes its default and is named in the second value, as
    "theme", "depth", "fonts", "flatpak" or "icons"; a missing file is no
    problem. `dark` picks the default theme when none was applied; `font` and
    `icon_theme` are what the toolkit draws where BigStyle has written nothing.
    """
    problems: dict[str, Exception] = {}
    try:
        profile = load_profile(paths.profile)
    except FileNotFoundError:
        profile = AppearanceProfile.defaults(ThemeVariant.DARK if dark else ThemeVariant.LIGHT)
    except (OSError, ValueError) as error:
        profile = AppearanceProfile.defaults(ThemeVariant.DARK if dark else ThemeVariant.LIGHT)
        problems["theme"] = error
    try:
        depth = load_depth_preferences(paths.depth_preferences)
    except FileNotFoundError:
        depth = DepthPreferences.defaults()
    except (OSError, ValueError) as error:
        depth = DepthPreferences.defaults()
        problems["depth"] = error
    try:
        typography = capture_typography(paths, font)
    except (OSError, RuntimeError, ValueError) as error:
        typography = Typography.defaults()
        problems["fonts"] = error
    try:
        flatpak = read_flatpak_access(paths.flatpak_overrides)
    except (OSError, ValueError) as error:
        flatpak = FlatpakAccess.defaults()
        problems["flatpak"] = error
    try:
        icon_set = capture_icon_set(paths, icon_theme)
    except (OSError, RuntimeError, ValueError) as error:
        icon_set = ""
        problems["icons"] = error
    # An accent other than the theme's own was chosen here, from the list or
    # in the color chooser. Intensity moves the planes and leaves it alone.
    entry = entry_for(profile, user_profiles)
    highlight = profile.color(ColorRole.HIGHLIGHT)
    chosen = entry is not None and entry.profile.color(ColorRole.HIGHLIGHT) != highlight
    # The scheme worn shows its intensity in its planes; the other's is saved.
    worn = Intensity.NORMAL if entry is None else intensity_of(profile, entry.profile)
    appearance = Appearance(
        profile,
        depth.with_scheme_intensity(profile.variant, worn),
        typography,
        flatpak,
        icon_set,
        highlight if chosen else None,
    )
    return appearance, problems


def with_theme(appearance: Appearance, entry: ProfileEntry) -> Appearance:
    """Wear `entry`, keeping the person's corners, border, transparency, accent and intensity."""
    profile = entry.profile.with_changes(
        corner_radius=appearance.profile.corner_radius,
        surface_opacity=appearance.profile.surface_opacity,
    )
    profile = with_intensity(profile, appearance.depth.intensity(profile.variant))
    if appearance.accent is not None:
        profile = with_accent(profile, appearance.accent)
    return replace(appearance, profile=_border_follows(appearance.profile, profile))


def with_chosen_intensity(
    appearance: Appearance,
    variant: ThemeVariant,
    intensity: Intensity,
    user_profiles: tuple[AppearanceProfile, ...],
) -> Appearance:
    """Set how light or dark `variant` sits; the theme worn moves at once if it is that scheme."""
    chosen = replace(appearance, depth=appearance.depth.with_scheme_intensity(variant, intensity))
    entry = entry_for(appearance.profile, user_profiles)
    if variant is not appearance.profile.variant or entry is None:
        return chosen
    return with_theme(chosen, entry)


def with_variant(
    appearance: Appearance, variant: ThemeVariant, user_profiles: tuple[AppearanceProfile, ...]
) -> Appearance:
    """Wear the other scheme: the theme's sibling, else that scheme's default."""
    if variant is appearance.profile.variant:
        return appearance
    entries = entries_for_variant(all_profile_entries(user_profiles), variant)
    sibling = counterpart(appearance.profile).name
    default = AppearanceProfile.defaults(variant).name
    entry = next((entry for entry in entries if entry.profile.name == sibling), None)
    entry = entry or next(entry for entry in entries if entry.profile.name == default)
    return with_theme(appearance, entry)


def with_chosen_accent(
    appearance: Appearance, accent: str | None, user_profiles: tuple[AppearanceProfile, ...]
) -> Appearance:
    """Lay a named accent over the theme, or give the theme its own back."""
    kept = appearance.profile
    if accent is not None:
        profile = with_accent(kept, accent)
    else:
        entry = entry_for(kept, user_profiles)
        if entry is None:
            return replace(appearance, accent=None)
        colors = dict(kept.colors)
        colors.update({role: entry.profile.color(role) for role in ACCENT_ROLES})
        profile = kept.with_changes(colors=colors)
    return replace(appearance, profile=_border_follows(kept, profile), accent=accent)


def with_text_size(appearance: Appearance, size: float) -> Appearance:
    """Set the interface size; the monospace font keeps its distance from it."""
    typography = appearance.typography
    delta = size - typography.interface.size
    if not delta:
        return appearance
    monospace = typography.monospace
    monospace = FontFace(
        monospace.family, min(max(monospace.size + delta, MIN_FONT_SIZE), MAX_FONT_SIZE)
    )
    interface = FontFace(typography.interface.family, size)
    typography = (
        typography.with_face(FontRole.INTERFACE, interface)
        .following_interface()
        .with_face(FontRole.MONOSPACE, monospace)
    )
    return replace(appearance, typography=typography)


def _border_follows(kept: AppearanceProfile, profile: AppearanceProfile) -> AppearanceProfile:
    """Return `profile` with the border of `kept`, recolored if it wore the old accent."""
    border = kept.window_border
    worn = (WindowBorder().color, kept.color(ColorRole.HIGHLIGHT), kept.color(ColorRole.ACCENT_BG))
    if border.color in worn:
        border = replace(border, color=profile.color(ColorRole.HIGHLIGHT))
    return profile.with_changes(window_border=border)


# The settings the command line reads and sets, in the order `set` applies them:
# a theme first, so a scheme or an accent named with it lands on it.
KEYS = (
    "theme",
    "mode",
    "light_intensity",
    "dark_intensity",
    "accent",
    "style",
    "layout",
    "window_buttons",
    "window_button_size",
    "corners",
    "transparency",
    "transparency_window",
    "transparency_headerbar",
    "transparency_sidebar",
    "transparency_menus",
    "outline_color",
    "text_size",
    "text_points",
    "font",
    "document_fonts",
    "monospace_font",
    "monospace_points",
    "smoothing",
    "hinting",
    "subpixel",
    "font_dpi",
    "icons",
    "flatpak",
)
MAX_TRANSPARENCY = MAX_SURFACE_OPACITY - MIN_SURFACE_OPACITY
_TRANSPARENCY = "transparency_"
_POINTS = re.compile(r"[0-9]{1,2}(\.[0-9])?")


@dataclass(frozen=True, slots=True)
class Offered:
    """What `set` can name besides BigStyle's own choices: the person's themes, and what
    is installed."""

    user_profiles: tuple[AppearanceProfile, ...] = ()
    icon_sets: tuple[str, ...] = ()
    font_families: tuple[str, ...] = ()


def transparency(appearance: Appearance) -> int:
    """Return how far the most transparent part lets the desktop through, in percent."""
    opacity = appearance.profile.surface_opacity
    return MAX_SURFACE_OPACITY - min(opacity.to_dict().values())


def describe(appearance: Appearance) -> dict[str, object]:
    """Return every key the command line sets, plus the accent color in use."""
    profile, depth, typography = appearance.profile, appearance.depth, appearance.typography
    highlight = profile.color(ColorRole.HIGHLIGHT)
    if appearance.accent is None:
        accent = "theme"
    else:
        # `set` takes such a color as `accent_color` spells it; "custom" differs
        # from "theme", so `set accent=theme` gives the theme's own back.
        accent = next((name for name, color in ACCENTS if color == appearance.accent), "custom")
    border = profile.window_border.color
    dpi = typography.rendering.force_dpi
    return {
        "theme": profile.name,
        "mode": profile.variant.value,
        "light_intensity": depth.light_intensity.value,
        "dark_intensity": depth.dark_intensity.value,
        "accent": accent,
        "accent_color": highlight,
        "style": depth.look.value,
        "layout": depth.layout.value,
        "window_buttons": depth.button_shape.value,
        "window_button_size": depth.button_size.value,
        "corners": CORNER_STEPS[nearest_step(CORNER_STEPS, profile.corner_radius)].label,
        "transparency": transparency(appearance),
        **{
            f"{_TRANSPARENCY}{surface}": MAX_SURFACE_OPACITY - opacity
            for surface, opacity in profile.surface_opacity.to_dict().items()
        },
        "outline_color": "accent" if border == highlight else border,
        "text_size": TEXT_SIZE_STEPS[
            nearest_step(TEXT_SIZE_STEPS, typography.interface.size)
        ].label,
        "text_points": typography.interface.size,
        "font": typography.interface.family,
        "document_fonts": typography.document_families,
        "monospace_font": typography.monospace.family,
        "monospace_points": typography.monospace.size,
        "smoothing": typography.rendering.antialias,
        "hinting": typography.rendering.hint_style.value,
        "subpixel": typography.rendering.subpixel.value,
        "font_dpi": "screen" if dpi == FONT_DPI_UNSET else dpi,
        "icons": appearance.icon_set,
        "flatpak": appearance.flatpak.gtk_theme or appearance.flatpak.qt_colors,
    }


def default_values() -> dict[str, object]:
    """Return what each key holds on a new desktop, for the keys with a value of their own.

    A theme, its scheme and the icons come from the system's settings.
    """
    appearance = Appearance(
        AppearanceProfile.defaults(ThemeVariant.LIGHT),
        DepthPreferences.defaults(),
        Typography.defaults(),
        FlatpakAccess.defaults(),
        "",
    )
    values = describe(appearance)
    for key in ("theme", "mode", "accent_color", "icons"):
        del values[key]
    return values


def _choice(key: str, text: str, choices: tuple[str, ...]) -> str:
    if text not in choices:
        raise ValueError(f"{key} must be one of {', '.join(choices)}: {text!r}")
    return text


_CHOICES: dict[str, tuple[str, ...]] = {
    "mode": tuple(variant.value for variant in ThemeVariant),
    "light_intensity": tuple(intensity.value for intensity in Intensity),
    "dark_intensity": tuple(intensity.value for intensity in Intensity),
    "style": tuple(look.value for look in Look),
    "layout": tuple(layout.value for layout in Layout),
    "window_buttons": tuple(shape.value for shape in ButtonShape),
    "window_button_size": tuple(size.value for size in ButtonSize),
    "corners": tuple(step.label for step in CORNER_STEPS),
    "text_size": tuple(step.label for step in TEXT_SIZE_STEPS),
    "document_fonts": ("true", "false"),
    "smoothing": ("true", "false"),
    "hinting": tuple(hint.value for hint in HintStyle),
    "subpixel": tuple(order.value for order in SubpixelOrder),
    "flatpak": ("true", "false"),
}


def _whole(key: str, text: str, lowest: int, highest: int, other: str = "") -> int:
    if not (text.isascii() and text.isdigit() and lowest <= int(text) <= highest):
        raise ValueError(
            f"{key} must be a whole number from {lowest} to {highest}{other}: {text!r}"
        )
    return int(text)


def _named_theme(name: str, offered: Offered) -> ProfileEntry | None:
    return next(
        (
            entry
            for entry in all_profile_entries(offered.user_profiles)
            if entry.profile.name.casefold() == name.casefold()
        ),
        None,
    )


def _parsed(key: str, text: str, offered: Offered) -> str | float:
    """Return `text` as `describe` spells the value, or raise ValueError."""
    if key.startswith("transparency"):
        return _whole(key, text, 0, MAX_TRANSPARENCY)
    if key in ("text_points", "monospace_points"):
        points = float(text) if _POINTS.fullmatch(text) else 0.0
        if not MIN_FONT_SIZE <= points <= MAX_FONT_SIZE:
            raise ValueError(
                f"{key} must be from {MIN_FONT_SIZE} to {MAX_FONT_SIZE}, in tenths: {text!r}"
            )
        return points
    if key == "font_dpi":
        if text == "screen":
            return text
        return _whole(key, text, MIN_FONT_DPI, MAX_FONT_DPI, " or screen")
    if key in ("font", "monospace_font"):
        if text not in offered.font_families:
            raise ValueError(f"no font named {text!r} is installed")
        return text
    if key == "icons":
        if text not in offered.icon_sets:
            raise ValueError(f"no icon set named {text!r} is installed")
        return text
    if key in ("accent", "outline_color"):
        words = ("theme", *(name for name, _color in ACCENTS)) if key == "accent" else ("accent",)
        if text in words:
            return text
        try:
            return normalize_hex(text)
        except ValueError:
            raise ValueError(
                f"{key} must be one of {', '.join(words)}, or #rrggbb: {text!r}"
            ) from None
    return _choice(key, text, _CHOICES[key])


# big-compositor's outline and shadows: its own settings, which the command
# line changes in its file as it changes blur, apart from the theme.
FRAME_KEYS = tuple(field.name for field in fields(FrameEffects) if field.name != "held")
# Every key `set` takes.
SET_KEYS = (*KEYS, "blur", *FRAME_KEYS)
# A frame key that follows something else while unset, and the word for that.
_FOLLOWING = {"shadow_size_inactive": "same", "shadow_color": "theme"}


def describe_frame(effects: FrameEffects) -> dict[str, object]:
    """Return the outline and shadow keys as the command line prints them."""
    described: dict[str, object] = {}
    for key in FRAME_KEYS:
        value = getattr(effects, key)
        described[key] = _FOLLOWING[key] if value is None else value
    return described


def frame_values(values: Mapping[str, str]) -> dict[str, bool | int | str | None]:
    """Return each outline or shadow key in `values` as `set_frame_effects` takes it.

    None is a key set to follow again. ValueError names the first value that
    does not read.
    """
    parsed: dict[str, bool | int | str | None] = {}
    for key, text in values.items():
        following = _FOLLOWING.get(key)
        if key == "outline_glow":
            parsed[key] = _choice(key, text, ("true", "false")) == "true"
        elif following is not None and text == following:
            parsed[key] = None
        elif key == "shadow_color":
            try:
                parsed[key] = normalize_hex(text)
            except ValueError:
                raise ValueError(f"shadow_color must be #rrggbb or theme: {text!r}") from None
        else:
            lowest, highest = FRAME_EFFECT_RANGES[key]
            if not (
                text.isascii()
                and text.isdigit()
                and len(text) <= len(str(highest))
                and lowest <= int(text) <= highest
            ):
                others = f" or {following}" if following else ""
                raise ValueError(
                    f"{key} must be a whole number from {lowest} to {highest}{others}: {text!r}"
                )
            parsed[key] = int(text)
    return parsed


def spelled(value: object) -> str:
    """Return a value `describe` gives as `set` takes it."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _with_transparency(appearance: Appearance, key: str, level: int) -> Appearance:
    """Set one part's transparency, or every part's for the bare key."""
    opacity = MAX_SURFACE_OPACITY - level
    if key == "transparency":
        surfaces = SurfaceOpacity(opacity, opacity, opacity, opacity)
    else:
        part = key.removeprefix(_TRANSPARENCY)
        surfaces = replace(appearance.profile.surface_opacity, **{part: opacity})
        if surfaces.to_dict()[part] != opacity:
            raise ValueError(
                f"{key} can be at most transparency_window, "
                f"{MAX_SURFACE_OPACITY - surfaces.window}: {level}"
            )
    profile = appearance.profile.with_changes(surface_opacity=surfaces)
    return replace(appearance, profile=profile)


def _with_type(appearance: Appearance, key: str, value: str | float) -> Appearance:
    """Set one of the font keys."""
    typography = appearance.typography
    interface, monospace = typography.interface, typography.monospace
    if key == "text_size":
        size = next(step.value for step in TEXT_SIZE_STEPS if step.label == value)
        return with_text_size(appearance, size)
    if key == "text_points":
        return with_text_size(appearance, float(value))
    if key == "font":
        face = FontFace(str(value), interface.size)
        typography = typography.with_face(FontRole.INTERFACE, face).following_interface()
    elif key == "monospace_font":
        face = FontFace(str(value), monospace.size)
        typography = typography.with_face(FontRole.MONOSPACE, face)
    elif key == "monospace_points":
        face = FontFace(monospace.family, float(value))
        typography = typography.with_face(FontRole.MONOSPACE, face)
    elif key == "document_fonts":
        typography = replace(typography, document_families=value == "true")
    else:
        rendering = typography.rendering
        if key == "smoothing":
            rendering = replace(rendering, antialias=value == "true")
        elif key == "hinting":
            rendering = replace(rendering, hint_style=HintStyle(str(value)))
        elif key == "subpixel":
            rendering = replace(rendering, subpixel=SubpixelOrder(str(value)))
        else:
            dpi = FONT_DPI_UNSET if value == "screen" else int(value)
            rendering = replace(rendering, force_dpi=dpi)
        typography = replace(typography, rendering=rendering)
    return replace(appearance, typography=typography)


def with_values(appearance: Appearance, values: Mapping[str, str], offered: Offered) -> Appearance:
    """Return `appearance` with each key set as the window's control for it sets it.

    A key already at its value changes nothing, so the values `describe`
    returns set back are no change at all. Raises ValueError naming the first
    unknown key or invalid value.
    """
    unknown = sorted(set(values) - set(KEYS))
    if unknown:
        raise ValueError(f"unknown key {unknown[0]!r}; keys are {', '.join(SET_KEYS)}")
    for key in (key for key in KEYS if key in values):
        current = describe(appearance)[key]
        if key == "theme":
            # Worn again under its own name: it may have been edited since.
            entry = _named_theme(values[key], offered)
            if entry is not None:
                appearance = with_theme(appearance, entry)
            elif values[key] != current:
                raise ValueError(f"no theme is named {values[key]!r}")
            continue
        if key == "transparency":
            # It reads as the most transparent part, which the others need not match.
            appearance = _with_transparency(
                appearance, key, _whole(key, values[key], 0, MAX_TRANSPARENCY)
            )
            continue
        if values[key] == spelled(current):
            continue
        value = _parsed(key, values[key], offered)
        if value == current:
            continue
        profile, depth = appearance.profile, appearance.depth
        if key == "mode":
            appearance = with_variant(appearance, ThemeVariant(str(value)), offered.user_profiles)
        elif key in ("light_intensity", "dark_intensity"):
            appearance = with_chosen_intensity(
                appearance,
                ThemeVariant(key.removesuffix("_intensity")),
                Intensity(str(value)),
                offered.user_profiles,
            )
        elif key == "accent":
            color = None if value == "theme" else dict(ACCENTS).get(str(value), str(value))
            appearance = with_chosen_accent(appearance, color, offered.user_profiles)
        elif key == "style":
            appearance = replace(appearance, depth=replace(depth, look=Look(str(value))))
        elif key == "layout":
            appearance = replace(appearance, depth=replace(depth, layout=Layout(str(value))))
        elif key == "window_buttons":
            shape = ButtonShape(str(value))
            appearance = replace(appearance, depth=replace(depth, button_shape=shape))
        elif key == "window_button_size":
            size = ButtonSize(str(value))
            appearance = replace(appearance, depth=replace(depth, button_size=size))
        elif key == "corners":
            radius = next(step.value for step in CORNER_STEPS if step.label == value)
            appearance = replace(appearance, profile=profile.with_changes(corner_radius=radius))
        elif key.startswith("transparency"):
            appearance = _with_transparency(appearance, key, int(value))
        elif key == "outline_color":
            color = profile.color(ColorRole.HIGHLIGHT) if value == "accent" else str(value)
            border = WindowBorder(color)
            appearance = replace(appearance, profile=profile.with_changes(window_border=border))
        elif key == "icons":
            appearance = replace(appearance, icon_set=str(value))
        elif key == "flatpak":
            access = appearance.flatpak.switched(value == "true")
            if value == "true" and not (access.gtk_theme or access.qt_colors):
                raise ValueError(
                    "flatpak cannot be true: your Flatpak permissions refuse "
                    + ", ".join(sorted(access.refused))
                )
            appearance = replace(appearance, flatpak=access)
        else:
            appearance = _with_type(appearance, key, value)
    return appearance


def with_defaults(
    appearance: Appearance, keys: Collection[str], offered: Offered
) -> tuple[Appearance, dict[str, str]]:
    """Return `appearance` with `keys` as a new desktop has them, and why each one left stays.

    The theme is the default one of the scheme in use. The monospace size follows
    the interface's toward its own default, never past it.
    """
    defaults = {"theme": AppearanceProfile.defaults(appearance.profile.variant).name}
    defaults |= {key: spelled(value) for key, value in default_values().items()}
    unknown = sorted(set(keys) - set(defaults))
    if unknown:
        raise ValueError(f"{unknown[0]!r} has no default; keys are {', '.join(defaults)}")
    stock = Typography.defaults()
    kept: dict[str, str] = {}
    for key in (key for key in KEYS if key in keys):
        typography = appearance.typography
        # Corners and the text size read as the nearest step: the value itself is put back.
        if key == "corners":
            radius = AppearanceProfile.defaults(appearance.profile.variant).corner_radius
            profile = appearance.profile.with_changes(corner_radius=radius)
            appearance = replace(appearance, profile=profile)
            continue
        exact = "text_points" if key == "text_size" else key
        try:
            appearance = with_values(appearance, {exact: defaults[exact]}, offered)
        except ValueError as error:
            kept[key] = str(error)
        if key in ("text_size", "text_points"):
            size = typography.monospace.size
            moved = appearance.typography.interface.size - typography.interface.size
            size += sorted((0.0, moved, stock.monospace.size - size))[1]
            face = FontFace(typography.monospace.family, round(size, 1))
            appearance = replace(
                appearance, typography=appearance.typography.with_face(FontRole.MONOSPACE, face)
            )
    return appearance, kept
