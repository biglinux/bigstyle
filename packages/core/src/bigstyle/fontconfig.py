"""BigStyle's block in the user's fontconfig file.

GTK 3, LibreOffice and the browsers rasterize glyphs as fontconfig says, not as
`kdeglobals` does. The block goes into `fonts.conf`, after everything else,
because Plasma's font settings write there too and the last `assign` wins.
Everything outside the two markers is carried through unchanged.
"""

import re

from bigstyle.typography import FontRendering, Typography

MARKER_START = "<!-- BigStyle: font rendering. Change it in BigStyle, not here. -->"
MARKER_END = "<!-- End of the BigStyle block. -->"

_ROOT_CLOSE = "</fontconfig>"
# XML allows blanks before the end tag's `>`; a comment can hold anything.
_ROOT_END_TAG = re.compile(r"</fontconfig\s*>")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
# What a file BigStyle creates holds besides its block: the least fontconfig parses.
SKELETON = (
    '<?xml version="1.0"?>\n'
    '<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">\n'
    "<fontconfig>\n"
    f"{_ROOT_CLOSE}\n"
)
# The block and the line end after it; the indent before it only where it
# starts its line, so a block inside a line takes nothing of that line.
_BLOCK_PATTERN = re.compile(
    rf"(?:^[ \t]*)?{re.escape(MARKER_START)}.*?{re.escape(MARKER_END)}(?:[ \t]*\n)?",
    re.DOTALL | re.MULTILINE,
)

# The generic families a document or a web page asks for by name. `serif` is
# not among them: the interface font is a sans face.
_SANS_FAMILY = "sans-serif"
_MONOSPACE_FAMILY = "monospace"


def _rendering_rules(rendering: FontRendering) -> str:
    # `hinting` and `hintstyle` are two properties and they have to agree:
    # FreeType reads the boolean first, so a `hintstyle` of `hintfull` beside
    # `hinting=false` renders unhinted and reports full hinting to anybody
    # reading the file.
    return "\n".join(
        (
            '  <match target="font">',
            (
                f'    <edit name="antialias" mode="assign"><bool>'
                f"{'true' if rendering.antialias else 'false'}</bool></edit>"
            ),
            (
                f'    <edit name="hinting" mode="assign"><bool>'
                f"{'false' if rendering.hint_style.value == 'none' else 'true'}</bool></edit>"
            ),
            (
                f'    <edit name="hintstyle" mode="assign"><const>'
                f"{rendering.hint_style.xft_value}</const></edit>"
            ),
            (
                f'    <edit name="rgba" mode="assign"><const>'
                f"{rendering.subpixel.value if rendering.uses_subpixel else 'none'}</const></edit>"
            ),
            (
                f'    <edit name="lcdfilter" mode="assign"><const>'
                f"{rendering.lcd_filter}</const></edit>"
            ),
            "  </match>",
        )
    )


def _escape(text: str) -> str:
    """Return `text` for XML character data; xml.sax.saxutils would load urllib and email."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _alias(generic: str, family: str) -> str:
    """Point one generic family at a real one, in front of the system's list."""
    return "\n".join(
        (
            "  <alias>",
            f"    <family>{_escape(generic)}</family>",
            f"    <prefer><family>{_escape(family)}</family></prefer>",
            "  </alias>",
        )
    )


def render_block(typography: Typography) -> str:
    """Return BigStyle's fontconfig rules, markers included."""
    parts = [MARKER_START, _rendering_rules(typography.rendering)]
    if typography.document_families:
        # A Nerd Font build carries the interface's Medium rule; documents get
        # the family it was patched from, at the weight they ask for.
        for generic, face in (
            (_SANS_FAMILY, typography.interface),
            (_MONOSPACE_FAMILY, typography.monospace),
        ):
            parts.append(_alias(generic, face.family.removesuffix(" Nerd Font")))
    parts.append(MARKER_END)
    return "\n".join(parts) + "\n"


def aliases_documents(existing: str) -> bool:
    """Return whether BigStyle's block in the file points documents at the chosen fonts."""
    block = _BLOCK_PATTERN.search(existing)
    return block is not None and f"<family>{_SANS_FAMILY}</family>" in block.group()


def strip_block(existing: str) -> str:
    """Return the file without BigStyle's block, and with nothing else touched."""
    return _BLOCK_PATTERN.sub("", existing)


def merge_block(existing: str, block: str) -> str:
    """Return the file with BigStyle's block last inside the root element.

    The block goes on the lines before `</fontconfig>`, or just before it when
    other text shares its line, so `strip_block` gives back the file as it
    was. A file without `</fontconfig>` is refused rather than repaired.
    """
    without = strip_block(existing)
    # Comments blanked in place, so an end tag inside one is not the root's.
    bare = _COMMENT.sub(lambda comment: " " * len(comment.group()), without)
    closing = max((tag.start() for tag in _ROOT_END_TAG.finditer(bare)), default=-1)
    if closing < 0:
        raise ValueError("not a fontconfig file: no closing </fontconfig>")
    line_start = without.rfind("\n", 0, closing) + 1
    at = line_start if not without[line_start:closing].strip() else closing
    return f"{without[:at]}{block}{without[at:]}"


def with_block(existing: str, block: str) -> str:
    """Return `existing`, or a new file when empty, with BigStyle's block in it."""
    return merge_block(existing or SKELETON, block)


def without_block(existing: str) -> str:
    """Return `existing` without BigStyle's block, still a document fontconfig parses."""
    return strip_block(existing) or SKELETON
