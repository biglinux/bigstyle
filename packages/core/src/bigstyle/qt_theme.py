"""The big-qt-theme settings that make Qt applications and KWin decorations match."""

from collections.abc import Mapping
from pathlib import Path

from bigstyle.color_math import mix, rgb_to_kde, shadow_tone
from bigstyle.contrast import high_contrast, high_contrast_edge
from bigstyle.corners import window_radius
from bigstyle.depth import (
    WINDOW_BUTTON_SIDE,
    DepthPreferences,
    Look,
    blowout_proof,
    derive_depth_tokens,
    is_elevated,
    sidebar_surface,
)
from bigstyle.kde import CONTRAST_SCHEME_NAME, menu_colors
from bigstyle.keyfile import Changes
from bigstyle.layout import PanelTokens, panel_tokens
from bigstyle.model import AppearanceProfile, ColorRole
from bigstyle.palette import (
    HOVER_OVERLAY,
    destructive_label,
    dim_opacity,
    edge_opacity,
    reading_opacity,
    sidebar_current_tint,
)
from bigstyle.relief import mould_weights, region_sweep_weights

# big-qt-theme's KWin decoration; KWin names a plugin after its file.
DECORATION_PLUGIN = Path("/usr/lib/qt6/plugins/org.kde.kdecoration3/org.biglinux.big-decoration.so")
# big-qt-theme's Qt platform theme, which reads kdeglobals without Plasma's.
PLATFORM_THEME_PLUGIN = Path("/usr/lib/qt6/plugins/platformthemes/big-platform-theme6.so")


def platform_theme_environment() -> str:
    """Return the session line that hands Qt programs the `big` platform theme, or "".

    Qt selects `big` by itself for BigLinux's desktop names; elsewhere, GNOME
    among them, it needs the variable. A value already set wins, and on
    Plasma's own desktop the plugin declines, so Qt goes on to the KDE theme.
    """
    if not PLATFORM_THEME_PLUGIN.is_file():
        return ""
    return "QT_QPA_PLATFORMTHEME=${QT_QPA_PLATFORMTHEME:-big}\n"


def is_big_on_kwin(environment: Mapping[str, str]) -> bool:
    """Report whether this is BigLinux's session on KWin, where BigStyle picks the decoration.

    bigshell-session names its desktops `big:KDE` when KWin runs it and
    `big-compositor:big` on big-compositor; Plasma is `KDE` alone. Anywhere
    else the decoration is the person's choice.
    """
    names = environment.get("XDG_CURRENT_DESKTOP", "").split(":")
    return "big" in names and "KDE" in names


def decoration_changes(environment: Mapping[str, str]) -> Changes:
    """Return the `kwinrc` keys that make KWin draw big-qt-theme's title bars.

    Empty outside BigLinux's session on KWin and while the plugin is not
    installed. System Settings finds the decoration in use by both keys, and
    names the theme of a plugin without themes after the plugin: `Big`.
    """
    if not is_big_on_kwin(environment) or not DECORATION_PLUGIN.is_file():
        return {}
    return {"org.kde.kdecoration2": {"library": DECORATION_PLUGIN.stem, "theme": "Big"}}


# The Qt style keeps a moulded control's casts inside its own allocation, so
# the GTK casts' reach would grow every button; these fit the room it has.
_QT_MOULD_OFFSET = 2
_QT_MOULD_BLUR = 5


def _depth(profile: AppearanceProfile, depth: DepthPreferences) -> dict[str, str | None]:
    """Return the relief the Qt style paints, resolved for this palette as GTK resolves it."""
    tonal = "true" if depth.look is Look.TONAL else "false"
    if not is_elevated(depth):
        return {"DepthMode": "0", "ButtonTonal": tonal} | dict.fromkeys(_DEPTH_RECIPE_KEYS)
    tokens = derive_depth_tokens(profile, depth)
    recipe = blowout_proof(tokens.recipe)
    sweep_lit, sweep_shade = region_sweep_weights(tokens.tools_surface)
    values = {
        "DepthMode": 1,
        "DepthEdgeLit": "true" if tokens.edge_is_lit else "false",
        "DepthEdgeAlpha": tokens.indicator_edge_alpha,
        "DepthRingAlpha": tokens.indicator_edge_alpha if recipe.ring else 0,
        "DepthHighlightAlpha": min(100, tokens.control_highlight_alpha + recipe.band_lit),
        "DepthShadeAlpha": min(100, tokens.control_near_shadow_alpha + recipe.band_shade),
        "DepthCastAlpha": tokens.control_shadow_alpha,
        "DepthCastOffset": tokens.soft_offset,
        "DepthCastBlur": tokens.soft_blur,
        "DepthCastTone": rgb_to_kde(shadow_tone(tokens.base_surface)),
        "DepthWellTone": rgb_to_kde(tokens.window_inset_surface),
        "DepthFaceLit": recipe.face_lit,
        "DepthFaceShade": recipe.face_shade,
        "DepthGlossStop": recipe.gloss_stop,
        "DepthInsetHighlightAlpha": tokens.inset_highlight_alpha,
        "DepthInsetShadeAlpha": tokens.inset_shadow_alpha,
        "DepthSweepLit": sweep_lit,
        "DepthSweepShade": sweep_shade,
        "DepthFoldAlpha": tokens.frame_fold_alpha,
        "ButtonTonal": tonal,
        "DepthMoulded": "true" if recipe.moulded else "false",
        "DepthMouldLitAlpha": 0,
    }
    if recipe.moulded:
        lit, shade = mould_weights(tokens)
        values |= {
            "DepthMouldLitAlpha": lit,
            "DepthCastAlpha": shade,
            "DepthCastOffset": _QT_MOULD_OFFSET,
            "DepthCastBlur": _QT_MOULD_BLUR,
        }
    return {key: str(value) for key, value in values.items()}


_DEPTH_RECIPE_KEYS = (
    "DepthEdgeLit",
    "DepthEdgeAlpha",
    "DepthRingAlpha",
    "DepthHighlightAlpha",
    "DepthShadeAlpha",
    "DepthCastAlpha",
    "DepthCastOffset",
    "DepthCastBlur",
    "DepthCastTone",
    "DepthWellTone",
    "DepthFaceLit",
    "DepthFaceShade",
    "DepthGlossStop",
    "DepthInsetHighlightAlpha",
    "DepthInsetShadeAlpha",
    "DepthSweepLit",
    "DepthSweepShade",
    "DepthFoldAlpha",
    "DepthMoulded",
    "DepthMouldLitAlpha",
)


_LAYOUT_KEYS = (
    "LayoutPlane",
    "LayoutView",
    "LayoutGap",
    "LayoutRadius",
    "LayoutInnerRadius",
    "LayoutCast",
)


def _layout(panels: PanelTokens | None) -> dict[str, str | None]:
    """Return how the Qt style places sidebar and content.

    The sidebar card itself is `SidebarBackground`.
    """
    if panels is None:
        return {"Layout": "integrated"} | dict.fromkeys(_LAYOUT_KEYS)
    return {
        "Layout": panels.layout.value,
        "LayoutPlane": rgb_to_kde(panels.plane),
        "LayoutView": rgb_to_kde(panels.view),
        "LayoutGap": str(panels.gap),
        "LayoutRadius": str(panels.radius),
        "LayoutInnerRadius": str(panels.inner_radius),
        "LayoutCast": str(panels.cast),
    }


def qt_theme_changes(profile: AppearanceProfile, depth: DepthPreferences) -> Changes:
    """Return the `big-qt-themerc` keys BigStyle sets for this style."""
    opacity = profile.surface_opacity
    # The Qt style paints the sidebar over a translucent window in place of the
    # window's plane, so the alpha is the sidebar's own.
    sidebar = sidebar_surface(profile, depth)
    panels = panel_tokens(profile, depth)
    if panels is not None:
        sidebar = panels.sidebar
    # The style dims a menu's shortcuts by the same weight, on the menu and
    # on a hovered row. It paints the weight as an 8-bit alpha over 8-bit
    # planes, which reads up to a percent lighter, so a percent is kept spare.
    ink, menu = menu_colors(profile, depth)
    menu_rows = ((ink, menu), (ink, mix(ink, menu, HOVER_OVERLAY)))
    dim = min(100, reading_opacity(menu_rows, dim_opacity(profile, depth) - 1) + 1)
    sidebar_fill = rgb_to_kde(sidebar)
    if opacity.sidebar < 100:
        sidebar_fill += f",{round(opacity.sidebar * 255 / 100)}"
    return {
        "Style": {
            "AdwaitaCompactMode": "false",
            "AdwaitaShowIconsOnPushButtons": "false",
            "FrameCornerRadius": "FCR_Custom",
            "FrameCustomCornerRadius": str(profile.corner_radius),
            # GTK gives sidebars a plane of their own in every depth mode.
            "SidebarBackground": sidebar_fill,
            # The current row's accent tint, in percent; see `sidebar_current_css`.
            "SidebarCurrentTint": str(sidebar_current_tint(profile, depth)),
            # Secondary text, the weight GTK's dim labels take, or more where
            # a menu needs it.
            "DimOpacity": str(dim),
            # The color scheme in `color-schemes` taken while high contrast is
            # on, and the weight of the text color its edges are drawn in.
            "HighContrastColorScheme": CONTRAST_SCHEME_NAME,
            "HighContrastEdgeAlpha": str(high_contrast_edge(high_contrast(profile, depth), depth)),
            # The edge GTK's entries take in a flat look, where the fill alone
            # falls under 3:1; Elevated draws them its own.
            "EntryEdgeAlpha": "0" if is_elevated(depth) else str(edge_opacity(profile, depth)),
            # A dialog's destructive answer, tinted as GTK's destructive-action.
            "DestructiveTint": rgb_to_kde(profile.color(ColorRole.DESTRUCTIVE_BG)),
            "DestructiveTintText": rgb_to_kde(destructive_label(profile, depth)),
            # Main windows and dialogs opened after the apply.
            "WindowOpacity": str(opacity.window),
            "MenuOpacity": str(opacity.menus),
            **_depth(profile, depth),
            **_layout(panels),
        },
        "Windeco": {
            # A window is rounder than the controls inside it.
            "WindowCornerRadius": str(window_radius(profile.corner_radius)),
            "BoldTitle": "true",
            # The window buttons, as GTK draws its own.
            "ButtonShape": depth.button_shape.value,
            "ButtonSize": str(WINDOW_BUTTON_SIDE[depth.button_size]),
        },
        # The title bar and the tools area under it.
        "TitleBarOpacity": {
            "TitleBarOpacityActive": str(opacity.headerbar),
            "TitleBarOpacityInactive": str(opacity.headerbar),
            "ApplyOpacityToHeader": "true",
            # The Qt style asks for blur where it lets the desktop through, as
            # the GTK 3 module does; the compositor's switch decides.
            "BlurTransparentTitleBars": "true",
        },
    }
