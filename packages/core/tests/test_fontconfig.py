"""BigStyle owns one block of the user's fontconfig file and nothing else."""

from xml.etree import ElementTree

import pytest
from bigstyle.fontconfig import (
    MARKER_END,
    MARKER_START,
    SKELETON,
    merge_block,
    render_block,
    strip_block,
    with_block,
    without_block,
)
from bigstyle.typography import (
    FontFace,
    FontRendering,
    FontRole,
    HintStyle,
    SubpixelOrder,
    Typography,
)

# Trimmed from what Plasma's own font module left on this workstation. The
# `<dir>` line and the size rule are exactly the kind of content a person loses
# when a program rewrites this file instead of editing it.
KDE_WRITTEN_CONFIG = """<?xml version='1.0'?>
<!DOCTYPE fontconfig SYSTEM 'urn:fontconfig:fonts.dtd'>
<fontconfig>
 <match target="font">
  <edit mode="assign" name="antialias">
   <bool>true</bool>
  </edit>
  <edit mode="assign" name="hintstyle">
   <const>hintslight</const>
  </edit>
 </match>
 <match target="font">
  <test compare="more" name="pixelsize">
   <double>18</double>
  </test>
  <edit mode="assign" name="hintstyle">
   <const>hintnone</const>
  </edit>
 </match>
 <dir>~/.local/share/fonts</dir>
</fontconfig>
"""


def _typography(**rest: object) -> Typography:
    return Typography(
        faces={
            FontRole.INTERFACE: FontFace("Cantarell", 11),
            FontRole.MONOSPACE: FontFace("Fira Mono", 10),
        },
        **rest,  # type: ignore[arg-type]
    )


def _font_edits(document: str) -> dict[str, str]:
    """Read the properties BigStyle's own block assigns, out of the parsed XML."""
    root = ElementTree.fromstring(document)
    block = root.findall("match")[-1]
    return {
        edit.attrib["name"]: (edit[0].text or "")
        for edit in block.findall("edit")
        if len(edit) == 1
    }


def test_block_is_read_last() -> None:
    """Last is the whole reason this file was chosen over a `conf.d` snippet.

    `/etc/fonts/conf.d/50-user.conf` includes `fontconfig/conf.d` before
    `fontconfig/fonts.conf`, and for one property the final `assign` wins, so
    a tidy snippet would be overridden by the block KDE writes here, and every
    switch on the page would move nothing.
    """
    merged = merge_block(KDE_WRITTEN_CONFIG, render_block(_typography()))

    assert merged.index(MARKER_START) > merged.rindex("<dir>~/.local/share/fonts</dir>")
    assert merged.rindex(MARKER_END) < merged.rindex("</fontconfig>")
    assert _font_edits(merged) == {
        "antialias": "true",
        "hinting": "true",
        "hintstyle": "hintslight",
        "rgba": "none",
        "lcdfilter": "lcdnone",
    }


def test_merge_keeps_others_text() -> None:
    merged = merge_block(KDE_WRITTEN_CONFIG, render_block(_typography()))

    assert "<dir>~/.local/share/fonts</dir>" in merged
    assert '<test compare="more" name="pixelsize">' in merged
    assert strip_block(merged) == KDE_WRITTEN_CONFIG


def test_second_apply_replaces_the_block() -> None:
    """An apply is not a rare event, and a file that grows on each one is a leak."""
    once = merge_block(KDE_WRITTEN_CONFIG, render_block(_typography()))
    twice = merge_block(once, render_block(_typography()))
    changed = merge_block(
        twice,
        render_block(_typography(rendering=FontRendering(hint_style=HintStyle.FULL))),
    )

    assert twice == once
    assert changed.count(MARKER_START) == 1
    assert _font_edits(changed)["hintstyle"] == "hintfull"


def test_rendering_choices_reach_freetype() -> None:
    """`hinting` and `hintstyle` are two properties and have to agree.

    FreeType reads the boolean first, so `hintfull` beside `hinting=false`
    renders unhinted while the file claims full hinting: a state where reading
    the configuration and looking at the screen give different answers.
    """
    off = render_block(
        _typography(rendering=FontRendering(antialias=False, hint_style=HintStyle.NONE))
    )
    subpixel = render_block(
        _typography(
            rendering=FontRendering(hint_style=HintStyle.MEDIUM, subpixel=SubpixelOrder.BGR)
        )
    )
    document = f"<fontconfig>{off}{subpixel}</fontconfig>"
    root = ElementTree.fromstring(document)
    first, second = (
        {edit.attrib["name"]: (edit[0].text or "") for edit in match.findall("edit")}
        for match in root.findall("match")
    )

    assert first == {
        "antialias": "false",
        "hinting": "false",
        "hintstyle": "hintnone",
        "rgba": "none",
        "lcdfilter": "lcdnone",
    }
    assert second == {
        "antialias": "true",
        "hinting": "true",
        "hintstyle": "hintmedium",
        "rgba": "bgr",
        "lcdfilter": "lcddefault",
    }


def test_generic_families_bound_only_on_request() -> None:
    """`sans-serif` decides what a web page looks like, so it stays opt-in."""
    plain = render_block(_typography())
    bound = render_block(_typography(document_families=True))
    aliases = {
        alias.findtext("family"): alias.find("prefer/family").text  # type: ignore[union-attr]
        for alias in ElementTree.fromstring(f"<fontconfig>{bound}</fontconfig>").findall("alias")
    }

    assert "<alias>" not in plain
    assert aliases == {"sans-serif": "Cantarell", "monospace": "Fira Mono"}
    # A serif face is a different decision, and pointing it at a sans family
    # would silently delete the distinction documents are typeset with.
    assert "serif</family>" not in bound.replace("sans-serif</family>", "")


def test_documents_get_the_patched_family() -> None:
    """The Nerd Font build carries the interface's Medium rule; pages keep their weight."""
    typography = Typography(
        faces={FontRole.INTERFACE: FontFace("Noto Sans Nerd Font", 10)},
        document_families=True,
    )

    root = ElementTree.fromstring(f"<fontconfig>{render_block(typography)}</fontconfig>")

    assert root.findtext("alias/prefer/family") == "Noto Sans"


def test_family_name_stays_inside_its_element() -> None:
    """The family arrives from a font chooser, so this is a trust boundary."""
    hostile = Typography(
        faces={FontRole.INTERFACE: FontFace("A & B <script>", 11)},
        document_families=True,
    )

    block = render_block(hostile)

    assert "A &amp; B &lt;script&gt;" in block
    root = ElementTree.fromstring(f"<fontconfig>{block}</fontconfig>")
    assert root.findtext("alias/prefer/family") == "A & B <script>"


@pytest.mark.parametrize("existing", ["", "not xml at all", "<fontconfig>"])
def test_foreign_file_is_refused(existing: str) -> None:
    """Appending to a broken file turns something fixable into something silent."""
    with pytest.raises(ValueError):
        merge_block(existing, render_block(_typography()))


def test_new_file_parses_and_leaves_nothing() -> None:
    document = with_block("", render_block(_typography()))

    assert ElementTree.fromstring(document).tag == "fontconfig"
    assert "urn:fontconfig:fonts.dtd" in document
    assert without_block(document) == SKELETON


def test_removing_the_block_keeps_the_rest() -> None:
    document = with_block(KDE_WRITTEN_CONFIG, render_block(_typography(document_families=True)))

    assert MARKER_START in document
    assert without_block(document) == KDE_WRITTEN_CONFIG


@pytest.mark.parametrize(
    "existing",
    [
        KDE_WRITTEN_CONFIG,
        KDE_WRITTEN_CONFIG.replace("</fontconfig>", "\n\n</fontconfig>"),
        KDE_WRITTEN_CONFIG.replace("</fontconfig>", "  </fontconfig>"),
        KDE_WRITTEN_CONFIG.rstrip("\n"),
        "<fontconfig><dir>x</dir></fontconfig>",
        "<fontconfig><dir>x</dir>  </fontconfig>\n",
        "<fontconfig>\n</fontconfig>\n<!-- after the root -->\n",
        "<fontconfig>\n</fontconfig>\n<!-- ends with </fontconfig> -->\n",
        "<fontconfig>\n</fontconfig >\n",
    ],
)
def test_strip_undoes_merge(existing: str) -> None:
    merged = merge_block(existing, render_block(_typography()))

    assert strip_block(merged) == existing
    assert ElementTree.fromstring(merged).findall("match")[-1].find("edit") is not None
    assert merge_block(merged, render_block(_typography())) == merged


def test_block_only_file_keeps_skeleton() -> None:
    block = render_block(_typography())

    assert without_block(block) == SKELETON
