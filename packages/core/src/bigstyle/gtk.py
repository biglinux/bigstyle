"""Generate BigStyle's GTK 3 and GTK 4 stylesheets.

Both sit on top of adw-gtk3 (GTK 3) or libadwaita (GTK 4) at the user's
priority. Order matters: a named color resolves where it is read, so the
palette comes first and the depth layer last.
"""

import re
from dataclasses import replace

from bigstyle.accessibility import accessibility_css
from bigstyle.app_fixes import (
    MENUBAR_JOIN,
    NEMO_PLACES_SIDEBAR,
    STATUS_FRAME,
    THUNAR_SHORTCUTS_PANE,
)
from bigstyle.buttons import column_title_css, menu_row_dim_css, tonal_css, window_buttons_css
from bigstyle.compositor import WindowFrame
from bigstyle.contrast import (
    HIGH_CONTRAST_DIM_OPACITY,
    HIGH_CONTRAST_FOCUS_WIDTH,
    WIDE_CARET_ASPECT,
    high_contrast,
    high_contrast_edge,
    high_contrast_trough,
    role_refusals,
)
from bigstyle.corners import adw_gtk3_stylesheet, corners_css, libadwaita_stylesheet, window_radius
from bigstyle.depth import ButtonShape, DepthPreferences, Look
from bigstyle.elevated import depth_css, on_the_mode_plane
from bigstyle.keyfile import text_lines
from bigstyle.layout import panels_css
from bigstyle.model import AppearanceProfile, ThemeVariant
from bigstyle.palette import (
    CHROME_BANNER,
    CLASSIC_TOP_CHROME,
    GTK3_CARD,
    SELECTION,
    defines,
    gtk3_planes_css,
    gtk4_color_variables,
    menus_css,
    role_palette,
    sidebar_current_css,
    window_plane_css,
)
from bigstyle.presets import counterpart
from bigstyle.relief import SIDEBAR_PLANE, bar_room_css
from bigstyle.tokens import reduced_motion_root, token_declarations
from bigstyle.typography import type_scale_css

_DEFAULT_DEPTH = DepthPreferences.defaults()

# The colors libadwaita publishes as custom properties, by their named-color
# spelling. A reference to one of these reads the property instead.
_LIBADWAITA_VARIABLES = frozenset(
    {
        f"{role}_{part}_color"
        for role in ("accent", "destructive", "success", "warning", "error")
        for part in ("bg", "fg")
    }
    | {f"{role}_color" for role in ("accent", "destructive", "success", "warning", "error")}
    | {
        f"{surface}_{part}_color"
        for surface in (
            "window",
            "view",
            "card",
            "dialog",
            "popover",
            "thumbnail",
            "headerbar",
            "sidebar",
            "secondary_sidebar",
            "active_toggle",
            "overview",
        )
        for part in ("bg", "fg")
    }
    | {
        "headerbar_border_color",
        "headerbar_backdrop_color",
        "headerbar_shade_color",
        "headerbar_darker_shade_color",
        "sidebar_backdrop_color",
        "sidebar_border_color",
        "sidebar_shade_color",
        "secondary_sidebar_backdrop_color",
        "secondary_sidebar_border_color",
        "secondary_sidebar_shade_color",
        "card_shade_color",
        "popover_shade_color",
        "shade_color",
        "scrollbar_outline_color",
        "border_color",
    }
    | {
        f"{hue}_{step}"
        for hue in ("blue", "green", "yellow", "orange", "red", "purple", "brown", "light", "dark")
        for step in range(1, 6)
    }
)
_AT_RULES = frozenset({"define-color", "import", "media", "keyframes", "font-face", "supports"})
_DEFINITION = re.compile(
    r"^[ \t]*@define-color[ \t]+([a-z_][a-z0-9_]*)[ \t]+([^;]+);[ \t]*\n?", re.MULTILINE
)
_REFERENCE = re.compile(r"@([a-z_][a-z0-9_-]*)")
_ROOT_BLOCK = re.compile(r"^:root \{\n(.*?)\n\}", re.DOTALL | re.MULTILINE)
_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
# Rules for the stock contrast alone, which high contrast never reads.
_STOCK_CONTRAST = "@media (prefers-contrast: no-preference)"


def _variable(name: str) -> str:
    return "--" + name.replace("_", "-")


def root_declarations(css: str) -> dict[str, str]:
    """Return every custom property `css` sets on `:root`, later ones winning."""
    merged: dict[str, str] = {}
    for block in _ROOT_BLOCK.finditer(css):
        for line in block.group(1).splitlines():
            name, separator, value = line.strip().partition(":")
            if separator and name.startswith("--"):
                merged[name] = value.strip().rstrip(";")
    return merged


def gtk4_as_variables(css: str) -> str:
    """Rewrite named colors as custom properties, for GTK 4 only.

    A named color is resolved once for the whole display; a custom property is
    resolved on the widget, so a `.big-scheme-*` class on one window can
    replace it. libadwaita's own names read the property libadwaita publishes.
    """
    definitions: dict[str, str] = {}

    def keep(match: re.Match[str]) -> str:
        definitions[match.group(1)] = match.group(2).strip()
        return ""

    body = _DEFINITION.sub(keep, css)
    bridged: dict[str, None] = {}

    def read(match: re.Match[str]) -> str:
        name = match.group(1)
        if name in _AT_RULES:
            return match.group(0)
        if name not in definitions and name not in _LIBADWAITA_VARIABLES:
            bridged[name] = None
        return f"var({_variable(name)})"

    values = {name: _REFERENCE.sub(read, value) for name, value in definitions.items()}
    body = _REFERENCE.sub(read, body)
    lines = [f"  {_variable(name)}: @{name};" for name in bridged if name not in values]
    lines += [f"  {_variable(name)}: {value};" for name, value in values.items()]
    if not lines:
        return body
    return ":root {\n" + "\n".join(lines) + "\n}\n" + body


def _role_palettes(
    profile: AppearanceProfile, depth: DepthPreferences
) -> tuple[dict[str, str], dict[str, str], list[str]]:
    """Return the roles of `profile` at normal and more contrast, and the pairs refused."""
    normal = role_palette(profile)
    more = role_palette(high_contrast(profile, depth), more_contrast=True)
    refusals = role_refusals(normal, more_contrast=False) + [
        f"more contrast: {refusal}" for refusal in role_refusals(more, more_contrast=True)
    ]
    return normal, more, refusals


def refused_roles(profile: AppearanceProfile, depth: DepthPreferences) -> list[str]:
    """Return why the GTK 4 sheet of `profile` publishes no color roles, or nothing."""
    return _role_palettes(profile, depth)[2]


def role_declarations(
    profile: AppearanceProfile, depth: DepthPreferences = _DEFAULT_DEPTH
) -> tuple[str, str]:
    """Return the color roles of `profile` as declarations, at normal and at more contrast.

    A palette refused in either contrast publishes no role in both, so no
    variant answers with roles it was not checked for, and says why.
    """
    normal, more, refusals = _role_palettes(profile, depth)
    if refusals:
        comment = _refused(refusals)
        return comment, comment
    return _declared(normal), _declared(more)


def normal_role_declarations(profile: AppearanceProfile) -> str:
    """Return the color roles of `profile` at normal contrast, for a palette known to clear
    at more contrast too: deriving that palette is most of what a sheet costs."""
    normal = role_palette(profile)
    refusals = role_refusals(normal, more_contrast=False)
    return _refused(refusals) if refusals else _declared(normal)


def _declared(roles: dict[str, str]) -> str:
    return "\n".join(f"  --{name}: {color};" for name, color in roles.items())


def _refused(refusals: list[str]) -> str:
    return f"  /* Color roles refused: {'; '.join(refusals)}. */"


def generate_gtk4_css(
    profile: AppearanceProfile,
    depth: DepthPreferences = _DEFAULT_DEPTH,
    roles: str | None = None,
    *,
    more_contrast: bool = False,
) -> str:
    """Generate the GTK 4 stylesheet; `roles` defaults to the normal-contrast role declarations.

    `more_contrast` holds what is derived from the text at high contrast's ratio.
    """
    if roles is None:
        roles = role_declarations(profile, depth)[0]
    css = gtk4_as_variables(
        "".join(
            (
                defines(profile, depth, gtk4=True, more_contrast=more_contrast),
                gtk4_color_variables(
                    profile,
                    depth,
                    f"{roles}\n{token_declarations(profile)}",
                    more_contrast=more_contrast,
                ),
                type_scale_css(),
                accessibility_css(profile, depth, gtk4=True),
                sidebar_current_css(profile, depth, gtk4=True, more_contrast=more_contrast),
                "\n",
                # Translucency stays out of high contrast, which reads on the plane alone.
                _stock_contrast_only(window_plane_css(profile, depth, gtk4=True)),
                _stock_contrast_only(depth_css(profile, depth, gtk4=True)),
                _stock_contrast_only(bar_room_css(depth, gtk4=True)),
                corners_css(libadwaita_stylesheet, profile.corner_radius),
                _stock_contrast_only(menus_css(profile, gtk4=True)),
                _stock_contrast_only(tonal_css(profile, depth, gtk4=True)),
                _stock_contrast_only(menu_row_dim_css(profile, depth, gtk4=True)),
                _stock_contrast_only(column_title_css(profile, depth, gtk4=True)),
                panels_css(profile, depth, gtk4=True),
                CHROME_BANNER,
                window_buttons_css(
                    depth, gtk4=True, window_radius=window_radius(profile.corner_radius)
                ),
                "\n",
            )
        )
    )
    # libadwaita's named colors keep its stock values whatever the properties
    # hold, and many stylesheets still read `@accent_bg_color`. Named colors
    # are resolved once for the display, so a window's own scheme reaches only
    # the properties.
    named = []
    for variable, value in root_declarations(css).items():
        name = variable[2:].replace("-", "_")
        if name in _LIBADWAITA_VARIABLES and "var(" not in value:
            named.append(f"@define-color {name} {value};\n")
    return css + "".join(named)


def _top_level(css: str) -> tuple[list[str], str]:
    """Return the top-level blocks of `css`, each with what precedes it, and the rest."""
    blocks: list[str] = []
    depth = start = 0
    for index, character in enumerate(_COMMENT.sub(lambda m: " " * len(m.group(0)), css)):
        if character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
            if depth == 0:
                blocks.append(css[start : index + 1])
                start = index + 1
    return blocks, css[start:]


def _stock_contrast_only(css: str) -> str:
    """Return `css` with its rules kept to the stock contrast, its properties for both.

    The relief draws controls with shadows of its own, which would hide the
    edges libadwaita draws under high contrast.
    """
    blocks, rest = _top_level(css)
    roots = [block for block in blocks if _COMMENT.sub("", block).strip().startswith(":root {")]
    rules = "".join(block for block in blocks if block not in roots).strip("\n")
    kept = "".join(roots)
    if rules.strip():
        kept += f"\n{_STOCK_CONTRAST} {{\n{rules}\n}}\n"
    return kept + rest


def contrast_layer(normal: str, contrasted: str) -> str:
    """Return what `contrasted` adds over `normal`, to be laid on top of it.

    The custom properties that differ come first, in one `:root`. A changed
    rule may be outranked by a later one, so every rule from the first that
    changed is repeated in its order. Named colors that differ come last,
    where they replace the earlier definitions. Rules kept to the stock
    contrast never apply under the layer, so the two sheets may differ there.
    """

    def compared(css: str) -> tuple[list[str], str]:
        blocks, rest = _top_level(css)
        kept = [
            block
            for block in blocks
            if not _COMMENT.sub("", block).strip().startswith(_STOCK_CONTRAST)
        ]
        return kept, rest

    old_blocks, old_rest = compared(normal)
    new_blocks, new_rest = compared(contrasted)
    if len(old_blocks) != len(new_blocks):
        raise ValueError("the two stylesheets must hold the same rules")
    old_root, new_root = root_declarations(normal), root_declarations(contrasted)
    root = [
        f"  {name}: {value};" for name, value in new_root.items() if old_root.get(name) != value
    ]
    rules = [
        index
        for index, (old, new) in enumerate(zip(old_blocks, new_blocks, strict=True))
        if old != new and not _COMMENT.sub("", new).strip().startswith(":root {")
    ]
    repeated = new_blocks[rules[0] :] if rules else []
    old_lines = set(old_rest.splitlines())
    named = [line for line in new_rest.splitlines() if line.strip() and line not in old_lines]
    parts = [":root {\n" + "\n".join(root) + "\n}\n"] if root else []
    parts += [block.strip("\n") + "\n" for block in repeated]
    parts += [line + "\n" for line in named]
    return "".join(parts)


def generate_gtk4_sheet(
    profile: AppearanceProfile, depth: DepthPreferences = _DEFAULT_DEPTH
) -> str:
    """Return the GTK 4 stylesheet for both color schemes and both contrasts.

    The chosen theme answers its own scheme and its counterpart the other, at
    the intensity `depth` keeps for that scheme, so a program that forces
    light or dark, or a desktop that switches, gets a palette made for it.
    High contrast lays only what it changes over each, since GTK parses a
    block whether it applies or not. GTK evaluates the queries as the scheme
    and the contrast change.
    """
    sheets = {}
    for theme in (profile, counterpart(profile, depth.light_intensity, depth.dark_intensity)):
        roles, more_roles = role_declarations(theme, depth)
        normal = generate_gtk4_css(theme, depth, roles)
        legible = high_contrast(theme, depth)
        contrasted = generate_gtk4_css(legible, depth, more_roles, more_contrast=True)
        # libadwaita draws every high-contrast edge at this weight. Its own 30%
        # off-switch trough would be fainter than the stock contrast's, so the
        # trough takes its own weight, with libadwaita's high-contrast steps.
        edge = high_contrast_edge(legible, depth)
        trough = high_contrast_trough(theme, legible, depth)
        troughs = "".join(
            f"switch:not(:checked){state} {{\n"
            f"  background-color: color-mix(in srgb, currentColor {min(trough + step, 100)}%,"
            " transparent);\n}\n"
            for state, step in (("", 0), (":hover", 10), (":active", 20))
        )
        edges = f":root {{\n  --border-opacity: {edge}%;\n}}\n{troughs}"
        sheets[theme.variant] = normal, contrast_layer(normal, contrasted) + edges
    blocks = [
        f"@media (prefers-color-scheme: {variant.value}) {{\n{sheets[variant][0]}}}\n"
        for variant in (ThemeVariant.LIGHT, ThemeVariant.DARK)
    ]
    blocks += [
        f"@media (prefers-color-scheme: {variant.value}) and (prefers-contrast: more) "
        f"{{\n{sheets[variant][1]}}}\n"
        for variant in (ThemeVariant.LIGHT, ThemeVariant.DARK)
    ]
    # Last, to outrank each scheme's durations.
    blocks.append(f"@media (prefers-reduced-motion: reduce) {{\n{reduced_motion_root()}}}\n")
    return "\n".join(blocks)


def generate_gtk3_css(
    profile: AppearanceProfile,
    depth: DepthPreferences = _DEFAULT_DEPTH,
    *,
    more_contrast: bool = False,
) -> str:
    """Generate the GTK 3 stylesheet, at high contrast's ratio with `more_contrast`.

    The application fixes are more specific than any region selector, so in
    Elevated they are pointed at the mode's plane rather than repeated.
    """
    sidebar = (SIDEBAR_PLANE, "@sidebar_bg_color", "@sidebar_backdrop_color")
    return "".join(
        (
            f"{defines(profile, depth, gtk4=False, more_contrast=more_contrast)}\n",
            f"{CLASSIC_TOP_CHROME}\n",
            f"{SELECTION}\n",
            sidebar_current_css(profile, depth, gtk4=False, more_contrast=more_contrast),
            GTK3_CARD,
            accessibility_css(profile, depth, gtk4=False),
            f"{on_the_mode_plane(NEMO_PLACES_SIDEBAR, depth, *sidebar)}\n",
            f"{on_the_mode_plane(THUNAR_SHORTCUTS_PANE, depth, *sidebar)}\n",
            STATUS_FRAME,
            MENUBAR_JOIN,
            window_plane_css(profile, depth, gtk4=False),
            f"{depth_css(profile, depth, gtk4=False)}\n",
            bar_room_css(depth, gtk4=False),
            corners_css(lambda: adw_gtk3_stylesheet(profile.variant), profile.corner_radius),
            menus_css(profile, gtk4=False),
            tonal_css(profile, depth, gtk4=False),
            menu_row_dim_css(profile, depth, gtk4=False),
            column_title_css(profile, depth, gtk4=False),
            panels_css(profile, depth, gtk4=False),
            window_buttons_css(
                depth, gtk4=False, window_radius=window_radius(profile.corner_radius)
            ),
            gtk3_planes_css(profile, depth),
        )
    )


def generate_gtk3_contrast_css(
    profile: AppearanceProfile, depth: DepthPreferences = _DEFAULT_DEPTH
) -> str:
    """Generate the GTK 3 stylesheet the module loads under high contrast.

    The theme's own sheet with legible text and flat controls, as GTK 4's
    relief steps aside, and what libadwaita adds under high contrast, which
    adw-gtk3 lacks: edges in the text color, a solid focus ring, secondary
    text at nine tenths, and a wider caret.
    """
    flat = replace(depth, look=Look.FLAT)
    contrasted = high_contrast(profile, flat)
    edge = high_contrast_edge(contrasted, flat) / 100
    return (
        generate_gtk3_css(contrasted, flat, more_contrast=True)
        + f"""
* {{
  outline-style: solid;
  outline-width: {HIGH_CONTRAST_FOCUS_WIDTH}px;
  -GtkWidget-cursor-aspect-ratio: {WIDE_CARET_ASPECT};
}}

button:not(.flat):not(.titlebutton),
entry,
spinbutton:not(.vertical),
check:not(:checked):not(:indeterminate),
radio:not(:checked):not(:indeterminate) {{
  border-color: alpha(currentColor, {edge:.2f});
}}

switch:not(:checked) {{
  background-color: alpha(currentColor, {edge:.2f});
}}

.dim-label,
headerbar .subtitle,
.titlebar:not(headerbar) .subtitle,
label.separator {{
  opacity: {HIGH_CONTRAST_DIM_OPACITY / 100:.2f};
}}

menuitem accelerator {{
  color: alpha(currentColor, {HIGH_CONTRAST_DIM_OPACITY / 100:.2f});
}}
"""
        + menu_row_dim_css(contrasted, flat, gtk4=False, floor=HIGH_CONTRAST_DIM_OPACITY)
    )


# The outline of a window, which "Reduce visual effects" squares as
# big-compositor squares the frames it draws: the toplevel and its title bars,
# and the dialogs, whether windows or the sheets libadwaita presents them in.
# Menus, popovers, tooltips, cards and controls keep their corners. The layer
# is loaded above every other stylesheet, so each selector names its node and
# no more.
_GTK4_REDUCED = """
window.csd {
  --window-radius: 0px;
}

window.dialog.message.csd,
window.messagedialog.csd,
window.dialog-window.alert.csd,
dialog floating-sheet > sheet,
dialog-host > dialog.alert sheet {
  border-radius: 0;
}

dialog bottom-sheet > sheet,
dialog bottom-sheet > sheet > outline,
dialog bottom-sheet > sheet > stack > widget,
dialog bottom-sheet > sheet > stack > button,
dialog bottom-sheet > sheet > stack > button > widget,
dialog.alert sheet .body-scrolled-window > viewport,
window.dialog-window.alert .body-scrolled-window > viewport {
  border-top-left-radius: 0;
  border-top-right-radius: 0;
}
"""
# GTK 3 names a dialog's toplevel after its class; a menu's is a popup window
# and a tooltip's a node of its own.
_GTK3_TOPLEVELS = ("window:not(.popup)", "dialog", "messagedialog", "assistant")


def generate_reduced_css(depth: DepthPreferences, *, gtk4: bool) -> str:
    """Return the square outline GTK windows wear while big-compositor reduces its effects.

    It squares the window outline (`_GTK4_REDUCED`) and an integrated window
    button's outer corner, which is the window's.
    """
    if gtk4:
        css = _GTK4_REDUCED
        buttons = "headerbar windowcontrols > button"
    else:
        outline = ",\n".join(
            [*_GTK3_TOPLEVELS, *(f"{toplevel} > decoration" for toplevel in _GTK3_TOPLEVELS)]
            + ["window.rounded actionbar"]
        )
        bars = ",\n".join(
            f"{toplevel} {bar}"
            for toplevel in _GTK3_TOPLEVELS
            for bar in (".titlebar", "headerbar")
        )
        css = (
            f"\n{outline} {{\n  border-radius: 0;\n}}\n\n"
            f"{bars} {{\n  border-top-left-radius: 0;\n  border-top-right-radius: 0;\n}}\n"
        )
        buttons = "headerbar button.titlebutton,\n.titlebar button.titlebutton"
    if depth.button_shape is ButtonShape.INTEGRATED:
        css += f"\n{buttons} {{\n  border-radius: 0;\n}}\n"
    return css


# A window's own outline, never maximized, fullscreen, tiled or drawn without a
# compositor: those keep the theme's square edges.
_FREE_WINDOW = (
    "window.csd:not(.popup):not(.maximized):not(.fullscreen):not(.tiled):not(.tiled-top)"
    ":not(.tiled-right):not(.tiled-bottom):not(.tiled-left):not(.solid-csd)"
)


# libadwaita's popover shadow without its two blurs, each a shader GTK compiles
# and runs over the whole popover: its ring, then unblurred layers, each wider
# and fainter, that add up to the same falloff. High contrast keeps
# libadwaita's, with its stronger ring.
_POPOVER_SHADOW = ",\n    ".join(
    f"0 {y}px 0 {spread}px rgb(0 0 0 / {percent}%)"
    for y, spread, percent in (
        (0, 1, 5),
        (1, 13, 0.6),
        (1, 10, 0.4),
        (1, 8, 0.5),
        (1, 6, 1.0),
        (1, 4, 1.3),
        (1, 3, 1.4),
        (1, 2, 1.7),
        (1, 1, 1.8),
        (1, 0, 1.8),
    )
)


# big-gtk-kit's submenus open beside their row without a grab.
_SUBMENU = ".big-menu-submenu"


def _popover_css(menu_shadow: bool) -> str:
    """Return the popovers' shadow, none for a menu where the compositor draws it.

    Any other popover, a submenu included, may take no grab, and the compositor
    draws a shadow only around those that do, so it keeps one of its own.
    """
    rules = f"  popover > contents {{\n    box-shadow: {_POPOVER_SHADOW};\n  }}\n"
    if menu_shadow:
        rules += f"  popover.menu:not({_SUBMENU}) > contents {{\n    box-shadow: none;\n  }}\n"
    rules += (
        "  .osd popover > contents,\n"
        "  popover.touch-selection > contents,\n"
        "  popover.magnifier > contents {\n"
        "    box-shadow: 0 0 0 1px rgb(255 255 255 / 10%);\n  }\n"
    )
    return f"\n@media (prefers-contrast: no-preference) {{\n{rules}}}\n"


def window_frame_css(frame: WindowFrame, square_outline: str) -> str:
    """Return the stylesheet that gives GTK 4 windows big-compositor's frame.

    The compositor draws every window's shadow and sides around its geometry
    and cuts what a window draws past it, so a GTK 4 window draws neither: a
    transparent band keeps the edges GTK 4 resizes from outside the window.
    The windows draw their own corners, so they wear the compositor's: the
    square outline (`generate_reduced_css`) while it squares its frames, else
    its radius; nothing for what the configuration leaves to the theme.
    Popovers take a shadow that needs no blur (`_popover_css`).
    """
    css = square_outline if frame.square else ""
    if not frame.square and frame.radius is not None:
        css += f"\n{_FREE_WINDOW} {{\n  --window-radius: {frame.radius}px;\n}}\n"
    css += f"\n{_FREE_WINDOW} {{\n  box-shadow: 0 0 0 20px transparent;\n}}\n"
    return css + _popover_css(frame.menu_shadow)


_IMPORT_COMMENT = "/* Managed by BigStyle. */"
_IMPORT = '@import url("bigstyle.css");'
# After the theme, so big-compositor's frame outranks the theme's corners.
FRAME_STYLESHEET = "bigstyle-frame.css"
_FRAME_IMPORT = f'@import url("{FRAME_STYLESHEET}");'


def remove_import(css: str) -> str:
    """Return `css` without BigStyle's imports, keeping every other line."""
    managed = (_IMPORT_COMMENT, _IMPORT, _FRAME_IMPORT)
    kept = [line for line in text_lines(css) if line.strip() not in managed]
    body = "".join(kept).rstrip()
    return f"{body}\n" if body else ""


# BigLinux's earlier theme tool wrote the whole of `gtk.css` under these
# headers. Its rules sit at user priority and override the apps' own surfaces
# (a list row's hover reads 8% accent over whatever is behind it).
_LEGACY_HEADERS = ("/* Current mode fallback */", "/* Colors managed by biglinux-adw theme */")


def legacy_theme(css: str) -> str:
    """Return the opening part of `css` the earlier theme tool wrote, or ""."""
    if not css.startswith(_LEGACY_HEADERS):
        return ""
    found = text_lines(css)
    end = next(
        (
            index
            for index, line in enumerate(found)
            if line.startswith("@import") or line.strip() == _IMPORT_COMMENT
        ),
        len(found),
    )
    return "".join(found[:end])


def ensure_frame_import(css: str) -> str:
    """Return `css` importing big-compositor's window frame once, after the rest.

    With no theme applied the frame is all BigStyle gives GTK 4: an apply
    replaces this block with `ensure_import`'s, and `remove_import` takes it out.
    """
    if any(line.strip() == _FRAME_IMPORT for line in text_lines(css)):
        return css
    body = css.rstrip()
    block = f"{_IMPORT_COMMENT}\n{_FRAME_IMPORT}\n"
    return f"{body}\n\n{block}" if body else block


def ensure_import(css: str, *, frame: bool = False) -> str:
    """Return `css` with BigStyle's import once, after everything else in it.

    `frame` imports big-compositor's window frame after the theme (GTK 4). The
    earlier theme tool's part goes; `legacy_theme` tells restore what it was.
    """
    prefix = remove_import(css.removeprefix(legacy_theme(css))).strip()
    imports = f"{_IMPORT}\n{_FRAME_IMPORT}" if frame else _IMPORT
    block = f"{_IMPORT_COMMENT}\n{imports}\n"
    return f"{prefix}\n\n{block}" if prefix else block
