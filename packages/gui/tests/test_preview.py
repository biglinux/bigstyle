import re

from bigstyle.depth import DepthPreferences, Look
from bigstyle.model import AppearanceProfile, SurfaceOpacity, ThemeVariant
from bigstyle.presets import LIGHT_COLOR_PRESETS
from bigstyle_gui.editor import _COLOR_GROUPS
from bigstyle_gui.preview import EDITABLE_REGIONS, profile_css
from bigstyle_gui.profile_state import COLOR_TITLES

# Stock Adwaita planes: #ebebed bars on a #fafafb window, #323237 text.
ADWAITA = next(preset for preset in LIGHT_COLOR_PRESETS if preset.name == "Adwaita").profile()


def test_preview_css_applies_independent_surface_opacity() -> None:
    profile = ADWAITA.with_changes(
        surface_opacity=SurfaceOpacity(headerbar=72, sidebar=84, window=70)
    )

    css = profile_css(profile, ".test-preview")

    assert "background: alpha(#ebebed, 0.72);" in css
    assert "background: alpha(#ebebed, 0.84);" in css
    assert "color: #323237;" in css


def test_opaque_defaults_stay_plain_colors() -> None:
    profile = ADWAITA

    css = profile_css(profile, ".test-preview")

    assert "background: #ffffff;" in css
    assert "background: #ebebed;" in css


def test_preview_renders_every_depth_semantic() -> None:
    depth = DepthPreferences(look=Look.SOFT)

    css = profile_css(AppearanceProfile.defaults(ThemeVariant.DARK), ".test-preview", depth)

    for semantic in (
        "preview-tools",
        "preview-header",
        "preview-menubar",
        "preview-toolbar",
        "preview-sidebar",
        "preview-content",
        "preview-statusbar",
        "preview-card",
        "preview-tab",
        "preview-button",
        "pressed",
        "disabled",
        "destructive-action",
        "preview-field",
        "preview-dropdown",
        "preview-spin",
        "preview-check",
        "preview-switch",
        "preview-range",
        "preview-overlay",
        "preview-selection",
        "preview-focus",
    ):
        assert semantic in css
    assert "bigstyle_depth" not in css
    assert "box-shadow:" in css
    assert "0 0 0 3px" in css


def test_elevated_relief_covers_regions_and_controls() -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)
    adwaita = profile_css(
        profile,
        ".adwaita-preview",
        DepthPreferences(look=Look.FLAT),
    )
    elevated = profile_css(
        profile,
        ".elevated-preview",
        DepthPreferences(look=Look.SOFT),
    )

    for signature in (
        "inset 0 1px 0 rgba(255, 255, 255,",
        "inset 0 -1px 0 rgba(0, 0, 0,",
        "px rgba(0, 0, 0,",
    ):
        assert signature in elevated
        assert signature not in adwaita
    assert ".preview-button.pressed" in elevated


def test_focus_depth_off_by_default() -> None:
    css = profile_css(AppearanceProfile.defaults(ThemeVariant.LIGHT), ".test-preview")

    assert "outline: none;" in css


def test_elevated_controls_and_cards_layer_depth() -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)
    elevated = profile_css(
        profile,
        ".elevated-preview",
        DepthPreferences(look=Look.SOFT),
    )
    adwaita = profile_css(
        profile,
        ".adwaita-preview",
        DepthPreferences(look=Look.FLAT),
    )

    for signature in (
        "inset 0 1px 0 rgba(255, 255, 255,",
        "inset 0 -1px 0 rgba(0, 0, 0,",
        "inset 0 2px",
        "px rgba(0, 0, 0,",
    ):
        assert signature in elevated
        assert signature not in adwaita


def test_raised_dropdown_and_inset_spin_field() -> None:
    css = profile_css(
        AppearanceProfile.defaults(ThemeVariant.LIGHT),
        ".elevated-preview",
        DepthPreferences(look=Look.SOFT),
    )
    dropdown = css.split(".preview-dropdown {", maxsplit=1)[1].split("}", maxsplit=1)[0]
    spin = css.split(".preview-spin {", maxsplit=1)[1].split("}", maxsplit=1)[0]

    # A dropdown stands on its plane and a spin field is cut into it: the two
    # carry the same light read from opposite sides.
    assert "inset 0 1px 0 rgba(255, 255, 255," in dropdown
    assert "inset 0 -1px 0 rgba(0, 0, 0," in dropdown
    # A cavity is dark at the top; the offset is the ladder's, not this test's: a one
    # pixel cue sits in the row every measurement has to skip. See
    # `test_cavity_reads_the_light_from_inside`.
    assert re.search(r"inset 0 \dpx .*rgba\(0, 0, 0,", spin)
    assert re.search(r"inset 0 -\dpx .*rgba\(255, 255, 255,", spin)


def test_elevated_edges_selection_and_default_action() -> None:
    elevated = profile_css(
        AppearanceProfile.defaults(ThemeVariant.LIGHT),
        ".elevated-preview",
        DepthPreferences(look=Look.SOFT),
    )
    adwaita = profile_css(
        AppearanceProfile.defaults(ThemeVariant.LIGHT),
        ".adwaita-preview",
        DepthPreferences(look=Look.FLAT),
    )

    assert "preview-selection:dir(ltr)" in elevated
    assert "preview-selection:dir(rtl)" in elevated
    assert "inset 3px 0" in elevated
    assert "preview-button.default-action" in elevated
    default_rule = elevated.split(".preview-button.default-action {", maxsplit=1)[1].split(
        "}", maxsplit=1
    )[0]
    assert "background-image: linear-gradient(" in default_rule
    assert "inset 0 1px 0 rgba(255, 255, 255," in default_rule
    assert "inset 0 -1px 0 rgba(0, 0, 0," in default_rule
    assert "#1c71d8" not in default_rule
    tools = elevated.split(".preview-tools {", maxsplit=1)[1].split("}", maxsplit=1)[0]
    toolbar = elevated.split(".preview-toolbar {", maxsplit=1)[1].split("}", maxsplit=1)[0]
    sidebar = elevated.split(".preview-sidebar:dir(ltr) {", maxsplit=1)[1].split("}", maxsplit=1)[0]
    status = elevated.split(".preview-statusbar {", maxsplit=1)[1].split("}", maxsplit=1)[0]
    assert "border-bottom: 1px solid" not in tools
    assert "border-right: 1px solid" not in sidebar
    assert "border-top: 1px solid" not in status
    # The frame marks its junction with a drawn line and drops a short cast on
    # the content below it.
    # The fold is laid on the page rather than inset into the frame: an inset
    # wall is a step that starts and stops inside one pixel of the plane, and it
    # read as a black rule across the window. On the content side the same
    # weight begins the falloff the cast already draws.
    assert "box-shadow: 0 1px 0 rgba(0, 0, 0," in toolbar
    assert "inset 0 -1px" not in toolbar
    assert "px rgba(0, 0, 0," in toolbar
    assert "background-image: none;" in tools
    assert "linear-gradient(" not in tools
    assert "background-image: none;" in toolbar
    assert "linear-gradient(" not in toolbar
    assert "background-image: none;" in sidebar
    assert "linear-gradient(" not in sidebar
    assert "margin: 8px 0 8px 6px;" in sidebar
    assert "border-radius: 0 10px 10px 0;" in sidebar
    assert "box-shadow: 1px 0 0 rgba(0, 0, 0," in sidebar
    assert "px rgba(0, 0, 0," in sidebar
    selected_sidebar = elevated.split(".preview-navigation.selected {", maxsplit=1)[1].split(
        "}", maxsplit=1
    )[0]
    # The current row: an accent tint, a bar of the accent and bold ink.
    assert "background-image: linear-gradient(#2b63cf, #2b63cf);" in selected_sidebar
    assert "color: #202733;" in selected_sidebar
    assert "font-weight: 700;" in selected_sidebar
    assert "inset 0 1px" in selected_sidebar
    assert "inset 0 -1px 0 rgba(0, 0, 0," in selected_sidebar
    assert "inset 0 1px" in status
    assert "preview-selection:dir(ltr)" not in adwaita


def test_focus_keeps_raised_and_inset_roles() -> None:
    css = profile_css(
        AppearanceProfile.defaults(ThemeVariant.DARK),
        ".elevated-preview",
        DepthPreferences(look=Look.SOFT),
    )

    raised = css.split(".preview-button.preview-focus {", maxsplit=1)[1].split("}", maxsplit=1)[0]
    inset = css.split(".preview-field.preview-focus {", maxsplit=1)[1].split("}", maxsplit=1)[0]

    for rule in (raised, inset):
        assert "0 0 0 1px" in rule
        assert "0 0 0 3px" in rule
        assert "outline: none" in rule
    assert "inset 0 1px 0 rgba(255, 255, 255," in raised
    # The cast, in the hue of the window plane.
    assert re.search(r"px rgba\(\d+, \d+, \d+, 0\.\d\d\)$", raised.split(";")[0], re.MULTILINE)
    assert re.search(r"inset 0 \dpx .*rgba\(0, 0, 0,", inset)


def test_every_editable_region_is_painted() -> None:
    """A region that names a class the sheet does not carry is a dead click target.

    The map's regions are addressed by CSS class, so renaming one in the sheet
    leaves the widget focusable, tooltipped and announced, yet painted in
    whatever its parent happens to be. The failure is silent in both directions,
    which is what makes it worth one assertion.
    """
    css = profile_css(AppearanceProfile.defaults(ThemeVariant.LIGHT), ".test-preview")

    for css_class, role in EDITABLE_REGIONS:
        assert f".test-preview .{css_class}" in css, css_class
        assert role in COLOR_TITLES, role


def test_every_listed_color_has_a_name() -> None:
    """The list and the map read one vocabulary, so one missing name breaks both."""
    for _group_title, roles in _COLOR_GROUPS:
        for role in roles:
            assert role in COLOR_TITLES, role


def test_preview_sheet_resolves_every_placeholder() -> None:
    """An unresolved placeholder costs the whole declaration, not just itself.

    GTK reads `@BIGSTYLE_EDGE` as a named color, chokes on the `@` after it, and
    drops the entire `box-shadow` -- so the symptom is a preview with no relief,
    which looks exactly like a preview of a theme that has none. It shipped that
    way; nothing failed, because nothing looked.
    """
    for variant in ThemeVariant:
        css = profile_css(
            AppearanceProfile.defaults(variant),
            ".test-preview",
            DepthPreferences(look=Look.SOFT),
        )
        assert "@BIGSTYLE" not in css, css[css.index("@BIGSTYLE") - 80 :][:160]
        assert "__" not in css, css[css.index("__") - 80 :][:160]
        assert "var(--" not in css, "a scoped provider cannot see the desktop's properties"
