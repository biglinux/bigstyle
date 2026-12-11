"""Render the GTK 4 toolbar fixture: a file manager's header bar and tool bar.

The fixture names each control a toolbar test measures, renders it in one
terminal state (rest, hover, pressed, checked, focus) at a time, and runs as a
program of its own with `--toolbar-live` for a session to drive.
"""

from dataclasses import dataclass
from io import BytesIO

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gallery import (  # noqa: E402
    Gallery,
    _children,
    _descendants,
    _node_path,
    _region_of,
    force_color_scheme,
)
from gi.repository import Adw, Gdk, Gio, GLib, Graphene, Gsk, Gtk  # noqa: E402

TOOLBAR_WIDTH = 1200
TOOLBAR_HEIGHT = 420


def _direct_child(widget: Gtk.Widget, css_name: str) -> Gtk.Widget:
    matches = [child for child in _children(widget) if child.get_css_name() == css_name]
    if len(matches) != 1:
        raise AssertionError(
            f"{widget.get_css_name()} expected one {css_name} child, found {len(matches)}"
        )
    return matches[0]


def _named_image_descendant(widget: Gtk.Widget, icon_name: str) -> Gtk.Image:
    matches = [
        child
        for child in _descendants(widget)
        if isinstance(child, Gtk.Image) and child.get_icon_name() == icon_name
    ]
    if len(matches) != 1:
        raise AssertionError(
            f"{widget.get_css_name()} expected one {icon_name} image, found {len(matches)}"
        )
    return matches[0]


def _set_accessible_label(widget: Gtk.Widget, label: str, *, tooltip: bool = False) -> None:
    widget.update_property([Gtk.AccessibleProperty.LABEL], [label])
    if tooltip:
        widget.set_tooltip_text(label)


@dataclass(slots=True)
class _ToolbarBuild:
    window: Gtk.Window
    header: Adw.HeaderBar
    probes: dict[str, Gtk.Widget]
    node_roots: dict[str, Gtk.Widget]
    state_faces: list[Gtk.Widget]
    state_roots: list[Gtk.Widget]
    checked_faces: list[Gtk.Widget]
    checked_roots: list[Gtk.Widget]
    split_roots: list[Gtk.Widget]
    split_main_faces: list[Gtk.Widget]
    split_dropdown_faces: list[Gtk.Widget]


def _build_toolbar_window(
    *,
    application: Gtk.Application | None = None,
    width: int = TOOLBAR_WIDTH,
    height: int = TOOLBAR_HEIGHT,
) -> _ToolbarBuild:
    window = Adw.ApplicationWindow(title="BigStyle GTK4 Toolbar Gallery")
    if application is not None:
        window.set_application(application)
    window.set_default_size(width, height)

    view = Adw.ToolbarView()
    header = Adw.HeaderBar()
    header.set_show_start_title_buttons(False)
    header.set_show_end_title_buttons(False)
    window_controls = Gtk.WindowControls.new(Gtk.PackType.END)
    window_controls.set_decoration_layout("close")
    header.pack_end(window_controls)
    view.add_top_bar(header)

    toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    toolbar.add_css_class("toolbar")
    view.add_top_bar(toolbar)

    status = Gtk.Label(label="Ready")
    _set_accessible_label(status, "Gallery activation status")
    page_action = Gtk.Button(label="Page action")
    _set_accessible_label(page_action, "Page action outside toolbar")
    page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    page.set_margin_top(24)
    page.set_margin_bottom(24)
    page.set_margin_start(24)
    page.set_margin_end(24)
    page.append(Gtk.Label(label="Toolbar page content"))
    page.append(page_action)

    semantic_references = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    semantic_references.set_halign(Gtk.Align.CENTER)
    native_suggested = Gtk.Button.new_from_icon_name("go-next-symbolic")
    native_suggested.add_css_class("suggested-action")
    native_suggested.add_css_class("opaque")
    _set_accessible_label(native_suggested, "Native suggested action reference")
    native_suggested_glyph = _direct_child(native_suggested, "image")
    native_destructive = Gtk.Button(label="D")
    native_destructive.add_css_class("destructive-action")
    native_destructive.add_css_class("opaque")
    _set_accessible_label(native_destructive, "Native destructive action reference")
    native_destructive_label = _direct_child(native_destructive, "label")
    semantic_references.append(native_suggested)
    semantic_references.append(native_destructive)
    page.append(semantic_references)
    page.append(status)
    view.set_content(page)
    window.set_content(view)

    action_group = Gio.SimpleActionGroup()
    window.insert_action_group("fixture", action_group)

    probes: dict[str, Gtk.Widget] = {
        "window": window,
        "headerbar": header,
        "window_controls": window_controls,
        "toolbar": toolbar,
        "toolbarview": view,
        "page": page,
        "page_action": page_action,
        "native_suggested": native_suggested,
        "native_suggested_glyph": native_suggested_glyph,
        "native_destructive": native_destructive,
        "native_destructive_label": native_destructive_label,
        "status": status,
    }
    node_roots: dict[str, Gtk.Widget] = {
        "window": window,
        "headerbar": header,
        "window_controls": window_controls,
        "toolbar": toolbar,
        "toolbarview": view,
        "page": page,
        "page_action": page_action,
        "native_suggested": native_suggested,
        "native_suggested_glyph": native_suggested,
        "native_destructive": native_destructive,
        "native_destructive_label": native_destructive,
        "status": status,
    }
    state_faces: list[Gtk.Widget] = []
    state_roots: list[Gtk.Widget] = []
    checked_faces: list[Gtk.Widget] = []
    checked_roots: list[Gtk.Widget] = []
    split_roots: list[Gtk.Widget] = []
    split_main_faces: list[Gtk.Widget] = []
    split_dropdown_faces: list[Gtk.Widget] = []

    def menu_model(action_name: str, message: str) -> Gio.Menu:
        action = Gio.SimpleAction.new(action_name, None)
        action.connect("activate", lambda *_args: status.set_label(message))
        action_group.add_action(action)
        model = Gio.Menu()
        model.append("Choose item", f"fixture.{action_name}")
        return model

    def register(
        name: str,
        widget: Gtk.Widget,
        *,
        root: Gtk.Widget | None = None,
    ) -> None:
        probes[name] = widget
        node_roots[name] = root or widget

    def add_suite(location: str, append: object) -> None:
        group = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        group.add_css_class("linked")

        text = Gtk.Button(label="T")
        _set_accessible_label(text, f"{location.title()} text action")
        text.connect("clicked", lambda *_args: status.set_label(f"{location} text activated"))

        icon = Gtk.Button.new_from_icon_name("document-open-symbolic")
        _set_accessible_label(icon, f"{location.title()} icon action", tooltip=True)
        icon.connect("clicked", lambda *_args: status.set_label(f"{location} icon activated"))
        icon_glyph = _direct_child(icon, "image")

        flat = Gtk.Button(label="F")
        flat.add_css_class("flat")
        _set_accessible_label(flat, f"{location.title()} flat action")
        flat.connect("clicked", lambda *_args: status.set_label(f"{location} flat activated"))

        toggle = Gtk.ToggleButton()
        toggle.set_child(Gtk.Image.new_from_icon_name("object-select-symbolic"))
        toggle.add_css_class("flat")
        toggle.add_css_class("image-button")
        _set_accessible_label(toggle, f"{location.title()} toggle action")
        toggle.connect(
            "toggled",
            lambda button: status.set_label(
                f"{location} toggle {'checked' if button.get_active() else 'unchecked'}"
            ),
        )

        menu = Gtk.MenuButton(icon_name="open-menu-symbolic")
        menu.set_menu_model(menu_model(f"{location}-menu", f"{location} menu item activated"))
        _set_accessible_label(menu, f"{location.title()} menu action")
        menu_child = _direct_child(menu, "button")

        split = Adw.SplitButton(label="S")
        split.set_menu_model(
            menu_model(f"{location}-split-menu", f"{location} split menu item activated")
        )
        _set_accessible_label(split, f"{location.title()} split action")
        split.connect(
            "clicked", lambda *_args: status.set_label(f"{location} split main activated")
        )
        split_main = _direct_child(split, "button")
        split_separator = _direct_child(split, "separator")
        split_menu = _direct_child(split, "menubutton")
        split_dropdown = _direct_child(split_menu, "button")

        suggested = Gtk.MenuButton(icon_name="go-next-symbolic")
        suggested.add_css_class("suggested-action")
        suggested.set_menu_model(
            menu_model(f"{location}-suggested", f"{location} suggested item activated")
        )
        _set_accessible_label(suggested, f"{location.title()} suggested menu")
        suggested_child = _direct_child(suggested, "button")
        suggested_glyph = _named_image_descendant(suggested_child, "go-next-symbolic")

        destructive = Adw.SplitButton(label="D")
        destructive.add_css_class("destructive-action")
        destructive.set_menu_model(
            menu_model(f"{location}-destructive", f"{location} destructive item activated")
        )
        _set_accessible_label(destructive, f"{location.title()} destructive split")
        destructive.connect(
            "clicked",
            lambda *_args: status.set_label(f"{location} destructive main activated"),
        )
        destructive_main = _direct_child(destructive, "button")
        destructive_label = _direct_child(destructive_main, "label")
        destructive_separator = _direct_child(destructive, "separator")
        destructive_menu = _direct_child(destructive, "menubutton")
        destructive_dropdown = _direct_child(destructive_menu, "button")

        disabled = Gtk.Button.new_from_icon_name("process-stop-symbolic")
        _set_accessible_label(disabled, f"{location.title()} disabled action", tooltip=True)
        disabled.set_sensitive(False)

        checked_disabled = Gtk.ToggleButton()
        checked_disabled.set_child(Gtk.Image.new_from_icon_name("emblem-ok-symbolic"))
        checked_disabled.add_css_class("flat")
        checked_disabled.add_css_class("image-button")
        _set_accessible_label(
            checked_disabled,
            f"{location.title()} checked disabled toggle",
        )
        checked_disabled.set_active(True)
        checked_disabled.set_sensitive(False)

        circular = Gtk.Button.new_from_icon_name("window-close-symbolic")
        circular.add_css_class("circular")
        _set_accessible_label(circular, f"{location.title()} circular action", tooltip=True)
        circular.connect(
            "clicked",
            lambda *_args: status.set_label(f"{location} circular activated"),
        )

        controls = (
            ("text", text),
            ("icon", icon),
            ("flat", flat),
            ("toggle", toggle),
            ("menu", menu),
            ("split", split),
            ("suggested", suggested),
            ("destructive", destructive),
            ("disabled", disabled),
            ("checked_disabled", checked_disabled),
            ("circular", circular),
        )
        for role, widget in controls:
            group.append(widget)
            register(f"{location}_{role}", widget)

        register(f"{location}_menu_child", menu_child, root=menu)
        register(f"{location}_icon_glyph", icon_glyph, root=icon)
        register(f"{location}_split_main", split_main, root=split)
        register(f"{location}_split_separator", split_separator, root=split)
        register(f"{location}_split_menu", split_menu, root=split)
        register(f"{location}_split_dropdown", split_dropdown, root=split)
        register(f"{location}_suggested_child", suggested_child, root=suggested)
        register(f"{location}_suggested_glyph", suggested_glyph, root=suggested)
        register(f"{location}_destructive_main", destructive_main, root=destructive)
        register(f"{location}_destructive_label", destructive_label, root=destructive)
        register(
            f"{location}_destructive_separator",
            destructive_separator,
            root=destructive,
        )
        register(
            f"{location}_destructive_dropdown",
            destructive_dropdown,
            root=destructive,
        )

        state_faces.extend(
            (
                text,
                icon,
                flat,
                toggle,
                menu_child,
                split_main,
                split_dropdown,
                suggested_child,
                destructive_main,
                destructive_dropdown,
            )
        )
        state_roots.extend((text, icon, flat, toggle, menu, split, suggested, destructive))
        checked_faces.extend(
            (toggle, menu_child, split_dropdown, suggested_child, destructive_dropdown)
        )
        checked_roots.extend((toggle, menu, split, suggested, destructive))
        split_roots.extend((split, destructive))
        split_main_faces.extend((split_main, destructive_main))
        split_dropdown_faces.extend((split_dropdown, destructive_dropdown))
        append(group)

    add_suite("header", header.pack_start)

    path = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
    path.add_css_class("nautilus-pathbar")
    register("header_path", path)
    path_buttons: list[Gtk.Button] = []
    for index, label in enumerate(("Home", "Projects", "Theme")):
        path_button = Gtk.Button(label=label)
        path_button.add_css_class("nautilus-path-button")
        if index == 2:
            path_button.add_css_class("current-dir")
        _set_accessible_label(path_button, f"Location segment {label}")
        path_button.connect(
            "clicked",
            lambda _button, segment=label: status.set_label(
                f"location segment {segment} activated"
            ),
        )
        path.append(path_button)
        path_buttons.append(path_button)
        register(f"header_path_{index}", path_button, root=path)

    location_entry = Gtk.Entry()
    location_entry.set_text("~/Projects/environment")
    location_entry.set_width_chars(18)
    _set_accessible_label(location_entry, "Editable location")
    register("header_location_entry", location_entry)
    header.pack_end(location_entry)
    header.pack_end(path)

    state_faces.extend(path_buttons)
    state_roots.extend(path_buttons)
    add_suite("toolbar", toolbar.append)

    return _ToolbarBuild(
        window=window,
        header=header,
        probes=probes,
        node_roots=node_roots,
        state_faces=state_faces,
        state_roots=state_roots,
        checked_faces=checked_faces,
        checked_roots=checked_roots,
        split_roots=split_roots,
        split_main_faces=split_main_faces,
        split_dropdown_faces=split_dropdown_faces,
    )


def _register_native_window_control(build: _ToolbarBuild) -> None:
    native_controls = [
        widget
        for widget in _descendants(build.probes["window_controls"])
        if widget.get_css_name() == "button"
        and {"minimize", "maximize", "close"}.intersection(widget.get_css_classes())
    ]
    if not native_controls:
        raise AssertionError("GtkWindowControls exposed no native window-control button")
    build.probes["native_window_control"] = native_controls[0]
    build.node_roots["native_window_control"] = build.probes["window_controls"]


_TERMINAL_STATES = frozenset(
    {
        "rest",
        "hover",
        "active",
        "focus-visible",
        "active-focus-visible",
        "disabled",
        "backdrop",
        "checked",
        "checked-focus-visible",
        "checked-disabled",
        "checked-backdrop",
        "split-main-active",
        "split-dropdown-active",
        "split-main-active-focus-visible",
        "split-dropdown-checked",
        "split-dropdown-checked-focus-visible",
        "text-focus-visible",
        "icon-focus-visible",
        "menu-focus-visible",
        "toggle-checked-focus-visible",
        "split-focus-visible",
        "suggested-focus-visible",
        "destructive-focus-visible",
        "suggested-disabled",
        "destructive-disabled",
        "suggested-backdrop",
        "destructive-backdrop",
        "path-active",
        "path-focus-visible",
    }
)


def _apply_terminal_state(build: _ToolbarBuild, state: str) -> None:
    if state not in _TERMINAL_STATES:
        raise ValueError(f"unsupported toolbar terminal state: {state}")
    _clear_states(build)
    _set_suite_state(build, state)
    _set_targeted_state(build, state)


def _clear_states(build: _ToolbarBuild) -> None:
    clear_flags = (
        Gtk.StateFlags.PRELIGHT
        | Gtk.StateFlags.ACTIVE
        | Gtk.StateFlags.FOCUSED
        | Gtk.StateFlags.FOCUS_VISIBLE
        | Gtk.StateFlags.FOCUS_WITHIN
        | Gtk.StateFlags.BACKDROP
        | Gtk.StateFlags.CHECKED
    )
    for widget in (*build.state_faces, *build.split_roots):
        widget.unset_state_flags(clear_flags)
    for widget in build.state_roots:
        widget.set_sensitive(True)
    build.window.set_focus_visible(False)


def _set_suite_state(build: _ToolbarBuild, state: str) -> None:
    """Put every control of both suites in `state`'s shared flags."""
    checked = state.startswith("checked")
    focused = state in {
        "focus-visible",
        "active-focus-visible",
        "checked-focus-visible",
    }
    active = state in {"active", "active-focus-visible"}
    backdrop = state in {"backdrop", "checked-backdrop"}
    disabled = state in {"disabled", "checked-disabled"}

    flags = Gtk.StateFlags.NORMAL
    if state == "hover":
        flags |= Gtk.StateFlags.PRELIGHT
    if active:
        flags |= Gtk.StateFlags.ACTIVE
    if focused:
        flags |= Gtk.StateFlags.FOCUSED | Gtk.StateFlags.FOCUS_VISIBLE
    if backdrop:
        flags |= Gtk.StateFlags.BACKDROP

    for widget in build.state_faces:
        widget.set_state_flags(flags, False)
    if state in {"split-main-active", "split-main-active-focus-visible"}:
        for widget in build.split_main_faces:
            widget.set_state_flags(Gtk.StateFlags.ACTIVE, False)
    if state == "split-dropdown-active":
        for widget in build.split_dropdown_faces:
            widget.set_state_flags(Gtk.StateFlags.ACTIVE, False)
    if state in {
        "split-dropdown-checked",
        "split-dropdown-checked-focus-visible",
    }:
        for widget in build.split_dropdown_faces:
            widget.set_state_flags(Gtk.StateFlags.CHECKED, False)
    if checked:
        for widget in build.checked_faces:
            widget.set_state_flags(Gtk.StateFlags.CHECKED, False)
    if disabled:
        roots = build.checked_roots if checked else build.state_roots
        for widget in roots:
            widget.set_sensitive(False)
    for split in build.split_roots:
        split_flags = Gtk.StateFlags.NORMAL
        if focused:
            split_flags |= Gtk.StateFlags.FOCUS_WITHIN
        if backdrop:
            split_flags |= Gtk.StateFlags.BACKDROP
        split.set_state_flags(split_flags, False)


def _set_targeted_state(build: _ToolbarBuild, state: str) -> None:
    """Focus, press or disable the one control a targeted state names."""
    if state == "text-focus-visible":
        target = build.probes["header_text"]
        build.window.set_focus_visible(True)
        target.grab_focus()
    elif state == "icon-focus-visible":
        target = build.probes["header_icon"]
        build.window.set_focus_visible(True)
        target.grab_focus()
    elif state == "menu-focus-visible":
        root = build.probes["header_menu"]
        build.window.set_focus_visible(True)
        root.grab_focus()
    elif state == "toggle-checked-focus-visible":
        target = build.probes["header_toggle"]
        build.window.set_focus_visible(True)
        target.grab_focus()
        target.set_state_flags(Gtk.StateFlags.CHECKED, False)
    elif state in {
        "split-focus-visible",
        "split-main-active-focus-visible",
        "split-dropdown-checked-focus-visible",
    }:
        root = build.probes["header_split"]
        target = build.probes[
            "header_split_dropdown"
            if state == "split-dropdown-checked-focus-visible"
            else "header_split_main"
        ]
        build.window.set_focus_visible(True)
        target.grab_focus()
    elif state == "suggested-focus-visible":
        build.window.set_focus_visible(True)
        build.probes["header_suggested"].grab_focus()
    elif state == "destructive-focus-visible":
        build.window.set_focus_visible(True)
        build.probes["header_destructive_main"].grab_focus()
    elif state == "path-active":
        build.probes["header_path_1"].set_state_flags(Gtk.StateFlags.ACTIVE, False)
    elif state == "path-focus-visible":
        build.window.set_focus_visible(True)
        build.probes["header_path_1"].grab_focus()
    elif state in {"suggested-disabled", "destructive-disabled"}:
        role = state.removesuffix("-disabled")
        build.probes[f"header_{role}"].set_sensitive(False)
    elif state in {"suggested-backdrop", "destructive-backdrop"}:
        role = state.removesuffix("-backdrop")
        root = build.probes[f"header_{role}"]
        root.set_state_flags(Gtk.StateFlags.BACKDROP, False)
        for widget in (root, *_descendants(root)):
            widget.set_state_flags(Gtk.StateFlags.BACKDROP, False)


def render_toolbar(
    css: str,
    *,
    state: str = "rest",
    direction: str = "ltr",
) -> Gallery:
    """Render the dedicated GTK 4 toolbar fixture in one terminal state."""
    from PIL import Image

    Adw.init()
    display = Gdk.Display.get_default()
    if display is None:
        raise RuntimeError("no GDK display for the contract gallery")
    # A state change eases in; a frame taken mid-transition is not the state.
    Gtk.Settings.get_for_display(display).props.gtk_enable_animations = False
    if direction not in {"ltr", "rtl"}:
        raise ValueError(f"unsupported toolbar direction: {direction}")

    provider = Gtk.CssProvider()
    errors: list[str] = []
    provider.connect(
        "parsing-error",
        lambda _provider, _section, error: errors.append(error.message),
    )
    provider.load_from_string(css)
    Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_USER)

    text_direction = Gtk.TextDirection.LTR if direction == "ltr" else Gtk.TextDirection.RTL
    previous_direction = Gtk.Widget.get_default_direction()
    Gtk.Widget.set_default_direction(text_direction)
    try:
        build = _build_toolbar_window()
    finally:
        Gtk.Widget.set_default_direction(previous_direction)
    # Constructing under the locale direction is what real applications do.
    # Pin it on the already-created public tree before restoring the process
    # default so later cached renders cannot rewrite inherited RTL back to LTR.
    for widget in (build.window, *_descendants(build.window)):
        Gtk.Widget.set_direction(widget, text_direction)
    paintable = Gtk.WidgetPaintable(widget=build.window)
    build.window.present()

    result: dict[str, object] = {}
    watchdog_id: int | None = None

    def quit_loop() -> None:
        nonlocal watchdog_id
        if watchdog_id is not None:
            GLib.source_remove(watchdog_id)
            watchdog_id = None
        loop.quit()

    def capture() -> bool:
        try:
            _register_native_window_control(build)
        except AssertionError as error:
            result["error"] = str(error)
            quit_loop()
            return False

        snapshot = Gtk.Snapshot()
        paintable.snapshot(snapshot, TOOLBAR_WIDTH, TOOLBAR_HEIGHT)
        node = snapshot.to_node()
        if node is None:
            result["error"] = "the toolbar gallery produced no render node"
            quit_loop()
            return False
        renderer = Gsk.CairoRenderer.new()
        renderer.realize_for_display(display)
        texture = renderer.render_texture(
            node,
            Graphene.Rect().init(0, 0, TOOLBAR_WIDTH, TOOLBAR_HEIGHT),
        )
        result["png"] = texture.save_to_png_bytes().get_data()
        result["regions"] = {
            name: region
            for name, widget in build.probes.items()
            if (region := _region_of(widget, build.window)) is not None
        }
        result["scale_factor"] = build.window.get_scale_factor()
        result["node_paths"] = {
            name: _node_path(build.node_roots[name], widget)
            for name, widget in build.probes.items()
        }
        result["state_flags"] = {
            name: frozenset(_state_names(widget)) for name, widget in build.probes.items()
        }
        renderer.unrealize()
        quit_loop()
        return False

    def timeout() -> bool:
        nonlocal watchdog_id
        watchdog_id = None
        result["error"] = "the toolbar gallery timed out"
        loop.quit()
        return False

    loop = GLib.MainLoop()
    GLib.timeout_add(100, lambda: (_apply_terminal_state(build, state), False)[1])
    GLib.timeout_add(350, capture)
    watchdog_id = GLib.timeout_add(8000, timeout)
    loop.run()

    build.window.destroy()
    Gtk.StyleContext.remove_provider_for_display(display, provider)

    if errors:
        raise AssertionError(f"generated CSS failed to parse: {errors[0]}")
    if "png" not in result:
        raise AssertionError(result.get("error", "the toolbar gallery never rendered"))

    pixels = Image.open(BytesIO(result["png"])).convert("RGB")
    return Gallery(
        pixels=pixels,
        regions=result["regions"],
        scale_factor=result["scale_factor"],
        node_paths=result["node_paths"],
        state_flags=result["state_flags"],
    )


def _state_names(widget: Gtk.Widget) -> list[str]:
    flags = widget.get_state_flags()
    known = (
        ("active", Gtk.StateFlags.ACTIVE),
        ("hover", Gtk.StateFlags.PRELIGHT),
        ("disabled", Gtk.StateFlags.INSENSITIVE),
        ("focused", Gtk.StateFlags.FOCUSED),
        ("backdrop", Gtk.StateFlags.BACKDROP),
        ("checked", Gtk.StateFlags.CHECKED),
        ("focus-visible", Gtk.StateFlags.FOCUS_VISIBLE),
        ("focus-within", Gtk.StateFlags.FOCUS_WITHIN),
        ("rtl", Gtk.StateFlags.DIR_RTL),
    )
    return [name for name, flag in known if flags & flag]


def run_toolbar_app(
    css: str,
    *,
    dark: bool = False,
    direction: str,
    allocation_path: str | None,
    journey_path: str | None,
    width: int = 600,
    height: int = 340,
) -> int:
    """Run the named toolbar fixture until the private session closes it."""
    import json
    from pathlib import Path

    if direction not in {"ltr", "rtl"}:
        raise ValueError(f"unsupported toolbar direction: {direction}")

    Adw.init()
    provider = Gtk.CssProvider()
    errors: list[str] = []
    provider.connect(
        "parsing-error",
        lambda _provider, _section, error: errors.append(error.message),
    )
    provider.load_from_string(css)
    if errors:
        raise AssertionError(f"generated CSS failed to parse: {errors[0]}")

    application = Adw.Application(
        application_id="io.github.bigstyle.ToolbarGallery",
        flags=Gio.ApplicationFlags.NON_UNIQUE,
    )
    holder: dict[str, object] = {}
    text_direction = Gtk.TextDirection.LTR if direction == "ltr" else Gtk.TextDirection.RTL

    def append_journey(line: str) -> None:
        if journey_path is None:
            return
        path = Path(journey_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(f"{line}\n")

    def activate(app: Adw.Application) -> None:
        force_color_scheme(dark)
        if "build" in holder:
            holder["build"].window.present()
            return

        previous_direction = Gtk.Widget.get_default_direction()
        Gtk.Widget.set_default_direction(text_direction)
        try:
            build = _build_toolbar_window(
                application=app,
                width=width,
                height=height,
            )
        finally:
            Gtk.Widget.set_default_direction(previous_direction)
        for widget in (build.window, *_descendants(build.window)):
            Gtk.Widget.set_direction(widget, text_direction)

        display = build.window.get_display()
        Gtk.StyleContext.add_provider_for_display(
            display,
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_USER,
        )
        holder["build"] = build
        holder["display"] = display

        def probe_name(widget: Gtk.Widget | None) -> str:
            if widget is None:
                return "none"
            names = sorted(name for name, candidate in build.probes.items() if candidate is widget)
            return names[0] if names else widget.get_css_name()

        def record_focus(*_args: object) -> None:
            focus = build.window.get_focus()
            split_roots = " ".join(
                f"{location}-split-root="
                f"{','.join(_state_names(build.probes[f'{location}_split'])) or '-'}"
                for location in ("header", "toolbar")
            )
            append_journey(
                "focus="
                f"{probe_name(focus)} "
                f"flags={','.join(_state_names(focus)) if focus is not None else '-'} "
                f"{split_roots}"
            )

        def record_status(*_args: object) -> None:
            append_journey(f"status={build.probes['status'].get_label()}")

        build.window.connect("notify::focus-widget", record_focus)
        build.probes["status"].connect("notify::label", record_status)
        for location in ("header", "toolbar"):
            for role in (
                "text",
                "toggle",
                "menu_child",
                "split",
                "split_main",
                "split_dropdown",
            ):
                name = f"{location}_{role}"
                widget = build.probes[name]
                widget.connect(
                    "state-flags-changed",
                    lambda changed, _previous, probe=name: append_journey(
                        f"state={probe}:{','.join(_state_names(changed)) or '-'}"
                    ),
                )

        build.window.present()

        def publish_fixture() -> bool:
            _register_native_window_control(build)
            if allocation_path is not None:
                path = Path(allocation_path)
                path.parent.mkdir(parents=True, exist_ok=True)
                regions = {
                    name: region
                    for name, widget in build.probes.items()
                    if (region := _region_of(widget, build.window)) is not None
                }
                payload = {
                    "direction": direction,
                    "scale_factor": build.window.get_scale_factor(),
                    "window": {
                        "width": build.window.get_width(),
                        "height": build.window.get_height(),
                    },
                    "regions": {
                        name: {
                            "x": region.x,
                            "y": region.y,
                            "width": region.width,
                            "height": region.height,
                        }
                        for name, region in regions.items()
                    },
                    "node_paths": {
                        name: [
                            {
                                "name": node.name,
                                "classes": sorted(node.classes),
                            }
                            for node in _node_path(build.node_roots[name], widget)
                        ]
                        for name, widget in build.probes.items()
                    },
                }
                path.write_text(
                    json.dumps(payload, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8",
                )
            append_journey("ready")
            record_focus()
            return False

        GLib.timeout_add(500, publish_fixture)

    def shutdown(_app: Adw.Application) -> None:
        display = holder.get("display")
        if display is not None:
            Gtk.StyleContext.remove_provider_for_display(display, provider)

    application.connect("activate", activate)
    application.connect("shutdown", shutdown)
    return application.run(["bigstyle-toolbar-gallery"])


def _toolbar_cli(argv: list[str] | None = None) -> int:
    import argparse

    from bigstyle.depth import DepthPreferences, Look
    from bigstyle.gtk import generate_gtk4_css
    from bigstyle.model import AppearanceProfile, ThemeVariant

    parser = argparse.ArgumentParser(description="Run the private GTK 4 toolbar gallery")
    parser.add_argument("--toolbar-live", action="store_true", required=True)
    parser.add_argument(
        "--variant", choices=[variant.value for variant in ThemeVariant], required=True
    )
    parser.add_argument("--depth", choices=[look.value for look in Look], required=True)
    parser.add_argument("--direction", choices=["ltr", "rtl"], default="ltr")
    parser.add_argument("--allocation-json")
    parser.add_argument("--journey-log")
    parser.add_argument("--window-width", type=int, default=600)
    parser.add_argument("--window-height", type=int, default=340)
    args = parser.parse_args(argv)

    css = generate_gtk4_css(
        AppearanceProfile.defaults(ThemeVariant(args.variant)),
        DepthPreferences(look=Look(args.depth)),
    )
    return run_toolbar_app(
        css,
        dark=ThemeVariant(args.variant) is ThemeVariant.DARK,
        direction=args.direction,
        allocation_path=args.allocation_json,
        journey_path=args.journey_log,
        width=args.window_width,
        height=args.window_height,
    )


if __name__ == "__main__":
    raise SystemExit(_toolbar_cli())
