#!/usr/bin/env python3
"""Open real programs under BigStyle themes and check what they paint.

It runs in a nested KWin session at 3840x2160, with the programs on KWin
itself so spectacle captures them; CONTRIBUTING.md gives the command.
One isolated home gets a dconf service and a settings portal of its own. The
programs open under the first theme; every later theme is applied while they
run and captured (`live.png`), then they reopen and are captured again
(`fresh.png`). A program that follows an apply paints the same pixels both
times. Each capture is also searched for the stock surfaces of libadwaita,
adw-gtk3 and Breeze, which a themed window should not show.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image, ImageChops

REPOSITORY = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPOSITORY / "packages/core/src"))

from bigstyle.depth import DepthPreferences, Look, encode_depth_preferences  # noqa: E402
from bigstyle.gtk import generate_gtk4_css, root_declarations  # noqa: E402
from bigstyle.storage import encode_profile  # noqa: E402
from render import profiles, slug  # noqa: E402

# Wayland app id, command; a program not installed is left out.
PROGRAMS = (
    ("org.gnome.Nautilus", ["nautilus", "--new-window", "/usr"]),
    ("org.gnome.TextEditor", ["gnome-text-editor", "--new-window"]),
    ("com.biglinux.BigStyle", [sys.executable, "-m", "bigstyle_gui.app"]),
    ("thunar", ["thunar", "/usr"]),
    ("nemo", ["nemo", "/usr"]),
    ("org.kde.dolphin", ["dolphin", "--new-window", "/usr"]),
    ("org.kde.kate", ["kate", "--new"]),
)
SLOT = (960, 1080)
# KWin draws the title bars from the session's own home, not the one themed here.
TITLE_BAR = 40
# Window, view, bar and accent surfaces each toolkit paints when nothing styles it.
STOCK = {
    "#fafafb", "#fafafa", "#ffffff", "#ebebed", "#ebebeb", "#3584e4",  # light
    "#222226", "#1d1d20", "#2e2e32", "#242424", "#1e1e1e", "#303030",  # dark
    "#eff0f1", "#fcfcfc", "#31363b", "#232629", "#3daee9",  # Breeze
}  # fmt: skip
LEAK_SHARE = 0.01


def environment(home: Path, gtk3_module: Path, qt_theme: tuple[Path, Path]) -> dict[str, str]:
    variables = dict(os.environ)
    variables.update(
        HOME=str(home),
        XDG_CONFIG_HOME=str(home / ".config"),
        XDG_DATA_HOME=str(home / ".local/share"),
        XDG_STATE_HOME=str(home / ".local/state"),
        XDG_CACHE_HOME=str(home / ".cache"),
        XDG_CURRENT_DESKTOP="KDE",
        QT_QPA_PLATFORMTHEME="kde",
        QT_PLUGIN_PATH=str(qt_theme[0]),
        LD_LIBRARY_PATH=str(qt_theme[1]),
        GTK_MODULES=str(gtk3_module),
        # GDK takes settings only from a portal the bus could start, and this
        # session runs one it has no service file for.
        GDK_DEBUG="portals",
        PYTHONPATH=f"{REPOSITORY / 'packages/core/src'}:{REPOSITORY / 'packages/gui/src'}",
    )
    return variables


def apply(home: Path, name: str, look: Look, variables: dict[str, str]) -> None:
    (home / ".config/bigstyle").mkdir(parents=True, exist_ok=True)
    depth = DepthPreferences(look=look)
    (home / ".config/bigstyle/depth.json").write_bytes(encode_depth_preferences(depth))
    profile_file = home / "profile.json"
    profile_file.write_bytes(encode_profile(profiles()[name]))
    subprocess.run(
        [sys.executable, "-m", "bigstyle.cli", "apply", "--profile", str(profile_file)],
        env=variables,
        check=True,
        capture_output=True,
    )


def kwin_script(source: str, variables: dict[str, str], scratch: Path) -> None:
    script = scratch / "layout.js"
    script.write_text(source, encoding="utf-8")
    reply = subprocess.run(
        ["gdbus", "call", "--session", "--dest", "org.kde.KWin", "--object-path",
         "/Scripting", "--method", "org.kde.kwin.Scripting.loadScript", str(script),
         f"layout{time.monotonic_ns()}"],
        env=variables, check=True, capture_output=True, text=True,
    )  # fmt: skip
    number = reply.stdout.strip("()\n ,")
    path = f"/Scripting/Script{number}"
    for method in ("run", "stop"):
        subprocess.run(
            ["gdbus", "call", "--session", "--dest", "org.kde.KWin", "--object-path", path,
             "--method", f"org.kde.kwin.Script.{method}"],
            env=variables, check=False, capture_output=True,
        )  # fmt: skip
        time.sleep(0.5)


def lay_out(ids: list[str], variables: dict[str, str], scratch: Path) -> None:
    width, height = SLOT
    kwin_script(
        f"""
const ids = {json.dumps(ids)};
for (const w of workspace.windowList()) {{
  if (!w.normalWindow) continue;
  const slot = ids.indexOf(w.desktopFileName) >= 0 ? ids.indexOf(w.desktopFileName)
                                                   : ids.indexOf(w.resourceClass);
  if (slot < 0) continue;
  w.frameGeometry = {{ x: (slot % 4) * {width}, y: Math.floor(slot / 4) * {height},
                       width: {width}, height: {height} }};
}}
""",
        variables,
        scratch,
    )


def capture(path: Path, variables: dict[str, str]) -> Image.Image:
    subprocess.run(
        ["spectacle", "--background", "--nonotify", "--fullscreen", "--output", str(path)],
        env=variables,
        check=True,
        capture_output=True,
        timeout=30,
    )
    return Image.open(path).convert("RGB")


def slot_box(slot: int) -> tuple[int, int, int, int]:
    width, height = SLOT
    x, y = (slot % 4) * width, (slot // 4) * height
    return x, y, x + width, y + height


def leaks(image: Image.Image, theme_colors: set[str]) -> dict[str, float]:
    """Return each stock surface the image shows over `LEAK_SHARE` of its area."""
    counts = image.getcolors(image.width * image.height) or []
    found = {}
    for count, (red, green, blue) in counts:
        color = f"#{red:02x}{green:02x}{blue:02x}"
        share = count / (image.width * image.height)
        if color in STOCK and color not in theme_colors and share > LEAK_SHARE:
            found[color] = round(share, 3)
    return found


def differing(first: Image.Image, second: Image.Image) -> int:
    mask = ImageChops.difference(first, second).convert("L").point(lambda v: 255 if v > 12 else 0)
    return sum(1 for value in mask.get_flattened_data() if value)


class Programs:
    def __init__(
        self,
        programs: list[tuple[str, list[str]]],
        variables: dict[str, str],
        logs: Path,
    ) -> None:
        self.variables = variables
        self.logs = logs
        self.running: list[subprocess.Popen[bytes]] = []
        self.programs = [
            (app_id, command) for app_id, command in programs if shutil.which(command[0])
        ]
        self.ids = [app_id for app_id, _command in self.programs]

    def start(self, scratch: Path) -> None:
        for app_id, command in self.programs:
            log = (self.logs / f"{app_id}.log").open("ab")
            self.running.append(
                subprocess.Popen(command, env=self.variables, stdout=log, stderr=log)
            )
            time.sleep(1.5)
        time.sleep(3)
        lay_out(self.ids, self.variables, scratch)
        time.sleep(1.5)

    def stop(self) -> None:
        for process in self.running:
            process.terminate()
        for process in self.running:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        self.running.clear()


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    # The XDG homes made under it must be absolute paths.
    parser.add_argument("out", type=lambda text: Path(text).absolute())
    parser.add_argument(
        "--case", action="append", help="THEME[:LOOK]; repeat; default every theme, flat"
    )
    parser.add_argument("--qt6-build", type=Path, required=True, help="big-qt-theme Qt 6 build")
    parser.add_argument(
        "--gtk3-module",
        type=Path,
        default=REPOSITORY / "packages/gtk3-module/build/libbigstyle-gtk3.so",
    )
    parser.add_argument(
        "--audio-converter",
        type=Path,
        help="big-audio-converter's usr/share/biglinux, to open it with the others",
    )
    return parser.parse_args()


def _start_services(variables: dict[str, str]) -> list[subprocess.Popen[bytes]]:
    """Start the session's settings store and portals, in the order they need."""
    services = [
        subprocess.Popen(["/usr/lib/dconf-service"], env=variables),
        subprocess.Popen(
            ["/usr/lib/xdg-desktop-portal-gtk"], env={**variables, "XDG_CURRENT_DESKTOP": "GNOME"}
        ),
    ]
    time.sleep(1)
    services.append(
        subprocess.Popen(
            ["/usr/lib/xdg-desktop-portal"], env={**variables, "XDG_CURRENT_DESKTOP": "GNOME"}
        )
    )
    time.sleep(2)
    return services


def main() -> int:
    arguments = _arguments()
    cases = [
        (name, Look(look or Look.FLAT.value))
        for name, _, look in (case.partition(":") for case in arguments.case or profiles())
    ]
    programs = list(PROGRAMS)
    if arguments.audio_converter is not None:
        main_file = arguments.audio_converter / "audio-converter/main.py"
        programs.append(("br.com.biglinux.audio.converter", [sys.executable, str(main_file)]))
    out = arguments.out
    styles = out / "plugins-qt6" / "styles"
    styles.mkdir(parents=True, exist_ok=True)
    shutil.copy2(arguments.qt6_build / "bin/big-qt-theme6.so", styles / "big-qt-theme6.so")
    home = out / "home"
    shutil.rmtree(home, ignore_errors=True)
    home.mkdir(parents=True)
    # The set BigLinux ships, whose folders take the accent.
    (home / ".config").mkdir()
    (home / ".config/kdeglobals").write_text("[Icons]\nTheme=bigicons-papient\n", encoding="utf-8")
    qt_theme = (styles.parent, arguments.qt6_build / "bin")
    variables = environment(home, arguments.gtk3_module, qt_theme)
    services = _start_services(variables)
    running = Programs(programs, variables, out)
    report = []
    try:
        for index, (name, look) in enumerate(cases):
            case = out / f"{slug(name)}--{look.value}"
            case.mkdir(parents=True, exist_ok=True)
            apply(home, name, look, variables)
            css = generate_gtk4_css(profiles()[name], DepthPreferences(look=look))
            theme = {value for value in root_declarations(css).values() if value.startswith("#")}
            time.sleep(6)
            live = None
            if index:
                lay_out(running.ids, variables, out)
                live = capture(case / "live.png", variables)
                running.stop()
            running.start(out)
            fresh = capture(case / "fresh.png", variables)
            for slot, app_id in enumerate(running.ids):
                left, top, right, bottom = slot_box(slot)
                box = (left, top + TITLE_BAR, right, bottom)
                entry = {"theme": name, "look": look.value, "program": app_id}
                entry["leaks"] = leaks(fresh.crop(box), theme)
                # BigStyle's own window keeps showing the choice it was opened on.
                if live is not None and app_id != "com.biglinux.BigStyle":
                    entry["live_differs"] = differing(live.crop(box), fresh.crop(box))
                report.append(entry)
                print(json.dumps(entry), flush=True)
    finally:
        running.stop()
        for service in services:
            service.terminate()
            service.wait()
    (out / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
