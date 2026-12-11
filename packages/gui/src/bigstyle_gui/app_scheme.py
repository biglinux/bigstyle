"""A palette for one program: the window a program opens to wear a theme of its own.

`bigstyle-gui --app bigterminal --app-name Terminal` shows the system choice
and every palette in the library, the person's own themes included; a click
saves the choice at once, and the program, which watches the choice file,
repaints its windows without a restart. Nothing else about the desktop changes.

Themes are made here too: "Create theme" opens BigStyle's editor on a copy of
what the program wears; the new theme joins the library, where every program
can pick it, and is put on this one. `--new` opens the editor
straight away, for a program whose own menu offers "Custom colors".
"""

from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from bigstyle.app_schemes import load_app_schemes, set_app_scheme
from bigstyle.appearance import ProfileEntry
from bigstyle.depth import DepthPreferences, load_depth_preferences
from bigstyle.model import AppearanceProfile, ThemeVariant
from bigstyle.presets import counterpart
from bigstyle.profile_library import ProfileLibrary, load_profile_library
from bigstyle.schemes import Scheme, library
from bigstyle.storage import load_profile
from bigstyle.transaction import UserPaths
from gi.repository import Adw, Gtk

from bigstyle_gui.busy import BusyOverlay
from bigstyle_gui.cards import GallerySheet, ThemeCard, ThemeGallery
from bigstyle_gui.editor import ProfileEditor
from bigstyle_gui.failures import reason
from bigstyle_gui.i18n import _
from bigstyle_gui.profile_state import save_theme
from bigstyle_gui.writes import BackgroundWrites


def _is_own(scheme: Scheme) -> bool:
    return scheme.id.startswith("user-")


class AppSchemeWindow(Adw.ApplicationWindow):
    """Choose the palette one program wears, or send it back to the system."""

    def __init__(
        self, application: Adw.Application, app: str, app_name: str, create: bool = False
    ) -> None:
        super().__init__(application=application, default_width=760, default_height=640)
        self._paths = UserPaths.from_environment()
        self._app = app
        self.set_title(_("Theme for {name}").format(name=app_name))
        try:
            self._depth = load_depth_preferences(self._paths.depth_preferences)
        except OSError, ValueError:
            self._depth = DepthPreferences.defaults()
        unread = None
        try:
            self._library = load_profile_library(self._paths.profile_library)
        except (OSError, ValueError) as error:
            self._library = ProfileLibrary()
            unread = _("Your themes could not be loaded: {detail}").format(
                detail=reason(error, theme_file=True)
            )
        self._current = load_app_schemes(self._paths).get(app)
        # Off the main loop: a write waits for the lock while an apply or a
        # library publish holds it.
        self._writes = BackgroundWrites(self._writes_settled)
        self._closing = False
        self.connect("close-request", self._on_close_request)

        page = self._build_page(app_name)
        header = self._build_header()

        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scroller.set_child(Adw.Clamp(child=page, maximum_size=900))
        view = Adw.ToolbarView()
        view.add_top_bar(header)
        # The title carries error text, never markup.
        banner = Adw.Banner(
            title=unread or "",
            button_label=_("Dismiss"),
            revealed=unread is not None,
            use_markup=False,
        )
        banner.connect("button-clicked", lambda banner: banner.set_revealed(False))
        view.add_top_bar(banner)
        view.set_content(scroller)
        # A choice waits for the writer lock while the main window applies.
        # The choices hold still meanwhile, so what shows is what is saved.
        self._busy = BusyOverlay(view, held=(self._system, self._sections))
        self.set_content(self._busy)
        if create:
            # A dialog needs a mapped parent to sit on.
            self._opening = self.connect("map", self._create_on_map)

    def _build_page(self, app_name: str) -> Gtk.Box:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        for setter in (page.set_margin_top, page.set_margin_bottom):
            setter(18)
        for setter in (page.set_margin_start, page.set_margin_end):
            setter(18)
        intro = Gtk.Label(
            label=_(
                "{name} can wear a palette of its own. The rest of the desktop keeps "
                "the style it has."
            ).format(name=app_name),
            wrap=True,
            xalign=0,
        )
        page.append(intro)
        self._system = Gtk.CheckButton(label=_("Same as the system"))
        self._system.set_active(self._current is None)
        self._system.connect("toggled", self._on_system_toggled)
        page.append(self._system)
        self._sections = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        page.append(self._sections)
        self._cards: list[tuple[str, ThemeCard]] = []
        self._gallery_sheet = GallerySheet(self.get_display())
        self._fill()
        return page

    def _build_header(self) -> Adw.HeaderBar:
        header = Adw.HeaderBar()
        create_button = Gtk.Button(label=_("Create theme…"))
        create_button.set_tooltip_text(_("Make a new theme from the one in use"))
        create_button.connect("clicked", lambda _button: self._create())
        header.pack_start(create_button)
        self._edit_button = Gtk.Button(label=_("Edit theme…"))
        self._edit_button.set_tooltip_text(_("Change the theme you made that is in use"))
        self._edit_button.connect("clicked", lambda _button: self._edit())
        header.pack_start(self._edit_button)
        self._refresh_edit_button()
        return header

    def _create_on_map(self, _window: Gtk.Window) -> None:
        self.disconnect(self._opening)
        # The editor gives focus back to what held it when it opened.
        self._focus_choice(self._current)
        self._create()

    def _focus_choice(self, identifier: str | None) -> None:
        """Focus the card of `identifier`, or the system choice when it has none."""
        card = next((card for card_id, card in self._cards if card_id == identifier), None)
        (card or self._system).grab_focus()

    def _schemes(self) -> tuple[Scheme, ...]:
        return library(self._library.profiles)

    def _fill(self) -> None:
        while (child := self._sections.get_first_child()) is not None:
            self._sections.remove(child)
        self._cards.clear()
        schemes = self._schemes()
        for variant, heading in (
            (ThemeVariant.LIGHT, _("Light")),
            (ThemeVariant.DARK, _("Dark")),
        ):
            title = Gtk.Label(label=heading, xalign=0)
            title.add_css_class("heading")
            self._sections.append(title)
            grid = ThemeGallery(
                min_children_per_line=2,
                max_children_per_line=5,
                column_spacing=12,
                row_spacing=12,
            )
            for scheme in schemes:
                if scheme.profile.variant is not variant:
                    continue
                card = ThemeCard(
                    ProfileEntry(scheme.profile, is_builtin=not _is_own(scheme)),
                    self._depth,
                    self._choose(scheme.id),
                )
                card.show_state(selected=scheme.id == self._current)
                self._cards.append((scheme.id, card))
                grid.add(card)
            self._sections.append(grid)
        self._gallery_sheet.paint((card for _id, card in self._cards), self._depth)

    def _current_scheme(self) -> Scheme | None:
        return next((scheme for scheme in self._schemes() if scheme.id == self._current), None)

    def _refresh_edit_button(self) -> None:
        scheme = self._current_scheme()
        self._edit_button.set_visible(scheme is not None and _is_own(scheme))

    def _choose(self, identifier: str) -> Callable[[ProfileEntry], None]:
        def chosen(_entry: ProfileEntry) -> None:
            self._save(identifier)

        return chosen

    def _on_system_toggled(self, button: Gtk.CheckButton) -> None:
        if not button.get_active():
            # Leaving the system is choosing a palette; until one is, the program follows it.
            if self._current is None:
                self._set_system(True)
        else:
            self._save(None)

    def _set_system(self, active: bool) -> None:
        self._system.handler_block_by_func(self._on_system_toggled)
        self._system.set_active(active)
        self._system.handler_unblock_by_func(self._on_system_toggled)

    def _report(self, heading: str, detail: str) -> None:
        dialog = Adw.AlertDialog(heading=heading, body=detail)
        dialog.add_response("close", _("Close"))
        dialog.present(self)

    def _on_close_request(self, _window: Gtk.Window) -> bool:
        """Close once nothing is being written."""
        if not self._writes.busy:
            return False
        self._closing = True
        self.set_visible(False)
        return True

    def _writes_settled(self) -> None:
        if self._closing:
            self.destroy()

    def _save(self, identifier: str | None) -> None:
        self._busy.set_busy(True)
        self._writes.start(
            "bigstyle-app-scheme",
            lambda: set_app_scheme(self._paths, self._app, identifier),
            lambda _schemes: self._saved(identifier),
            lambda error: self._save_failed(error, identifier),
        )

    def _saved(self, identifier: str | None) -> None:
        self._busy.set_busy(False)
        self._current = identifier
        for card_id, card in self._cards:
            card.show_state(selected=card_id == identifier)
        if identifier is not None and self._system.get_active():
            self._set_system(False)
        self._refresh_edit_button()

    def _save_failed(self, error: Exception, identifier: str | None) -> None:
        self._busy.set_busy(False)
        if identifier is None:
            self._set_system(False)
        self._report(_("The choice could not be saved"), reason(error))

    def _names(self) -> tuple[str, ...]:
        """Every theme name taken, so a new one never shadows another."""
        return tuple(scheme.profile.name for scheme in self._schemes())

    def _create(self) -> None:
        scheme = self._current_scheme()
        dark = Adw.StyleManager.get_default().get_dark()
        variant = ThemeVariant.DARK if dark else ThemeVariant.LIGHT
        unread = None
        try:
            source = scheme.profile if scheme else self._system_profile(variant)
        except (OSError, ValueError) as error:
            source = AppearanceProfile.defaults(variant)
            unread = reason(error, theme_file=True)
        ProfileEditor.copying(
            source,
            self._names(),
            lambda created, finished: self._keep(None, created, finished),
            self._depth,
        ).present(self)
        if unread is not None:
            # Above the editor, which starts from the default theme instead.
            self._report(_("The theme in use could not be read"), unread)

    def _system_profile(self, variant: ThemeVariant) -> AppearanceProfile:
        """The theme the desktop wears now in `variant`, the scheme it shows: the
        default theme when BigStyle has applied none."""
        try:
            profile = load_profile(self._paths.profile)
        except FileNotFoundError:
            return AppearanceProfile.defaults(variant)
        if profile.variant is variant:
            return profile
        # The other scheme answers as the desktop sheet does.
        return counterpart(profile, self._depth.light_intensity, self._depth.dark_intensity)

    def _edit(self) -> None:
        scheme = self._current_scheme()
        if scheme is None or not _is_own(scheme):
            return
        original = scheme.profile.name
        ProfileEditor(
            scheme.profile,
            lambda edited, finished: self._keep(original, edited, finished),
            self._depth,
        ).present(self)

    def _keep(
        self,
        original_name: str | None,
        profile: AppearanceProfile,
        finished: Callable[[Exception | None], None],
    ) -> None:
        """Save a theme made or changed here, and put it on this program;
        `finished` gets None once it is saved, or the error that kept it from being."""
        self._writes.start(
            "bigstyle-save",
            lambda: save_theme(self._paths, original_name, profile),
            lambda saved: self._kept(*saved, finished),
            finished,
        )

    def _kept(
        self,
        library: ProfileLibrary,
        profile: AppearanceProfile,
        unpublished: Exception | None,
        unmoved: Exception | None,
        finished: Callable[[Exception | None], None],
    ) -> None:
        self._library = library
        finished(None)
        if unpublished is not None:
            self._report(
                _("The theme was saved"),
                _("Programs cannot wear this theme yet: {detail}").format(
                    detail=reason(unpublished)
                ),
            )
        if unmoved is not None:
            self._report(
                _("The theme was saved"),
                _("The programs wearing this theme could not follow its new name: {detail}").format(
                    detail=reason(unmoved)
                ),
            )
        identifier = next(s.id for s in self._schemes() if s.profile.name == profile.name)
        self._fill()
        # The card that held focus went with the old cards.
        self._focus_choice(identifier)
        self._save(identifier)
