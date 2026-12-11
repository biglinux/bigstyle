import itertools
import math
import re
import signal
from pathlib import Path

import pytest
from bigstyle.appearance import ACCENTS, all_profile_entries
from bigstyle.color_math import (
    apca_contrast,
    contrast_ratio,
    hex_to_rgb,
    mix,
    oklch,
    perceptual_lightness,
    rgb_to_hex,
)
from bigstyle.contrast import high_contrast, high_contrast_edge, role_refusals
from bigstyle.depth import DepthPreferences, Layout, Look, window_surface
from bigstyle.desktop import scheme_path, style_plan
from bigstyle.gtk import (
    contrast_layer,
    generate_gtk3_contrast_css,
    generate_gtk4_css,
    generate_gtk4_sheet,
    gtk4_as_variables,
    root_declarations,
)
from bigstyle.kde import CONTRAST_SCHEME_NAME
from bigstyle.model import (
    TEXT_CONTRAST_FLOOR,
    AppearanceProfile,
    ColorRole,
    SurfaceOpacity,
    ThemeVariant,
)
from bigstyle.palette import (
    CURRENT_ROW_PLANES,
    STOCK_DIM_OPACITY,
    color_tokens,
    dim_opacity,
    reading_opacity,
    role_palette,
    sidebar_surface,
    text_pairs,
)
from bigstyle.presets import COLOR_PRESETS, LIGHT_COLOR_PRESETS, ColorPreset, with_accent
from bigstyle.transaction import UserPaths

PRESETS = (*LIGHT_COLOR_PRESETS, *COLOR_PRESETS)
DEPTHS = [DepthPreferences(look, layout) for look, layout in itertools.product(Look, Layout)]


@pytest.mark.parametrize("preset", PRESETS, ids=lambda preset: preset.name)
def test_text_reads_at_seven_to_one(preset: ColorPreset) -> None:
    profile = preset.profile()
    for depth in DEPTHS:
        contrasted = high_contrast(profile, depth)
        edge = high_contrast_edge(contrasted, depth)
        for text, plane in text_pairs(contrasted, depth):
            # On the plane and on a resting button or entry, a tenth of the text over it.
            assert contrast_ratio(text, plane) >= 7, (depth, text, plane)
            assert contrast_ratio(text, mix(text, plane, 10)) >= 7, (depth, text, plane)
            assert contrast_ratio(mix(text, plane, edge), plane) >= 3, (depth, text, plane)


HIGH_CONTRAST_PROFILES = [
    AppearanceProfile.defaults(ThemeVariant.LIGHT),
    AppearanceProfile.defaults(ThemeVariant.DARK),
    *(preset.profile() for preset in PRESETS),
]


def _contrast_layer_of(profile: AppearanceProfile, depth: DepthPreferences) -> str:
    """Return what GTK 4 reads at high contrast for `profile`'s own scheme, the layer last."""
    sheet = generate_gtk4_sheet(profile, depth)
    scheme = f"(prefers-color-scheme: {profile.variant.value})"
    normal = sheet.index(f"{scheme} {{")
    layer = sheet.index(f"{scheme} and (prefers-contrast")
    top_level = re.compile(r"\n@media \(prefers-(?:color-scheme|reduced-motion)")
    ends = (top_level.search(sheet, start + 1) for start in (normal, layer))
    return "".join(
        sheet[start : end.start() if end else None]
        for start, end in zip((normal, layer), ends, strict=True)
    )


_CURRENT_ROW_TINT = re.compile(
    r"\n(?P<selector>[^{}\s][^{}]*?) \{\s*--bigstyle-sidebar-current: "
    r"alpha\(var\(--accent-bg-color\), (?P<alpha>[\d.]+)\)"
)


@pytest.mark.parametrize("profile", HIGH_CONTRAST_PROFILES, ids=lambda profile: profile.name)
def test_current_row_reads_on_each_plane(profile: AppearanceProfile) -> None:
    """A sidebar list's current row holds its text's ratio and a 3:1 accent bar on every plane.

    The list sits on its pane, the window, a view, a card, a popover or a dialog.
    """
    depth = DepthPreferences.defaults()
    contrasted = _contrast_layer_of(profile, depth)
    normal = contrasted[: contrasted.index("and (prefers-contrast")]
    for css, drawn, floor in (
        (normal, profile, TEXT_CONTRAST_FLOOR),
        (contrasted, high_contrast(profile, depth), 7),
    ):
        planes = {":root": window_surface(drawn, depth)}
        for role, nodes in CURRENT_ROW_PLANES:
            if role is ColorRole.SIDEBAR_BG:
                planes[nodes[0]] = sidebar_surface(drawn, depth)
            else:
                planes[nodes[0]] = drawn.color(role)
        # A later rule for a node replaces an earlier one, as in GTK; high
        # contrast merges what it changes on `:root` into a block of its own.
        tints = {m["selector"].split(",")[0]: m["alpha"] for m in _CURRENT_ROW_TINT.finditer(css)}
        root = re.fullmatch(
            r"alpha\(var\(--accent-bg-color\), ([\d.]+)\)",
            root_declarations(css)["--bigstyle-sidebar-current"],
        )
        assert root is not None
        tints[":root"] = root[1]
        assert tints.keys() == planes.keys(), tints
        ink, accent, fill = (
            drawn.color(role)
            for role in (ColorRole.SIDEBAR_FG, ColorRole.ACCENT, ColorRole.ACCENT_BG)
        )
        # A view under the window's tint.
        for node, plane in (*planes.items(), (":root", drawn.color(ColorRole.VIEW_BG))):
            for face in _rounded_fills(fill, plane, round(float(tints[node]) * 100)):
                assert contrast_ratio(ink, face) >= floor, (node, face, floor)
                assert contrast_ratio(accent, face) >= 3, (node, face)
    legible = high_contrast(profile, depth)
    gtk3 = re.findall(
        r"alpha\(@accent_bg_color, ([\d.]+)\)", generate_gtk3_contrast_css(profile, depth)
    )
    face = mix(
        legible.color(ColorRole.ACCENT_BG),
        sidebar_surface(legible, depth),
        round(float(gtk3[-1]) * 100),
    )
    assert contrast_ratio(legible.color(ColorRole.SIDEBAR_FG), face) >= 7, gtk3[-1]


def _rounded_fills(front: str, plane: str, weight: int = 10) -> set[str]:
    """Return `weight` percent of `front` over `plane` as renderers rounding down and up draw it."""
    exact = [
        (ink * weight + under * (100 - weight)) / 100
        for ink, under in zip(hex_to_rgb(front), hex_to_rgb(plane), strict=True)
    ]
    return {rgb_to_hex(*map(math.floor, exact)), rgb_to_hex(*map(math.ceil, exact))}


@pytest.mark.parametrize("preset", PRESETS, ids=lambda preset: preset.name)
def test_text_reads_on_rendered_fills(preset: ColorPreset) -> None:
    """A resting button or a toggle group's unchosen options hold 7:1 however the fill rounds.

    GSK's GL renderer drew Big Escuro's toggle group at #4e555f under #f3f6f8,
    6.94:1, where the exact mix rounded down gives 7.02:1.
    """
    profile = preset.profile()
    for depth in DEPTHS:
        contrasted = high_contrast(profile, depth)
        for text, plane in text_pairs(contrasted, depth):
            for fill in _rounded_fills(text, plane):
                assert contrast_ratio(text, fill) >= 7, (depth, text, fill)


@pytest.mark.parametrize("preset", PRESETS, ids=lambda preset: preset.name)
def test_high_contrast_banner_reads_at_seven(preset: ColorPreset) -> None:
    """A banner's text and the buttons on it hold 7:1.

    libadwaita 1.10 lays #7d7d83 at 30% over the window or the sidebar under
    a banner; BigStyle's under a header bar is 7% of the bar's text.
    """
    profile = preset.profile()
    for depth in DEPTHS:
        contrasted = high_contrast(profile, depth)
        color = contrasted.color
        banners = [
            (color(ColorRole.WINDOW_FG), mix("#7d7d83", color(ColorRole.WINDOW_BG), 30)),
            (color(ColorRole.SIDEBAR_FG), mix("#7d7d83", color(ColorRole.SIDEBAR_BG), 30)),
            (
                color(ColorRole.HEADERBAR_FG),
                mix(color(ColorRole.HEADERBAR_FG), color(ColorRole.HEADERBAR_BG), 7),
            ),
        ]
        for text, banner in banners:
            for under in (banner, *_rounded_fills(text, banner)):
                assert contrast_ratio(text, under) >= 7, (depth, text, under)


@pytest.mark.parametrize("profile", HIGH_CONTRAST_PROFILES, ids=lambda profile: profile.name)
def test_status_text_reads_at_seven(profile: AppearanceProfile) -> None:
    """`.success`, `.warning`, `.error` and destructive text hold 7:1 on every plane."""
    depth = DepthPreferences.defaults()
    legible = high_contrast(profile, depth)
    planes = [
        legible.color(role)
        for role in (
            ColorRole.WINDOW_BG,
            ColorRole.VIEW_BG,
            ColorRole.CARD_BG,
            ColorRole.POPOVER_BG,
            ColorRole.DIALOG_BG,
        )
    ]
    gtk4 = _contrast_layer_of(profile, depth)
    gtk3 = generate_gtk3_contrast_css(profile, depth)
    for status in ("success", "warning", "error", "destructive"):
        published = (
            re.findall(rf"--{status}-color: (#\w+);", gtk4)[-1],
            re.findall(rf"@define-color {status}_color (#\w+);", gtk3)[-1],
        )
        for color in published:
            for plane in planes:
                assert contrast_ratio(color, plane) >= 7, (status, color, plane)


_DESTRUCTIVE_FILL = re.compile(
    r"button\.destructive-action:not\(\.flat\)(?P<state>[^{]*)\{\s*"
    r"background-color: color-mix\(in srgb, (?P<fill>#\w+) (?P<weight>\d+)%, transparent\)"
)


@pytest.mark.parametrize("profile", HIGH_CONTRAST_PROFILES, ids=lambda profile: profile.name)
def test_destructive_label_reads_on_its_button(profile: AppearanceProfile) -> None:
    """A destructive button's label clears the floor on its resting, hovered and pressed fill."""
    depth = DepthPreferences.defaults()
    contrasted = _contrast_layer_of(profile, depth)
    normal = contrasted[: contrasted.index("and (prefers-contrast")]
    for css, drawn, floor in (
        (normal, profile, TEXT_CONTRAST_FLOOR),
        (contrasted, high_contrast(profile, depth), 7),
    ):
        label = re.findall(r"--destructive-color: (#\w+);", css)[-1]
        # A later rule for a state replaces an earlier one, as in GTK.
        fills = {m["state"]: (m["fill"], int(m["weight"])) for m in _DESTRUCTIVE_FILL.finditer(css)}
        assert len(fills) == 3, fills
        for fill, weight in fills.values():
            for role in (
                ColorRole.WINDOW_BG,
                ColorRole.VIEW_BG,
                ColorRole.CARD_BG,
                ColorRole.POPOVER_BG,
                ColorRole.DIALOG_BG,
            ):
                under = mix(fill, drawn.color(role), weight)
                assert contrast_ratio(label, under) >= floor, (label, under, floor)


def test_destructive_label_is_the_themes() -> None:
    """The tint names its label too: a program's own label color, white for a
    fill of its own, would stay on the tint at a lower priority than the sheet."""
    sheet = generate_gtk4_sheet(HIGH_CONTRAST_PROFILES[0], DepthPreferences.defaults())
    rule = re.search(r"button\.destructive-action:not\(\.flat\) \{([^}]*)\}", sheet)
    assert rule is not None
    assert "color: var(--destructive-color);" in rule[1], rule[1]


@pytest.mark.parametrize("profile", HIGH_CONTRAST_PROFILES, ids=lambda profile: profile.name)
def test_placeholder_reads_on_its_field(profile: AppearanceProfile) -> None:
    """A text field's placeholder clears both floors on the field's fill, a tenth of the text."""
    depth = DepthPreferences.defaults()
    sheet = generate_gtk4_sheet(profile, depth)
    scheme = sheet[sheet.index(f"(prefers-color-scheme: {profile.variant.value}) {{") :]
    found = re.search(r"entry > text,\s*spinbutton > text \{\s*--dim-opacity: (\d+)%", scheme)
    assert found is not None
    fields = [(ink, mix(ink, plane, 10)) for ink, plane in text_pairs(profile, depth)]
    opacity = int(found[1])
    if not _dim_reads(fields, 100):
        # The theme's own text falls short on the fill, so no dimming can clear the floor.
        assert opacity == 100
        return
    assert _dim_reads(fields, opacity)


@pytest.mark.parametrize("profile", HIGH_CONTRAST_PROFILES, ids=lambda profile: profile.name)
def test_high_contrast_off_switch_stays_visible(profile: AppearanceProfile) -> None:
    """The off switch's trough clears 3:1 and is never fainter than at the stock contrast."""
    depth = DepthPreferences.defaults()
    legible = high_contrast(profile, depth)
    trough = re.compile(
        r"switch:not\(:checked\) \{\n\s*background-color: color-mix\(in srgb, currentColor (\d+)%"
    )
    sheet = generate_gtk4_sheet(profile, depth)
    scheme = f"(prefers-color-scheme: {profile.variant.value})"
    # The stock rule sits in the scheme's own block, the high-contrast one in its layer.
    stock_rule = trough.search(sheet, sheet.index(f"{scheme} {{"))
    contrasted_rule = trough.search(sheet, sheet.index(f"{scheme} and (prefers-contrast"))
    assert stock_rule is not None
    assert contrasted_rule is not None
    stock, contrasted = int(stock_rule.group(1)), int(contrasted_rule.group(1))
    pairs = (
        (ColorRole.WINDOW_FG, ColorRole.WINDOW_BG),
        (ColorRole.VIEW_FG, ColorRole.VIEW_BG),
        (ColorRole.CARD_FG, ColorRole.CARD_BG),
    )
    for text, plane in pairs:
        under = legible.color(plane)
        trough = contrast_ratio(mix(legible.color(text), under, contrasted), under)
        before = contrast_ratio(
            mix(profile.color(text), profile.color(plane), stock), profile.color(plane)
        )
        assert trough >= 3, (text, trough)
        assert trough >= before, (text, trough, before)


def test_legible_theme_keeps_its_planes() -> None:
    profile = next(preset for preset in PRESETS if preset.name == "Solarized Light").profile()
    contrasted = high_contrast(profile, DepthPreferences())
    planes = (ColorRole.WINDOW_BG, ColorRole.VIEW_BG, ColorRole.HEADERBAR_BG, ColorRole.SIDEBAR_BG)
    assert all(profile.color(role) == contrasted.color(role) for role in planes)
    assert contrasted.color(ColorRole.WINDOW_FG) != profile.color(ColorRole.WINDOW_FG)


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_layer_reaches_the_contrasted_sheet(variant: ThemeVariant) -> None:
    profile = AppearanceProfile.defaults(variant)
    depth = DepthPreferences(look=Look.TONAL)
    normal = generate_gtk4_css(profile, depth)
    contrasted = generate_gtk4_css(high_contrast(profile, depth), depth)
    layered = normal + contrast_layer(normal, contrasted)
    assert root_declarations(layered) == root_declarations(contrasted)
    named = re.compile(r"^@define-color (\w+) (.+);$", re.MULTILINE)
    assert dict(named.findall(layered)) == dict(named.findall(contrasted))


def test_gtk4_sheet_answers_high_contrast() -> None:
    sheet = generate_gtk4_sheet(AppearanceProfile.defaults(ThemeVariant.LIGHT))
    for variant in ThemeVariant:
        query = f"@media (prefers-color-scheme: {variant.value}) and (prefers-contrast: more) {{"
        layer = sheet.split(query, 1)[1]
        assert int(re.search(r"--border-opacity: (\d+)%;", layer).group(1)) >= 50


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_high_contrast_shows_no_desktop(variant: ThemeVariant) -> None:
    # Seven to one is measured on the plane alone; the desktop through it would lower it.
    translucent = AppearanceProfile.defaults(variant).with_changes(
        surface_opacity=SurfaceOpacity(headerbar=60, sidebar=60, window=60, menus=60)
    )
    depth = DepthPreferences()
    planes = re.compile(r"--(?:window|headerbar|sidebar|popover|dialog|view)-bg-color: alpha\(")
    contrasted = high_contrast(translucent, depth)
    assert planes.search(gtk4_as_variables(generate_gtk4_css(translucent, depth)))
    assert not planes.search(gtk4_as_variables(generate_gtk4_css(contrasted, depth)))

    # The sheet GTK loads: a see-through rule applies only at the stock contrast.
    see_through = re.compile(r"alpha\((?:@|var\(--)(?:window|popover)[-_]bg[-_]color")
    queries = generate_gtk4_sheet(translucent, depth).split("@media ")
    assert any(see_through.search(query) for query in queries)
    for query in queries:
        if see_through.search(query):
            assert query.startswith("(prefers-contrast: no-preference)"), query[:80]


def test_plan_writes_the_high_contrast_style(tmp_path: Path) -> None:
    paths = UserPaths(tmp_path / "config", tmp_path / "data", tmp_path / "state")
    plan = style_plan(paths, AppearanceProfile.defaults(ThemeVariant.DARK), DepthPreferences())
    # The GTK 3 module and big-qt-theme look these up by name.
    assert (
        b"-GtkWidget-cursor-aspect-ratio"
        in plan.files[paths.config_home / "gtk-3.0" / "bigstyle-contrast.css"]
    )
    assert plan.files[scheme_path(paths, CONTRAST_SCHEME_NAME)]
    style = plan.keys[paths.config_home / "big-qt-themerc"]["Style"]
    assert style["HighContrastColorScheme"] == CONTRAST_SCHEME_NAME
    assert 50 <= int(style["HighContrastEdgeAlpha"]) <= 100


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_dim_text_reads_over_any_desktop(variant: ThemeVariant) -> None:
    """A translucent plane takes the desktop's tone, from black to white."""
    profile = AppearanceProfile.defaults(variant).with_changes(
        surface_opacity=SurfaceOpacity(80, 80, 80, 80)
    )
    dim = dim_opacity(profile, DepthPreferences.defaults())

    for ink, plane in (
        (ColorRole.WINDOW_FG, ColorRole.WINDOW_BG),
        (ColorRole.VIEW_FG, ColorRole.VIEW_BG),
    ):
        for desktop in ("#000000", "#ffffff"):
            seen = mix(profile.color(plane), desktop, 80)
            dimmed = mix(profile.color(ink), seen, dim)
            assert contrast_ratio(dimmed, seen) >= TEXT_CONTRAST_FLOOR, (plane, desktop)


# WCAG 2.2 SC 1.4.3 for text, and APCA's floor for text that is not body copy.
_DIM_RATIO, _DIM_LC = 4.5, 60


def _dim_reads(pairs: list[tuple[str, str]], opacity: int) -> bool:
    return all(
        contrast_ratio(mix(ink, plane, opacity), plane) >= _DIM_RATIO
        and abs(apca_contrast(mix(ink, plane, opacity), plane)) >= _DIM_LC
        for ink, plane in pairs
    )


@pytest.mark.parametrize(
    "profile",
    [
        AppearanceProfile.defaults(ThemeVariant.LIGHT),
        AppearanceProfile.defaults(ThemeVariant.DARK),
        *(preset.profile() for preset in PRESETS),
    ],
    ids=lambda profile: profile.name,
)
def test_dim_text_clears_wcag_and_apca(profile: AppearanceProfile) -> None:
    """Secondary text is the faintest that clears both floors on every plane of the scheme."""
    depth = DepthPreferences.defaults()
    pairs = text_pairs(profile, depth)
    dim = dim_opacity(profile, depth)

    if not _dim_reads(pairs, 100):
        # The theme's own text falls short, so no dimming can clear the floor.
        assert dim == 100
        return
    assert _dim_reads(pairs, dim)
    assert dim == STOCK_DIM_OPACITY or not _dim_reads(pairs, dim - 1)


# apca-w3's own pairs (test/index.js): black on #aaaaaa is Lc 58.1 and #aaaaaa on
# black Lc -56.2, both at 9:1, so only the APCA floor keeps them from dimming.
@pytest.mark.parametrize(("ink", "plane"), [("#000000", "#aaaaaa"), ("#aaaaaa", "#000000")])
def test_dimming_stops_at_apca_floor(ink: str, plane: str) -> None:
    assert contrast_ratio(ink, plane) > 9
    assert reading_opacity([(ink, plane)], STOCK_DIM_OPACITY) == 100


@pytest.mark.parametrize("entry", all_profile_entries(()), ids=lambda entry: entry.profile.name)
def test_library_roles_clear_b1(entry) -> None:  # type: ignore[no-untyped-def]
    depth = DepthPreferences()
    for accent in (None, *(color for _, color in ACCENTS)):
        profile = entry.profile if accent is None else with_accent(entry.profile, accent)
        assert role_refusals(role_palette(profile), more_contrast=False) == [], accent
        contrasted = role_palette(high_contrast(profile, depth), more_contrast=True)
        assert role_refusals(contrasted, more_contrast=True) == [], accent
    # The palette library publishes these at normal contrast without deriving
    # the more-contrast roles, in whatever look and layout the person chose.
    for depth in DEPTHS:
        contrasted = role_palette(high_contrast(entry.profile, depth), more_contrast=True)
        assert role_refusals(contrasted, more_contrast=True) == [], depth


def test_surfaces_are_the_theme_s_own() -> None:
    planes = {"bar": ColorRole.HEADERBAR_BG, "base": ColorRole.WINDOW_BG, "card": ColorRole.CARD_BG}
    for entry in all_profile_entries(()):
        profile = with_accent(entry.profile, "#3584e4")
        if all(
            oklch(profile.color(role))[1] < 0.006 for role in (*planes.values(), ColorRole.VIEW_BG)
        ):
            continue
        roles = role_palette(profile)
        assert {name: roles[name] for name in planes} == {
            name: profile.color(role) for name, role in planes.items()
        }, entry.profile.name


def test_failing_palette_is_refused() -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)
    planes = (ColorRole.WINDOW_BG, ColorRole.HEADERBAR_BG, ColorRole.CARD_BG)
    grey = profile.with_changes(colors={**profile.colors, **dict.fromkeys(planes, "#9a9a9a")})
    # The light scheme's blocks, normal and more contrast; the dark one is Big Escuro.
    blocks = generate_gtk4_sheet(grey).split("@media")
    sheet = "".join(block for block in blocks if "light)" in block)
    assert "--ink:" not in sheet
    # Even black on this grey is APCA Lc 50, under the 75 body text needs.
    refusal = re.search(r"Color roles refused: ink #\w+ on \w+ #\w+: [\d.]+:1, Lc ([\d.]+)", sheet)
    assert refusal is not None
    assert float(refusal.group(1)) < 75


@pytest.mark.parametrize(("text", "under"), [("on-bad", "bad"), ("accent-text", "base")])
def test_unreadable_label_is_refused(text: str, under: str) -> None:
    roles = role_palette(AppearanceProfile.defaults(ThemeVariant.LIGHT))
    roles[text] = roles[under]
    refusals = role_refusals(roles, more_contrast=False)
    assert refusals
    assert {refusal.split(" ")[0] for refusal in refusals} == {text}


def test_refused_roles_keep_other_tokens() -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)
    planes = (ColorRole.WINDOW_BG, ColorRole.HEADERBAR_BG, ColorRole.CARD_BG)
    grey = profile.with_changes(colors={**profile.colors, **dict.fromkeys(planes, "#9a9a9a")})
    root = root_declarations(generate_gtk4_css(grey))
    assert "--ink" not in root
    assert root["--r-float"] == "12px"
    assert root["--dur-efeito"] == "231ms"
    # The rim reads libadwaita's text color while --ink is missing.
    assert "var(--ink, var(--window-fg-color))" in root["--rim"]
    assert "var(--rim)" in root["--elev-1"]


def test_light_rim_steps_as_dark() -> None:
    def step(variant: ThemeVariant) -> float:
        profile = AppearanceProfile.defaults(variant)
        rim = root_declarations(generate_gtk4_css(profile))["--rim"]
        alpha = float(re.fullmatch(r"alpha\(.+, ([\d.]+)\)", rim).group(1))
        roles = role_palette(profile)
        ink, base = hex_to_rgb(roles["ink"]), hex_to_rgb(roles["base"])
        edge = rgb_to_hex(*(round(b + alpha * (i - b)) for i, b in zip(ink, base, strict=True)))
        return abs(perceptual_lightness(edge) - perceptual_lightness(roles["base"]))

    # The dark rim steps its plane as far as a Plasma desktop's dark outline does.
    assert step(ThemeVariant.LIGHT) >= step(ThemeVariant.DARK)


@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_roles_leave_libadwaita_variables_alone(variant: ThemeVariant) -> None:
    profile = AppearanceProfile.defaults(variant)
    with_roles = root_declarations(generate_gtk4_css(profile))
    without = root_declarations(generate_gtk4_css(profile, roles=""))
    roles = {f"--{name}" for name in color_tokens()["roles"]}
    assert roles <= with_roles.keys()
    assert {name: value for name, value in with_roles.items() if name not in roles} == without


@pytest.mark.parametrize("grey", ["#707070", "#787878"])
def test_mid_grey_planes_reach_seven(grey: str) -> None:
    """Near mid grey neither black nor white text reaches 7:1, so the planes move instead."""
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)
    colors = dict(profile.colors)
    for role in (ColorRole.WINDOW_BG, ColorRole.HEADERBAR_BG, ColorRole.CARD_BG):
        colors[role] = grey
    depth = DepthPreferences.defaults()

    def stop(_number: int, _frame: object) -> None:
        raise TimeoutError("high contrast never settled")

    previous = signal.signal(signal.SIGALRM, stop)
    signal.alarm(20)
    try:
        contrasted = high_contrast(profile.with_changes(colors=colors), depth)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)

    for text, plane in text_pairs(contrasted, depth):
        assert contrast_ratio(text, plane) >= 7, (text, plane)


_BACKGROUNDS = (
    ColorRole.WINDOW_BG,
    ColorRole.VIEW_BG,
    ColorRole.CARD_BG,
    ColorRole.DIALOG_BG,
    ColorRole.POPOVER_BG,
    ColorRole.SIDEBAR_BG,
    ColorRole.HEADERBAR_BG,
    ColorRole.HEADERBAR_BACKDROP,
)


@pytest.mark.parametrize(
    ("layout", "planes"),
    [
        (
            Layout.LAYERS,
            {role: "#000000" for role in _BACKGROUNDS}
            | {ColorRole.VIEW_BG: "#ffffff", ColorRole.HEADERBAR_FG: "#ffffff"},
        ),
        (
            Layout.FLOATING,
            {role: "#ffffff" for role in _BACKGROUNDS} | {ColorRole.SIDEBAR_BG: "#000000"},
        ),
    ],
)
def test_planes_at_black_and_white_end_the_search(
    layout: Layout, planes: dict[ColorRole, str]
) -> None:
    """A pair short on a surface derived from a black and a white plane leaves nothing to move."""
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)
    colors = dict(profile.colors) | planes

    def stop(_number: int, _frame: object) -> None:
        raise TimeoutError("high contrast never settled")

    previous = signal.signal(signal.SIGALRM, stop)
    signal.alarm(20)
    try:
        high_contrast(profile.with_changes(colors=colors), DepthPreferences(layout=layout))
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
