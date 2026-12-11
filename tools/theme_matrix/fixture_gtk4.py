"""A libadwaita window with every role the matrix compares; renders itself to PNG."""

import json
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Graphene, Gtk  # noqa: E402

output = sys.argv[1]
roles: dict[str, Gtk.Widget] = {}


def content_roles() -> tuple[Gtk.Box, dict[str, Gtk.Widget]]:
    """Return the content page's box and its widgets by the role each shows."""
    content = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL,
        spacing=12,
        margin_top=12,
        margin_bottom=12,
        margin_start=12,
        margin_end=12,
    )
    text = Gtk.TextView(vexpand=True)
    text.get_buffer().set_text("Body text in a view")
    view = Gtk.ScrolledWindow(child=text, height_request=90, css_classes=["card"])
    card = Gtk.Box(css_classes=["card"], height_request=60)
    card_label = Gtk.Label(label="Card text", margin_start=12)
    card.append(card_label)
    buttons = Gtk.Box(spacing=8)
    button = Gtk.Button(label="Button")
    suggested = Gtk.Button(label="Suggested", css_classes=["suggested-action"])
    destructive = Gtk.Button(label="Delete", css_classes=["destructive-action"])
    for item in (button, suggested, destructive):
        buttons.append(item)
    entry = Gtk.Entry(text="Entry text")
    link = Gtk.LinkButton(uri="https://example.org", label="A link")
    dim = Gtk.Label(label="Dim secondary text", css_classes=["dim-label"], xalign=0)
    for item in (view, card, buttons, entry, link, dim):
        content.append(item)
    return content, {
        "view": text,
        "card": card,
        "button": button,
        "suggested": suggested,
        "destructive": destructive,
        "entry": entry,
        "link": link,
        "dim": dim,
    }


def build(application: Adw.Application) -> None:
    window = Adw.ApplicationWindow(application=application, default_width=640, default_height=420)
    sidebar = Gtk.ListBox(css_classes=["navigation-sidebar"])
    for name in ("Selected", "Places", "Recent"):
        sidebar.append(Gtk.Label(label=name, xalign=0))
    sidebar.select_row(sidebar.get_row_at_index(0))
    sidebar_page = Adw.ToolbarView(content=sidebar)
    sidebar_page.add_top_bar(Adw.HeaderBar(show_title=False))

    content, content_widgets = content_roles()
    content_page = Adw.ToolbarView(content=content)
    header = Adw.HeaderBar()
    content_page.add_top_bar(header)

    split = Adw.NavigationSplitView(
        sidebar=Adw.NavigationPage(child=sidebar_page, title="Sidebar"),
        content=Adw.NavigationPage(child=content_page, title="GTK 4"),
    )
    window.set_content(split)
    window.present()
    roles.update(
        window=window,
        headerbar=header,
        sidebar=sidebar,
        **content_widgets,
        selection=sidebar.get_row_at_index(0),
    )
    window.set_focus_visible(True)
    content_widgets["button"].grab_focus()
    GLib.timeout_add(1200, capture, window)


def capture(window: Gtk.Window) -> bool:
    width, height = window.get_width(), window.get_height()
    paintable = Gtk.WidgetPaintable.new(window)
    snapshot = Gtk.Snapshot()
    paintable.snapshot(snapshot, width, height)
    texture = (
        window.get_native()
        .get_renderer()
        .render_texture(snapshot.to_node(), Graphene.Rect().init(0, 0, width, height))
    )
    texture.save_to_png(output)
    boxes = {}
    for name, widget in roles.items():
        ok, bounds = widget.compute_bounds(window)
        if ok:
            boxes[name] = [
                round(bounds.get_x()),
                round(bounds.get_y()),
                round(bounds.get_width()),
                round(bounds.get_height()),
            ]
    with open(output + ".json", "w", encoding="utf-8") as stream:
        json.dump(boxes, stream)
    window.get_application().quit()
    return False


app = Adw.Application(application_id="org.bigstyle.Matrix4")
app.connect("activate", build)
app.run([])
