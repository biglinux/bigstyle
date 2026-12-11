"""Built-in color presets carried forward from BigLinux Color GUI."""

import re
from dataclasses import dataclass, replace
from enum import StrEnum

from bigstyle.color_math import (
    chroma,
    contrast_ratio,
    legible_text,
    legible_tone,
    mix,
    perceptual_lightness,
    resolve_semantic_pair,
    with_cie_lightness,
    with_oklch_lightness,
)
from bigstyle.model import AppearanceProfile, ColorRole, ThemeVariant

# The terminal colors the palettes' own authors publish, by preset name;
# the rest draw theirs from their own roles (`schemes.derived_terminal_colors`).
_TERMINAL_COLORS: dict[str, tuple[str, ...]] = {
    "Solarized Light": (
        "#073642",
        "#dc322f",
        "#859900",
        "#b58900",
        "#268bd2",
        "#d33682",
        "#2aa198",
        "#eee8d5",
        "#002b36",
        "#cb4b16",
        "#586e75",
        "#657b83",
        "#839496",
        "#6c71c4",
        "#93a1a1",
        "#fdf6e3",
    ),
    "Solarized Dark": (
        "#073642",
        "#dc322f",
        "#859900",
        "#b58900",
        "#268bd2",
        "#d33682",
        "#2aa198",
        "#eee8d5",
        "#002b36",
        "#cb4b16",
        "#586e75",
        "#657b83",
        "#839496",
        "#6c71c4",
        "#93a1a1",
        "#fdf6e3",
    ),
    "Monokai": (
        "#272822",
        "#f92672",
        "#a6e22e",
        "#f4bf75",
        "#66d9ef",
        "#ae81ff",
        "#a1efe4",
        "#f8f8f2",
        "#75715e",
        "#f92672",
        "#a6e22e",
        "#f4bf75",
        "#66d9ef",
        "#ae81ff",
        "#a1efe4",
        "#f9f8f5",
    ),
    "Dracula": (
        "#000000",
        "#ff5555",
        "#50fa7b",
        "#f1fa8c",
        "#bd93f9",
        "#ff79c6",
        "#8be9fd",
        "#bfbfbf",
        "#4d4d4d",
        "#ff6e67",
        "#5af78e",
        "#f4f99d",
        "#caa9fa",
        "#ff92d0",
        "#9aedfe",
        "#e6e6e6",
    ),
    "Nord": (
        "#3b4252",
        "#bf616a",
        "#a3be8c",
        "#ebcb8b",
        "#81a1c1",
        "#b48ead",
        "#88c0d0",
        "#e5e9f0",
        "#4c566a",
        "#bf616a",
        "#a3be8c",
        "#ebcb8b",
        "#81a1c1",
        "#b48ead",
        "#8fbcbb",
        "#eceff4",
    ),
    "Tokyo Night": (
        "#15161e",
        "#f7768e",
        "#9ece6a",
        "#e0af68",
        "#7aa2f7",
        "#bb9af7",
        "#7dcfff",
        "#a9b1d6",
        "#414868",
        "#f7768e",
        "#9ece6a",
        "#e0af68",
        "#7aa2f7",
        "#bb9af7",
        "#7dcfff",
        "#c0caf5",
    ),
    "Catppuccin Mocha": (
        "#45475a",
        "#f38ba8",
        "#a6e3a1",
        "#f9e2af",
        "#89b4fa",
        "#f5c2e7",
        "#94e2d5",
        "#bac2de",
        "#585b70",
        "#f38ba8",
        "#a6e3a1",
        "#f9e2af",
        "#89b4fa",
        "#f5c2e7",
        "#94e2d5",
        "#cdd6f4",
    ),
    "Rosé Pine": (
        "#26233a",
        "#eb6f92",
        "#9ccfd8",
        "#f6c177",
        "#31748f",
        "#c4a7e7",
        "#ebbcba",
        "#e0def4",
        "#6e6a86",
        "#eb6f92",
        "#9ccfd8",
        "#f6c177",
        "#31748f",
        "#c4a7e7",
        "#ebbcba",
        "#e0def4",
    ),
}


def accent_roles(
    accent: str, foreground: str, variant: ThemeVariant, planes: tuple[str, ...]
) -> tuple[str, str, str]:
    """Return the accent read as text, the accent fill and the label on it.

    A dark scheme draws the fill in the tone its text takes, legible on every
    plane, so a checked control alone tells its state; the label is the darkest
    tone of the same hue that reads on it. A light scheme keeps the fill's hue
    and moves the label as `resolve_semantic_pair` does.
    """
    if variant is ThemeVariant.DARK:
        fill = legible_tone(accent, *planes, lighter=True)
        # A deep, quiet tone of the hue: a saturated navy reads weaker on blue.
        label = (
            foreground
            if contrast_ratio(foreground, fill) >= 7.0
            else with_oklch_lightness(fill, 0.2, 0.05)
        )
        return fill, fill, label
    label, fill = resolve_semantic_pair(foreground, accent)
    return legible_text(accent, *planes), fill, label


@dataclass(frozen=True, slots=True)
class ColorPreset:
    """A compact palette expanded into every semantic BigStyle color role."""

    name: str
    variant: ThemeVariant
    accent: str
    accent_foreground: str
    window: str
    foreground: str
    view: str
    headerbar: str
    # Palettes with a third background tier use it here; the rest repeat the
    # header bar's tone, as adw-gtk3 does.
    sidebar: str
    surface: str
    status_colors: tuple[str, str, str, str, str]

    def profile(self) -> AppearanceProfile:
        """Return a complete, validated appearance profile for this preset."""
        colors = dict(AppearanceProfile.defaults(self.variant).colors)
        red, green, yellow, blue, purple = self.status_colors
        # One ink, legible on every plane the preset defines and on what the
        # toolkits lay over those planes: a 15% ink tint for buttons, entries
        # and selected rows, and up to a 32% accent tint for selected items.
        planes = (self.window, self.view, self.surface, self.headerbar, self.sidebar)
        overlays = tuple(mix(self.accent, plane, 32) for plane in (self.window, self.view))
        ink = legible_text(self.foreground, *planes, *overlays)
        for _ in range(2):
            tints = tuple(mix(ink, plane, 15) for plane in planes)
            ink = legible_text(ink, *planes, *overlays, *tints)
        # The accent read as text on the page, and the accent fill with its
        # label: the fill keeps its hue; the label flips to black or white only
        # when moving the fill is not enough.
        accent_text, accent_fill, accent_foreground = accent_roles(
            self.accent, self.accent_foreground, self.variant, planes
        )
        colors.update(
            {
                ColorRole.ACCENT: accent_text,
                ColorRole.ACCENT_BG: accent_fill,
                ColorRole.ACCENT_FG: accent_foreground,
                ColorRole.BLUE: blue,
                ColorRole.BUTTON_BG: self.surface,
                ColorRole.BUTTON_FG: ink,
                ColorRole.CARD_BG: self.surface,
                ColorRole.CARD_FG: ink,
                ColorRole.DIALOG_BG: self.surface,
                ColorRole.DIALOG_FG: ink,
                ColorRole.DESTRUCTIVE_BG: red,
                ColorRole.GREEN: green,
                ColorRole.HEADERBAR_BACKDROP: self.window,
                ColorRole.HEADERBAR_BG: self.headerbar,
                ColorRole.HEADERBAR_FG: ink,
                ColorRole.HIGHLIGHT: self.accent,
                ColorRole.POPOVER_BG: self.surface,
                ColorRole.POPOVER_FG: ink,
                ColorRole.PURPLE: purple,
                ColorRole.RED: red,
                ColorRole.SIDEBAR_BG: self.sidebar,
                # adw-gtk3 spends this on every sidebar label and symbolic icon.
                ColorRole.SIDEBAR_FG: ink,
                ColorRole.SUCCESS_BG: green,
                ColorRole.VIEW_BG: self.view,
                ColorRole.VIEW_FG: ink,
                ColorRole.WARNING_BG: yellow,
                ColorRole.WINDOW_BG: self.window,
                ColorRole.WINDOW_FG: ink,
                ColorRole.YELLOW: yellow,
            }
        )
        return AppearanceProfile(
            name=self.name,
            variant=self.variant,
            colors=colors,
            terminal_colors=_TERMINAL_COLORS.get(self.name),
        )


COLOR_PRESETS: tuple[ColorPreset, ...] = (
    ColorPreset(
        "Adwaita Dark",
        ThemeVariant.DARK,
        "#3584e4",
        "#ffffff",
        "#222226",
        "#ffffff",
        "#1d1d20",
        "#2e2e32",
        "#2e2e32",
        "#343438",
        ("#e01b24", "#33d17a", "#f6d32d", "#3584e4", "#9141ac"),
    ),
    ColorPreset(
        "Catppuccin Mocha",
        ThemeVariant.DARK,
        "#89b4fa",  # blue
        "#1e1e2e",  # base
        "#1e1e2e",  # base
        "#cdd6f4",  # text
        "#1e1e2e",  # base
        "#181825",  # mantle
        "#181825",  # mantle
        "#313244",  # surface0
        ("#f38ba8", "#a6e3a1", "#f9e2af", "#89b4fa", "#cba6f7"),
    ),
    ColorPreset(
        "Dracula",
        ThemeVariant.DARK,
        "#bd93f9",  # purple
        "#f8f8f2",  # foreground
        "#282a36",  # background
        "#f8f8f2",  # foreground
        "#282a36",  # background
        "#21222c",  # the darker shade of its GTK theme
        "#21222c",  # the darker shade of its GTK theme
        "#44475a",  # current line
        ("#ff5555", "#50fa7b", "#f1fa8c", "#8be9fd", "#ff79c6"),
    ),
    ColorPreset(
        "Everforest Dark",
        ThemeVariant.DARK,
        "#a7c080",  # green
        "#2d353b",  # bg0
        "#2d353b",  # bg0
        "#d3c6aa",  # fg
        "#2d353b",  # bg0
        "#343f44",  # bg1
        "#232a2e",  # bg_dim
        "#3d484d",  # bg2
        ("#e67e80", "#a7c080", "#dbbc7f", "#7fbbb3", "#d699b6"),
    ),
    ColorPreset(
        "Gruvbox Dark",
        ThemeVariant.DARK,
        "#83a598",
        "#282828",
        "#282828",
        "#ebdbb2",
        "#282828",
        "#32302f",
        # bg0_h, the hard background
        "#1d2021",
        "#3c3836",
        ("#cc241d", "#98971a", "#d79921", "#458588", "#b16286"),
    ),
    ColorPreset(
        "Kanagawa",
        ThemeVariant.DARK,
        "#7e9cd8",  # crystalBlue
        "#16161d",  # sumiInk0
        "#1f1f28",  # sumiInk3
        "#dcd7ba",  # fujiWhite
        "#16161d",  # sumiInk0
        "#2a2a37",  # sumiInk4
        "#1a1a22",  # sumiInk2
        "#2a2a37",  # sumiInk4
        ("#c34043", "#76a98b", "#ffe281", "#7e9cd8", "#957fb8"),
    ),
    ColorPreset(
        "Monokai",
        ThemeVariant.DARK,
        "#f92672",
        "#f8f8f2",
        "#272822",
        "#f8f8f2",
        "#272822",
        "#2e3028",
        "#2e3028",
        "#3e3d32",
        ("#f92672", "#a6e22e", "#e6db74", "#66d9ef", "#ae81ff"),
    ),
    ColorPreset(
        "Nord",
        ThemeVariant.DARK,
        "#88c0d0",
        "#2e3440",
        "#2e3440",
        "#d8dee9",
        "#2e3440",
        "#3b4252",
        # nord2
        "#434c5e",
        "#434c5e",
        ("#bf616a", "#a3be8c", "#ebcb8b", "#81a1c1", "#b48ead"),
    ),
    ColorPreset(
        "One Dark",
        ThemeVariant.DARK,
        "#61afef",
        "#282c34",
        "#282c34",
        "#abb2bf",
        "#282c34",
        "#21252b",
        "#21252b",
        "#323842",
        ("#e06c75", "#98c379", "#e5c07b", "#61afef", "#c678dd"),
    ),
    ColorPreset(
        "Rosé Pine",
        ThemeVariant.DARK,
        "#c4a7e7",
        "#191724",
        "#191724",
        "#e0def4",
        "#191724",
        "#21202e",
        "#21202e",
        "#21202e",
        ("#eb6f92", "#9ccfd8", "#f6c177", "#31748f", "#c4a7e7"),
    ),
    ColorPreset(
        "Solarized Dark",
        ThemeVariant.DARK,
        "#268bd2",
        "#fdf6e3",
        "#002b36",
        "#839496",
        "#002b36",
        "#073642",
        "#073642",
        "#073642",
        ("#dc322f", "#859900", "#b58900", "#268bd2", "#6c71c4"),
    ),
    ColorPreset(
        "Tokyo Night",
        ThemeVariant.DARK,
        "#7aa2f7",  # blue
        "#1a1b26",  # bg
        "#1a1b26",  # bg
        "#c0caf5",  # fg
        "#1a1b26",  # bg
        "#16161e",  # bg_dark
        "#16161e",  # bg_dark
        "#292e42",  # bg_highlight
        ("#f7768e", "#9ece6a", "#e0af68", "#7aa2f7", "#bb9af7"),
    ),
    # Familiar sport and flag color pairs, named for the colors alone.
    ColorPreset(
        "Ember Coal",
        ThemeVariant.DARK,
        "#e5484d",
        "#1a0d0c",
        "#171211",
        "#eddedb",
        "#171211",
        "#241715",
        "#2b1c19",
        "#33211d",
        ("#e5484d", "#6fbf73", "#e0bd63", "#7fa8e0", "#c08ae0"),
    ),
    ColorPreset(
        "Garnet Indigo",
        ThemeVariant.DARK,
        "#e0577a",
        "#1a0f18",
        "#141731",
        "#d9d7ef",
        "#141731",
        "#1d2143",
        "#2a1a3d",
        "#232a52",
        ("#e05a72", "#6fbf9b", "#e2b857", "#7c9df0", "#b28ae0"),
    ),
    ColorPreset(
        "Hornet Gold",
        ThemeVariant.DARK,
        "#f9d423",
        "#1b1b12",
        "#131311",
        "#eceae0",
        "#131311",
        "#1f1f1b",
        "#1f1f1b",
        "#2b2b25",
        ("#ef6461", "#9bc53d", "#f9d423", "#5bc0eb", "#b48ead"),
    ),
    ColorPreset(
        "Harbour Gold",
        ThemeVariant.DARK,
        "#f2b544",
        "#12233d",
        "#0e2340",
        "#dde8f6",
        "#0e2340",
        "#153154",
        "#153154",
        "#1d3f69",
        ("#e5646b", "#74c69d", "#f2b544", "#6fa8dc", "#a99cd6"),
    ),
    ColorPreset(
        "Verdant Slate",
        ThemeVariant.DARK,
        "#4ac488",
        "#0d2019",
        "#10201a",
        "#dcefe3",
        "#10201a",
        "#173027",
        "#1c3b2f",
        "#204034",
        ("#e5707b", "#4ac488", "#e0be5e", "#6fb3d9", "#b394d8"),
    ),
)


LIGHT_COLOR_PRESETS: tuple[ColorPreset, ...] = (
    ColorPreset(
        "Adwaita",
        ThemeVariant.LIGHT,
        "#3584e4",
        "#ffffff",
        "#fafafb",
        "#323237",
        "#ffffff",
        "#ebebed",
        "#ebebed",
        "#ffffff",
        ("#e01b24", "#33d17a", "#f6d32d", "#3584e4", "#9141ac"),
    ),
    ColorPreset(
        "Catppuccin Latte",
        ThemeVariant.LIGHT,
        "#1e66f5",  # blue
        "#eff1f5",  # base
        "#e6e9ef",  # mantle
        "#4c4f69",  # text
        "#eff1f5",  # base
        "#dce0e8",  # crust
        "#dce0e8",  # crust
        "#eff1f5",  # base
        ("#d20f39", "#40a02b", "#df8e1d", "#1e66f5", "#8839ef"),
    ),
    ColorPreset(
        "Gruvbox Light",
        ThemeVariant.LIGHT,
        "#076678",
        "#fbf1c7",
        "#fbf1c7",
        "#3c3836",
        "#f9f5d7",
        "#ebdbb2",
        # bg2
        "#d5c4a1",
        "#f2e5bc",
        ("#cc241d", "#98971a", "#d79921", "#458588", "#b16286"),
    ),
    ColorPreset(
        "Rosé Pine Dawn",
        ThemeVariant.LIGHT,
        "#907aa9",
        "#faf4ed",
        "#faf4ed",
        "#575279",
        "#fffaf3",
        "#f2e9e1",
        "#f2e9e1",
        "#f4ede8",
        ("#b4637a", "#56949f", "#ea9d34", "#286983", "#907aa9"),
    ),
    ColorPreset(
        "One Light",
        ThemeVariant.LIGHT,
        "#4078f2",
        "#ffffff",
        "#fafafa",
        "#383a42",
        "#ffffff",
        "#f0f0f0",
        "#f0f0f0",
        "#f2f2f2",
        ("#e45649", "#50a14f", "#c18401", "#4078f2", "#a626a4"),
    ),
    ColorPreset(
        "Everforest Light",
        ThemeVariant.LIGHT,
        "#8da101",  # green
        "#ffffff",
        "#fdf6e3",  # bg0
        "#5c6a72",  # fg
        "#fffbef",  # bg0, hard
        "#f4f0d9",  # bg1
        "#efebd4",  # bg2
        "#f4f0d9",  # bg1
        ("#f85552", "#8da101", "#dfa000", "#3a94c5", "#df69ba"),
    ),
    ColorPreset(
        "Nord Snow",
        ThemeVariant.LIGHT,
        "#5e81ac",
        "#ffffff",
        "#eceff4",
        "#2e3440",
        "#ffffff",
        "#e5e9f0",
        # nord4
        "#d8dee9",
        "#d8dee9",
        ("#bf616a", "#a3be8c", "#d08770", "#5e81ac", "#b48ead"),
    ),
    ColorPreset(
        "Tokyo Night Day",
        ThemeVariant.LIGHT,
        "#2e7de9",
        "#ffffff",
        "#e1e2e7",
        "#3760bf",
        "#f7f8fa",
        "#d5d6db",
        "#d5d6db",
        "#dfe0e5",
        ("#f52a65", "#587539", "#8c6c3e", "#2e7de9", "#9854f1"),
    ),
    ColorPreset(
        "Ayu Light",
        ThemeVariant.LIGHT,
        "#ff9940",
        "#3d2b1f",
        "#fafafa",
        "#5c6166",
        "#ffffff",
        "#f3f4f5",
        "#f3f4f5",
        "#f0eee4",
        ("#f07171", "#86b300", "#f2ae49", "#399ee6", "#a37acc"),
    ),
    ColorPreset(
        "Mint Breeze",
        ThemeVariant.LIGHT,
        "#00897b",
        "#ffffff",
        "#eaf8f4",
        "#173f3a",
        "#f7fffc",
        "#d6f0e9",
        "#d6f0e9",
        "#def4ee",
        ("#d1495b", "#16856b", "#c58b00", "#1877b8", "#8b5fbf"),
    ),
    ColorPreset(
        "Berry Cream",
        ThemeVariant.LIGHT,
        "#c026d3",
        "#ffffff",
        "#fff1fb",
        "#55214f",
        "#fffafd",
        "#f7d9f1",
        "#f7d9f1",
        "#fbe5f6",
        ("#d92d5b", "#298f75", "#b7791f", "#3975c6", "#9b4dcc"),
    ),
    ColorPreset(
        "Newsprint",
        ThemeVariant.LIGHT,
        "#2b2b2f",
        "#ffffff",
        "#f4f4f5",
        "#1b1b1e",
        "#ffffff",
        "#e6e6e8",
        "#e6e6e8",
        "#fafafa",
        ("#c62828", "#2e7d32", "#a06800", "#1565c0", "#6a1b9a"),
    ),
    ColorPreset(
        "Sky Cotton",
        ThemeVariant.LIGHT,
        "#1b74b8",
        "#ffffff",
        "#f2f7fc",
        "#10324d",
        "#ffffff",
        "#dceaf7",
        "#dceaf7",
        "#eaf3fb",
        ("#c62f3b", "#2f7d5c", "#a2740b", "#1b74b8", "#7a4fbf"),
    ),
    ColorPreset(
        "Cherry Snow",
        ThemeVariant.LIGHT,
        "#c8102e",
        "#ffffff",
        "#fdf6f6",
        "#3b1418",
        "#ffffff",
        "#f7dfe1",
        "#f7dfe1",
        "#fbecec",
        ("#c8102e", "#2f7d4f", "#9a6b00", "#1f6fb2", "#8241b8"),
    ),
    ColorPreset(
        "Canary Meadow",
        ThemeVariant.LIGHT,
        "#007a33",
        "#ffffff",
        "#f7fbf2",
        "#16301c",
        "#ffffff",
        "#e4f2dd",
        "#d9edd0",
        "#eef7e9",
        ("#c23b3b", "#007a33", "#b58900", "#23408f", "#7a4fbf"),
    ),
    ColorPreset(
        "Basil Cream",
        ThemeVariant.LIGHT,
        "#b3272d",
        "#ffffff",
        "#fbf8f0",
        "#2f3324",
        "#fffdf7",
        "#edf0e2",
        "#edf0e2",
        "#f5f2e6",
        ("#b3272d", "#3f7d3a", "#a87d00", "#2c6ea5", "#7d4a9c"),
    ),
    ColorPreset(
        "Solarized Light",
        ThemeVariant.LIGHT,
        "#268bd2",
        "#fdf6e3",
        "#fdf6e3",
        "#657b83",
        "#fdf6e3",
        "#eee8d5",
        "#eee8d5",
        "#eee8d5",
        ("#dc322f", "#859900", "#b58900", "#268bd2", "#6c71c4"),
    ),
)

# Families that publish a palette for each color scheme.
_SIBLINGS = {
    "Big Claro": "Big Escuro",
    "Adwaita": "Adwaita Dark",
    "Catppuccin Latte": "Catppuccin Mocha",
    "Gruvbox Light": "Gruvbox Dark",
    "Rosé Pine Dawn": "Rosé Pine",
    "One Light": "One Dark",
    "Everforest Light": "Everforest Dark",
    "Nord Snow": "Nord",
    "Tokyo Night Day": "Tokyo Night",
    "Solarized Light": "Solarized Dark",
}
_SIBLINGS.update({dark: light for light, dark in list(_SIBLINGS.items())})

# How tinted a derived plane may be: light planes read as grey past a faint
# tint, dark ones carry more of the hue before it turns muddy.
_DERIVED_CHROMA = {ThemeVariant.LIGHT: 8.0, ThemeVariant.DARK: 16.0}
_DERIVED_NAME = {ThemeVariant.LIGHT: "Claro", ThemeVariant.DARK: "Escuro"}
# Ink keeps a trace of the hue only: tinted text reads as colored text.
_DERIVED_INK_CHROMA = 6.0


def _other_scheme(preset: ColorPreset) -> ColorPreset:
    """Return the scheme `preset` does not publish, drawn on its own hues.

    Each plane takes the lightness Big's theme gives it in that scheme and
    keeps the preset's hue, so the two read as one theme; the accent and the
    status colors carry over, and `profile()` makes them legible there.
    """
    variant = ThemeVariant.LIGHT if preset.variant is ThemeVariant.DARK else ThemeVariant.DARK
    big = AppearanceProfile.defaults(variant)
    limit = _DERIVED_CHROMA[variant]

    def plane(color: str, role: ColorRole) -> str:
        return with_cie_lightness(color, perceptual_lightness(big.color(role)), limit)

    base = re.sub(r" (Light|Dark)$", "", preset.name)
    headerbar = plane(preset.headerbar, ColorRole.HEADERBAR_BG)
    # A sidebar that shares the header bar's tone keeps sharing it; one apart
    # from it stays as far apart, at least 3 L*, on the side away from the
    # window, so it is a plane of its own against both.
    sidebar = headerbar
    if preset.sidebar != preset.headerbar:
        source_step = perceptual_lightness(preset.sidebar) - perceptual_lightness(preset.headerbar)
        lightness = perceptual_lightness(headerbar)
        window = perceptual_lightness(big.color(ColorRole.WINDOW_BG))
        away = -1 if window > lightness else 1
        sidebar = with_cie_lightness(
            preset.sidebar, lightness + away * max(abs(source_step), 3.0), limit
        )
    return ColorPreset(
        f"{base} {_DERIVED_NAME[variant]}",
        variant,
        preset.accent,
        preset.accent_foreground,
        plane(preset.window, ColorRole.WINDOW_BG),
        with_cie_lightness(
            preset.foreground,
            perceptual_lightness(big.color(ColorRole.WINDOW_FG)),
            _DERIVED_INK_CHROMA,
        ),
        plane(preset.view, ColorRole.VIEW_BG),
        headerbar,
        sidebar,
        plane(preset.surface, ColorRole.CARD_BG),
        preset.status_colors,
    )


# Themes that publish one scheme get the other drawn from their own hues, so
# every theme answers both.
_DERIVED = {
    preset.name: _other_scheme(preset)
    for preset in (*LIGHT_COLOR_PRESETS, *COLOR_PRESETS)
    if preset.name not in _SIBLINGS
}
for _source, _derived in _DERIVED.items():
    _SIBLINGS[_source] = _derived.name
    _SIBLINGS[_derived.name] = _source
COLOR_PRESETS = (
    *COLOR_PRESETS,
    *(preset for preset in _DERIVED.values() if preset.variant is ThemeVariant.DARK),
)
LIGHT_COLOR_PRESETS = (
    *LIGHT_COLOR_PRESETS,
    *(preset for preset in _DERIVED.values() if preset.variant is ThemeVariant.LIGHT),
)


def with_accent(
    profile: AppearanceProfile, accent: str, foreground: str = "#ffffff"
) -> AppearanceProfile:
    """Return `profile` with `accent` as its button fill, readable on its own planes.

    The fill keeps its hue and the text on it moves until it reads; the accent
    drawn as text on the window and content shifts only as far as it must.
    """
    colors = dict(profile.colors)
    planes = tuple(
        colors[role]
        for role in (
            ColorRole.WINDOW_BG,
            ColorRole.VIEW_BG,
            ColorRole.CARD_BG,
            ColorRole.HEADERBAR_BG,
            ColorRole.SIDEBAR_BG,
        )
    )
    accent_text, fill, text = accent_roles(accent, foreground, profile.variant, planes)
    colors.update(
        {
            ColorRole.ACCENT: accent_text,
            ColorRole.ACCENT_BG: fill,
            ColorRole.ACCENT_FG: text,
            ColorRole.HIGHLIGHT: accent,
        }
    )
    return profile.with_changes(colors=colors)


class Intensity(StrEnum):
    """How far a theme's planes sit from the lightness the theme comes with."""

    SOFT = "soft"
    NORMAL = "normal"
    STRONG = "strong"


# The window's L* at each intensity: soft is a lighter grey in a dark scheme and
# a darker one in a light scheme; strong is near black or near white.
_INTENSITY_WINDOW = {
    ThemeVariant.DARK: {Intensity.SOFT: 26.0, Intensity.STRONG: 7.0},
    ThemeVariant.LIGHT: {Intensity.SOFT: 87.0, Intensity.STRONG: 99.0},
}
# Every plane the intensity moves, and the text each one carries.
_PLANE_TEXT = (
    (ColorRole.WINDOW_BG, ColorRole.WINDOW_FG),
    (ColorRole.VIEW_BG, ColorRole.VIEW_FG),
    (ColorRole.CARD_BG, ColorRole.CARD_FG),
    (ColorRole.HEADERBAR_BG, ColorRole.HEADERBAR_FG),
    (ColorRole.SIDEBAR_BG, ColorRole.SIDEBAR_FG),
    (ColorRole.BUTTON_BG, ColorRole.BUTTON_FG),
    (ColorRole.DIALOG_BG, ColorRole.DIALOG_FG),
    (ColorRole.POPOVER_BG, ColorRole.POPOVER_FG),
)


def with_intensity(profile: AppearanceProfile, intensity: Intensity) -> AppearanceProfile:
    """Return `profile` with its planes moved together to `intensity`.

    Each plane keeps its hue and chroma and its distance from the window, so
    the theme's own steps survive; the text on each plane and the accent read
    as text move only as far as they must to stay legible there.
    """
    target = _INTENSITY_WINDOW[profile.variant].get(intensity)
    if target is None:
        return profile
    delta = target - perceptual_lightness(profile.color(ColorRole.WINDOW_BG))
    colors = dict(profile.colors)
    for role in (*(plane for plane, _text in _PLANE_TEXT), ColorRole.HEADERBAR_BACKDROP):
        color = profile.color(role)
        colors[role] = with_cie_lightness(color, perceptual_lightness(color) + delta, chroma(color))
    for plane, text in _PLANE_TEXT:
        colors[text] = legible_text(profile.color(text), colors[plane])
    colors[ColorRole.ACCENT] = legible_text(
        profile.color(ColorRole.ACCENT), colors[ColorRole.WINDOW_BG], colors[ColorRole.VIEW_BG]
    )
    return profile.with_changes(colors=colors)


def intensity_of(profile: AppearanceProfile, source: AppearanceProfile) -> Intensity:
    """Return the intensity `profile` wears over `source`, the theme it came from."""
    window = perceptual_lightness(profile.color(ColorRole.WINDOW_BG))
    if abs(window - perceptual_lightness(source.color(ColorRole.WINDOW_BG))) < 0.5:
        return Intensity.NORMAL
    return next(
        (
            intensity
            for intensity, target in _INTENSITY_WINDOW[profile.variant].items()
            if abs(window - target) < 0.5
        ),
        Intensity.NORMAL,
    )


def counterpart(
    profile: AppearanceProfile,
    light_intensity: Intensity = Intensity.NORMAL,
    dark_intensity: Intensity = Intensity.NORMAL,
) -> AppearanceProfile:
    """Return the theme that answers the other color scheme for `profile`.

    A family that publishes both schemes gives its sibling; any other theme
    keeps its accent on the default planes of the other scheme. The sibling
    sits at the intensity given for its scheme. Corners, border and
    transparency are the person's settings and carry over.
    """
    other = ThemeVariant.DARK if profile.variant is ThemeVariant.LIGHT else ThemeVariant.LIGHT
    sibling_name = _SIBLINGS.get(profile.name)
    preset = next(
        (
            preset
            for preset in (*LIGHT_COLOR_PRESETS, *COLOR_PRESETS)
            if preset.name == sibling_name
        ),
        None,
    )
    sibling = preset.profile() if preset is not None else AppearanceProfile.defaults(other)
    # As `appearance.with_theme` does: the intensity first, then the accent over it.
    sibling = with_intensity(
        sibling, light_intensity if other is ThemeVariant.LIGHT else dark_intensity
    )
    if sibling_name is None:
        sibling = with_accent(
            sibling.with_changes(name=profile.name),
            profile.color(ColorRole.HIGHLIGHT),
        )
    border = profile.window_border
    if border.color in (profile.color(ColorRole.HIGHLIGHT), profile.color(ColorRole.ACCENT_BG)):
        border = replace(border, color=sibling.color(ColorRole.HIGHLIGHT))
    return sibling.with_changes(
        corner_radius=profile.corner_radius,
        window_border=border,
        surface_opacity=profile.surface_opacity,
    )
