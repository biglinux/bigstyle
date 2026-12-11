"""The Themes page: accent and intensity above the gallery of themes."""

from collections.abc import Callable
from dataclasses import replace

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from bigstyle.appearance import Appearance, ProfileEntry, with_chosen_intensity
from bigstyle.model import AppearanceProfile, ThemeVariant
from bigstyle.presets import Intensity, counterpart
from gi.repository import Adw, GObject, Gtk

from bigstyle_gui.groups import Segments, SettingsGroup, boxed
from bigstyle_gui.i18n import _
from bigstyle_gui.page import (
    PAGE_WIDTH,
    Page,
    Update,
    custom_swatch,
    name_custom,
    page_box,
    paint_swatch,
    scrolled,
    swatch,
)
from bigstyle_gui.profile_state import ACCENT_COLORS


class ThemesPage(Page):
    """Accent and intensity, which every theme takes, above the themes themselves."""

    def __init__(
        self,
        update: Update,
        profiles: Callable[[], tuple[AppearanceProfile, ...]],
        *,
        choose_accent: Callable[[str | None], None],
        gallery: Gtk.Widget,
        own_themes: Gtk.Widget,
        create: Callable[[], None],
        import_theme: Callable[[], None],
        export_theme: Callable[[], None],
    ) -> None:
        super().__init__(update)
        self._profiles = profiles
        self._choose_accent = choose_accent
        # The accent the swatches show, where the color chooser starts.
        self._accent: str | None = None
        box = page_box()

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["card", "panel"])
        panel.append(self._accent_row())
        panel.append(Gtk.Separator())
        panel.append(self._intensity_row())
        panel.append(
            Gtk.Label(
                label=_("Both apply to every theme and stay when you change it."),
                xalign=0,
                wrap=True,
                css_classes=["caption", "secondary-text", "panel-foot"],
            )
        )
        box.append(panel)

        themes = SettingsGroup(
            _("Choose a theme"), _("Light version on the left, dark on the right.")
        )
        themes.add(gallery)
        box.append(themes)

        box.append(self._own_themes_group(own_themes, create, import_theme, export_theme))

        self._flatpak = Adw.SwitchRow(title=_("Also use in Flatpak apps"), use_markup=False)
        self._flatpak.connect("notify::active", lambda switch, _pspec: self._on_flatpak(switch))
        box.append(boxed(self._flatpak))
        self.widget = scrolled(box, PAGE_WIDTH)

    @staticmethod
    def _own_themes_group(
        own_themes: Gtk.Widget,
        create: Callable[[], None],
        import_theme: Callable[[], None],
        export_theme: Callable[[], None],
    ) -> SettingsGroup:
        own = SettingsGroup(_("Your themes"))
        actions = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE,
            homogeneous=True,
            column_spacing=12,
            row_spacing=12,
            max_children_per_line=3,
        )
        for icon, label, run in (
            ("list-add-symbolic", _("Create From the Current One"), create),
            ("document-open-symbolic", _("Import…"), import_theme),
            ("document-save-symbolic", _("Export the Current One…"), export_theme),
        ):
            button = Gtk.Button(
                child=Adw.ButtonContent(icon_name=icon, label=label), css_classes=["new-theme"]
            )
            button.connect("clicked", lambda _button, run=run: run())
            actions.append(button)
            # The button is the stop; the flow box child would be one too.
            parent = button.get_parent()
            if parent is not None:
                parent.set_focusable(False)
        # Shown while the window's edit action is enabled: the theme in use is
        # one the person made, which is changed in place.
        edit = Gtk.Button(
            action_name="win.edit",
            child=Adw.ButtonContent(
                icon_name="document-edit-symbolic", label=_("Edit the Current One…")
            ),
            css_classes=["new-theme"],
        )
        actions.insert(edit, 0)
        edit_child = actions.get_child_at_index(0)
        if edit_child is not None:
            edit_child.set_focusable(False)
            edit.bind_property("sensitive", edit_child, "visible", GObject.BindingFlags.SYNC_CREATE)
        own.add(own_themes)
        own.add(actions)
        return own

    @staticmethod
    def _panel_row() -> Adw.WrapBox:
        """A label beside its choices, or above them when both do not fit."""
        return Adw.WrapBox(
            child_spacing=20,
            line_spacing=12,
            wrap_policy=Adw.WrapPolicy.MINIMUM,
            css_classes=["panel-row"],
        )

    def _accent_row(self) -> Gtk.Widget:
        row = self._panel_row()
        row.append(self._label_column(_("Accent color"), _("Buttons, selections and links")))
        flow = Adw.WrapBox(
            hexpand=True,
            child_spacing=8,
            line_spacing=8,
            accessible_role=Gtk.AccessibleRole.RADIO_GROUP,
        )
        flow.update_property([Gtk.AccessibleProperty.LABEL], [_("Accent color")])
        self._theme_accent = Gtk.ToggleButton(css_classes=["pill-choice"])
        own = Gtk.Box(spacing=8)
        self._theme_dot = swatch("#2c64d2", _("The theme's own"))
        self._theme_dot.set_can_target(False)
        self._theme_dot.set_focusable(False)
        own.append(self._theme_dot)
        own.append(Gtk.Label(label=_("The theme's own")))
        self._theme_accent.set_child(own)
        self._theme_accent.update_property([Gtk.AccessibleProperty.LABEL], [_("The theme's own")])
        self._theme_accent.connect("toggled", self._on_accent_toggled, None)
        flow.append(self._theme_accent)
        self._accent_buttons: list[tuple[Gtk.ToggleButton, str]] = []
        for name, color in ACCENT_COLORS:
            button = swatch(color, name)
            button.set_group(self._theme_accent)
            button.connect("toggled", self._on_accent_toggled, color)
            flow.append(button)
            self._accent_buttons.append((button, color))
        self._custom_accent = custom_swatch()
        self._custom_accent.set_group(self._theme_accent)
        self._custom_accent.connect(
            "clicked",
            lambda button: self._ask_color(
                button, _("Choose the accent color"), self._accent, self._choose_accent
            ),
        )
        flow.append(self._custom_accent)
        row.append(flow)
        return row

    def _intensity_row(self) -> Gtk.Widget:
        row = self._panel_row()
        row.append(self._label_column(_("Intensity"), _("How light or dark the backgrounds are")))
        lines = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE,
            hexpand=True,
            column_spacing=24,
            row_spacing=10,
            max_children_per_line=2,
        )
        self._intensity: dict[ThemeVariant, Segments] = {}
        for variant, name, labels in (
            (ThemeVariant.LIGHT, _("Light"), (_("Soft"), _("Normal"), _("Bright"))),
            (ThemeVariant.DARK, _("Dark"), (_("Soft"), _("Normal"), _("Deep"))),
        ):
            line = Gtk.Box(spacing=10)
            line.append(
                Gtk.Label(label=name, xalign=0, width_chars=6, css_classes=["secondary-text"])
            )
            segments = Segments(_("Intensity of the {scheme} scheme").format(scheme=name), labels)
            segments.connect("notify::selected", self._on_intensity, variant)
            line.append(segments)
            self._intensity[variant] = segments
            lines.append(line)
        child = lines.get_first_child()
        while child is not None:
            child.set_focusable(False)
            child = child.get_next_sibling()
        row.append(lines)
        return row

    @staticmethod
    def _label_column(title: str, note: str) -> Gtk.Widget:
        column = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=2,
            valign=Gtk.Align.CENTER,
            width_request=180,
        )
        column.append(Gtk.Label(label=title, xalign=0, css_classes=["heading"]))
        column.append(
            Gtk.Label(label=note, xalign=0, wrap=True, css_classes=["caption", "secondary-text"])
        )
        return column

    def _on_accent_toggled(self, button: Gtk.ToggleButton, color: str | None) -> None:
        if button.get_active() and not self._loading:
            self._choose_accent(color)

    def _on_intensity(self, segments: Segments, _pspec: object, variant: ThemeVariant) -> None:
        intensity = (Intensity.SOFT, Intensity.NORMAL, Intensity.STRONG)[segments.get_selected()]
        self._edit(lambda draft: with_chosen_intensity(draft, variant, intensity, self._profiles()))

    def _on_flatpak(self, switch: Adw.SwitchRow) -> None:
        on = switch.get_active()
        self._edit(lambda draft: replace(draft, flatpak=draft.flatpak.switched(on)))

    def show(self, draft: Appearance, theme_accent: str) -> None:
        self._accent = draft.accent or theme_accent
        self._loading = True
        try:
            named = {color for _name, color in ACCENT_COLORS}
            paint_swatch(self._theme_dot, theme_accent)
            if draft.accent is None:
                self._theme_accent.set_active(True)
            elif draft.accent in named:
                for button, color in self._accent_buttons:
                    button.set_active(color == draft.accent)
            else:
                paint_swatch(self._custom_accent, draft.accent)
                self._custom_accent.set_active(True)
            name_custom(self._custom_accent, None if draft.accent in named else draft.accent)
            order = (Intensity.SOFT, Intensity.NORMAL, Intensity.STRONG)
            for variant, segments in self._intensity.items():
                segments.set_selected(order.index(draft.depth.intensity(variant)))
            access = draft.flatpak
            self._flatpak.set_active(access.gtk_theme or access.qt_colors)
            # The person's own refusals stand; the row says what the switch cannot grant.
            grantable = access.switched(True)
            self._flatpak.set_sensitive(grantable.gtk_theme or grantable.qt_colors)
            self._flatpak.set_subtitle(
                _("Your Flatpak permissions keep apps from reading {paths}").format(
                    paths=", ".join(sorted(access.refused))
                )
                if access.refused
                else ""
            )
        finally:
            self._loading = False


def pairs(
    entries: tuple[ProfileEntry, ...],
) -> list[tuple[ProfileEntry | None, ProfileEntry | None]]:
    """Each theme's light and dark versions side by side; a missing one leaves a gap."""
    by_key = {(entry.profile.name, entry.profile.variant): entry for entry in entries}
    seen: set[tuple[str, ThemeVariant]] = set()
    found: list[tuple[ProfileEntry | None, ProfileEntry | None]] = []
    for entry in entries:
        key = (entry.profile.name, entry.profile.variant)
        if key in seen:
            continue
        other = (
            ThemeVariant.DARK if entry.profile.variant is ThemeVariant.LIGHT else ThemeVariant.LIGHT
        )
        sibling = by_key.get((counterpart(entry.profile).name, other))
        seen.add(key)
        if sibling is not None:
            seen.add((sibling.profile.name, other))
        if entry.profile.variant is ThemeVariant.LIGHT:
            found.append((entry, sibling))
        else:
            found.append((sibling, entry))
    return found
