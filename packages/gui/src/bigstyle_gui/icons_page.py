"""The Icons page: the installed icon sets, each drawn in its own icons."""

from dataclasses import replace

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from bigstyle.appearance import Appearance
from bigstyle.icons import IconSet, icon_roots, resolve_icon_set
from bigstyle.model import AppearanceProfile
from gi.repository import Adw, GLib, Gtk

from bigstyle_gui.cards import IconSetTile
from bigstyle_gui.groups import SettingsGroup
from bigstyle_gui.i18n import _
from bigstyle_gui.page import PAGE_WIDTH, Page, Update, page_box, scrolled

# BigLinux's own icon set; BigStyle marks it, it does not install it.
DEFAULT_ICON_SET = "bigicons-papient"


class IconsPage(Page):
    """The installed icon sets, each drawn in its own icons.

    The sets are drawn once the page is first shown: reading every set's index
    costs a few hundred milliseconds and tens of megabytes, which a person who
    never opens the page should not pay.
    """

    def __init__(self, update: Update, icon_sets: tuple[IconSet, ...]) -> None:
        super().__init__(update)
        self._tiles: list[IconSetTile] = []
        self._drawn: dict[str, tuple[str, int]] = {}
        self._drawing = 0
        self._shown: tuple[AppearanceProfile, int] | None = None
        box = page_box()
        group = SettingsGroup(
            _("Icon set"),
            _("Icons switch to their dark version by themselves when the theme is dark."),
        )
        # A plain container: a flow box keeps Tab on the chosen radio of a group.
        tiles = Adw.WrapBox(
            child_spacing=12,
            line_spacing=12,
            wrap_policy=Adw.WrapPolicy.MINIMUM,
            justify=Adw.JustifyMode.FILL,
            accessible_role=Gtk.AccessibleRole.RADIO_GROUP,
        )
        tiles.update_property([Gtk.AccessibleProperty.LABEL], [_("Icon set")])
        for entry in icon_sets:
            tile = IconSetTile(entry, default=entry.base == DEFAULT_ICON_SET)
            if self._tiles:
                tile.set_group(self._tiles[0])
            tile.connect("toggled", self._on_icon_set, entry.base)
            tiles.append(tile)
            self._tiles.append(tile)
        group.add(tiles)
        if not icon_sets:
            group.set_description(_("No icon set is installed."))
        box.append(group)
        self.widget = scrolled(box, PAGE_WIDTH)
        self.widget.connect("map", lambda _widget: self._draw_stale())

    def _on_icon_set(self, tile: Gtk.CheckButton, base: str) -> None:
        if tile.get_active():
            self._edit(lambda draft: replace(draft, icon_set=base))

    def _draw_next(self, stale: list[tuple[IconSetTile, str]], scale: int) -> bool:
        tile, name = stale.pop(0)
        theme = Gtk.IconTheme(search_path=[str(root) for root in icon_roots()])
        theme.set_theme_name(name)
        tile.draw(theme, scale)
        self._drawn[tile.entry.base] = (name, scale)
        if stale:
            return GLib.SOURCE_CONTINUE
        self._drawing = 0
        return GLib.SOURCE_REMOVE

    def _draw_stale(self) -> None:
        if self._shown is None:
            return
        profile, scale = self._shown
        # Each set is drawn in the sibling the theme resolves to, one set per
        # idle: loading a set's index takes tens of milliseconds, and the
        # window answers in between.
        stale = [
            (tile, resolve_icon_set(tile.entry.base, profile) or tile.entry.base)
            for tile in self._tiles
        ]
        stale = [
            (tile, name)
            for tile, name in stale
            if self._drawn.get(tile.entry.base) != (name, scale)
        ]
        if self._drawing:
            GLib.source_remove(self._drawing)
            self._drawing = 0
        if stale:
            self._drawing = GLib.idle_add(self._draw_next, stale, scale)

    def show(self, draft: Appearance, scale: int) -> None:
        self._shown = (draft.profile, scale)
        if self.widget.get_mapped():
            self._draw_stale()
        self._loading = True
        try:
            for tile in self._tiles:
                if tile.entry.base == draft.icon_set:
                    tile.set_active(True)
        finally:
            self._loading = False
