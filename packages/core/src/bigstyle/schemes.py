"""The color-scheme library: every built-in palette, ready to put on one window.

BigStyle's profile paints the whole desktop. A program that wants a scheme of
its own (a Dracula terminal among light windows) puts a class on its
windows instead, and this module publishes what that class means:

- ``schemes.css``: one ``.big-scheme-<id>`` block per palette, holding the same
  custom properties the GTK 4 file puts on ``:root`` (colors and depth tokens
  alike), so the rules already published follow the class. It is loaded above
  the user's ``gtk.css`` and names nothing but those classes.
- ``schemes.json``: what is not CSS: whether a scheme is dark, its sixteen
  terminal colors, and the GtkSourceView scheme that goes with it. Programs
  read this and never parse the stylesheet.
- ``gtksourceview-5/styles/bigstyle-<id>.xml``: a source view scheme per
  palette, inheriting Adwaita's syntax rules and taking the palette's own
  surfaces and the terminal colors for the syntax classes.

The themes a person made in BigStyle are part of the library too, with ids
of their own (``user-<name>``). The library changes whenever a theme is made,
so it is published on its own rather than inside a style apply.
"""

import hashlib
import json
import math
import re
import unicodedata
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from bigstyle.color_math import mix
from bigstyle.depth import DepthPreferences
from bigstyle.gtk import generate_gtk4_css, normal_role_declarations, root_declarations
from bigstyle.model import AppearanceProfile, ColorRole, ThemeVariant
from bigstyle.presets import COLOR_PRESETS, LIGHT_COLOR_PRESETS
from bigstyle.storage import MAX_CONFIG_BYTES, atomic_remove, atomic_write, read_regular_file

SCHEMES_VERSION = 1
# The KTextEditor color theme an apply writes for the theme in use.
KATE_THEME = "BigStyle"


@dataclass(frozen=True, slots=True)
class Scheme:
    """One palette of the library."""

    id: str
    profile: AppearanceProfile
    ansi: tuple[str, ...]

    @property
    def sourceview_id(self) -> str:
        return f"bigstyle-{self.id}"


def scheme_id(name: str) -> str:
    """The stable id of a palette: its name folded to ASCII, words joined by `-`."""
    folded = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", folded.lower()).strip("-")


def derived_terminal_colors(profile: AppearanceProfile) -> tuple[str, ...]:
    """Sixteen terminal colors drawn from a theme's own roles.

    Its red, green, yellow, purple and blue swatches, its accent as blue and a
    cyan between blue and green, with black and white from its surfaces, so a
    terminal in that theme still looks like the rest of it.
    """
    role = profile.color
    window, foreground = role(ColorRole.WINDOW_BG), role(ColorRole.WINDOW_FG)
    dark = profile.variant is ThemeVariant.DARK
    surface = role(ColorRole.CARD_BG)
    black, white = (surface, mix(foreground, window, 75)) if dark else (foreground, surface)
    cyan = mix(role(ColorRole.BLUE), role(ColorRole.GREEN), 50)
    normal = (
        black,
        role(ColorRole.RED),
        role(ColorRole.GREEN),
        role(ColorRole.YELLOW),
        role(ColorRole.ACCENT_BG),
        role(ColorRole.PURPLE),
        cyan,
        white,
    )
    toward = "#ffffff" if dark else "#000000"
    bright = (
        mix(foreground, window, 45),
        *(mix(color, toward, 85) for color in normal[1:7]),
        foreground if dark else window,
    )
    return (*normal, *bright)


def terminal_colors_for(profile: AppearanceProfile) -> tuple[str, ...]:
    """The sixteen terminal colors a theme states, or ones drawn from its roles."""
    return profile.terminal_colors or derived_terminal_colors(profile)


def _scheme(identifier: str, profile: AppearanceProfile) -> Scheme:
    return Scheme(identifier, profile, terminal_colors_for(profile))


def library(user_profiles: tuple[AppearanceProfile, ...] = ()) -> tuple[Scheme, ...]:
    """Every palette a window can wear: the built-in ones, then the person's."""
    built_in = tuple(
        _scheme(scheme_id(preset.name), preset.profile())
        for preset in (*LIGHT_COLOR_PRESETS, *COLOR_PRESETS)
    )
    taken = {scheme.id for scheme in built_in}
    made = []
    for profile in user_profiles:
        base = f"user-{scheme_id(profile.name) or 'theme'}"
        identifier, suffix = base, 2
        # "Café" and "Cafe" fold to one id; the later one takes the next number.
        while identifier in taken:
            identifier, suffix = f"{base}-{suffix}", suffix + 1
        taken.add(identifier)
        made.append(_scheme(identifier, profile))
    return (*built_in, *made)


def _declarations(css: str) -> str:
    """Every `:root` declaration in `css`, later ones winning, in first-seen order."""
    merged = root_declarations(css)
    return "\n".join(f"  {name}: {value};" for name, value in merged.items())


# The last library written and its stylesheet. Each change in the window applies
# the whole style again, and the library rarely moves between two of them; its
# profiles hold dicts, so the key is their repr.
_last_schemes_css: tuple[str, str] | None = None


def schemes_css(depth: DepthPreferences, schemes: tuple[Scheme, ...] | None = None) -> str:
    """One `.big-scheme-<id>` block per palette, derived the way `:root` is."""
    global _last_schemes_css
    schemes = library() if schemes is None else schemes
    key = repr((depth, schemes))
    if _last_schemes_css is not None and _last_schemes_css[0] == key:
        return _last_schemes_css[1]
    blocks = [_header(depth, schemes)]
    for scheme in schemes:
        # The built-in palettes clear at more contrast in every look, as their
        # tests hold; a person's theme is checked here.
        roles = None if scheme.id.startswith("user-") else normal_role_declarations(scheme.profile)
        declarations = _declarations(generate_gtk4_css(scheme.profile, depth, roles))
        blocks.append(f".big-scheme-{scheme.id} {{\n{declarations}\n}}")
    css = "\n\n".join(blocks) + "\n"
    _last_schemes_css = (key, css)
    return css


def schemes_json(schemes: tuple[Scheme, ...] | None = None) -> str:
    """What a program needs from a scheme that CSS cannot say."""
    entries = []
    for scheme in library() if schemes is None else schemes:
        profile = scheme.profile
        entries.append(
            {
                "id": scheme.id,
                "name": profile.name,
                "is_dark": profile.variant is ThemeVariant.DARK,
                "background": profile.color(ColorRole.WINDOW_BG),
                "foreground": profile.color(ColorRole.WINDOW_FG),
                "accent": profile.color(ColorRole.ACCENT_BG),
                "cursor": profile.color(ColorRole.WINDOW_FG),
                "ansi": list(scheme.ansi),
                "sourceview": scheme.sourceview_id,
                "user": scheme.id.startswith("user-"),
            }
        )
    return json.dumps({"version": SCHEMES_VERSION, "schemes": entries}, indent=2) + "\n"


def _xml(text: str) -> str:
    """Return `text` for XML character data or a double-quoted attribute.

    A profile name holds no control character, so these four are all it needs;
    xml.sax.saxutils would load urllib, http and email for the same.
    """
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )


def sourceview_scheme(scheme: Scheme) -> str:
    """A GtkSourceView 5 scheme for `scheme`, over Adwaita's own rules."""
    profile, ansi = scheme.profile, scheme.ansi
    role = profile.color
    view, foreground = role(ColorRole.VIEW_BG), role(ColorRole.VIEW_FG)
    accent, accent_foreground = role(ColorRole.ACCENT_BG), role(ColorRole.ACCENT_FG)
    dark = profile.variant is ThemeVariant.DARK
    parent = "Adwaita-dark" if dark else "Adwaita"
    muted = mix(foreground, view, 55)
    current_line = mix(foreground, view, 6)
    styles = {
        "text": {"foreground": foreground, "background": view},
        "cursor": {"foreground": foreground},
        "selection": {"foreground": accent_foreground, "background": accent},
        "current-line": {"background": current_line},
        "current-line-number": {"background": current_line, "foreground": foreground},
        # No background of its own: the gutter then shows the text area's,
        # which a program making its window see-through can make translucent;
        # a painted gutter stayed a solid stripe beside the text.
        "line-numbers": {"foreground": muted},
        "right-margin": {"foreground": muted, "background": role(ColorRole.CARD_BG)},
        "bracket-match": {"foreground": accent_foreground, "background": accent},
        "search-match": {"background": mix(ansi[3], view, 40)},
        "def:comment": {"foreground": muted},
        "def:keyword": {"foreground": ansi[5]},
        "def:statement": {"foreground": ansi[5]},
        "def:string": {"foreground": ansi[2]},
        "def:special-char": {"foreground": ansi[6]},
        "def:number": {"foreground": ansi[3]},
        "def:constant": {"foreground": ansi[3]},
        "def:boolean": {"foreground": ansi[3]},
        "def:type": {"foreground": ansi[6]},
        "def:function": {"foreground": ansi[4]},
        "def:identifier": {"foreground": ansi[4]},
        "def:preprocessor": {"foreground": ansi[1]},
        "def:error": {"foreground": ansi[1]},
    }
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<!-- Generated by BigStyle from its palette library. -->",
        (
            f'<style-scheme id="{scheme.sourceview_id}" name="{_xml(profile.name)}" '
            f'version="1.0" parent-scheme="{parent}">'
        ),
        "  <author>BigStyle</author>",
        f"  <description>{_xml(profile.name)}, from the BigStyle palette library</description>",
    ]
    for name, attributes in styles.items():
        rendered = " ".join(f'{key}="{value}"' for key, value in attributes.items())
        lines.append(f'  <style name="{name}" {rendered}/>')
    lines.append("</style-scheme>")
    return "\n".join(lines) + "\n"


# KSyntaxHighlighting's default styles and the terminal color each takes;
# None keeps the text color.
_KATE_STYLES: dict[str, int | None] = {
    "Normal": None,
    "Keyword": 5,
    "Function": 4,
    "Variable": 4,
    "ControlFlow": 5,
    "Operator": None,
    "BuiltIn": 6,
    "Extension": 4,
    "Preprocessor": 1,
    "Attribute": 6,
    "Char": 2,
    "SpecialChar": 6,
    "String": 2,
    "VerbatimString": 2,
    "SpecialString": 6,
    "Import": 1,
    "DataType": 6,
    "DecVal": 3,
    "BaseN": 3,
    "Float": 3,
    "Constant": 3,
    "Comment": None,
    "Documentation": None,
    "Annotation": 4,
    "CommentVar": 4,
    "RegionMarker": 4,
    "Information": 4,
    "Warning": 3,
    "Alert": 1,
    "Others": 2,
    "Error": 1,
}


def kate_theme(profile: AppearanceProfile, opacity: int) -> str:
    """A KSyntaxHighlighting theme for Kate and every KTextEditor view.

    The view paints the window under it itself, and it fills a line's
    background twice (`KateViewInternal::paintEvent`, then
    `KateRenderer::paintTextLineBackground`), the space past the last line
    once. Over a translucent window the page takes the alpha that, laid twice,
    shows the content's opacity where the text is; the border, painted once,
    takes the opacity itself.
    """
    role = profile.color
    view, foreground = role(ColorRole.VIEW_BG), role(ColorRole.VIEW_FG)
    accent, accent_foreground = role(ColorRole.ACCENT_BG), role(ColorRole.ACCENT_FG)
    ansi = terminal_colors_for(profile)
    muted = mix(foreground, view, 55)
    faint = mix(foreground, view, 12)

    def with_alpha(color: str, alpha: float) -> str:
        return f"#{round(alpha * 255):02x}{color[1:]}"

    text_styles: dict[str, dict[str, object]] = {}
    for name, index in _KATE_STYLES.items():
        color = muted if name in ("Comment", "Documentation") else foreground
        style: dict[str, object] = {
            "text-color": ansi[index] if index is not None else color,
            "selected-text-color": accent_foreground,
        }
        if name in ("Keyword", "ControlFlow", "Import"):
            style["bold"] = True
        if name in ("Comment", "Documentation"):
            style["italic"] = True
        text_styles[name] = style
    marks = {
        "MarkBookmark": ansi[4],
        "MarkBreakpointActive": ansi[1],
        "MarkBreakpointReached": ansi[3],
        "MarkBreakpointDisabled": ansi[5],
        "MarkExecution": muted,
        "MarkWarning": ansi[3],
        "MarkError": ansi[1],
    }
    editor = {
        "BackgroundColor": with_alpha(view, 1 - math.sqrt(1 - opacity / 100)),
        "IconBorder": with_alpha(view, opacity / 100),
        # The text's color over the page, as GTK's current line is mixed.
        "CurrentLine": with_alpha(foreground, 0.06),
        "CodeFolding": faint,
        "BracketMatching": mix(accent, view, 35),
        "IndentationLine": faint,
        "LineNumbers": muted,
        "CurrentLineNumber": foreground,
        "ModifiedLines": ansi[3],
        "SavedLines": ansi[2],
        "ReplaceHighlight": mix(ansi[2], view, 40),
        "SearchHighlight": mix(ansi[3], view, 40),
        "TextSelection": accent,
        "Separator": faint,
        "SpellChecking": ansi[1],
        "TabMarker": faint,
        "TemplateBackground": faint,
        "TemplatePlaceholder": mix(accent, view, 25),
        "TemplateFocusedPlaceholder": mix(accent, view, 45),
        "TemplateReadOnlyPlaceholder": faint,
        "WordWrapMarker": faint,
        **marks,
    }
    document = {
        "metadata": {"name": KATE_THEME, "revision": 1, "license": "MIT", "author": "BigStyle"},
        "text-styles": text_styles,
        "editor-colors": editor,
    }
    return json.dumps(document, indent=2) + "\n"


def library_files(
    data_home: Path, depth: DepthPreferences, schemes: tuple[Scheme, ...]
) -> dict[Path, bytes | None]:
    """Return the library's files where programs read them; None for one to remove."""
    directory = data_home / "bigstyle"
    styles = data_home / "gtksourceview-5" / "styles"
    files: dict[Path, bytes | None] = {directory / "schemes.json": schemes_json(schemes).encode()}
    for scheme in schemes:
        files[styles / f"{scheme.sourceview_id}.xml"] = sourceview_scheme(scheme).encode()
    # Only files BigStyle wrote: bigstyle-user-*, for a theme deleted since.
    if styles.is_dir():
        for stale in styles.glob("bigstyle-user-*.xml"):
            files.setdefault(stale, None)
    # Last: `publish_library` takes its header as the whole library written.
    files[directory / "schemes.css"] = schemes_css(depth, schemes).encode()
    return files


def publish_library(
    data_home: Path, depth: DepthPreferences, user_profiles: tuple[AppearanceProfile, ...] = ()
) -> tuple[Scheme, ...]:
    """Write the library where programs read it, and drop schemes nobody has any more.

    A file that already holds its bytes is left alone: every program watching
    it reloads when it is replaced.
    """
    schemes = library(user_profiles)
    # Deriving every palette is most of an apply's cost; a library its header
    # says was made from these same inputs is left as it is.
    if _first_line(data_home / "bigstyle" / "schemes.css") == _header(depth, schemes):
        return schemes
    for path, content in library_files(data_home, depth, schemes).items():
        if content is None:
            atomic_remove(path)
        elif _holds(path) != content:
            atomic_write(path, content)
    return schemes


def _header(depth: DepthPreferences, schemes: tuple[Scheme, ...]) -> str:
    """The stylesheet's first line, naming the inputs and the code it was made from."""
    made_from = hashlib.sha256(f"{_code()}{depth!r}{schemes!r}".encode()).hexdigest()[:32]
    return (
        f"/* Generated by BigStyle from {made_from}. "
        "Put `big-scheme-<id>` on a window to wear one. */"
    )


@cache
def _code() -> int:
    """When BigStyle's modules last changed: an update makes every library stale."""
    return max(module.stat().st_mtime_ns for module in Path(__file__).parent.glob("*.py"))


def _first_line(path: Path) -> str | None:
    held = _holds(path)
    return None if held is None else held.split(b"\n", 1)[0].decode("utf-8", "replace")


def _holds(path: Path) -> bytes | None:
    """Return what the library file at `path` holds.

    None for none, and for a FIFO, a device or an oversized file, which the
    write then replaces.
    """
    try:
        return read_regular_file(path, MAX_CONFIG_BYTES)
    except ValueError:
        return None


def remove_library(data_home: Path) -> None:
    """Remove the library a user apply wrote, so programs read the packaged copy."""
    directory = data_home / "bigstyle"
    atomic_remove(directory / "schemes.css")
    atomic_remove(directory / "schemes.json")
    styles = data_home / "gtksourceview-5" / "styles"
    if styles.is_dir():
        for path in styles.glob("bigstyle-*.xml"):
            atomic_remove(path)
