"""The settings other programs read, and how running programs learn they changed.

Qt and KWin read `kdeglobals` and `big-qt-themerc`. GTK reads its `settings.ini`
files when it starts and the `org.gnome.desktop.interface` GSettings keys
while it runs. BigStyle writes all of them itself, so the desktop needs no
Plasma tool in between.

Running programs are told over D-Bus: Qt applications reload the palette,
fonts, style and icons on the KDE signals, big-qt-theme and KWin on their own.
GTK 3 applications reload BigStyle's stylesheet through its GTK module once
the session has loaded it: `gtk.css` brings every GTK 3 program the flat style,
which no later style lacks a rule of, and the module lays the whole style over
it and keeps that current. GTK 4 parses its stylesheet again whenever the
portal reports a new color scheme or contrast, so a flip of high contrast
reloads it where the portal reads that from GSettings.
"""

import hashlib
import os
import signal
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

from bigstyle.blur import blur_settings
from bigstyle.compositor import (
    compositor_config_path,
    decorations,
    reduced_by_default,
    session_compositor,
    window_frame,
    with_decorations,
    without_decorations,
)
from bigstyle.contrast import WIDE_CARET_ASPECT, high_contrast
from bigstyle.corners import window_radius
from bigstyle.depth import (
    DepthPreferences,
    Look,
    encode_depth_preferences,
    load_depth_preferences,
)
from bigstyle.firefox import firefox_edits, firefox_undo
from bigstyle.flatpak import without_overrides
from bigstyle.fontconfig import (
    SKELETON,
    aliases_documents,
    render_block,
    with_block,
    without_block,
)
from bigstyle.gtk import (
    FRAME_STYLESHEET,
    ensure_frame_import,
    ensure_import,
    generate_gtk3_contrast_css,
    generate_gtk3_css,
    generate_gtk4_sheet,
    generate_reduced_css,
    legacy_theme,
    remove_import,
    window_frame_css,
)
from bigstyle.icon_accent import accent_overlay, stale_overlays
from bigstyle.icons import icon_set_base, resolve_icon_set
from bigstyle.kde import CONTRAST_SCHEME_NAME, THEME_NAME, generate_kde_scheme
from bigstyle.keyfile import Changes, read_groups
from bigstyle.model import AppearanceProfile, ColorRole, ThemeVariant
from bigstyle.qt_theme import decoration_changes, platform_theme_environment, qt_theme_changes
from bigstyle.schemes import KATE_THEME, kate_theme
from bigstyle.storage import (
    atomic_remove,
    atomic_write,
    encode_profile,
    load_profile,
    read_text,
)
from bigstyle.transaction import (
    ApplyState,
    Edit,
    Plan,
    UserPaths,
    reapply_edits,
    status,
    writer_lock,
)
from bigstyle.typography import (
    FONT_DPI_UNSET,
    STOCK_INTERFACE_FAMILY,
    STOCK_SIZE,
    FontFace,
    FontRendering,
    FontRole,
    FontSpec,
    HintStyle,
    SubpixelOrder,
    Typography,
    derived_face,
    rendering_targets,
)

GTK3_MODULE = "bigstyle-gtk3"
# What the module loads; `gtk.css` imports the flat `bigstyle.css`.
GTK3_LIVE_STYLESHEET = "bigstyle-live.css"
# What it loads instead while high contrast is on.
GTK3_CONTRAST_STYLESHEET = "bigstyle-contrast.css"
# The square outline GTK windows wear while big-compositor's "Reduce visual
# effects" is on: the GTK 3 module loads it, and GTK 4's frame stylesheet holds it.
REDUCED_STYLESHEET = "bigstyle-reduced.css"
INTERFACE_SCHEMA = "org.gnome.desktop.interface"
A11Y_SCHEMA = "org.gnome.desktop.a11y.interface"
_GTK_SETTINGS = "Settings"


def kdeglobals_path(paths: UserPaths) -> Path:
    return paths.config_home / "kdeglobals"


def _gtk_paths(paths: UserPaths, version: str) -> tuple[Path, Path, Path]:
    """Return the stylesheet, the user stylesheet and the settings file of one GTK."""
    directory = paths.config_home / f"gtk-{version}"
    return directory / "bigstyle.css", directory / "gtk.css", directory / "settings.ini"


def _legacy_theme_kept(css: str, kept: str | None) -> str:
    """Return what restore puts back of the earlier theme tool's part: the first one found."""
    return kept or legacy_theme(css)


def _fontconfig_path(paths: UserPaths) -> Path:
    return paths.config_home / "fontconfig" / "fonts.conf"


def scheme_path(paths: UserPaths, name: str = THEME_NAME) -> Path:
    return paths.data_home / "color-schemes" / f"{name}.colors"


def _variant_text(value: str) -> str:
    """Return `value` as GVariant text for a string."""
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


# Qt 6 stores weights from 100 to 900 and Qt 5 from 0 to 99.
_WEIGHT_NAMES = {
    100: "Thin",
    200: "ExtraLight",
    300: "Light",
    500: "Medium",
    600: "SemiBold",
    700: "Bold",
    800: "ExtraBold",
    900: "Black",
    25: "Light",
    57: "Medium",
    63: "SemiBold",
    75: "Bold",
    87: "Black",
}


def pango_font(spec: FontSpec) -> str:
    """Return a font record the way GTK names it: `Family, Style Size`."""
    style = ""
    if len(spec.tail) >= 14 and spec.tail[-1] and not spec.tail[-1].lstrip("-").isdigit():
        style = spec.tail[-1]
    elif len(spec.tail) >= 3 and spec.tail[2].isdigit():
        style = _WEIGHT_NAMES.get(int(spec.tail[2]), "")
    return f"{spec.family}, {style} {spec.size}" if style else f"{spec.family}, {spec.size}"


def _font_specs(typography: Typography, kdeglobals: str) -> dict[FontRole, FontSpec]:
    """Return each role's new font record, keeping the weight and style already stored."""
    groups = read_groups(kdeglobals)
    specs = {}
    for role in FontRole:
        group, key = role.config_key
        face = typography.face(role)
        try:
            current = FontSpec.parse(groups.get(group, {})[key])
        except KeyError, ValueError:
            current = FontSpec(face.family, face.size)
        specs[role] = current.with_face(face.family, face.size)
    return specs


def _icon_theme(
    profile: AppearanceProfile,
    icon_set: str | None,
    kdeglobals: str,
    environment: Mapping[str, str],
) -> str | None:
    """Return the icon theme to name, or None to leave the desktop's alone.

    Papirus-style sets bake their glyph color, so a dark theme names the
    set's dark sibling. The desktop's own set is read back through its
    accent overlay, which the next apply replaces.
    """
    chosen = icon_set or read_groups(kdeglobals).get("Icons", {}).get("Theme")
    return resolve_icon_set(chosen, profile, environment) if chosen else None


def _scheme_changes(scheme: str) -> Changes:
    """Return the `kdeglobals` keys a color scheme puts there, as Plasma applies one."""
    changes: dict[str, dict[str, str | None]] = {
        group: dict(values)
        for group, values in read_groups(scheme).items()
        if group not in ("", "General")
    }
    changes["General"] = {
        "ColorScheme": THEME_NAME,
        # Plasma reapplies a scheme whose file differs from this hash.
        "ColorSchemeHash": hashlib.sha1(scheme.encode(), usedforsecurity=False).hexdigest(),
    }
    return changes


def _merge(*parts: Changes) -> Changes:
    merged: dict[str, dict[str, str | None]] = {}
    for part in parts:
        for group, values in part.items():
            merged.setdefault(group, {}).update(values)
    return merged


def _typography_changes(typography: Typography, kdeglobals: str) -> tuple[Changes, Changes]:
    """Return the `kdeglobals` and GTK `settings.ini` keys for a typography."""
    specs = _font_specs(typography, kdeglobals)
    kde: dict[str, dict[str, str | None]] = {}
    for role, spec in specs.items():
        group, key = role.config_key
        kde.setdefault(group, {})[key] = spec.serialize()
    for group, key, value in rendering_targets(typography.rendering):
        kde.setdefault(group, {})[key] = value
    rendering = typography.rendering
    gtk: Changes = {
        _GTK_SETTINGS: {
            "gtk-font-name": pango_font(specs[FontRole.INTERFACE]),
            "gtk-xft-antialias": "1" if rendering.antialias else "0",
            "gtk-xft-hinting": "0" if rendering.hint_style is HintStyle.NONE else "1",
            "gtk-xft-hintstyle": rendering.hint_style.xft_value,
            "gtk-xft-rgba": rendering.subpixel.value if rendering.uses_subpixel else "none",
            "gtk-xft-dpi": (
                str(rendering.force_dpi * 1024) if rendering.force_dpi != FONT_DPI_UNSET else None
            ),
        }
    }
    return kde, gtk


def _interface_settings(
    profile: AppearanceProfile,
    typography: Typography | None,
    icon_theme: str | None,
    kdeglobals: str,
) -> dict[str, str]:
    dark = profile.variant is ThemeVariant.DARK
    settings = {
        "color-scheme": _variant_text("prefer-dark" if dark else "prefer-light"),
        "gtk-theme": _variant_text("adw-gtk3-dark" if dark else "adw-gtk3"),
    }
    if icon_theme:
        settings["icon-theme"] = _variant_text(icon_theme)
    if typography is not None:
        specs = _font_specs(typography, kdeglobals)
        rendering = typography.rendering
        antialiasing = "none"
        if rendering.antialias:
            antialiasing = "rgba" if rendering.uses_subpixel else "grayscale"
        settings.update(
            {
                "font-name": _variant_text(pango_font(specs[FontRole.INTERFACE])),
                "monospace-font-name": _variant_text(pango_font(specs[FontRole.MONOSPACE])),
                "font-antialiasing": _variant_text(antialiasing),
                "font-hinting": _variant_text(rendering.hint_style.value),
            }
        )
        if rendering.uses_subpixel:
            settings["font-rgba-order"] = _variant_text(rendering.subpixel.value)
    return settings


def _gtk_settings(profile: AppearanceProfile, icon_theme: str | None) -> Changes:
    dark = profile.variant is ThemeVariant.DARK
    values: dict[str, str | None] = {
        "gtk-theme-name": "adw-gtk3-dark" if dark else "adw-gtk3",
        "gtk-application-prefer-dark-theme": "true" if dark else "false",
    }
    if icon_theme:
        values["gtk-icon-theme-name"] = icon_theme
    return {_GTK_SETTINGS: values}


def environment_path(paths: UserPaths) -> Path:
    return paths.config_home / "environment.d" / "60-bigstyle.conf"


# Read by the session at login. GTK3_MODULES reaches GTK 3 alone: GTK 2 reads
# GTK_MODULES too and warns that it cannot find the module.
GTK3_ENVIRONMENT = f"GTK3_MODULES=${{GTK3_MODULES:+$GTK3_MODULES:}}{GTK3_MODULE}\n"


# KTextEditor programs that keep their color theme in a file of their own.
_KTEXTEDITOR_PROGRAMS = ("katerc", "kwriterc")
# The themes KTextEditor picks by itself; any other was somebody's choice.
_STOCK_KATE_THEMES = frozenset({"Breeze Light", "Breeze Dark", KATE_THEME})


def kate_theme_path(paths: UserPaths) -> Path:
    return paths.data_home / "org.kde.syntax-highlighting" / "themes" / "bigstyle.theme"


def _kate_changes(paths: UserPaths) -> dict[Path, Changes]:
    """Point KTextEditor programs at BigStyle's theme, unless one was chosen."""
    changes: dict[Path, Changes] = {}
    for name in _KTEXTEDITOR_PROGRAMS:
        path = paths.config_home / name
        renderer = read_groups(read_text(path)).get("KTextEditor Renderer", {})
        automatic = renderer.get("Auto Color Theme Selection", "true") == "true"
        if automatic or renderer.get("Color Theme", KATE_THEME) in _STOCK_KATE_THEMES:
            changes[path] = {
                "KTextEditor Renderer": {
                    "Auto Color Theme Selection": "false",
                    "Color Theme": KATE_THEME,
                }
            }
    return changes


def style_plan(
    paths: UserPaths,
    profile: AppearanceProfile,
    depth: DepthPreferences,
    typography: Typography | None = None,
    icon_set: str | None = None,
    environment: Mapping[str, str] | None = None,
) -> Plan:
    """Return every file and key one style writes.

    `typography` None leaves the fonts alone; `icon_set` None keeps the
    desktop's icon set and only moves it to the sibling that suits the theme.
    """
    source = os.environ if environment is None else environment
    kdeglobals = read_text(kdeglobals_path(paths))
    gtk3_css, gtk3_user, gtk3_settings = _gtk_paths(paths, "3.0")
    gtk3_live = gtk3_css.with_name(GTK3_LIVE_STYLESHEET)
    gtk3_contrast = gtk3_css.with_name(GTK3_CONTRAST_STYLESHEET)
    gtk4_css, gtk4_user, gtk4_settings = _gtk_paths(paths, "4.0")
    scheme = generate_kde_scheme(profile, depth=depth)
    icon_theme = _icon_theme(profile, icon_set, kdeglobals, source)
    # GTK reads the set's accent parts from an overlay. KDE paints them itself
    # but is given the overlay too: kde-gtk-config copies its icon theme to GTK.
    overlay = (
        accent_overlay(icon_theme, profile.color(ColorRole.HIGHLIGHT), paths.data_home, source)
        if icon_theme
        else {}
    )
    overlay_index = next((path for path in overlay if path.name == "index.theme"), None)
    named_icon_theme = overlay_index.parent.name if overlay_index else icon_theme
    stale = stale_overlays(paths.data_home, overlay_index.parent if overlay_index else None)

    kde_changes: list[Changes] = [
        _scheme_changes(scheme),
        {"KDE": {"widgetStyle": "Big"}},
    ]
    gtk3_changes: list[Changes] = [_gtk_settings(profile, named_icon_theme)]
    gtk4_changes: list[Changes] = [
        _gtk_settings(profile, named_icon_theme),
        # In "automatic" GTK 4 ignores the hinting set beside it, and text at
        # 96 dpi loses the stems hinting snaps to the pixel grid. The portal's
        # font-rendering key does not reach GTK; only settings.ini does.
        {_GTK_SETTINGS: {"gtk-font-rendering": "manual"}},
        # A setting, not a style: GTK 4 reads it once, so the caret is wide always.
        {_GTK_SETTINGS: {"gtk-cursor-aspect-ratio": str(WIDE_CARET_ASPECT)}},
    ]
    if named_icon_theme:
        kde_changes.append({"Icons": {"Theme": named_icon_theme}})
    edits = {
        gtk3_user: Edit(ensure_import, _legacy_theme_kept),
        gtk4_user: Edit(lambda css: ensure_import(css, frame=True), _legacy_theme_kept),
    }
    # Only where the compositor keeps a configuration: its file is not
    # BigStyle's to create. One kept from an earlier session follows too, so
    # the next session opens in the theme.
    compositor = compositor_config_path(paths)
    compositor_text = read_text(compositor)
    if compositor.is_file():
        keys = decorations(profile, window_radius(profile.corner_radius), depth)
        edits[compositor] = Edit(lambda text: with_decorations(text, keys))
        try:
            compositor_text = with_decorations(compositor_text, keys)
        except ValueError as error:
            raise ValueError(f"{compositor}: {error}") from error
    gtk4_reduced = generate_reduced_css(depth, gtk4=True)
    edits.update(
        firefox_edits(
            paths,
            profile,
            depth,
            compositor_shadows=session_compositor(source) == "big-compositor",
        )
    )
    if typography is not None:
        kde_typography, gtk_typography = _typography_changes(typography, kdeglobals)
        kde_changes.append(kde_typography)
        gtk3_changes.append(gtk_typography)
        gtk4_changes.append(gtk_typography)
        block = render_block(typography)
        edits[_fontconfig_path(paths)] = Edit(lambda text: with_block(text, block))
    decoration = decoration_changes(source)

    return Plan(
        files={
            paths.profile: encode_profile(profile),
            paths.depth_preferences: encode_depth_preferences(depth),
            gtk3_css: generate_gtk3_css(profile, replace(depth, look=Look.FLAT)).encode(),
            gtk3_live: generate_gtk3_css(profile, depth).encode(),
            gtk3_contrast: generate_gtk3_contrast_css(profile, depth).encode(),
            gtk3_css.with_name(REDUCED_STYLESHEET): generate_reduced_css(
                depth, gtk4=False
            ).encode(),
            gtk4_css: generate_gtk4_sheet(profile, depth).encode(),
            gtk4_css.with_name(REDUCED_STYLESHEET): gtk4_reduced.encode(),
            gtk4_css.with_name(FRAME_STYLESHEET): _frame_css(
                compositor_text, gtk4_reduced, source
            ).encode(),
            scheme_path(paths): scheme.encode(),
            scheme_path(paths, CONTRAST_SCHEME_NAME): generate_kde_scheme(
                high_contrast(profile, depth), CONTRAST_SCHEME_NAME, depth=depth
            ).encode(),
            environment_path(paths): (GTK3_ENVIRONMENT + platform_theme_environment()).encode(),
            kate_theme_path(paths): kate_theme(profile, profile.surface_opacity.window).encode(),
            # Present while anything lets the desktop through, so a solid
            # theme asks for no blur.
            paths.blur: (
                blur_settings(
                    window_radius(profile.corner_radius),
                    windows=profile.surface_opacity.window < 100,
                    menus=profile.surface_opacity.menus < 100,
                )
                if min(profile.surface_opacity.to_dict().values()) < 100
                else None
            ),
            **stale,
            **overlay,
        },
        keys={
            kdeglobals_path(paths): _merge(*kde_changes),
            paths.config_home / "big-qt-themerc": qt_theme_changes(profile, depth),
            gtk3_settings: _merge(*gtk3_changes),
            gtk4_settings: _merge(*gtk4_changes),
            **_kate_changes(paths),
            **({paths.config_home / "kwinrc": decoration} if decoration else {}),
        },
        edits=edits,
        settings=_interface_settings(profile, typography, named_icon_theme, kdeglobals),
    )


def _frame_css(compositor_text: str, reduced: str, environment: Mapping[str, str]) -> str:
    """Return big-compositor's window frame for GTK 4, empty in any other session."""
    if session_compositor(environment) != "big-compositor":
        return ""
    return window_frame_css(window_frame(compositor_text, reduced_by_default(environment)), reduced)


# A change to `config.toml` while the frame is written starts nothing: the
# path unit watches no file while its service runs. A change seen meanwhile
# is read again, up to this many times in one run.
_FRAME_ROUNDS = 4


# A slider drag in the compositor's settings rewrites `config.toml` at each
# step, and each frame change has every GTK 4 program parse its styles again:
# the frame waits until the file has been still this long, at most the limit.
_FRAME_QUIET = 0.25
_FRAME_QUIET_LIMIT = 2.0


def _wait_quiet(path: Path) -> None:
    """Return once `path` has not changed for `_FRAME_QUIET`, or at the limit."""
    deadline = time.monotonic() + _FRAME_QUIET_LIMIT
    last = _file_identity(path)
    since = time.monotonic()
    while time.monotonic() < deadline:
        time.sleep(0.05)
        now = _file_identity(path)
        if now != last:
            last, since = now, time.monotonic()
        elif time.monotonic() - since >= _FRAME_QUIET:
            return


def _file_identity(path: Path) -> tuple[int, int, int] | None:
    """Return what tells one version of a file from the next, None while there is none."""
    try:
        found = path.stat()
    except FileNotFoundError:
        return None
    return found.st_ino, found.st_mtime_ns, found.st_size


def sync_frame(paths: UserPaths, environment: Mapping[str, str] | None = None) -> bool | None:
    """Write big-compositor's window frame again for GTK 4; whether it changed.

    The compositor's settings rewrite `config.toml` while programs run, and the
    user units run this at each change and at each graphical login;
    running GTK 4 programs then read the new frame. Firefox's menus get the
    shadow rule of this session too, as apply gives them, for the next time
    Firefox starts. With no theme applied, the compositor squaring its frames
    (fewer effects) gives GTK 4 the frame alone, imported from `gtk.css`, and
    it is kept from then on. None when nothing imports the frame, or GTK 4's
    folder is missing: the unit's sandbox cannot create it. OSError when the
    frame changed and no session bus can tell the running programs.
    """
    undo_contrast_flip(paths)
    source = os.environ if environment is None else environment
    config = compositor_config_path(paths)
    changed = False
    for _round in range(_FRAME_ROUNDS):
        seen = _file_identity(config)
        with writer_lock(paths.lock):
            written = _write_frame(paths, source)
        if written is None:
            if not changed:
                return None
            break
        changed = changed or written
        # Outside the lock: an apply or restore meanwhile does not wait on a drag.
        if written:
            _wait_quiet(config)
        if _file_identity(config) == seen:
            break
    if not changed:
        return False
    bus = session_bus(environment)
    if bus is None:
        raise OSError("no session bus to tell running programs the frame changed")
    _reread_gtk4_stylesheet(bus, paths, environment)
    bus.close_sync(None)
    return True


def _write_frame(paths: UserPaths, source: Mapping[str, str]) -> bool | None:
    """Write the frame `config.toml` asks for now; whether anything changed.

    The caller holds the writer lock. None when nothing imports the frame, or
    GTK 4's folder is missing.
    """
    gtk4_css, user_css, _settings = _gtk_paths(paths, "4.0")
    target = gtk4_css.with_name(FRAME_STYLESHEET)
    config = compositor_config_path(paths)
    applied = status(paths) is not ApplyState.NOT_APPLIED
    unthemed = (
        not applied
        and session_compositor(source) == "big-compositor"
        and target.parent.is_dir()
        and window_frame(read_text(config), reduced_by_default(source)).square
    )
    if not target.is_file() and not unthemed:
        return None
    # Without an apply there is no stored square outline: the stock one.
    reduced = (
        read_text(gtk4_css.with_name(REDUCED_STYLESHEET))
        if applied
        else generate_reduced_css(DepthPreferences.defaults(), gtk4=True)
    )
    changed = False
    css = _frame_css(read_text(config), reduced, source)
    if css != read_text(target):
        atomic_write(target, css.encode())
        changed = True
    if unthemed:
        text = read_text(user_css)
        imported = ensure_frame_import(text)
        if imported != text:
            atomic_write(user_css, imported.encode())
            changed = True
    if applied:
        compositor_shadows = session_compositor(source) == "big-compositor"
        profile = load_profile(paths.profile)
        depth = load_depth_preferences(paths.depth_preferences)
        reapply_edits(
            paths, firefox_edits(paths, profile, depth, compositor_shadows=compositor_shadows)
        )
    return changed


def _kept(text: str, created: bool, empty: str) -> str | None:
    """Return `text`, or None for a file BigStyle created that holds no more than `empty`."""
    return None if created and text in ("", empty) else text


def undo_edits(
    paths: UserPaths, roots: tuple[Path, ...]
) -> Callable[[Path], Callable[[str, str, bool], str | None] | None]:
    """Return how to take BigStyle's block back out of a file that holds one, by its path.

    A file is known by its place under one of `roots`, those of the record
    naming it, so a file an apply wrote in a session with other XDG directories
    is known too. Each takes the file's text, what apply displaced from it and
    whether BigStyle created the file, and gives None for a created file left
    with no more than BigStyle started it with.
    """
    known: dict[Path, Callable[[str], str]] = {
        _gtk_paths(paths, "3.0")[1].relative_to(paths.config_home): remove_import,
        _gtk_paths(paths, "4.0")[1].relative_to(paths.config_home): remove_import,
        _fontconfig_path(paths).relative_to(paths.config_home): without_block,
        compositor_config_path(paths).relative_to(paths.config_home): without_decorations,
    }
    # What a file holds when BigStyle created it, besides what restore takes out.
    started = {_fontconfig_path(paths).relative_to(paths.config_home): SKELETON}
    overrides = paths.flatpak_overrides.relative_to(paths.data_home)
    # Every Firefox root lies under one of the roots.
    firefox = firefox_undo(roots)

    def undo(path: Path) -> Callable[[str, str, bool], str | None] | None:
        # is_relative_to reads `..` as written, so a path that climbs is never known.
        if ".." in path.parts:
            return None
        places = [path.relative_to(root) for root in roots if path.is_relative_to(root)]
        # The person's grants go back into the `filesystems` list where they stood.
        if overrides in places:
            return lambda text, displaced, created: _kept(
                without_overrides(text, displaced), created, ""
            )
        take_out = next((known[place] for place in places if place in known), None)
        take_out = take_out or firefox(path)
        if take_out is None:
            return None
        # Only `gtk.css` displaces any text: the earlier theme tool's opening part.
        empty = next((started[place] for place in places if place in started), "")
        # A file a cut apply never reached, or a cut restore already did, still opens with it.
        return lambda text, displaced, created: _kept(
            displaced + take_out(text.removeprefix(displaced)), created, empty
        )

    return undo


def capture_typography(paths: UserPaths, interface: FontFace | None = None) -> Typography:
    """Return the typography the desktop's files hold, with stock values for what they lack.

    `interface` stands in for an interface font `kdeglobals` does not name:
    the face the toolkit draws in, which outside Plasma is what is on screen.
    """
    groups = read_groups(read_text(kdeglobals_path(paths)))

    def spec(role: FontRole, fallback: FontFace) -> FontFace:
        group, key = role.config_key
        try:
            stored = FontSpec.parse(groups.get(group, {})[key])
        except KeyError, ValueError:
            return fallback
        return FontFace(stored.family, stored.size)

    interface = spec(FontRole.INTERFACE, interface or FontFace(STOCK_INTERFACE_FAMILY, STOCK_SIZE))
    faces: dict[FontRole, FontFace] = {
        role: spec(role, derived_face(role, interface))
        for role in FontRole
        if role is not FontRole.INTERFACE
    }
    general = groups.get("General", {})
    try:
        dpi = int(general.get("forceFontDPI", "0"))
        rendering = FontRendering(
            antialias=general.get("XftAntialias", "true").lower() != "false",
            hint_style=HintStyle.from_xft(general.get("XftHintStyle", "hintslight")),
            subpixel=SubpixelOrder.parse(general.get("XftSubPixel", "none")),
            force_dpi=dpi,
        )
    except ValueError:
        rendering = FontRendering()
    return Typography(
        faces={FontRole.INTERFACE: interface, **faces},
        rendering=rendering,
        document_families=aliases_documents(read_text(_fontconfig_path(paths))),
    )


def capture_icon_set(paths: UserPaths, fallback: str = "") -> str:
    """Return the icon set family the desktop names, or an empty string.

    `fallback` is the set the toolkit draws when `kdeglobals` names none.
    """
    current = read_groups(read_text(kdeglobals_path(paths))).get("Icons", {}).get("Theme")
    current = current or fallback
    return icon_set_base(current) if current else ""


class GSettings:
    """GSettings keys, by name in `org.gnome.desktop.interface` or as `schema/key`.

    Nothing is reachable when the interface schema is missing; a key of a
    schema that is not installed reads as unset and is never written.
    """

    def __init__(self, environment: Mapping[str, str] | None = None) -> None:
        from gi.repository import Gio

        source = os.environ if environment is None else environment
        self._schemas = Gio.SettingsSchemaSource.get_default()
        # Gio aborts the process on an unknown schema, so it is looked up first;
        # without a session bus dconf cannot store anything.
        self._available = bool(source.get("DBUS_SESSION_BUS_ADDRESS")) and (
            self._lookup(INTERFACE_SCHEMA) is not None
        )
        self._settings: dict[str, Any] = {}

    def _lookup(self, schema: str) -> Any | None:
        return None if self._schemas is None else self._schemas.lookup(schema, True)

    def _key(self, key: str) -> tuple[Any, str] | None:
        if not self._available:
            return None
        from gi.repository import Gio

        schema, _, name = key.rpartition("/")
        schema = schema or INTERFACE_SCHEMA
        found = self._lookup(schema)
        if found is None or not found.has_key(name):
            return None
        settings = self._settings.get(schema)
        if settings is None:
            settings = self._settings[schema] = Gio.Settings.new(schema)
        return settings, name

    @property
    def available(self) -> bool:
        return self._available

    def read(self, key: str) -> str | None:
        found = self._key(key)
        if found is None:
            return None
        settings, name = found
        value = settings.get_user_value(name)
        return None if value is None else value.print_(False)

    def write(self, key: str, value: str | None) -> None:
        found = self._key(key)
        if found is None:
            return
        from gi.repository import GLib

        settings, name = found
        if value is None:
            settings.reset(name)
        else:
            settings.set_value(name, GLib.Variant.parse(None, value, None, None))
        # A short-lived process exits before the backend writes on its own.
        settings.sync()


def session_bus(environment: Mapping[str, str] | None = None) -> Any | None:
    """Connect to the session bus the environment names, or return None.

    Only the named one: Gio would otherwise fall back to the bus in
    `$XDG_RUNTIME_DIR`, which belongs to whatever desktop is running.
    """
    from gi.repository import Gio, GLib

    address = (os.environ if environment is None else environment).get("DBUS_SESSION_BUS_ADDRESS")
    if not address:
        return None
    flags = (
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
        | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
    )
    try:
        return Gio.DBusConnection.new_for_address_sync(address, flags, None, None)
    except GLib.Error:
        return None


def notify_desktop(
    paths: UserPaths,
    *,
    fonts: bool,
    icons: bool,
    environment: Mapping[str, str] | None = None,
) -> bool:
    """Tell running programs the style changed; False when there is no session bus."""
    from gi.repository import GLib

    bus = session_bus(environment)
    if bus is None:
        return False

    def emit(path: str, interface: str, signal: str, parameters: GLib.Variant | None) -> None:
        bus.emit_signal(None, path, interface, signal, parameters)

    kde_settings = "org.kde.KGlobalSettings"
    # KGlobalSettings change types: 0 palette, 1 fonts, 2 style, 4 icons.
    if icons:
        # KIconLoader reloads on iconChanged with the set the Qt platform theme
        # names, which rereads it only on IconChanged; without it a running
        # program reloads the overlay just removed and draws the stock set.
        # The set loads before the palette changes: Dolphin redraws its view
        # icons only then.
        emit("/KGlobalSettings", kde_settings, "notifyChange", GLib.Variant("(ii)", (4, 0)))
        emit("/KIconLoader", "org.kde.KIconLoader", "iconChanged", GLib.Variant("(i)", (0,)))
    emit("/KGlobalSettings", kde_settings, "notifyChange", GLib.Variant("(ii)", (0, 0)))
    emit("/KGlobalSettings", kde_settings, "notifyChange", GLib.Variant("(ii)", (2, 0)))
    if fonts:
        emit("/KGlobalSettings", kde_settings, "notifyChange", GLib.Variant("(ii)", (1, 0)))
    # KConfigWatcher's signal: KWin rereads the title bar palette only on this.
    groups = read_groups(read_text(kdeglobals_path(paths)))
    changed = {group: [key.encode() for key in keys] for group, keys in groups.items()}
    emit(
        "/kdeglobals",
        "org.kde.kconfig.notify",
        "ConfigChanged",
        GLib.Variant("(a{saay})", (changed,)),
    )
    emit("/BigQtThemeStyle", "org.biglinux.BigQtTheme.Style", "reparseConfiguration", None)
    emit("/KWin", "org.kde.KWin", "reloadConfig", None)
    bus.flush_sync(None)
    _reread_gtk4_stylesheet(bus, paths, environment)
    bus.close_sync(None)
    return True


def _portal_contrast(bus: Any) -> int | None:
    from gi.repository import Gio, GLib

    try:
        reply = bus.call_sync(
            "org.freedesktop.portal.Desktop",
            "/org/freedesktop/portal/desktop",
            "org.freedesktop.portal.Settings",
            "ReadOne",
            GLib.Variant("(ss)", ("org.freedesktop.appearance", "contrast")),
            GLib.VariantType("(v)"),
            Gio.DBusCallFlags.NONE,
            500,
            None,
        )
    except GLib.Error:
        return None
    value: int = reply.unpack()[0]
    return value


# The signals that end a process at logout or from its terminal.
_ENDING_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)


@contextmanager
def _ending_signals_held() -> Iterator[None]:
    """Hold the signals that end the process until the block is done, then let them act.

    A mask on this thread would not hold them: the kernel hands a signal one
    thread blocks to another, GDBus's own among them, and its default action
    ends the process there. Python runs its handlers on the main thread
    whichever thread took the signal, so only there are they held; on any
    other thread the block runs as it would without this.
    """
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    received: list[int] = []

    def hold(number: int, _frame: object) -> None:
        received.append(number)

    previous = {
        ending: signal.getsignal(ending)
        for ending in _ENDING_SIGNALS
        # None: a handler set outside Python, which could not be put back.
        if signal.getsignal(ending) is not None
    }
    for ending in previous:
        signal.signal(ending, hold)
    try:
        yield
    finally:
        for ending, handler in previous.items():
            signal.signal(ending, handler)
        for number in received:
            signal.raise_signal(number)


def _reread_gtk4_stylesheet(
    bus: Any, paths: UserPaths, environment: Mapping[str, str] | None
) -> None:
    """Make running GTK 4 programs parse the user stylesheet again.

    GTK 4 reads `gtk.css` once, and again on each contrast the portal reports.
    High contrast is flipped and put back as soon as the portal has passed it
    on, a few milliseconds; a portal that takes contrast from elsewhere never
    reports it, and the flip ends after 300 ms. Nothing is flipped for an
    environment whose bus is not this process's: GSettings writes go to this
    process's own, which belongs to whatever desktop runs it.

    One flip at a time across processes, under a lock of its own taken after
    the writer lock, so a second one never reads the first's flipped value as
    the one to put back. A signal that would end the process waits until the
    value is back, and a flip a kill ends early is put back by the next
    BigStyle run (`undo_contrast_flip`).
    """
    from gi.repository import Gio

    if environment is not None and environment.get("DBUS_SESSION_BUS_ADDRESS") != os.environ.get(
        "DBUS_SESSION_BUS_ADDRESS"
    ):
        return
    schemas = Gio.SettingsSchemaSource.get_default()
    if schemas is None or schemas.lookup(A11Y_SCHEMA, True) is None:
        return
    with writer_lock(paths.contrast_lock):
        _put_contrast_back(paths)
        before = _portal_contrast(bus)
        if before is None:
            return
        settings = Gio.Settings.new(A11Y_SCHEMA)
        chosen = settings.get_user_value("high-contrast")
        kept = "unset" if chosen is None else str(chosen.get_boolean()).lower()
        atomic_write(paths.contrast_flip, kept.encode())
        with _ending_signals_held():
            settings.set_boolean("high-contrast", not settings.get_boolean("high-contrast"))
            settings.sync()
            try:
                deadline = time.monotonic() + 0.3
                while _portal_contrast(bus) == before and time.monotonic() < deadline:
                    time.sleep(0.005)
            finally:
                _set_high_contrast(settings, kept)
                atomic_remove(paths.contrast_flip)


def undo_contrast_flip(paths: UserPaths) -> None:
    """Put high contrast back where a flip a kill ended early left it."""
    if paths.contrast_flip.exists():
        with writer_lock(paths.contrast_lock):
            _put_contrast_back(paths)


def _put_contrast_back(paths: UserPaths) -> None:
    """Undo a flip left unfinished; the caller holds the contrast lock."""
    from gi.repository import Gio

    try:
        kept = paths.contrast_flip.read_text()
    except FileNotFoundError:
        return
    # GIO aborts the process on a schema it cannot find; the flip waits for a session that has it.
    schemas = Gio.SettingsSchemaSource.get_default()
    if schemas is None or schemas.lookup(A11Y_SCHEMA, True) is None:
        return
    _set_high_contrast(Gio.Settings.new(A11Y_SCHEMA), kept)
    atomic_remove(paths.contrast_flip)


def _set_high_contrast(settings: Any, kept: str) -> None:
    """Give high contrast the value `kept` names: "true", "false" or "unset"."""
    if kept == "unset":
        settings.reset("high-contrast")
    else:
        settings.set_boolean("high-contrast", kept == "true")
    settings.sync()
