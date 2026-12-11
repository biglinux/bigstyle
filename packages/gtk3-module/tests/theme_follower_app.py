"""A GTK 3 window that reads its colors only when the theme is announced
changed, as Chrome does, while an apply replaces the stylesheet and the theme."""

import os

import cairo
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

stylesheet = os.path.join(os.environ["XDG_CONFIG_HOME"], "gtk-3.0", "bigstyle-live.css")
window = Gtk.Window(default_width=200, default_height=200)
settings = Gtk.Settings.get_default()
read = []


def write(color: str) -> None:
    with open(stylesheet + ".new", "w", encoding="utf-8") as stream:
        stream.write(f"window.background {{ background: {color}; }}\n")
    os.replace(stylesheet + ".new", stylesheet)


def color() -> str:
    # The middle of the window: a title bar the client draws covers its top.
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, 200, 200)
    window.draw(cairo.Context(surface))
    surface.flush()
    data = surface.get_data()
    offset = 100 * surface.get_stride() + 100 * 4
    return f"#{data[offset + 2]:02x}{data[offset + 1]:02x}{data[offset]:02x}"


def apply() -> bool:
    # BigStyle writes the stylesheet, then the theme's name.
    write("#00ff00")
    settings.set_property("gtk-theme-name", "Adwaita")
    return False


def finish() -> bool:
    print(f"read={read[-1] if read else 'nothing'}")
    Gtk.main_quit()
    return False


settings.connect("notify::gtk-theme-name", lambda *_: read.append(color()))
write("#ff0000")
window.show_all()
GLib.timeout_add(800, apply)
GLib.timeout_add(2300, finish)
Gtk.main()
