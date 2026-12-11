from pathlib import Path

import pytest
from bigstyle.blur import BlurSwitch, read_blur_switch, set_blur_switch
from bigstyle.transaction import UserPaths

KWINRC = """[Plugins]
wobblywindowsEnabled=true

[Effect-blur]
BlurStrength=3
"""


@pytest.fixture
def paths(tmp_path: Path) -> UserPaths:
    return UserPaths(tmp_path / "config", tmp_path / "data", tmp_path / "state")


def test_kwin_switch_is_its_blur_effect(paths: UserPaths) -> None:
    # No session bus: KWin is not told, as when it is not running.
    kde = {"XDG_CURRENT_DESKTOP": "KDE"}
    kwinrc = paths.config_home / "kwinrc"
    kwinrc.parent.mkdir(parents=True)
    kwinrc.write_text(KWINRC)

    on = read_blur_switch(paths, kde)
    set_blur_switch(paths, False, kde)

    assert on is not None and on.on
    assert kwinrc.read_text() == KWINRC.replace(
        "wobblywindowsEnabled=true\n", "wobblywindowsEnabled=true\nblurEnabled=false\n"
    )
    assert read_blur_switch(paths, kde) == BlurSwitch(kwinrc, on=False)


def test_reduced_effects_hold_the_compositor_blur(paths: UserPaths) -> None:
    big = {"XDG_CURRENT_DESKTOP": "big-compositor:big"}
    config = paths.config_home / "big-compositor" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text("[effects]\nblur = true\nreduced = true\n")

    switch = read_blur_switch(paths, big)

    assert switch is not None and (switch.on, switch.held) == (True, True)


def test_unswitched_blur_is_the_compositors_decision(paths: UserPaths) -> None:
    big = {"XDG_CURRENT_DESKTOP": "big-compositor:big"}
    config = paths.config_home / "big-compositor" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text("[effects]\nreduced = false\n")

    def unasked() -> bool:
        raise AssertionError("a switched blur needs no announcement")

    assert read_blur_switch(paths, big, lambda: False) == BlurSwitch(config, on=False)
    assert read_blur_switch(paths, big, lambda: True) == BlurSwitch(config, on=True)
    config.write_text("[effects]\nblur = false\n")
    assert read_blur_switch(paths, big, unasked) == BlurSwitch(config, on=False)


def test_other_desktops_have_no_switch(paths: UserPaths) -> None:
    gnome = {"XDG_CURRENT_DESKTOP": "GNOME"}

    assert read_blur_switch(paths, gnome) is None
    with pytest.raises(ValueError, match="no blur switch"):
        set_blur_switch(paths, False, gnome)
