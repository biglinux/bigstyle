"""Full native editor for one BigStyle appearance profile."""

import weakref
from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from bigstyle.depth import DepthPreferences
from bigstyle.model import (
    AppearanceProfile,
    ColorRole,
    ThemeVariant,
)
from bigstyle.presets import with_accent
from bigstyle.profile_library import unique_profile_name
from bigstyle.schemes import terminal_colors_for
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from bigstyle_gui.failures import reason
from bigstyle_gui.i18n import _
from bigstyle_gui.preview import ThemePreview
from bigstyle_gui.profile_state import COLOR_TITLES

_COLOR_GROUPS = (
    (
        _("Core colors"),
        (
            ColorRole.ACCENT,
            ColorRole.ACCENT_BG,
            ColorRole.ACCENT_FG,
            ColorRole.WINDOW_BG,
            ColorRole.WINDOW_FG,
        ),
    ),
    (
        _("Surfaces"),
        (
            ColorRole.VIEW_BG,
            ColorRole.VIEW_FG,
            ColorRole.CARD_BG,
            ColorRole.CARD_FG,
            ColorRole.DIALOG_BG,
            ColorRole.DIALOG_FG,
            ColorRole.POPOVER_BG,
            ColorRole.POPOVER_FG,
        ),
    ),
    (
        _("Navigation and controls"),
        (
            ColorRole.HEADERBAR_BG,
            ColorRole.HEADERBAR_FG,
            ColorRole.HEADERBAR_BACKDROP,
            ColorRole.SIDEBAR_BG,
            ColorRole.SIDEBAR_FG,
            ColorRole.BUTTON_BG,
            ColorRole.BUTTON_FG,
        ),
    ),
    (
        _("Status colors"),
        (
            ColorRole.DESTRUCTIVE_BG,
            ColorRole.SUCCESS_BG,
            ColorRole.WARNING_BG,
            ColorRole.HIGHLIGHT,
            ColorRole.RED,
            ColorRole.GREEN,
            ColorRole.YELLOW,
            ColorRole.BLUE,
            ColorRole.ORANGE,
            ColorRole.PURPLE,
        ),
    ),
)

_TERMINAL_COLOR_TITLES = (
    _("Black"),
    _("Red"),
    _("Green"),
    _("Yellow"),
    _("Blue"),
    _("Magenta"),
    _("Cyan"),
    _("White"),
    _("Bright black"),
    _("Bright red"),
    _("Bright green"),
    _("Bright yellow"),
    _("Bright blue"),
    _("Bright magenta"),
    _("Bright cyan"),
    _("Bright white"),
)


def _rgba(color: str) -> Gdk.RGBA:
    rgba = Gdk.RGBA()
    if not rgba.parse(color):
        raise ValueError(f"invalid GTK color: {color}")
    return rgba


def _hex(rgba: Gdk.RGBA) -> str:
    return f"#{round(rgba.red * 255):02x}{round(rgba.green * 255):02x}{round(rgba.blue * 255):02x}"


# Saves a theme and calls back, at once or once a write off the main loop
# ends, with None when it was saved or the error that kept it from being.
SaveTheme = Callable[[AppearanceProfile, Callable[[Exception | None], None]], None]


def _weakly(method: Callable[..., None]) -> Callable[..., None]:
    """Call `method` while the dialog it belongs to lives.

    A child widget's handler must not hold the dialog strongly: it would keep
    the dialog and every widget in it alive after it closes.
    """
    ref = weakref.WeakMethod(method)

    def call(*args: object) -> None:
        bound = ref()
        if bound is not None:
            bound(*args)

    return call


class ProfileEditor(Adw.Dialog):
    """Edit every appearance role and return one validated profile on save."""

    def __init__(
        self,
        profile: AppearanceProfile,
        on_save: SaveTheme,
        depth: DepthPreferences | None = None,
        *,
        title: str | None = None,
        action: str | None = None,
    ) -> None:
        super().__init__(title=title or _("Edit Colors"), content_width=700, content_height=720)
        self._action = action or _("Save Theme")
        self._profile = profile
        self._on_save = on_save
        self._saving = False
        # A quit asking about unsaved changes sets it, so closing goes on with
        # the quit; Keep Editing calls the quit off. None until a quit asks.
        self.quit_on_close: bool | None = None
        self._depth = depth or DepthPreferences.defaults()
        self._color_buttons: dict[ColorRole, Gtk.ColorDialogButton] = {}
        self._terminal_buttons: list[Gtk.ColorDialogButton] = []
        # What the rows start from: the theme's own sixteen, or ones drawn from
        # its roles. Left untouched, a theme keeps drawing them, so a later
        # change of accent still reaches the terminal.
        self._initial_terminal = terminal_colors_for(profile)
        self._content = self._build_content()
        self.set_child(self._content)
        # Escape and Cancel ask first when they would throw changes away.
        self.set_can_close(False)
        self.connect("close-attempt", self._on_close_attempt)

    @classmethod
    def copying(
        cls,
        source: AppearanceProfile,
        taken: tuple[str, ...],
        on_save: SaveTheme,
        depth: DepthPreferences | None = None,
    ) -> ProfileEditor:
        """An editor that creates a new theme from `source`, named apart from every name `taken`."""
        name = unique_profile_name(_("{name} copy").format(name=source.name), taken)
        return cls(
            source.with_changes(name=name),
            on_save,
            depth,
            title=_("New Theme From {name}").format(name=source.name),
            action=_("Create Theme"),
        )

    def _build_content(self) -> Gtk.Widget:
        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(self._header())
        self._banner = Adw.Banner(title=_("Check the theme name, then try again."))
        toolbar.add_top_bar(self._banner)

        page = Adw.PreferencesPage()
        page.add(self._map_group())
        page.add(self._identity_group())
        for group_title, roles in _COLOR_GROUPS:
            page.add(self._color_group(group_title, roles))
        page.add(self._terminal_group())

        # Connected last, so the first refresh cannot run against a half-built
        # dialog. Everything that changes a pixel of the map is wired to it.
        for button in self._color_buttons.values():
            button.connect("notify::rgba", _weakly(self._refresh_map))

        scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        scrolled.set_child(page)
        toolbar.set_content(scrolled)
        return toolbar

    def _header(self) -> Adw.HeaderBar:
        # Cancel closes the dialog, so the header has no close button of its own.
        header = Adw.HeaderBar(show_end_title_buttons=False)
        cancel = Gtk.Button(label=_("Cancel"))
        cancel.connect("clicked", _weakly(self._cancel))
        header.pack_start(cancel)
        self._save_button = Gtk.Button(label=self._action)
        self._save_button.add_css_class("suggested-action")
        self._save_button.connect("clicked", _weakly(self._save))
        header.pack_end(self._save_button)
        return header

    def _map_group(self) -> Adw.PreferencesGroup:
        # The map, above everything it explains: its five regions cover nearly
        # every pixel, and the rows below reach every role. The dialog shows a
        # preview because Save, not each edit, applies the theme.
        map_group = Adw.PreferencesGroup(
            title=_("Theme map"),
            description=_("Click a part of the window to change its color."),
        )
        self._map = ThemePreview(
            self._profile, self._depth, on_region=_weakly(self._edit_role), size=(-1, 260)
        )
        self._map.set_margin_bottom(4)
        map_group.add(self._map)
        return map_group

    def _identity_group(self) -> Adw.PreferencesGroup:
        identity = Adw.PreferencesGroup(
            title=_("Theme"),
            description=_("Its name, and the gallery section it is listed under."),
        )
        self._name = Adw.EntryRow(title=_("Name"), text=self._profile.name)
        identity.add(self._name)
        self._variant = Adw.ComboRow(title=_("Listed under"))
        self._variant.set_model(Gtk.StringList.new([_("Light"), _("Dark")]))
        self._variant.set_selected(0 if self._profile.variant is ThemeVariant.LIGHT else 1)
        identity.add(self._variant)
        return identity

    def _color_group(self, group_title: str, roles: tuple[ColorRole, ...]) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(title=group_title)
        if ColorRole.ACCENT in roles:
            group.add(self._accent_row())
        for role in roles:
            title = COLOR_TITLES[role]
            row = Adw.ActionRow(title=title)
            # One dialog per role: the chooser covers the row that launched it,
            # so its title is what says which color is being edited.
            button = Gtk.ColorDialogButton(dialog=self._color_dialog(role))
            button.set_rgba(_rgba(self._profile.color(role)))
            button.update_property(
                [Gtk.AccessibleProperty.LABEL],
                [_("{name} color").format(name=title)],
            )
            row.add_suffix(button)
            row.set_activatable_widget(button)
            group.add(row)
            self._color_buttons[role] = button
        return group

    def _terminal_group(self) -> Adw.PreferencesGroup:
        terminal = Adw.PreferencesGroup(
            title=_("Terminal colors"),
            description=_("The sixteen colors a terminal wearing this theme uses for text."),
        )
        for title, color in zip(_TERMINAL_COLOR_TITLES, self._initial_terminal, strict=True):
            row = Adw.ActionRow(title=title)
            button = Gtk.ColorDialogButton(
                dialog=Gtk.ColorDialog(
                    title=_("Choose the terminal {name} color").format(name=title.lower()),
                    with_alpha=False,
                )
            )
            button.set_rgba(_rgba(color))
            button.update_property(
                [Gtk.AccessibleProperty.LABEL],
                [_("Terminal {name} color").format(name=title.lower())],
            )
            row.add_suffix(button)
            row.set_activatable_widget(button)
            terminal.add(row)
            self._terminal_buttons.append(button)
        return terminal

    def _accent_row(self) -> Adw.ActionRow:
        """One color for buttons and selections, setting the accent roles below together."""
        row = Adw.ActionRow(
            title=_("Accent color"),
            subtitle=_("Sets the accent colors below together, readable on this theme."),
        )
        button = Gtk.ColorDialogButton(
            dialog=Gtk.ColorDialog(title=_("Choose the accent color"), with_alpha=False)
        )
        button.set_rgba(_rgba(self._profile.color(ColorRole.ACCENT_BG)))
        button.update_property([Gtk.AccessibleProperty.LABEL], [_("Accent color")])
        button.connect("notify::rgba", _weakly(self._on_accent))
        row.add_suffix(button)
        row.set_activatable_widget(button)
        return row

    def _on_accent(self, button: Gtk.ColorDialogButton, _pspec: object) -> None:
        profile = self._current_profile()
        if profile is None:
            return
        accented = with_accent(profile, _hex(button.get_rgba()))
        for role in (
            ColorRole.ACCENT,
            ColorRole.ACCENT_BG,
            ColorRole.ACCENT_FG,
            ColorRole.HIGHLIGHT,
        ):
            self._color_buttons[role].set_rgba(_rgba(accented.color(role)))

    def _color_dialog(self, role: ColorRole) -> Gtk.ColorDialog:
        return Gtk.ColorDialog(
            title=_("Choose the {name} color").format(name=COLOR_TITLES[role].lower()),
            with_alpha=False,
        )

    def _edit_role(self, role: ColorRole) -> None:
        """Open the chooser for one region of the map.

        It writes back into the row's own color button rather than keeping a
        second copy: the row stays the source of truth, so the map, the list and
        what Save reads can never disagree, and the map's own refresh comes free
        from the button's `notify::rgba`.
        """
        button = self._color_buttons[role]

        def chosen(dialog: Gtk.ColorDialog, result: Gio.AsyncResult) -> None:
            try:
                button.set_rgba(dialog.choose_rgba_finish(result))
            except GLib.Error:
                return

        # `get_root` answers with the interface a toplevel implements, and the
        # chooser asks for a window: a dialog that has not been presented yet
        # has no root at all, and then the chooser opens unparented rather than
        # not at all.
        root = self.get_root()
        parent = root if isinstance(root, Gtk.Window) else None
        self._color_dialog(role).choose_rgba(parent, button.get_rgba(), None, chosen)

    def _refresh_map(self, *_args: object) -> None:
        profile = self._current_profile()
        if profile is not None:
            self._map.update_profile(profile, self._depth)

    def _current_profile(self) -> AppearanceProfile | None:
        """Return what the dialog currently describes, or None while it is invalid."""
        colors = {role: _hex(button.get_rgba()) for role, button in self._color_buttons.items()}
        terminal = tuple(_hex(button.get_rgba()) for button in self._terminal_buttons)
        try:
            return self._profile.with_changes(
                name=self._name.get_text(),
                variant=(
                    ThemeVariant.LIGHT if self._variant.get_selected() == 0 else ThemeVariant.DARK
                ),
                colors=colors,
                terminal_colors=(
                    self._profile.terminal_colors
                    if terminal == self._initial_terminal
                    else terminal
                ),
            )
        except ValueError:
            return None

    @property
    def unsaved(self) -> bool:
        """Whether closing would throw changes away; changes being saved are not."""
        return not self._saving and self._current_profile() != self._profile

    def _cancel(self, _button: Gtk.Button) -> None:
        self.close()

    def _on_close_attempt(self, _dialog: Adw.Dialog) -> None:
        if self._saving:
            return
        if not self.unsaved:
            self.force_close()
            return
        ask = Adw.AlertDialog(
            heading=_("Discard Your Changes?"),
            body=_("The changes you made to this theme are not saved."),
        )
        ask.add_response("keep", _("Keep Editing"))
        ask.add_response("discard", _("Discard"))
        ask.set_response_appearance("discard", Adw.ResponseAppearance.DESTRUCTIVE)
        ask.set_default_response("keep")
        ask.set_close_response("keep")
        ask.connect("response::keep", _weakly(self._keep))
        ask.connect("response::discard", _weakly(self._discard))
        ask.present(self)

    def _keep(self, _ask: Adw.AlertDialog, _response: str) -> None:
        if self.quit_on_close:
            self.quit_on_close = False

    def _discard(self, _ask: Adw.AlertDialog, _response: str) -> None:
        self.force_close()

    def _save(self, _button: Gtk.Button) -> None:
        profile = self._current_profile()
        if profile is None:
            self._banner.set_revealed(True)
            self._name.grab_focus()
            return
        # Nothing changes while the theme is written, so what is saved is what shows.
        self._saving = True
        self._content.set_sensitive(False)
        self._on_save(profile, _weakly(self._saved))

    def _saved(self, failure: Exception | None) -> None:
        self._saving = False
        if failure is None:
            self.force_close()
            return
        self._content.set_sensitive(True)
        # The alert gives focus back to Save when it closes.
        self._save_button.grab_focus()
        alert = Adw.AlertDialog(
            heading=_("The theme could not be saved"),
            body=_("Your changes are still in the editor. Reason: {detail}").format(
                detail=reason(failure)
            ),
        )
        alert.add_response("close", _("Close"))
        alert.present(self)
