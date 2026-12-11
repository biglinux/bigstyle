"""The pieces every page is made of: groups that restore themselves, and choice tiles."""

from collections.abc import Callable, Sequence

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, GObject, Gtk, Pango

from bigstyle_gui.i18n import _


class SettingsGroup(Adw.PreferencesGroup):
    """A titled group whose Restore button shows only while its settings differ."""

    def __init__(
        self, title: str, description: str = "", *, restore: Callable[[], None] | None = None
    ) -> None:
        super().__init__(title=title, description=description)
        self.restore_button: Gtk.Button | None = None
        if restore is not None:
            content = Adw.ButtonContent(icon_name="edit-undo-symbolic", label=_("Restore"))
            self.restore_button = Gtk.Button(
                child=content,
                valign=Gtk.Align.CENTER,
                visible=False,
                css_classes=["flat", "restore"],
                tooltip_text=_("Put this group back as it comes"),
            )
            self.restore_button.update_property(
                [Gtk.AccessibleProperty.LABEL], [_("Restore {group}").format(group=title)]
            )
            # Rooted, the content names the button by its own label, "Restore"
            # alone, through a relation that outranks this label.
            self.restore_button.connect(
                "realize",
                lambda button: button.reset_relation(Gtk.AccessibleRelation.LABELLED_BY),
            )
            self.restore_button.connect("clicked", self._on_restore, restore)
            self.set_header_suffix(self.restore_button)

    def _on_restore(self, button: Gtk.Button, restore: Callable[[], None]) -> None:
        had_focus = button.has_focus()
        restore()
        # Restore hid its own button: focus goes on to the restored settings,
        # the checked tile among choices, once they show what was restored.
        if had_focus:
            self.child_focus(Gtk.DirectionType.TAB_FORWARD)

    def show_changed(self, changed: bool, *, held: bool = False) -> None:
        """Offer Restore while the settings differ, insensitive while something else holds them."""
        if self.restore_button is not None:
            self.restore_button.set_visible(changed)
            self.restore_button.set_sensitive(not held)


def default_tag() -> Gtk.Label:
    """The small label that marks the option a group comes with."""
    return Gtk.Label(label=_("Default"), css_classes=["default-tag"], valign=Gtk.Align.CENTER)


class ChoiceTiles(Adw.WrapBox):
    """Choices as tiles in a row that wraps when they do not fit, the picked one outlined.

    Each tile is a radio for screen readers and the keyboard; a tile may carry
    a picture of what it does above its name. `selected` is -1 while no tile
    is picked, so a click on any tile is a change.
    """

    selected = GObject.Property(type=int, default=0, minimum=-1)

    def __init__(
        self,
        title: str,
        labels: Sequence[str],
        *,
        notes: Sequence[str] = (),
        pictures: Sequence[Gtk.Widget] = (),
        default: int | None = None,
    ) -> None:
        super().__init__(
            child_spacing=10,
            line_spacing=10,
            wrap_policy=Adw.WrapPolicy.MINIMUM,
            justify=Adw.JustifyMode.FILL,
            justify_last_line=True,
            accessible_role=Gtk.AccessibleRole.RADIO_GROUP,
        )
        self.update_property([Gtk.AccessibleProperty.LABEL], [title])
        # One width for every tile, so a full line reads as a grid.
        widths = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        self.buttons: list[Gtk.CheckButton] = []
        for index, label in enumerate(labels):
            button = choice_tile(
                label,
                notes[index] if index < len(notes) else "",
                pictures[index] if index < len(pictures) else None,
                default=index == default,
            )
            if self.buttons:
                button.set_group(self.buttons[0])
            button.connect("toggled", self._on_toggled, index)
            widths.add_widget(button)
            self.append(button)
            self.buttons.append(button)
        self.connect("notify::selected", lambda *_args: self._show_selected())
        self._show_selected()

    def _on_toggled(self, button: Gtk.CheckButton, index: int) -> None:
        if button.get_active() and self.selected != index:
            self.selected = index

    def _show_selected(self) -> None:
        if self.selected < 0:
            for button in self.buttons:
                button.set_active(False)
        elif self.selected < len(self.buttons):
            self.buttons[self.selected].set_active(True)

    def get_selected(self) -> int:
        return int(self.selected)

    def set_selected(self, index: int) -> None:
        # Setting the shown value again notifies no one, as Adw.ComboRow.
        if self.selected != index:
            self.selected = index


def choice_tile(
    name: str, note: str = "", picture: Gtk.Widget | None = None, *, default: bool = False
) -> Gtk.CheckButton:
    """A radio drawn as a tile: an optional picture, the name and a short note."""
    box = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.CENTER, hexpand=True
    )
    if picture is not None:
        box.append(picture)
    # The tag goes under the name in a narrow tile, rather than splitting it.
    line = Adw.WrapBox(
        child_spacing=6,
        line_spacing=4,
        align=0.5,
        wrap_policy=Adw.WrapPolicy.NATURAL,
        halign=Gtk.Align.CENTER,
    )
    line.append(
        Gtk.Label(
            label=name,
            justify=Gtk.Justification.CENTER,
            wrap=True,
            wrap_mode=Pango.WrapMode.WORD_CHAR,
            css_classes=["option-name"],
        )
    )
    if default:
        line.append(default_tag())
    box.append(line)
    if note:
        box.append(
            Gtk.Label(
                label=note,
                justify=Gtk.Justification.CENTER,
                wrap=True,
                css_classes=["option-detail"],
            )
        )
    # The chosen tile is badged as the chosen theme is, not only tinted.
    badged = Gtk.Overlay(child=box)
    badged.add_overlay(
        Gtk.Image(
            icon_name="object-select-symbolic",
            halign=Gtk.Align.END,
            valign=Gtk.Align.START,
            css_classes=["option-check"],
        )
    )
    tile = Gtk.CheckButton(child=badged, css_classes=["option"])
    # Named by its name alone: GTK would run every label together.
    tile.update_property([Gtk.AccessibleProperty.LABEL], [name])
    if note:
        tile.update_property([Gtk.AccessibleProperty.DESCRIPTION], [note])
    return tile


class Segments(Gtk.Box):
    """A short row of linked choices, for a value with a handful of steps."""

    selected = GObject.Property(type=int, default=0, minimum=0)

    def __init__(self, title: str, labels: Sequence[str]) -> None:
        super().__init__(
            spacing=4,
            valign=Gtk.Align.CENTER,
            css_classes=["segments"],
            accessible_role=Gtk.AccessibleRole.RADIO_GROUP,
        )
        self.update_property([Gtk.AccessibleProperty.LABEL], [title])
        self.buttons: list[Gtk.ToggleButton] = []
        for index, label in enumerate(labels):
            button = Gtk.ToggleButton(label=label)
            if self.buttons:
                button.set_group(self.buttons[0])
            button.connect("toggled", self._on_toggled, index)
            self.append(button)
            self.buttons.append(button)
        self.connect(
            "notify::selected", lambda *_args: self.buttons[self.selected].set_active(True)
        )
        self.buttons[0].set_active(True)

    def _on_toggled(self, button: Gtk.ToggleButton, index: int) -> None:
        if button.get_active() and self.selected != index:
            self.selected = index

    def get_selected(self) -> int:
        return int(self.selected)

    def set_selected(self, index: int) -> None:
        if self.selected != index:
            self.selected = index


def boxed(*rows: Gtk.Widget) -> Gtk.ListBox:
    box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
    for row in rows:
        box.append(row)
    return box
