"""A GTK 3 window with a header bar and a menu over it, reporting how opaque
the top-left corner of each is, and how far the window's shadow reaches past
its title bar, as big-compositor's settings change.

Each argument is written as the compositor's `config.toml` after the report
before it.
"""

import os
import sys
from pathlib import Path

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

config = Path(os.environ["XDG_CONFIG_HOME"]) / "big-compositor" / "config.toml"
window = Gtk.Window(default_width=300, default_height=200)
window.set_titlebar(Gtk.HeaderBar(title="Corners", show_close_button=True))
window.add(Gtk.Label(label="body"))
menu = Gtk.Menu()
menu.append(Gtk.MenuItem(label="Item"))
steps = sys.argv[1:]


def corner(toplevel: Gtk.Window, child: Gtk.Widget) -> int:
    """Return the alpha of the toplevel's own drawing at the child's top-left pixel."""
    width, height = toplevel.get_allocated_width(), toplevel.get_allocated_height()
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    toplevel.draw(cairo.Context(surface))
    surface.flush()
    area = child.get_allocation()
    return surface.get_data()[area.y * surface.get_stride() + area.x * 4 + 3]


def report() -> bool:
    bar = window.get_titlebar()
    print(
        f"window={corner(window, bar)} menu={corner(menu.get_toplevel(), menu)}"
        f" shadow={bar.get_allocation().x}",
        flush=True,
    )
    if not steps:
        Gtk.main_quit()
        return False
    # The compositor's settings replace the file in one rename.
    config.with_suffix(".new").write_text(steps.pop(0))
    config.with_suffix(".new").replace(config)
    GLib.timeout_add(700, report)
    return False


def open_menu() -> bool:
    menu.show_all()
    menu.popup_at_widget(window.get_child(), Gdk.Gravity.SOUTH, Gdk.Gravity.NORTH, None)
    GLib.timeout_add(500, report)
    return False


window.show_all()
GLib.timeout_add(600, open_menu)
Gtk.main()
