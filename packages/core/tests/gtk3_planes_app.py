"""A GTK 3 window laid out as a file manager, drawn once; prints each part's alpha.

The stylesheet named on the command line sits over adw-gtk3 at the user's
priority, as BigStyle's does.
"""

import json
import sys

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

provider = Gtk.CssProvider()
provider.load_from_path(sys.argv[1])
Gtk.StyleContext.add_provider_for_screen(
    Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_USER
)


def tree() -> Gtk.TreeView:
    rows = Gtk.ListStore(str)
    rows.append(["row"])
    view = Gtk.TreeView(model=rows, headers_visible=False)
    view.append_column(Gtk.TreeViewColumn("", Gtk.CellRendererText(), text=0))
    return view


window = Gtk.Window(default_width=480, default_height=320)
window.set_titlebar(Gtk.HeaderBar(title="Planes", show_close_button=True))
column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
toolbar = Gtk.Toolbar()
toolbar.insert(Gtk.ToolButton(label="Back"), 0)
column.pack_start(toolbar, False, False, 0)
paned = Gtk.Paned()
sidebar = Gtk.ScrolledWindow(width_request=150)
sidebar.get_style_context().add_class("sidebar")
sidebar.add(tree())
content = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
content.add(tree())
paned.pack1(sidebar, False, False)
paned.pack2(content, True, False)
column.pack_start(paned, True, True, 0)
column.pack_start(Gtk.Statusbar(), False, False, 0)
window.add(column)
window.show_all()


def measure() -> bool:
    width, height = window.get_allocated_width(), window.get_allocated_height()
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    window.draw(cairo.Context(surface))
    data, stride = surface.get_data(), surface.get_stride()

    def alpha(widget: Gtk.Widget) -> int:
        # Far from any text: the bottom right of each part.
        x, y = widget.translate_coordinates(
            window, widget.get_allocated_width() - 8, widget.get_allocated_height() - 4
        )
        return data[y * stride + x * 4 + 3]

    print(
        json.dumps(
            {
                name: alpha(part)
                for name, part in (("toolbar", toolbar), ("sidebar", sidebar), ("content", content))
            }
        )
    )
    Gtk.main_quit()
    return False


GLib.timeout_add(500, measure)
Gtk.main()
