"""Rules that keep the theme's text and controls readable where its colors alone fall short.

Focus rings, dim text, the edges a flat look leaves off and the button fills
whose labels must still read on them.
"""

from bigstyle.color_math import is_dark, mix, shift_lightness
from bigstyle.depth import DepthPreferences, derive_depth_tokens, is_elevated
from bigstyle.model import AppearanceProfile, ColorRole
from bigstyle.palette import (
    DESTRUCTIVE_TINTS,
    STOCK_INDICATOR_EDGE,
    STOCK_TROUGH,
    dim_opacity,
    edge_opacity,
    placeholder_opacity,
)


def _button_states(fill: str, label: str) -> tuple[str, str]:
    """Return hover and pressed fills that move away from the label, never toward it."""
    away = 1.0 if is_dark(label) else -1.0
    return shift_lightness(fill, 4 * away), shift_lightness(fill, 8 * away)


def accessibility_css(profile: AppearanceProfile, depth: DepthPreferences, *, gtk4: bool) -> str:
    """Return focus, dim text and button rules that keep the theme's text readable.

    GTK 4 takes values through libadwaita's own properties; GTK 3 needs the
    rules, since adw-gtk3 lightens the suggested fill under its white label.
    Both toolkits tint destructive text onto a fill it was not checked against,
    so each gets the fill the text is made legible on.
    """
    focus = derive_depth_tokens(profile, depth).focus_ring
    dim = dim_opacity(profile, depth)
    destructive = profile.color(ColorRole.DESTRUCTIVE_BG)
    # A flat look leaves entries, checks and switches only a fill, under 3:1;
    # Elevated draws them an edge, and the flat look gets one here. A switch's
    # trough keeps libadwaita's steps over it: 5 more on hover, 10 pressed.
    edge = edge_opacity(profile, depth)
    flat = not is_elevated(depth)
    if gtk4:
        # Outlines and a deeper trough: a flat look draws no shadow. The check's
        # focus ring is its button's, so the check's own outline is free.
        edges = (
            f"""
@media (prefers-contrast: no-preference) {{
  spinbutton:not(.flat):not(:focus-within),
  entry:not(.flat):not(:focus-within) {{
    outline-width: 1px;
    outline-offset: -1px;
    outline-color: color-mix(in srgb, currentColor {edge}%, transparent);
  }}

  check:not(:checked):not(:indeterminate),
  radio:not(:checked):not(:indeterminate) {{
    outline-style: solid;
    outline-width: 2px;
    outline-offset: -2px;
    outline-color: color-mix(in srgb, currentColor {edge}%, transparent);
  }}

  switch:not(:checked) {{
    background-color: color-mix(in srgb, currentColor {edge}%, transparent);
  }}

  switch:not(:checked):hover {{
    background-color: color-mix(in srgb, currentColor {min(edge + 5, 100)}%, transparent);
  }}

  switch:not(:checked):active {{
    background-color: color-mix(in srgb, currentColor {min(edge + 10, 100)}%, transparent);
  }}
}}
"""
            if flat
            else ""
        )
        rest, hover, pressed = (
            f"color-mix(in srgb, {destructive} {weight}%, transparent)"
            for weight in DESTRUCTIVE_TINTS
        )
        # libadwaita draws focus in half its accent and never reads
        # `--focus-ring-color`, so its rings fall under 3:1 on most planes. An
        # on-screen display keeps its own light ring, and a filled button
        # takes the ring outside its fill.
        return f"""
:root {{
  --focus-ring-color: {focus};
}}

@media (prefers-contrast: no-preference) {{
  :root {{
    --dim-opacity: {dim}%;
  }}

  entry > text,
  spinbutton > text {{
    --dim-opacity: {placeholder_opacity(profile, depth)}%;
  }}
}}

*:focus:focus-visible,
spinbutton:focus-within,
entry:focus-within {{
  outline-color: var(--focus-ring-color);
}}

.osd:focus:focus-visible,
.osd *:focus:focus-visible {{
  outline-color: color-mix(in srgb, var(--accent-color) 50%, transparent);
}}

button.suggested-action:focus:focus-visible,
button.destructive-action:focus:focus-visible,
button.opaque:focus:focus-visible {{
  outline-offset: 1px;
}}

button.destructive-action:not(.flat) {{
  background-color: {rest};
  color: var(--destructive-color);
}}

button.destructive-action:not(.flat):hover {{
  background-color: {hover};
}}

button.destructive-action:not(.flat):active,
button.destructive-action:not(.flat):checked {{
  background-color: {pressed};
}}
{edges}"""
    # The flat sheet is always loaded under the live one, so every look states
    # these; Elevated's wells keep adw-gtk3's own weights.
    rim, trough = (edge, edge) if flat else (STOCK_INDICATOR_EDGE, STOCK_TROUGH)
    edges = f"""
check:not(:checked):not(:indeterminate),
radio:not(:checked):not(:indeterminate) {{
  border-color: alpha(currentColor, {rim / 100:.2f});
}}

switch:not(:checked) {{
  background-color: alpha(currentColor, {trough / 100:.2f});
}}
"""
    hover, pressed = _button_states(
        profile.color(ColorRole.ACCENT_BG), profile.color(ColorRole.ACCENT_FG)
    )
    window = profile.color(ColorRole.WINDOW_BG)
    tints = tuple(mix(destructive, window, weight) for weight in DESTRUCTIVE_TINTS)
    return f"""
* {{
  outline-color: {focus};
}}

/* adw-gtk3 rings an entry at half the accent and gives it no resting edge. */
entry,
spinbutton:not(.vertical) {{
  border-color: alpha(currentColor, {edge / 100:.2f});
}}

entry:focus,
spinbutton:focus:not(.vertical) {{
  border-color: {focus};
}}
{edges}
.dim-label,
headerbar .subtitle,
.titlebar:not(headerbar) .subtitle,
label.separator {{
  opacity: {dim / 100:.2f};
}}

/* adw-gtk3 dims a menu's accelerator to 55 % whatever the palette. */
menuitem accelerator {{
  color: alpha(currentColor, {dim / 100:.2f});
}}

button.suggested-action:not(.flat) {{
  color: @accent_fg_color;
  background-color: @accent_bg_color;
}}

button.suggested-action:not(.flat):hover {{
  background-color: {hover};
}}

button.suggested-action:not(.flat):active,
button.suggested-action:not(.flat):checked {{
  background-color: {pressed};
}}

button.destructive-action:not(.flat) {{
  color: @destructive_color;
  background-color: {tints[0]};
}}

button.destructive-action:not(.flat):hover {{
  background-color: {tints[1]};
}}

button.destructive-action:not(.flat):active,
button.destructive-action:not(.flat):checked {{
  background-color: {tints[2]};
}}
"""
