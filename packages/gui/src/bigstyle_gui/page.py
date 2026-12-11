"""What every page is built from: the page's frame, its swatches, sliders and rows."""

from collections.abc import Callable

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from bigstyle.appearance import Appearance
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from bigstyle_gui.i18n import _

Update = Callable[[Callable[[Appearance], Appearance]], None]

PAGE_WIDTH = 1080


def scrolled(child: Gtk.Widget, width: int) -> Gtk.ScrolledWindow:
    """Every page is a column centered in the window; a settings page keeps a reading width."""
    clamp = Adw.Clamp(maximum_size=width, tightening_threshold=width, child=child)
    clamp.set_margin_start(24)
    clamp.set_margin_end(24)
    return Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=clamp, vexpand=True)


def page_box() -> Gtk.Box:
    return Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL, spacing=28, margin_top=18, margin_bottom=40
    )


def _hex(rgba: Gdk.RGBA) -> str:
    return "#{:02x}{:02x}{:02x}".format(
        *(round(channel * 255) for channel in (rgba.red, rgba.green, rgba.blue))
    )


# Every swatch color has a class in one sheet for the display, loaded again
# only when a color is new.
_SWATCH_SHEET = Gtk.CssProvider()
_SWATCH_COLORS: set[str] = set()


def paint_swatch(button: Gtk.ToggleButton, color: str) -> None:
    color = color.lower()
    if color not in _SWATCH_COLORS:
        if not _SWATCH_COLORS:
            display = Gdk.Display.get_default()
            if display is not None:
                Gtk.StyleContext.add_provider_for_display(
                    display, _SWATCH_SHEET, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
                )
        _SWATCH_COLORS.add(color)
        _SWATCH_SHEET.load_from_string(
            "".join(
                f".swatch-{shade[1:]} {{ background-color: {shade}; }}\n"
                for shade in _SWATCH_COLORS
            )
        )
    overlay = button.get_child()
    paint = overlay.get_child() if isinstance(overlay, Gtk.Overlay) else None
    if paint is None:
        return
    for name in paint.get_css_classes():
        if name.startswith("swatch-") and name != "swatch-paint":
            paint.remove_css_class(name)
    paint.add_css_class(f"swatch-{color[1:]}")


def swatch(color: str | None, label: str) -> Gtk.ToggleButton:
    button = Gtk.ToggleButton(
        css_classes=["swatch", "circular"],
        tooltip_text=label,
        halign=Gtk.Align.CENTER,
        valign=Gtk.Align.CENTER,
    )
    button.update_property([Gtk.AccessibleProperty.LABEL], [label])
    paint = Gtk.Box(css_classes=["swatch-paint"], can_target=False)
    check = Gtk.Image(icon_name="object-select-symbolic", css_classes=["swatch-check"])
    overlay = Gtk.Overlay(child=paint)
    overlay.add_overlay(check)
    button.set_child(overlay)
    if color is not None:
        paint_swatch(button, color)
    return button


def custom_swatch() -> Gtk.ToggleButton:
    """A swatch that opens the color chooser: a wheel with a plus until it holds a color."""
    button = swatch(None, _("Another color"))
    button.add_css_class("custom")
    overlay = button.get_child()
    assert isinstance(overlay, Gtk.Overlay)  # swatch builds it
    overlay.add_overlay(
        Gtk.Image(
            icon_name="list-add-symbolic",
            halign=Gtk.Align.CENTER,
            valign=Gtk.Align.CENTER,
            css_classes=["swatch-add"],
        )
    )
    return button


def name_custom(button: Gtk.ToggleButton, color: str | None) -> None:
    """Name the custom swatch by the color it holds, or by what it offers."""
    label = (
        _("Custom color, {color}").format(color=color) if color is not None else _("Another color")
    )
    button.set_tooltip_text(label)
    button.update_property([Gtk.AccessibleProperty.LABEL], [label])


def slider(lowest: int, highest: int) -> Gtk.Scale:
    """A slider over whole steps that takes the wheel only while it has the focus.

    A GtkScale takes every wheel turn over it, so scrolling the page would move
    each slider that passes under the pointer; without the focus, after a click
    or Tab, the turn scrolls the page.
    """
    scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lowest, highest, 1)
    controllers = scale.observe_controllers()
    wheels = [
        (wheel, wheel.get_propagation_phase())
        for wheel in (controllers.get_item(at) for at in range(controllers.get_n_items()))
        if isinstance(wheel, Gtk.EventControllerScroll)
    ]

    def follow(scale: Gtk.Scale, *_args: object) -> None:
        for wheel, phase in wheels:
            wheel.set_propagation_phase(phase if scale.has_focus() else Gtk.PropagationPhase.NONE)

    scale.connect("notify::has-focus", follow)
    follow(scale)
    return scale


def control_row(title: str, subtitle: str = "") -> Adw.ActionRow:
    """A row of controls: they are the Tab stops, and the row is not one more."""
    return Adw.ActionRow(title=title, subtitle=subtitle, focusable=False)


def scale_row(
    title: str, values: tuple[int, int], name: Callable[[int], str]
) -> tuple[Adw.ActionRow, Gtk.Scale]:
    """A row with a slider over `values` in whole steps, and the value it holds named beside it."""
    row = control_row(title)
    scale = slider(*values)
    # One width for every slider, so a page of them lines up whatever the titles.
    scale.set_size_request(240, -1)
    scale.set_valign(Gtk.Align.CENTER)
    scale.update_property([Gtk.AccessibleProperty.LABEL], [title])
    shown = Gtk.Label(
        label=name(values[0]), css_classes=["secondary-text", "numeric"], width_chars=8, xalign=1
    )
    scale.connect("value-changed", lambda scale: shown.set_label(name(round(scale.get_value()))))
    row.add_suffix(scale)
    row.add_suffix(shown)
    return row, scale


def pixels(value: int) -> str:
    return f"{value} px"


def percent(value: int) -> str:
    return f"{value}%"


class Page:
    """Shows a draft without echoing it back as an edit."""

    def __init__(self, update: Update) -> None:
        self._update = update
        self._loading = False

    def _edit(self, change: Callable[[Appearance], Appearance]) -> None:
        if not self._loading:
            self._update(change)

    def _ask_color(
        self,
        swatch: Gtk.ToggleButton,
        title: str,
        current: str | None,
        chosen: Callable[[str], None],
    ) -> None:
        """Open the color chooser from a custom swatch, starting at `current`.

        The click has already toggled the swatch on, so a cancelled choice
        shows the draft again, which puts the swatches back.
        """
        if self._loading:
            return
        initial = None
        if current is not None:
            initial = Gdk.RGBA()
            initial.parse(current)

        def finish(dialog: Gtk.ColorDialog, result: Gio.AsyncResult) -> None:
            try:
                rgba = dialog.choose_rgba_finish(result)
            except GLib.Error:
                self._update(lambda draft: draft)
                return
            chosen(_hex(rgba))

        root = swatch.get_root()
        Gtk.ColorDialog(title=title, with_alpha=False).choose_rgba(
            root if isinstance(root, Gtk.Window) else None, initial, None, finish
        )
