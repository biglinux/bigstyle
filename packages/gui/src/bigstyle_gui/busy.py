"""The shade a window waits under while a write to the desktop takes a while."""

from collections.abc import Sequence

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from bigstyle_gui.i18n import _

# Most writes end sooner; only a longer one shades the window, so quick
# choices made in a row are not lost under the shade.
BUSY_DELAY_MS = 1000


class BusyOverlay(Gtk.Overlay):
    """`content` under a shade while a write runs past BUSY_DELAY_MS.

    The shade takes the pointer and the keyboard focus, and what is under it
    is insensitive, since assistive technology acts past it. `held` widgets go
    insensitive as soon as a write starts. Once the write ends, focus left on
    the shade or lost goes back to the control the person last used.
    """

    def __init__(self, content: Gtk.Widget, held: Sequence[Gtk.Widget] = ()) -> None:
        super().__init__(child=content)
        self._content = content
        self._held = held
        self._timer = 0
        self._focus_before: Gtk.Widget | None = None
        label = _("Applying…")
        self._shade = Gtk.Box(
            visible=False,
            focusable=True,
            css_classes=["busy-shade"],
            accessible_role=Gtk.AccessibleRole.STATUS,
        )
        # Focused, the shade is what a screen reader reads out.
        self._shade.update_property([Gtk.AccessibleProperty.LABEL], [label])
        card = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=18,
            halign=Gtk.Align.CENTER,
            valign=Gtk.Align.CENTER,
            hexpand=True,
            css_classes=["busy-card"],
        )
        card.append(Adw.Spinner(width_request=64, height_request=64))
        card.append(Gtk.Label(label=label, css_classes=["title-2"]))
        self._shade.append(card)
        self.add_overlay(self._shade)
        # Fading in, a quick write dims the window a little instead of flashing.
        self._fade = Adw.TimedAnimation(
            widget=self._shade,
            value_from=0,
            value_to=1,
            duration=250,
            target=Adw.PropertyAnimationTarget.new(self._shade, "opacity"),
        )

    def set_busy(self, busy: bool) -> None:
        """Shade the content once a write has run past the delay; lift it when none runs."""
        root = self.get_root()
        focus = root.get_focus() if isinstance(root, Gtk.Window) else None
        if busy:
            if not self._shade.get_visible():
                self._focus_before = focus or self._focus_before
                if not self._timer:
                    self._timer = GLib.timeout_add(BUSY_DELAY_MS, self._show)
            for widget in self._held:
                widget.set_sensitive(False)
            return
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        # An insensitive control refuses focus, so everything wakes first.
        for widget in self._held:
            widget.set_sensitive(True)
        shaded = self._shade.get_visible()
        if shaded:
            self._fade.skip()
            self._shade.set_visible(False)
            self._content.set_sensitive(True)
        before = self._focus_before
        self._focus_before = None
        if (shaded or focus is None) and before is not None and before.get_mapped():
            before.grab_focus()

    def _show(self) -> bool:
        self._timer = 0
        self._shade.set_opacity(0)
        self._shade.set_visible(True)
        self._fade.play()
        self._shade.grab_focus()
        self._content.set_sensitive(False)
        return GLib.SOURCE_REMOVE
