"""follow-file.c reports its file, lets go of a folder that goes, and reads
only a bounded regular file.

A C harness follows one file with `follow_file` and prints a line each time it
is told the file changed; given a second argument, it prints what
`read_followed_file` returns instead.
"""

import os
import subprocess
import time
from pathlib import Path

SOURCE = Path(__file__).parents[1] / "src"

_HARNESS = r"""
#include <stdio.h>
#include "follow-file.h"

static void
changed (void)
{
  puts ("changed");
  fflush (stdout);
}

int
main (int argc, char **argv)
{
  g_autoptr (GFile) file = g_file_new_for_path (argv[1]);

  if (argc > 2)
    {
      g_autofree char *text = read_followed_file (file);

      fputs (text != NULL ? text : "(none)", stdout);
      return 0;
    }
  follow_file (file, changed);
  puts ("following");
  fflush (stdout);
  g_main_loop_run (g_main_loop_new (NULL, FALSE));
  return 0;
}
"""

# GLib looks for a missing watched folder every 4 seconds (inotify-missing.c).
_MISSING_FOLDER_SCAN = 4


def test_followed_file_reported_folder_released(tmp_path: Path) -> None:
    folder = tmp_path / "big-compositor"
    folder.mkdir()
    config = folder / "config.toml"
    follower = subprocess.Popen([str(_build(tmp_path)), str(config)], stdout=subprocess.PIPE)
    try:
        assert follower.stdout is not None
        output = follower.stdout.fileno()
        assert os.read(output, 64) == b"following\n"
        os.set_blocking(output, False)

        _replace(folder / "other.toml", "[decorations]\n")
        assert _told(output) == 0

        _replace(config, "[decorations]\ncorner_radius = 4\n")
        assert _told(output) > 0

        config.unlink()
        assert _told(output) > 0

        (folder / "other.toml").unlink()
        folder.rmdir()
        # Still followed, the folder would be watched again once it is back.
        folder.mkdir()
        time.sleep(_MISSING_FOLDER_SCAN + 1)
        assert _inotify_watches(follower.pid) == 0
        _replace(config, "[decorations]\n")
        assert _told(output) == 0
    finally:
        follower.kill()
        follower.wait()


def test_file_moved_out_is_reported(tmp_path: Path) -> None:
    folder = tmp_path / "big-compositor"
    folder.mkdir()
    config = folder / "config.toml"
    config.write_text("[decorations]\n")
    follower = subprocess.Popen([str(_build(tmp_path)), str(config)], stdout=subprocess.PIPE)
    try:
        assert follower.stdout is not None
        output = follower.stdout.fileno()
        assert os.read(output, 64) == b"following\n"
        os.set_blocking(output, False)

        config.rename(tmp_path / "config.toml")
        assert _told(output) > 0
    finally:
        follower.kill()
        follower.wait()


def test_only_bounded_regular_files_read(tmp_path: Path) -> None:
    harness = _build(tmp_path)
    config = tmp_path / "config.toml"

    def read() -> str:
        return subprocess.run(
            [str(harness), str(config), "read"],
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        ).stdout

    assert read() == "(none)"
    config.write_text("[decorations]\n")
    assert read() == "[decorations]\n"
    config.write_bytes(b"#" * (1024 * 1024 + 1))
    assert read() == "(none)"
    config.unlink()
    os.mkfifo(config)
    assert read() == "(none)"


def _build(tmp_path: Path) -> Path:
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
    return program


def _replace(path: Path, text: str) -> None:
    """Write `path` in one rename, as BigStyle and big-compositor do."""
    staged = path.with_name(f".{path.name}.new")
    staged.write_text(text)
    staged.replace(path)


def _told(output: int) -> int:
    """Return how many changes the harness reported since the last call."""
    time.sleep(0.5)
    try:
        return os.read(output, 4096).count(b"changed\n")
    except BlockingIOError:
        return 0


def _inotify_watches(pid: int) -> int:
    return sum(fd.read_text().count("inotify wd:") for fd in Path(f"/proc/{pid}/fdinfo").iterdir())
