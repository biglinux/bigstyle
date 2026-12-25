import re
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest
from bigstyle.compositor import (
    FrameEffects,
    decorations,
    effects_blur,
    frame_effects,
    read_frame_effects,
    reduced_by_default,
    set_frame_effects,
    window_frame,
    with_decorations,
    with_effects_blur,
    without_decorations,
)
from bigstyle.depth import ButtonShape, ButtonSize, DepthPreferences, Look
from bigstyle.gtk import window_frame_css
from bigstyle.model import AppearanceProfile, ThemeVariant
from bigstyle.transaction import UserPaths

CONFIG = """[keyboard]
layouts = ["br"]

[decorations]
bar_height = 32
corner_radius = 14
border_width = 0

[effects]
blur = true
"""

FRAME = {"corner_radius": "0", "outline_color": '"#2c64d2"'}


def test_frame_values_restore_round_trip() -> None:
    applied = with_decorations(CONFIG, FRAME)

    assert "corner_radius = 0 # BigStyle, was 14" in applied
    assert 'outline_color = "#2c64d2" # BigStyle, was unset' in applied
    again = with_decorations(applied, {**FRAME, "corner_radius": "5"})
    assert again.count("was 14") == 1
    assert again.count("outline_color") == 1
    assert without_decorations(again) == CONFIG


def test_quoted_hash_value_recorded_whole() -> None:
    mine = "[decorations]\noutline_color = \"#ff0000\" # mine\nbutton_ink = '#00ff00'\n"

    applied = with_decorations(mine, {**FRAME, "button_ink": '"#000000"'})
    restored = without_decorations(applied)

    assert tomllib.loads(restored) == tomllib.loads(mine)
    assert restored == "[decorations]\noutline_color = \"#ff0000\"\nbutton_ink = '#00ff00'\n"
    effects = frame_effects('[decorations]\noutline_color = "#ff0000"\nshadow_size = 3 # mine\n')
    assert effects == FrameEffects(shadow_size=3)


@pytest.mark.parametrize("unrelated", ["# page\x0cbreak", "# line\u2028separator", "# crlf\r"])
def test_odd_line_breaks_stay_in_line(unrelated: str) -> None:
    mine = CONFIG.replace("bar_height = 32", f"{unrelated}\nbar_height = 32") + f"{unrelated}\n"

    applied = with_decorations(mine, FRAME)

    assert applied.count(unrelated) == 2
    assert without_decorations(applied) == mine
    assert with_effects_blur(mine, False) == mine.replace("blur = true", "blur = false")


def test_missing_table_added_then_removed() -> None:
    plain = "[effects]\nblur = true\n"

    applied = with_decorations(plain, FRAME)

    assert "[decorations]" in applied
    assert 'outline_color = "#2c64d2"' in applied
    assert without_decorations(applied) == plain


def test_blur_switches_and_nothing_else_changes() -> None:
    mine = CONFIG.replace("blur = true", "blur  =  true  # mine") + "# the end, no newline"

    off = with_effects_blur(mine, False)

    assert off == mine.replace("blur  =  true  # mine", "blur  =  false  # mine")
    assert effects_blur(off) == (False, False)
    assert with_effects_blur(off, True) == mine


def test_blur_without_its_key_is_unswitched() -> None:
    without_key = "[effects]\nreduced = true\n"

    assert effects_blur("") == (None, False)
    assert effects_blur(without_key) == (None, True)
    assert with_effects_blur(without_key, False) == "[effects]\nblur = false\nreduced = true\n"
    assert with_effects_blur('[keyboard]\nlayouts = ["br"]', False) == (
        '[keyboard]\nlayouts = ["br"]\n\n[effects]\nblur = false\n'
    )
    assert with_effects_blur("", False) == "[effects]\nblur = false\n"


def test_outline_takes_only_border_color() -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.LIGHT)
    border = replace(profile.window_border, color="#aa3300")

    keys = decorations(profile.with_changes(window_border=border), 11)

    assert keys["corner_radius"] == "11"
    assert keys["outline_color"] == '"#aa3300"'
    assert "outline_width" not in keys


def test_inactive_outline_mixes_text_into_window() -> None:
    # 30 parts of the window's text to 70 of its color, worked by hand:
    # light (32,39,51) over (244,247,252), dark (227,232,240) over (40,46,58).
    for variant, expected in ((ThemeVariant.LIGHT, "#b4b8bf"), (ThemeVariant.DARK, "#606570")):
        keys = decorations(AppearanceProfile.defaults(variant), 9)

        assert keys["outline_color_inactive"] == f'"{expected}"'
        assert "outline_width_inactive" not in keys


def test_apply_leaves_the_line_width() -> None:
    """The desktop's settings set the width; apply and restore keep it."""
    mine = CONFIG.replace("border_width = 0", "outline_width = 7")

    applied = with_decorations(mine, FRAME)
    again = with_decorations(applied, FRAME)

    assert "outline_width = 7\n" in applied
    assert again == applied
    assert without_decorations(again) == CONFIG.replace("border_width = 0", "outline_width = 7")


def test_restore_keeps_line_width_table() -> None:
    applied = with_decorations("[effects]\nblur = true\n", FRAME)
    # The desktop's settings write into the table BigStyle added.
    widened = applied.replace(
        "[decorations] # BigStyle, was unset\n",
        "[decorations] # BigStyle, was unset\noutline_width = 6\n",
    )

    restored = without_decorations(widened)

    assert restored == "[effects]\nblur = true\n\n[decorations]\noutline_width = 6\n"
    assert frame_effects(restored).outline_width == 6


def test_window_buttons_follow_the_look() -> None:
    profile = AppearanceProfile.defaults(ThemeVariant.DARK)

    def relief(look: Look) -> tuple[str, str]:
        keys = decorations(profile, 11, DepthPreferences(look=look))
        return keys["button_relief"], keys["button_ring_width"]

    assert relief(Look.FLAT) == ('"flat"', "0")
    assert relief(Look.TONAL) == ('"tonal"', "0")
    assert relief(Look.SOFT) == ('"raised"', "0")
    assert relief(Look.MOULDED) == ('"moulded"', "0")
    assert relief(Look.GLAZED) == ('"glazed"', "1")


def test_button_shape_reaches_the_compositor() -> None:
    depth = DepthPreferences(button_shape=ButtonShape.SQUARE, button_size=ButtonSize.LARGE)
    keys = decorations(AppearanceProfile.defaults(ThemeVariant.LIGHT), 11, depth)

    assert keys["button_shape"] == '"square"'
    assert keys["button_size"] == "28"


def test_glow_and_shadows_read_in_range() -> None:
    assert frame_effects(CONFIG) == FrameEffects()
    text = (
        "[decorations]\noutline_width = 12\noutline_glow = true\n"
        "outline_glow_size = 1\noutline_glow_opacity = 0\n"
        "shadow_size = 90\nshadow_size_inactive = 6 # mine\nshadow_strength = 500\n"
        'shadow_strength_inactive = 1_0\nshadow_color = "#33AAff"\n'
        "menu_shadow_size = 60\nmenu_shadow_strength = 7\n\n[effects]\nreduced = true\n"
    )

    assert frame_effects(text) == FrameEffects(
        outline_width=8,
        outline_glow=True,
        outline_glow_size=2,
        outline_glow_opacity=10,
        shadow_size=48,
        shadow_size_inactive=6,
        shadow_strength=200,
        shadow_strength_inactive=10,
        shadow_color="#33aaff",
        menu_shadow_size=48,
        menu_shadow_strength=7,
        held=True,
    )


@pytest.mark.parametrize(
    ("effects", "by_default", "held"),
    [
        ("", True, True),
        ("", False, False),
        ("[effects]\nreduced = false\n", True, False),
        ("[effects]\nreduced = true\n", False, True),
    ],
)
def test_held_follows_compositor_default(effects: str, by_default: bool, held: bool) -> None:
    assert frame_effects(effects, by_default).held is held


@pytest.mark.parametrize(
    ("effects", "by_default", "square"),
    [
        ("", True, True),
        ("", False, False),
        ("[effects]\nreduced = false\n", True, False),
        ("[effects]\nreduced = true\n", False, True),
    ],
)
def test_frame_squares_by_compositor_default(effects: str, by_default: bool, square: bool) -> None:
    assert window_frame(effects, by_default).square is square


def test_reduced_by_default_reads_the_mark(tmp_path: Path) -> None:
    environment = {"XDG_RUNTIME_DIR": str(tmp_path)}
    assert not reduced_by_default(environment)
    (tmp_path / "big-compositor-reduced-by-default").touch()
    assert reduced_by_default(environment)
    assert not reduced_by_default({})


@pytest.mark.parametrize(
    "line",
    [
        "shadow_size = -3",
        "shadow_strength = 1.5",
        'outline_glow = "yes"',
        'shadow_color = "red"',
        "shadow_color = 3",
        'shadow_color = "#12345"',
        "shadow_size = 014",
        "shadow_size = " + "9" * 5000,
    ],
)
def test_unreadable_glow_or_shadow_errors(line: str) -> None:
    with pytest.raises(ValueError, match="is not"):
        frame_effects(f"[decorations]\n{line}\n")


def test_shadow_color_reads_as_literal() -> None:
    assert frame_effects("[decorations]\nshadow_color = '#112233'\n").shadow_color == "#112233"


def test_apply_edits_table_named_with_blanks() -> None:
    """TOML reads `[ decorations ]` as `[decorations]`: a second one would break the file."""
    applied = with_decorations("[ decorations ]\ncorner_radius = 8\n", FRAME)

    assert tomllib.loads(applied)["decorations"]["corner_radius"] == int(FRAME["corner_radius"])
    assert without_decorations(applied) == "[ decorations ]\ncorner_radius = 8\n"


def test_quoted_names_are_the_table_and_key_they_spell() -> None:
    """TOML reads `["effects"]` and `"blur"` as bare names: a second table would break the file."""
    text = '["effects"]\n"blur" = false\n'

    on = with_effects_blur(text, True)

    assert on == '["effects"]\n"blur" = true\n'
    assert tomllib.loads(on) == {"effects": {"blur": True}}


@pytest.mark.parametrize(
    ("line", "value"), [('rules = ["a", "b"]', ["a", "b"]), ('note = """\nhi\n"""', "hi\n")]
)
def test_restore_keeps_an_added_table_holding_a_key(line: str, value: object) -> None:
    """A key BigStyle did not set keeps the table it sits in, whatever its value."""
    applied = with_decorations("[input]\nrepeat = 25\n", FRAME) + f"{line}\n"

    restored = without_decorations(applied)

    key = line.split(" ", 1)[0]
    assert tomllib.loads(restored) == {"input": {"repeat": 25}, "decorations": {key: value}}


def test_edit_that_breaks_the_file_is_refused() -> None:
    """A multiline value is one the line editor cannot follow; the file stays readable."""
    text = '[decorations]\noutline_color = """#ff0000"""\n'

    with pytest.raises(ValueError, match="unreadable"):
        with_decorations(text, FRAME)


def test_glow_and_shadows_change_in_place(tmp_path: Path) -> None:
    paths = UserPaths(tmp_path / "config", tmp_path / "data", tmp_path / "state")
    big = {"XDG_CURRENT_DESKTOP": "big-compositor:big"}
    config = tmp_path / "config" / "big-compositor" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(CONFIG.replace("border_width = 0", "shadow_size_inactive = 4  # mine"))

    set_frame_effects(paths, {"outline_glow": True, "shadow_strength": 140, "outline_width": 8})
    set_frame_effects(paths, {"shadow_size_inactive": None})
    set_frame_effects(paths, {"shadow_color": "#ABCDEF"})
    assert read_frame_effects(paths, big).shadow_color == "#abcdef"
    set_frame_effects(paths, {"shadow_color": None})

    assert config.read_text() == CONFIG.replace(
        "[decorations]\n",
        "[decorations]\noutline_glow = true\nshadow_strength = 140\noutline_width = 8\n",
    ).replace("border_width = 0\n", "")
    assert read_frame_effects(paths, big) == FrameEffects(
        outline_width=8, outline_glow=True, shadow_strength=140
    )
    assert read_frame_effects(paths, {"XDG_CURRENT_DESKTOP": "KDE"}) is None
    for wrong in (
        {"shadow_size": 49},
        {"outline_width": 9},
        {"corner_radius": 4},
        {"shadow_color": "blue"},
        {"menu_shadow_strength": 201},
    ):
        with pytest.raises(ValueError, match="not an outline or shadow setting"):
            set_frame_effects(paths, wrong)


def test_glow_reaches_a_file_without_decorations(tmp_path: Path) -> None:
    paths = UserPaths(tmp_path / "config", tmp_path / "data", tmp_path / "state")

    set_frame_effects(paths, {"shadow_size_inactive": None})
    assert not (tmp_path / "config" / "big-compositor" / "config.toml").exists()
    set_frame_effects(paths, {"outline_glow_size": 20})

    config = tmp_path / "config" / "big-compositor" / "config.toml"
    assert config.read_text() == "[decorations]\noutline_glow_size = 20\n"


@pytest.mark.parametrize(
    ("text", "worn"),
    [
        (
            "[decorations]\nshadow_size = 38\nborder_width = 4\ncorner_radius = 10\n",
            "--window-radius: 10px;",
        ),
        ("", None),
        ("[effects]\nreduced = true\n", "/* square */"),
    ],
)
def test_frame_css_draws_no_shadow(text: str, worn: str | None) -> None:
    """Past its sides a window draws only the transparent band GTK resizes from."""
    css = window_frame_css(window_frame(text), "/* square */")

    window = css.partition("@media")[0]
    assert re.findall(r"box-shadow:[^;]*;", window) == ["box-shadow: 0 0 0 20px transparent;"]
    assert worn is None or worn in css


@pytest.mark.parametrize(
    ("text", "drawn"),
    [
        ("", True),
        ("[decorations]\nmenu_shadow_size = 20\n", True),
        ("[decorations]\nmenu_shadow_size = 0\n", False),
        ("[decorations]\nmenu_shadow_strength = 0\n", False),
        ("[effects]\nreduced = true\n", False),
    ],
)
def test_menu_drops_shadow_compositor_draws(text: str, drawn: bool) -> None:
    css = window_frame_css(window_frame(text), "")

    menu = "popover.menu:not(.big-menu-submenu) > contents {\n    box-shadow: none;"
    assert (menu in css) is drawn
    popover = re.search(r"  popover > contents \{\n    box-shadow: ([^;]*);", css)
    assert popover is not None
    # The third length of each layer is its blur.
    assert {layer.split()[2] for layer in popover[1].split(",")} == {"0"}
