"""Two GTK 3 windows with header bars, the second in use and the first behind
it, each reporting whether it is in use, how far its shadow reaches past its
title bar and how opaque the shadow is a few pixels from its side, as
big-compositor's settings change.

Each argument is written as the compositor's `config.toml` after the report
before it.
"""

import os
import sys
from pathlib import Path

import cairo
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

config = Path(os.environ["XDG_CONFIG_HOME"]) / "big-compositor" / "config.toml"
steps = sys.argv[1:]
# How far from the window's side the shadow's alpha is read.
OUTSIDE = 3


def window(title: str) -> Gtk.Window:
    made = Gtk.Window(default_width=300, default_height=200)
    made.set_titlebar(Gtk.HeaderBar(title=title, show_close_button=True))
    made.add(Gtk.Label(label=title))
    return made


def shadow_alpha(toplevel: Gtk.Window, width: int) -> int:
    """Return the alpha of the toplevel's drawing OUTSIDE pixels left of its side."""
    surface = cairo.ImageSurface(
        cairo.FORMAT_ARGB32, toplevel.get_allocated_width(), toplevel.get_allocated_height()
    )
    toplevel.draw(cairo.Context(surface))
    surface.flush()
    row = toplevel.get_allocated_height() // 2
    return surface.get_data()[row * surface.get_stride() + (width - OUTSIDE) * 4 + 3]


def report(windows: list[Gtk.Window]) -> bool:
    for shown in windows:
        width = shown.get_titlebar().get_allocation().x
        print(
            f"active={int(shown.is_active())} shadow={width} alpha={shadow_alpha(shown, width)}",
            end=" | " if shown is not windows[-1] else "\n",
            flush=True,
        )
    if not steps:
        Gtk.main_quit()
        return False
    # The compositor's settings replace the file in one rename.
    config.with_suffix(".new").write_text(steps.pop(0))
    config.with_suffix(".new").replace(config)
    GLib.timeout_add(700, report, windows)
    return False


behind, in_use = window("behind"), window("in use")
behind.show_all()
GLib.timeout_add(500, lambda: in_use.show_all() and False)
GLib.timeout_add(1500, report, [behind, in_use])
Gtk.main()
