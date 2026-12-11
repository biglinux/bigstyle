"""The Text page: size, sharpness and the fonts of menus, documents and terminals."""

from collections.abc import Callable
from dataclasses import replace
from typing import Any

import cairo
import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from bigstyle.appearance import TEXT_SIZE_STEPS, Appearance, with_text_size
from bigstyle.typography import (
    FONT_DPI_UNSET,
    MAX_FONT_DPI,
    MAX_FONT_SIZE,
    MIN_FONT_DPI,
    MIN_FONT_SIZE,
    STOCK_INTERFACE_FAMILY,
    STOCK_MONOSPACE_FAMILY,
    FontFace,
    FontRendering,
    FontRole,
    HintStyle,
    SubpixelOrder,
    Typography,
)
from gi.repository import Adw, Gio, GLib, Gtk, Pango

from bigstyle_gui.groups import ChoiceTiles, Segments, SettingsGroup, boxed, default_tag
from bigstyle_gui.i18n import _
from bigstyle_gui.page import Page, Update, control_row, page_box, scrolled
from bigstyle_gui.samples import SharpnessSample

SUBPIXEL_ORDERS = (
    SubpixelOrder.NONE,
    SubpixelOrder.RGB,
    SubpixelOrder.BGR,
    SubpixelOrder.VRGB,
    SubpixelOrder.VBGR,
)
# Each way of drawing letters, as the hinting and smoothing it stands for.
SHARPNESS = (
    (True, HintStyle.NONE, cairo.HintStyle.NONE),
    (True, HintStyle.SLIGHT, cairo.HintStyle.SLIGHT),
    (True, HintStyle.FULL, cairo.HintStyle.FULL),
    (False, HintStyle.FULL, cairo.HintStyle.FULL),
)
# Families offered by name when installed; any other stays one click away.
INTERFACE_FAMILIES = (
    STOCK_INTERFACE_FAMILY,
    "Atkinson Hyperlegible Next",
    "Atkinson Hyperlegible",
    "Inter",
    "Cantarell",
    "IBM Plex Sans",
    "DejaVu Sans",
)
MONOSPACE_FAMILIES = (
    STOCK_MONOSPACE_FAMILY,
    "Cascadia Mono",
    "JetBrains Mono",
    "Fira Code",
    "Hack",
    "IBM Plex Mono",
)
LEGIBLE_FAMILIES = ("Atkinson Hyperlegible Next", "Atkinson Hyperlegible")
LIGATURE_FAMILIES = ("JetBrains Mono", "Fira Code")


def _installed_families(widget: Gtk.Widget) -> set[str]:
    return {family.get_name() for family in widget.get_pango_context().list_families()}


def _writes_latin(family: Pango.FontFamily, context: Pango.Context) -> bool:
    """Whether `family` draws Latin letters; fontconfig also calls monospace a
    color emoji family and symbol families, which draw none."""
    face = family.get_face(None)
    font_map = context.get_font_map()
    if face is None or font_map is None:
        return False
    description = face.describe()
    # A face describes no size, and a font cannot load without one.
    description.set_size(10 * Pango.SCALE)
    font = font_map.load_font(context, description)
    return font is not None and font.has_char("a")


def _points_spin() -> Gtk.SpinButton:
    """A font size field in tenths of a point: 10.3 sits between 10 and 11."""
    spin = Gtk.SpinButton.new_with_range(MIN_FONT_SIZE, MAX_FONT_SIZE, 0.1)
    spin.set_digits(1)
    return spin


def _with_rendering(draft: Appearance, **changes: Any) -> Appearance:
    rendering = replace(draft.typography.rendering, **changes)
    return replace(draft, typography=replace(draft.typography, rendering=rendering))


def _tenths(spin: Gtk.SpinButton) -> float:
    """The field's value on the tenth-of-a-point grid, whole sizes as integers."""
    tenths = round(spin.get_value() * 10)
    return tenths // 10 if tenths % 10 == 0 else tenths / 10


class _FontList:
    """The installed families worth offering, each written in itself, and any other."""

    def __init__(
        self,
        title: str,
        families: tuple[str, ...],
        sample: str,
        on_family: Callable[[str], None],
        *,
        default: str,
        notes: dict[str, str] | None = None,
        monospace: bool = False,
    ) -> None:
        self._title = title
        self._families = families
        self._sample = sample
        self._on_family = on_family
        self._default = default
        self._notes = notes or {}
        self._monospace = monospace
        self._current = default
        # Each row is a radio: Tab reaches the list once, the arrows move
        # between rows, and Space, Enter or a click picks one.
        self._rows: dict[str, Gtk.ListBoxRow] = {}
        self.list = Gtk.ListBox(
            selection_mode=Gtk.SelectionMode.NONE,
            tab_behavior=Gtk.ListTabBehavior.ITEM,
            css_classes=["boxed-list", "font-list"],
            accessible_role=Gtk.AccessibleRole.RADIO_GROUP,
        )
        self.list.update_property([Gtk.AccessibleProperty.LABEL], [title])
        self.list.connect("row-activated", self._on_activated)
        other = Adw.ButtonRow(title=_("Another font…"), start_icon_name="list-add-symbolic")
        other.connect("activated", lambda _row: self._pick())
        self._other = other

    def _fill(self, installed: set[str], current: str) -> None:
        offered = [family for family in self._families if family in installed]
        if current not in offered:
            offered.insert(0, current)
        # Two Atkinson releases are one choice; the newer wins.
        if all(family in offered for family in LEGIBLE_FAMILIES) and current != LEGIBLE_FAMILIES[1]:
            offered.remove(LEGIBLE_FAMILIES[1])
        for family in offered:
            if family in self._rows:
                continue
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
            name = Gtk.Box(spacing=6)
            note = self._notes.get(family)
            name.append(
                Gtk.Label(
                    label=f"{family} · {note}" if note else family,
                    xalign=0,
                    css_classes=["caption", "font-name"],
                )
            )
            if family == self._default:
                name.append(default_tag())
            text.append(name)
            shown = Gtk.Label(
                label=self._sample,
                xalign=0,
                ellipsize=Pango.EllipsizeMode.END,
                css_classes=["font-sample"],
            )
            attributes = Pango.AttrList()
            attributes.insert(Pango.attr_family_new(family))
            attributes.insert(Pango.attr_scale_new(1.25))
            shown.set_attributes(attributes)
            text.append(shown)
            line = Gtk.Box(spacing=12)
            line.append(text)
            line.append(
                Gtk.Image(
                    icon_name="object-select-symbolic",
                    valign=Gtk.Align.CENTER,
                    css_classes=["font-check"],
                )
            )
            row = Gtk.ListBoxRow(
                child=line, accessible_role=Gtk.AccessibleRole.RADIO, css_classes=["font-choice"]
            )
            row.update_property([Gtk.AccessibleProperty.LABEL], [family])
            # Before "Another font…", which stays in place: removing it while
            # it holds focus under a dialog would drop the focus to the list.
            if self._other.get_parent() is None:
                self.list.append(row)
            else:
                self.list.insert(row, self._other.get_index())
            self._rows[family] = row
        if self._other.get_parent() is None:
            self.list.append(self._other)

    def _on_activated(self, _list: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        family = next((family for family, shown in self._rows.items() if shown is row), None)
        if family is not None:
            self._on_family(family)

    def _pick(self) -> None:
        dialog = Gtk.FontDialog(title=self._title)
        if self._monospace:
            # Fontconfig gives some monospace families no spacing, the stock one
            # among them, so Pango calls them proportional.
            listed = {*self._families, self._current}
            context = self.list.get_pango_context()
            dialog.set_filter(
                Gtk.CustomFilter.new(
                    lambda family: (
                        isinstance(family, Pango.FontFamily)
                        and (
                            family.get_name() in listed
                            or (family.is_monospace() and _writes_latin(family, context))
                        )
                    )
                )
            )
        font_map = self.list.get_pango_context().get_font_map()
        root = self.list.get_root()
        dialog.choose_family(
            root if isinstance(root, Gtk.Window) else None,
            None if font_map is None else font_map.get_family(self._current),
            None,
            self._picked,
        )

    def _picked(self, dialog: Gtk.FontDialog, result: Gio.AsyncResult) -> None:
        try:
            family = dialog.choose_family_finish(result)
        except GLib.Error:
            return
        if family is not None:
            self._on_family(family.get_name())

    def show(self, family: str) -> None:
        self._current = family
        self._fill(_installed_families(self.list), family)
        for shown, row in self._rows.items():
            chosen = shown == family
            row.update_state([Gtk.AccessibleState.CHECKED], [int(chosen)])
            if chosen:
                row.add_css_class("checked")
            else:
                row.remove_css_class("checked")


class TextPage(Page):
    """Size, sharpness and the fonts of menus, documents and terminals."""

    def __init__(self, update: Update) -> None:
        super().__init__(update)
        box = page_box()
        for group in (
            self._build_size_group(),
            self._build_sharpness_group(),
            self._build_font_group(),
            self._build_mono_group(),
            self._build_screens_group(),
        ):
            box.append(group)
        self.widget = scrolled(box, 760)

    def _build_size_group(self) -> SettingsGroup:
        self._size_group = SettingsGroup(
            _("Size"), _("Menus, windows and titles."), restore=self._restore_size
        )
        pictures = []
        for step in TEXT_SIZE_STEPS:
            letters = Gtk.Label(label="Aa", css_classes=["size-sample", f"size-{step.value}"])
            letters.update_state([Gtk.AccessibleState.HIDDEN], [True])
            pictures.append(letters)
        self._sizes = ChoiceTiles(
            _("Text size"),
            [_("Normal"), _("Large"), _("Larger"), _("Largest")],
            notes=[_("{size} points").format(size=step.value) for step in TEXT_SIZE_STEPS],
            pictures=pictures,
            default=0,
        )
        self._sizes.connect(
            "notify::selected",
            lambda tiles, _pspec: self._on_size(TEXT_SIZE_STEPS[tiles.get_selected()].value),
        )
        self._size_group.add(self._sizes)
        self._points = _points_spin()
        self._points.set_valign(Gtk.Align.CENTER)
        self._points.update_property([Gtk.AccessibleProperty.LABEL], [_("Text size in points")])
        self._points.connect("value-changed", lambda spin: self._on_size(_tenths(spin)))
        points = control_row(_("Another size"), _("In points"))
        points.add_suffix(self._points)
        listed = boxed(points)
        listed.set_margin_top(12)
        self._size_group.add(listed)
        return self._size_group

    def _build_sharpness_group(self) -> SettingsGroup:
        self._sharpness_group = SettingsGroup(
            _("Sharpness"),
            _("Makes letters softer or crisper. Each sample shows them enlarged."),
            restore=self._restore_sharpness,
        )
        self._sharp_samples = [
            SharpnessSample(antialias, cairo_hint) for antialias, _hint, cairo_hint in SHARPNESS
        ]
        self._sharpness = ChoiceTiles(
            _("Sharpness"),
            [_("Gentle"), _("Balanced"), _("Crisp"), _("Unsmoothed")],
            notes=[
                _("Truer to the design"),
                _("Soft and defined"),
                _("Firmer edges"),
                _("Visible pixels"),
            ],
            pictures=self._sharp_samples,
            default=1,
        )
        self._sharpness.connect(
            "notify::selected", lambda tiles, _pspec: self._on_sharpness(tiles.get_selected())
        )
        self._sharpness_group.add(self._sharpness)
        return self._sharpness_group

    def _build_font_group(self) -> SettingsGroup:
        self._font_group = SettingsGroup(_("Font"), restore=self._restore_font)
        self._interface = _FontList(
            _("Font"),
            INTERFACE_FAMILIES,
            _("Windows, menus and crisp titles · 0123"),
            self._on_interface_family,
            default=STOCK_INTERFACE_FAMILY,
            notes={family: _("Easier to read") for family in LEGIBLE_FAMILIES},
        )
        self._font_group.add(self._interface.list)
        self._documents = Adw.SwitchRow(
            title=_("Also use in documents and pages"),
            subtitle=_("When they do not ask for a font of their own"),
        )
        self._documents.connect(
            "notify::active",
            lambda switch, _pspec: self._edit_typography(document_families=switch.get_active()),
        )
        documents = boxed(self._documents)
        documents.set_margin_top(12)
        self._font_group.add(documents)
        return self._font_group

    def _build_mono_group(self) -> SettingsGroup:
        self._mono_group = SettingsGroup(
            _("Terminal font"),
            _("Letters of the same width, for terminals and code."),
            restore=self._restore_mono,
        )
        self._mono = _FontList(
            _("Terminal font"),
            MONOSPACE_FAMILIES,
            _("$ ls ~/Documents   0O 1lI {}=>"),
            self._on_mono_family,
            default=STOCK_MONOSPACE_FAMILY,
            # A terminal then shows a sign that is not in the file.
            notes={family: _("Joins != and -> into one sign") for family in LIGATURE_FAMILIES},
            monospace=True,
        )
        self._mono_group.add(self._mono.list)
        self._mono_points = _points_spin()
        self._mono_points.set_valign(Gtk.Align.CENTER)
        self._mono_points.update_property(
            [Gtk.AccessibleProperty.LABEL], [_("Terminal font size in points")]
        )
        self._mono_points.connect("value-changed", lambda spin: self._on_mono_size(_tenths(spin)))
        mono_points = control_row(_("Size, in points"), _("Follows the text size"))
        mono_points.add_suffix(self._mono_points)
        listed = boxed(mono_points)
        listed.set_margin_top(12)
        self._mono_group.add(listed)
        return self._mono_group

    def _build_screens_group(self) -> SettingsGroup:
        self._screens = SettingsGroup(
            _("For particular screens"),
            _("Leave as it is unless you know your screen needs it."),
            restore=self._restore_screens,
        )
        self._subpixel = Segments(_("Subpixel order"), [_("None"), "RGB", "BGR", "V-RGB", "V-BGR"])
        self._subpixel.connect(
            "notify::selected",
            lambda segments, _pspec: self._edit_rendering(
                subpixel=SUBPIXEL_ORDERS[segments.get_selected()]
            ),
        )
        self._subpixel_row = control_row(_("Subpixel order"))
        self._subpixel_row.add_suffix(self._subpixel)
        self._force_dpi = Adw.SwitchRow(
            title=_("Set the DPI (advanced)"),
            subtitle=_("Changes the size of everything; normally the screen decides"),
        )
        self._force_dpi.connect(
            "notify::active",
            lambda switch, _pspec: self._edit_rendering(
                force_dpi=int(self._dpi.get_value()) if switch.get_active() else FONT_DPI_UNSET
            ),
        )
        self._dpi = Gtk.SpinButton.new_with_range(MIN_FONT_DPI, MAX_FONT_DPI, 1)
        self._dpi.set_valign(Gtk.Align.CENTER)
        self._dpi.update_property([Gtk.AccessibleProperty.LABEL], [_("Dots per inch")])
        self._dpi.connect(
            "value-changed",
            lambda spin: (
                self._edit_rendering(force_dpi=int(spin.get_value()))
                if self._force_dpi.get_active()
                else None
            ),
        )
        self._dpi_row = control_row(_("Dots per inch"), _("96 is the usual value"))
        self._dpi_row.add_suffix(self._dpi)
        self._screens.add(boxed(self._subpixel_row, self._force_dpi, self._dpi_row))
        return self._screens

    # Edits.

    def _edit_typography(self, **changes: Any) -> None:
        self._edit(lambda draft: replace(draft, typography=replace(draft.typography, **changes)))

    def _edit_rendering(self, **changes: Any) -> None:
        self._edit(lambda draft: _with_rendering(draft, **changes))

    def _on_size(self, size: float) -> None:
        self._edit(lambda draft: with_text_size(draft, size))

    def _on_sharpness(self, index: int) -> None:
        antialias, hint, _cairo = SHARPNESS[index]
        self._edit_rendering(antialias=antialias, hint_style=hint)

    def _on_interface_family(self, family: str) -> None:
        def change(draft: Appearance) -> Appearance:
            typography = draft.typography
            face = FontFace(family, typography.interface.size)
            return replace(
                draft,
                typography=typography.with_face(FontRole.INTERFACE, face).following_interface(),
            )

        self._edit(change)

    def _on_mono_family(self, family: str) -> None:
        def change(draft: Appearance) -> Appearance:
            size = draft.typography.monospace.size
            return replace(
                draft,
                typography=draft.typography.with_face(FontRole.MONOSPACE, FontFace(family, size)),
            )

        self._edit(change)

    def _on_mono_size(self, size: float) -> None:
        def change(draft: Appearance) -> Appearance:
            family = draft.typography.monospace.family
            return replace(
                draft,
                typography=draft.typography.with_face(FontRole.MONOSPACE, FontFace(family, size)),
            )

        self._edit(change)

    # Restoring one group.

    def _restore_size(self) -> None:
        self._update(lambda draft: with_text_size(draft, Typography.defaults().interface.size))

    def _restore_sharpness(self) -> None:
        stock = FontRendering()
        self._update(
            lambda draft: _with_rendering(
                draft, antialias=stock.antialias, hint_style=stock.hint_style
            )
        )

    def _restore_font(self) -> None:
        stock = Typography.defaults()

        def change(draft: Appearance) -> Appearance:
            typography = draft.typography
            face = FontFace(stock.interface.family, typography.interface.size)
            typography = typography.with_face(FontRole.INTERFACE, face).following_interface()
            return replace(
                draft,
                typography=replace(typography, document_families=stock.document_families),
            )

        self._update(change)

    def _restore_mono(self) -> None:
        self._update(
            lambda draft: replace(
                draft,
                typography=draft.typography.with_face(
                    FontRole.MONOSPACE,
                    FontFace(STOCK_MONOSPACE_FAMILY, draft.typography.interface.size),
                ),
            )
        )

    def _restore_screens(self) -> None:
        stock = FontRendering()
        self._update(
            lambda draft: _with_rendering(draft, subpixel=stock.subpixel, force_dpi=stock.force_dpi)
        )

    # Showing a draft.

    def show(self, draft: Appearance) -> None:
        self._loading = True
        try:
            self._show(draft.typography)
        finally:
            self._loading = False

    def _show(self, typography: Typography) -> None:
        stock = Typography.defaults()
        size = typography.interface.size
        steps = [step.value for step in TEXT_SIZE_STEPS]
        # A size between the steps marks none of them.
        self._sizes.set_selected(steps.index(size) if size in steps else -1)
        self._points.set_value(size)
        self._size_group.show_changed(size != stock.interface.size)

        rendering = typography.rendering
        if not rendering.antialias:
            sharp = 3
        else:
            sharp = {HintStyle.NONE: 0, HintStyle.SLIGHT: 1}.get(rendering.hint_style, 2)
        self._sharpness.set_selected(sharp)
        for sample in self._sharp_samples:
            sample.show_family(typography.interface.family)
        default = FontRendering()
        self._sharpness_group.show_changed(
            (rendering.antialias, rendering.hint_style) != (default.antialias, default.hint_style)
        )

        self._interface.show(typography.interface.family)
        self._documents.set_active(typography.document_families)
        self._font_group.show_changed(
            typography.interface.family != stock.interface.family
            or typography.document_families != stock.document_families
        )

        self._mono.show(typography.monospace.family)
        self._mono_points.set_value(typography.monospace.size)
        self._mono_group.show_changed(typography.monospace.family != STOCK_MONOSPACE_FAMILY)

        self._subpixel.set_selected(SUBPIXEL_ORDERS.index(rendering.subpixel))
        self._subpixel_row.set_sensitive(rendering.antialias)
        self._subpixel_row.set_subtitle(
            _("Only if letters show colored edges")
            if rendering.antialias
            else _("Not available with Unsmoothed")
        )
        forced = rendering.force_dpi != FONT_DPI_UNSET
        self._force_dpi.set_active(forced)
        self._dpi.set_value(rendering.force_dpi if forced else 96)
        self._dpi_row.set_visible(forced)
        self._screens.show_changed(
            (rendering.subpixel, rendering.force_dpi) != (default.subpixel, default.force_dpi)
        )
