"""A GTK 3 window and its menu, each hidden and shown again.

GTK 3 gives a window shown again a new surface. Each step is announced on
stderr before it happens, so the module's notes that follow belong to it.
"""

import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

window = Gtk.Window(default_width=300, default_height=200)
window.set_titlebar(Gtk.HeaderBar(title="Reshow", show_close_button=True))
window.add(Gtk.Label(label="body"))
menu = Gtk.Menu()
menu.append(Gtk.MenuItem(label="Item"))
menu.show_all()


def step(name: str) -> None:
    # The test reads these markers to place the module's output.
    print(f"step={name}", file=sys.stderr, flush=True)


def close_menu() -> bool:
    menu.popdown()
    return False


def open_menu(name: str) -> bool:
    step(name)
    menu.popup_at_widget(window.get_child(), Gdk.Gravity.SOUTH, Gdk.Gravity.NORTH, None)
    return False


def show_again(name: str, width: int, height: int) -> bool:
    menu.popdown()
    window.hide()
    step(name)
    window.resize(width, height)
    window.show()
    return False


def finish() -> bool:
    step("end")
    Gtk.main_quit()
    return False


step("shown")
window.show_all()
GLib.timeout_add(600, open_menu, "menu")
GLib.timeout_add(900, close_menu)
GLib.timeout_add(1100, open_menu, "menu-again")
GLib.timeout_add(1400, show_again, "resized", 400, 260)
GLib.timeout_add(2200, show_again, "same-size", 400, 260)
GLib.timeout_add(3000, finish)
Gtk.main()
