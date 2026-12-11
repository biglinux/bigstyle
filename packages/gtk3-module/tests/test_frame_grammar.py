"""The GTK 3 module and BigStyle read big-compositor's corners alike.

Two readers of one file: `window_frame` in compositor.py, which writes GTK 4's
frame, and `read_frame` in window-frame.c, which the GTK 3 module runs in each
program. One table runs through both, and `tomllib` says which texts are TOML
and what they hold.
"""

import subprocess
import tomllib
from pathlib import Path

import pytest
from bigstyle.compositor import CORNER_RADII, window_frame

SOURCE = Path(__file__).parents[1] / "src"

# Config text, then the radius (None where it does not read) and whether the
# corners are square.
CASES = [
    ("", None, False),
    ("[decorations]\ncorner_radius = 12\n", 12, False),
    ("[decorations]\ncorner_radius = 1_2\n", 12, False),
    ("[decorations]\ncorner_radius = +12\n", 12, False),
    ("[decorations]\ncorner_radius = -0\n", 0, False),
    ("[decorations]\ncorner_radius = 0\n", 0, False),
    ("[decorations]\ncorner_radius = 64\n", 64, False),
    ("[decorations]\ncorner_radius = 65\n", 64, False),
    ("[decorations]\ncorner_radius = 9223372036854775807\n", 64, False),
    ("[decorations]\ncorner_radius = 12 # BigStyle, was 8\n", 12, False),
    ("[ decorations ]\ncorner_radius = 12\n", 12, False),
    ("[decorations]\ncorner_radius=12\n", 12, False),
    ("[decorations]\ncorner_radius = 010\n", None, False),
    ("[decorations]\ncorner_radius = 1__2\n", None, False),
    ("[decorations]\ncorner_radius = 12_\n", None, False),
    ("[decorations]\ncorner_radius = -5\n", None, False),
    ("[decorations]\ncorner_radius = 12.0\n", None, False),
    ('[decorations]\ncorner_radius = "12"\n', None, False),
    ("[decorations]\ncorner_radius = ١٢\n", None, False),
    ("[decorations]\ncorner_radius = １２\n", None, False),
    ("[decorations]\ncorner_radius = " + "9" * 5000 + "\n", None, False),
    ("[effects]\ncorner_radius = 12\n", None, False),
    ('[decorations]\nsquare_corners = "always"\n', None, True),
    ("[decorations]\nsquare_corners = 'always'\n", None, True),
    ('[decorations]\nsquare_corners = "never"\n', None, False),
    ("[ effects ]\nreduced = true\n[decorations]\ncorner_radius = 9\n", 9, True),
]
# Integers TOML holds that neither reader takes. The compositor's settings
# write decimal only; TOML refuses an integer past 64 bits, which tomllib reads.
OUTSIDE_THE_GRAMMAR = [
    "[decorations]\ncorner_radius = 0x10\n",
    "[decorations]\ncorner_radius = 0o20\n",
    "[decorations]\ncorner_radius = 9223372036854775808\n",
]

_HARNESS = """\
#include "window-frame.c"

int
main (int argc, char **argv)
{
  for (int index = 1; index < argc; index++)
    {
      g_autoptr (GFile) file = g_file_new_for_path (argv[index]);
      WindowFrame read = read_frame (file);

      g_print ("%d %d\\n", read.radius, read.square);
    }
  return 0;
}
"""


def _toml_radius(text: str) -> int | None:
    """Return the radius TOML holds in `text`, at most the compositor's; None for none."""
    try:
        value = tomllib.loads(text).get("decorations", {}).get("corner_radius")
    except tomllib.TOMLDecodeError, ValueError:
        return None
    if type(value) is not int or value < 0:
        return None
    return min(value, CORNER_RADII[1])


@pytest.mark.parametrize(("text", "radius", "square"), CASES)
def test_the_table_agrees_with_toml(text: str, radius: int | None, square: bool) -> None:
    assert _toml_radius(text) == radius


@pytest.mark.parametrize(("text", "radius", "square"), CASES)
def test_bigstyle_reads_the_table(text: str, radius: int | None, square: bool) -> None:
    frame = window_frame(text)

    assert (frame.radius, frame.square) == (radius, square)


def test_neither_reader_takes_other_integers(tmp_path: Path) -> None:
    assert all(_toml_radius(text) is not None for text in OUTSIDE_THE_GRAMMAR)
    assert [window_frame(text).radius for text in OUTSIDE_THE_GRAMMAR] == [None] * 3
    assert _module_reads(tmp_path, OUTSIDE_THE_GRAMMAR) == [(None, False)] * 3


def test_the_module_reads_the_table(tmp_path: Path) -> None:
    read = _module_reads(tmp_path, [text for text, _radius, _square in CASES])

    assert read == [(radius, square) for _text, radius, square in CASES]


def _module_reads(tmp_path: Path, texts: list[str]) -> list[tuple[int | None, bool]]:
    """Return what window-frame.c reads in each text: its radius, and whether square."""
    flags = subprocess.run(
        ["pkg-config", "--cflags", "--libs", "gio-2.0"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    harness = tmp_path / "harness.c"
    harness.write_text(_HARNESS)
    program = tmp_path / "harness"
    subprocess.run(
        [
            "cc",
            "-std=c11",
            f"-I{SOURCE}",
            "-o",
            str(program),
            str(harness),
            str(SOURCE / "follow-file.c"),
            *flags,
        ],
        check=True,
    )
    configs = []
    for index, text in enumerate(texts):
        config = tmp_path / f"config-{index}.toml"
        config.write_text(text)
        configs.append(str(config))
    run = subprocess.run([str(program), *configs], capture_output=True, text=True, check=True)
    read = []
    for line in run.stdout.splitlines():
        radius, square = (int(field) for field in line.split())
        read.append((None if radius < 0 else radius, bool(square)))
    return read
