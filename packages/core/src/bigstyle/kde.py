"""Generate deterministic KDE color schemes from BigStyle profiles."""

from bigstyle.color_math import contrast_ratio, legible_text, mix, rgb_to_kde
from bigstyle.depth import (
    DepthPreferences,
    Look,
    derive_depth_tokens,
    elevated_inks,
    is_elevated,
    region_plane_for,
    tonal_button,
)
from bigstyle.keyfile import edit
from bigstyle.layout import panel_tokens
from bigstyle.model import AppearanceProfile, ColorRole

THEME_NAME = "BigStyle"
# The scheme big-qt-theme takes while high contrast is on.
CONTRAST_SCHEME_NAME = f"{THEME_NAME}HighContrast"


def _inactive_foreground(foreground: str, background: str, *also: str) -> str:
    """Dim a foreground for secondary text, stopping where it would fall under 4.5:1.

    Checked on the group's plane and on every other plane the group's text is
    read on. A role already under 4.5:1, such as white on an accent fill, is
    not dimmed.
    """
    planes = (background, *also)
    floor = min(4.5, *(contrast_ratio(foreground, plane) for plane in planes))
    for weight in range(35, 100, 5):
        candidate = mix(foreground, background, weight)
        if all(contrast_ratio(candidate, plane) >= floor for plane in planes):
            return candidate
    return foreground


def _rgb(profile: AppearanceProfile, role: ColorRole) -> str:
    return rgb_to_kde(profile.color(role))


def _alternate_background(foreground: str, background: str) -> str:
    """Return the banding color for alternating rows on one plane."""
    return rgb_to_kde(mix(foreground, background, 4))


# The semantic foregrounds every Plasma color group states, and their roles.
# Links take the accent, as they do in GTK.
_SEMANTIC_FOREGROUNDS: tuple[tuple[str, ColorRole], ...] = (
    ("ForegroundActive", ColorRole.ACCENT),
    ("ForegroundLink", ColorRole.ACCENT),
    ("ForegroundVisited", ColorRole.PURPLE),
    ("ForegroundNegative", ColorRole.RED),
    ("ForegroundNeutral", ColorRole.YELLOW),
    ("ForegroundPositive", ColorRole.GREEN),
)


def _group(
    profile: AppearanceProfile, focus: str, background: str, foreground: str, *also: str
) -> dict[str, str]:
    """Return one complete Plasma color group for a plane and its ink.

    `KColorScheme` fills a missing key from compiled Breeze defaults, so every
    group states every key, and each semantic color is made legible on the
    plane it is read on.
    """
    group = {
        "BackgroundNormal": rgb_to_kde(background),
        "BackgroundAlternate": _alternate_background(foreground, background),
        "ForegroundNormal": rgb_to_kde(foreground),
        "ForegroundInactive": rgb_to_kde(_inactive_foreground(foreground, background, *also)),
    }
    group.update(
        {
            # `also`: the planes Qt draws this group's link and status colors on too.
            key: rgb_to_kde(legible_text(profile.color(role), background, *also))
            for key, role in _SEMANTIC_FOREGROUNDS
        }
    )
    group["DecorationFocus"] = rgb_to_kde(focus)
    group["DecorationHover"] = _rgb(profile, ColorRole.ACCENT_BG)
    return group


def _scheme_config(scheme_name: str) -> dict[str, dict[str, str]]:
    config: dict[str, dict[str, str]] = {}
    config["General"] = {"Name": scheme_name, "ColorScheme": scheme_name}
    config["ColorEffects:Disabled"] = {
        "Color": "56,56,56",
        "ColorAmount": "0",
        "ColorEffect": "0",
        "ContrastAmount": "0.65",
        "ContrastEffect": "1",
        "IntensityAmount": "0.1",
        "IntensityEffect": "2",
    }
    config["ColorEffects:Inactive"] = {
        "ChangeSelectionColor": "false",
        "Enable": "false",
    }
    return config


def _button_colors(profile: AppearanceProfile, depth: DepthPreferences) -> tuple[str, str]:
    """Return a Qt button's face and label.

    In Elevated a Qt control wears the raised face GTK paints, lighter than its
    plane, and the style shapes it; views, selection and every foreground keep
    the profile's own colors.
    """
    tokens = derive_depth_tokens(profile, depth)
    if depth.look is Look.TONAL:
        tonal = tonal_button(profile, tokens.base_surface)
        return tonal.rest, tonal.ink
    if is_elevated(depth):
        return tokens.raised_surface, profile.color(ColorRole.BUTTON_FG)
    return profile.color(ColorRole.BUTTON_BG), profile.color(ColorRole.BUTTON_FG)


def _window_ink(profile: AppearanceProfile, depth: DepthPreferences) -> str:
    if is_elevated(depth):
        return elevated_inks(profile, derive_depth_tokens(profile, depth))[ColorRole.WINDOW_FG]
    return profile.color(ColorRole.WINDOW_FG)


def menu_colors(profile: AppearanceProfile, depth: DepthPreferences) -> tuple[str, str]:
    """Return a Qt menu's text and plane: big-qt-theme paints menus in the button color."""
    return _window_ink(profile, depth), _button_colors(profile, depth)[0]


def generate_kde_scheme(
    profile: AppearanceProfile,
    scheme_name: str = THEME_NAME,
    *,
    depth: DepthPreferences | None = None,
) -> str:
    """Generate a KDE ``.colors`` file from semantic roles."""
    config = _scheme_config(scheme_name)
    effective_depth = depth or DepthPreferences.defaults()
    # The planes GTK paints, so both toolkits agree on them.
    tokens = derive_depth_tokens(profile, effective_depth)
    base = tokens.base_surface
    button_surface, button_ink = _button_colors(profile, effective_depth)
    header_surface = tokens.tools_surface
    backdrop_surface = region_plane_for(
        profile.color(ColorRole.HEADERBAR_BACKDROP),
        base,
        effective_depth,
    )
    # Tooltips and Plasma's complementary areas are an inverted surface.
    inverted = mix(profile.color(ColorRole.VIEW_FG), profile.color(ColorRole.VIEW_BG), 92)
    window_ink = _window_ink(profile, effective_depth)
    # Qt reads a window's text on its sidebar too, and with a layout its tool
    # bars lie on the plane and its views on the cards.
    panels = panel_tokens(profile, effective_depth)
    laid_out = () if panels is None else (panels.plane, panels.sidebar, panels.view)
    sidebar = tokens.sidebar_surface
    # Text fields in both toolkits fill with a tenth of the text over their
    # plane. Qt Quick fields draw their placeholder in the View group's
    # inactive role, on a window's plane as well as on a view.
    window_field = mix(window_ink, base, 10)
    view_field = mix(profile.color(ColorRole.VIEW_FG), profile.color(ColorRole.VIEW_BG), 10)
    on_window = {
        "Colors:Window": (sidebar, window_field, *laid_out),
        "Colors:View": (base, sidebar, window_field, view_field, *laid_out),
        "Colors:Button": (base,),
        "Colors:Header": () if panels is None else (panels.plane,),
    }
    for section, background, foreground in (
        ("Colors:Window", base, window_ink),
        ("Colors:View", profile.color(ColorRole.VIEW_BG), profile.color(ColorRole.VIEW_FG)),
        ("Colors:Button", button_surface, button_ink),
        (
            "Colors:Selection",
            profile.color(ColorRole.ACCENT_BG),
            profile.color(ColorRole.ACCENT_FG),
        ),
        ("Colors:Header", header_surface, profile.color(ColorRole.HEADERBAR_FG)),
        ("Colors:Header][Inactive", backdrop_surface, profile.color(ColorRole.HEADERBAR_FG)),
        ("Colors:Tooltip", inverted, legible_text(profile.color(ColorRole.VIEW_BG), inverted)),
        (
            "Colors:Complementary",
            inverted,
            legible_text(profile.color(ColorRole.VIEW_BG), inverted),
        ),
    ):
        config[section] = _group(
            profile, tokens.focus_ring, background, foreground, *on_window.get(section, ())
        )
    config["WM"] = {
        "activeBackground": rgb_to_kde(header_surface),
        "activeBlend": rgb_to_kde(header_surface),
        "activeForeground": _rgb(profile, ColorRole.HEADERBAR_FG),
        "inactiveBackground": rgb_to_kde(backdrop_surface),
        "inactiveBlend": rgb_to_kde(backdrop_surface),
        "inactiveForeground": _rgb(profile, ColorRole.HEADERBAR_FG),
    }
    return edit("", config)
