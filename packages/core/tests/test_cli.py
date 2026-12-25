import errno
import json
import os
import re
from io import BytesIO, TextIOWrapper
from pathlib import Path
from typing import Any

import pytest
from bigstyle import cli
from bigstyle.appearance import FRAME_KEYS, spelled
from bigstyle.background_effect import announced_blur
from bigstyle.cli import _KEYS_HELP, main
from bigstyle.flatpak import MANAGED_PATHS
from bigstyle.model import AppearanceProfile, ColorRole, ThemeVariant
from bigstyle.presets import with_accent
from bigstyle.storage import MAX_PROFILE_BYTES, save_profile


def _set_xdg_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "big-compositor:big")
    # The compositor says it blurs, as big-compositor does on a graphics card.
    monkeypatch.setattr("bigstyle.background_effect.announced_blur", lambda: True)


def test_cli_apply_status_and_restore(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _set_xdg_environment(monkeypatch, tmp_path)

    assert main(["status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "not-applied"

    assert main(["apply", "--variant", "dark"]) == 0
    capsys.readouterr()
    assert main(["status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "applied"

    assert main(["restore"]) == 0
    assert not (tmp_path / "state" / "bigstyle" / "profile.json").exists()
    assert not (tmp_path / "config" / "gtk-3.0" / "bigstyle.css").exists()


def test_apply_says_why_the_decoration_stays(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _set_xdg_environment(monkeypatch, tmp_path)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "big:KDE")
    monkeypatch.setattr(
        "bigstyle.qt_theme.DECORATION_PLUGIN",
        tmp_path / "plugins" / "org.biglinux.big-decoration.so",
    )

    assert main(["apply", "--variant", "dark"]) == 0

    assert "big-qt-theme's decoration is not installed" in capsys.readouterr().err
    assert not (tmp_path / "config" / "kwinrc").exists()


def test_apply_says_why_roles_are_refused(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _set_xdg_environment(monkeypatch, tmp_path)
    light = AppearanceProfile.defaults(ThemeVariant.LIGHT)
    planes = (ColorRole.WINDOW_BG, ColorRole.HEADERBAR_BG, ColorRole.CARD_BG)
    grey = light.with_changes(colors={**light.colors, **dict.fromkeys(planes, "#9a9a9a")})
    save_profile(tmp_path / "grey.json", grey)

    assert main(["apply", "--profile", str(tmp_path / "grey.json")]) == 0

    # Even black on this grey is APCA Lc 50, under the 75 body text needs.
    assert "bigstyle: note: Big Claro publishes no color roles: ink" in capsys.readouterr().err


def test_cli_preview_has_no_side_effects(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _set_xdg_environment(monkeypatch, tmp_path)

    assert main(["preview", "--variant", "light", "--json"]) == 0

    result = json.loads(capsys.readouterr().out)
    assert result["profile"] == "Big Claro"
    assert any(path.endswith("kdeglobals") for path in result["files"])
    assert not (tmp_path / "config").exists()
    assert not (tmp_path / "data").exists()
    assert not (tmp_path / "state").exists()


def test_cli_preview_after_apply_is_empty(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _set_xdg_environment(monkeypatch, tmp_path)
    assert main(["preview", "--variant", "dark"]) == 0
    before = capsys.readouterr().out
    assert main(["apply", "--variant", "dark"]) == 0
    capsys.readouterr()

    assert main(["preview", "--variant", "dark"]) == 0

    assert f"Would change: {tmp_path / 'data' / 'bigstyle' / 'schemes.json'}\n" in before
    assert capsys.readouterr().out == "Nothing would change.\n"


def test_cli_reports_invalid_profile(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _set_xdg_environment(monkeypatch, tmp_path)
    profile = tmp_path / "broken.json"
    profile.write_text("not JSON")

    assert main(["validate", str(profile)]) == 1

    captured = capsys.readouterr()
    assert not captured.out
    assert "not valid JSON" in captured.err


def _current(capsys: pytest.CaptureFixture[str]) -> dict[str, object]:
    capsys.readouterr()
    assert main(["current", "--json"]) == 0
    return dict(json.loads(capsys.readouterr().out))


def _applied_light(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> dict[str, object]:
    _set_xdg_environment(monkeypatch, tmp_path)
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "system"))
    icons = tmp_path / "data" / "icons" / "Sample"
    icons.mkdir(parents=True)
    (icons / "index.theme").write_text("[Icon Theme]\nName=Sample\nDirectories=apps\n")
    assert main(["apply", "--variant", "light"]) == 0
    return _current(capsys)


@pytest.mark.parametrize(
    ("assignment", "expected"),
    [
        ("theme=Nord", {"theme": "Nord", "mode": "dark", "accent_color": "#88c0d0"}),
        ("mode=dark", {"theme": "Big Escuro", "mode": "dark"}),
        ("accent=teal", {"accent": "teal", "accent_color": "#2190a4"}),
        ("style=glazed", {"style": "glazed"}),
        ("layout=layers", {"layout": "layers"}),
        ("window_buttons=square", {"window_buttons": "square"}),
        ("window_button_size=large", {"window_button_size": "large"}),
        ("corners=square", {"corners": "square"}),
        (
            "transparency=15",
            {
                "transparency": 15,
                "transparency_window": 15,
                "transparency_headerbar": 15,
                "transparency_sidebar": 15,
                "transparency_menus": 15,
            },
        ),
        ("transparency_menus=15", {"transparency": 15, "transparency_menus": 15}),
        ("blur=false", {"blur": False}),
        ("text_size=larger", {"text_size": "larger", "text_points": 14, "monospace_points": 14}),
        ("text_points=10.5", {"text_points": 10.5, "monospace_points": 10.5}),
        ("monospace_points=12", {"monospace_points": 12}),
        ("font=Sample Sans", {"font": "Sample Sans"}),
        ("monospace_font=Sample Mono", {"monospace_font": "Sample Mono"}),
        ("document_fonts=true", {"document_fonts": True}),
        ("smoothing=false", {"smoothing": False}),
        ("hinting=full", {"hinting": "full"}),
        ("subpixel=vbgr", {"subpixel": "vbgr"}),
        ("font_dpi=144", {"font_dpi": 144}),
        ("light_intensity=strong", {"light_intensity": "strong"}),
        ("dark_intensity=soft", {"dark_intensity": "soft"}),
        ("accent=#8A2BE2", {"accent": "custom", "accent_color": "#8a2be2"}),
        ("outline_color=#E0A030", {"outline_color": "#e0a030"}),
        ("flatpak=false", {"flatpak": False}),
        ("icons=Sample", {"icons": "Sample"}),
    ],
)
def test_set_changes_one_key(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    assignment: str,
    expected: dict[str, object],
) -> None:
    before = _applied_light(monkeypatch, tmp_path, capsys)
    monkeypatch.setattr("bigstyle.cli.installed_families", lambda: ("Sample Sans", "Sample Mono"))

    assert main(["set", assignment]) == 0

    assert _current(capsys) == {**before, **expected}


def test_set_says_when_running_programs_were_not_told(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without a session bus nothing reaches the programs already open."""
    _applied_light(monkeypatch, tmp_path, capsys)

    assert main(["set", "mode=dark"]) == 0

    assert "pick the change up when they start" in capsys.readouterr().err


def test_mode_wears_the_sibling(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _applied_light(monkeypatch, tmp_path, capsys)
    assert main(["set", "theme=Gruvbox Dark", "accent=red"]) == 0

    assert main(["set", "mode=light"]) == 0

    current = _current(capsys)
    assert (current["theme"], current["accent"]) == ("Gruvbox Light", "red")


def test_custom_accent_returns_to_theme(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _set_xdg_environment(monkeypatch, tmp_path)
    light = AppearanceProfile.defaults(ThemeVariant.LIGHT)
    save_profile(tmp_path / "custom.json", with_accent(light, "#8a2be2"))
    assert main(["apply", "--profile", str(tmp_path / "custom.json")]) == 0
    assert _current(capsys)["accent"] == "custom"

    assert main(["set", "accent=theme"]) == 0

    current = _current(capsys)
    assert current["accent"] == "theme"
    assert current["accent_color"] == light.color(ColorRole.HIGHLIGHT)


COMPOSITOR = """# the person's own
[effects]
blur = true   # frosted glass
wobbly_windows = true

[keyboard]
layouts = ["br"]
"""


def test_blur_is_the_compositors_switch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _applied_light(monkeypatch, tmp_path, capsys)
    config = tmp_path / "config" / "big-compositor" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(COMPOSITOR)

    assert main(["set", "blur=false"]) == 0
    assert config.read_text() == COMPOSITOR.replace("blur = true ", "blur = false ")
    assert main(["set", "transparency=10"]) == 0
    assert main(["set", "transparency=0"]) == 0

    assert _current(capsys)["blur"] is False
    config.write_text(COMPOSITOR)
    assert _current(capsys)["blur"] is True


def test_unswitched_blur_is_written_once_switched(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _applied_light(monkeypatch, tmp_path, capsys)
    # Drawn in software, big-compositor leaves the blur nobody switched off.
    monkeypatch.setattr("bigstyle.background_effect.announced_blur", lambda: False)
    config = tmp_path / "config" / "big-compositor" / "config.toml"

    assert _current(capsys)["blur"] is False
    assert main(["set", "blur=false"]) == 0
    assert capsys.readouterr().out == "Nothing to change.\n"
    assert not config.exists()
    assert main(["set", "blur=true"]) == 0
    assert config.read_text() == "[effects]\nblur = true\n"


def test_blur_unread_without_the_compositor(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _applied_light(monkeypatch, tmp_path, capsys)
    # Without WAYLAND_DISPLAY, which `_set_xdg_environment` takes away.
    monkeypatch.setattr("bigstyle.background_effect.announced_blur", announced_blur)
    config = tmp_path / "config" / "big-compositor" / "config.toml"

    capsys.readouterr()
    assert main(["current", "--json"]) == 0
    captured = capsys.readouterr()
    assert "blur" not in json.loads(captured.out)
    assert "the blur could not be read: not in a Wayland session" in captured.err
    assert main(["set", "blur=false"]) == 0
    assert config.read_text() == "[effects]\nblur = false\n"


def test_blur_needs_a_switching_compositor(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _applied_light(monkeypatch, tmp_path, capsys)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")

    assert "blur" not in _current(capsys)
    assert main(["set", "blur=false"]) == 2
    assert "no blur switch" in capsys.readouterr().err


def test_outline_and_shadows_are_compositor_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _applied_light(monkeypatch, tmp_path, capsys)
    config = tmp_path / "config" / "big-compositor" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(COMPOSITOR + "\n[decorations]\nshadow_size = 20  # mine\n")
    # big-compositor's own defaults, where its file sets nothing.
    assert {key: before[key] for key in ("shadow_size", "shadow_color", "outline_glow")} == {
        "shadow_size": 14,
        "shadow_color": "theme",
        "outline_glow": False,
    }

    capsys.readouterr()
    assert main(["set", "shadow_size=30", "shadow_color=#ABCDEF", "outline_glow=true"]) == 0
    assert capsys.readouterr().out == "outline_glow=true shadow_size=30 shadow_color=#abcdef\n"
    assert "shadow_size = 30  # mine\n" in config.read_text()
    current = _current(capsys)
    assert (current["shadow_size"], current["shadow_color"], current["outline_glow"]) == (
        30,
        "#abcdef",
        True,
    )
    assert current["shadow_size_inactive"] == "same"

    assert main(["set", "shadow_color=theme", "shadow_size_inactive=6"]) == 0
    assert main(["set", "shadow_size_inactive=same"]) == 0
    assert "shadow_color" not in config.read_text()
    assert "shadow_size_inactive" not in config.read_text()
    assert main(["set", "shadow_size=30"]) == 0
    assert capsys.readouterr().out.endswith("Nothing to change.\n")


def test_outline_and_shadows_need_big_compositor(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _applied_light(monkeypatch, tmp_path, capsys)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "big:KDE")

    assert not {"shadow_size", "outline_color", "effects_reduced"} & set(_current(capsys))
    for assignment in ("shadow_size=4", "outline_color=#e0a030"):
        assert main(["set", assignment]) == 2
        assert "no outline or shadow settings" in capsys.readouterr().err
    assert not (tmp_path / "config" / "big-compositor").exists()


def test_set_back_restores_current(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _applied_light(monkeypatch, tmp_path, capsys)
    changes = [
        "theme=Dracula",
        "accent=pink",
        "style=glazed",
        "layout=floating",
        "corners=very-round",
        "transparency=12",
        "blur=false",
        "text_points=10.5",
        "monospace_points=13",
        "transparency_headerbar=3",
        "outline_color=#e0a030",
        "light_intensity=soft",
        "dark_intensity=strong",
        "hinting=full",
        "font_dpi=120",
        "flatpak=false",
    ]
    assert main(["set", *changes]) == 0
    changed = _current(capsys)
    assert all(changed[key] != before[key] for key in ("theme", "accent", "corners"))

    back = [
        f"{key}={str(value).lower() if isinstance(value, bool) else value}"
        for key, value in before.items()
        if key not in ("accent_color", "effects_reduced")
    ]
    assert main(["set", *back]) == 0

    assert _current(capsys) == before
    assert main(["set", *back]) == 0
    assert capsys.readouterr().out == "Nothing to change.\n"


@pytest.mark.parametrize(
    ("assignment", "message"),
    [
        ("corners=huge", "corners must be one of"),
        ("transparency=101", "transparency must be a whole number"),
        ("transparency_sidebar=5", "transparency_sidebar can be at most transparency_window, 0: 5"),
        ("light_intensity=dark", "light_intensity must be one of soft, normal, strong"),
        ("accent=crimson", "slate, or #rrggbb: 'crimson'"),
        ("outline_color=theme", "outline_color must be one of accent, or #rrggbb"),
        ("text_points=5.9", "text_points must be from 6 to 24, in tenths"),
        ("monospace_points=10.25", "monospace_points must be from 6 to 24"),
        ("text_points=\u0661\u0662", "text_points must be from 6 to 24"),
        ("font=Nowhere Sans", "no font named 'Nowhere Sans' is installed"),
        ("font_dpi=95", "font_dpi must be a whole number from 96 to 192 or screen"),
        ("accent_color=#ffffff", "unknown key 'accent_color'"),
        ("transparency=-1", "transparency must be a whole number"),
        ("transparency=\u0663", "transparency must be a whole number"),
        ("corners=Square", "corners must be one of"),
        ("window_buttons=oval", "window_buttons must be one of"),
        ("=x", "unknown key ''"),
        ("blur=yes", "blur must be one of true, false"),
        ("theme=Nowhere", "no theme is named 'Nowhere'"),
        ("icons=Nowhere", "no icon set named 'Nowhere' is installed"),
        ("color=red", "unknown key 'color'"),
        ("color=red", "icons, flatpak, blur, outline_width"),
        ("corners", "expected KEY=VALUE"),
        ("shadow_size=49", "shadow_size must be a whole number from 0 to 48"),
        ("shadow_size=\u0663", "shadow_size must be a whole number"),
        ("shadow_size_inactive=x", "from 0 to 48 or same"),
        ("shadow_strength=same", "shadow_strength must be a whole number from 0 to 200"),
        ("outline_glow=yes", "outline_glow must be one of true, false"),
        ("shadow_color=blue", "shadow_color must be #rrggbb or theme"),
    ],
)
def test_set_refuses_invalid_values(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    assignment: str,
    message: str,
) -> None:
    _applied_light(monkeypatch, tmp_path, capsys)
    profile = tmp_path / "state" / "bigstyle" / "profile.json"
    written = profile.read_bytes()

    assert main(["set", "corners=square", assignment]) == 2

    assert message in capsys.readouterr().err
    assert profile.read_bytes() == written
    assert not (tmp_path / "config" / "big-compositor").exists()


def test_set_over_unreadable_depth_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _applied_light(monkeypatch, tmp_path, capsys)
    profile = tmp_path / "state" / "bigstyle" / "profile.json"
    written = profile.read_bytes()
    depth = tmp_path / "config" / "bigstyle" / "depth.json"
    depth.parent.mkdir(parents=True, exist_ok=True)
    depth.write_text("{broken")

    assert main(["set", "corners=square"]) == 1

    assert "depth" in capsys.readouterr().err
    assert profile.read_bytes() == written


def test_apply_missing_profile_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _set_xdg_environment(monkeypatch, tmp_path)

    assert main(["apply", "--profile", str(tmp_path / "missing.json")]) == 1

    assert "missing.json" in capsys.readouterr().err
    assert not (tmp_path / "state" / "bigstyle" / "baseline.json").exists()


@pytest.mark.parametrize("arguments", [[], ["paint"], ["set"], ["apply"]])
def test_usage_errors_exit_2(arguments: list[str]) -> None:
    with pytest.raises(SystemExit) as raised:
        main(arguments)

    assert raised.value.code == 2


def test_missing_profile_says_why(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    missing = tmp_path / "missing.json"

    assert main(["validate", str(missing)]) == 1

    assert capsys.readouterr().err == (
        f"bigstyle: error: [Errno 2] {os.strerror(errno.ENOENT)}: '{missing}'\n"
    )


def test_every_compositor_key_is_documented() -> None:
    docs = Path(__file__).parents[3] / "docs" / "user"
    table = (docs / "command-line.md").read_text()
    restore_list = (docs / "what-bigstyle-changes.md").read_text()

    for key in FRAME_KEYS:
        assert re.search(rf"^  {key} +\S", _KEYS_HELP, re.MULTILINE), key
        assert f"| `{key}` |" in table, key
        assert f"`{key}`" in restore_list, key


def test_defaults_are_settable_keys(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Setting every default over a changed style gives each of them back."""
    _applied_light(monkeypatch, tmp_path, capsys)
    assert main(["current", "--defaults", "--json"]) == 0
    defaults = json.loads(capsys.readouterr().out)
    monkeypatch.setattr(
        "bigstyle.cli.installed_families", lambda: (defaults["font"], defaults["monospace_font"])
    )
    assert main(["set", "style=soft", "transparency=9", "shadow_size=3", "subpixel=rgb"]) == 0

    assert main(["set", *(f"{key}={spelled(value)}" for key, value in defaults.items())]) == 0

    current = _current(capsys)
    assert {key: current[key] for key in defaults} == defaults


def test_flatpak_refusal_is_kept(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _applied_light(monkeypatch, tmp_path, capsys)
    assert main(["set", "flatpak=false"]) == 0
    overrides = tmp_path / "data" / "flatpak" / "overrides" / "global"
    overrides.parent.mkdir(parents=True, exist_ok=True)
    refused = "".join(f"!{path};" for path in sorted(MANAGED_PATHS))
    overrides.write_text(f"[Context]\nfilesystems={refused}\n")

    assert main(["set", "flatpak=true"]) == 2

    assert "your Flatpak permissions refuse xdg-config/big-qt-themerc" in capsys.readouterr().err


def _themes(capsys: pytest.CaptureFixture[str]) -> dict[str, dict[str, object]]:
    capsys.readouterr()
    assert main(["themes", "--json"]) == 0
    return {theme["name"]: theme for theme in json.loads(capsys.readouterr().out)}


def test_themes_show_what_choosing_wears(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _applied_light(monkeypatch, tmp_path, capsys)
    assert main(["set", "accent=pink", "dark_intensity=strong"]) == 0
    nord = _themes(capsys)["Nord"]
    assert (nord["mode"], nord["builtin"], nord["scheme"]) == ("dark", True, "nord")

    assert main(["set", "theme=Nord"]) == 0

    worn = json.loads((tmp_path / "state" / "bigstyle" / "profile.json").read_text())
    assert nord["worn"] == worn["colors"]
    assert nord["worn"] != nord["colors"]
    assert nord["terminal"] == [
        "#3b4252", "#bf616a", "#a3be8c", "#ebcb8b", "#81a1c1", "#b48ead", "#88c0d0", "#e5e9f0",
        "#4c566a", "#bf616a", "#a3be8c", "#ebcb8b", "#81a1c1", "#b48ead", "#8fbcbb", "#eceff4",
    ]  # fmt: skip


def test_saved_theme_is_listed_and_renamed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _applied_light(monkeypatch, tmp_path, capsys)
    capsys.readouterr()
    assert main(["show-theme", "nord", "--accent", "#8a2be2"]) == 0
    document = tmp_path / "mine.json"
    document.write_text(capsys.readouterr().out)

    # A theme never takes another's name.
    assert main(["save-theme", str(document)]) == 0
    first = json.loads(capsys.readouterr().out)
    assert first == {"name": "Nord (2)", "scheme": "user-nord-2"}
    assert main(["app-scheme", "bigterminal", first["scheme"]]) == 0

    renamed = {**json.loads(document.read_text()), "name": "Mine"}
    stdin = TextIOWrapper(BytesIO(json.dumps(renamed).encode()))
    monkeypatch.setattr("sys.stdin", stdin)
    capsys.readouterr()
    assert main(["save-theme", "-", "--replace", "Nord (2)"]) == 0
    assert json.loads(capsys.readouterr().out) == {"name": "Mine", "scheme": "user-mine"}

    themes = _themes(capsys)
    assert "Nord (2)" not in themes
    assert (themes["Mine"]["builtin"], themes["Mine"]["sibling"]) == (False, None)
    wearing = json.loads((tmp_path / "config" / "bigstyle" / "app-schemes.json").read_text())
    assert wearing["apps"] == {"bigterminal": "user-mine"}


def _given(monkeypatch: pytest.MonkeyPatch, document: dict[str, object]) -> None:
    stdin = TextIOWrapper(BytesIO(json.dumps(document).encode()))
    monkeypatch.setattr("sys.stdin", stdin)


@pytest.mark.parametrize("name", ["-mine", "-"])
def test_theme_named_like_an_option(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    _applied_light(monkeypatch, tmp_path, capsys)
    capsys.readouterr()
    assert main(["show-theme", "Nord"]) == 0
    document = {**json.loads(capsys.readouterr().out), "name": name}

    _given(monkeypatch, document)
    assert main(["save-theme", "-"]) == 0
    capsys.readouterr()

    assert main(["show-theme", "--", name]) == 0
    assert json.loads(capsys.readouterr().out)["name"] == name
    _given(monkeypatch, document)
    assert main(["show-theme", "--profile", "-", "--accent", "#8a2be2"]) == 0
    accented = json.loads(capsys.readouterr().out)
    assert accented["name"] == name
    assert accented["colors"]["accent_bg_color"] != document["colors"]["accent_bg_color"]
    _given(monkeypatch, {**document, "name": "Mine"})
    assert main(["save-theme", "-", f"--replace={name}"]) == 0
    assert json.loads(capsys.readouterr().out)["name"] == "Mine"
    assert name not in _themes(capsys)


@pytest.mark.parametrize(
    ("document", "message"),
    [
        (b"{", "not valid JSON"),
        (b"[" * 200_000, "not valid JSON"),
        (b"[]", "the root must be an object"),
        (b'{"schema_version": 2}', "unsupported format"),
        (b"\xff", "not valid JSON"),
        (b" " * (MAX_PROFILE_BYTES + 1), "larger than"),
    ],
)
def test_hostile_theme_document_refused(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    document: bytes,
    message: str,
) -> None:
    _set_xdg_environment(monkeypatch, tmp_path)
    monkeypatch.setattr("sys.stdin", TextIOWrapper(BytesIO(document)))

    assert main(["save-theme", "-"]) == 1

    assert message in capsys.readouterr().err
    assert not (tmp_path / "config" / "bigstyle").exists()


def test_builtin_theme_never_replaced(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _set_xdg_environment(monkeypatch, tmp_path)
    save_profile(tmp_path / "theme.json", AppearanceProfile.defaults(ThemeVariant.DARK))

    assert main(["save-theme", str(tmp_path / "theme.json"), "--replace", "Big Escuro"]) == 1

    assert "profile does not exist: Big Escuro" in capsys.readouterr().err


def test_icon_sets_are_those_set_takes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _applied_light(monkeypatch, tmp_path, capsys)

    assert main(["icon-sets", "--json"]) == 0

    assert json.loads(capsys.readouterr().out) == [{"name": "Sample", "label": "Sample"}]


def test_edited_theme_is_worn_again(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _applied_light(monkeypatch, tmp_path, capsys)
    capsys.readouterr()
    assert main(["show-theme", "Nord"]) == 0
    document = {**json.loads(capsys.readouterr().out), "name": "Mine"}
    _given(monkeypatch, document)
    assert main(["save-theme", "-"]) == 0
    assert main(["set", "theme=Mine"]) == 0
    _given(monkeypatch, {**document, "colors": {**document["colors"], "card_bg_color": "#123456"}})
    assert main(["save-theme", "-", "--replace=Mine"]) == 0
    capsys.readouterr()

    assert main(["set", "theme=Mine", "accent=theme"]) == 0

    assert capsys.readouterr().out == "theme=Mine accent=theme\n"
    worn = json.loads((tmp_path / "state" / "bigstyle" / "profile.json").read_text())
    assert worn["colors"]["card_bg_color"] == "#123456"
    assert main(["set", "theme=Mine", "accent=theme"]) == 0
    assert capsys.readouterr().out == "Nothing to change.\n"


def test_set_finishes_a_cut_change(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Every part is written again, the fonts among them, though `current` reads the same."""
    _applied_light(monkeypatch, tmp_path, capsys)
    assert main(["set", "theme=Nord", "text_points=12"]) == 0
    fonts = tmp_path / "config" / "gtk-3.0" / "settings.ini"
    written = fonts.read_text()
    fonts.write_text(re.sub(r"^gtk-font-name=.*\n", "", written, flags=re.MULTILINE))
    (tmp_path / "state" / "bigstyle" / "unfinished").touch()

    assert main(["set", "theme=Nord"]) == 0

    assert sorted(fonts.read_text().splitlines()) == sorted(written.splitlines())
    capsys.readouterr()
    assert main(["status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "applied"


def test_reset_skips_what_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _applied_light(monkeypatch, tmp_path, capsys)
    monkeypatch.setattr("bigstyle.cli.installed_families", lambda: ("Sample Sans", "Sample Mono"))
    changes = ["theme=Nord", "corners=square", "text_points=14", "font=Sample Sans", "accent=red"]
    assert main(["set", "flatpak=false", *changes]) == 0
    overrides = tmp_path / "data" / "flatpak" / "overrides" / "global"
    overrides.parent.mkdir(parents=True, exist_ok=True)
    refused = "".join(f"!{path};" for path in sorted(MANAGED_PATHS))
    overrides.write_text(f"[Context]\nfilesystems={refused}\n")
    capsys.readouterr()

    assert main(["reset"]) == 0

    said = capsys.readouterr().err
    assert "warning: flatpak stays as it is: " in said
    assert "warning: font stays as it is: " in said
    current = _current(capsys)
    assert (current["theme"], current["corners"], current["accent"]) == (
        "Big Escuro",
        "round",
        "theme",
    )
    assert (current["text_points"], current["font"]) == (10, "Sample Sans")
    assert (current["flatpak"], current["flatpak_grantable"]) == (False, False)
    assert "xdg-config/gtk-4.0" in str(current["flatpak_refused"])


@pytest.mark.parametrize(
    ("text", "monospace", "expected"),
    [(24, 10, 10), (14, 14, 10), (14, 12, 10), (12, 14, 12), (8, 8, 10), (14, 8, 8)],
)
def test_reset_text_keeps_the_terminal_legible(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    text: int,
    monospace: int,
    expected: int,
) -> None:
    _applied_light(monkeypatch, tmp_path, capsys)
    assert main(["set", f"text_points={text}", f"monospace_points={monospace}"]) == 0

    assert main(["reset", "text_points"]) == 0

    current = _current(capsys)
    assert (current["text_points"], current["monospace_points"]) == (10, expected)


def test_reset_refuses_keys_without_defaults(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _applied_light(monkeypatch, tmp_path, capsys)

    assert main(["reset", "corners", "icons"]) == 2

    assert "'icons' has no default" in capsys.readouterr().err


def test_reset_puts_back_the_outline(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Named, the compositor's keys go back too; a bare reset leaves them."""
    _applied_light(monkeypatch, tmp_path, capsys)
    assert main(["current", "--defaults", "--json"]) == 0
    default = json.loads(capsys.readouterr().out)["outline_width"]
    assert main(["set", f"outline_width={default + 1}", "shadow_color=#102030"]) == 0

    assert main(["reset"]) == 0
    capsys.readouterr()
    assert _current(capsys)["outline_width"] == default + 1
    assert main(["reset", "outline_width", "shadow_color"]) == 0

    assert capsys.readouterr().out == f"outline_width={default} shadow_color=theme\n"
    assert _current(capsys)["outline_width"] == default


def test_set_says_it_grants_flatpak(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _set_xdg_environment(monkeypatch, tmp_path)

    assert main(["set", "corners=square"]) == 0
    assert capsys.readouterr().out == "corners=square flatpak=true\n"
    assert main(["set", "corners=soft"]) == 0
    assert capsys.readouterr().out == "corners=soft\n"


def test_transparency_reaches_every_part(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _applied_light(monkeypatch, tmp_path, capsys)
    assert main(["set", "transparency_window=20"]) == 0

    assert main(["set", "transparency=20"]) == 0

    current = _current(capsys)
    parts = ("window", "headerbar", "sidebar", "menus")
    assert [current[f"transparency_{part}"] for part in parts] == [20] * 4


def test_reset_reaches_the_exact_default(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Neither value is a named step, though `current` reads both as the default's."""
    _set_xdg_environment(monkeypatch, tmp_path)
    profile = AppearanceProfile.defaults(ThemeVariant.DARK).with_changes(corner_radius=10)
    save_profile(tmp_path / "theme.json", profile)
    assert main(["apply", "--profile", str(tmp_path / "theme.json")]) == 0
    assert main(["set", "text_points=10.5"]) == 0

    assert main(["reset", "text_size", "corners"]) == 0

    assert _current(capsys)["text_points"] == 10
    worn = json.loads((tmp_path / "state" / "bigstyle" / "profile.json").read_text())
    assert worn["corner_radius"] == 9


def test_opt_out_made_meanwhile_holds(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A change that names no Flatpak access grants none another command just declined."""
    _applied_light(monkeypatch, tmp_path, capsys)
    assert main(["set", "corners=square"]) == 0
    real_apply = cli.apply_style

    def after_an_opt_out(*args: Any, **options: Any) -> bool:
        monkeypatch.setattr(cli, "apply_style", real_apply)
        assert main(["set", "flatpak=false"]) == 0
        capsys.readouterr()
        return real_apply(*args, **options)

    monkeypatch.setattr(cli, "apply_style", after_an_opt_out)

    assert main(["set", "corners=soft"]) == 0

    assert "flatpak=true" not in capsys.readouterr().out
    assert _current(capsys)["flatpak"] is False
    assert (tmp_path / "config" / "bigstyle" / "flatpak-declined").is_file()
