"""High contrast: the system switch laid over whichever theme is in use.

`org.gnome.desktop.a11y.interface high-contrast` is the one switch; the
settings portal passes it on as `org.freedesktop.appearance contrast`. BigStyle
writes both versions of the style at once, so turning it on or off rewrites
nothing: GTK 4 picks by `prefers-contrast`, the GTK 3 module by the key and
big-qt-theme by the portal.
"""

from bigstyle.color_math import (
    apca_contrast,
    contrast_ratio,
    is_dark,
    legible_text,
    mix,
    mix_toward,
)
from bigstyle.depth import DepthPreferences
from bigstyle.model import TEXT_ON_PLANE, AppearanceProfile, ColorRole, SurfaceOpacity
from bigstyle.palette import BANNER_INK, clears, color_tokens, edge_opacity, text_pairs

# WCAG's enhanced level for text.
HIGH_CONTRAST_TEXT = 7.0
# libadwaita's own high-contrast weights, which the other toolkits take too:
# edges in at least half the text color, secondary text at nine tenths.
HIGH_CONTRAST_BORDER_OPACITY = 50
HIGH_CONTRAST_DIM_OPACITY = 90
HIGH_CONTRAST_FOCUS_WIDTH = 2
# GTK's caret is this share of the line height: twice the stock 0.04. GTK 3's
# high-contrast sheet sets it; GTK 4 takes it from a setting it reads when a
# program starts, so every GTK 4 program wears it.
WIDE_CARET_ASPECT = 0.08

# libadwaita, adw-gtk3 and big-qt-theme fill a resting button or entry with
# this share of its text over the plane, and the text is read on that.
_CONTROL_FILL = 10

# The planes text is read on, and how far, in percent of black or white, they
# step at a time when the text alone cannot reach 7:1.
_PLANES = (
    ColorRole.WINDOW_BG,
    ColorRole.VIEW_BG,
    ColorRole.CARD_BG,
    ColorRole.DIALOG_BG,
    ColorRole.POPOVER_BG,
    ColorRole.SIDEBAR_BG,
    ColorRole.HEADERBAR_BG,
    ColorRole.HEADERBAR_BACKDROP,
    ColorRole.BUTTON_BG,
)
_PLANE_STEP = 4

# libadwaita lays this grey, at this share, over the plane a banner sits on.
_BANNER_GREY = "#7d7d83"
_BANNER_SHARE = 30

# Fills that carry a label: the fill darkens or lightens under its label, which
# is already as far from it as its own color goes.
_LABELLED_FILLS = {ColorRole.ACCENT_FG: ColorRole.ACCENT_BG}


def high_contrast(profile: AppearanceProfile, depth: DepthPreferences) -> AppearanceProfile:
    """Return `profile` with every text at 7:1 on what it is read on.

    Each text walks toward black or white only as far as it must, so the
    theme is still recognizable. Depth paints bars and wells a step off their
    role's plane, so a text is held against every painted plane on its own
    plane's side of mid grey, and against a control's fill on each, which
    darkens as the text does. Where black or white text is still short, the
    planes on that side step away from it together, until they reach black
    or white; a pair still short then stays as close as they allow. Every surface is opaque:
    the ratio holds on the plane alone, not on the desktop seen through it.
    """
    contrasted = profile.with_changes(surface_opacity=SurfaceOpacity())
    while True:
        contrasted = _legible_text(contrasted, depth)
        short = {
            is_dark(plane)
            for text, plane in _read_pairs(contrasted, depth)
            if _weakest(text, plane) < HIGH_CONTRAST_TEXT
        }
        if not short:
            return contrasted
        colors = dict(contrasted.colors)
        for role in _PLANES:
            dark = is_dark(colors[role])
            if dark in short:
                colors[role] = mix("#000000" if dark else "#ffffff", colors[role], _PLANE_STEP)
        if colors == contrasted.colors:
            # The planes are as far as they go: a pair is short on a surface
            # derived from two of them, such as a floating card between a
            # black sidebar and a white window.
            return contrasted
        contrasted = contrasted.with_changes(colors=colors)


def _read_pairs(profile: AppearanceProfile, depth: DepthPreferences) -> list[tuple[str, str]]:
    """Return `text_pairs` and each banner's text with its plane.

    libadwaita's banner over the window and over a sidebar, and BigStyle's
    under a header bar (`CHROME_BANNER`).
    """
    window, sidebar, header = (
        (profile.color(text), profile.color(plane))
        for text, plane in (
            (ColorRole.WINDOW_FG, ColorRole.WINDOW_BG),
            (ColorRole.SIDEBAR_FG, ColorRole.SIDEBAR_BG),
            (ColorRole.HEADERBAR_FG, ColorRole.HEADERBAR_BG),
        )
    )
    return [
        *text_pairs(profile, depth),
        *((ink, mix(_BANNER_GREY, plane, _BANNER_SHARE)) for ink, plane in (window, sidebar)),
        (header[0], mix(header[0], header[1], BANNER_INK)),
    ]


def _control_fill(text: str, plane: str) -> str:
    """Return a resting control's fill under `text`, each channel rounded toward the text."""
    return mix_toward(text, plane, _CONTROL_FILL, text)


def _weakest(text: str, plane: str) -> float:
    """Return the contrast of `text` on `plane` or on a control's fill there, whichever is less."""
    return min(contrast_ratio(text, plane), contrast_ratio(text, _control_fill(text, plane)))


def _legible_text(profile: AppearanceProfile, depth: DepthPreferences) -> AppearanceProfile:
    painted = {plane for _, plane in _read_pairs(profile, depth)}
    colors = dict(profile.colors)
    for text, planes in TEXT_ON_PLANE:
        fill = _LABELLED_FILLS.get(text)
        if fill is not None:
            colors[fill] = legible_text(colors[fill], colors[text], minimum=HIGH_CONTRAST_TEXT)
            continue
        own = [colors[plane] for plane in planes]
        alike = [*own, *(plane for plane in painted if is_dark(plane) == is_dark(own[0]))]
        ink = colors[text]
        # Near mid grey no step clears, and black and white each move the fills
        # the other is judged on: the walk ends where it comes back, and
        # `high_contrast` moves the planes.
        walked = {ink}
        while True:
            fills = [_control_fill(ink, plane) for plane in alike]
            moved = legible_text(ink, *alike, *fills, minimum=HIGH_CONTRAST_TEXT)
            if moved in walked:
                break
            walked.add(moved)
            ink = moved
        colors[text] = ink
    return profile.with_changes(colors=colors)


def high_contrast_edge(profile: AppearanceProfile, depth: DepthPreferences) -> int:
    """Return the weight, in percent, of an edge in the text color under high contrast.

    Half the text, as libadwaita draws it, or more where a tinted plane needs
    more to clear 3:1. `profile` is the high-contrast one.
    """
    return max(HIGH_CONTRAST_BORDER_OPACITY, edge_opacity(profile, depth))


def high_contrast_trough(
    profile: AppearanceProfile, contrasted: AppearanceProfile, depth: DepthPreferences
) -> int:
    """Return the weight of the text an off switch's trough takes under high contrast.

    The high-contrast edge's at least, and heavier until no plane's trough is
    fainter than the one the stock contrast draws at `edge_opacity`.
    """
    stock = edge_opacity(profile, depth)
    pairs = list(zip(text_pairs(profile, depth), text_pairs(contrasted, depth), strict=True))
    for weight in range(high_contrast_edge(contrasted, depth), 101):
        if all(
            contrast_ratio(mix(ink, plane, weight), plane)
            >= contrast_ratio(mix(stock_ink, stock_plane, stock), stock_plane)
            for (stock_ink, stock_plane), (ink, plane) in pairs
        ):
            return weight
    return 100


def role_refusals(roles: dict[str, str], *, more_contrast: bool) -> list[str]:
    """Return each role pair under its WCAG ratio or APCA Lc floor, with what it measures.

    Under more contrast every text clears 7:1, which is also what the calm
    profile asks of text.
    """
    tokens = color_tokens()
    refusals = []
    for pair in tokens["pairs"]:
        text, use = pair["text"], pair["use"]
        floor = tokens["floors"][use]
        ratio = floor["more_contrast_ratio" if more_contrast else "ratio"]
        core = "" if more_contrast or "core" not in floor else f" at {floor['core']}% of its color"
        for surface in pair["on"]:
            ink, plane = roles[text], roles[surface]
            if not clears(ink, plane, use, more_contrast=more_contrast):
                refusals.append(
                    f"{text} {ink} on {surface} {plane}: {contrast_ratio(ink, plane):.2f}:1, "
                    f"Lc {abs(apca_contrast(ink, plane)):.1f} "
                    f"({use} needs {ratio:g}:1{core} and Lc {floor['lc']})"
                )
    return refusals
