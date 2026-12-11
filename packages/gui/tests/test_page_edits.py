"""What the pages' controls write into the draft."""

import os
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import gi
import pytest
from bigstyle.depth import DepthPreferences, Layout, Look
from bigstyle.flatpak import MANAGED_PATHS, FlatpakAccess
from bigstyle.model import AppearanceProfile, ColorRole, SurfaceOpacity, ThemeVariant
from bigstyle.presets import Intensity
from bigstyle.tokens import scheme_shade
from bigstyle.transaction import UserPaths
from bigstyle.typography import FontRole, HintStyle, Typography

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from bigstyle.appearance import (  # noqa: E402
    Appearance,
    all_profile_entries,
    with_text_size,
    with_theme,
)
from bigstyle_gui.i18n import _  # noqa: E402
from bigstyle_gui.style_page import SAFE_TRANSPARENCY, StylePage  # noqa: E402
from bigstyle_gui.text_page import TextPage, _FontList  # noqa: E402
from bigstyle_gui.themes_page import ThemesPage  # noqa: E402
from bigstyle_gui.writes import BackgroundWrites  # noqa: E402
from gi.repository import Adw, Gdk, GLib, Gtk, Pango  # noqa: E402

pytestmark = pytest.mark.skipif(
    os.environ.get("BIGSTYLE_CONTRACT_DISPLAY") != "1",
    reason="set BIGSTYLE_CONTRACT_DISPLAY=1 under a dedicated display",
)


def _draft(
    opacity: SurfaceOpacity | None = None, depth: DepthPreferences | None = None
) -> Appearance:
    return Appearance(
        profile=AppearanceProfile.defaults(ThemeVariant.LIGHT).with_changes(
            surface_opacity=opacity or SurfaceOpacity()
        ),
        depth=depth or DepthPreferences.defaults(),
        typography=Typography.defaults(),
        flatpak=FlatpakAccess(),
        icon_set="",
    )


_STYLE_PAGES: list[StylePage] = []


def _style(edits: list, home: Path) -> StylePage:
    paths = UserPaths(home / "config", home / "data", home / "state")
    page = StylePage(edits.append, paths, lambda _message: None, BackgroundWrites(lambda: None))
    _STYLE_PAGES.append(page)
    return page


@pytest.fixture(autouse=True)
def _quiet_style_pages():
    """Stop each test's pages following their files, so a late event lands in no other test."""
    yield
    while _STYLE_PAGES:
        _STYLE_PAGES.pop().stop_following()
    context = GLib.MainContext.default()
    while context.iteration(False):
        pass


def _themes(edits: list) -> ThemesPage:
    return ThemesPage(
        edits.append,
        lambda: (),
        choose_accent=lambda _accent: None,
        gallery=Gtk.Box(),
        own_themes=Gtk.Box(),
        create=lambda: None,
        import_theme=lambda: None,
        export_theme=lambda: None,
    )


def test_switching_off_caps_the_values(tmp_path: Path) -> None:
    Adw.init()
    shown = _draft(SurfaceOpacity(headerbar=60, sidebar=90, window=60))
    edits: list = []
    page = _style(edits, tmp_path)
    page.show(shown)
    assert page._more.get_active()

    page._more.set_active(False)

    capped = edits[-1](shown).profile.surface_opacity
    floor = 100 - SAFE_TRANSPARENCY
    assert capped == SurfaceOpacity(headerbar=floor, sidebar=90, window=floor)
    assert page._scales["headerbar"].get_adjustment().get_upper() == SAFE_TRANSPARENCY


def test_bars_stay_within_the_content(tmp_path: Path) -> None:
    """A bar lies on the content's plane: never more transparent than the content."""
    Adw.init()
    shown = _draft(SurfaceOpacity(headerbar=80, sidebar=85, window=80))
    edits: list = []
    page = _style(edits, tmp_path)
    page.show(shown)
    assert page._scales["sidebar"].get_fill_level() == 20
    page._scales["sidebar"].set_value(30)
    assert page._scales["sidebar"].get_value() == 20

    page._scales["window"].set_value(10)

    pulled = edits[-1](shown).profile.surface_opacity
    assert pulled == SurfaceOpacity(headerbar=90, sidebar=90, window=90)


def test_tiles_set_look_and_layout(tmp_path: Path) -> None:
    Adw.init()
    shown = _draft(depth=DepthPreferences(look=Look.SOFT))
    edits: list = []
    page = _style(edits, tmp_path)
    page.show(shown)

    page._looks.set_selected(0)
    assert edits[-1](shown).depth.look is Look.FLAT
    page._looks.set_selected(4)
    assert edits[-1](shown).depth.look is Look.GLAZED

    page._layouts.set_selected(2)
    assert edits[-1](shown).depth.layout is Layout.LAYERS


def test_restoring_one_group_leaves_the_others(tmp_path: Path) -> None:
    Adw.init()
    shown = _draft(SurfaceOpacity(sidebar=85)).profile.with_changes(corner_radius=0)
    draft = _draft(SurfaceOpacity(sidebar=85))
    draft = Appearance(shown, draft.depth, draft.typography, draft.flatpak, "")
    edits: list = []
    page = _style(edits, tmp_path)
    page.show(draft)
    assert page._corners_group.restore_button.get_visible()

    page._restore_corners()

    restored = edits[-1](draft).profile
    assert restored.corner_radius == AppearanceProfile.defaults(ThemeVariant.LIGHT).corner_radius
    assert restored.surface_opacity == SurfaceOpacity(sidebar=85)


def _until(done: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 5
    while not done():
        assert time.monotonic() < deadline, "timed out"
        GLib.MainContext.default().iteration(False)
        time.sleep(0.01)


def test_blur_row_is_compositors_switch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    Adw.init()
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "big-compositor:big")
    config = tmp_path / "config" / "big-compositor" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text("[effects]\nblur = true # mine\n")
    edits: list = []
    page = _style(edits, tmp_path)
    page.show(_draft())
    assert page._blur.get_active()

    page._blur.set_active(False)
    _until(lambda: config.read_text() == "[effects]\nblur = false # mine\n")

    # The compositor's own settings turn on "Reduce visual effects".
    config.write_text("[effects]\nblur = true\nreduced = true\n")
    _until(lambda: page._blur.get_subtitle() == _("Set by Reduce visual effects"))
    assert page._blur.get_active()
    assert not page._blur.get_sensitive()
    assert edits == []


def test_removed_folder_ends_following(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """GLib looks for a file in a missing folder every 4 seconds, idle or not."""
    Adw.init()
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "big-compositor:big")
    config = tmp_path / "config" / "big-compositor" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text("[decorations]\noutline_width = 7\n")
    page = _style([], tmp_path)
    page.show(_draft())
    assert page._monitors

    # Not one removal: the folder goes after the file has been seen gone.
    config.unlink()
    _until(lambda: page._line.get_value() == 0)
    config.parent.rmdir()

    _until(lambda: not page._monitors)


def test_blur_row_names_what_kwin_leaves(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """KWin blurs only what asks for it, and GTK 4 programs ask for nothing."""
    Adw.init()
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    page = _style([], tmp_path)
    page.show(_draft())

    assert page._blur.get_visible()
    assert page._blur.get_subtitle() == _(
        "Frosted glass behind the transparent parts of the desktop and of GTK 3 and Qt apps. "
        "KWin does not blur GTK 4 apps."
    )


def test_line_width_is_compositors_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    Adw.init()
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "big-compositor:big")
    config = tmp_path / "config" / "big-compositor" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text("[decorations]\noutline_width = 7 # mine\n")
    edits: list = []
    page = _style(edits, tmp_path)
    page.show(_draft())
    assert page._line.get_value() == 7 and page._colors_row.get_visible()

    page._line.set_value(0)
    _until(lambda: config.read_text() == "[decorations]\noutline_width = 0 # mine\n")
    assert not page._colors_row.get_visible()
    page._line.set_value(8)
    _until(lambda: "outline_width = 8 # mine" in config.read_text())
    assert page._border_group.restore_button.get_visible()
    assert edits == []


def test_glow_and_shadows_are_compositor_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Adw.init()
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "big-compositor:big")
    config = tmp_path / "config" / "big-compositor" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text("[decorations]\nshadow_size = 30 # mine\nshadow_strength_inactive = 100\n")
    edits: list = []
    page = _style(edits, tmp_path)
    page.show(_draft())
    assert page._shadows.get_visible() and page._border_group.get_visible()
    assert page._menu_shadow.get_value() == 14 and page._shade_theme.get_active()
    assert page._shadow.get_value() == 30 and page._same_shadow.get_active()
    assert not page._other_shadow_row.get_visible()
    assert not page._glow_size_row.get_visible() and not page._colors_row.get_visible()

    # The neon alone, without the line, in the line's color.
    page._glow.set_active(True)
    page._glow_size.set_value(20)
    page._strength.set_value(150)
    _until(lambda: "outline_glow_size = 20" in config.read_text())
    assert page._glow_size_row.get_visible() and page._colors_row.get_visible()
    text = config.read_text()
    assert "outline_glow = true" in text and "shadow_size = 30 # mine" in text
    assert "shadow_strength = 150" in text and "shadow_strength_inactive = 150" in text

    page._same_shadow.set_active(False)
    _until(lambda: "shadow_size_inactive = 30" in config.read_text())
    assert page._other_shadow_row.get_visible()
    page._other_shadow.set_value(6)
    _until(lambda: "shadow_size_inactive = 6" in config.read_text())
    assert page._shadows.restore_button.get_visible()

    page._menu_shadow.set_value(20)
    page._menu_strength.set_value(60)
    _until(lambda: "menu_shadow_strength = 60" in config.read_text())
    assert "menu_shadow_size = 20" in config.read_text()

    # A color set elsewhere shows on the custom swatch; the theme's takes it away.
    config.write_text(
        config.read_text().replace("[decorations]\n", '[decorations]\nshadow_color = "#3366ff"\n')
    )
    _until(lambda: page._shade_custom.get_active())
    page._shade_theme.set_active(True)
    _until(lambda: "shadow_color" not in config.read_text())

    page._restore_shadows()
    _until(lambda: "shadow_size_inactive" not in config.read_text())
    text = config.read_text()
    assert "shadow_size = 14 # mine" in text and "menu_shadow_size = 14" in text
    # libadwaita's windows behind are lighter than the one in use.
    assert "shadow_strength_inactive = 50" in text and not page._same_shadow.get_active()

    # The compositor's own settings turn on "Reduce visual effects".
    config.write_text(config.read_text() + "\n[effects]\nreduced = true\n")
    _until(lambda: page._glow.get_subtitle() == _("Set by Reduce visual effects"))
    assert not page._shadow_row.get_sensitive()
    assert edits == []


def test_restore_follows_what_can_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    Adw.init()
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "big-compositor:big")
    config = tmp_path / "config" / "big-compositor" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text("[decorations]\nshadow_size = 30\noutline_width = 4\n")
    page = _style([], tmp_path)
    page.show(_draft())
    shadows, outline = page._shadows.restore_button, page._border_group.restore_button
    assert shadows.get_visible() and shadows.get_sensitive()

    # Reduce visual effects holds the shadows; the outline's line stays the person's.
    config.write_text(config.read_text() + "\n[effects]\nreduced = true\n")
    _until(lambda: not page._shadow_row.get_sensitive())
    assert shadows.get_visible() and not shadows.get_sensitive()
    assert outline.get_visible() and outline.get_sensitive()

    # Nothing read, nothing to restore.
    config.write_text("[decorations]\nshadow_size = 30\nmenu_shadow_size = deep\n")
    _until(lambda: not page._line.get_sensitive())
    assert not shadows.get_visible() and not outline.get_visible()


def test_unread_line_names_its_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    Adw.init()
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "big-compositor:big")
    config = tmp_path / "config" / "big-compositor" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text("[decorations]\nmenu_shadow_size = deep\n")
    page = _style([], tmp_path)
    page.show(_draft())

    error = page._line_row.get_subtitle()
    assert str(config) in error and "menu_shadow_size" in error
    # The person can copy it into a report.
    assert page._line_row.get_subtitle_selectable() and page._line_row.get_sensitive()
    assert not page._line.get_sensitive()

    config.write_text("[decorations]\nmenu_shadow_size = 20\n")
    _until(page._line.get_sensitive)
    assert not page._line_row.get_subtitle_selectable()


def test_cancelled_color_shows_the_draft_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Adw.init()
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "big-compositor:big")
    config = tmp_path / "config" / "big-compositor" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text("[decorations]\nshadow_size = 20\n")
    offered: list[str] = []

    class Cancelled(Gtk.ColorDialog):
        def choose_rgba(self, _parent, initial, _cancellable, callback) -> None:
            offered.append(initial.to_string())
            callback(self, None)

        def choose_rgba_finish(self, _result) -> None:
            raise GLib.Error("dismissed")

    monkeypatch.setattr(Gtk, "ColorDialog", Cancelled)
    shown = _draft()
    edits: list = []
    page = _style(edits, tmp_path)
    page.show(shown)
    assert page._shade_theme.get_active()

    # A click on the custom swatch toggles it on before the chooser opens.
    page._shade_custom.set_active(True)
    page._shade_custom.emit("clicked")
    page.show(edits[-1](shown))

    shade = Gdk.RGBA()
    shade.parse(scheme_shade(shown.profile))
    assert offered == [shade.to_string()]
    assert page._shade_theme.get_active()
    assert config.read_text() == "[decorations]\nshadow_size = 20\n"


def test_glow_and_shadows_need_big_compositor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Adw.init()
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    page = _style([], tmp_path)
    page.show(_draft())

    assert not page._shadows.get_visible() and not page._border_group.get_visible()


class _Announcement:
    """A compositor that starts out not blurring and changes its word at each byte on `say`."""

    def __init__(self) -> None:
        self.blurs = False
        self._heard, self.say = os.pipe()

    def fileno(self) -> int:
        return self._heard

    def dispatch(self) -> None:
        os.read(self._heard, 1)
        self.blurs = not self.blurs

    def close(self) -> None:
        os.close(self._heard)
        os.close(self.say)


def test_unswitched_blur_row_shows_compositors_word(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Adw.init()
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "big-compositor:big")
    announcements: list[_Announcement] = []

    def follow() -> _Announcement:
        announcements.append(_Announcement())
        return announcements[-1]

    monkeypatch.setattr("bigstyle_gui.style_page.BlurAnnouncement", follow)
    config = tmp_path / "config" / "big-compositor" / "config.toml"
    config.parent.mkdir(parents=True)
    config.write_text('[keyboard]\nlayouts = ["br"]\n')
    page = _style([], tmp_path)
    page.show(_draft())

    assert not page._blur.get_active()
    os.write(announcements[0].say, b"!")
    _until(page._blur.get_active)
    assert config.read_text() == '[keyboard]\nlayouts = ["br"]\n'

    page._blur.set_active(False)
    _until(lambda: "blur = false" in config.read_text())
    assert len(announcements) == 1


def test_text_size_carries_monospace_font() -> None:
    Adw.init()
    shown = _draft()
    edits: list = []
    page = TextPage(edits.append)
    page.show(shown)

    page._sizes.set_selected(2)

    typography = edits[-1](shown).typography
    assert typography.interface.size == 14
    assert typography.face(FontRole.MENU).size == 14
    assert typography.monospace.size == shown.typography.monospace.size + 4


def test_size_tile_applies_after_between_size() -> None:
    Adw.init()
    shown = with_text_size(_draft(), 10.5)
    edits: list = []
    page = TextPage(edits.append)
    page.show(shown)
    assert not any(button.get_active() for button in page._sizes.buttons)

    page._sizes.buttons[0].set_active(True)

    assert edits[-1](shown).typography.interface.size == 10


def test_sharpness_sets_smoothing_and_hinting() -> None:
    Adw.init()
    shown = _draft()
    edits: list = []
    page = TextPage(edits.append)
    page.show(shown)

    page._sharpness.set_selected(3)
    assert edits[-1](shown).typography.rendering.antialias is False

    page._sharpness.set_selected(0)
    rendering = edits[-1](shown).typography.rendering
    assert (rendering.antialias, rendering.hint_style) == (True, HintStyle.NONE)


def test_intensity_reaches_its_scheme() -> None:
    Adw.init()
    shown = _draft()
    edits: list = []
    page = _themes(edits)
    page.show(shown, "#2c64d2")

    page._intensity[ThemeVariant.DARK].set_selected(2)

    edited = edits[-1](shown)
    assert edited.depth.dark_intensity is Intensity.STRONG
    assert edited.profile == shown.profile


def test_the_store_switch_grants_both_toolkits() -> None:
    Adw.init()
    shown = _draft()
    edits: list = []
    page = _themes(edits)
    page.show(shown, "#2c64d2")

    page._flatpak.set_active(True)

    assert edits[-1](shown).flatpak == FlatpakAccess(gtk_theme=True, qt_colors=True)


def test_the_store_switch_names_refused_paths() -> None:
    Adw.init()
    some = frozenset({"xdg-config/gtk-4.0", "xdg-config/kdeglobals"})
    shown = replace(_draft(), flatpak=FlatpakAccess(gtk_theme=True, qt_colors=True, refused=some))
    edits: list = []
    page = _themes(edits)
    page.show(shown, "#2c64d2")

    assert page._flatpak.get_active()
    assert page._flatpak.get_sensitive()
    assert "xdg-config/gtk-4.0, xdg-config/kdeglobals" in page._flatpak.get_subtitle()
    page._flatpak.set_active(False)
    assert edits[-1](shown).flatpak == FlatpakAccess(refused=some)

    # With every path the switch grants refused, it has nothing to turn on.
    page.show(replace(shown, flatpak=FlatpakAccess(refused=MANAGED_PATHS)), "#2c64d2")

    assert not page._flatpak.get_active()
    assert not page._flatpak.get_sensitive()


def test_terminal_font_offers_monospace_families(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    Adw.init()
    shown = _draft()
    page = TextPage(lambda _change: None)
    page.show(shown)
    opened: list[tuple[Gtk.FontDialog, object]] = []
    monkeypatch.setattr(
        Gtk.FontDialog,
        "choose_family",
        lambda dialog, _parent, initial, _cancellable, _done: opened.append((dialog, initial)),
    )

    page._mono._pick()

    [(dialog, initial)] = opened
    assert isinstance(initial, Pango.FontFamily)
    assert initial.get_name() == shown.typography.monospace.family
    families = page._mono.list.get_pango_context().get_font_map().list_families()
    shown_families = dialog.get_filter()
    assert shown_families is not None
    offered = {family.get_name() for family in families if shown_families.match(family)}
    assert shown.typography.monospace.family in offered
    assert "Noto Serif" not in offered
    assert "DejaVu Sans Mono" in offered
    # Fontconfig gives the color emoji family a monospace spacing.
    assert "Noto Color Emoji" in {family.get_name() for family in families if family.is_monospace()}
    assert "Noto Color Emoji" not in offered


@pytest.mark.parametrize("name", ["Adwaita Dark", "Big Escuro", "Nord"])
def test_default_outline_shows_as_accent(tmp_path: Path, name: str) -> None:
    Adw.init()
    entry = next(entry for entry in all_profile_entries(()) if entry.profile.name == name)
    shown = with_theme(_draft(), entry)
    highlight = shown.profile.color(ColorRole.HIGHLIGHT)
    assert shown.profile.window_border.color == highlight
    edits: list = []
    page = _style(edits, tmp_path)
    page.show(shown)

    assert page._border_accent.get_active()
    assert not page._border_custom.get_active()

    page._border_ink.set_active(True)
    page.show(edits[-1](shown))
    page._border_accent.set_active(True)

    assert edits[-1](shown).profile.window_border.color == highlight


def test_transparency_leaves_the_samples_sheets_alone(tmp_path: Path) -> None:
    Adw.init()
    page = _style([], tmp_path)
    page.show(_draft())
    loaded: list[str] = []
    for sample in (*page._look_samples, *page._corner_samples):
        # Each load restyles the whole display, at every step of a drag.
        sample._provider.load_from_string = loaded.append

    page.show(_draft(SurfaceOpacity(headerbar=85, sidebar=85, window=85)))

    assert loaded == []


def test_new_font_keeps_focus_under_dialog() -> None:
    """A family picked in the font dialog joins the list while the dialog is still up."""
    Adw.init()
    window = Gtk.Window()
    fonts = _FontList("Terminal font", ("Hack",), "sample", lambda _family: None, default="Hack")
    window.set_child(fonts.list)
    window.present()
    fonts.show("Hack")
    _until(lambda: fonts._other.get_mapped())
    fonts._other.grab_focus()
    dialog = Gtk.Window(transient_for=window, modal=True)
    dialog.present()
    _until(lambda: dialog.is_active())

    fonts.show("DejaVu Sans Mono")
    dialog.destroy()
    _until(lambda: window.is_active())

    assert fonts._other.has_focus()
    window.destroy()
