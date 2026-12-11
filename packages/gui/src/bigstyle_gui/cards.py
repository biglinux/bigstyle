"""The choices drawn as what they look like: themes and icon sets."""

from collections.abc import Callable, Iterable

import gi

gi.require_version("Gtk", "4.0")
from bigstyle.appearance import ProfileEntry
from bigstyle.depth import DepthPreferences
from bigstyle.icons import IconSet
from bigstyle.model import AppearanceProfile, ThemeVariant
from gi.repository import Gdk, Gtk, Pango

from bigstyle_gui.groups import default_tag
from bigstyle_gui.i18n import _
from bigstyle_gui.preview import PREVIEW_STYLE_PRIORITY, ThemePreview

# Icons every set ships and a person looks at all day, two rows of six.
PREVIEW_ICON_NAMES = (
    "folder",
    "user-home",
    "folder-documents",
    "folder-download",
    "folder-music",
    "folder-pictures",
    "user-trash",
    "text-x-generic",
    "utilities-terminal",
    "system-file-manager",
    "accessories-text-editor",
    "preferences-system",
)
PREVIEW_ICON_SIZE = 32


class ThemeCard(Gtk.Button):
    """A theme drawn as a small window in its own colors."""

    def __init__(
        self,
        entry: ProfileEntry,
        depth: DepthPreferences,
        on_clicked: Callable[[ProfileEntry], None],
        *,
        default: bool = False,
    ) -> None:
        super().__init__(css_classes=["flat", "theme-card"])
        self.entry = entry
        content = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=6,
            margin_top=6,
            margin_bottom=6,
            margin_start=6,
            margin_end=6,
        )
        self._preview = ThemePreview(entry.profile, depth, shared_style=True)
        self._preview.add_css_class("theme-thumb")
        self._sheets: dict[object, str] = {}
        picture = Gtk.Overlay(child=self._preview)
        self._check = Gtk.Image(
            icon_name="object-select-symbolic",
            halign=Gtk.Align.END,
            valign=Gtk.Align.START,
            margin_top=6,
            margin_end=6,
            css_classes=["theme-check"],
        )
        picture.add_overlay(self._check)
        content.append(picture)
        footer = Gtk.Box(spacing=6)
        self._name = Gtk.Label(
            label=entry.profile.name,
            xalign=0,
            wrap=True,
            wrap_mode=Pango.WrapMode.WORD_CHAR,
            css_classes=["theme-name"],
        )
        footer.append(self._name)
        if default:
            footer.append(default_tag())
        content.append(footer)
        self.set_child(content)
        is_light = entry.profile.variant is ThemeVariant.LIGHT
        self.update_property(
            [Gtk.AccessibleProperty.DESCRIPTION],
            [_("Light theme") if is_light else _("Dark theme")],
        )
        self.connect("clicked", lambda _button: on_clicked(self.entry))
        self.show_state(selected=False)

    def stylesheet(self, profile: AppearanceProfile, depth: DepthPreferences) -> str:
        """Return the thumbnail's sheet for `profile`, the theme as the person's
        accent and intensity change it; `GallerySheet` loads every card's at once."""
        key = (tuple(profile.colors.items()), depth)
        if key not in self._sheets:
            self._sheets = {key: self._preview.stylesheet(profile, depth)}
        return self._sheets[key]

    def show_state(self, *, selected: bool) -> None:
        """Mark the theme chosen."""
        name = self.entry.profile.name
        self._check.set_visible(selected)
        if selected:
            self.add_css_class("selected")
            label = _("{name}, selected").format(name=name)
        else:
            self.remove_css_class("selected")
            label = name
        self.update_property([Gtk.AccessibleProperty.LABEL], [label])


class ThemeGallery(Gtk.FlowBox):
    """Theme cards in a grid of equal cells; the cards are the controls.

    A cell is only a place: it takes no focus, no hover tint and no name, which
    GTK would otherwise assemble from every card it holds.
    """

    def __init__(
        self,
        *,
        min_children_per_line: int,
        max_children_per_line: int,
        column_spacing: int,
        row_spacing: int,
    ) -> None:
        super().__init__(
            selection_mode=Gtk.SelectionMode.NONE,
            homogeneous=True,
            min_children_per_line=min_children_per_line,
            max_children_per_line=max_children_per_line,
            column_spacing=column_spacing,
            row_spacing=row_spacing,
            css_classes=["theme-gallery"],
            accessible_role=Gtk.AccessibleRole.GROUP,
        )

    def add(self, widget: Gtk.Widget) -> None:
        self.append(
            Gtk.FlowBoxChild(
                child=widget, focusable=False, accessible_role=Gtk.AccessibleRole.GENERIC
            )
        )


class GallerySheet:
    """The one display stylesheet that paints every card's thumbnail, since a
    card's preview has no provider of its own."""

    def __init__(self, display: Gdk.Display) -> None:
        self._provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(display, self._provider, PREVIEW_STYLE_PRIORITY)

    def paint(
        self,
        cards: Iterable[ThemeCard],
        depth: DepthPreferences,
        look: Callable[[AppearanceProfile], AppearanceProfile] | None = None,
    ) -> None:
        """Paint each card in its theme, as `look` changes it when given."""
        self._provider.load_from_string(
            "".join(
                card.stylesheet(
                    card.entry.profile if look is None else look(card.entry.profile), depth
                )
                for card in cards
            )
        )


class IconSetTile(Gtk.CheckButton):
    """One installed icon set, drawn in its own icons."""

    def __init__(self, entry: IconSet, *, default: bool = False) -> None:
        super().__init__(css_classes=["option", "icon-set"])
        self.entry = entry
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, hexpand=True)
        strip = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True)
        self._images = tuple(
            Gtk.Image(pixel_size=PREVIEW_ICON_SIZE, accessible_role=Gtk.AccessibleRole.PRESENTATION)
            for _name in PREVIEW_ICON_NAMES
        )
        for index, image in enumerate(self._images):
            strip.attach(image, index % 6, index // 6, 1, 1)
        content.append(strip)
        name = Gtk.Box(spacing=6)
        name.append(
            Gtk.Label(
                label=entry.label,
                xalign=0,
                ellipsize=Pango.EllipsizeMode.END,
                css_classes=["option-name"],
            )
        )
        if default:
            name.append(default_tag())
        # Ticked beside its name: a badge in the corner would sit on an icon.
        name.append(Gtk.Box(hexpand=True))
        name.append(Gtk.Image(icon_name="object-select-symbolic", css_classes=["option-check"]))
        content.append(name)
        self.set_child(content)
        self.update_property([Gtk.AccessibleProperty.LABEL], [entry.label])

    def draw(self, theme: Gtk.IconTheme, scale: int) -> None:
        """Draw the strip from one set without changing the window's own icons."""
        for image, name in zip(self._images, PREVIEW_ICON_NAMES, strict=True):
            image.set_from_paintable(
                theme.lookup_icon(
                    name,
                    None,
                    PREVIEW_ICON_SIZE,
                    scale,
                    Gtk.TextDirection.NONE,
                    Gtk.IconLookupFlags.FORCE_REGULAR,
                )
            )
            # A paintable carries its own size; the image forgets its own.
            image.set_pixel_size(PREVIEW_ICON_SIZE)
