"""The appearance BigStyle sets: read from the desktop, and changed one setting at a time.

The window and the command line read the desktop and change it through these
functions, so a choice made in one is the choice the other shows.
"""

from collections.abc import Mapping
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
from bigstyle.typography import MAX_FONT_SIZE, MIN_FONT_SIZE, FontFace, FontRole, Typography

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
    "accent",
    "style",
    "layout",
    "window_buttons",
    "window_button_size",
    "corners",
    "transparency",
    "text_size",
    "icons",
)
MAX_TRANSPARENCY = MAX_SURFACE_OPACITY - MIN_SURFACE_OPACITY


def transparency(appearance: Appearance) -> int:
    """Return how far the most transparent part lets the desktop through, in percent."""
    opacity = appearance.profile.surface_opacity
    return MAX_SURFACE_OPACITY - min(opacity.to_dict().values())


def describe(appearance: Appearance) -> dict[str, object]:
    """Return every key the command line sets, plus the accent color in use."""
    profile = appearance.profile
    if appearance.accent is None:
        accent = "theme"
    else:
        # A color from the chooser has no name `set` takes; "custom" still
        # differs from "theme", so `set accent=theme` gives the theme's own back.
        accent = next((name for name, color in ACCENTS if color == appearance.accent), "custom")
    return {
        "theme": profile.name,
        "mode": profile.variant.value,
        "accent": accent,
        "accent_color": profile.color(ColorRole.HIGHLIGHT),
        "style": appearance.depth.look.value,
        "layout": appearance.depth.layout.value,
        "window_buttons": appearance.depth.button_shape.value,
        "window_button_size": appearance.depth.button_size.value,
        "corners": CORNER_STEPS[nearest_step(CORNER_STEPS, profile.corner_radius)].label,
        "transparency": transparency(appearance),
        "text_size": TEXT_SIZE_STEPS[
            nearest_step(TEXT_SIZE_STEPS, appearance.typography.interface.size)
        ].label,
        "icons": appearance.icon_set,
    }


def _choice(key: str, text: str, choices: tuple[str, ...]) -> str:
    if text not in choices:
        raise ValueError(f"{key} must be one of {', '.join(choices)}: {text!r}")
    return text


def _parsed(
    key: str, text: str, user_profiles: tuple[AppearanceProfile, ...], icon_sets: tuple[str, ...]
) -> str | int:
    """Return `text` as `describe` spells the value, or raise ValueError."""
    if key == "theme":
        for entry in all_profile_entries(user_profiles):
            if entry.profile.name.casefold() == text.casefold():
                return entry.profile.name
        raise ValueError(f"no theme is named {text!r}")
    if key == "transparency":
        if not (text.isascii() and text.isdigit() and int(text) <= MAX_TRANSPARENCY):
            raise ValueError(
                f"transparency must be a whole number from 0 to {MAX_TRANSPARENCY}: {text!r}"
            )
        return int(text)
    if key == "icons":
        if text not in icon_sets:
            raise ValueError(f"no icon set named {text!r} is installed")
        return text
    choices = {
        "mode": tuple(variant.value for variant in ThemeVariant),
        "accent": ("theme", *(name for name, _color in ACCENTS)),
        "style": tuple(look.value for look in Look),
        "layout": tuple(layout.value for layout in Layout),
        "window_buttons": tuple(shape.value for shape in ButtonShape),
        "window_button_size": tuple(size.value for size in ButtonSize),
        "corners": tuple(step.label for step in CORNER_STEPS),
        "text_size": tuple(step.label for step in TEXT_SIZE_STEPS),
    }
    return _choice(key, text, choices[key])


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


def with_values(
    appearance: Appearance,
    values: Mapping[str, str],
    user_profiles: tuple[AppearanceProfile, ...],
    icon_sets: tuple[str, ...],
) -> Appearance:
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
        if values[key] == spelled(current):
            continue
        value = _parsed(key, values[key], user_profiles, icon_sets)
        if value == current:
            continue
        profile, depth = appearance.profile, appearance.depth
        if key == "theme":
            entry = next(
                entry for entry in all_profile_entries(user_profiles) if entry.profile.name == value
            )
            appearance = with_theme(appearance, entry)
        elif key == "mode":
            appearance = with_variant(appearance, ThemeVariant(str(value)), user_profiles)
        elif key == "accent":
            appearance = with_chosen_accent(
                appearance, dict(ACCENTS).get(str(value)), user_profiles
            )
        elif key == "style":
            appearance = replace(appearance, depth=replace(depth, look=Look(str(value))))
        elif key == "layout":
            appearance = replace(appearance, depth=replace(depth, layout=Layout(str(value))))
        elif key == "window_buttons":
            appearance = replace(
                appearance, depth=replace(depth, button_shape=ButtonShape(str(value)))
            )
        elif key == "window_button_size":
            appearance = replace(
                appearance, depth=replace(depth, button_size=ButtonSize(str(value)))
            )
        elif key == "corners":
            radius = next(step.value for step in CORNER_STEPS if step.label == value)
            appearance = replace(appearance, profile=profile.with_changes(corner_radius=radius))
        elif key == "transparency":
            # One level for every part.
            opacity = MAX_SURFACE_OPACITY - int(value)
            profile = profile.with_changes(
                surface_opacity=SurfaceOpacity(opacity, opacity, opacity, opacity)
            )
            appearance = replace(appearance, profile=profile)
        elif key == "text_size":
            size = next(step.value for step in TEXT_SIZE_STEPS if step.label == value)
            appearance = with_text_size(appearance, size)
        elif key == "icons":
            appearance = replace(appearance, icon_set=str(value))
    return appearance
