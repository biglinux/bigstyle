"""The catalog has to list every module that has something to translate."""

import pathlib
import re

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_SOURCE = _ROOT / "packages" / "gui" / "src" / "bigstyle_gui"


def test_every_translated_module_is_extracted() -> None:
    """A module missing from POTFILES.in loses its strings without failing anything.

    `xgettext` never reads it, so `msgmerge` retires its entries as obsolete and
    the window shows them in English.
    """
    listed = {
        line.strip()
        for line in (_ROOT / "po" / "POTFILES.in").read_text().splitlines()
        if line.strip()
    }
    marks = re.compile(r"(?<![\w.])_\(")
    for module in sorted(_SOURCE.glob("*.py")):
        if not marks.search(module.read_text()):
            continue
        assert str(module.relative_to(_ROOT)) in listed, module.name
