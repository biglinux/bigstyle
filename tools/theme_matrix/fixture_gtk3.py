"""A GTK 3 window with every role the matrix compares; renders itself to PNG."""

import json
import sys

import cairo
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

output = sys.argv[1]
window = Gtk.Window(default_width=640, default_height=420)
header = Gtk.HeaderBar(title="GTK 3", show_close_button=True)
window.set_titlebar(header)
paned = Gtk.Box()
sidebar = Gtk.ListBox(width_request=180)
sidebar.get_style_context().add_class("sidebar")
for name in ("Selected", "Places", "Recent"):
    sidebar.add(Gtk.Label(label=name, xalign=0, margin=6))
sidebar.select_row(sidebar.get_row_at_index(0))
content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=12, hexpand=True)
text = Gtk.TextView(vexpand=True)
text.get_buffer().set_text("Body text in a view")
view = Gtk.ScrolledWindow(height_request=90)
view.add(text)
frame = Gtk.Frame()
frame.add(view)
card = Gtk.Box(height_request=60)
card.get_style_context().add_class("card")
card_label = Gtk.Label(label="Card text", xalign=0, margin=12)
card.pack_start(card_label, True, True, 0)
buttons = Gtk.Box(spacing=8)
button = Gtk.Button(label="Button")
suggested = Gtk.Button(label="Suggested")
suggested.get_style_context().add_class("suggested-action")
destructive = Gtk.Button(label="Delete")
destructive.get_style_context().add_class("destructive-action")
for item in (button, suggested, destructive):
    buttons.pack_start(item, False, False, 0)
entry = Gtk.Entry(text="Entry text")
link = Gtk.LinkButton(uri="https://example.org", label="A link", halign=Gtk.Align.START)
dim = Gtk.Label(label="Dim secondary text", xalign=0)
dim.get_style_context().add_class("dim-label")
for item in (frame, card, buttons, entry, link, dim):
    content.pack_start(item, False, False, 0)
paned.pack_start(sidebar, False, False, 0)
paned.pack_start(content, True, True, 0)
window.add(paned)
window.show_all()
button.grab_focus()
window.set_focus_visible(True)
roles = {
    "window": paned,
    "headerbar": header,
    "sidebar": sidebar,
    "view": text,
    "card": card,
    "button": button,
    "suggested": suggested,
    "destructive": destructive,
    "entry": entry,
    "link": link,
    "dim": dim,
    "selection": sidebar.get_row_at_index(0),
}


def capture() -> bool:
    allocation = window.get_allocation()
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, allocation.width, allocation.height)
    window.draw(cairo.Context(surface))
    surface.write_to_png(output)
    boxes = {}
    for name, widget in roles.items():
        x, y = widget.translate_coordinates(window, 0, 0) or (0, 0)
        size = widget.get_allocation()
        boxes[name] = [x, y, size.width, size.height]
    with open(output + ".json", "w", encoding="utf-8") as stream:
        json.dump(boxes, stream)
    Gtk.main_quit()
    return False


GLib.timeout_add(1200, capture)
Gtk.main()
