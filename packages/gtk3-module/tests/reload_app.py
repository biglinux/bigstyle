"""A GTK 3 window that samples its own background while its stylesheet changes."""

import os

import cairo
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

stylesheet = os.path.join(os.environ["XDG_CONFIG_HOME"], "gtk-3.0", "bigstyle-live.css")
window = Gtk.Window(default_width=200, default_height=200)


def write(color: str) -> None:
    with open(stylesheet + ".new", "w", encoding="utf-8") as stream:
        stream.write(f"window.background {{ background: {color}; }}\n")
    os.replace(stylesheet + ".new", stylesheet)


def sample(label: str) -> None:
    # The middle of the window: a title bar the client draws covers its top.
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, 200, 200)
    window.draw(cairo.Context(surface))
    surface.flush()
    data = surface.get_data()
    offset = 100 * surface.get_stride() + 100 * 4
    print(f"{label}=#{data[offset + 2]:02x}{data[offset + 1]:02x}{data[offset]:02x}")


def replace() -> bool:
    sample("initial")
    write("#00ff00")
    return False


def remove() -> bool:
    sample("replaced")
    os.unlink(stylesheet)
    return False


def finish() -> bool:
    sample("removed")
    Gtk.main_quit()
    return False


write("#ff0000")
window.show_all()
GLib.timeout_add(800, replace)
GLib.timeout_add(1800, remove)
GLib.timeout_add(2800, finish)
Gtk.main()
