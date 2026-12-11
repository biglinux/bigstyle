import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest
from bigstyle.depth import DepthPreferences
from bigstyle.gtk import generate_reduced_css

MODULE = Path(__file__).parents[1] / "build" / "libbigstyle-gtk3.so"
CAPABILITIES = re.compile(r"ext_background_effect_manager_v1#\d+\.capabilities\((\d+)\)")

pytestmark = [
    pytest.mark.skipif(
        os.environ.get("BIGSTYLE_CONTRACT_DISPLAY") != "1", reason="needs a dedicated display"
    ),
    pytest.mark.skipif(not MODULE.exists(), reason="build packages/gtk3-module first"),
]


def test_running_window_follows_the_stylesheet(tmp_path: Path) -> None:
    (tmp_path / "gtk-3.0").mkdir()
    run = subprocess.run(
        [sys.executable, str(Path(__file__).parent / "reload_app.py")],
        env={**os.environ, "XDG_CONFIG_HOME": str(tmp_path), "GTK3_MODULES": str(MODULE)},
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )

    lines = dict(line.split("=", 1) for line in run.stdout.split())
    assert lines["initial"] == "#ff0000"
    assert lines["replaced"] == "#00ff00"
    assert lines["removed"] not in ("#ff0000", "#00ff00")
    assert "bigstyle" not in run.stderr


def test_theme_reader_gets_new_stylesheet(tmp_path: Path) -> None:
    """Chrome reads its colors when the theme is announced changed, which an
    apply does before this module has reloaded the stylesheet."""
    (tmp_path / "gtk-3.0").mkdir()
    run = subprocess.run(
        [sys.executable, str(Path(__file__).parent / "theme_follower_app.py")],
        env={**os.environ, "XDG_CONFIG_HOME": str(tmp_path), "GTK3_MODULES": str(MODULE)},
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )

    assert "read=#00ff00" in run.stdout, run.stdout


@pytest.mark.parametrize("name", ["bigstyle-live.css", "bigstyle-contrast.css"])
def test_fifo_stylesheet_never_blocks_startup(tmp_path: Path, name: str) -> None:
    (tmp_path / "gtk-3.0").mkdir()
    os.mkfifo(tmp_path / "gtk-3.0" / name)
    # The module reads the contrast sheet only while high contrast is on.
    keyfile = tmp_path / "glib-2.0" / "settings" / "keyfile"
    keyfile.parent.mkdir(parents=True)
    keyfile.write_text("[org/gnome/desktop/a11y/interface]\nhigh-contrast=true\n")
    probe = (
        "import gi; gi.require_version('Gtk', '3.0'); "
        "from gi.repository import Gtk; Gtk.init(); print('started')"
    )
    run = subprocess.run(
        [sys.executable, "-c", probe],
        env={
            **os.environ,
            "XDG_CONFIG_HOME": str(tmp_path),
            "GTK3_MODULES": str(MODULE),
            "GSETTINGS_BACKEND": "keyfile",
        },
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )

    assert run.stdout == "started\n"


# A radius missing, out of 0 to 64 or not a number takes the default corner
# radius, 12 (DEFAULT_CORNER_RADIUS in background-effect.c).
@pytest.mark.parametrize(
    ("settings", "radius"),
    [("Radius=9\n", 9), ("", 12), ("Radius=65\n", 12), ("Radius=-1\n", 12), ("Radius=x\n", 12)],
)
def test_blur_leaves_out_shadow_and_menus(tmp_path: Path, settings: str, radius: int) -> None:
    (tmp_path / "bigstyle").mkdir()
    (tmp_path / "bigstyle" / "blur.ini").write_text(f"[Blur]\n{settings}")
    run = subprocess.run(
        [sys.executable, str(Path(__file__).parent / "blur_app.py")],
        env={
            **os.environ,
            "XDG_CONFIG_HOME": str(tmp_path),
            "GTK3_MODULES": str(MODULE),
            "BIGSTYLE_BLUR_DEBUG": "1",
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )

    regions = [line for line in run.stderr.splitlines() if " region " in line]
    assert "menu-mapped=True" in run.stdout
    assert len(regions) == 1
    # The shadow GTK draws around a header bar window lies outside the region.
    assert "at 0,0" not in regions[0]
    assert regions[0].endswith(f"radius {radius}")


def test_window_shown_again_is_blurred_again(tmp_path: Path) -> None:
    """GTK 3 destroys a window's surface when it hides and makes a new one
    when it shows: an effect kept from the old one ended the program, or
    left the new one without blur."""
    (tmp_path / "bigstyle").mkdir()
    (tmp_path / "bigstyle" / "blur.ini").write_text("[Blur]\nRadius=9\nMenus=true\n")
    run = subprocess.run(
        [sys.executable, str(Path(__file__).parent / "reshow_app.py")],
        env={
            **os.environ,
            "XDG_CONFIG_HOME": str(tmp_path),
            "GTK3_MODULES": str(MODULE),
            "BIGSTYLE_BLUR_DEBUG": "1",
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert run.returncode == 0, run.stderr
    steps = re.split(r"^step=(\S+)$", run.stderr, flags=re.MULTILINE)[1:]
    regions = {
        name: re.findall(r"bigstyle-blur: region (\d+)x", notes)
        for name, notes in zip(steps[::2], steps[1::2], strict=True)
    }
    assert regions["menu"] == regions["menu-again"] != [], regions
    assert regions["same-size"] == regions["resized"] != [], regions
    assert regions["resized"] != regions["shown"], regions


def test_opaque_content_blurs_only_menus(tmp_path: Path) -> None:
    """A theme whose content is opaque blurs its translucent menus and no window."""
    (tmp_path / "bigstyle").mkdir()
    (tmp_path / "bigstyle" / "blur.ini").write_text("[Blur]\nRadius=9\nWindows=false\nMenus=true\n")
    run = subprocess.run(
        [sys.executable, str(Path(__file__).parent / "reshow_app.py")],
        env={
            **os.environ,
            "XDG_CONFIG_HOME": str(tmp_path),
            "GTK3_MODULES": str(MODULE),
            "BIGSTYLE_BLUR_DEBUG": "1",
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert run.returncode == 0, run.stderr
    steps = re.split(r"^step=(\S+)$", run.stderr, flags=re.MULTILINE)[1:]
    regions = {
        name: re.findall(r"bigstyle-blur: region (\d+)x", notes)
        for name, notes in zip(steps[::2], steps[1::2], strict=True)
    }
    assert regions["menu"] != [], regions
    assert regions["shown"] == regions["resized"] == [], regions


def test_a_running_window_follows_the_compositor(tmp_path: Path) -> None:
    """big-compositor announces its blur switch as the effect's capability."""
    named = os.environ.get("BIGSTYLE_COMPOSITOR_CONFIG")
    if not named:
        pytest.skip("needs BIGSTYLE_COMPOSITOR_CONFIG, the file of the compositor in use")
    config = Path(named)
    original = config.read_text() if config.exists() else ""
    if "[effects]" in original:
        pytest.skip("the compositor's configuration already sets its effects")
    (tmp_path / "bigstyle").mkdir()
    (tmp_path / "bigstyle" / "blur.ini").write_text("[Blur]\nRadius=9\n")
    try:
        config.write_text(f"{original}\n[effects]\nblur = true\n")
        time.sleep(0.5)
        app = subprocess.Popen(
            [sys.executable, str(Path(__file__).parent / "blur_app.py"), "5"],
            env={
                **os.environ,
                "XDG_CONFIG_HOME": str(tmp_path),
                "GTK3_MODULES": str(MODULE),
                "BIGSTYLE_BLUR_DEBUG": "1",
                "WAYLAND_DEBUG": "client",
            },
            stderr=subprocess.PIPE,
            text=True,
        )
        time.sleep(1.5)
        config.write_text(f"{original}\n[effects]\nblur = false\n")
        time.sleep(1.5)
        config.write_text(f"{original}\n[effects]\nblur = true\n")
        _, stderr = app.communicate(timeout=30)
    finally:
        config.write_text(original)

    assert app.returncode == 0
    flips = list(CAPABILITIES.finditer(stderr))
    assert [flip.group(1) for flip in flips] == ["1", "0", "1"]
    on, off, back = (
        stderr[start:end]
        for start, end in (
            (0, flips[1].start()),
            (flips[1].end(), flips[2].start()),
            (flips[2].end(), len(stderr)),
        )
    )
    assert "set_blur_region" in on
    assert "bigstyle-blur: cleared" in off
    assert "set_blur_region" not in off
    assert "set_blur_region" in back


REDUCED = "[effects]\nreduced = true\n"
ROUND = "[effects]\nreduced = false\n"
ALWAYS = '[decorations]\nsquare_corners = "always"\n'
# Keys of the shadow and sides, which the module reads none of.
SHADOW = "[decorations]\nshadow_size = 38\nborder_width = 4\n"


def radius(pixels: int) -> str:
    return f"[decorations]\ncorner_radius = {pixels}\n"


@pytest.mark.parametrize(
    ("desktop", "initial", "steps", "square"),
    [
        ("big-compositor:big", ROUND, [REDUCED, ROUND], [False, True, False]),
        ("big-compositor:big", REDUCED, [], [True]),
        ("big-compositor:big", ROUND, [ALWAYS, ROUND], [False, True, False]),
        ("big-compositor:big", radius(0), [radius(40)], [True, False]),
        # The keys are big-compositor's: under KWin its title bars stay round.
        ("KDE", REDUCED, [], [False]),
        ("KDE", ALWAYS, [], [False]),
    ],
)
def test_window_corners_follow_the_compositor(
    tmp_path: Path, desktop: str, initial: str, steps: list[str], square: list[bool]
) -> None:
    reports = _frame_reports(tmp_path, desktop, initial, steps)

    assert [report["window"] == "255" for report in reports] == square, reports
    # Menus keep their corners.
    assert all(report["menu"] != "255" for report in reports), reports


def test_compositor_draws_window_shadows(tmp_path: Path) -> None:
    reports = _frame_reports(tmp_path, "big-compositor:big", SHADOW, [REDUCED], "shadows_app.py")
    (tmp_path / "kde").mkdir()
    elsewhere = _frame_reports(tmp_path / "kde", "KDE", SHADOW, [], "shadows_app.py")

    # In big-compositor's session, behind and in use, only the transparent
    # margin GTK 3 resizes from, whatever the shadow and sides.
    assert len({report["shadow"] for report in reports}) == 1, reports
    assert all(report["alpha"] == "0" for report in reports), reports
    # Under another compositor the theme's shadow stays.
    assert int(elsewhere[1]["alpha"]) > 0, elsewhere


def _frame_reports(
    tmp_path: Path, desktop: str, initial: str, steps: list[str], app: str = "corners_app.py"
) -> list[dict[str, str]]:
    """Run the corner probe, or `app`, under `initial`, then each of `steps`,
    as the compositor's `config.toml`; one report of each window at each."""
    (tmp_path / "gtk-3.0").mkdir()
    (tmp_path / "gtk-3.0" / "bigstyle-reduced.css").write_text(
        generate_reduced_css(DepthPreferences.defaults(), gtk4=False)
    )
    (tmp_path / "big-compositor").mkdir()
    (tmp_path / "big-compositor" / "config.toml").write_text(initial)
    run = subprocess.run(
        [sys.executable, str(Path(__file__).parent / app), *steps],
        env={
            **os.environ,
            "XDG_CONFIG_HOME": str(tmp_path),
            "GTK3_MODULES": str(MODULE),
            "GTK_THEME": "adw-gtk3",
            "XDG_CURRENT_DESKTOP": desktop,
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    return [
        dict(part.split("=") for part in window.split())
        for line in run.stdout.splitlines()
        for window in line.split(" | ")
    ]
