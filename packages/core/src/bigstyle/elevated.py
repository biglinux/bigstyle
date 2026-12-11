"""The Elevated layer: the planes a finish moves and the relief on its controls.

Elevated is a thin sheet over a toolkit that already works. It owns which
plane each region sits on, which surfaces are objects and where the keyboard
is. It adds no spacing but the bars' room and no radius but the profile's
(`test_the_layer_moves_no_geometry`), and leaves selection to the toolkit
(`test_layer_leaves_selection_to_toolkit`).
"""

from bigstyle.app_fixes import (
    GTK3_CHOSEN_ROWS,
    GTK3_SIDEBAR_PANES,
    GTK3_SIDEBAR_VIEWS,
    GTK4_ADDRESS_FIELDS,
    GTK4_CHOSEN_ROWS,
    PATH_BAR,
    UNSELECTED,
)
from bigstyle.buttons import (
    ACCENT_BORNE,
    COUNTERWEIGHT,
    FACE_STATES,
    flat_buttons,
    neutral_buttons,
    state_selectors,
)
from bigstyle.color_math import gtk_alpha, identifying_edge_alpha
from bigstyle.depth import TOOLKIT_EDGE_CONTRAST, DepthPreferences, DepthTokens, is_elevated
from bigstyle.model import AppearanceProfile, ColorRole
from bigstyle.relief import (
    AMBIENT_TONE,
    EDGE_TONE_ON_COLOR,
    NESTED_TOOLBARS,
    STATE_TRANSITION,
    depth_defines,
    disc_boundary,
    dome_gradient,
    edge_substitutions,
    faced_image,
    floating_relief,
    focus_collar,
    inset_relief,
    lit_tone,
    moulded_casts,
    occluded_tone,
    path_well_floor,
    raised_relief,
    recess_relief,
    region_relief,
    region_sweep,
    region_sweep_weights,
    round_relief,
    shadow_value,
    universal_face,
)


def _elevated_variables(profile: AppearanceProfile, tokens: DepthTokens) -> str:
    """Return what the mode moves, as variables libadwaita propagates."""
    shade = occluded_tone(tokens.region_shadow_alpha)
    opacity = profile.surface_opacity
    tools = gtk_alpha(tokens.tools_surface, opacity.headerbar)
    sidebar = gtk_alpha(tokens.sidebar_surface, opacity.sidebar)
    # libadwaita draws its borders in `currentColor` at this weight, so it must
    # clear 3:1 on every plane, each with its own foreground. Under high
    # contrast libadwaita's own stronger weight stays.
    border_opacity = max(
        identifying_edge_alpha(overlay, face, TOOLKIT_EDGE_CONTRAST)
        for overlay, face in (
            (profile.color(ColorRole.VIEW_FG), profile.color(ColorRole.VIEW_BG)),
            (profile.color(ColorRole.HEADERBAR_FG), tokens.tools_surface),
            (profile.color(ColorRole.HEADERBAR_FG), tokens.tools_inset_surface),
            (profile.color(ColorRole.CARD_FG), tokens.card_surface),
        )
    )
    # The sweep for header bars drawn outside GTK (big-compositor's title
    # bars), which read it as two overlays; absent, they stay flat.
    sweep_lit, sweep_shade = region_sweep_weights(tokens.tools_surface)
    sweep = (
        f"\n  --bigstyle-sweep-lit: {lit_tone(sweep_lit)};"
        f"\n  --bigstyle-sweep-shade: {occluded_tone(sweep_shade)};"
        if tokens.paint_top_bar
        else ""
    )
    return f"""
:root {{
  --headerbar-bg-color: {tools};
  --headerbar-backdrop-color: {tools};
  --headerbar-shade-color: {shade};
  --sidebar-bg-color: {sidebar};
  --sidebar-backdrop-color: {sidebar};
  --sidebar-shade-color: {shade};
  --secondary-sidebar-bg-color: {sidebar};
  --card-shade-color: {shade};
  --popover-shade-color: {occluded_tone(tokens.ambient_shadow_alpha)};{sweep}
}}

@media (prefers-contrast: no-preference) {{
  :root {{
    --border-opacity: {border_opacity}%;
  }}
}}
"""


def on_the_mode_plane(css: str, depth: DepthPreferences, plane: str, *palettes: str) -> str:
    """Point a compatibility rule's `palettes` colors at the mode's plane while the mode is on.

    The application rules in :mod:`bigstyle.app_fixes` outrank any region
    selector, so they carry the plane instead of the palette color, in a
    window out of focus too.
    """
    if not is_elevated(depth):
        return css
    for palette in palettes:
        css = css.replace(palette, plane)
    return css


def _elevated_regions(tokens: DepthTokens, *, gtk4: bool) -> str:
    """Return the planes, painted on the nodes that carry them.

    The header bar color does not reach these nodes from a user stylesheet,
    so they are named. `toolbarview > .top-bar` is where AdwToolbarView paints
    its plane, and AdwTabBar keeps its tray two nodes down under a revealer.
    """
    chrome = ",\n".join(
        (
            "headerbar",
            ".titlebar",
            "menubar",
            ".menubar",
            "toolbar:not(.inline-toolbar):not(.osd)",
            ".toolbar:not(.inline-toolbar):not(.osd)",
            ".primary-toolbar",
        )
        + (
            (
                "toolbarview > .top-bar",
                "tabbar > revealer > box.box",
            )
            if gtk4
            else ()
        )
    )
    # On GTK 4 `--sidebar-bg-color` reaches every node of a sidebar, so only the
    # pane is named, to carry the sweep.
    sidebar = (
        "overlay-split-view > .sidebar-pane,\nnavigation-split-view > .sidebar-pane"
        if gtk4
        # Tree views render row by row and cannot carry a gradient.
        else ",\n".join(GTK3_SIDEBAR_PANES)
    )
    # The pane sweeps; what sits in it lets the sweep through.
    nested_sidebar = (
        ",\n".join(
            f"{pane} {inner}"
            for pane in (
                "overlay-split-view > .sidebar-pane",
                "navigation-split-view > .sidebar-pane",
            )
            for inner in ("headerbar", ".titlebar", ".top-bar", ".navigation-sidebar", ".sidebar")
        )
        if gtk4
        else ""
    )
    nested_sidebar_rule = (
        f"""
{nested_sidebar} {{
  background-color: transparent;
  background-image: none;
  box-shadow: none;
}}
"""
        if gtk4
        else ""
    )
    # A GTK 3 tree view repaints a gradient in every row, so it takes the plane
    # flat. Nothing behind it paints in this mode, so the rule cannot be dropped.
    flat_views = ",\n".join(f"{node}{UNSELECTED}" for node in GTK3_SIDEBAR_VIEWS)
    sidebar_view_rule = (
        ""
        if gtk4
        else f"""
{flat_views} {{
  background-color: @bigstyle_depth_sidebar_surface;
  background-image: image(@bigstyle_depth_sidebar_surface);
}}
"""
    )
    # A sidebar left unpainted keeps its rule without the sweep: nothing else
    # paints it here, and its surface token then holds the flat color. It has
    # no boundary: the tone step tells it from the page.
    side_sweep = f"\n  background-image: {region_sweep(tokens)};"
    sidebar_rule = f"""
{sidebar} {{
  background-color: @bigstyle_depth_sidebar_surface;{side_sweep}
}}
{sidebar_view_rule}"""
    status = ".statusbar,\nstatusbar"
    backdrop = ",\n".join(f"{selector}:backdrop" for selector in chrome.split(",\n"))
    nested_chrome = ",\n".join(
        [
            f"toolbarview > .top-bar {inner}"
            for inner in ("headerbar", ".titlebar", "toolbar", ".toolbar")
        ]
        # Inside the frame the header bar bounds: one boundary per frame.
        + ["tabbar > revealer > box.box"]
    )
    # Drawn here on both toolkits: libadwaita's own shade appears only where its
    # node owns the edge.
    chrome_boundary = (
        f"\n  box-shadow: {region_relief(tokens, edge='bottom')};" if tokens.paint_top_bar else ""
    )
    # An unpainted top bar is left to the theme, which paints it from the palette.
    chrome_rule = (
        f"""
{chrome} {{
  background-color: @bigstyle_depth_tools_surface;
  background-image: {region_sweep(tokens)};{chrome_boundary}
}}"""
        if tokens.paint_top_bar
        else ""
    )
    # A bottom bar sits under the page, so it receives the junction and its
    # light rises from the far edge. The bar inside the toolbar view is one of
    # the chrome nodes above, which would restart the top bar's sweep on it.
    bottom_rule = (
        f"""
toolbarview > .bottom-bar {{
  background-color: @bigstyle_depth_tools_surface;
  background-image: {region_sweep(tokens, from_below=True)};
  box-shadow: {region_relief(tokens, edge="top")};
}}

toolbarview > .bottom-bar .toolbar:not(.inline-toolbar):not(.osd),
toolbarview > .bottom-bar actionbar > revealer > box {{
  background-color: transparent;
  background-image: none;
  box-shadow: none;
}}
"""
        if gtk4 and tokens.paint_top_bar
        else ""
    )
    backdrop_rule = (
        f"""
{backdrop} {{
  box-shadow: {region_relief(tokens, edge="bottom", muted=True)};
}}
"""
        if tokens.paint_top_bar
        else ""
    )
    # A menubar is not the bottom of the chrome, so it neither sweeps nor folds.
    # Header bars nested in a toolbar view leave the boundary to the outer bar.
    # A status bar is window material: Thunar insets it inside an unpainted
    # parent, and Nemo's sits inside a toolbar that owns the plane. A tool bar
    # inside a bar lies on that bar's plane too, in backdrop as well.
    return f"""
{chrome_rule}
{backdrop_rule}{bottom_rule}
menubar,
.menubar {{
  background-image: none;
  box-shadow: none;
}}

{nested_chrome} {{
  box-shadow: none;
}}
{sidebar_rule}{nested_sidebar_rule}
{status} {{
  background-color: transparent;
  background-image: none;
  box-shadow: none;
}}

toolbar statusbar,
.toolbar statusbar,
.primary-toolbar statusbar,
{state_selectors(NESTED_TOOLBARS, ("", ":backdrop"))} {{
  background-color: transparent;
  background-image: none;
  box-shadow: none;
}}
"""


def _pressed_and_muted(selectors: tuple[str, ...], tokens: DepthTokens) -> str:
    """Return the states a raised face leaves: pressed into a well, or muted."""
    return f"""{state_selectors(selectors, (":active",))},
{state_selectors(selectors, (":checked",))} {{
  background-image: none;
  box-shadow: {inset_relief(tokens, pressed=True)};
}}

{state_selectors(selectors, (":disabled",))},
{state_selectors(selectors, (":backdrop",))} {{
  background-image: none;
  box-shadow: {raised_relief(tokens, muted=True)};
}}"""


def _elevated_controls(tokens: DepthTokens, *, gtk4: bool, radius: int) -> str:
    """Return the relief that turns a painted rectangle into an object.

    ``.osd`` stays out: an overlay button floats over unknown content. Window
    buttons keep the toolkit's circle and take the face and cast.
    """
    focus = ":focus-visible" if gtk4 else ":focus"
    plain, neutral, chrome_faced = neutral_buttons(gtk4=gtk4)
    flat_inner, unfaced = flat_buttons(plain, gtk4=gtk4)
    # Colored buttons still take the bands: the same selectors without the
    # `ACCENT_BORNE` terms, less specific than the neutral entries.
    semantic = tuple(rule.replace(ACCENT_BORNE, "") for rule in neutral)
    raised = neutral + semantic
    # An accent-filled button rings in its label's tone.
    accent_focused = ",\n".join(f"{rule}.suggested-action{focus}" for rule in semantic)
    accent_focus_ring = shadow_value(
        focus_collar("@bigstyle_depth_accent_focus"), raised_relief(tokens, ring=False)
    )
    # A destructive button rings in its label's tone, which clears 4.5:1 on it.
    destructive_focused = ",\n".join(f"{rule}.destructive-action{focus}" for rule in semantic)
    destructive_focus_ring = shadow_value(
        focus_collar("currentColor"), raised_relief(tokens, ring=False)
    )
    # Keyed on the focused segment so the ring follows its radius.
    composite_focus = ",\n".join(
        f"{ancestor} {composite}{ACCENT_BORNE}:focus-within{focus}"
        for ancestor in ("headerbar", ".toolbar", "toolbar")
        for composite in ("splitbutton", "menubutton")
    )
    # Thunar's path bar is a well cut into the shelf, lit from above and without
    # a ring. Its crumbs lie on the floor, except the current folder, which
    # stays raised; they need `plain` and the counterweight to win specificity.
    path_well = (
        ""
        if gtk4
        else f"""
{PATH_BAR} {{
  border-radius: {radius}px;
  box-shadow: inset 0 2px 0 {occluded_tone(tokens.inset_shadow_alpha * 2)},
              inset 0 5px 6px -5px {occluded_tone(tokens.inset_shadow_alpha + 2)},
              inset 0 -1px 0 {lit_tone(tokens.inset_highlight_alpha + 15)};
}}
"""
    )
    path_crumbs = (
        ""
        if gtk4
        else f"""
{PATH_BAR} button{plain}{COUNTERWEIGHT}:not(:checked) {{
  background-color: transparent;
  background-image: linear-gradient(
    to bottom,
    {path_well_floor(tokens)} 0,
    {path_well_floor(tokens)} 100%
  );
  box-shadow: none;
  border-color: transparent;
}}
"""
    )
    # A plain button is an object above its plane, so its face is lighter than
    # the plane in either scheme; the relief recipes then shape that face.
    faced = neutral[:2]
    cavity = (
        "entry:not(.flat)",
        "spinbutton:not(.flat)",
    )
    # Elevated's controls take the chosen radius by name; its selectors outweigh
    # the corner layer's copies of the theme's rules.
    rounded = raised + cavity
    # Window-wide wells take half weights: an entry's wall is sized for 34px.
    address_field = GTK4_ADDRESS_FIELDS if gtk4 else ()
    # Four pixels tall, so half weights too.
    groove = ("scale > trough", "progressbar > trough")
    # libadwaita paints the disc on the button's child image; on GTK 3 the title
    # button is the disc, matched without an ancestor since Thunar's chrome is a
    # toolbar.
    window_controls = "windowcontrols > button > image" if gtk4 else "button.titlebutton"
    window_controls_hover = (
        "windowcontrols > button:hover > image" if gtk4 else "button.titlebutton:hover"
    )
    # A window control wears the look of the bar's own buttons: a moulded disc
    # is the bar itself, lifted; the others take the bar buttons' face.
    if tokens.recipe.moulded:
        disc_face = "linear-gradient(@bigstyle_depth_tools_surface, @bigstyle_depth_tools_surface)"
        disc_hover = disc_face
        disc_relief = moulded_casts(tokens, bar=True)
    else:
        disc_face = faced_image(tokens.recipe, "@bigstyle_depth_tools_raised_surface")
        disc_hover = faced_image(tokens.recipe, "@bigstyle_depth_tools_hover_surface")
        disc_relief = round_relief(tokens, gtk4=gtk4)
    disc_ring = disc_boundary(gtk4=gtk4) if tokens.recipe.ring else ""
    # Round indicators take their boundary from the toolkit's border, which
    # `--border-opacity` sets; an inset ring would spill at the tangents.
    indicator = ("check", "radio")
    # A switch trough is a channel whether on or off; only the slider rises.
    trough_pill = ("switch",)
    floating = ("popover > contents", "tooltip.background", ".card")
    # A moulded look carves the current tab or row, and a hovered one shallower.
    if tokens.recipe.moulded:
        chosen_relief = moulded_casts(tokens, inset=True)
        pressed_in_relief = moulded_casts(tokens, inset=True, muted=True)
    else:
        chosen_relief = shadow_value(
            f"inset 0 1px 0 {occluded_tone(tokens.region_fold_alpha)}",
            f"inset 0 5px 5px -5px {occluded_tone(tokens.region_fold_alpha // 2)}",
            f"inset 0 -1px 0 {lit_tone(tokens.inset_highlight_alpha)}",
        )
        pressed_in_relief = inset_relief(tokens, ring=False)
    # A card that is a button; only its focus ring differs from `raised`.
    card = (f"button.card{plain}",)
    # A current tab or sidebar row is pressed into its strip, without a ring.
    # Hover stays shallower in `pressed_in`. A combo row has no control node of
    # its own: the row is the affordance. A menu's rows are one surface and
    # keep the toolkit's hover alone.
    chosen = GTK4_CHOSEN_ROWS if gtk4 else GTK3_CHOSEN_ROWS
    pressed_in = ("row.activatable:hover",) if gtk4 else ("menubar > menuitem:hover",)

    # A cleared button rings inside its edge in the content focus tone, as
    # libadwaita rings a flat button.
    cleared = "  background-image: none;\n  box-shadow: none;"
    ring = "  outline: 2px solid @bigstyle_depth_content_focus;\n  outline-offset: -2px;"
    flat_inner_cleared = (
        f"{state_selectors(flat_inner, FACE_STATES)} {{\n{cleared}\n}}\n\n" if flat_inner else ""
    )
    flat_inner_focus = (
        f"{state_selectors(flat_inner, (f':not(.card){focus}',))} {{\n"
        f"{ring}\n  box-shadow: none;\n}}\n\n"
        if flat_inner
        else ""
    )
    unfaced_cleared = f"""
{state_selectors(unfaced, FACE_STATES)} {{
{cleared}
}}

{state_selectors(unfaced, (f":not(.card){focus}",))} {{
{ring}
{cleared}
}}
"""

    # Empty groups are skipped: a stray comma makes GTK drop the whole rule.
    muted_cavity = ",\n".join(
        group
        for group in (
            state_selectors(address_field),
            state_selectors(cavity, (":disabled",)),
            state_selectors(cavity, (":backdrop",)),
        )
        if group
    )

    # Chrome buttons sit on bars an application may paint itself, so they wear
    # the substrate-safe face and no cast. Window control discs are cleared
    # first, since libadwaita tints them with the bar's foreground.
    return f"""
{state_selectors(raised)} {{
  background-image: {universal_face(tokens.recipe)};
  border-color: @bigstyle_depth_control_outline;
  box-shadow: {raised_relief(tokens)};
  transition: {STATE_TRANSITION};
}}

{state_selectors(semantic)} {{
  box-shadow: {raised_relief(tokens, ring_tone=EDGE_TONE_ON_COLOR)};
}}

{state_selectors(raised, (":hover",))} {{
  box-shadow: {raised_relief(tokens, hover=True)};
}}


{_pressed_and_muted(raised, tokens)}

{state_selectors(faced)} {{
  background-image: {faced_image(tokens.recipe, "@bigstyle_depth_raised_surface")};
}}

{state_selectors(faced, (":hover",))} {{
  background-image: {faced_image(tokens.recipe, "@bigstyle_depth_hover_surface")};
}}

{state_selectors(faced, (":active",))},
{state_selectors(faced, (":checked",))} {{
  background-image: {faced_image(None, "@bigstyle_depth_control_inset_surface")};
}}

{state_selectors(faced, (":disabled",))},
{state_selectors(faced, (":backdrop",))} {{
  background-image: {faced_image(None, "@bigstyle_depth_raised_surface")};
}}

{flat_inner_cleared}{state_selectors(rounded)} {{
  border-radius: {radius}px;
}}

{state_selectors(cavity)} {{
  /* A well is darker than its plane in either scheme, as a raised face is
     lighter: a field never reads as a button. */
  background-color: @bigstyle_depth_window_inset_surface;
  box-shadow: {inset_relief(tokens)};
  transition: {STATE_TRANSITION};
}}

{state_selectors(indicator)} {{
  box-shadow: {recess_relief(tokens)};
  transition: {STATE_TRANSITION};
}}

{state_selectors(indicator, (":not(:checked):not(:indeterminate)",))},
switch:not(:checked) {{
  background-image: linear-gradient(
    to bottom,
    {AMBIENT_TONE} 0,
    {AMBIENT_TONE} 100%
  );
}}

{state_selectors(trough_pill)} {{
  box-shadow: {recess_relief(tokens)};
  transition: {STATE_TRANSITION};
}}

{state_selectors(indicator, (":checked",))},
{state_selectors(indicator, (":indeterminate",))} {{
  box-shadow: {round_relief(tokens, gtk4=gtk4)};
}}

switch > slider {{
  background-image: {dome_gradient(tokens)};
  box-shadow: {round_relief(tokens, gtk4=gtk4)};
}}

{state_selectors(chrome_faced)} {{
  background-image: {universal_face(tokens.recipe)};
  box-shadow: {raised_relief(tokens, clipped=True)};
}}

{state_selectors(chrome_faced, (":hover",))} {{
  background-image: {universal_face(tokens.recipe)};
  box-shadow: {raised_relief(tokens, hover=True, clipped=True)};
}}

{_pressed_and_muted(chrome_faced, tokens)}

{window_controls} {{
  background-color: transparent;
  background-image: {disc_face};
{disc_ring}
  box-shadow: {disc_relief};
}}

{window_controls_hover} {{
  background-image: {disc_hover};
}}

{path_crumbs}
{path_well}
{muted_cavity} {{
  box-shadow: {inset_relief(tokens, muted=True)};
}}

{state_selectors(groove)},
{state_selectors(indicator, (":disabled",))},
{state_selectors(indicator, (":backdrop",))},
{state_selectors(trough_pill, (":disabled",))},
{state_selectors(trough_pill, (":backdrop",))} {{
  box-shadow: {inset_relief(tokens, muted=True, ring=False)};
}}

{state_selectors(floating)} {{
  box-shadow: {floating_relief(tokens)};
}}

{state_selectors(chosen)} {{
  box-shadow: {chosen_relief};
}}

{state_selectors(pressed_in)} {{
  box-shadow: {pressed_in_relief};
}}

{state_selectors(raised, (f":not(.card){focus}",))} {{
  outline: none;
  box-shadow: {
        shadow_value(
            focus_collar("@bigstyle_depth_content_focus"), raised_relief(tokens, ring=False)
        )
    };
}}

{accent_focused} {{
  outline: none;
  box-shadow: {accent_focus_ring};
}}

{destructive_focused} {{
  outline: none;
  box-shadow: {destructive_focus_ring};
}}

{flat_inner_focus}{state_selectors(chrome_faced, (f":not(.card){focus}",))} {{
  outline: none;
  /* Bar buttons sit four pixels apart: focus keeps the bar's short cast, or
     the wider one would reach the neighbor. */
  box-shadow: {shadow_value(focus_collar(), raised_relief(tokens, ring=False, clipped=True))};
}}

{state_selectors(card, (focus,))} {{
  outline: none;
  box-shadow: {
        shadow_value(
            focus_collar("@bigstyle_depth_card_focus"),
            raised_relief(tokens, ring=False),
        )
    };
}}

{state_selectors(cavity, (focus,))} {{
  outline: none;
  box-shadow: {
        shadow_value(focus_collar("@bigstyle_depth_focus"), inset_relief(tokens, ring=False))
    };
}}

{composite_focus} {{
  border-radius: {radius}px;
  outline: 2px solid @bigstyle_depth_toolbar_focus;
  outline-offset: 0;
}}

{state_selectors(groove, (focus,))},
{state_selectors(indicator, (focus,))},
{state_selectors(trough_pill, (focus,))} {{
  outline: 2px solid @bigstyle_depth_toolbar_focus;
  outline-offset: 1px;
  box-shadow: {raised_relief(tokens, ring=False)};
}}
{unfaced_cleared}"""


def depth_css(profile: AppearanceProfile, depth: DepthPreferences, *, gtk4: bool) -> str:
    """Return the whole Elevated layer for one GTK generation, or nothing in Flat."""
    definitions, tokens = depth_defines(profile, depth)
    if not definitions:
        return ""
    planes = (_elevated_variables(profile, tokens) if gtk4 else "") + _elevated_regions(
        tokens, gtk4=gtk4
    )
    controls = _elevated_controls(tokens, gtk4=gtk4, radius=profile.corner_radius)
    layer = f"\n{definitions}{planes}{controls}"
    for placeholder, resolved in edge_substitutions(tokens, gtk4=gtk4).items():
        layer = layer.replace(placeholder, resolved)
    return layer
