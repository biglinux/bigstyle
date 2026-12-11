"""A GTK 3 window with a header bar, and a menu over it, shown for the blur.

It stays for the seconds given, 1.5 by default.
"""

import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

window = Gtk.Window(default_width=300, default_height=200)
window.set_titlebar(Gtk.HeaderBar(title="Blur", show_close_button=True))
window.add(Gtk.Label(label="body"))
window.show_all()


def open_menu() -> bool:
    menu = Gtk.Menu()
    menu.append(Gtk.MenuItem(label="Item"))
    menu.show_all()
    menu.popup_at_widget(window.get_child(), Gdk.Gravity.SOUTH, Gdk.Gravity.NORTH, None)
    print(f"menu-mapped={menu.get_toplevel().get_mapped()}")
    return False


GLib.timeout_add(600, open_menu)
seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 1.5
GLib.timeout_add(int(seconds * 1000), Gtk.main_quit)
Gtk.main()
