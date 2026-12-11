"""What the Elevated layer is allowed to be.

Rules that repaint a background, shadow recipes and rules that move geometry
are where a depth layer breaks programs: a popover painted with the window color
loses its own cast, a selection repainted on one side only loses its foreground,
a sidebar detached into a floating card moves a layout nobody asked to move.

So the contract here is mostly about what the layer does *not* touch. The counts
are budgets rather than exact numbers: they fail when the sheet grows well past
its size, not every time a rule is added.
"""

import pathlib
import re
from collections.abc import Callable
from dataclasses import replace

import cascade
import pytest
from bigstyle import gtk
from bigstyle.color_math import contrast_ratio, mix
from bigstyle.depth import (
    DepthPreferences,
    Layout,
    Look,
    derive_depth_tokens,
    relief_recipe,
)
from bigstyle.gtk import generate_gtk3_css
from bigstyle.model import (
    AppearanceProfile,
    ColorRole,
    SurfaceOpacity,
    ThemeVariant,
)
from bigstyle.presets import COLOR_PRESETS, LIGHT_COLOR_PRESETS, ColorPreset
from bigstyle.relief import card_focus_color
from gtk4_named import generate_gtk4_css

_ELEVATED = DepthPreferences(look=Look.SOFT)
_FLAT = DepthPreferences(look=Look.FLAT)
_GENERATORS = [generate_gtk3_css, generate_gtk4_css]
_RELIEF_LOOKS = [Look.SOFT, Look.MOULDED, Look.GLAZED]


def _layer(generator: Callable[..., str], variant: ThemeVariant) -> str:
    return generator(AppearanceProfile.defaults(variant), _ELEVATED)


def _added_by_the_mode(generator: Callable[..., str], variant: ThemeVariant) -> str:
    """Return only the lines choosing Elevated adds.

    The file also carries the palette and the compatibility rules some GTK3 file
    managers need for their non-standard node names. Those are emitted in both
    modes and are not this mode's to answer for.
    """
    profile = AppearanceProfile.defaults(variant)
    flat = set(generator(profile, _FLAT).splitlines())
    return "\n".join(
        line for line in generator(profile, _ELEVATED).splitlines() if line not in flat
    )


def _every_part_is_a_control(selectors: str) -> bool:
    """Report whether a selector list is controls and nothing else."""
    return all(
        part.strip().startswith(("button", "entry", "spinbutton", "dropdown"))
        or " button" in part
        or " entry" in part
        for part in selectors.split(",")
        if part.strip()
    )


@pytest.mark.parametrize("generator", _GENERATORS)
def test_raised_controls_get_bar_room(generator: Callable[..., str]) -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)

    assert "padding-top: 4px;" in generator(profile, _ELEVATED)
    assert "padding-top: 4px;" not in generator(profile, _FLAT)
    if generator is generate_gtk4_css:
        assert "--bigstyle-bar-room: 4px;" in generator(profile, _ELEVATED)


@pytest.mark.parametrize("generator", _GENERATORS)
@pytest.mark.parametrize("look", [Look.TONAL, Look.MOULDED, Look.GLAZED])
def test_tinted_and_raised_bars_share_room(generator: Callable[..., str], look: Look) -> None:
    """Only the flat finish keeps the toolkit's tighter bars."""

    def room(css: str) -> list[str]:
        return sorted(
            re.findall(r"(?:--bigstyle-(?:tool)?bar-room|padding-(?:top|bottom)): \d+px;", css)
        )

    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)
    css = generator(profile, DepthPreferences(look=look))
    assert room(css) == room(generator(profile, _ELEVATED)) != room(generator(profile, _FLAT))


@pytest.mark.parametrize("generator", _GENERATORS)
@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_the_layer_moves_no_geometry(
    generator: Callable[..., str], variant: ThemeVariant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Spacing and shape belong to the toolkit and to the application.

    A margin and a radius on the navigation sidebar detach it into a floating
    card, and an overridden button radius reshapes the application's controls.
    None of that is depth: it is layout, and it reads as wrong spacing with no
    color involved. Bars are the exception, vertically: raised controls need room
    the flat ones do not.
    """
    # A radius nobody asked for is the defect; the profile's own is the feature,
    # so the two have to be told apart by value. Generated at a radius no other
    # rule here would coincidentally emit.
    chosen = 13
    # The corner layer copies the theme's own radius rules; it is not this
    # layer's to answer for.
    monkeypatch.setattr(gtk, "libadwaita_stylesheet", lambda: "")
    monkeypatch.setattr(gtk, "adw_gtk3_stylesheet", lambda _variant: "")
    css = generator(
        AppearanceProfile.defaults(variant).with_changes(corner_radius=chosen), _ELEVATED
    )

    # Layout the layer must never touch: spacing and widget size.
    for selectors, declarations in cascade.rules(css):
        # The one room depth adds is vertical, on bars, for the controls it raises.
        bars = all(
            part.strip().startswith(("headerbar", "toolbar", ".toolbar"))
            for part in selectors.split(",")
        )
        spacing = re.findall(
            r"(?m)^\s*((?:margin|padding|min-width|min-height)(?:-[a-z]+)?)\s*:", declarations
        )
        assert all(bars and name in ("padding-top", "padding-bottom") for name in spacing), (
            selectors
        )
        radii = re.findall(r"(?m)^\s*(border-[a-z-]*radius)\s*:", declarations)
        # Three shapes are exempt, and only these. The window's lower corners
        # (`border-bottom-left/right-radius`) are square by default because a
        # client-side decorated window is rounded by `decoration`, which does
        # not clip its children, so whatever paints the bottom edge paints
        # over the curve. The path bar's own recess: adw-gtk3 leaves that
        # container square, so the well this layer cuts into it would sit as a
        # hard rectangle inside an otherwise-rounded bar. And the radius that
        # shapes a focus ring: `outline` is drawn from the node's border radius,
        # and a split or menu button is a bare box wrapping the rounded control,
        # so the ring comes out as a square around a round button, a border
        # framing it in a Nautilus header. All three shape something
        # the layer itself paints, rather than overriding a widget's layout the
        # way a button or sidebar radius would; the last one also only applies
        # while the control holds keyboard focus, so it can move no resting
        # geometry at all.
        # And the fourth: the radius the person chose, on a control. The layer
        # may not invent geometry and it does have to carry geometry somebody
        # set: a slider named "corner radius" that rounds nothing is the
        # feature failing, not the contract holding. So the test is on the
        # *value*: only `corner_radius` passes, and the same number written by
        # hand would not. It still refuses a container radius, which detaches a
        # sidebar into a floating card.
        # Every part, not the joined list. `state()` emits one block for a whole
        # group, so asking whether the *string* mentions a button says yes for a
        # list that also mentions a sidebar, which is the smuggling this
        # refuses. Adding the sidebar panes to the rounded group fails it.
        carried = re.search(r"(?m)^\s*border-radius:\s*(\d+)px;", declarations)
        chosen_radius = carried is not None and int(carried.group(1)) == chosen
        exempt = (
            selectors == ".path-bar"
            or "outline: 2px solid" in declarations
            or (chosen_radius and _every_part_is_a_control(selectors))
        )
        assert all(name.startswith("border-bottom-") or exempt for name in radii), selectors


@pytest.mark.parametrize("generator", _GENERATORS)
@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_layer_leaves_selection_to_toolkit(
    generator: Callable[..., str], variant: ThemeVariant
) -> None:
    """Repainting half of a foreground/background pair is how text disappears.

    The depth layer owns relief, not color: the selection pair is published once,
    by the palette half of the generator, the only place both halves are stated
    together.
    """
    for selectors, declarations in cascade.rules(_added_by_the_mode(generator, variant)):
        if ":selected" not in selectors or "tab" in selectors:
            continue
        assert "background-color:" not in declarations
        assert "background-image:" not in declarations
        assert re.search(r"(?m)^\s*color\s*:", declarations) is None


# GTK 4 exceptions, and the whole list. Each one is a node the layer has to name
# because no standard class or structural selector reaches it, and each was
# confirmed by rendering rather than assumed.
_GTK4_NAMED_NODES = {
    # Nautilus hexpands this crumb across its path bar well and gives it
    # `background: none`; faced and banded as a control it becomes a raised slab
    # 340px wide on a 34px shelf. GTK 4 CSS has no `:has()`, no ancestor
    # negation, and no way to select on width.
    ".nautilus-path-button",
    # The well the crumb sits in. An address field by function, so it takes the
    # entry recipe; without it the field had no boundary of its own and read as
    # a bare band with a button floating in it.
    ".nautilus-pathbar",
    # big-item-view's column titles: the resting rule faced them, where the
    # view's own sheet draws them flat, as GTK draws a column view's.
    "itemheader",
    # A breadcrumb trail's container; its crumbs read as a path and take no
    # face.
    ".path-bar",
}


def test_gtk4_layer_names_minimal_nodes() -> None:
    """An exception should cost a deliberate act, not go unnoticed.

    GTK 4 has standard classes for every region, so the layer needs no help to
    find them; the exceptions are individual widgets an application built out
    of a node the cascade cannot single out. GTK 3 is a different case and is
    not measured here: it has no standard sidebar class at all, and the layer
    names two file managers there out of necessity.
    """
    css = _added_by_the_mode(generate_gtk4_css, ThemeVariant.LIGHT)
    for node in _GTK4_NAMED_NODES:
        css = css.replace(node, "")

    for application in ("nautilus", "nemo", "caja", "thunar", "gedit"):
        assert application not in css


@pytest.mark.parametrize("generator", _GENERATORS)
def test_layer_paints_few_backgrounds_and_recipes(
    generator: Callable[..., str],
) -> None:
    """Budgets, so per-widget improvisation cannot quietly grow the sheet."""
    css = _layer(generator, ThemeVariant.LIGHT)
    painted = [
        selectors
        for selectors, declarations in cascade.rules(css)
        if re.search(r"(?m)^\s*background-(?:color|image)\s*:", declarations)
    ]
    recipes = {
        " ".join(shadow.split()) for shadow in re.findall(r"box-shadow:\s*(.*?);", css, re.DOTALL)
    } - {"none"}

    # GTK 3 names more nodes than GTK 4: it has no standard class for a sidebar,
    # a status bar nested in a toolbar or a path bar. A plain button's face
    # takes one rule per state, a field's well one, a switch's trough one, and
    # the buttons left unfaced two to clear it.
    assert len(painted) <= 47, painted
    # The emitters with their state and muted variants, plus a ringless twin
    # for each round shape: GTK spills an inset ring at a radius's tangents,
    # and the accent-filled button's own focus ring.
    assert len(recipes) <= 22, sorted(recipes)


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_gtk4_planes_are_libadwaita_variables(
    variant: ThemeVariant,
) -> None:
    """One variable reaches every node the toolkit styles from it.

    ``--headerbar-bg-color`` covers header bars, tool bars, tab bars, search
    bars and action bars, including nodes a selector list misses, such as the
    opaque box two nodes inside an AdwTabBar tray.
    """
    profile = AppearanceProfile.defaults(variant)
    tokens = derive_depth_tokens(profile, _ELEVATED)
    css = generate_gtk4_css(profile, _ELEVATED)

    assert f"--headerbar-bg-color: {tokens.tools_surface};" in css
    assert f"--sidebar-bg-color: {tokens.sidebar_surface};" in css
    assert f"--window-bg-color: {tokens.base_surface};" in css
    assert f"--card-bg-color: {tokens.card_surface};" in css
    # The junction shades are the toolkit's own, deepened for this mode rather
    # than drawn again beside them.
    assert "--headerbar-shade-color: rgba(0, 0, 0," in css
    assert "--sidebar-shade-color: rgba(0, 0, 0," in css


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_gtk3_addresses_regions_directly(
    variant: ThemeVariant,
) -> None:
    """adw-gtk3 reads the same names, but a name cannot carry a plane here.

    The classic names have to keep the profile's own colors so the palette can
    be read back out of the live theme for the sync, so GTK3 pays for the plane
    model in rules instead, three of them.
    """
    css = generate_gtk3_css(AppearanceProfile.defaults(variant), _ELEVATED)

    for region in ("headerbar", ".sidebar", ".statusbar"):
        assert f"\n{region}" in css
    assert "background-color: @bigstyle_depth_tools_surface;" in css
    assert "background-color: @bigstyle_depth_sidebar_surface;" in css


@pytest.mark.parametrize("look", [Look.SOFT, Look.GLAZED])
@pytest.mark.parametrize("generator", _GENERATORS)
@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_raised_control_lit_above_shaded_below(
    generator: Callable[..., str], variant: ThemeVariant, look: Look
) -> None:
    """A ring where the look draws one, one light source overhead, and two casts.

    A single blurred layer reads as a smudge; a tight contact plus a wide
    ambient with negative spread reads as an object above a surface. The ring
    comes first and is a layer of the same recipe rather than a rule of its own,
    because `box-shadow` is a single property: a separate ring rule replaces the
    bands instead of joining them, and takes the face with them. Soft draws no
    ring: its face and cast carry the shape.
    """
    css = generator(AppearanceProfile.defaults(variant), DepthPreferences(look=look))
    resting = next(
        declarations
        for selectors, declarations in cascade.rules(css)
        if selectors.startswith("button:not(") and "box-shadow" in declarations
    )
    layers = [layer.strip() for layer in resting.split("box-shadow:")[1].split(",\n")]

    if relief_recipe(look).ring:
        # GTK 4 resolves the boundary through `currentColor` so it inverts with an
        # application's own header bar; GTK 3 has no custom properties and keeps
        # the derived tone. (Read back through `gtk4_named`, which spells
        # libadwaita's property as the name it stands for.)
        assert layers.pop(0).startswith(
            (
                "inset 0 0 0 1px var(--border-color)",
                "inset 0 0 0 1px @border_color",
                "inset 0 0 0 1px rgba(",
            )
        )
    assert layers[0].startswith("inset 0 1px 0 rgba(255, 255, 255,")
    assert layers[1].startswith("inset 0 -1px 0 rgba(0, 0, 0,")
    assert len([layer for layer in layers if not layer.startswith("inset")]) == 2


@pytest.mark.parametrize("generator", _GENERATORS)
@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_cavity_reads_the_light_from_inside(
    generator: Callable[..., str], variant: ThemeVariant
) -> None:
    """Dark wall at the top, lit wall at the bottom: a raised face, inverted.

    The offsets are asserted as a direction and a reach, not as literals. Every
    control carries a one pixel boundary hairline in its first and last rows, so a
    measurement has to skip them, and a cue only one pixel deep lives nowhere else:
    at exactly `1px` and `-1px` a location entry measures as *raised*. The cavity
    has to be dark at the top and lit at the bottom, with enough reach to be seen;
    which pixel it starts on is the ladder's business.
    """
    css = _layer(generator, variant)
    cavity = next(
        declarations
        for selectors, declarations in cascade.rules(css)
        if selectors.startswith("entry:not(.flat)") and "box-shadow" in declarations
    )
    layers = [layer.strip() for layer in cavity.split("box-shadow:")[1].split(",\n")]

    walls = [layer for layer in layers if re.match(r"inset 0 \d+px .*rgba\(0, 0, 0,", layer)]
    lips = [layer for layer in layers if re.match(r"inset 0 -\d+px .*rgba\(255, 255, 255,", layer)]
    assert walls, layers
    assert lips, layers
    # And no perimeter. A cavity is identified by the asymmetry of its walls, not
    # by a box: SC 1.4.11 asks 3:1 of the information identifying a component and
    # does not ask for a border, and a ring of equal weight on all four sides
    # destroys the overhead-light cue. A ring that reaches 3:1 on a white entry is
    # rgba(0, 0, 0, 0.42) all the way round, a heavy frame beside Bootstrap's form
    # control at 1.47:1 and libadwaita's at 1.2:1.
    assert not [layer for layer in layers if layer.startswith("inset 0 0 0")], layers
    # One of the two asymmetric cues carries the floor, and which one is the
    # regime's to decide: on a white fill a black wall reaches 3:1 at 42% while a
    # lit lip cannot reach it at all, and on a #1d1d20 fill it is the other way
    # round -- 100% black is 1.25:1 there.
    tokens = derive_depth_tokens(AppearanceProfile.defaults(variant), _ELEVATED)
    carrier = lips if tokens.edge_is_lit else walls
    weight = f"0.{tokens.indicator_edge_alpha:02d}"
    assert any(weight in layer for layer in carrier), (weight, carrier)
    # Reach, so the cue survives the row a measurement cannot read.
    assert any(int(re.search(r"inset 0 (\d+)px", layer).group(1)) >= 2 for layer in walls), walls
    assert any(int(re.search(r"inset 0 -(\d+)px", layer).group(1)) >= 2 for layer in lips), lips
    assert not [
        layer
        for layer in cavity.split("box-shadow:")[1].split(",\n")
        if layer.strip() and not layer.strip().startswith("inset")
    ]


@pytest.mark.parametrize("generator", _GENERATORS)
def test_flat_mode_emits_no_layer(generator: Callable[..., str]) -> None:
    """Choosing flat has to mean the sheet stops existing, not shrinks."""
    css = generator(AppearanceProfile.defaults(ThemeVariant.LIGHT), _FLAT)

    assert "bigstyle_depth_" not in css
    assert "box-shadow" not in css


@pytest.mark.parametrize(
    "preset", [*LIGHT_COLOR_PRESETS, *COLOR_PRESETS], ids=lambda preset: preset.name
)
def test_unset_indicator_visible_on_every_preset(preset: ColorPreset) -> None:
    """A checkbox nobody can see is the one failure this mode cannot afford.

    WCAG 2.1 SC 1.4.11 asks 3:1 of a component's boundary, and a round sixteen
    pixel indicator has no fill and no shaded lower edge to carry it: the ring
    is the whole shape.

    Checked against the view because that is where indicators sit; the raised
    edge is derived against a control plane and does not hold the floor on the
    view for every preset.
    """
    profile = preset.profile()
    tokens = derive_depth_tokens(profile, _ELEVATED)
    view = profile.color(ColorRole.VIEW_BG)
    overlay = "#ffffff" if tokens.edge_is_lit else "#000000"

    ring = mix(overlay, view, tokens.indicator_edge_alpha)

    assert contrast_ratio(ring, view) >= 3.0


@pytest.mark.parametrize("generator", _GENERATORS)
def test_unset_indicator_gets_its_boundary(
    generator: Callable[..., str],
) -> None:
    """The test above proves the tone is derived; this one proves it is emitted.

    GTK 4 does not read the derived token (it substitutes the toolkit's own
    `--border-color`), so the derivation passes whether or not the nodes get it.
    The tone is asserted rather than a perimeter line: a ring of equal weight
    reads as a drawn shape, and on a switch, whose Adwaita slider fills its
    trough to within a pixel, it draws a dark arc along the knob. A fading band
    at the top of the fill is the one surface that follows a circle.
    """
    css = _layer(generator, ThemeVariant.LIGHT)
    unset = {"check", "radio", "switch"}

    carried = {
        node
        for selectors, declarations in cascade.rules(css)
        # The wall is a tone at the very top of the fill, and it has to be a
        # tone: a stop at position 0 that is `transparent` is the exact defect
        # this check exists to catch.
        if (first := re.search(r"to bottom,\s*\n\s+(.+?) 0,", declarations))
        and first.group(1) != "transparent"
        for node in unset
        # A rule for `check:checked` is a different object with a different
        # boundary; only the resting state is under test here.
        if f"{node}:not(:checked)" in selectors
    }

    assert carried == unset, f"sem parede: {sorted(unset - carried)}"


@pytest.mark.parametrize("generator", _GENERATORS)
def test_pill_controls_carry_no_spread_ring(
    generator: Callable[..., str],
) -> None:
    """Where the ring spills, and only there.

    On a switch the ring leaves four small black marks, one at each tangent point
    of its radius; without the ring there are none. The thin troughs are the same
    shape, fully rounded and only a few pixels tall, and take the same treatment.

    A window control disc is *not* in this list. Rendered with the full relief
    and without it, the ringed disc shows a clean continuous outline and the
    other a flat patch: at 24px across, the ring does not spill. A dark mark under
    those buttons is the cast landing on the header bar's fold.

    A window control disc takes no `inset` at all, of any kind, at any weight.
    Rendered side by side: fill gradient only, clean; outer cast only, clean;
    `inset` ring, four short dark spokes standing out of the circle at twelve,
    three, six and nine o'clock. A two pixel ring makes them worse than a one
    pixel ring, which rules out stroke aliasing and points at GTK shaping an
    inset shadow from a rounded rectangle, which touches its inscribed circle at
    exactly those four points. Roundness is what matters, and the mechanism is
    the `inset`, not the ring.
    """
    css = _layer(generator, ThemeVariant.LIGHT)
    round_nodes = ("switch", "> trough")

    for selectors, declarations in cascade.rules(css):
        if "windowcontrols" not in selectors:
            continue
        # Comments in this rule explain why there is no inset; strip them first,
        # or the explanation trips the check it exists to justify.
        assert "inset" not in re.sub(r"/\*.*?\*/", "", declarations, flags=re.DOTALL)

    for selectors, declarations in cascade.rules(css):
        if "inset 0 0 0 1px" not in declarations:
            continue
        # `:checked` on a rectangular button contains "check"; match nodes, not
        # substrings of a state.
        named = {node for node in round_nodes if node in re.sub(r":\w[\w-]*", "", selectors)}
        assert not named, f"{sorted(named)} in {selectors}"


@pytest.mark.parametrize("generator", _GENERATORS)
@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_every_rule_has_a_selector(generator: Callable[..., str], variant: ThemeVariant) -> None:
    """A selector list that ends in a comma takes its whole rule down with it.

    One scripted edit left `}},\\n{{` where `}} {{` belonged, and the sheet then
    carried `check:checked,\\nradio:checked,\\n{ ... }`. GTK answered `Expected a
    valid selector` and dropped the block, so every set checkbox and radio lost
    its relief in silence, because a stylesheet that fails to parse one rule
    still loads. Cheap to check and impossible to notice by eye.
    """
    css = generator(AppearanceProfile.defaults(variant), _ELEVATED)

    for block in css.split("{")[:-1]:
        selectors = block.rsplit("}", 1)[-1]
        cleaned = re.sub(r"/\*.*?\*/", "", selectors, flags=re.DOTALL).strip()
        if not cleaned or cleaned.startswith("@"):
            continue
        # Every item, not just the last one. An empty group puts the comma at
        # the end of a list or at its *front*; GTK refuses both the same way,
        # and drops the whole rule that holds either.
        assert all(item.strip() for item in cleaned.split(",")), cleaned[:120]


@pytest.mark.parametrize("generator", _GENERATORS)
@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_layer_paints_no_fixed_control_tone(
    generator: Callable[..., str], variant: ThemeVariant
) -> None:
    """An application owns the surface its buttons land on; we do not know it.

    Every weight this layer derives is measured against the plane the *desktop*
    publishes. A dark terminal on a light desktop keeps its own header bar, and
    a fill that lifts our shelf by a couple of points turns its buttons into
    opaque white patches.

    So a control gets no fill from us at all. Its boundary and its cast are
    still ours, and the boundary resolves through `currentColor`, which inverts
    with whatever surface it lands on instead of assuming one.
    """
    css = _layer(generator, variant)

    for selectors, declarations in cascade.rules(css):
        if "button" not in selectors and "check" not in selectors:
            continue
        # `re.S`: a fill written as a stack of gradients runs over several lines.
        fill = re.search(r"(?ms)^\s*background-image\s*:\s*(.+?);", declarations)
        if fill is None or fill.group(1).strip() == "none":
            continue
        lit = [float(w) for w in re.findall(r"rgba\(255, 255, 255, ([\d.]+)\)", fill.group(1))]
        shade = [float(w) for w in re.findall(r"rgba\(0, 0, 0, ([\d.]+)\)", fill.group(1))]
        # The ceiling is asymmetric because each regime has a dead side: on a
        # near-black bar white at 35% turns a button into a white patch while
        # black at 35% barely moves it, and on a white surface the two swap.
        # Two empty lists pass: a fill of `currentColor` inverts with its surface.
        assert max(lit, default=0.0) <= 0.15, f"{selectors}: lit {fill.group(1)}"
        assert max(shade, default=0.0) <= 0.35, f"{selectors}: shade {fill.group(1)}"


@pytest.mark.parametrize("generator", _GENERATORS, ids=["gtk3", "gtk4"])
@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_status_bar_carries_no_plane(generator: Callable[..., str], variant: ThemeVariant) -> None:
    """The node is narrower than the bar it looks like, in both variants.

    Thunar insets its status bar ten pixels inside a parent that paints nothing,
    so a plane put on this node reads as a panel with the window color showing
    down both sides: in the light Elevated footer, three tones across one band,
    with a ten-pixel strip of window color where the status text begins. No
    color for that plane fixes it; the node owns no plane. Where the footer
    really is the full width of a bar, Nemo builds it out of a toolbar and the
    toolbar rule owns it.
    """
    profile = AppearanceProfile.defaults(variant)
    css = generator(profile, _ELEVATED)

    for selectors, declarations in cascade.rules(css):
        if not re.search(r"(^|[\s,])\.?statusbar\s*(,|$)", selectors):
            continue
        assert "background-color: transparent" in declarations, selectors
        assert "background-image: none" in declarations, selectors
        assert "box-shadow: none" in declarations, selectors


# Module boundaries. Color and light each define a node in one place, and
# what an application needs lives in one module beside the probe that found
# it; breaking either rule causes the defects the GTK 3 theming guide
# describes. These tests are the boundaries stated as code.

_SOURCE = pathlib.Path(gtk.__file__).parent
_APPLICATION_MARKERS = (
    "nemo",
    "nautilus",
    "thunar",
    "shortcuts-pane",
    "places-treeview",
    "placessidebar",
    "path-bar",
    "sidebar-item",
    "standard-view",
)


@pytest.mark.parametrize("variant", list(ThemeVariant))
@pytest.mark.parametrize("look", list(Look))
def test_app_nodes_declared_in_app_fixes(variant: ThemeVariant, look: Look) -> None:
    """A node one application ships is knowledge, and knowledge needs one home.

    `docs/gtk3-theming-guide.md` §10: these selectors are found by painting each
    candidate a unique color and reading back which pixels changed, and two of
    them contradicted the obvious guess: the wide area of a path bar is the
    container rather than a stretched button, and a tree view's selected row is
    the view node itself. Notes like these are only useful where the selector
    is.
    """
    declared = (_SOURCE / "app_fixes.py").read_text()
    profile = AppearanceProfile.defaults(variant)
    preferences = DepthPreferences(look=look)

    for generator in _GENERATORS:
        css = generator(profile, preferences)
        for marker in _APPLICATION_MARKERS:
            if marker in css:
                assert marker in declared, f"{marker} reaches the sheet but is not in app_fixes.py"


def test_palette_and_relief_stay_separate() -> None:
    """Color is a value the theme reads by name; relief is a rule of ours.

    Keeping them apart is what stops the two halves of a selection from being
    stated in different places, which is the failure the guide's §5 describes.
    """
    palette = "".join((_SOURCE / name).read_text() for name in ("palette.py", "accessibility.py"))
    relief = "".join(
        (_SOURCE / name).read_text() for name in ("relief.py", "elevated.py", "buttons.py")
    )

    assert "box-shadow" not in palette
    # The relief layer may name the planes it derives; what it may not do is
    # state either half of a color pair the palette owns.
    assert "@accent_fg_color" not in relief
    assert "@accent_bg_color" not in relief


@pytest.mark.parametrize(
    "preset",
    [*LIGHT_COLOR_PRESETS, *COLOR_PRESETS],
    ids=lambda preset: preset.name,
)
def test_toolkit_boundary_clears_floor_everywhere(
    preset: ColorPreset,
) -> None:
    """WCAG 2.2 SC 1.4.11, stated as arithmetic over the planes we actually name.

    `--border-opacity` is one number, applied to `currentColor`, and libadwaita
    derives every boundary it draws from it: entries, cards, separators, linked
    groups, sidebars. Derived against the view alone at a floor of 2.5, it
    gives a text field on dark chrome a 1.43:1 boundary and a fill 1.02:1 from
    the bar. A boundary failing on a surface this program publishes is a defect
    here; exceeding 3:1 on a substrate it does not control, such as a
    near-black header bar an *application* owns, is not. So the floor is 3 and
    the weight is the worst of our own planes, which costs one percent over the
    view alone and holds for all twenty-two.

    Asserted at `STRONG` rather than at the default, and that is a trade rather
    than a loosening. Held at every amount, this number draws a dark contour
    that stays intense while the relief around it goes quiet, which is a real
    defect of its own: a control the light has left, still wearing a
    full-weight box, reads as a rectangle somebody drew. It is one
    number and libadwaita draws every boundary from it, so it cannot be eased
    for a button alone.

    What holds at every amount is the *directional* edge, `control_edge_alpha`,
    the shaded side underneath a light palette's control, which is the one the
    criterion is actually about and which the hairline test beside this one
    guards. This one is the perimeter ring on all four sides, and the person
    choosing a quieter amount is choosing a quieter ring: rendered on the light
    default, the three steps measure 1.71:1, 2.27:1 and 2.93:1 against the shelf.
    """
    profile = preset.profile()
    strong = _ELEVATED
    tokens = derive_depth_tokens(profile, strong)
    planes = (
        (profile.color(ColorRole.VIEW_FG), profile.color(ColorRole.VIEW_BG)),
        (profile.color(ColorRole.HEADERBAR_FG), tokens.tools_surface),
        (profile.color(ColorRole.HEADERBAR_FG), tokens.tools_inset_surface),
        (profile.color(ColorRole.CARD_FG), tokens.card_surface),
    )
    published = int(
        re.search(r"--border-opacity: (\d+)%", generate_gtk4_css(profile, strong)).group(1)
    )

    for overlay, face in planes:
        ratio = contrast_ratio(mix(overlay, face, published), face)
        assert ratio >= 3.0, f"{overlay} on {face} at {published}% is {ratio:.2f}:1"


@pytest.mark.parametrize("variant", list(ThemeVariant))
@pytest.mark.parametrize("generate", (generate_gtk3_css, generate_gtk4_css))
def test_focused_card_ring_lighter_than_button(generate, variant) -> None:
    """A card cannot wear an accent fill, so it does not pay for a ring that can.

    Both rules have to exist and they have to be disjoint: a card is a button by
    node, so without the exclusion the button rule reaches it too and the two
    have equal specificity: whichever GTK resolves last wins, which is not a
    contract. The rendered cost of losing this was a near-black loop drawn around
    a theme tile six times a button's area.
    """
    css = re.sub(
        r"/\*.*?\*/", "", generate(AppearanceProfile.defaults(variant), _ELEVATED), flags=re.DOTALL
    )
    rules = {
        selector.strip(): body
        for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
        if "focus" in selector
    }
    card = next(
        (body for selector, body in rules.items() if "button.card" in selector),
        None,
    )
    assert card is not None, "no focus rule reaches a card"
    assert "@bigstyle_depth_card_focus" in card, card.strip()

    # The plain `button` element, not `splitbutton` or `menubutton`: a composite
    # carries the chrome tone too and is never a card.
    buttons = [
        selector
        for selector, body in rules.items()
        if "@bigstyle_depth_toolbar_focus" in body and re.search(r"(^|[\s,])button:not\(", selector)
    ]
    assert buttons, "no button focus rule carries the searched chrome tone"
    for selector in buttons:
        assert ":not(.card)" in selector, selector


# A card face the derived accent ring cannot be seen on: 2.87:1, just under the
# floor, which is where a guard has to hold if it holds anywhere.
_UNSEEABLE_CARD = "#133156"


def test_card_ring_skips_invisible_accent() -> None:
    """A focus indicator nobody can see is the defect this module exists to prevent."""
    tokens = replace(
        derive_depth_tokens(AppearanceProfile.defaults(ThemeVariant.LIGHT), _ELEVATED),
        card_surface=_UNSEEABLE_CARD,
    )
    assert contrast_ratio(tokens.focus_ring, _UNSEEABLE_CARD) < 3.0
    assert contrast_ratio(card_focus_color(tokens), _UNSEEABLE_CARD) >= 3.0


@pytest.mark.parametrize("generate", (generate_gtk3_css, generate_gtk4_css))
def test_colored_button_still_gets_a_body(generate) -> None:
    """A semantic button stands on the shelf like every other control.

    An exclusion that keeps a palette-derived face off an accent fill must not sit
    inside the negation chain the whole raised rung shares: there it takes the
    face *and* the bands from `.suggested-action`, and a colored key paints one
    flat color down its whole body beside neutral keys that sweep from light to
    dark, with no relief in the mode whose subject is depth.

    A rendered check cannot own this one: the gallery's semantic references carry
    `.opaque` and its suggested menu button sweeps 0.06 from its own glyph, so a
    pixel assertion there passes with the exclusion in place. The question is
    which selectors exclude the class, and that is what this asserts.

    The rule that paints the button face excludes none of libadwaita's three
    names for a button that carries a color: `.suggested-action`,
    `.destructive-action` and `.opaque`.
    """
    css = re.sub(
        r"/\*.*?\*/",
        "",
        # Glazed is the look with a face; soft has only bands and a cast.
        generate(
            AppearanceProfile.defaults(ThemeVariant.LIGHT), DepthPreferences(look=Look.GLAZED)
        ),
        flags=re.DOTALL,
    )
    faces = [
        selector
        for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
        if re.search(r"(?m)^\s*background-image:\s*linear-gradient", body)
    ]
    assert faces, "no rule paints a face"
    reaching = [
        part
        for selector in faces
        for part in " ".join(selector.split()).split(", ")
        if part.startswith("button")
        and ":not(.suggested-action)" not in part
        and ":not(.opaque)" not in part
    ]
    assert reaching, f"no face reaches a semantic button: {faces}"


@pytest.mark.parametrize("generate", (generate_gtk3_css, generate_gtk4_css))
@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_untouched_bar_reports_its_real_color(generate, variant) -> None:
    """Switching the frame off is not only about the paint.

    `--border-opacity` and every control face on that bar are derived against
    `tools_surface`, so a bar this layer has stopped painting has to report the
    color it really has. Reporting the stepped one would calibrate its buttons
    against a plane nobody can see.

    The rule itself stays and gives up its treatment instead of disappearing.
    Dropping it outright renders the whole sidebar black: nothing paints behind
    these nodes in this mode, because the compatibility block that fills them is
    emitted only in the flat one.
    """
    # Bars the color of the window, so the mode has to step them.
    default = AppearanceProfile.defaults(variant)
    window = default.color(ColorRole.WINDOW_BG)
    profile = default.with_changes(
        colors={**default.colors, ColorRole.HEADERBAR_BG: window, ColorRole.SIDEBAR_BG: window}
    )
    flat = derive_depth_tokens(profile, DepthPreferences(look=Look.FLAT))
    floating = DepthPreferences(look=Look.SOFT, layout=Layout.FLOATING)
    left_alone = derive_depth_tokens(profile, floating)
    painted = derive_depth_tokens(profile, _ELEVATED)

    assert left_alone.tools_surface == flat.tools_surface
    assert painted.tools_surface != flat.tools_surface

    css = generate(profile, floating)
    for selectors, declarations in cascade.rules(css):
        if not selectors.startswith("headerbar,"):
            continue
        assert "background-color:" in declarations, selectors
        assert "background-image:" not in declarations, selectors
        assert "box-shadow:" not in declarations, selectors


@pytest.mark.parametrize("generate", (generate_gtk3_css, generate_gtk4_css))
@pytest.mark.parametrize("surface", ["headerbar", "sidebar"])
def test_region_paints_at_its_percentage(generate, surface) -> None:
    """A per-region percentage that reaches the sheet, not only the settings file.

    `SurfaceOpacity` carries one number per surface, and each reaches the sheet
    in every look.
    """
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)
    opaque = generate(profile, _ELEVATED)
    # A bar lies on the window's plane and is never more see-through than it.
    translucent = generate(
        profile.with_changes(surface_opacity=SurfaceOpacity(**{surface: 80}, window=70)),
        _ELEVATED,
    )

    assert f"{surface}_bg_color" in opaque
    assert opaque != translucent
    assert "0.80" in translucent


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_gtk4_publishes_the_header_sweep(variant: ThemeVariant) -> None:
    """Title bars drawn outside GTK read the sweep the header bars paint."""
    css = generate_gtk4_css(AppearanceProfile.defaults(variant), _ELEVATED)

    lit = re.search(r"--bigstyle-sweep-lit: (rgba\([^)]*\));", css)
    shade = re.search(r"--bigstyle-sweep-shade: (rgba\([^)]*\));", css)
    assert lit and shade
    assert f"linear-gradient(to bottom, {lit[1]} 0, {shade[1]} " in css


def test_flat_headers_publish_no_sweep() -> None:
    """Floating and layers lay the header bars flat, and the title bars with them."""
    floating = replace(_ELEVATED, layout=Layout.FLOATING)
    css = generate_gtk4_css(AppearanceProfile.defaults(ThemeVariant.LIGHT), floating)

    published = re.findall(r"--bigstyle-sweep-(?:lit|shade): ([^;]+);", css)
    assert published and set(published[-2:]) == {"transparent"}


@pytest.mark.parametrize("generator", _GENERATORS)
@pytest.mark.parametrize("look", _RELIEF_LOOKS)
def test_nested_toolbars_take_no_plane(generator: Callable[..., str], look: Look) -> None:
    """A tool bar in a header bar or in another tool bar lies on the outer bar's plane."""
    css = generator(AppearanceProfile.defaults(ThemeVariant.LIGHT), DepthPreferences(look=look))
    for state in ((), ("backdrop",)):
        outer = cascade.node("box.toolbar", *state)
        assert cascade.resolve(css, [cascade.node("window"), outer], "background-image") != "none"
        for bar in ("headerbar", "box.toolbar"):
            path = [
                cascade.node("window"),
                cascade.node(bar, *state),
                cascade.node("box.toolbar", *state),
            ]
            assert cascade.resolve(css, path, "background-color") == "transparent", (bar, state)
            assert cascade.resolve(css, path, "background-image") == "none", (bar, state)
            assert cascade.resolve(css, path, "box-shadow") == "none", (bar, state)
