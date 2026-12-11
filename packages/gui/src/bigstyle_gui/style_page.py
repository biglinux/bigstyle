"""The Style page: finish, layout, window buttons, corners, transparency, outline and shadows."""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from bigstyle.appearance import CORNER_STEPS, Appearance, nearest_step
from bigstyle.background_effect import BlurAnnouncement
from bigstyle.blur import read_blur_switch, set_blur_switch
from bigstyle.compositor import (
    GLOW_OPACITIES,
    GLOW_SIZES,
    OUTLINE_WIDTHS,
    SHADOW_SIZES,
    SHADOW_STRENGTHS,
    FrameEffects,
    compositor_config_path,
    frame_effects,
    reduced_by_default,
    session_compositor,
    set_frame_effects,
)
from bigstyle.depth import ButtonShape, ButtonSize, DepthPreferences, Layout, Look
from bigstyle.model import (
    MAX_SURFACE_OPACITY,
    MIN_SURFACE_OPACITY,
    AppearanceProfile,
    ColorRole,
    SurfaceOpacity,
    ThemeVariant,
    WindowBorder,
)
from bigstyle.storage import read_text
from bigstyle.tokens import scheme_shade
from bigstyle.transaction import UserPaths
from gi.repository import Adw, Gio, GLib, Gtk

from bigstyle_gui.failures import reason
from bigstyle_gui.groups import ChoiceTiles, SettingsGroup, boxed
from bigstyle_gui.i18n import _
from bigstyle_gui.page import (
    Page,
    Update,
    control_row,
    custom_swatch,
    name_custom,
    page_box,
    paint_swatch,
    percent,
    pixels,
    scale_row,
    scrolled,
    slider,
    swatch,
)
from bigstyle_gui.samples import ControlSample
from bigstyle_gui.writes import BackgroundWrites

# The tiles' order.
LOOKS = (Look.FLAT, Look.TONAL, Look.SOFT, Look.MOULDED, Look.GLAZED)
LAYOUTS = (Layout.INTEGRATED, Layout.FLOATING, Layout.LAYERS)
BUTTON_SHAPES = (ButtonShape.CIRCLE, ButtonShape.SQUARE, ButtonShape.ICON, ButtonShape.INTEGRATED)
BUTTON_SIZES = (ButtonSize.SMALL, ButtonSize.NORMAL, ButtonSize.LARGE)
SURFACES = ("headerbar", "sidebar", "window", "menus")
# The bars lie on the window's plane, so they can be no more transparent than it.
BARS = ("headerbar", "sidebar")
# Past this, text over a dark or busy desktop falls under 4.5:1 in most themes.
SAFE_TRANSPARENCY = 20
# What Corners comes with.
DEFAULT_CORNERS = AppearanceProfile.defaults(ThemeVariant.LIGHT).corner_radius
# Border colors offered by name; the accent and a custom one come besides.
BORDER_AMBER = "#e0a030"
BORDER_GREEN = "#2e9e5b"


def _shadow_size(value: int) -> str:
    return pixels(value) if value else _("No shadow")


def _line_width(value: int) -> str:
    return pixels(value) if value else _("No line")


def _default_border(profile: AppearanceProfile) -> WindowBorder:
    return WindowBorder(color=profile.color(ColorRole.HIGHLIGHT))


# The keys each group restores.
OUTLINE_KEYS = (
    "outline_width",
    "outline_width_inactive",
    "outline_glow",
    "outline_glow_size",
    "outline_glow_opacity",
)
SHADOW_KEYS = (
    "shadow_size",
    "shadow_size_inactive",
    "shadow_strength",
    "shadow_strength_inactive",
    "menu_shadow_size",
    "menu_shadow_strength",
    "shadow_color",
)


def _defaults(keys: tuple[str, ...]) -> dict[str, bool | int | str | None]:
    defaults = FrameEffects()
    return {key: getattr(defaults, key) for key in keys}


def _changed(frame: FrameEffects, keys: tuple[str, ...]) -> bool:
    return any(getattr(frame, key) != value for key, value in _defaults(keys).items())


def _same_shadow(frame: FrameEffects) -> bool:
    """Whether the other windows wear the window in use's shadow."""
    return (
        frame.shadow_size_inactive is None
        and frame.shadow_strength_inactive == frame.shadow_strength
    )


class StylePage(Page):
    """How controls and windows are drawn, for every app.

    The Blur row is the compositor's own switch: it reads and writes where the
    compositor keeps it, outside the drafts, and follows a change made in the
    compositor's settings while the window is open. Until somebody switches it,
    the row shows what the compositor says it decided, and follows that too.
    The neon glow and the shadows are big-compositor's keys in the same way,
    shown only in its session.
    """

    def __init__(
        self,
        update: Update,
        paths: UserPaths,
        report: Callable[[str], None],
        writes: BackgroundWrites,
    ) -> None:
        super().__init__(update)
        self._paths = paths
        self._report = report
        self._writes = writes
        self._more_wanted = False
        # Each followed file's monitor and its folder's.
        self._monitors: dict[Path, tuple[Gio.FileMonitor, Gio.FileMonitor]] = {}
        self._reread_pending = 0
        self._announcement: BlurAnnouncement | None = None
        self._announcement_watch = 0
        # What big-compositor's file says, with the edits not written yet laid
        # over it; None outside its session.
        self._frame: FrameEffects | None = None
        self._frame_error = ""
        self._frame_changes: dict[str, bool | int | str | None] = {}
        self._frame_writing = False
        self._draft: Appearance | None = None
        box = page_box()
        for group in (
            self._build_finish_group(),
            self._build_layout_group(),
            self._build_window_buttons_group(),
            self._build_corners_group(),
            self._build_transparency_group(),
            self._build_border_group(),
            self._build_shadows_group(),
        ):
            box.append(group)
        self.widget = scrolled(box, 760)
        self._show_blur()
        self._show_frame()

    def _build_finish_group(self) -> SettingsGroup:
        self._buttons = SettingsGroup(
            _("Finish"),
            _("How buttons, bars, menus and the sidebar take shape, in every app."),
            restore=self._restore_buttons,
        )
        self._look_samples = [ControlSample(_("OK")) for _look in LOOKS]
        self._looks = ChoiceTiles(
            _("Finish"),
            [_("Flat"), _("Tonal"), _("Soft"), _("Molded"), _("Glazed")],
            notes=[
                _("No shadow, no relief"),
                _("A tint of the accent"),
                _("A soft shadow"),
                _("Shaped from the window"),
                _("A shine on the upper half"),
            ],
            pictures=self._look_samples,
            default=LOOKS.index(DepthPreferences.defaults().look),
        )
        self._looks.connect(
            "notify::selected",
            lambda tiles, _pspec: self._edit_depth(look=LOOKS[tiles.get_selected()]),
        )
        self._buttons.add(self._looks)
        return self._buttons

    def _build_layout_group(self) -> SettingsGroup:
        self._layout = SettingsGroup(
            _("Sidebar and content"),
            _("How a window's sidebar sits beside its content, in every app."),
            restore=self._restore_layout,
        )
        self._layouts = ChoiceTiles(
            _("Sidebar and content"),
            [_("Integrated"), _("Floating panels"), _("Layers")],
            notes=[
                _("The header and the sidebar each in a tone of their own"),
                _("The sidebar and the content as cards on one plane"),
                _("The sidebar floats over the content, with a shadow"),
            ],
            default=LAYOUTS.index(DepthPreferences.defaults().layout),
        )
        self._layouts.connect(
            "notify::selected",
            lambda tiles, _pspec: self._edit_depth(layout=LAYOUTS[tiles.get_selected()]),
        )
        self._layout.add(self._layouts)
        return self._layout

    def _build_window_buttons_group(self) -> SettingsGroup:
        self._window_buttons = SettingsGroup(
            _("Window buttons"),
            _("Minimize, maximize and close, in every app."),
            restore=self._restore_window_buttons,
        )
        defaults = DepthPreferences.defaults()
        self._button_shapes = ChoiceTiles(
            _("Shape"),
            [_("Circle"), _("Rounded square"), _("Icon only"), _("In the bar")],
            notes=[
                "",
                "",
                _("The shape shows under the pointer"),
                _("As tall as the bar, in its corner"),
            ],
            default=BUTTON_SHAPES.index(defaults.button_shape),
        )
        self._button_shapes.connect(
            "notify::selected",
            lambda tiles, _pspec: self._edit_depth(
                button_shape=BUTTON_SHAPES[tiles.get_selected()]
            ),
        )
        self._button_sizes = ChoiceTiles(
            _("Size"),
            [_("Small"), _("Normal"), _("Large")],
            default=BUTTON_SIZES.index(defaults.button_size),
        )
        self._button_sizes.connect(
            "notify::selected",
            lambda tiles, _pspec: self._edit_depth(button_size=BUTTON_SIZES[tiles.get_selected()]),
        )
        # Two choices in one group: each row under its own heading, so they do
        # not read as one grid.
        parts = ((_("Shape"), self._button_shapes), (_("Size"), self._button_sizes))
        for index, (heading, tiles) in enumerate(parts):
            part = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            part.set_margin_top(18 if index else 0)
            part.append(Gtk.Label(label=heading, xalign=0, css_classes=["heading"]))
            part.append(tiles)
            self._window_buttons.add(part)
        return self._window_buttons

    def _build_corners_group(self) -> SettingsGroup:
        self._corners_group = SettingsGroup(
            _("Corners"), _("Windows, buttons and fields."), restore=self._restore_corners
        )
        self._corner_samples = [ControlSample(_("OK"), card=True) for _step in CORNER_STEPS]
        self._corners = ChoiceTiles(
            _("Corners"),
            [_("Square"), _("Soft"), _("Round"), _("Very round")],
            pictures=self._corner_samples,
            default=nearest_step(CORNER_STEPS, DEFAULT_CORNERS),
        )
        self._corners.connect(
            "notify::selected", lambda tiles, _pspec: self._on_corners(tiles.get_selected())
        )
        self._corners_group.add(self._corners)
        return self._corners_group

    def _build_transparency_group(self) -> SettingsGroup:
        self._transparency = SettingsGroup(
            _("Transparency"),
            _(
                "How much of the desktop shows behind each part. 0% is solid. "
                "The header bar and the sidebar can be as transparent as the content, "
                "not more. Text and pictures stay sharp."
            ),
            restore=self._restore_transparency,
        )
        self._scales: dict[str, Gtk.Scale] = {}
        self._values: dict[str, Gtk.Label] = {}
        grid = Gtk.Grid(column_homogeneous=True, css_classes=["card", "scales"])
        names = (
            (_("Header bar"), _("Header bar transparency")),
            (_("Sidebar"), _("Sidebar transparency")),
            (_("Content"), _("Content transparency")),
            (_("Menus"), _("Menu transparency")),
        )
        for index, (surface, (title, name)) in enumerate(zip(SURFACES, names, strict=True)):
            cell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["scale-cell"])
            head = Gtk.Box()
            head.append(Gtk.Label(label=title, xalign=0, hexpand=True))
            value = Gtk.Label(css_classes=["secondary-text", "numeric"])
            head.append(value)
            cell.append(head)
            scale = slider(0, SAFE_TRANSPARENCY)
            if surface in BARS:
                scale.set_show_fill_level(True)
                scale.set_restrict_to_fill_level(True)
            scale.update_property([Gtk.AccessibleProperty.LABEL], [name])
            scale.connect("value-changed", self._on_opacity, surface)
            cell.append(scale)
            grid.attach(cell, index % 2, index // 2, 1, 1)
            self._scales[surface] = scale
            self._values[surface] = value
        self._transparency.add(grid)
        # The subtitle can carry error text, never markup.
        self._blur = Adw.SwitchRow(title=_("Blur"), use_markup=False)
        self._blur.connect("notify::active", lambda *_args: self._on_blur())
        self._more = Adw.SwitchRow(
            title=_("Allow more than {percent}%").format(percent=SAFE_TRANSPARENCY),
            subtitle=_("Text can become hard to read over a light or busy desktop."),
        )
        self._more.connect("notify::active", lambda *_args: self._on_more())
        switches = boxed(self._blur, self._more)
        switches.set_margin_top(12)
        self._transparency.add(switches)
        return self._transparency

    def _build_border_group(self) -> SettingsGroup:
        self._border_group = SettingsGroup(
            _("Outline of the window in use"), restore=self._restore_border
        )
        self._line_row, self._line = self._frame_scale_row(
            _("Line"), OUTLINE_WIDTHS, _line_width, "outline_width"
        )
        self._line_row.set_subtitle(_("A colored line around the window you are using"))
        # The subtitle can carry error text, never markup.
        self._line_row.set_use_markup(False)
        self._colors_row = self._border_colors_row()
        self._glow = Adw.SwitchRow(title=_("Glowing outline"))
        self._glow.connect(
            "notify::active", lambda row, _pspec: self._set_frame(outline_glow=row.get_active())
        )
        self._glow_size_row, self._glow_size = self._frame_scale_row(
            _("Glow size"), GLOW_SIZES, pixels, "outline_glow_size"
        )
        self._glow_opacity_row, self._glow_opacity = self._frame_scale_row(
            _("Glow opacity"), GLOW_OPACITIES, percent, "outline_glow_opacity"
        )
        self._others_row, self._others = self._frame_scale_row(
            _("Line around the other windows"),
            OUTLINE_WIDTHS,
            _line_width,
            "outline_width_inactive",
        )
        self._others_row.set_subtitle(_("In a gray made from the theme's text and window colors"))
        self._border_group.add(
            boxed(
                self._line_row,
                self._colors_row,
                self._glow,
                self._glow_size_row,
                self._glow_opacity_row,
                self._others_row,
            )
        )
        return self._border_group

    def _build_shadows_group(self) -> SettingsGroup:
        self._shadows = SettingsGroup(_("Shadows"), restore=self._restore_shadows)
        self._shadow_row, self._shadow = scale_row(
            _("Shadow of the window in use"), SHADOW_SIZES, _shadow_size
        )
        self._shadow.connect("value-changed", lambda *_args: self._on_shadow())
        self._strength_row, self._strength = scale_row(
            _("Shadow strength of the window in use"), SHADOW_STRENGTHS, percent
        )
        self._strength.connect("value-changed", lambda *_args: self._on_shadow())
        self._same_shadow = Adw.SwitchRow(
            title=_("Other windows like the window in use"),
            subtitle=_("The same shadow behind the windows you are not using"),
        )
        self._same_shadow.connect("notify::active", lambda *_args: self._on_same_shadow())
        self._other_shadow_row, self._other_shadow = self._frame_scale_row(
            _("Shadow of the other windows"), SHADOW_SIZES, _shadow_size, "shadow_size_inactive"
        )
        self._other_strength_row, self._other_strength = self._frame_scale_row(
            _("Shadow strength of the other windows"),
            SHADOW_STRENGTHS,
            percent,
            "shadow_strength_inactive",
        )
        self._menu_shadow_row, self._menu_shadow = self._frame_scale_row(
            _("Shadow of the menus"), SHADOW_SIZES, _shadow_size, "menu_shadow_size"
        )
        self._menu_strength_row, self._menu_strength = self._frame_scale_row(
            _("Shadow strength of the menus"), SHADOW_STRENGTHS, percent, "menu_shadow_strength"
        )
        self._shade_row = self._shade_colors_row()
        self._shadow_rows = (
            self._shadow_row,
            self._strength_row,
            self._same_shadow,
            self._other_shadow_row,
            self._other_strength_row,
            self._menu_shadow_row,
            self._menu_strength_row,
            self._shade_row,
        )
        self._shadows.add(boxed(*self._shadow_rows))
        return self._shadows

    def _border_colors_row(self) -> Adw.ActionRow:
        row = control_row(_("Color"))
        colors = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)
        self._border_accent = swatch(None, _("Accent color"))
        self._border_ink = swatch(None, _("Contrast with the theme"))
        self._border_amber = swatch(BORDER_AMBER, _("Amber"))
        self._border_green = swatch(BORDER_GREEN, _("Green"))
        self._border_custom = custom_swatch()
        for button in (
            self._border_accent,
            self._border_ink,
            self._border_amber,
            self._border_green,
            self._border_custom,
        ):
            if button is not self._border_accent:
                button.set_group(self._border_accent)
            colors.append(button)
        for button, which in (
            (self._border_accent, "accent"),
            (self._border_ink, "ink"),
            (self._border_amber, BORDER_AMBER),
            (self._border_green, BORDER_GREEN),
        ):
            button.connect("toggled", self._on_border_color, which)
        self._border_custom.connect(
            "clicked",
            lambda button: self._ask_color(
                button,
                _("Choose the border color"),
                None if self._draft is None else self._draft.profile.window_border.color,
                self._on_border,
            ),
        )
        row.add_suffix(colors)
        return row

    def _shade_colors_row(self) -> Adw.ActionRow:
        row = control_row(_("Shadow color"))
        shades = Gtk.Box(spacing=8, valign=Gtk.Align.CENTER)
        self._shade_theme = swatch(None, _("The theme's shade"))
        self._shade_custom = custom_swatch()
        self._shade_custom.set_group(self._shade_theme)
        shades.append(self._shade_theme)
        shades.append(self._shade_custom)
        self._shade_theme.connect("toggled", self._on_theme_shade)
        self._shade_custom.connect(
            "clicked",
            lambda button: self._ask_color(
                button,
                _("Choose the shadow color"),
                self._shade(),
                lambda color: self._set_frame(shadow_color=color),
            ),
        )
        row.add_suffix(shades)
        return row

    def _frame_scale_row(
        self, title: str, values: tuple[int, int], name: Callable[[int], str], key: str
    ) -> tuple[Adw.ActionRow, Gtk.Scale]:
        """A slider row that writes its value to big-compositor's `key`."""
        row, scale = scale_row(title, values, name)
        scale.connect(
            "value-changed", lambda scale: self._set_frame(**{key: round(scale.get_value())})
        )
        return row, scale

    # The compositor's blur switch.

    def _show_blur(self) -> None:
        try:
            switch = read_blur_switch(self._paths, announced=self._announced)
        except (OSError, ValueError) as error:
            self._blur.set_sensitive(False)
            self._blur.set_subtitle(
                _("The blur setting could not be read: {detail}").format(detail=reason(error))
            )
            return
        self._blur.set_visible(switch is not None)
        if switch is None:
            return
        self._loading = True
        try:
            self._blur.set_active(switch.on)
        finally:
            self._loading = False
        # As the compositor's settings show it: the person's choice, held.
        self._blur.set_sensitive(not switch.held)
        if switch.held:
            subtitle = _("Set by Reduce visual effects")
        elif session_compositor() == "big-compositor":
            subtitle = _(
                "Frosted glass behind the transparent parts of every app and of the desktop."
            )
        else:
            # KWin blurs only what asks for it; GTK 3 asks through BigStyle's
            # module and Qt through its style, GTK 4 not at all.
            subtitle = _(
                "Frosted glass behind the transparent parts of the desktop and of GTK 3 and Qt "
                "apps. KWin does not blur GTK 4 apps."
            )
        self._blur.set_subtitle(subtitle)
        self._follow(switch.path)

    def _follow(self, path: Path) -> None:
        """Show again what the compositor's file holds whenever it changes.

        GLib looks for a file whose folder is missing every 4 seconds, so the
        file is followed only while its folder is there: from the first write,
        which makes the folder, until the folder goes.
        """
        if path in self._monitors or not path.parent.is_dir():
            return
        file = Gio.File.new_for_path(str(path)).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
        file.connect("changed", lambda *_args: self._compositor_changed())
        # The file's monitor hears nothing when its folder goes; the folder's own does.
        folder = Gio.File.new_for_path(str(path.parent)).monitor_file(
            Gio.FileMonitorFlags.NONE, None
        )
        folder.connect("changed", lambda *_args: self._folder_changed(path))
        self._monitors[path] = (file, folder)

    def _folder_changed(self, path: Path) -> None:
        if not path.parent.is_dir():
            for monitor in self._monitors.pop(path, ()):
                monitor.cancel()

    def stop_following(self) -> None:
        """Stop following the compositor's files and its blur, for a page going away."""
        for monitors in self._monitors.values():
            for monitor in monitors:
                monitor.cancel()
        self._monitors.clear()
        if self._reread_pending:
            GLib.source_remove(self._reread_pending)
            self._reread_pending = 0
        if self._announcement is not None:
            GLib.source_remove(self._announcement_watch)
            self._announcement.close()
            self._announcement = None
            self._announcement_watch = 0

    def _announced(self) -> bool:
        if self._announcement is None:
            self._announcement = BlurAnnouncement()
            self._announcement_watch = GLib.io_add_watch(
                GLib.IOChannel.unix_new(self._announcement.fileno()),
                GLib.PRIORITY_DEFAULT,
                GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR,
                self._on_announcement,
            )
        return self._announcement.blurs

    def _on_announcement(self, _channel: GLib.IOChannel, _condition: GLib.IOCondition) -> bool:
        announcement = self._announcement
        if announcement is None:
            return GLib.SOURCE_REMOVE
        before = announcement.blurs
        try:
            announcement.dispatch()
        except ConnectionError:
            announcement.close()
            self._announcement = None
            self._announcement_watch = 0
            return GLib.SOURCE_REMOVE
        if announcement.blurs != before:
            self._show_blur()
        return GLib.SOURCE_CONTINUE

    def _compositor_changed(self) -> None:
        # One replace brings several events.
        if not self._reread_pending:
            self._reread_pending = GLib.idle_add(self._reread)

    def _reread(self) -> bool:
        self._reread_pending = 0
        self._show_blur()
        # An edit on its way would be shown undone until it lands.
        if not self._frame_changes and not self._frame_writing:
            self._show_frame()
        return GLib.SOURCE_REMOVE

    def _on_blur(self) -> None:
        if self._loading:
            return
        on = self._blur.get_active()
        self._blur.set_sensitive(False)

        self._writes.start(
            "bigstyle-blur",
            lambda: set_blur_switch(self._paths, on),
            lambda _result: self._show_blur(),
            self._blur_failed,
        )

    def _blur_failed(self, error: Exception) -> None:
        self._report(_("The blur could not be switched: {detail}").format(detail=reason(error)))
        self._show_blur()

    # big-compositor's outline and shadows.

    def _show_frame(self) -> None:
        self._frame, self._frame_error = None, ""
        if session_compositor() == "big-compositor":
            path = compositor_config_path(self._paths)
            try:
                text = read_text(path)
            except (OSError, ValueError) as error:
                self._frame_error = _(
                    "The outline and shadow settings could not be read: {detail}"
                ).format(detail=reason(error))
            else:
                try:
                    self._frame = frame_effects(text, reduced_by_default())
                except ValueError as error:
                    self._frame_error = _(
                        "A line in {path} could not be read: {detail}. Fix that line or remove it."
                    ).format(path=path, detail=error)
            self._follow(path)
        self._loading = True
        try:
            self._show_frame_rows()
        finally:
            self._loading = False

    def _show_frame_rows(self) -> None:
        frame, error = self._frame, self._frame_error
        # Only big-compositor draws the outline and these shadows.
        shown = frame is not None or bool(error)
        self._border_group.set_visible(shown)
        self._shadows.set_visible(shown)
        # An error can be copied from the row, so only the slider goes insensitive.
        self._line_row.set_subtitle_selectable(bool(error))
        if error:
            self._line_row.set_subtitle(error)
            # A group's description is markup.
            self._shadows.set_description(GLib.markup_escape_text(error))
        self._line.set_sensitive(frame is not None)
        self._others.set_sensitive(frame is not None)
        held = frame is None or frame.held
        for row in (self._glow, self._glow_size_row, self._glow_opacity_row, *self._shadow_rows):
            row.set_sensitive(not held)
        # Reduce visual effects draws a line where none is given.
        self._colors_row.set_visible(
            frame is not None and (frame.outline_width > 0 or frame.outline_glow or frame.held)
        )
        if frame is None:
            for row in (self._glow_size_row, self._glow_opacity_row):
                row.set_visible(False)
            # Nothing was read, so there is nothing to restore.
            self._border_group.show_changed(False)
            self._shadows.show_changed(False)
            return
        self._show_outline(frame)
        self._show_shadows(frame)

    def _show_outline(self, frame: FrameEffects) -> None:
        no_line = _("Reduce visual effects draws 2 px where this says no line")
        self._line_row.set_subtitle(
            no_line
            if frame.held and frame.outline_width == 0
            else _("A colored line around the window you are using")
        )
        self._others_row.set_subtitle(
            no_line
            if frame.held and frame.outline_width_inactive == 0
            else _("In a gray made from the theme's text and window colors")
        )
        self._line.set_value(frame.outline_width)
        self._others.set_value(frame.outline_width_inactive)
        reduced = _("Set by Reduce visual effects")
        self._glow.set_active(frame.outline_glow)
        self._glow.set_subtitle(
            reduced
            if frame.held
            else _("A soft glow in the outline's color, with the line or without it")
        )
        self._glow_size.set_value(frame.outline_glow_size)
        self._glow_opacity.set_value(frame.outline_glow_opacity)
        for row in (self._glow_size_row, self._glow_opacity_row):
            row.set_visible(frame.outline_glow)
        # The line and its color stay the person's under Reduce visual effects.
        if self._draft is not None:
            profile = self._draft.profile
            self._border_group.show_changed(
                profile.window_border != _default_border(profile) or _changed(frame, OUTLINE_KEYS)
            )

    def _show_shadows(self, frame: FrameEffects) -> None:
        reduced = _("Set by Reduce visual effects")
        same = _same_shadow(frame)
        self._shadows.set_description(
            reduced
            if frame.held
            else _("How far the shadows of windows and menus reach, how dark and in which color.")
        )
        self._shadow.set_value(frame.shadow_size)
        self._strength.set_value(frame.shadow_strength)
        self._same_shadow.set_active(same)
        other = (
            frame.shadow_size if frame.shadow_size_inactive is None else frame.shadow_size_inactive
        )
        self._other_shadow.set_value(other)
        self._other_strength.set_value(frame.shadow_strength_inactive)
        for row in (self._other_shadow_row, self._other_strength_row):
            row.set_visible(not same)
        self._menu_shadow.set_value(frame.menu_shadow_size)
        self._menu_strength.set_value(frame.menu_shadow_strength)
        if self._draft is not None:
            paint_swatch(self._shade_theme, scheme_shade(self._draft.profile))
        if frame.shadow_color is None:
            self._shade_theme.set_active(True)
        else:
            paint_swatch(self._shade_custom, frame.shadow_color)
            self._shade_custom.set_active(True)
        name_custom(self._shade_custom, frame.shadow_color)
        self._shadows.show_changed(_changed(frame, SHADOW_KEYS), held=frame.held)

    def _set_frame(self, **changes: Any) -> None:
        """Show `changes` at once and write them, one write at a time."""
        if self._loading or self._frame is None:
            return
        self._frame = replace(self._frame, **changes)
        self._frame_changes.update(changes)
        self._loading = True
        try:
            self._show_frame_rows()
        finally:
            self._loading = False
        if not self._frame_writing:
            self._write_frame()

    def _write_frame(self) -> None:
        changes, self._frame_changes = self._frame_changes, {}
        self._frame_writing = True

        self._writes.start(
            "bigstyle-frame",
            lambda: set_frame_effects(self._paths, changes),
            lambda _result: self._frame_written(),
            self._frame_failed,
        )

    def _frame_written(self) -> None:
        self._frame_writing = False
        if self._frame_changes:
            self._write_frame()
        else:
            self._show_frame()

    def _frame_failed(self, error: Exception) -> None:
        self._report(
            _("The outline and shadow settings could not be changed: {detail}").format(
                detail=reason(error)
            )
        )
        self._frame_changes.clear()
        self._frame_written()

    def _on_shadow(self) -> None:
        if self._frame is None:
            return
        size, strength = round(self._shadow.get_value()), round(self._strength.get_value())
        if _same_shadow(self._frame):
            self._set_frame(
                shadow_size=size, shadow_strength=strength, shadow_strength_inactive=strength
            )
        else:
            self._set_frame(shadow_size=size, shadow_strength=strength)

    def _on_same_shadow(self) -> None:
        frame = self._frame
        if frame is None:
            return
        if self._same_shadow.get_active():
            self._set_frame(
                shadow_size_inactive=None, shadow_strength_inactive=frame.shadow_strength
            )
        else:
            self._set_frame(shadow_size_inactive=frame.shadow_size)

    def _on_theme_shade(self, button: Gtk.ToggleButton) -> None:
        if button.get_active():
            self._set_frame(shadow_color=None)

    def _shade(self) -> str | None:
        """The shadows' color as shown: the file's, or the theme's shade."""
        if self._frame is not None and self._frame.shadow_color is not None:
            return self._frame.shadow_color
        return None if self._draft is None else scheme_shade(self._draft.profile)

    # Edits.

    def _edit_depth(self, **changes: Any) -> None:
        self._edit(lambda draft: replace(draft, depth=replace(draft.depth, **changes)))

    def _on_corners(self, index: int) -> None:
        radius = CORNER_STEPS[index].value
        self._edit(
            lambda draft: replace(draft, profile=draft.profile.with_changes(corner_radius=radius))
        )

    def _on_opacity(self, scale: Gtk.Scale, surface: str) -> None:
        value = MAX_SURFACE_OPACITY - int(scale.get_value())
        self._values[surface].set_label(f"{int(scale.get_value())}%")

        def change(draft: Appearance) -> Appearance:
            # SurfaceOpacity raises the bars to the window's value itself.
            opacity = replace(draft.profile.surface_opacity, **{surface: value})
            return replace(draft, profile=draft.profile.with_changes(surface_opacity=opacity))

        self._edit(change)

    def _on_more(self) -> None:
        if self._loading:
            return
        self._more_wanted = self._more.get_active()
        window = int(self._scales["window"].get_value())
        for surface, scale in self._scales.items():
            scale.get_adjustment().set_upper(self._highest())
            if surface in BARS:
                scale.set_fill_level(min(self._highest(), window))
        if self._more_wanted:
            return
        floor = MAX_SURFACE_OPACITY - SAFE_TRANSPARENCY
        self._edit(
            lambda draft: replace(
                draft,
                profile=draft.profile.with_changes(
                    surface_opacity=SurfaceOpacity(
                        **{
                            surface: max(getattr(draft.profile.surface_opacity, surface), floor)
                            for surface in SURFACES
                        }
                    )
                ),
            )
        )

    def _highest(self) -> int:
        return MAX_SURFACE_OPACITY - MIN_SURFACE_OPACITY if self._more_wanted else SAFE_TRANSPARENCY

    def _on_border(self, color: str) -> None:
        if self._loading or self._draft is None:
            return
        border = WindowBorder(color=color)
        self._edit(
            lambda draft: replace(draft, profile=draft.profile.with_changes(window_border=border))
        )

    def _on_border_color(self, button: Gtk.ToggleButton, which: str) -> None:
        if not button.get_active() or self._loading or self._draft is None:
            return
        profile = self._draft.profile
        # The accent's outline is the theme's highlight, the color the core
        # carries along when the accent or the theme changes.
        color = {
            "accent": profile.color(ColorRole.HIGHLIGHT),
            "ink": profile.color(ColorRole.WINDOW_FG),
        }.get(which, which)
        self._on_border(color)

    # Restoring one group.

    def _restore_buttons(self) -> None:
        self._edit_depth(look=DepthPreferences.defaults().look)

    def _restore_corners(self) -> None:
        radius = DEFAULT_CORNERS
        self._update(
            lambda draft: replace(draft, profile=draft.profile.with_changes(corner_radius=radius))
        )

    def _restore_transparency(self) -> None:
        self._more_wanted = False
        self._update(
            lambda draft: replace(
                draft, profile=draft.profile.with_changes(surface_opacity=SurfaceOpacity())
            )
        )

    def _restore_layout(self) -> None:
        self._edit_depth(layout=DepthPreferences.defaults().layout)

    def _restore_window_buttons(self) -> None:
        defaults = DepthPreferences.defaults()
        self._edit_depth(button_shape=defaults.button_shape, button_size=defaults.button_size)

    def _restore_border(self) -> None:
        self._set_frame(**_defaults(OUTLINE_KEYS))
        self._update(
            lambda draft: replace(
                draft,
                profile=draft.profile.with_changes(window_border=_default_border(draft.profile)),
            )
        )

    def _restore_shadows(self) -> None:
        self._set_frame(**_defaults(SHADOW_KEYS))

    # Showing a draft.

    def show(self, draft: Appearance) -> None:
        self._draft = draft
        self._loading = True
        try:
            self._show(draft)
        finally:
            self._loading = False

    def _show(self, draft: Appearance) -> None:
        depth, profile = draft.depth, draft.profile
        defaults = DepthPreferences.defaults()
        for sample, look in zip(self._look_samples, LOOKS, strict=True):
            sample.paint(profile, replace(depth, look=look))
        self._looks.set_selected(LOOKS.index(depth.look))
        self._buttons.show_changed(depth.look != defaults.look)
        self._layouts.set_selected(LAYOUTS.index(depth.layout))
        self._layout.show_changed(depth.layout != defaults.layout)
        self._button_shapes.set_selected(BUTTON_SHAPES.index(depth.button_shape))
        self._button_sizes.set_selected(BUTTON_SIZES.index(depth.button_size))
        self._window_buttons.show_changed(
            (depth.button_shape, depth.button_size) != (defaults.button_shape, defaults.button_size)
        )

        for sample, step in zip(self._corner_samples, CORNER_STEPS, strict=True):
            sample.paint(profile.with_changes(corner_radius=step.value), depth)
        self._corners.set_selected(nearest_step(CORNER_STEPS, profile.corner_radius))
        self._corners_group.show_changed(profile.corner_radius != DEFAULT_CORNERS)

        opacity = profile.surface_opacity
        transparency = {
            surface: MAX_SURFACE_OPACITY - getattr(opacity, surface) for surface in SURFACES
        }
        self._more_wanted = self._more_wanted or max(transparency.values()) > SAFE_TRANSPARENCY
        self._more.set_active(self._more_wanted)
        for surface, scale in self._scales.items():
            scale.set_range(0, self._highest())
            shown = transparency[surface]
            if surface in BARS:
                # The trough shows how far a bar may go: as far as the content.
                limit = min(self._highest(), transparency["window"])
                scale.set_fill_level(limit)
                shown = min(shown, limit)
            scale.set_value(shown)
            self._values[surface].set_label(f"{shown}%")
        self._transparency.show_changed(any(transparency.values()))

        border = profile.window_border
        accent = profile.color(ColorRole.HIGHLIGHT)
        ink = profile.color(ColorRole.WINDOW_FG)
        paint_swatch(self._border_accent, accent)
        paint_swatch(self._border_ink, ink)
        named = {
            # An outline chosen as the accent background follows the accent too.
            profile.color(ColorRole.ACCENT_BG): self._border_accent,
            accent: self._border_accent,
            ink: self._border_ink,
            BORDER_AMBER: self._border_amber,
            BORDER_GREEN: self._border_green,
        }
        chosen = named.get(border.color)
        if chosen is None:
            paint_swatch(self._border_custom, border.color)
            self._border_custom.set_active(True)
        else:
            chosen.set_active(True)
        name_custom(self._border_custom, None if chosen is not None else border.color)
        self._show_frame_rows()
