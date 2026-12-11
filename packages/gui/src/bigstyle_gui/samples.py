"""Small pictures of what a choice does, drawn with the same tokens the desktop gets."""

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("PangoCairo", "1.0")
from bigstyle.depth import DepthPreferences
from bigstyle.model import AppearanceProfile, SurfaceOpacity
from gi.repository import Gtk, Pango, PangoCairo

from bigstyle_gui.preview import PREVIEW_STYLE_PRIORITY, profile_css


class ControlSample(Gtk.Box):
    """A button on a plane, or a card holding one, painted as `profile` and `depth` would.

    Boxes, not a button: the desktop's own sheet outranks anything the program
    loads, so a real button here would wear the current style instead of the
    one it shows.
    """

    def __init__(self, label: str, *, card: bool = False) -> None:
        super().__init__(halign=Gtk.Align.FILL, css_classes=["sample-plate"])
        self._scope = f"bigstyle-sample-{id(self)}"
        self.add_css_class(self._scope)
        self.update_state([Gtk.AccessibleState.HIDDEN], [True])
        self.set_size_request(-1, 64)
        button = Gtk.Box(
            halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, css_classes=["preview-button"]
        )
        button.append(Gtk.Label(label=label))
        if card:
            holder = Gtk.Box(
                halign=Gtk.Align.CENTER,
                valign=Gtk.Align.CENTER,
                css_classes=["preview-card", "sample-card"],
            )
            holder.append(button)
            self.append(holder)
        else:
            self.append(button)
        button.set_hexpand(True)
        # In place before the first measure: a sheet added on realize would
        # pad the sample after it was measured without the padding.
        self._provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            self.get_display(), self._provider, PREVIEW_STYLE_PRIORITY
        )
        self._sheet = ""

    def paint(self, profile: AppearanceProfile, depth: DepthPreferences) -> None:
        scope = f".{self._scope}"
        # Transparency reaches only bars and sidebars, which a sample has none
        # of, so dragging its sliders leaves the sheet, and the display, alone.
        sheet = profile_css(
            profile.with_changes(surface_opacity=SurfaceOpacity()), scope, depth
        ) + (
            f"""
            {scope} {{ padding: 12px; }}
            {scope} .sample-card {{ padding: 10px 28px; }}
            {scope} .preview-button {{ padding: 6px 18px; }}
            """
        )
        # Each load restyles the whole display.
        if sheet != self._sheet:
            self._sheet = sheet
            self._provider.load_from_string(sheet)


class SharpnessSample(Gtk.DrawingArea):
    """ "Ag" drawn small with one way of rendering glyphs, then shown three times larger."""

    SCALE = 3
    SIZE = (40, 24)

    def __init__(self, antialias: bool, hint_style: cairo.HintStyle) -> None:
        super().__init__(
            content_width=self.SIZE[0] * self.SCALE, content_height=self.SIZE[1] * self.SCALE
        )
        self.update_state([Gtk.AccessibleState.HIDDEN], [True])
        self._antialias = antialias
        self._hint_style = hint_style
        self._family = "Sans"
        self.set_draw_func(self._draw)

    def show_family(self, family: str) -> None:
        if family != self._family:
            self._family = family
            self.queue_draw()

    def _draw(self, _area: Gtk.DrawingArea, cr: cairo.Context, width: int, height: int) -> None:
        small = cairo.ImageSurface(cairo.FORMAT_ARGB32, *self.SIZE)
        context = cairo.Context(small)
        options = cairo.FontOptions()
        options.set_antialias(cairo.ANTIALIAS_GRAY if self._antialias else cairo.ANTIALIAS_NONE)
        options.set_hint_style(self._hint_style)
        layout = PangoCairo.create_layout(context)
        PangoCairo.context_set_font_options(layout.get_context(), options)
        layout.context_changed()
        description = Pango.FontDescription.from_string(self._family)
        description.set_weight(Pango.Weight.SEMIBOLD)
        description.set_absolute_size(15 * Pango.SCALE)
        layout.set_font_description(description)
        layout.set_text("Ag", -1)
        _ink, logical = layout.get_pixel_extents()
        color = self.get_color()
        context.set_source_rgba(color.red, color.green, color.blue, color.alpha)
        context.move_to((self.SIZE[0] - logical.width) / 2, (self.SIZE[1] - logical.height) / 2)
        PangoCairo.show_layout(context, layout)
        # Nearest neighbor keeps each pixel a square, which is what is being shown.
        left = (width - self.SIZE[0] * self.SCALE) / 2
        top = (height - self.SIZE[1] * self.SCALE) / 2
        cr.translate(left, top)
        cr.scale(self.SCALE, self.SCALE)
        cr.set_source_surface(small, 0, 0)
        cr.get_source().set_filter(cairo.FILTER_NEAREST)
        cr.paint()
