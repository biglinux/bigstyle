"""Paint depth: the relief tokens and the shadow emitters :mod:`bigstyle.elevated` lays out.

Color is published by :mod:`bigstyle.palette`; this module owns light. No name
in adw-gtk3 or libadwaita carries a shadow, so every relief here is a rule aimed
at a node, competing with the theme's rules on specificity.

* Every ``box-shadow`` in the generated sheet comes from one of the emitters
  below, so the whole window agrees on where the light comes from.
* This layer states no text color: a selection is a foreground/background pair,
  and stating one half makes text disappear (``docs/gtk3-theming-guide.md`` §5).
"""

from bigstyle.color_math import (
    composite,
    contrast_ratio,
    css_rgba,
    darken,
    gtk_alpha,
    is_dark,
    legible_text,
    lighten,
    mix,
    nearest_contrast_edge,
    overlay_weight_for_shift,
    relative_luminance,
    resolve_semantic_pair,
    shadow_tone,
)
from bigstyle.depth import (
    REGION_SWEEP,
    DepthPreferences,
    DepthTokens,
    ReliefRecipe,
    blowout_proof,
    derive_depth_tokens,
    takes_bar_room,
)
from bigstyle.model import TEXT_CONTRAST_FLOOR, AppearanceProfile, ColorRole

SIDEBAR_PLANE = "@bigstyle_depth_sidebar_surface"
# Mirrors AdwaitaMetrics::ButtonCheckedMix in big-qt-theme, so a held-down toggle
# lands on the same face under GTK and under Qt.
CONTROL_CHECKED_MIX = 30
# Cairo's second logical outline row lands one quantized step below the opaque
# source color. This minimal reserve keeps that rendered row at the 3.25:1
# contract without driving dark focus all the way to white.
_TOOLBAR_FOCUS_MINIMUM_CONTRAST = 3.28


def _scrollbar_relief_colors(surface: str, foreground: str) -> tuple[str, str]:
    """Derive opaque edge colors for the GTK-specific scrollbar material."""
    highlight = lighten(surface, 45 if is_dark(surface) else 12)
    shadow = mix(foreground, surface, 34)
    if relative_luminance(shadow) >= relative_luminance(surface):
        shadow = darken(surface, 31)
    return shadow, highlight


def toolbar_focus_color(
    profile: AppearanceProfile,
    tokens: DepthTokens,
) -> str:
    """Return the smallest accent-preserving mix that qualifies every face.

    Public for the settings preview, whose provider is scoped to one widget and
    cannot read the desktop sheet's named colors.
    """
    # An accent-filled face takes its own ring (`accent_focus_color`): a light
    # fill in a dark scheme leaves no tone that clears both it and the bar.
    faces = (
        tokens.tools_surface,
        tokens.tools_raised_surface,
        tokens.tools_inset_surface,
        profile.color(ColorRole.DESTRUCTIVE_BG),
    )
    return _qualifying_focus(tokens.focus_ring, faces)


def content_focus_color(tokens: DepthTokens) -> str:
    """Return the ring of a button on the page: the accent wherever it clears
    3:1 on the window's plane and on the faces it raises.

    A bar's buttons have faces of their own and take `toolbar_focus_color`;
    leaving them out keeps the accent here instead of the darker mix they need.
    """
    faces = (tokens.base_surface, tokens.raised_surface, tokens.hover_surface)
    return _qualifying_focus(tokens.focus_ring, faces)


def _qualifying_focus(candidate: str, faces: tuple[str, ...]) -> str:
    """Return the smallest black or white mix of `candidate` that clears every face."""
    if all(contrast_ratio(candidate, face) >= _TOOLBAR_FOCUS_MINIMUM_CONTRAST for face in faces):
        return candidate

    for weight in range(1, 101):
        passing = [
            adjusted
            for adjusted in (
                mix("#000000", candidate, weight),
                mix("#ffffff", candidate, weight),
            )
            if all(
                contrast_ratio(adjusted, face) >= _TOOLBAR_FOCUS_MINIMUM_CONTRAST for face in faces
            )
        ]
        if passing:
            return max(
                passing,
                key=lambda adjusted: (
                    min(contrast_ratio(adjusted, face) for face in faces),
                    adjusted,
                ),
            )
    return max(
        ("#000000", "#ffffff"),
        key=lambda edge: min(contrast_ratio(edge, face) for face in faces),
    )


def accent_focus_color(profile: AppearanceProfile) -> str:
    """Return the ring on an accent-filled face: its label's tone, at 3:1 on the fill."""
    accent = profile.color(ColorRole.ACCENT_BG)
    hovered = composite(nearest_contrast_edge(accent), accent, 8)
    return legible_text(profile.color(ColorRole.ACCENT_FG), accent, hovered, minimum=3.0)


def card_focus_color(tokens: DepthTokens) -> str:
    """Return the focus ring for a card face: the accent where it clears 3:1.

    A card never wears an accent fill, so the accent usually qualifies; a pale
    accent on a pale card falls back to the edge furthest from the face.
    """
    face = tokens.card_surface
    if contrast_ratio(tokens.focus_ring, face) >= _TOOLBAR_FOCUS_MINIMUM_CONTRAST:
        return tokens.focus_ring
    return nearest_contrast_edge(face)


def depth_defines(
    profile: AppearanceProfile,
    depth: DepthPreferences,
) -> tuple[str, DepthTokens]:
    """Publish the planes, the lines and the two colors light is made of.

    A ``*_surface`` is an opaque plane or face and a line is an opaque tone that
    clears a contrast floor. Light is pure white or black, so a weight written at
    the point of use means what it says.
    """
    tokens = derive_depth_tokens(profile, depth)
    if not tokens.enabled:
        return "", tokens

    # A held-down toggle takes the overlay Qt applies to the same state, eased
    # where the label would fall under 4.5:1 on it; the recess still marks it.
    label = profile.color(ColorRole.BUTTON_FG)
    for weight in range(CONTROL_CHECKED_MIX, 0, -2):
        control_inset_surface = mix(label, tokens.raised_surface, weight)
        if contrast_ratio(label, control_inset_surface) >= TEXT_CONTRAST_FLOOR:
            break
    else:
        control_inset_surface = tokens.raised_surface
    # A tint of the window plane: a near-white button color painted literally
    # leaves a white fringe around rounded GTK 3 controls.
    content_control_surface = composite(tokens.raised_surface, tokens.base_surface, 40)
    scrollbar_surface = mix(profile.color(ColorRole.WINDOW_FG), tokens.base_surface, 12)
    scrollbar_shadow, scrollbar_highlight = _scrollbar_relief_colors(
        scrollbar_surface,
        tokens.base_surface,
    )

    selection_foreground, selection_background = resolve_semantic_pair(
        profile.color(ColorRole.ACCENT_FG),
        profile.color(ColorRole.ACCENT_BG),
    )
    destructive_foreground, _ = resolve_semantic_pair(
        profile.color(ColorRole.ACCENT_FG),
        profile.color(ColorRole.DESTRUCTIVE_BG),
        max_background_mix=0,
    )

    # The shelf and sidebar are painted from these names, so Glass applies here.
    opacity = profile.surface_opacity
    shelf = gtk_alpha(tokens.tools_surface, opacity.headerbar)
    sidebar_plane = gtk_alpha(tokens.sidebar_surface, opacity.sidebar)
    chrome_cap = gtk_alpha(tokens.chrome_cap_surface, opacity.headerbar)
    chrome_command = gtk_alpha(tokens.chrome_command_surface, opacity.headerbar)

    lit = lit_tone(100)
    occluded = occluded_tone(100)
    control_outline = gtk_alpha(tokens.control_outline, tokens.outline_alpha)
    tools_outline = gtk_alpha(tokens.tools_raised_outline, tokens.outline_alpha)
    # A mode that paints no light publishes none.
    light = (
        f"""\
@define-color bigstyle_depth_highlight {lit};
@define-color bigstyle_depth_control_highlight {lit};
@define-color bigstyle_depth_inset_highlight {lit};
@define-color bigstyle_depth_window_inset_highlight {lit};
@define-color bigstyle_depth_tools_inset_highlight {lit};
@define-color bigstyle_depth_sidebar_inset_highlight {lit};
@define-color bigstyle_depth_tools_raised_highlight {lit};
@define-color bigstyle_depth_structural_highlight {lit};
@define-color bigstyle_depth_control_near_shadow {occluded};
@define-color bigstyle_depth_control_contact {occluded};
@define-color bigstyle_depth_control_ambient {occluded};
@define-color bigstyle_depth_control_shadow {occluded};
@define-color bigstyle_depth_inset_shadow {occluded};
@define-color bigstyle_depth_window_inset_shadow {occluded};
@define-color bigstyle_depth_tools_inset_shadow {occluded};
@define-color bigstyle_depth_sidebar_inset_shadow {occluded};
@define-color bigstyle_depth_tools_raised_near_shadow {occluded};
@define-color bigstyle_depth_tools_raised_contact {occluded};
@define-color bigstyle_depth_tools_raised_ambient {occluded};
@define-color bigstyle_depth_structural_near_shadow {occluded};
@define-color bigstyle_depth_structural_contact {occluded};
@define-color bigstyle_depth_chrome_content_contact {occluded};
@define-color bigstyle_depth_region_shadow {occluded};
@define-color bigstyle_depth_ambient_shadow {occluded};
"""
        if _paints_light(tokens)
        else ""
    )
    definitions = f"""\
@define-color bigstyle_depth_base_surface {tokens.base_surface};
@define-color bigstyle_depth_tools_surface {shelf};
@define-color bigstyle_depth_chrome_cap_surface {chrome_cap};
@define-color bigstyle_depth_chrome_command_surface {chrome_command};
@define-color bigstyle_depth_sidebar_surface {sidebar_plane};
@define-color bigstyle_depth_status_surface {tokens.status_surface};
@define-color bigstyle_depth_raised_surface {tokens.raised_surface};
@define-color bigstyle_depth_hover_surface {tokens.hover_surface};
@define-color bigstyle_depth_inset_surface {tokens.inset_surface};
@define-color bigstyle_depth_window_inset_surface {tokens.window_inset_surface};
@define-color bigstyle_depth_tools_raised_surface {tokens.tools_raised_surface};
@define-color bigstyle_depth_tools_hover_surface {tokens.tools_hover_surface};
@define-color bigstyle_depth_tools_inset_surface {tokens.tools_inset_surface};
@define-color bigstyle_depth_sidebar_inset_surface {tokens.sidebar_inset_surface};
@define-color bigstyle_depth_floating_surface {tokens.floating_surface};
@define-color bigstyle_depth_control_inset_surface {control_inset_surface};
@define-color bigstyle_depth_content_control_surface {content_control_surface};
@define-color bigstyle_depth_region_edge {tokens.region_edge};
@define-color bigstyle_depth_separator {tokens.separator};
@define-color bigstyle_depth_control_outline {control_outline};
@define-color bigstyle_depth_tools_raised_outline {tools_outline};
@define-color bigstyle_depth_focus {tokens.focus_ring};
@define-color bigstyle_depth_toolbar_focus {toolbar_focus_color(profile, tokens)};
@define-color bigstyle_depth_content_focus {content_focus_color(tokens)};
@define-color bigstyle_depth_card_focus {card_focus_color(tokens)};
@define-color bigstyle_depth_accent_focus {accent_focus_color(profile)};
@define-color bigstyle_depth_top_content_edge {tokens.top_content_edge};
@define-color bigstyle_depth_sidebar_content_edge {tokens.sidebar_content_edge};
@define-color bigstyle_depth_status_content_edge {tokens.status_content_edge};
@define-color bigstyle_depth_raised_parent_edge {tokens.raised_parent_edge};
@define-color bigstyle_depth_inset_parent_edge {tokens.inset_parent_edge};
@define-color bigstyle_depth_dialog_parent_edge {tokens.dialog_parent_edge};
@define-color bigstyle_depth_popover_parent_edge {tokens.popover_parent_edge};
@define-color bigstyle_depth_selection_bg {selection_background};
@define-color bigstyle_depth_selection_fg {selection_foreground};
@define-color bigstyle_depth_default_action {nearest_contrast_edge(selection_background)};
@define-color bigstyle_depth_destructive_fg {destructive_foreground};
@define-color bigstyle_depth_scrollbar_shadow {scrollbar_shadow};
@define-color bigstyle_depth_scrollbar_highlight {scrollbar_highlight};
{light}"""
    return definitions, tokens


# The reliefs.
#
# Every box-shadow this file emits comes from one of the emitters below. Their
# strengths are resolved in depth.py and arrive here as white and black weights.


# L* the path bar's floor sits below its shelf. Smaller than adw-gtk3's six:
# this fills the whole container, not only the crumbs.
PATH_WELL_DROP = 2.5

# The vertical room depth adds around a bar's controls: a header bar's own
# padding is kept and this is added outside it; a toolbar's is replaced.
BAR_ROOM = 4
TOOLBAR_ROOM = 6
# Pixels the light falls before a frame is just its plane: a header bar's
# height, with the room depth gives it.
REGION_SWEEP_REACH = 44 + 2 * BAR_ROOM
_LIT_TONE = "#ffffff"
_OCCLUDED_TONE = "#000000"


def lit_tone(alpha: int) -> str:
    """Return white at one weight: the only highlight this file paints."""
    return css_rgba(_LIT_TONE, alpha)


def occluded_tone(alpha: int) -> str:
    """Return black at one weight: the bands and walls light is cut by."""
    return css_rgba(_OCCLUDED_TONE, alpha)


def _cast(tokens: DepthTokens, alpha: int) -> str:
    """Return a cast shadow at one weight, in the hue of the window plane."""
    return css_rgba(shadow_tone(tokens.base_surface), alpha)


def resolve_relief(css: str, tokens: DepthTokens) -> str:
    """Substitute the relief placeholders a plain CSS block may carry.

    Public so the settings preview paints the same reliefs as the desktop.
    """
    for name, relief in (
        ("__RAISED__", raised_relief(tokens)),
        ("__RAISED_HOVER__", raised_relief(tokens, hover=True)),
        ("__INSET__", inset_relief(tokens)),
        ("__FLOATING__", floating_relief(tokens)),
        ("__FLOATING_MUTED__", floating_relief(tokens, muted=True)),
        ("__INSET_MUTED__", inset_relief(tokens, muted=True)),
        ("__RAISED_FOCUS__", raised_relief(tokens, focused=True)),
        ("__INSET_FOCUS__", inset_relief(tokens, focused=True)),
        ("__RAISED_MUTED__", raised_relief(tokens, muted=True)),
        ("__REGION_BOTTOM__", region_relief(tokens, edge="bottom")),
        ("__REGION_TOP__", region_relief(tokens, edge="top")),
        ("__REGION_END__", region_relief(tokens, edge="end")),
        ("__REGION_START__", region_relief(tokens, edge="start")),
        ("__REGION_BOTTOM_MUTED__", region_relief(tokens, edge="bottom", muted=True)),
        ("__REGION_TOP_MUTED__", region_relief(tokens, edge="top", muted=True)),
        ("__REGION_END_MUTED__", region_relief(tokens, edge="end", muted=True)),
        ("__REGION_START_MUTED__", region_relief(tokens, edge="start", muted=True)),
    ):
        css = css.replace(name, relief)
    # The reliefs carry edge placeholders too; GTK drops a declaration that
    # still holds one. Literal weights even on GTK 4: the preview's provider
    # cannot see the custom properties the desktop sheet defines.
    for placeholder, resolved in edge_substitutions(tokens, gtk4=False).items():
        css = css.replace(placeholder, resolved)
    return css


# libadwaita's transitions of a button or a field (`$focus_transition` and
# `$button_transition`): a `transition` here replaces its whole list, so the
# focus ring's and the background's are given back with the shadow's.
_EASE = "cubic-bezier(0.25, 0.46, 0.45, 0.94)"
STATE_TRANSITION = ", ".join(
    f"{prop} 200ms {_EASE}"
    for prop in ("outline-color", "outline-width", "outline-offset", "background", "box-shadow")
)


def dome_gradient(tokens: DepthTokens) -> str:
    """Return the fill that makes a small circle read as domed.

    A disc cannot carry bands (see :func:`round_relief`), so its light is all
    in the fill.
    """
    return (
        f"linear-gradient(to bottom, {lit_tone(round(tokens.control_highlight_alpha * 0.8))} 0%, "
        f"{lit_tone(tokens.tools_gradient_alpha // 2)} 50%, "
        f"{occluded_tone(max(3, tokens.control_shadow_alpha // 3))} 100%)"
    )


def universal_face(recipe: ReliefRecipe) -> str:
    """Return a face that holds on any surface, including one an app paints.

    White lifts only a dark plane and black darkens only a light one, so a fill
    holding both ends cannot blow out on either.
    """
    if not recipe.face_lit and not recipe.face_shade:
        return "none"
    recipe = blowout_proof(recipe)
    if recipe.gloss_stop:
        # Two stops at one position draw the gloss line; the lower half starts
        # at its darkest so the line reads as a step, then brightens toward the
        # foot with light thrown back from below.
        stop = recipe.gloss_stop
        return (
            f"linear-gradient(to bottom, {lit_tone(recipe.face_lit)} 0%, "
            f"{lit_tone(max(1, recipe.face_lit // 3))} {stop}%, "
            f"{occluded_tone(recipe.face_shade)} {stop}%, "
            f"{occluded_tone(max(1, recipe.face_shade // 2))} 100%)"
        )
    return (
        f"linear-gradient(to bottom, {lit_tone(recipe.face_lit)} 0%, "
        f"transparent 55%, {occluded_tone(recipe.face_shade)} 100%)"
    )


def faced_image(recipe: ReliefRecipe | None, surface: str) -> str:
    """Return a plain button's face: the recipe's light over an opaque surface.

    Images, not the background color: a bar's buttons override the image and
    keep the toolkit's translucent color over whatever the application paints.
    """
    fill = f"linear-gradient({surface}, {surface})"
    light = universal_face(recipe) if recipe is not None else "none"
    return fill if light == "none" else f"{light}, {fill}"


def _chrome_cast(tokens: DepthTokens) -> str:
    """Return the cast every control on the frame drops, round or square.

    Short: a wide ambient layer under a full-width path bar reads as a slab.
    """
    return f"0 1px 3px {_cast(tokens, tokens.control_shadow_alpha * 2 - 2)}"


def round_relief(tokens: DepthTokens, *, gtk4: bool = True) -> str:
    """Return the relief a circle can wear.

    GTK 3 rounds an inset shadow properly, so a disc takes a square's relief.
    GTK 4 draws an inset shadow on a disc as spokes at the four tangent points,
    so there the disc keeps only an outer cast and takes its curvature from
    the fill.
    """
    if not gtk4:
        return raised_relief(tokens)
    return shadow_value(_chrome_cast(tokens))


def region_sweep_weights(plane: str) -> tuple[int, int]:
    """Return the white and black weights that sweep a frame plane."""
    return (
        overlay_weight_for_shift(_LIT_TONE, plane, REGION_SWEEP),
        overlay_weight_for_shift(_OCCLUDED_TONE, plane, REGION_SWEEP),
    )


def region_sweep(tokens: DepthTokens, *, from_below: bool = False) -> str:
    """Return the light falling across a frame, a few percent of sweep.

    ``from_below`` is for a bar under the content, whose lit edge is its far one.
    """
    top, bottom = region_sweep_weights(tokens.tools_surface)
    if top <= 0 and bottom <= 0:
        return "none"
    # Pixel stops, so a bar and a tall pane of one material fall off alike.
    stops = f"{lit_tone(top)} 0, {occluded_tone(bottom)} {REGION_SWEEP_REACH}px"
    if from_below:
        return f"linear-gradient(to top, {stops})"
    return f"linear-gradient(to bottom, {stops})"


def focus_collar(tone: str = "@bigstyle_depth_toolbar_focus") -> str:
    """Return the focus ring shared by every physical role.

    Two pixels of the tone, the width WCAG's focus appearance asks for, inside
    a faint lit line that parts them from the control's edge; inset, because
    GTK clips an outer shadow to the widget's allocation. The tone clears 3:1
    on the faces it lands on: the accent where it does, else a searched mix.
    """
    return f"inset 0 0 0 1px rgba(255, 255, 255, 0.4),\n              inset 0 0 0 3px {tone}"


def shadow_value(*layers: str) -> str:
    """Join the layers that exist into one box-shadow value.

    ``none`` is only valid as a whole value; inside a list GTK drops the rule.
    """
    present = [layer for layer in layers if layer and layer.strip() != "none"]
    if not present:
        return "none"
    return ",\n              ".join(present)


def _paints_light(tokens: DepthTokens) -> bool:
    """Report whether this configuration paints light at all."""
    return tokens.enabled and bool(tokens.control_highlight_alpha or tokens.control_shadow_alpha)


def raised_relief(
    tokens: DepthTokens,
    *,
    chrome: bool = False,
    hover: bool = False,
    focused: bool = False,
    knob: bool = False,
    muted: bool = False,
    clipped: bool = False,
    ring: bool = True,
    ring_tone: str | None = None,
    round_shape: bool = False,
) -> str:
    """Return an object standing on the plane below it.

    A lit band on top and a shaded one at the foot, a tight contact shadow and a
    wide ambient one whose negative spread keeps it hugging the shape. The ring
    carries the 3:1 boundary.
    """
    if not _paints_light(tokens):
        return "none"
    if tokens.recipe.moulded:
        return shadow_value(
            focus_collar() if focused else "",
            moulded_casts(tokens, knob=knob, hover=hover, muted=muted, bar=clipped),
        )
    if hover:
        highlight, edge, contact = (
            tokens.hover_highlight_alpha,
            tokens.hover_near_shadow_alpha,
            tokens.hover_shadow_alpha,
        )
        offset, blur = tokens.hover_offset, tokens.hover_blur
    elif chrome:
        highlight, edge, contact = (
            tokens.tools_highlight_alpha,
            tokens.tools_near_shadow_alpha,
            tokens.tools_shadow_alpha,
        )
        offset, blur = tokens.soft_offset, tokens.soft_blur
    else:
        highlight, edge, contact = (
            tokens.control_highlight_alpha,
            tokens.control_near_shadow_alpha,
            tokens.control_shadow_alpha,
        )
        offset, blur = tokens.soft_offset, tokens.soft_blur
    if knob:
        # A sixteen pixel indicator is narrower than the resting cast.
        offset, blur = 1, 1
    if muted:
        highlight, edge, contact = (weight // 2 for weight in (highlight, edge, contact))
    # A style with no face shows its weight in the bands.
    highlight = min(100, highlight + tokens.recipe.band_lit)
    edge = min(100, edge + tokens.recipe.band_shade)
    bands = (f"inset 0 1px 0 {lit_tone(highlight)}", f"inset 0 -1px 0 {occluded_tone(edge)}")
    if clipped:
        # A menu or split button clips its child's outward casts; the child
        # keeps its ring and bands.
        return shadow_value(
            focus_collar() if focused else "",
            _identifying_ring(tokens, muted=muted, round_shape=round_shape, tone=ring_tone)
            if ring and tokens.recipe.ring
            else "",
            *bands,
            _chrome_cast(tokens),
        )
    return shadow_value(
        focus_collar() if focused else "",
        _identifying_ring(tokens, muted=muted, round_shape=round_shape, tone=ring_tone)
        if ring and tokens.recipe.ring
        else "",
        *bands,
        f"0 {offset}px {max(1, offset)}px {_cast(tokens, max(2, contact // 3))}",
        f"0 {offset + 1}px {blur + 4}px -1px {_cast(tokens, contact)}",
    )


# A moulded control's casts: how far each falls from the face and how soft it is.
MOULD_OFFSET = 3
MOULD_BLUR = 6
# On a bar, where buttons sit four pixels apart.
_BAR_MOULD_OFFSET = 2
_BAR_MOULD_BLUR = 4


def mould_weights(tokens: DepthTokens) -> tuple[int, int]:
    """Return the lit and the shaded cast's weights, in percent.

    White barely shows on a light plane and black on a dark one, so each regime
    leans on the cast that does.
    """
    return (14, 60) if tokens.edge_is_lit else (100, 36)


def moulded_casts(
    tokens: DepthTokens,
    *,
    knob: bool = False,
    hover: bool = False,
    inset: bool = False,
    muted: bool = False,
    bar: bool = False,
) -> str:
    """Return the two casts that lift a control out of its plane, or carve it in."""
    lit, shade = mould_weights(tokens)
    if muted:
        lit, shade = lit // 2, shade // 2
    if knob:
        offset, blur = 1, 2
    elif bar:
        offset, blur = _BAR_MOULD_OFFSET, _BAR_MOULD_BLUR
    else:
        offset, blur = MOULD_OFFSET, MOULD_BLUR
    if hover:
        shade = min(100, shade + 6)
    if inset:
        return shadow_value(
            f"inset {offset}px {offset}px {blur}px {_cast(tokens, shade)}",
            f"inset -{offset}px -{offset}px {blur}px {lit_tone(lit)}",
        )
    return shadow_value(
        f"-{offset}px -{offset}px {blur}px {lit_tone(lit)}",
        f"{offset}px {offset}px {blur + 1}px {_cast(tokens, shade)}",
    )


def inset_relief(
    tokens: DepthTokens,
    *,
    chrome: bool = False,
    pressed: bool = False,
    focused: bool = False,
    muted: bool = False,
    ring: bool = True,
    round_shape: bool = False,
) -> str:
    """Return a cavity cut into its plane.

    The light falls on the upper wall, so the shade is at the top and the lit
    lip at the bottom. An inset shadow's positive offset leaves its band at the
    top. Each edge is a hard band plus a softer falloff.
    """
    if not _paints_light(tokens):
        return "none"
    if tokens.recipe.moulded and pressed:
        return shadow_value(focus_collar() if focused else "", moulded_casts(tokens, inset=True))
    highlight = tokens.tools_inset_highlight_alpha if chrome else tokens.inset_highlight_alpha
    shadow = tokens.tools_inset_shadow_alpha if chrome else tokens.inset_shadow_alpha
    if muted:
        highlight, shadow = highlight // 2, shadow // 2
    # Walls sit two to three pixels deep so they clear the one pixel hairline;
    # pressed is deeper than resting.
    wall, wall_reach, lip, lip_reach = (3, 5, 2, 4) if pressed else (2, 4, 2, 3)
    # The 3:1 identifying cue (SC 1.4.11) is the shaded wall on a light fill and
    # the lit lip on a dark one, where black has no room to darken. A ring on all
    # four sides would read as a drawn frame. A muted field is exempt and keeps
    # a ring instead.
    lit_regime = tokens.edge_is_lit
    identifies = not muted
    wall_weight = tokens.indicator_edge_alpha if identifies and not lit_regime else shadow
    lip_weight = tokens.indicator_edge_alpha if identifies and lit_regime else highlight
    return shadow_value(
        focus_collar() if focused else "",
        _identifying_ring(tokens, muted=muted, round_shape=round_shape)
        if ring and not identifies
        else "",
        f"inset 0 {wall}px 0 {occluded_tone(wall_weight)}",
        f"inset 0 {wall + 1}px {wall_reach}px {occluded_tone(wall_weight // 2)}",
        f"inset 0 -{lip}px 0 {lit_tone(lip_weight)}",
        f"inset 0 -{lip + 1}px {lip_reach}px {lit_tone(lip_weight // 2)}",
    )


def path_well_floor(tokens: DepthTokens) -> str:
    """Return the overlay that sinks a path bar `PATH_WELL_DROP` below its shelf.

    A dark shelf has no room below it, so there the well is made by lightening.
    """
    lit = tokens.edge_is_lit
    overlay = _LIT_TONE if lit else _OCCLUDED_TONE
    weight = min(15, overlay_weight_for_shift(overlay, tokens.tools_surface, PATH_WELL_DROP))
    return lit_tone(weight) if lit else occluded_tone(weight)


def recess_relief(tokens: DepthTokens) -> str:
    """Return the light in a small well: a check box, a radio, a switch trough.

    Blurred shadows only: a gradient that ramps and stops leaves a Mach band, and
    a linear gradient ignores the radius of a pill. The shaded top rim, the
    bounced light inside the lower wall and the lit lip below carry the recess.
    """
    if not _paints_light(tokens):
        return "none"
    # A crevice two pixels deep takes far less than an entry-sized wall.
    contact = min(15, tokens.inset_shadow_alpha)
    return shadow_value(
        # Offset without spread: a spread ring spills at a circle's tangents.
        f"inset 0 1px 0 {_EDGE_TONE_STRONG}",
        f"inset 0 2px 3px {occluded_tone(contact)}",
        f"inset 0 -1px 2px {lit_tone(tokens.inset_highlight_alpha)}",
        f"0 1px 0 {lit_tone(tokens.inset_highlight_alpha)}",
    )


def region_relief(tokens: DepthTokens, *, edge: str = "bottom", muted: bool = False) -> str:
    """Return a frame's fold and the cast it drops on the page.

    ``edge`` names the side the content is on: a header bar occludes downward,
    a bottom bar upward, a sidebar sideways.
    """
    if not _paints_light(tokens):
        return "none"
    reach = tokens.structural_contact_extent
    scale = 2 if muted else 1
    cast = occluded_tone(tokens.region_shadow_alpha // scale)
    sides = {
        "bottom": ("inset 0 -1px", f"0 {reach}px {reach * 2}px"),
        # A bar below the content receives the junction; it casts nothing.
        "top": ("inset 0 1px", ""),
        "end": ("inset -1px 0", f"{reach}px 0 {reach * 2}px"),
        "start": ("inset 1px 0", f"-{reach}px 0 {reach * 2}px"),
    }
    line, throw = sides[edge]
    # The tone step between the planes separates them; the fold is light, since
    # an opaque grey line on a tinted plane reads as a drawn rule.
    edge_tone = lit_tone if tokens.edge_is_lit else occluded_tone
    wall = tokens.frame_fold_alpha // scale
    if not throw:
        return shadow_value(f"{line} {edge_tone(wall)}" if wall else "")
    # On the content side, where it starts the cast's falloff.
    first = throw.replace(f"{reach}px", "1px", 1).replace(f"{reach * 2}px", "0")
    return shadow_value(f"{first} {edge_tone(wall)}" if wall else "", f"{throw} {cast}")


def floating_relief(tokens: DepthTokens, *, muted: bool = False) -> str:
    """Return a menu, popover or dialog floating clear of what is under it.

    No bottom band, since nothing touches it: a wide cast for its height and a
    tight one that keeps its outline legible.
    """
    if not _paints_light(tokens):
        return "none"
    scale = 2 if muted else 1
    return shadow_value(
        f"inset 0 1px 0 {lit_tone(tokens.floating_highlight_alpha // scale)}",
        f"0 {tokens.floating_offset}px {tokens.floating_blur}px "
        f"{_cast(tokens, tokens.ambient_shadow_alpha // scale)}",
        f"0 1px 3px {_cast(tokens, tokens.ambient_shadow_alpha // (2 * scale))}",
    )


# A tool bar inside a header bar or inside another tool bar: it lies on the
# outer bar's plane and takes neither its own room nor its own plane.
NESTED_TOOLBARS = tuple(
    f"{outer} {inner}:not(.inline-toolbar):not(.osd)"
    for outer, inner in (
        ("headerbar", ".toolbar"),
        (".toolbar", ".toolbar"),
        ("toolbar", ".toolbar"),
        (".toolbar", "toolbar"),
    )
)
_NESTED_BARS = ",\n".join(("headerbar headerbar", *NESTED_TOOLBARS))

# Raised and tinted controls stand off their bar, and raised ones cast below
# themselves, so a bar sized for flat ones leaves them touching its edges.
BAR_ROOM_CSS = f"""
headerbar {{
  padding-top: {BAR_ROOM}px;
  padding-bottom: {BAR_ROOM}px;
}}

toolbar:not(.inline-toolbar):not(.osd),
.toolbar:not(.inline-toolbar):not(.osd) {{
  padding-top: {TOOLBAR_ROOM}px;
  padding-bottom: {TOOLBAR_ROOM}px;
}}

{_NESTED_BARS} {{
  padding-top: 0;
  padding-bottom: 0;
}}
"""


def bar_room_css(depth: DepthPreferences, *, gtk4: bool) -> str:
    """Return the room bars give their controls, the same in every finish but flat.

    GTK 4 also publishes it for bars a program sizes itself: the room above and
    below a header bar's controls, and a toolbar's padding.
    """
    if not takes_bar_room(depth):
        return ""
    published = (
        f":root {{\n  --bigstyle-bar-room: {BAR_ROOM}px;\n"
        f"  --bigstyle-toolbar-room: {TOOLBAR_ROOM}px;\n}}\n"
        if gtk4
        else ""
    )
    return f"\n{published}{BAR_ROOM_CSS}"


# Edge placeholders, resolved per generation by `edge_substitutions`. GTK 4
# draws them from `currentColor`, which stays legible on a header bar an
# application paints itself; GTK 3 has no custom properties and takes the
# derived weight.
_EDGE_TONE = "@BIGSTYLE_EDGE@"
_EDGE_TONE_MUTED = "@BIGSTYLE_EDGE_MUTED@"
# For an indicator, where the toolkit's 15% border is far below 3:1. 55% of the
# foreground clears 3:1 against the indicator's own fill.
_EDGE_TONE_STRONG = "@BIGSTYLE_EDGE_STRONG@"
# The ambient occlusion of a small well, spread over its whole opening.
AMBIENT_TONE = "@BIGSTYLE_AMBIENT@"
# For a face whose fill is its message: `currentColor` there is the label's
# color, which would lighten a blue button. Darkening reads on any fill.
EDGE_TONE_ON_COLOR = "@BIGSTYLE_EDGE_ON_COLOR@"


def disc_boundary(*, gtk4: bool) -> str:
    """Return the boundary a window control disc carries.

    GTK 4 draws `outline` from the border radius at no geometry cost, where an
    inset ring would spill at a circle's tangents. On GTK 3 the disc's relief
    already carries its ring (see `round_relief`), and `outline` there is only
    the focus ring.
    """
    if not gtk4:
        return ""
    return f"  outline: 1px solid {_identifying_ring_tone()};\n  outline-offset: -1px;"


def _identifying_ring_tone(*, muted: bool = False) -> str:
    """Return the placeholder for the tone a boundary is drawn in."""
    return _EDGE_TONE_MUTED if muted else _EDGE_TONE


def edge_substitutions(tokens: DepthTokens, *, gtk4: bool) -> dict[str, str]:
    """Return what each edge placeholder resolves to in this generation."""
    if gtk4:
        return {
            _EDGE_TONE: "var(--border-color)",
            _EDGE_TONE_MUTED: (
                "color-mix(in srgb, currentColor calc(var(--border-opacity) / 2), transparent)"
            ),
            _EDGE_TONE_STRONG: "color-mix(in srgb, currentColor 55%, transparent)",
            AMBIENT_TONE: "color-mix(in srgb, currentColor 6%, transparent)",
            EDGE_TONE_ON_COLOR: ("color-mix(in srgb, black var(--border-opacity), transparent)"),
        }
    tone = lit_tone if tokens.edge_is_lit else occluded_tone
    return {
        _EDGE_TONE: tone(tokens.indicator_edge_alpha),
        _EDGE_TONE_MUTED: tone(tokens.indicator_edge_alpha // 2),
        # The derived weight already clears 3:1 on the known plane.
        _EDGE_TONE_STRONG: tone(tokens.indicator_edge_alpha),
        AMBIENT_TONE: tone(6),
        EDGE_TONE_ON_COLOR: occluded_tone(tokens.indicator_edge_alpha),
    }


def _identifying_ring(
    tokens: DepthTokens,
    *,
    muted: bool = False,
    round_shape: bool = False,
    tone: str | None = None,
) -> str:
    """Return the full-perimeter edge, at the weight that clears 3:1.

    A layer of the relief: `box-shadow` is one property, so a separate rule
    would replace the bands instead of joining them.
    """
    tone = tone or _identifying_ring_tone(muted=muted)
    # A 1px spread ring marks a circle at its tangents; libadwaita's radio uses 2px.
    width = 2 if round_shape else 1
    return f"inset 0 0 0 {width}px {tone}"
