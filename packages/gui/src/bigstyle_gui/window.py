"""The main window: four pages beside a sidebar; every change reaches the desktop."""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from bigstyle.appearance import (
    Appearance,
    ProfileEntry,
    all_profile_entries,
    entry_for,
    read_appearance,
    toolkit_font,
    with_chosen_accent,
    with_theme,
)
from bigstyle.depth import DepthPreferences
from bigstyle.icons import installed_icon_sets
from bigstyle.model import AppearanceProfile, ColorRole, ThemeVariant
from bigstyle.operations import apply_style, wanted_flatpak_access
from bigstyle.presets import with_accent, with_intensity
from bigstyle.profile_library import ProfileLibrary, load_profile_library, unique_profile_name
from bigstyle.storage import load_profile, save_profile
from bigstyle.transaction import ApplyState, UserPaths, status
from bigstyle.typography import Typography
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk

from bigstyle_gui.busy import BusyOverlay
from bigstyle_gui.cards import GallerySheet, ThemeCard, ThemeGallery
from bigstyle_gui.editor import ProfileEditor
from bigstyle_gui.failures import reason
from bigstyle_gui.i18n import _
from bigstyle_gui.icons_page import IconsPage
from bigstyle_gui.profile_state import save_theme
from bigstyle_gui.style_page import StylePage
from bigstyle_gui.text_page import TextPage
from bigstyle_gui.themes_page import ThemesPage, pairs
from bigstyle_gui.writes import BackgroundWrites

# A change is written once the person pauses this long, so a slider dragged
# across its range is one apply.
APPLY_DELAY_MS = 400
# The narrowest every page fits in at the default text size: a theme's light
# and dark thumbnails side by side, inside the page margins. The sidebar folds
# away below this plus its own width.
MIN_WIDTH = 482
SIDEBAR_WIDTH = 220
# The default themes, which the gallery marks.
DEFAULT_THEMES = (
    AppearanceProfile.defaults(ThemeVariant.LIGHT).name,
    AppearanceProfile.defaults(ThemeVariant.DARK).name,
)


class BigStyleWindow(Adw.ApplicationWindow):
    """Choose a theme and the settings around it; each change is applied as made."""

    def __init__(self, application: Adw.Application) -> None:
        super().__init__(application=application, title="BigStyle")
        self._application = application
        width, height = 1240, 820
        monitor = self.get_display().get_monitors().get_item(0)
        if isinstance(monitor, Gdk.Monitor):
            # A window taller than the screen opens with its bottom cut off.
            area = monitor.get_geometry()
            width, height = min(width, area.width * 9 // 10), min(height, area.height * 9 // 10)
        self.set_default_size(width, height)
        self.set_size_request(MIN_WIDTH, 480)
        self._paths = UserPaths.from_environment()
        self._late_user_css = self._late_user_css_provider()
        errors: list[str] = []
        self._library = self._load_library(errors)
        applied = self._read_desktop(errors)
        # What the desktop wears; None after an apply that failed, which may
        # have published part of its draft, so the next choice is written.
        self._applied: Appearance | None = applied
        self._draft = replace(applied, flatpak=wanted_flatpak_access(self._paths, applied.flatpak))
        self._retry: Appearance | None = None
        self._writes = BackgroundWrites(self._writes_settled)
        # An apply is being written.
        self._working = False
        self._pending = 0
        self._closing = False
        self._hinted = False
        self._status = ApplyState.NOT_APPLIED
        self._gallery_key: object = None
        # The library entry of the theme worn, looked up once per theme and library.
        self._entry_key: object = None
        self._entry: ProfileEntry | None = None
        self._cards: list[ThemeCard] = []
        self._builtin_cards: list[ThemeCard] = []
        self._build()
        self._add_actions()
        self.connect("close-request", self._on_close_request)
        self._status = status(self._paths)
        self._show()
        if errors:
            self._show_banner("\n".join(errors))
        # Flatpak access that is wanted by default but not granted yet is
        # applied at once, where a style is already in place and every part of
        # it was read: an apply writes the defaults over a part that was not.
        if not errors and self._draft != self._applied and self._status is ApplyState.APPLIED:
            self._apply(self._draft)

    def _late_user_css_provider(self) -> Gtk.CssProvider | None:
        """The provider a first apply loads gtk.css into, when none exists at start.

        GTK reads gtk.css once at startup and later only parses the copy it
        holds again, so a first apply has to reach this window by hand.
        """
        user_css = self._paths.config_home / "gtk-4.0" / "gtk.css"
        if user_css.exists():
            return None
        provider = Gtk.CssProvider()
        # The sheet answers both schemes, so the provider reads the window's.
        settings = Gtk.Settings.get_for_display(self.get_display())
        for setting, preference in (
            ("gtk-interface-color-scheme", "prefers-color-scheme"),
            ("gtk-interface-contrast", "prefers-contrast"),
        ):
            settings.bind_property(setting, provider, preference, GObject.BindingFlags.SYNC_CREATE)
        Gtk.StyleContext.add_provider_for_display(
            self.get_display(), provider, Gtk.STYLE_PROVIDER_PRIORITY_USER
        )
        return provider

    def _load_library(self, errors: list[str]) -> ProfileLibrary:
        try:
            return load_profile_library(self._paths.profile_library)
        except (OSError, ValueError) as error:
            errors.append(
                _("Your themes could not be loaded: {detail}").format(
                    detail=reason(error, theme_file=True)
                )
            )
            return ProfileLibrary()

    def _read_desktop(self, errors: list[str]) -> Appearance:
        """Read what the desktop wears now; unreadable parts take their defaults."""
        settings = Gtk.Settings.get_default()
        appearance, problems = read_appearance(
            self._paths,
            self._library.profiles,
            dark=Adw.StyleManager.get_default().get_dark(),
            font=toolkit_font(settings.props.gtk_font_name or "") if settings is not None else None,
            icon_theme=(settings.props.gtk_icon_theme_name or "") if settings is not None else "",
        )
        messages = {
            "theme": _("The theme in use could not be read: {detail}"),
            "depth": _(
                "The finish, sidebar and window button settings could not be read: {detail}"
            ),
            "fonts": _("The current fonts could not be read: {detail}"),
            "flatpak": _("The Flatpak permissions could not be read: {detail}"),
            "icons": _("The current icon set could not be read: {detail}"),
        }
        errors += [
            messages[part].format(detail=reason(error, theme_file=part == "theme"))
            for part, error in problems.items()
        ]
        return appearance

    # Building.

    def _build(self) -> None:
        self._build_pages()
        sidebar = Adw.ToolbarView(content=Gtk.ScrolledWindow(child=self._nav, vexpand=True))
        sidebar.add_top_bar(Adw.HeaderBar(title_widget=Adw.WindowTitle(title="BigStyle")))
        content = self._build_content()

        self._content_page = Adw.NavigationPage(title=_("Themes"), child=content)
        self._split = Adw.NavigationSplitView(
            sidebar=Adw.NavigationPage(title="BigStyle", child=sidebar),
            content=self._content_page,
            min_sidebar_width=SIDEBAR_WIDTH,
            max_sidebar_width=260,
        )
        # While the desktop is rewritten the window waits under a shade, so a
        # second choice cannot land in the middle of the first.
        self._busy = BusyOverlay(self._split)
        self.set_content(self._busy)
        narrow = Adw.Breakpoint.new(
            Adw.BreakpointCondition.parse(f"max-width: {MIN_WIDTH + SIDEBAR_WIDTH}px")
        )
        narrow.add_setter(self._split, "collapsed", True)
        self.add_breakpoint(narrow)
        self._nav.select_row(self._nav.get_row_at_index(0))

    def _build_pages(self) -> None:
        self._gallery, self._own_gallery = (
            ThemeGallery(
                min_children_per_line=1,
                max_children_per_line=2,
                column_spacing=28,
                row_spacing=24,
            )
            for _gallery in range(2)
        )
        self._own_gallery.set_visible(False)
        self._gallery_sheet = GallerySheet(self.get_display())
        self._themes = ThemesPage(
            self._update,
            lambda: self._library.profiles,
            choose_accent=self._on_accent,
            gallery=self._gallery,
            own_themes=self._own_gallery,
            create=lambda: self._edit_colors(copy=True),
            import_theme=self._on_import,
            export_theme=self._on_export,
        )
        self._style = StylePage(self._update, self._paths, self._show_banner, self._writes)
        self._text = TextPage(self._update)
        self._icons = IconsPage(self._update, installed_icon_sets())
        pages = (
            ("themes", _("Themes"), "preferences-desktop-appearance-symbolic", self._themes),
            ("style", _("Style"), "applications-graphics-symbolic", self._style),
            ("text", _("Text"), "font-x-generic-symbolic", self._text),
            ("icons", _("Icons"), "view-grid-symbolic", self._icons),
        )
        # Each page asks for its own width, not the widest page's.
        self._stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.NONE, hhomogeneous=False)
        # Selection follows focus, so Tab leaves the list instead of walking
        # its rows and switching the page at each one.
        self._nav = Gtk.ListBox(
            css_classes=["navigation-sidebar"], tab_behavior=Gtk.ListTabBehavior.ITEM
        )
        self._page_names: list[tuple[str, str]] = []
        for name, title, icon, page in pages:
            self._stack.add_named(page.widget, name)
            line = Gtk.Box(spacing=12)
            line.append(Gtk.Image(icon_name=icon))
            line.append(Gtk.Label(label=title, xalign=0))
            row = Gtk.ListBoxRow(child=line)
            row.update_property([Gtk.AccessibleProperty.LABEL], [title])
            self._nav.append(row)
            self._page_names.append((name, title))
        self._nav.connect("row-selected", self._on_page)
        # In the folded layout the page just left keeps its row selected, so
        # picking that row again selects nothing and only activates it.
        self._nav.connect("row-activated", lambda *_args: self._split.set_show_content(True))

    def _build_content(self) -> Adw.ToolbarView:
        # The page names itself at the start of the bar, level with the
        # window controls, so the page's content starts at the top.
        self._title = Gtk.Label(css_classes=["title-2", "page-title"])
        header = Adw.HeaderBar(show_title=False, css_classes=["flat"])
        header.pack_start(self._title)
        menu_button = Gtk.MenuButton(
            icon_name="open-menu-symbolic", menu_model=self._menu(), primary=True
        )
        menu_button.set_tooltip_text(_("Main Menu"))
        menu_button.update_property([Gtk.AccessibleProperty.LABEL], [_("Main Menu")])
        header.pack_end(menu_button)
        # Titles carry error text and theme names, never markup.
        self._banner = Adw.Banner(use_markup=False)
        self._banner.connect("button-clicked", self._on_banner_button)
        self._banner_action: str | None = None
        # The work whose failure the banner reports, hidden once that work succeeds.
        self._banner_about: str | None = None
        self._exported: Gio.File | None = None
        content = Adw.ToolbarView(content=self._stack)
        content.add_top_bar(header)
        content.add_top_bar(self._banner)
        return content

    def _on_page(self, _listbox: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row is None:
            return
        name, title = self._page_names[row.get_index()]
        self._stack.set_visible_child_name(name)
        self._content_page.set_title(title)
        self._title.set_label(title)
        self._split.set_show_content(True)

    def _menu(self) -> Gio.Menu:
        menu = Gio.Menu()
        defaults = Gio.Menu()
        defaults.append(_("Restore Everything to the Default…"), "win.restore-defaults")
        menu.append_section(None, defaults)
        about = Gio.Menu()
        about.append(_("Keyboard Shortcuts"), "win.show-help-overlay")
        about.append(_("About BigStyle"), "win.about")
        menu.append_section(None, about)
        return menu

    def _add_actions(self) -> None:
        for name, callback, accels in (
            ("edit", lambda: self._edit_colors(copy=False), ["<Control>e"]),
            ("create", lambda: self._edit_colors(copy=True), ["<Control>n"]),
            ("import", self._on_import, ["<Control>o"]),
            ("export", self._on_export, ["<Control>s"]),
            ("restore-defaults", self._ask_restore_defaults, []),
            ("show-help-overlay", self._show_shortcuts, ["<Control>question"]),
            ("about", self._on_about, []),
        ):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _action, _parameter, run=callback: run())
            self.add_action(action)
            if accels:
                self._application.set_accels_for_action(f"win.{name}", accels)
        edit = self.lookup_action("edit")
        assert isinstance(edit, Gio.SimpleAction)
        self._edit_action = edit

    # The draft.

    def _update(self, change: Callable[[Appearance], Appearance]) -> None:
        self._draft = change(self._draft)
        if self._pending:
            GLib.source_remove(self._pending)
        self._pending = GLib.timeout_add(APPLY_DELAY_MS, self._apply_draft)
        self._show()

    def _show(self) -> None:
        """Show the draft everywhere; the one path every change takes."""
        draft = self._draft
        if not self._cards:
            self._fill_galleries()
        entry = self._current_entry()
        own_accent = (entry.profile if entry is not None else draft.profile).color(
            ColorRole.ACCENT_BG
        )
        self._themes.show(draft, own_accent)
        # Only a theme the person made is changed in place; Create copies the others.
        self._edit_action.set_enabled(entry is not None and not entry.is_builtin)
        self._style.show(draft)
        self._text.show(draft)
        self._icons.show(draft, self.get_scale_factor())
        self._show_gallery(draft)
        self._show_actions()

    def _show_gallery(self, draft: Appearance) -> None:
        """Paint every thumbnail with the person's accent and intensity."""
        key = (draft.accent, draft.depth)
        if key != self._gallery_key:
            self._gallery_key = key

            def look(profile: AppearanceProfile) -> AppearanceProfile:
                profile = with_intensity(profile, draft.depth.intensity(profile.variant))
                if draft.accent is not None:
                    profile = with_accent(profile, draft.accent)
                return profile

            self._gallery_sheet.paint(self._cards, draft.depth, look)
        for card in self._cards:
            card.show_state(
                selected=card.entry.profile.name == draft.profile.name
                and card.entry.profile.variant is draft.profile.variant
            )

    def _fill_galleries(self) -> None:
        """Build a card for every theme in the library, light and dark side by side.

        The built-in themes never change, so their cards are built once.
        """
        self._gallery_key = None
        self._cards = list(self._builtin_cards)
        entries = all_profile_entries(self._library.profiles)
        galleries = [(self._own_gallery, False)]
        if not self._builtin_cards:
            galleries.insert(0, (self._gallery, True))
        for gallery, builtin in galleries:
            gallery.remove_all()
            chosen = tuple(entry for entry in entries if entry.is_builtin is builtin)
            for light, dark in pairs(chosen):
                family = Gtk.Box(spacing=12, homogeneous=True, css_classes=["theme-family"])
                for entry in (light, dark):
                    if entry is None:
                        family.append(Gtk.Box())
                        continue
                    card = ThemeCard(
                        entry,
                        self._draft.depth,
                        self._on_theme,
                        default=entry.is_builtin and entry.profile.name in DEFAULT_THEMES,
                    )
                    family.append(card)
                    self._cards.append(card)
                gallery.add(family)
            gallery.set_visible(builtin or bool(chosen))
        self._builtin_cards = [card for card in self._cards if card.entry.is_builtin]

    def _on_theme(self, entry: ProfileEntry) -> None:
        self._update(lambda draft: with_theme(draft, entry))

    def _on_accent(self, accent: str | None) -> None:
        """Lay an accent over the theme, or give the theme its own back."""
        self._update(lambda draft: with_chosen_accent(draft, accent, self._library.profiles))

    def _show_actions(self) -> None:
        self._busy.set_busy(self._working)

    # Applying.

    def _apply_draft(self) -> bool:
        self._pending = 0
        if not self._working and self._draft != self._applied:
            self._apply(self._draft)
        self._show_actions()
        return GLib.SOURCE_REMOVE

    def _apply(self, draft: Appearance) -> None:
        """Write `draft` to the desktop."""
        self._working = True
        self._retry = None
        self._show_actions()

        self._writes.start(
            "bigstyle-apply",
            lambda: apply_style(
                self._paths,
                draft.profile,
                depth=draft.depth,
                typography=draft.typography,
                icon_set=draft.icon_set or None,
                flatpak=draft.flatpak,
            ),
            lambda _result: self._applied_ok(draft),
            lambda error: self._apply_failed(draft, error),
        )

    def _applied_ok(self, draft: Appearance) -> None:
        # GTK parses the user stylesheet again when a preference its media
        # queries read changes; reduced motion is the one that shows nothing.
        settings = Gtk.Settings.get_for_display(self.get_display())
        reduced_motion = "gtk-interface-reduced-motion"
        settings.set_property(reduced_motion, 0 if settings.get_property(reduced_motion) else 1)
        settings.reset_property(reduced_motion)
        if self._late_user_css is not None:
            self._late_user_css.load_from_path(str(self._paths.config_home / "gtk-4.0" / "gtk.css"))
        self._working = False
        self._applied = draft
        self._status = status(self._paths)
        self._succeeded("apply")
        if not self._hinted:
            self._hinted = True
            self._show_banner(
                _(
                    "Some programs that were already open change only when you open them "
                    "again. Nothing is lost."
                ),
                _("Got It"),
                "dismiss",
            )
        self._settle()

    def _apply_failed(self, draft: Appearance, error: Exception) -> None:
        self._working = False
        self._applied = None
        self._retry = draft
        self._status = status(self._paths)
        self._show_banner(
            _("The style could not be applied: {detail}").format(detail=reason(error)),
            _("Try Again"),
            "retry",
            about="apply",
        )
        self._settle(retry=False)

    def _settle(self, *, retry: bool = True) -> None:
        """Catch up with changes made while applying."""
        self._show()
        if retry and not self._pending and self._draft != self._applied:
            self._apply(self._draft)

    def _show_banner(
        self,
        title: str,
        button: str | None = None,
        action: str = "dismiss",
        *,
        about: str | None = None,
    ) -> None:
        self._banner.set_title(title)
        self._banner.set_button_label(button or _("Dismiss"))
        self._banner_action = action
        self._banner_about = about
        self._banner.set_revealed(True)

    def _succeeded(self, work: str) -> None:
        """Hide the banner when it reports a failure of `work`, which has now succeeded."""
        if self._banner.get_revealed() and self._banner_about == work:
            self._banner.set_revealed(False)

    def _on_banner_button(self, _banner: Adw.Banner) -> None:
        self._banner.set_revealed(False)
        if self._banner_action == "retry" and self._retry is not None and not self._working:
            self._apply(self._retry)
        elif self._banner_action == "show-file" and self._exported is not None:
            Gtk.FileLauncher(file=self._exported).open_containing_folder(self, None, None)

    # Themes.

    def _current_entry(self) -> ProfileEntry | None:
        """The entry the worn theme comes from; a slider dragged changes neither key."""
        profile = self._draft.profile
        key = (profile.name, profile.variant, self._library)
        if key != self._entry_key:
            self._entry_key = key
            self._entry = entry_for(profile, self._library.profiles)
        return self._entry

    def _names(self) -> tuple[str, ...]:
        return tuple(entry.profile.name for entry in all_profile_entries(self._library.profiles))

    def _edit_colors(self, *, copy: bool) -> None:
        """Edit the theme in place, or a copy when it is built in or asked for."""
        entry = self._current_entry()
        profile = self._draft.profile
        original = None if entry is None or entry.is_builtin or copy else profile.name

        def save(edited: AppearanceProfile, finished: Callable[[Exception | None], None]) -> None:
            self._save_theme(original, edited, finished)

        if original is None:
            # A built-in theme is never changed in place: the editor says so.
            editor = ProfileEditor.copying(profile, self._names(), save, self._draft.depth)
        else:
            editor = ProfileEditor(profile, save, self._draft.depth)
        editor.present(self)

    def _save_theme(
        self,
        original: str | None,
        profile: AppearanceProfile,
        finished: Callable[[Exception | None], None],
    ) -> None:
        """Save off the main loop, where waiting for another writer's lock freezes nothing;
        `finished` gets None once the theme is saved, or the error that kept it from being."""
        self._writes.start(
            "bigstyle-save",
            lambda: save_theme(self._paths, original, profile),
            lambda saved: self._theme_saved(*saved, finished),
            finished,
        )

    def _theme_saved(
        self,
        library: ProfileLibrary,
        profile: AppearanceProfile,
        _unpublished: Exception | None,
        unmoved: Exception | None,
        finished: Callable[[Exception | None], None],
    ) -> None:
        self._library = library
        # A library that cannot be published fails the apply that follows, whose
        # banner says so.
        if unmoved is not None:
            self._show_banner(
                _("The programs wearing this theme could not follow its new name: {detail}").format(
                    detail=reason(unmoved)
                )
            )
        self._cards.clear()
        # The saved theme owns the accent it was saved with.
        self._update(lambda draft: replace(draft, profile=profile, accent=None))
        finished(None)

    def _on_import(self) -> None:
        dialog = Gtk.FileDialog(title=_("Import a Theme"))
        dialog.open(self, None, self._import_chosen)

    def _import_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            path = dialog.open_finish(result).get_path()
        except GLib.Error:
            return
        if path is None:
            self._show_banner(_("Only local theme files can be imported."), about="import")
            return
        try:
            profile = load_profile(Path(path))
        except (OSError, ValueError) as error:
            self._show_banner(
                _("The theme could not be read: {detail}").format(
                    detail=reason(error, theme_file=True)
                ),
                about="import",
            )
            return
        profile = profile.with_changes(name=unique_profile_name(profile.name, self._names()))
        # The window wears the imported theme and lists it among the person's
        # own; a screen reader hears its name, which may have taken a number.
        self._save_theme(None, profile, lambda failure: self._imported(profile.name, failure))

    def _imported(self, name: str, failure: Exception | None) -> None:
        if failure is not None:
            self._show_banner(
                _("The theme could not be saved: {detail}").format(detail=reason(failure)),
                about="import",
            )
            return
        self._succeeded("import")
        self.announce(
            _("Imported {name}").format(name=name), Gtk.AccessibleAnnouncementPriority.MEDIUM
        )

    def _on_export(self) -> None:
        dialog = Gtk.FileDialog(title=_("Export the Theme"))
        dialog.set_initial_name(f"{self._draft.profile.name}.json")
        dialog.save(self, None, self._export_chosen)

    def _export_chosen(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            file = dialog.save_finish(result)
        except GLib.Error:
            return
        path = file.get_path()
        if path is None:
            self._show_banner(_("Only local files can be used for export."))
            return
        try:
            save_profile(Path(path), self._draft.profile)
        except (OSError, ValueError) as error:
            self._show_banner(
                _("The theme could not be exported: {detail}").format(detail=reason(error))
            )
            return
        self._exported = file
        self._show_banner(_("Theme exported"), _("Show File"), "show-file")

    def _ask_restore_defaults(self) -> None:
        dialog = Adw.AlertDialog(
            heading=_("Restore Everything to the Default?"),
            body=_(
                "The theme, accent color and intensity, the settings on Style and Text, and "
                "Flatpak use go back to how they come in BigLinux. These stay as they are: "
                "the icon set, light or dark, Blur, the outline's line and glow, and the "
                "shadows. The themes you made stay saved."
            ),
        )
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("restore", _("Restore"))
        dialog.set_response_appearance("restore", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect(
            "response",
            lambda _dialog, response: (
                self._on_restore_defaults() if response == "restore" else None
            ),
        )
        dialog.present(self)

    def _on_restore_defaults(self) -> None:
        # The icon set stays: BigStyle ships no default for it. Blur and the
        # outline's line, glow and shadows are the compositor's, outside the draft,
        # as are the Flatpak paths the person refused.
        self._update(
            lambda draft: Appearance(
                AppearanceProfile.defaults(draft.profile.variant),
                DepthPreferences.defaults(),
                Typography.defaults(),
                draft.flatpak.switched(True),
                draft.icon_set,
            )
        )

    # Window.

    def _write_waiting(self) -> None:
        """Write now the change the apply delay still holds back."""
        if self._pending:
            GLib.source_remove(self._pending)
            self._pending = 0
            if not self._working and self._draft != self._applied:
                self._apply(self._draft)

    def _on_close_request(self, _window: Adw.ApplicationWindow) -> bool:
        """Write a change still waiting, then close once nothing is being written."""
        self._write_waiting()
        if not self._writes.busy:
            self._style.stop_following()
            return False
        self._closing = True
        self.set_visible(False)
        return True

    def _writes_settled(self) -> None:
        if not self._closing:
            return
        # A theme saved while closing is put on, as it is when the window stays.
        self._write_waiting()
        if not self._writes.busy:
            self._style.stop_following()
            self.destroy()

    def _show_shortcuts(self) -> None:
        dialog = Adw.ShortcutsDialog()
        section = Adw.ShortcutsSection(title=_("General"))
        for title, accelerator in (
            (_("Edit the Theme You Made That Is in Use"), "<Control>e"),
            (_("Create a Theme From the Current One"), "<Control>n"),
            (_("Import a Theme"), "<Control>o"),
            (_("Export the Current Theme"), "<Control>s"),
            (_("Keyboard Shortcuts"), "<Control>question"),
            (_("Quit"), "<Control>q"),
        ):
            section.add(Adw.ShortcutsItem(title=title, accelerator=accelerator))
        dialog.add(section)
        dialog.present(self)

    def _on_about(self) -> None:
        # Imported here: the metadata machinery costs startup a dozen milliseconds.
        from importlib.metadata import PackageNotFoundError, version

        try:
            shown = version("bigstyle-gui")
        except PackageNotFoundError:
            # Run from a checkout: no installed version to name.
            shown = ""
        Adw.AboutDialog(
            application_name="BigStyle",
            application_icon="com.biglinux.BigStyle",
            developer_name="BigLinux Team",
            version=shown,
            comments=_("One appearance for GTK and Qt applications."),
            website="https://github.com/biglinux/bigstyle",
            issue_url="https://github.com/biglinux/bigstyle/issues",
            license_type=Gtk.License.GPL_3_0,
            translator_credits=_("translator-credits"),
        ).present(self)
