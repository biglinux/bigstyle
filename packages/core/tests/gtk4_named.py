"""Read BigStyle's GTK 4 output back in named-color form, for assertions.

The published GTK 4 file carries its colors as custom properties so a
per-window scheme can replace them (`bigstyle.gtk.gtk4_as_variables`). The
relief tests were written against the named spelling, which is still what the
GTK 3 file uses; this turns the one back into the other so both toolkits are
checked by the same assertions.
"""

import functools
import re

from bigstyle import gtk

_ROOT = re.compile(r"\A:root \{\n(.*?)\n\}\n", re.DOTALL)
_DECLARATION = re.compile(r"^  --([a-z0-9-]+): (.*);$")
_READ = re.compile(r"var\(--([a-z0-9-]+)\)")


def _name(variable: str) -> str:
    return variable.replace("-", "_")


def named(css: str) -> str:
    """Invert `gtk4_as_variables`: definitions back to `@define-color`."""
    root = _ROOT.match(css)
    definitions = []
    body = css
    if root:
        body = css[root.end() :]
        for line in root.group(1).splitlines():
            declared = _DECLARATION.match(line)
            if not declared:
                continue
            name, value = _name(declared.group(1)), declared.group(2)
            if value == f"@{name}":
                continue  # a bridge to a name another file defines
            value = _READ.sub(lambda read: f"@{_name(read.group(1))}", value)
            definitions.append(f"@define-color {name} {value};\n")
    return "".join(definitions) + _READ.sub(lambda read: f"@{_name(read.group(1))}", body)


@functools.wraps(gtk.generate_gtk4_css)
def generate_gtk4_css(*args, **kwargs) -> str:  # type: ignore[no-untyped-def]
    return named(gtk.generate_gtk4_css(*args, **kwargs))
