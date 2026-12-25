"""Command-line interface for BigStyle."""

import argparse
import json
import os
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from bigstyle.app_schemes import set_app_scheme
from bigstyle.appearance import (
    FRAME_KEYS,
    Appearance,
    Offered,
    all_profile_entries,
    default_values,
    describe,
    describe_frame,
    frame_values,
    installed_families,
    read_appearance,
    spelled,
    toolkit_font,
    with_defaults,
    with_theme,
    with_values,
)
from bigstyle.blur import read_blur_switch, set_blur_switch
from bigstyle.compositor import (
    FrameEffects,
    read_frame_effects,
    session_compositor,
    set_frame_effects,
)
from bigstyle.depth import DepthPreferences
from bigstyle.desktop import GSettings, sync_frame
from bigstyle.flatpak import read_flatpak_access
from bigstyle.gtk import refused_roles
from bigstyle.icons import installed_icon_sets
from bigstyle.model import AppearanceProfile, ThemeVariant
from bigstyle.operations import (
    apply_style,
    export_schemes,
    import_terminal_palette,
    preview_style,
    restore_style,
    save_theme,
    stored_depth,
    wanted_flatpak_access,
)
from bigstyle.presets import counterpart, with_accent
from bigstyle.profile_library import load_profile_library
from bigstyle.qt_theme import decoration_changes, is_big_on_kwin
from bigstyle.schemes import library as scheme_library
from bigstyle.schemes import terminal_colors_for
from bigstyle.storage import MAX_PROFILE_BYTES, encode_profile, load_profile, parse_profile
from bigstyle.transaction import ApplyState, UserPaths, status

_KEYS_HELP = """\
keys, as `current` prints them and `set` takes them:
  theme         a theme's name; it brings its own scheme
  mode          light or dark; switching wears the theme's sibling in that scheme
  light_intensity  soft, normal or strong: how light the light themes are
  dark_intensity   soft, normal or strong: how dark the dark themes are
  accent        theme (the theme's own), blue, teal, green, yellow, orange, red,
                pink, purple, slate or #rrggbb; current prints custom for a color
                without a name
  accent_color  the accent in use, as #rrggbb (current only)
  style         flat, tonal, soft, moulded or glazed: how buttons stand off the window
  layout        integrated, floating or layers: how the sidebar and the content
                sit against each other
  window_buttons      circle, square, icon or integrated: the shape of the
                      minimize, maximize and close buttons
  window_button_size  small, normal or large
  corners       square, soft, round or very-round
  transparency  0 to 100, percent of the desktop seen through every part
  transparency_window, transparency_headerbar, transparency_sidebar,
  transparency_menus
                0 to 100, one part at a time; the header bar and the sidebar
                can be at most as transparent as the window
  blur          true or false: the compositor's blur behind translucent parts,
                the same switch as its own settings; only where it has one
  text_size     normal, large, larger or largest
  text_points   6 to 24: the same size in points, in tenths
  font          the family of windows and menus; set takes an installed one
  document_fonts    true or false: also in documents and pages that name none
  monospace_font    the family of terminals and code; set takes an installed one
  monospace_points  6 to 24, in tenths; follows text_size and text_points
  smoothing     true or false: smooth the edges of letters
  hinting       none, slight, medium or full: how letters fit the pixels
  subpixel      none, rgb, bgr, vrgb or vbgr: the order of the screen's stripes
  font_dpi      96 to 192, or screen for the screen's own
  icons         the icon set in use, such as Papirus; empty when none is named.
                set takes an installed one
  flatpak       true or false: Flatpak programs may read the style; until it is
                set to false, any change grants it
  flatpak_refused    the paths your Flatpak permissions refuse, where they
                     refuse one (current only)
  flatpak_grantable  whether flatpak can be true all the same (current only)

big-compositor's outline and shadows, the same keys as its own settings; only
in its session:
  effects_reduced           whether the compositor's fewer effects hold the blur,
                            the glow and the shadows off (current only)
  outline_color             #rrggbb, or accent to follow the accent
  outline_width             0 to 8: pixels of the line around the window in use
  outline_width_inactive    0 to 8, for the other windows, without a glow
  outline_glow              true or false: a glow in the line's color
  outline_glow_size         2 to 32: how far the glow reaches, in pixels
  outline_glow_opacity      10 to 100: how strong the glow is, in percent
  shadow_size               0 to 48: how far the shadow of the window in use reaches
  shadow_size_inactive      0 to 48 for the other windows, or same
  shadow_strength           0 to 200: percent of libadwaita's shadow
  shadow_strength_inactive  0 to 200, for the other windows
  shadow_color              #rrggbb, or theme for the scheme's shade
  menu_shadow_size          0 to 48: how far a menu's shadow reaches
  menu_shadow_strength      0 to 200: percent of libadwaita's popover shadow

A key already at its value changes nothing. To undo a set, set the values
current printed before it, with accent_color as the accent when it printed
custom. Corners come back as their nearest step. `reset` puts back the defaults.
"""


class UsageError(Exception):
    """A key or value the command line does not accept."""


def _profile_arguments(parser: argparse.ArgumentParser) -> None:
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--profile", type=Path, help="read the theme from a profile file")
    source.add_argument(
        "--variant",
        choices=tuple(variant.value for variant in ThemeVariant),
        help="use the built-in light or dark theme",
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bigstyle", description="Give GTK and Qt applications one appearance."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    status_command = commands.add_parser("status", help="tell whether a style is applied")
    status_command.add_argument("--json", action="store_true", help="print JSON")

    current = commands.add_parser(
        "current",
        help="print the appearance in use",
        epilog=_KEYS_HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    current.add_argument("--json", action="store_true", help="print JSON")
    current.add_argument(
        "--defaults",
        action="store_true",
        help="print what a new desktop starts with, for the keys BigStyle has a value for",
    )

    set_command = commands.add_parser(
        "set",
        help="change settings of the appearance in use, as the window does",
        epilog=_KEYS_HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    set_command.add_argument("values", nargs="+", metavar="KEY=VALUE")

    reset = commands.add_parser(
        "reset", help="put settings back to what a new desktop starts with, as the window does"
    )
    reset.add_argument(
        "keys",
        nargs="*",
        metavar="KEY",
        help="a key of `current --defaults`, or theme; omit for all of BigStyle's own",
    )

    preview = commands.add_parser("preview", help="list what applying a theme would change")
    _profile_arguments(preview)
    preview.add_argument("--json", action="store_true", help="print JSON")

    _profile_arguments(commands.add_parser("apply", help="apply a theme"))
    commands.add_parser("restore", help="put back the appearance from before BigStyle")

    validate = commands.add_parser("validate", help="check a profile file")
    validate.add_argument("profile", type=Path)

    app_scheme = commands.add_parser(
        "app-scheme", help="give one program a palette of its own, or clear it"
    )
    app_scheme.add_argument("app", help="program id, such as bigterminal")
    app_scheme.add_argument("scheme", nargs="?", help="scheme id; omit to follow the system")

    themes = commands.add_parser("themes", help="list the themes, yours included")
    themes.add_argument(
        "--json", action="store_true", help="print JSON, with each theme's colors as worn"
    )

    show_theme = commands.add_parser("show-theme", help="print a theme's document")
    shown = show_theme.add_mutually_exclusive_group()
    shown.add_argument("name", nargs="?", help="a theme's name; omit for the one in use")
    shown.add_argument("--profile", type=Path, help="a document instead; - reads standard input")
    show_theme.add_argument("--accent", metavar="COLOR", help="give it this accent, as #rrggbb")

    save = commands.add_parser(
        "save-theme", help="keep a theme document as one of yours and print its name and scheme id"
    )
    save.add_argument("profile", type=Path, help="the document; - reads standard input")
    save.add_argument("--replace", metavar="NAME", help="write it over this theme of yours")

    icons = commands.add_parser("icon-sets", help="list the icon sets installed")
    icons.add_argument("--json", action="store_true", help="print JSON")

    palette = commands.add_parser(
        "import-palette", help="keep a terminal palette as a theme and print its scheme id"
    )
    palette.add_argument("name")
    palette.add_argument("--background", required=True)
    palette.add_argument("--foreground", required=True)
    palette.add_argument("--headerbar", help="chrome color; mixed from the planes if absent")
    palette.add_argument("--colors", required=True, help="sixteen colors, separated by commas")

    commands.add_parser(
        "frame", help="give GTK 4 windows big-compositor's window frame again, as it is now"
    )

    schemes = commands.add_parser("export-schemes", help="write the palette library to a folder")
    schemes.add_argument("directory", type=Path)
    return parser


def _selected_profile(arguments: argparse.Namespace) -> AppearanceProfile:
    if arguments.profile is not None:
        return load_profile(arguments.profile)
    return AppearanceProfile.defaults(ThemeVariant(arguments.variant))


_STATUS_TEXT = {
    ApplyState.NOT_APPLIED: "No BigStyle theme is applied.",
    ApplyState.APPLIED: "A BigStyle theme is applied.",
    ApplyState.RECOVERY_NEEDED: "An apply or restore was interrupted: apply or restore again.",
}


def _preview(profile: AppearanceProfile, paths: UserPaths, as_json: bool) -> None:
    changed, settings = preview_style(paths, profile)
    files = sorted(str(path) for path in changed)
    if as_json:
        print(json.dumps({"profile": profile.name, "files": files, "settings": sorted(settings)}))
        return
    for path in files:
        print(f"Would change: {path}")
    for key, value in sorted(settings.items()):
        print(f"Would reset: {key}" if value is None else f"Would set: {key} = {value}")
    if not files and not settings:
        print("Nothing would change.")


def _warn_after_apply(profile: AppearanceProfile, depth: DepthPreferences) -> None:
    """Say what of the style just applied could not be published.

    KWin keeps its title bars where BigStyle would have picked
    big-qt-theme's, and a scheme whose color roles fall short of their
    contrast publishes none. That is a note: the choice was applied, and the
    window shows only warnings.
    """
    if is_big_on_kwin(os.environ) and not decoration_changes(os.environ):
        print(
            "bigstyle: warning: the title bars keep their decoration: "
            "big-qt-theme's decoration is not installed",
            file=sys.stderr,
        )
    for theme in (profile, counterpart(profile, depth.light_intensity, depth.dark_intensity)):
        refusals = refused_roles(theme, depth)
        if refusals:
            print(
                f"bigstyle: note: {theme.name} publishes no color roles: " + "; ".join(refusals),
                file=sys.stderr,
            )


def _current(paths: UserPaths) -> tuple[Appearance, tuple[AppearanceProfile, ...], list[str]]:
    """Read the appearance in use, its theme library, and what could not be read."""
    from gi.repository import GLib

    desktop = GSettings()

    def text(key: str) -> str:
        value = desktop.read(key)
        return (
            "" if value is None else str(GLib.Variant.parse(None, value, None, None).get_string())
        )

    problems = []
    try:
        user_profiles = load_profile_library(paths.profile_library).profiles
    except (OSError, ValueError) as error:
        user_profiles = ()
        problems.append(f"your themes could not be read: {error}")
    appearance, unread = read_appearance(
        paths,
        user_profiles,
        dark=text("color-scheme") == "prefer-dark",
        font=toolkit_font(text("font-name")),
        icon_theme=text("icon-theme"),
    )
    problems += [
        f"the {part} settings could not be read: {error}" for part, error in unread.items()
    ]
    if "flatpak" not in unread:
        access = wanted_flatpak_access(paths, appearance.flatpak)
        appearance = replace(appearance, flatpak=access)
    return appearance, user_profiles, problems


def _blur_switched(paths: UserPaths, blur: str) -> bool:
    """Return whether setting the blur to `blur` changes the compositor's switch."""
    try:
        switch = read_blur_switch(paths)
    except ConnectionError:
        # What the compositor decided is unknown, so the switch is written.
        switched = True
    else:
        if switch is None:
            raise UsageError("blur: this desktop's compositor has no blur switch to set")
        switched = switch.on != (blur == "true")
    if blur not in ("true", "false"):
        raise UsageError(f"blur must be one of true, false: {blur!r}")
    return switched


def _frame_changes(paths: UserPaths, frame: dict[str, str]) -> dict[str, bool | int | str | None]:
    """Return the outline and shadow values of `frame` the compositor's file lacks."""
    try:
        wanted = frame_values(frame)
    except ValueError as error:
        raise UsageError(str(error)) from error
    try:
        effects = read_frame_effects(paths)
    except ValueError:
        # What the file holds is unknown, so every value is written.
        return wanted
    return {key: value for key, value in wanted.items() if getattr(effects, key) != value}


def _reframe(
    paths: UserPaths, frame: dict[str, str], changes: dict[str, bool | int | str | None]
) -> list[str]:
    """Write the `changes` that `frame` asks for; return them as `set` takes them."""
    if changes:
        set_frame_effects(paths, changes)
    # A key set to follow again prints the word that set it.
    return [
        f"{key}={frame[key] if value is None else spelled(value)}" for key, value in changes.items()
    ]


def _set(paths: UserPaths, assignments: Sequence[str]) -> None:
    values: dict[str, str] = {}
    for assignment in assignments:
        key, equals, value = assignment.partition("=")
        if not equals:
            raise UsageError(f"expected KEY=VALUE: {assignment!r}")
        values[key] = value
    assigned = tuple(values)
    # The blur, the outline and the shadows are the compositor's settings,
    # set apart from the theme.
    blur = values.pop("blur", None)
    frame = {key: values.pop(key) for key in FRAME_KEYS if key in values}
    switched = blur is not None and _blur_switched(paths, blur)
    framing = next((key for key in (*frame, "outline_color") if key in assigned), None)
    if framing is not None and session_compositor() != "big-compositor":
        raise UsageError(
            f"{framing}: this desktop's compositor has no outline or shadow settings to set"
        )
    reframed = _frame_changes(paths, frame) if frame else {}
    appearance, user_profiles, problems = _current(paths)
    offered = Offered(
        user_profiles,
        tuple(entry.base for entry in installed_icon_sets()) if "icons" in values else (),
        installed_families() if {"font", "monospace_font"} & set(values) else (),
    )
    try:
        changed = with_values(appearance, values, offered)
    except ValueError as error:
        raise UsageError(str(error)) from error
    if not _needs_apply(paths, appearance, changed) and not switched and not reframed:
        print("Nothing to change.")
        return
    printed = _change(paths, appearance, changed, problems, flatpak="flatpak" in values)
    if switched:
        set_blur_switch(paths, blur == "true")
        printed.append(f"blur={blur}")
    printed += _reframe(paths, frame, reframed)
    after = describe(changed)
    # An edited theme, or a change cut short, can read the same and still be written.
    printed = printed or [f"{key}={spelled(after[key])}" for key in assigned if key in after]
    print(" ".join(printed))


def _needs_apply(paths: UserPaths, appearance: Appearance, changed: Appearance) -> bool:
    """Whether `changed` has to be written; anything has, after a change that was cut short."""
    return changed != appearance or status(paths) is ApplyState.RECOVERY_NEEDED


def _flatpak_granted(paths: UserPaths) -> bool:
    access = read_flatpak_access(paths.flatpak_overrides)
    return access.gtk_theme or access.qt_colors


def _change(
    paths: UserPaths,
    appearance: Appearance,
    changed: Appearance,
    problems: Sequence[str],
    *,
    flatpak: bool,
) -> list[str]:
    """Apply `changed` where it differs from `appearance`; return the keys that moved, as `set`
    takes them. `flatpak` says whether the change names the Flatpak access."""
    if not _needs_apply(paths, appearance, changed):
        return []
    # Writing over a part that could not be read would replace it with defaults.
    if problems:
        raise RuntimeError("; ".join(problems))
    # What a change that was cut short left of the fonts is unknown: they are all written.
    refonted = (
        changed.typography != appearance.typography or status(paths) is ApplyState.RECOVERY_NEEDED
    )
    granted = _flatpak_granted(paths)
    told = apply_style(
        paths,
        changed.profile,
        depth=changed.depth,
        typography=changed.typography if refonted else None,
        icon_set=changed.icon_set or None,
        flatpak=changed.flatpak if flatpak else "wanted",
    )
    if not told:
        print("bigstyle: programs pick the change up when they start", file=sys.stderr)
    _warn_after_apply(changed.profile, changed.depth)
    before, after = describe(appearance), describe(changed)
    # `current` reads as what the person wants; a change prints what it granted.
    before["flatpak"], after["flatpak"] = granted, _flatpak_granted(paths)
    return [f"{key}={spelled(after[key])}" for key in after if after[key] != before[key]]


def _reset(paths: UserPaths, keys: Sequence[str]) -> None:
    """Put `keys`, or every setting of BigStyle's own, back to what a new desktop starts with."""
    outlined = session_compositor() == "big-compositor"
    framing = next((key for key in keys if key in (*FRAME_KEYS, "outline_color")), None)
    if framing is not None and not outlined:
        raise UsageError(
            f"{framing}: this desktop's compositor has no outline or shadow settings to reset"
        )
    defaults = describe_frame(FrameEffects())
    frame = {key: spelled(defaults[key]) for key in keys if key in defaults}
    reframed = _frame_changes(paths, frame) if frame else {}
    wanted = [key for key in keys or ("theme", *default_values()) if key not in frame]
    if not outlined and not keys:
        wanted.remove("outline_color")
    appearance, user_profiles, problems = _current(paths)
    families = installed_families() if {"font", "monospace_font"} & set(wanted) else ()
    try:
        changed, kept = with_defaults(appearance, wanted, Offered(user_profiles, (), families))
    except ValueError as error:
        raise UsageError(str(error)) from error
    flatpak = "flatpak" in wanted and "flatpak" not in kept
    printed = _change(paths, appearance, changed, problems, flatpak=flatpak)
    printed += _reframe(paths, frame, reframed)
    print(" ".join(printed) or "Nothing to change.")
    for key, why in kept.items():
        print(f"bigstyle: warning: {key} stays as it is: {why}", file=sys.stderr)


def _print_current(paths: UserPaths, *, as_json: bool) -> None:
    appearance, _profiles, problems = _current(paths)
    for problem in problems:
        print(f"bigstyle: warning: {problem}", file=sys.stderr)
    values = describe(appearance)
    try:
        switch = read_blur_switch(paths)
    except ConnectionError as error:
        print(f"bigstyle: warning: the blur could not be read: {error}", file=sys.stderr)
        switch = None
    if switch is not None:
        values["blur"] = switch.on
    try:
        effects = read_frame_effects(paths)
    except ValueError as error:
        print(
            f"bigstyle: warning: the outline and shadows could not be read: {error}",
            file=sys.stderr,
        )
        effects = None
    if effects is not None:
        values["effects_reduced"] = effects.held
        values.update(describe_frame(effects))
    else:
        del values["outline_color"]
    if appearance.flatpak.refused:
        grantable = appearance.flatpak.switched(True)
        values["flatpak_refused"] = ", ".join(sorted(appearance.flatpak.refused))
        values["flatpak_grantable"] = grantable.gtk_theme or grantable.qt_colors
    _print_values(values, as_json=as_json)


def _print_defaults(*, as_json: bool) -> None:
    values = default_values()
    if session_compositor() == "big-compositor":
        values.update(describe_frame(FrameEffects()))
    else:
        del values["outline_color"]
    _print_values(values, as_json=as_json)


def _print_values(values: dict[str, object], *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(values))
    else:
        for key, value in values.items():
            print(f"{key}={spelled(value)}")


def _print_themes(paths: UserPaths, *, as_json: bool) -> None:
    appearance, user_profiles, problems = _current(paths)
    for problem in problems:
        print(f"bigstyle: warning: {problem}", file=sys.stderr)
    entries = all_profile_entries(user_profiles)
    if not as_json:
        for entry in entries:
            print(entry.profile.name)
        return
    ids = {scheme.profile.name: scheme.id for scheme in scheme_library(user_profiles)}
    names = {entry.profile.name for entry in entries}
    listed = []
    for entry in entries:
        profile = entry.profile
        sibling = counterpart(profile).name
        listed.append(
            {
                "name": profile.name,
                "mode": profile.variant.value,
                "builtin": entry.is_builtin,
                "sibling": sibling if entry.is_builtin and sibling in names else None,
                "scheme": ids.get(profile.name),
                "colors": dict(profile.colors),
                "worn": dict(with_theme(appearance, entry).profile.colors),
                "terminal": terminal_colors_for(profile),
            }
        )
    print(json.dumps(listed))


def _show_theme(
    paths: UserPaths, name: str | None, document: Path | None, accent: str | None
) -> None:
    if document is not None:
        profile = _read_document(document)
    else:
        appearance, user_profiles, problems = _current(paths)
        if name is None:
            if problems:
                raise RuntimeError("; ".join(problems))
            profile = appearance.profile
        else:
            named = (entry.profile for entry in all_profile_entries(user_profiles))
            found = next(
                (theme for theme in named if theme.name.casefold() == name.casefold()), None
            )
            if found is None:
                raise ValueError(f"no theme is named {name!r}")
            profile = found
    if accent is not None:
        profile = with_accent(profile, accent)
    sys.stdout.write(encode_profile(profile).decode())


def _read_document(path: Path) -> AppearanceProfile:
    """Return the theme document in `path`, or on standard input for `-`."""
    if path == Path("-"):
        return parse_profile(path, sys.stdin.buffer.read(MAX_PROFILE_BYTES + 1))
    return load_profile(path)


def _save_theme(paths: UserPaths, document: Path, replaced: str | None) -> None:
    saved = save_theme(paths, replaced, _read_document(document))
    print(json.dumps({"name": saved.name, "scheme": saved.scheme}))
    if saved.unpublished is not None:
        print(
            f"bigstyle: warning: programs cannot wear this theme yet: {saved.unpublished}",
            file=sys.stderr,
        )
    if saved.unmoved is not None:
        print(
            "bigstyle: warning: the programs wearing this theme could not follow its new name: "
            f"{saved.unmoved}",
            file=sys.stderr,
        )


def _print_icon_sets(*, as_json: bool) -> None:
    sets = installed_icon_sets()
    if as_json:
        print(json.dumps([{"name": entry.base, "label": entry.label} for entry in sets]))
    else:
        for entry in sets:
            print(entry.base)


def run(arguments: argparse.Namespace, paths: UserPaths) -> None:
    """Execute parsed arguments against explicit user paths."""
    command = arguments.command
    if command == "status":
        state = status(paths)
        print(json.dumps({"state": state.value}) if arguments.json else _STATUS_TEXT[state])
    elif command == "current":
        if arguments.defaults:
            _print_defaults(as_json=arguments.json)
        else:
            _print_current(paths, as_json=arguments.json)
    elif command == "set":
        _set(paths, arguments.values)
    elif command == "reset":
        _reset(paths, arguments.keys)
    elif command == "preview":
        _preview(_selected_profile(arguments), paths, arguments.json)
    elif command == "apply":
        profile = _selected_profile(arguments)
        if apply_style(paths, profile):
            print(f"Applied: {profile.name}")
        else:
            print(f"Applied: {profile.name}. Programs pick it up when they start.")
        _warn_after_apply(profile, stored_depth(paths))
    elif command == "restore":
        kept = restore_style(paths)
        if kept is None:
            print("Nothing to restore: no BigStyle theme is applied.")
        else:
            print("Restored the appearance from before BigStyle.")
        for locked in kept or ():
            print(f"bigstyle: warning: {locked} is locked and stays as it is", file=sys.stderr)
    elif command == "validate":
        print(f"Valid profile: {load_profile(arguments.profile).name}")
    elif command == "app-scheme":
        set_app_scheme(paths, arguments.app, arguments.scheme)
        print(f"{arguments.app}: {arguments.scheme or 'follows the system style'}")
    elif command == "themes":
        _print_themes(paths, as_json=arguments.json)
    elif command == "show-theme":
        _show_theme(paths, arguments.name, arguments.profile, arguments.accent)
    elif command == "save-theme":
        _save_theme(paths, arguments.profile, arguments.replace)
    elif command == "icon-sets":
        _print_icon_sets(as_json=arguments.json)
    elif command == "import-palette":
        colors = tuple(color.strip() for color in arguments.colors.split(","))
        print(
            import_terminal_palette(
                paths,
                arguments.name,
                arguments.background,
                arguments.foreground,
                colors,
                arguments.headerbar,
            )
        )
    elif command == "frame":
        changed = sync_frame(paths)
        if changed is None:
            print("Nothing to frame: no theme is applied and the compositor keeps round corners.")
        elif changed:
            print("GTK 4 windows wear big-compositor's frame as it is now.")
        else:
            print("The frame is already as big-compositor draws it.")
    elif command == "export-schemes":
        count = export_schemes(arguments.directory)
        print(f"Wrote {count} schemes under {arguments.directory}")


def main(argv: Sequence[str] | None = None) -> int:
    """Parse and execute a BigStyle command."""
    arguments = _parser().parse_args(argv)
    try:
        run(arguments, UserPaths.from_environment())
    except UsageError as error:
        print(f"bigstyle: error: {error}", file=sys.stderr)
        return 2
    except (OSError, RuntimeError, ValueError) as error:
        print(f"bigstyle: error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
