"""Which buttons each finish faces, and the button rules every finish shares.

The window buttons' shape and size, the Tonal finish's tint, and the weight of
secondary ink on a hovered menu row and on a column title.
"""

from bigstyle.app_fixes import ITEM_VIEW_HEADER, NAUTILUS_PATH_BUTTON, PATH_BAR
from bigstyle.color_math import mix, resolve_semantic_pair
from bigstyle.depth import (
    WINDOW_BUTTON_SIDE,
    ButtonShape,
    ButtonSize,
    DepthPreferences,
    Look,
    derive_depth_tokens,
    takes_bar_room,
    tonal_button,
)
from bigstyle.model import AppearanceProfile, ColorRole
from bigstyle.palette import HOVER_OVERLAY, dim_opacity, published_roles, reading_opacity
from bigstyle.relief import BAR_ROOM

# Buttons whose color is their meaning keep the relief and lose the face.
ACCENT_BORNE = ":not(.suggested-action):not(.destructive-action):not(.opaque)"


_BARS = ("headerbar", ".toolbar", "toolbar")


# Repeats a term that always matches, to outweigh a resting rule's extra
# `:not(.flat)`; an ancestor element never outweighs a class.
COUNTERWEIGHT = ":not(.osd)"


# The states a face rule is written for.
FACE_STATES = ("", ":hover", ":active", ":checked", ":disabled", ":backdrop")


# GTK 4 popover rows, drawn as a context menu's in every finish. A popover's
# node is a child of the button that opens it, so the bar rules reach them.
_POPOVER_ROWS = ("popover button.flat", "popover menubutton.flat > button")


# Buttons no finish faces, wherever they sit: GTK 4 popover rows, and column
# titles and breadcrumbs, which read as labels.
_UNFACED = (
    *_POPOVER_ROWS,
    "columnview > header > button",
    f"{ITEM_VIEW_HEADER} > button",
    f"{PATH_BAR} button",
)


_GTK3_UNFACED = ("treeview.view header button",)


def state_selectors(selectors: tuple[str, ...], suffixes: tuple[str, ...] = ("",)) -> str:
    return ",\n".join(f"{selector}{suffix}" for selector in selectors for suffix in suffixes)


def neutral_buttons(*, gtk4: bool) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    """Return the filter for a plain button, the buttons a look faces and every bar button.

    A path bar crumb stretches across its well and takes no face; GTK CSS has
    no `:has()` to find it generically. Window buttons are matched by their own
    classes too, since GTK does not always set `.titlebutton`.
    """
    window_button = ":not(.minimize):not(.maximize):not(.close)"
    plain = (
        f":not(.titlebutton){window_button}:not(.circular):not(.osd)"
        f":not({NAUTILUS_PATH_BUTTON}){ACCENT_BORNE}"
    )
    neutral = (
        f"button{plain}:not(.flat)",
        ("dropdown > button" if gtk4 else "combobox button") + plain,
        *(f"{bar} button.flat{plain}" for bar in _BARS),
    )
    chrome = tuple(f"{bar} button{plain}{COUNTERWEIGHT}" for bar in _BARS)
    return plain, neutral, chrome


def flat_buttons(plain: str, *, gtk4: bool) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return the flat menu buttons' inner buttons and the buttons no finish faces.

    libadwaita puts `.flat` on a menu button, not on the button inside it, so
    the resting rule reaches that button. Clearing it outweighs the content
    rules by one element and ties the bar rules, which win by coming later.
    The unfaced buttons outweigh every rule and come last. A GTK 3 popover's
    node is not its button's child, so there only tree view titles stay unfaced.
    """
    if not gtk4:
        return (), tuple(f"{selector}{plain}{COUNTERWEIGHT}" for selector in _GTK3_UNFACED)
    return (f"menubutton.flat > button{plain}",), tuple(
        f"{selector}{plain}{COUNTERWEIGHT}" for selector in _UNFACED
    )


# An integrated window button's width around its glyph, per size.
_INTEGRATED_WIDTH = {ButtonSize.SMALL: 36, ButtonSize.NORMAL: 44, ButtonSize.LARGE: 52}


# The toolkits' own room around a header bar's content: libadwaita's box
# padding (top, outer side, bottom, its last pixel the bar's shade line) and
# adw-gtk3's bar height.
_GTK4_BAR_PADDING = (6, 7, 6)


_GTK3_BAR_HEIGHT = 46


def window_buttons_css(depth: DepthPreferences, *, gtk4: bool, window_radius: int = 0) -> str:
    """Return the window buttons' shape and size, the same in every finish.

    Round and 24 pixels are the toolkits' own, so they add nothing. The glyph
    stays 16 pixels; the disc grows around it. An icon-only button shows its
    shape under the pointer, as a flat button does. An integrated button
    reaches the bar's top and outer edge, its outer corner the window's.
    """
    if depth.button_shape is ButtonShape.INTEGRATED:
        return _integrated_buttons(depth, gtk4=gtk4, window_radius=window_radius)
    disc = "windowcontrols > button > image" if gtk4 else "button.titlebutton"
    side = WINDOW_BUTTON_SIDE[depth.button_size]
    rules = []
    if depth.button_size is not ButtonSize.NORMAL:
        if gtk4:
            rules.append(f"windowcontrols > button {{\n  min-width: {side}px;\n}}")
            rules.append(f"{disc} {{\n  padding: {(side - 16) // 2}px;\n}}")
        else:
            rules.append(f"{disc} {{\n  min-width: {side}px;\n  min-height: {side}px;\n}}")
    if depth.button_shape is not ButtonShape.CIRCLE:
        rules.append(f"{disc} {{\n  border-radius: {side // 4}px;\n}}")
    if depth.button_shape is ButtonShape.ICON:
        rest = (
            "windowcontrols > button:not(:hover):not(:active) > image"
            if gtk4
            else "button.titlebutton:not(:hover):not(:active)"
        )
        rules.append(
            f"{rest} {{\n  background-color: transparent;\n  background-image: none;\n"
            "  box-shadow: none;\n  outline-color: transparent;\n}"
        )
    return "".join(f"\n{rule}\n" for rule in rules)


def _integrated_buttons(depth: DepthPreferences, *, gtk4: bool, window_radius: int) -> str:
    """Return window buttons laid into the bar, flush with its top and outer edge."""
    # GTK 3's header bars take the room raised controls ask for; libadwaita's
    # keep their height.
    room = BAR_ROOM if takes_bar_room(depth) and not gtk4 else 0
    side = (_INTEGRATED_WIDTH[depth.button_size] - 16) // 2
    rest = (
        "background-color: transparent;\n  background-image: none;\n"
        "  box-shadow: none;\n  outline-color: transparent;"
    )
    if gtk4:
        top, outer, bottom = _GTK4_BAR_PADDING
        return f"""
headerbar windowcontrols {{
  border-spacing: 0;
  margin-top: -{top + room}px;
  margin-bottom: -{bottom + room}px;
}}

headerbar windowcontrols.end {{
  margin-right: -{outer}px;
}}

headerbar windowcontrols.start {{
  margin-left: -{outer}px;
}}

headerbar windowcontrols > button {{
  margin: 0;
  padding: 0 {side}px;
  min-width: 16px;
  border-radius: 0;
  {rest}
}}

headerbar windowcontrols > button > image,
headerbar windowcontrols > button:hover > image,
headerbar windowcontrols > button:active > image {{
  padding: 0;
  {rest}
}}

headerbar windowcontrols > button:hover {{
  background-color: color-mix(in srgb, currentColor 10%, transparent);
}}

headerbar windowcontrols > button:active {{
  background-color: color-mix(in srgb, currentColor 18%, transparent);
}}

headerbar windowcontrols.end > button:last-child {{
  border-top-right-radius: {window_radius}px;
}}

headerbar windowcontrols.start > button:first-child {{
  border-top-left-radius: {window_radius}px;
}}
"""
    # GTK 3 shrinks a widget for a negative margin rather than moving it, so
    # the bar gives up its own padding on that side and around its height.
    return f"""
headerbar,
.titlebar:not(headerbar) {{
  padding-top: 0;
  padding-right: 0;
  padding-bottom: 0;
}}

headerbar button.titlebutton,
.titlebar button.titlebutton {{
  min-height: {_GTK3_BAR_HEIGHT + 2 * room}px;
  min-width: 16px;
  margin: 0;
  padding: 0 {side}px;
  border-radius: 0;
  {rest}
}}

headerbar button.titlebutton:hover,
.titlebar button.titlebutton:hover {{
  background-color: alpha(currentColor, 0.10);
}}

headerbar button.titlebutton:active,
.titlebar button.titlebutton:active {{
  background-color: alpha(currentColor, 0.18);
}}

headerbar button.titlebutton:last-child,
.titlebar button.titlebutton:last-child {{
  border-top-right-radius: {window_radius}px;
}}
"""


def tonal_css(profile: AppearanceProfile, depth: DepthPreferences, *, gtk4: bool) -> str:
    """Return the tonal look: buttons, the current tab and a hovered menu item in the accent tint.

    A toggled button takes the accent itself. A button's tint is an image over
    the toolkit's own background, so clearing it gives back the toolkit's
    states.
    """
    if depth.look is not Look.TONAL:
        return ""
    tokens = derive_depth_tokens(profile, depth)
    face = tonal_button(profile, tokens.base_surface)
    label, fill = resolve_semantic_pair(
        profile.color(ColorRole.ACCENT_FG), profile.color(ColorRole.ACCENT_BG)
    )
    plain, neutral, chrome = neutral_buttons(gtk4=gtk4)
    flat_inner, unfaced = flat_buttons(plain, gtk4=gtk4)
    buttons = (*neutral, *chrome)
    # The current tab wears a button's tint; a menu's hovered item takes the
    # same tint over the menu's own plane.
    tab = "tab:selected" if gtk4 else "notebook > header tab:checked"
    menu = tonal_button(profile, profile.color(ColorRole.POPOVER_BG))
    menu_items = "popover.menu modelbutton:hover" if gtk4 else "menu menuitem:hover"
    # Window controls take the bar buttons' tint.
    disc = "windowcontrols > button > image" if gtk4 else "button.titlebutton"
    disc_hover = "windowcontrols > button:hover > image" if gtk4 else "button.titlebutton:hover"
    tint_states = FACE_STATES[:4]

    def tint(color: str) -> str:
        return f"linear-gradient({color}, {color})"

    cleared = "  color: inherit;\n  background-image: none;"
    flat_inner_cleared = (
        f"\n{state_selectors(flat_inner, tint_states)} {{\n{cleared}\n}}\n" if flat_inner else ""
    )
    rows = tuple(f"{row}{plain}{COUNTERWEIGHT}" for row in _POPOVER_ROWS)
    if gtk4:
        unfaced_cleared = f"""
{state_selectors(unfaced, tint_states)} {{
{cleared}
}}

{state_selectors(rows, (":hover",))} {{
  color: {menu.ink};
  background-image: {tint(menu.hover)};
}}
"""
    else:
        # The titles' colors are `column_title_css`'s.
        cleared = state_selectors(unfaced, tint_states)
        unfaced_cleared = f"\n{cleared} {{\n  background-image: none;\n}}\n"

    return f"""{flat_inner_cleared}
{state_selectors(buttons)} {{
  color: {face.ink};
  background-image: {tint(face.rest)};
}}

{state_selectors(buttons, (":hover",))} {{
  background-image: {tint(face.hover)};
}}

{state_selectors(buttons, (":active",))} {{
  background-image: {tint(face.pressed)};
}}

{state_selectors(buttons, (":checked",))} {{
  color: {label};
  background-image: {tint(fill)};
}}

{tab} {{
  color: {face.ink};
  background-color: {face.rest};
}}

{menu_items} {{
  color: {menu.ink};
  background-color: {menu.hover};
}}

{disc} {{
  color: {face.ink};
  background-color: {face.rest};
}}

{disc_hover} {{
  background-color: {face.hover};
}}
{unfaced_cleared}"""


def menu_row_dim_css(
    profile: AppearanceProfile,
    depth: DepthPreferences,
    *,
    gtk4: bool,
    floor: int | None = None,
) -> str:
    """Return the dim for secondary text on a hovered menu row, read on the row's own plane.

    Tonal tints the row; otherwise libadwaita lays its overlay on the menu and
    GTK 3 fills the row with the accent. GTK 4 dims through `--dim-opacity`,
    which the row's children inherit; GTK 3 dims only the accelerator. The
    dim is never lighter than `floor`, by default the planes' own.
    """
    menu_plane = profile.color(ColorRole.POPOVER_BG)
    if depth.look is Look.TONAL:
        tonal = tonal_button(profile, menu_plane)
        ink, plane = tonal.ink, tonal.hover
    elif gtk4:
        ink = profile.color(ColorRole.POPOVER_FG)
        plane = mix(ink, menu_plane, HOVER_OVERLAY)
    else:
        published = published_roles(profile, depth)
        ink, plane = published[ColorRole.ACCENT_FG], published[ColorRole.ACCENT_BG]
    start = dim_opacity(profile, depth) if floor is None else floor
    dim = reading_opacity(((ink, plane),), start)
    if gtk4:
        rows = ",\n".join(f"{row}:hover" for row in ("popover.menu modelbutton", *_POPOVER_ROWS))
        return f"\n{rows} {{\n  --dim-opacity: {dim}%;\n}}\n"
    return f"\nmenuitem:hover accelerator {{\n  color: alpha(currentColor, {dim / 100:.2f});\n}}\n"


# libadwaita fills a hovered column view title with this share of its ink.
_TITLE_HOVER_FILL = 15


def column_title_css(profile: AppearanceProfile, depth: DepthPreferences, *, gtk4: bool) -> str:
    """Return the weights of column titles' ink, read on the planes they lie on.

    A title rests at the dim weight, never under 4.5:1 on the view or, for a
    big-item-view header, on a bar. Hovered it goes half the way to its full
    ink, as the toolkits' 40, 70 and 100 do, and still reads on libadwaita's
    hover fill; pressed it takes the full ink. GTK 4 mixes the ink on the
    title's box, GTK 3 on the button.
    """
    published = published_roles(profile, depth)
    view_ink, view = published[ColorRole.VIEW_FG], published[ColorRole.VIEW_BG]
    planes = [(view_ink, view)]
    if gtk4:
        bar = derive_depth_tokens(profile, depth).tools_surface
        planes.append((published[ColorRole.HEADERBAR_FG], bar))
    rest = reading_opacity(planes, dim_opacity(profile, depth))
    if gtk4:
        planes.append((view_ink, mix(view_ink, view, _TITLE_HOVER_FILL)))
    hover = reading_opacity(planes, (rest + 100) // 2)
    if gtk4:
        titles = ("columnview > header > button", f"{ITEM_VIEW_HEADER} > button")
        colors = {
            "": f"color-mix(in srgb, currentColor {rest}%, transparent)",
            ":hover": f"color-mix(in srgb, currentColor {hover}%, transparent)",
            ":active": "currentColor",
        }
        return "".join(
            f"\n{state_selectors(titles, (f'{suffix} > box',))} {{\n  color: {color};\n}}\n"
            for suffix, color in colors.items()
        )
    # As heavy as the faces they outweigh.
    _, unfaced = flat_buttons(neutral_buttons(gtk4=False)[0], gtk4=False)
    colors = {
        "": f"mix(@view_fg_color, @view_bg_color, {(100 - rest) / 100:.2f})",
        ":hover": f"mix(@view_fg_color, @view_bg_color, {(100 - hover) / 100:.2f})",
        ":active": "@view_fg_color",
    }
    return "".join(
        f"\n{state_selectors(unfaced, (suffix,))} {{\n  color: {color};\n}}\n"
        for suffix, color in colors.items()
    )
