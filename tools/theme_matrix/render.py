#!/usr/bin/env python3
"""Render the same window in GTK 3, GTK 4, Qt 5 and Qt 6 under BigStyle themes.

Run it in the nested KWin session of docs/theming-practices.md ("Rendering
safely") with
`--exit-with-session="tools/theme_matrix/render.py OUT --qt6-build QT6 --qt5-build QT5"`.
Each case gets an isolated home, a dconf service of its own and a real
`bigstyle apply`; every toolkit then paints the fixture into OUT/<case>/.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPOSITORY / "packages/core/src"))

from bigstyle.depth import (  # noqa: E402
    ButtonShape,
    DepthPreferences,
    Layout,
    Look,
    encode_depth_preferences,
)
from bigstyle.model import AppearanceProfile, ThemeVariant  # noqa: E402
from bigstyle.presets import COLOR_PRESETS, LIGHT_COLOR_PRESETS  # noqa: E402
from bigstyle.storage import encode_profile  # noqa: E402

HERE = Path(__file__).resolve().parent
FIXTURES = {
    "gtk3": [sys.executable, str(HERE / "fixture_gtk3.py")],
    "gtk4": [sys.executable, str(HERE / "fixture_gtk4.py")],
    "qt5": [sys.executable, str(HERE / "fixture_qt.py"), "5"],
    "qt6": [sys.executable, str(HERE / "fixture_qt.py"), "6"],
}


def profiles() -> dict[str, AppearanceProfile]:
    found = {f"{variant.value}": AppearanceProfile.defaults(variant) for variant in ThemeVariant}
    for preset in (*LIGHT_COLOR_PRESETS, *COLOR_PRESETS):
        found[preset.name] = preset.profile()
    return found


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def case_environment(root: Path) -> dict[str, str]:
    environment = dict(os.environ)
    environment.update(
        HOME=str(root),
        XDG_CONFIG_HOME=str(root / ".config"),
        XDG_DATA_HOME=str(root / ".local/share"),
        XDG_STATE_HOME=str(root / ".local/state"),
        XDG_CURRENT_DESKTOP="KDE",
        QT_QPA_PLATFORMTHEME="kde",
        PYTHONPATH=str(REPOSITORY / "packages/core/src"),
    )
    return environment


def render_case(
    name: str,
    profile: AppearanceProfile,
    depth: DepthPreferences,
    out: Path,
    plugins: dict[str, tuple[Path, Path]],
) -> None:
    look = f"{depth.look.value}-{depth.layout.value}-{depth.button_shape.value}"
    case = out / f"{slug(name)}--{look}"
    root = case / "home"
    shutil.rmtree(case, ignore_errors=True)
    (root / ".config/bigstyle").mkdir(parents=True)
    (root / ".config/bigstyle/depth.json").write_bytes(encode_depth_preferences(depth))
    profile_file = case / "profile.json"
    profile_file.write_bytes(encode_profile(profile))
    environment = case_environment(root)
    dconf = subprocess.Popen(["/usr/lib/dconf-service"], env=environment)
    try:
        time.sleep(0.3)
        subprocess.run(
            [sys.executable, "-m", "bigstyle.cli", "apply", "--profile", str(profile_file)],
            env=environment,
            check=True,
            capture_output=True,
        )
        for toolkit, command in FIXTURES.items():
            toolkit_environment = dict(environment)
            # No settings portal runs here; libadwaita reads the scheme only from one.
            toolkit_environment["ADW_DEBUG_COLOR_SCHEME"] = (
                "prefer-dark" if profile.variant is ThemeVariant.DARK else "prefer-light"
            )
            if toolkit in plugins:
                plugin_root, libraries = plugins[toolkit]
                toolkit_environment["QT_PLUGIN_PATH"] = str(plugin_root)
                toolkit_environment["LD_LIBRARY_PATH"] = str(libraries)
            run = subprocess.run(
                [*command, str(case / f"{toolkit}.png")],
                env=toolkit_environment,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            if run.returncode != 0:
                print(f"{name} {look} {toolkit}: {run.stderr[-400:]}", file=sys.stderr)
    finally:
        dconf.terminate()
        dconf.wait()
    shutil.rmtree(root)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    # The XDG homes made under it must be absolute paths.
    parser.add_argument("out", type=lambda text: Path(text).absolute())
    parser.add_argument("--theme", action="append", help="theme name; repeat; default all")
    parser.add_argument("--look", action="append", choices=[look.value for look in Look])
    parser.add_argument("--layout", action="append", choices=[layout.value for layout in Layout])
    parser.add_argument(
        "--button-shape", action="append", choices=[shape.value for shape in ButtonShape]
    )
    parser.add_argument(
        "--qt6-build", type=Path, required=True, help="big-qt-theme Qt 6 build directory"
    )
    parser.add_argument(
        "--qt5-build", type=Path, required=True, help="big-qt-theme Qt 5 build directory"
    )
    arguments = parser.parse_args()
    plugins = {}
    for toolkit, build in (("qt6", arguments.qt6_build), ("qt5", arguments.qt5_build)):
        styles = arguments.out / f"plugins-{toolkit}" / "styles"
        styles.mkdir(parents=True, exist_ok=True)
        for library in (build / "bin").glob("big-qt-theme*.so"):
            shutil.copy2(library, styles / library.name)
        plugins[toolkit] = (styles.parent, build / "bin")
    available = profiles()
    names = arguments.theme or list(available)
    depths = [
        DepthPreferences(look=Look(look), layout=Layout(layout), button_shape=ButtonShape(shape))
        for look in (arguments.look or [DepthPreferences.defaults().look.value])
        for layout in (arguments.layout or [Layout.INTEGRATED.value])
        for shape in (arguments.button_shape or [ButtonShape.CIRCLE.value])
    ]
    for name in names:
        for depth in depths:
            render_case(name, available[name], depth, arguments.out, plugins)
    print(json.dumps({"cases": len(names) * len(depths), "out": str(arguments.out)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
