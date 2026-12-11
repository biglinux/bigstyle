"""Global preferences independent of color profiles: depth, and each scheme's intensity."""

import errno
import os
from bisect import bisect_left
from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Any

from bigstyle.color_math import (
    chroma,
    composite,
    contrast_ratio,
    darken,
    identifying_edge_alpha,
    is_dark,
    legible_text,
    lighten,
    mix,
    nearest_contrast_edge,
    normalize_hex,
    perceptual_lightness,
    shift_lightness,
)
from bigstyle.model import AppearanceProfile, ColorRole, ThemeVariant
from bigstyle.presets import Intensity
from bigstyle.storage import encode_json_document, load_json_object, require_schema

DEPTH_SCHEMA_VERSION = 3
MAX_DEPTH_PREFERENCES_BYTES = 64 * 1024
# L* a frame's sweep moves across its reach.
REGION_SWEEP = 1.0

# The elevation ladder. Palettes sit either near the bottom of the lightness
# range or near the top, and each end has one dead side: white barely lifts a
# light plane and black barely darkens a dark one. So a light plane elevates
# by casting shadow and a dark plane by growing lighter; `_regime` crossfades
# between the two for the rare plane in between.
LADDER_DARK_PLANE = 20.0
LADDER_LIGHT_PLANE = 90.0
# A raised face needs room to grow lighter, so a plane above this L* is
# stepped down before anything stands on it.
PLANE_MAX_LIGHTNESS = 95.0
# A moulded control's light is white: the plane sits lower so it shows.
MOULDED_PLANE_MAX_LIGHTNESS = 91.0
# L* step between the frame (header, sidebar, status bar) and the page.
REGION_PLANE_STEP = 5.0
# Below this chroma a frame plane has no hue of its own and takes the accent's.
REGION_TINT_MAX_CHROMA = 4.0
REGION_TINT_WEIGHT = 8
# WCAG 2.2 SC 1.4.11: a component's identifying boundary clears 3:1.
BOUNDARY_MIN_CONTRAST = 3.0
# The fold between frame and page: the planes already differ in tone, so the
# fold only marks where they meet.
REGION_FOLD_CONTRAST = 2.0
# What `--border-opacity` asks of a boundary the toolkit draws, derived against
# the worst of the planes BigStyle publishes.
TOOLKIT_EDGE_CONTRAST = 3.0
# A decorative separator inside a region is not a component boundary.
SEPARATOR_MIN_CONTRAST = 2.0
# Every relief token is one of these two; its strength is the alpha beside it.
_LIT = "#ffffff"
_OCCLUDED = "#000000"


class Look(StrEnum):
    """How a raised control is drawn; flat paints no material at all."""

    FLAT = "flat"
    #: No relief: a soft tint of the accent fills a button.
    TONAL = "tonal"
    #: A shaded face and a wide, faint cast.
    SOFT = "soft"
    #: The face is its plane, lifted by light from above left and shade below right.
    MOULDED = "moulded"
    #: A gloss over the top half that ends on a hard line.
    GLAZED = "glazed"


class Layout(StrEnum):
    """How a window's regions sit against each other."""

    #: Header and sidebar each a tone of their own, joined to the content.
    INTEGRATED = "integrated"
    #: The sidebar and the content as cards on one plane with the header.
    FLOATING = "floating"
    #: The content is the window's plane; the sidebar floats over it.
    LAYERS = "layers"


class ButtonShape(StrEnum):
    """The shape of a window's minimize, maximize and close buttons."""

    CIRCLE = "circle"
    #: A rounded square.
    SQUARE = "square"
    #: The glyph alone; the shape shows under the pointer.
    ICON = "icon"
    #: Part of the bar: as tall as it, against its top and outer edge, with a
    #: soft fill under the pointer and nothing at rest.
    INTEGRATED = "integrated"


class ButtonSize(StrEnum):
    """How large a window's buttons are."""

    SMALL = "small"
    NORMAL = "normal"
    LARGE = "large"


# A window button's side in logical pixels, its glyph 16 in every size.
WINDOW_BUTTON_SIDE = {ButtonSize.SMALL: 20, ButtonSize.NORMAL: 24, ButtonSize.LARGE: 28}


@dataclass(frozen=True, slots=True)
class ReliefRecipe:
    """What a look asks the raised rung to draw."""

    #: Percent white at the top of the face and percent black at its foot.
    face_lit: int = 12
    face_shade: int = 10
    #: Where the face's light ends, as a percentage of its height; zero is a
    #: smooth falloff.
    gloss_stop: int = 0
    #: Added to the one pixel bands the ladder derived.
    band_lit: int = 0
    band_shade: int = 0
    #: Added to the cast the ladder derived, in pixels and in percent.
    cast_offset: int = 0
    cast_blur: int = 0
    cast_alpha: int = 0
    #: Whether a raised control draws its full-perimeter edge. Without it the
    #: face's light and the cast carry the shape, and the label identifies the
    #: control; fields and indicators keep their own 3:1 cue.
    ring: bool = True
    #: The face takes its plane's color and two casts, lit and shaded, mould it.
    moulded: bool = False


# Each look at one strength: the quiet one keeps a button from reading as an
# entry without the relief outweighing the palette. Every edge keeps the weight
# that clears 3:1 (WCAG 2.2 SC 1.4.11) whatever the look.
_RECIPES: dict[Look, ReliefRecipe] = {
    Look.FLAT: ReliefRecipe(face_lit=0, face_shade=0),
    Look.TONAL: ReliefRecipe(face_lit=0, face_shade=0),
    # Shaded rather than outlined: a gentle light down the face and a wide,
    # faint cast seat the control in its plane.
    Look.SOFT: ReliefRecipe(
        face_lit=10, face_shade=6, band_lit=1, cast_offset=1, cast_blur=6, ring=False
    ),
    # A sheen over a lit face: the lower half dims only enough to show the line.
    Look.MOULDED: ReliefRecipe(face_lit=8, face_shade=8, ring=False, moulded=True),
    Look.GLAZED: ReliefRecipe(face_lit=33, face_shade=8, gloss_stop=40, cast_blur=1),
}


def blowout_proof(recipe: ReliefRecipe) -> ReliefRecipe:
    """Return the style's shape at a highlight no application-painted bar can blow out.

    A header bar may be painted by the application in any color, so chrome
    controls keep the ladder's highlight for a black plane at most.
    """
    lit = relief_for("#000000", "hover").highlight_alpha
    return replace(recipe, face_lit=min(recipe.face_lit, lit))


def relief_recipe(look: Look) -> ReliefRecipe:
    """Return what to draw for a look; flat draws nothing."""
    return _RECIPES[look]


@dataclass(frozen=True, slots=True)
class DepthPreferences:
    """Validated global depth intent shared by every toolkit adapter.

    `look` decides whether controls stand off their plane and how, `layout`
    how the window's regions sit against each other, and the button fields the
    shape and size of a window's minimize, maximize and close buttons.

    The intensities say how light or dark each color scheme's planes sit. The
    theme worn carries its own in its planes; the theme that answers the other
    scheme, for a program that asks for it, is moved to the other.
    """

    look: Look = Look.FLAT
    layout: Layout = Layout.INTEGRATED
    button_shape: ButtonShape = ButtonShape.CIRCLE
    button_size: ButtonSize = ButtonSize.NORMAL
    light_intensity: Intensity = Intensity.NORMAL
    dark_intensity: Intensity = Intensity.NORMAL

    def __post_init__(self) -> None:
        for field, enum in (
            ("look", Look),
            ("layout", Layout),
            ("button_shape", ButtonShape),
            ("button_size", ButtonSize),
            ("light_intensity", Intensity),
            ("dark_intensity", Intensity),
        ):
            value = getattr(self, field)
            if not isinstance(value, enum):
                try:
                    object.__setattr__(self, field, enum(value))
                except ValueError as error:
                    raise ValueError(f"unknown depth {field}: {value!r}") from error

    @classmethod
    def defaults(cls) -> DepthPreferences:
        """Return what a new desktop starts with: flat controls, integrated regions."""
        return cls()

    def intensity(self, variant: ThemeVariant) -> Intensity:
        """Return the intensity `variant` is worn at."""
        return self.light_intensity if variant is ThemeVariant.LIGHT else self.dark_intensity

    def with_scheme_intensity(
        self, variant: ThemeVariant, intensity: Intensity
    ) -> DepthPreferences:
        """Return these preferences with `variant` worn at `intensity`."""
        if variant is ThemeVariant.LIGHT:
            return replace(self, light_intensity=intensity)
        return replace(self, dark_intensity=intensity)

    def to_dict(self) -> dict[str, object]:
        """Return a deterministic JSON-compatible representation."""
        return {
            "schema_version": DEPTH_SCHEMA_VERSION,
            "look": self.look.value,
            "layout": self.layout.value,
            "button_shape": self.button_shape.value,
            "button_size": self.button_size.value,
            "light_intensity": self.light_intensity.value,
            "dark_intensity": self.dark_intensity.value,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> DepthPreferences:
        """Validate one serialized preference document.

        A document without the intensities wears both schemes at normal.
        """
        fields = set(cls().to_dict())
        if not fields - {"light_intensity", "dark_intensity"} <= set(value) <= fields:
            raise ValueError("depth preferences must contain the schema fields and no others")
        if value["schema_version"] != DEPTH_SCHEMA_VERSION:
            raise ValueError(f"unsupported depth preferences schema: {value['schema_version']!r}")
        try:
            return cls(
                look=Look(value["look"]),
                layout=Layout(value["layout"]),
                button_shape=ButtonShape(value["button_shape"]),
                button_size=ButtonSize(value["button_size"]),
                light_intensity=Intensity(value.get("light_intensity", Intensity.NORMAL)),
                dark_intensity=Intensity(value.get("dark_intensity", Intensity.NORMAL)),
            )
        except (TypeError, ValueError) as error:
            raise ValueError(f"invalid depth preferences: {error}") from error


def is_elevated(preferences: DepthPreferences) -> bool:
    """Report whether any material is painted at all."""
    return preferences.look not in (Look.FLAT, Look.TONAL)


def takes_bar_room(preferences: DepthPreferences) -> bool:
    """Report whether bars give their controls room: in every finish but flat."""
    return preferences.look is not Look.FLAT


@dataclass(frozen=True, slots=True)
class DepthTokens:
    """Paint-only colors and strengths derived for toolkit adapters.

    A `*_surface` is an opaque plane or face. Every light token is pure white
    or pure black with its strength in the matching `*_alpha`, so relief lands
    on any palette without bleaching its chroma.
    """

    enabled: bool
    recipe: ReliefRecipe
    paint_top_bar: bool
    # Planes.
    base_surface: str
    tools_surface: str
    chrome_cap_surface: str
    chrome_command_surface: str
    sidebar_surface: str
    status_surface: str
    # Faces, each a rung of the ladder resolved against the plane it sits on.
    raised_surface: str
    hover_surface: str
    inset_surface: str
    window_inset_surface: str
    tools_raised_surface: str
    tools_hover_surface: str
    tools_inset_surface: str
    sidebar_inset_surface: str
    floating_surface: str
    # The theme's card color at the card's step; the profile's own in Flat.
    card_surface: str
    # Light. White and black only; the strength is in the alphas below.
    highlight: str
    region_shadow: str
    # Lines. Opaque tones, because a boundary is a drawn edge and not light.
    region_edge: str
    separator: str
    control_outline: str
    tools_raised_outline: str
    focus_ring: str
    top_content_edge: str
    sidebar_content_edge: str
    status_content_edge: str
    raised_parent_edge: str
    inset_parent_edge: str
    dialog_parent_edge: str
    popover_parent_edge: str
    # Strengths, 0-100.
    separator_alpha: int
    outline_alpha: int
    control_highlight_alpha: int
    control_near_shadow_alpha: int
    control_shadow_alpha: int
    hover_highlight_alpha: int
    hover_near_shadow_alpha: int
    hover_shadow_alpha: int
    inset_highlight_alpha: int
    inset_shadow_alpha: int
    tools_highlight_alpha: int
    tools_near_shadow_alpha: int
    tools_shadow_alpha: int
    tools_inset_highlight_alpha: int
    tools_inset_shadow_alpha: int
    # A round indicator sits on the view and is identified by its whole ring.
    indicator_edge_alpha: int
    region_fold_alpha: int
    frame_fold_alpha: int
    # Which edge identifies a control: the lit top on a dark palette, the
    # shaded foot on a light one.
    edge_is_lit: bool
    tools_gradient_alpha: int
    region_shadow_alpha: int
    ambient_shadow_alpha: int
    floating_highlight_alpha: int
    # Geometry, shared so both toolkits place the same cast at the same distance.
    soft_offset: int
    soft_blur: int
    hover_offset: int
    hover_blur: int
    floating_offset: int
    floating_blur: int
    structural_contact_extent: int


def _raised_face(color: str, amount: int) -> str:
    """Separate a color from itself, for a popover that floats over anything."""
    if amount == 0:
        return color
    lifted = lighten(color, amount)
    lowered = darken(color, amount)
    if contrast_ratio(lifted, color) >= contrast_ratio(lowered, color):
        return lifted
    return lowered


def _regime(plane: str) -> float:
    """Return 0 for the darkest plane a palette can have and 1 for the lightest."""
    span = LADDER_LIGHT_PLANE - LADDER_DARK_PLANE
    return min(1.0, max(0.0, (perceptual_lightness(plane) - LADDER_DARK_PLANE) / span))


def _between(dark: float, light: float, regime: float) -> float:
    return dark + (light - dark) * regime


@dataclass(frozen=True, slots=True)
class Relief:
    """One rung of the ladder, resolved against the plane below it.

    `surface` is the face; the alphas weigh pure white and pure black.
    """

    surface: str
    highlight_alpha: int
    shadow_alpha: int
    contact_alpha: int
    offset: int
    blur: int
    # The edge that identifies the object is the lit top on a dark plane, the
    # shaded foot on a light one.
    edge_is_lit: bool = False
    # The quiet translucent line around the other three sides.
    border_alpha: int = 0
    # A few percent of vertical gradient on the face.
    gradient_alpha: int = 0


# level -> face delta L*, then the alphas of the white top band, the black
# bottom band and the cast below, then the cast's offset and blur, then the
# quiet side border. Each pair is (dark plane, light plane).
_LADDER: dict[str, tuple[tuple[float, float], ...]] = {
    # The frame steps away from the page rather than toward the light.
    "region": ((4.0, -REGION_PLANE_STEP), (10, 55), (0, 0), (6, 10), (2, 4), (8, 8)),
    "raised": ((7.0, 4.0), (10, 70), (28, 10), (40, 14), (1, 2), (12, 10)),
    "hover": ((9.0, 6.0), (12, 78), (30, 12), (46, 18), (2, 4), (14, 12)),
    # A menu or dialog floats clear of everything: no bottom band, only a cast.
    # On Wayland a popover is its own surface and clips anything drawn past its
    # extent, so the cast is short and heavy.
    "floating": ((12.0, 2.0), (8, 40), (0, 0), (44, 34), (3, 10), (10, 8)),
    # A cavity: the band sits on the upper wall.
    "inset": ((-4.0, -3.0), (10, 55), (35, 10), (0, 0), (1, 2), (14, 12)),
}

# A card's face delta L* over the page, as (dark plane, light plane). On a light
# plane the cast lifts the card, and a face any nearer white loses the tint of
# the theme's card color.
CARD_FACE_STEP = (7.0, 2.0)


def _white_weight_for(plane: str, face: str) -> int:
    """Return the weight of white over `plane` that lands on `face`."""
    target = perceptual_lightness(face)

    def lifted(weight: int) -> float:
        return perceptual_lightness(mix(_LIT, plane, weight))

    # White lifts L* as the weight grows: the nearest weight sits beside the first
    # one that reaches the target, and a run of weights giving one tone answers
    # with its first.
    first = bisect_left(range(101), True, key=lambda weight: lifted(weight) >= target)
    best = min(
        (weight for weight in (first - 1, first) if 0 <= weight <= 100),
        key=lambda weight: abs(lifted(weight) - target),
    )
    while best > 0 and lifted(best - 1) == lifted(best):
        best -= 1
    return best


def relief_for(plane: str, level: str) -> Relief:
    """Return one rung of the ladder resolved for the plane it is painted on."""
    face, highlight, shadow, contact, geometry, border = _LADDER[level]
    regime = _regime(plane)
    surface = shift_lightness(plane, _between(*face, regime))
    lit_edge = regime < 0.5
    return Relief(
        surface=surface,
        highlight_alpha=round(_between(*highlight, regime)),
        shadow_alpha=round(_between(*shadow, regime)),
        contact_alpha=round(_between(*contact, regime)),
        offset=round(geometry[0]),
        blur=round(geometry[1]),
        edge_is_lit=lit_edge,
        border_alpha=round(_between(*border, regime)),
        gradient_alpha=_white_weight_for(plane, surface),
    )


def region_plane_for(
    surface: str,
    base: str,
    preferences: DepthPreferences,
) -> str:
    """Return a frame plane at least `REGION_PLANE_STEP` L* away from the page.

    The step goes away from the content and keeps the surface's hue.
    """
    if not is_elevated(preferences):
        return surface
    direction = -1.0 if perceptual_lightness(base) > 50 else 1.0
    gap = (perceptual_lightness(surface) - perceptual_lightness(base)) * direction
    if gap >= REGION_PLANE_STEP:
        return surface
    return shift_lightness(surface, direction * (REGION_PLANE_STEP - gap))


def tinted_region_plane(surface: str, accent: str) -> str:
    """Give a neutral frame plane the accent's hue, at constant lightness."""
    if chroma(surface) >= REGION_TINT_MAX_CHROMA:
        return surface
    target = perceptual_lightness(surface)
    tinted = mix(accent, surface, REGION_TINT_WEIGHT)
    return shift_lightness(tinted, target - perceptual_lightness(tinted))


def plane_with_headroom(
    color: str, preferences: DepthPreferences, foreground: str | None = None
) -> str:
    """Return a plane far enough below white to carry a raised face.

    The step stops where `foreground` would fall under 4.5:1 on it.
    """
    color = normalize_hex(color)
    if not is_elevated(preferences):
        return color
    ceiling = (
        MOULDED_PLANE_MAX_LIGHTNESS
        if relief_recipe(preferences.look).moulded
        else PLANE_MAX_LIGHTNESS
    )
    excess = perceptual_lightness(color) - ceiling
    if excess <= 0:
        return color
    stepped = shift_lightness(color, -excess)
    if foreground is None:
        return stepped
    floor = min(4.5, contrast_ratio(foreground, color))
    return stepped if contrast_ratio(foreground, stepped) >= floor else color


def _shared_boundary(first: str, second: str, seed: str, floor: float) -> str:
    """Return the nearest tone to `seed` that clears `floor` against both planes."""
    away = "#ffffff" if is_dark(first) else "#000000"
    candidate = seed
    for weight in range(0, 101, 2):
        candidate = mix(away, seed, weight)
        if contrast_ratio(candidate, first) >= floor and contrast_ratio(candidate, second) >= floor:
            break
    return candidate


def _focus_for_surfaces(candidate: str, surfaces: tuple[str, ...]) -> str:
    # WCAG 2.2 SC 1.4.11: a focus indicator clears 3:1.
    if all(contrast_ratio(candidate, surface) >= 3.0 for surface in surfaces):
        return candidate
    for amount in range(4, 84, 4):
        for toned_candidate in (lighten(candidate, amount), darken(candidate, amount)):
            if all(contrast_ratio(toned_candidate, surface) >= 3.0 for surface in surfaces):
                return toned_candidate
    # A palette mixing very light and very dark surfaces needs a mid grey.
    fallbacks = (
        "#000000",
        "#ffffff",
        *(f"#{channel:02x}{channel:02x}{channel:02x}" for channel in range(256)),
    )
    return max(
        fallbacks,
        key=lambda color: min(contrast_ratio(color, surface) for surface in surfaces),
    )


def _flat_relief(plane: str) -> Relief:
    return Relief(
        surface=plane, highlight_alpha=0, shadow_alpha=0, contact_alpha=0, offset=0, blur=0
    )


def derive_depth_tokens(
    profile: AppearanceProfile,
    preferences: DepthPreferences,
) -> DepthTokens:
    """Derive every paint token from the window plane, the frame plane and the ladder."""
    elevated = is_elevated(preferences)
    view = profile.color(ColorRole.VIEW_BG)
    accent = profile.color(ColorRole.ACCENT_BG)
    opacity = profile.surface_opacity
    base = plane_with_headroom(
        profile.color(ColorRole.WINDOW_BG), preferences, profile.color(ColorRole.WINDOW_FG)
    )

    def frame_plane(role: ColorRole, surface_opacity: int, *, painted_by_us: bool = True) -> str:
        """Return one region of the frame, stepped away from the page and tinted.

        A bar this mode does not paint reports the color it really has, since
        the controls on it are derived against it.
        """
        painted = composite(profile.color(role), base, surface_opacity)
        if not elevated or not painted_by_us:
            return painted
        return tinted_region_plane(region_plane_for(painted, base, preferences), accent)

    # Only the integrated layout gives the header a tone of its own.
    paint_top_bar = preferences.layout is Layout.INTEGRATED
    tools = frame_plane(ColorRole.HEADERBAR_BG, opacity.headerbar, painted_by_us=paint_top_bar)
    sidebar = frame_plane(ColorRole.SIDEBAR_BG, opacity.sidebar)
    status = tools

    recipe = relief_recipe(preferences.look)

    def rung(plane: str, level: str) -> Relief:
        if not elevated:
            return _flat_relief(plane)
        resolved = relief_for(plane, level)
        if level not in ("raised", "hover"):
            return resolved
        return replace(
            resolved,
            offset=resolved.offset + recipe.cast_offset,
            blur=resolved.blur + recipe.cast_blur,
            contact_alpha=min(100, resolved.contact_alpha + recipe.cast_alpha),
        )

    raised = rung(base, "raised")
    hover = rung(base, "hover")
    if recipe.moulded:
        # A moulded control is made of its plane.
        raised, hover = replace(raised, surface=base), replace(hover, surface=base)
    window_inset = rung(base, "inset")
    view_inset = rung(view, "inset")
    tools_raised = rung(tools, "raised")
    tools_hover = rung(tools, "hover")
    if recipe.moulded:
        tools_raised = replace(tools_raised, surface=tools)
        tools_hover = replace(tools_hover, surface=tools)
    tools_inset = rung(tools, "inset")
    sidebar_inset = rung(sidebar, "inset")
    floating = rung(base, "floating")
    region = rung(base, "region")
    card = profile.color(ColorRole.CARD_BG)
    if elevated:
        step = _between(*CARD_FACE_STEP, _regime(base))
        card = shift_lightness(card, perceptual_lightness(base) + step - perceptual_lightness(card))

    lines = elevated
    separator = (
        nearest_contrast_edge(base, SEPARATOR_MIN_CONTRAST)
        if lines
        else mix(profile.color(ColorRole.WINDOW_FG), base, 18)
    )
    # Where the frame stops and the page starts: the frame's own color walked
    # until it clears 3:1 against both.
    region_edge = (
        _shared_boundary(tools, base, tools, BOUNDARY_MIN_CONTRAST) if lines else separator
    )
    edge_overlay = _LIT if raised.edge_is_lit else _OCCLUDED
    control_outline = edge_overlay if lines else raised.surface
    tools_raised_outline = edge_overlay if lines else tools_raised.surface

    # The planes and cards a layout lays the window out on carry focus too.
    # Imported here: layout reads this module's types.
    from bigstyle.layout import panel_tokens

    panels = panel_tokens(profile, preferences)
    layout_surfaces = () if panels is None else (panels.plane, panels.sidebar, panels.view)
    # The accent walked along its own lightness until it clears the plane: an
    # accent a hair short of 3:1 stays blue rather than turning white.
    focus = _focus_for_surfaces(
        legible_text(accent, base, minimum=3.0),
        (
            base,
            tools,
            sidebar,
            status,
            raised.surface,
            tools_raised.surface,
            view_inset.surface,
            floating.surface,
            card,
            profile.color(ColorRole.DIALOG_BG),
            profile.color(ColorRole.POPOVER_BG),
            *layout_surfaces,
        ),
    )
    fold = identifying_edge_alpha(edge_overlay, tools, REGION_FOLD_CONTRAST)

    return DepthTokens(
        enabled=elevated,
        recipe=recipe,
        paint_top_bar=paint_top_bar,
        base_surface=base,
        tools_surface=tools,
        chrome_cap_surface=tools,
        chrome_command_surface=tools,
        sidebar_surface=sidebar,
        status_surface=status,
        raised_surface=raised.surface,
        hover_surface=hover.surface,
        inset_surface=view_inset.surface,
        window_inset_surface=window_inset.surface,
        tools_raised_surface=tools_raised.surface,
        tools_hover_surface=tools_hover.surface,
        tools_inset_surface=tools_inset.surface,
        sidebar_inset_surface=sidebar_inset.surface,
        floating_surface=floating.surface,
        card_surface=card,
        highlight=_LIT,
        region_shadow=_OCCLUDED,
        region_edge=region_edge,
        separator=separator,
        control_outline=control_outline,
        tools_raised_outline=tools_raised_outline,
        focus_ring=focus,
        top_content_edge=nearest_contrast_edge(view),
        sidebar_content_edge=nearest_contrast_edge(view),
        status_content_edge=nearest_contrast_edge(view),
        raised_parent_edge=nearest_contrast_edge(base),
        inset_parent_edge=nearest_contrast_edge(base),
        dialog_parent_edge=nearest_contrast_edge(base),
        # A popover is separated by its cast, so its outline stays quiet.
        popover_parent_edge=_raised_face(profile.color(ColorRole.POPOVER_BG), 16),
        separator_alpha=100 if lines else 0,
        outline_alpha=raised.border_alpha if lines else 0,
        control_highlight_alpha=raised.highlight_alpha,
        control_near_shadow_alpha=raised.shadow_alpha,
        control_shadow_alpha=raised.contact_alpha,
        hover_highlight_alpha=hover.highlight_alpha,
        hover_near_shadow_alpha=hover.shadow_alpha,
        hover_shadow_alpha=hover.contact_alpha,
        inset_highlight_alpha=view_inset.highlight_alpha,
        inset_shadow_alpha=view_inset.shadow_alpha,
        tools_highlight_alpha=tools_raised.highlight_alpha,
        tools_near_shadow_alpha=tools_raised.shadow_alpha,
        tools_shadow_alpha=tools_raised.contact_alpha,
        tools_inset_highlight_alpha=tools_inset.highlight_alpha,
        tools_inset_shadow_alpha=tools_inset.shadow_alpha,
        indicator_edge_alpha=identifying_edge_alpha(edge_overlay, view),
        region_fold_alpha=fold,
        # A translucent frame shows what lies behind it, where a drawn fold
        # reads as a rule across the desktop; its cast alone marks the edge.
        frame_fold_alpha=0 if min(opacity.headerbar, opacity.sidebar) < 100 else fold,
        edge_is_lit=raised.edge_is_lit,
        tools_gradient_alpha=tools_raised.gradient_alpha,
        region_shadow_alpha=region.contact_alpha,
        ambient_shadow_alpha=floating.contact_alpha,
        floating_highlight_alpha=floating.highlight_alpha,
        soft_offset=raised.offset,
        soft_blur=raised.blur,
        hover_offset=hover.offset,
        hover_blur=hover.blur,
        floating_offset=floating.offset,
        floating_blur=floating.blur,
        structural_contact_extent=region.offset,
    )


def window_surface(profile: AppearanceProfile, preferences: DepthPreferences) -> str:
    """Return the color of the window plane: the mode's base surface when elevated."""
    if is_elevated(preferences):
        return derive_depth_tokens(profile, preferences).base_surface
    return profile.color(ColorRole.WINDOW_BG)


def sidebar_surface(profile: AppearanceProfile, preferences: DepthPreferences) -> str:
    """Return the color of the sidebar plane: the mode's own sidebar when elevated."""
    if is_elevated(preferences):
        return derive_depth_tokens(profile, preferences).sidebar_surface
    return profile.color(ColorRole.SIDEBAR_BG)


def bar_surface(profile: AppearanceProfile, preferences: DepthPreferences) -> str:
    """Return the color of the header bar plane: the mode's tools surface when elevated."""
    if is_elevated(preferences):
        return derive_depth_tokens(profile, preferences).tools_surface
    return profile.color(ColorRole.HEADERBAR_BG)


def elevated_inks(profile: AppearanceProfile, tokens: DepthTokens) -> dict[ColorRole, str]:
    """Return the text colors that stay legible on the planes Elevated moves.

    A selected row is its plane under a tenth of its ink, so the ink clears
    both.
    """
    inks: dict[ColorRole, str] = {}
    window_ink = profile.color(ColorRole.WINDOW_FG)
    inks[ColorRole.WINDOW_FG] = legible_text(
        window_ink, tokens.base_surface, mix(window_ink, tokens.base_surface, 10)
    )
    # The sidebar's sweep moves its plane both ways, and GTK 3 renders a
    # selected row there at about twice its tenth of ink.
    sidebar_ink = profile.color(ColorRole.SIDEBAR_FG)
    selected = mix(sidebar_ink, tokens.sidebar_surface, 20)
    inks[ColorRole.SIDEBAR_FG] = legible_text(
        sidebar_ink,
        *(
            shift_lightness(plane, step)
            for plane in (tokens.sidebar_surface, selected)
            for step in (-REGION_SWEEP, REGION_SWEEP)
        ),
    )
    inks[ColorRole.ACCENT] = legible_text(
        profile.color(ColorRole.ACCENT), tokens.base_surface, profile.color(ColorRole.VIEW_BG)
    )
    return inks


def encode_depth_preferences(preferences: DepthPreferences) -> bytes:
    """Encode validated preferences for transactional publication."""
    return encode_json_document(preferences.to_dict())


def load_depth_preferences(path: Path) -> DepthPreferences:
    """Load bounded global depth preferences."""
    decoded = load_json_object(path, MAX_DEPTH_PREFERENCES_BYTES)
    if decoded is None:
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(path))
    require_schema(path, decoded, DEPTH_SCHEMA_VERSION)
    return DepthPreferences.from_dict(decoded)


# A tonal button's tint of the accent over its plane, in percent: a dark plane
# needs more of it to show the hue.
_TONAL_LIGHT = 16
_TONAL_DARK = 26
# Hover and pressed add this much more of the accent.
_TONAL_STEP = 6


@dataclass(frozen=True, slots=True)
class TonalButton:
    """A tonal button's faces and its label."""

    rest: str
    hover: str
    pressed: str
    ink: str


def tonal_button(profile: AppearanceProfile, plane: str) -> TonalButton:
    """Return a tonal button on `plane`: the accent tinted down, its label the accent darkened."""
    accent = profile.color(ColorRole.ACCENT_BG)
    weight = _TONAL_DARK if is_dark(plane) else _TONAL_LIGHT
    rest, hover, pressed = (
        mix(accent, plane, weight + step) for step in (0, _TONAL_STEP, 2 * _TONAL_STEP)
    )
    ink = legible_text(profile.color(ColorRole.ACCENT), rest, hover, pressed)
    return TonalButton(rest=rest, hover=hover, pressed=pressed, ink=ink)
