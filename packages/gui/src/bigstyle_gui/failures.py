"""Why a read or write failed, as the window says it: in the person's language."""

import sys

from bigstyle.storage import UnsupportedFormat

from bigstyle_gui.i18n import _


def reason(error: Exception, *, theme_file: bool = False) -> str:
    """Say why `error` happened, and write its own text to stderr for a report.

    With `theme_file`, the read was of a theme, so content BigStyle refuses
    makes it an invalid theme. An error no reason covers keeps its own text.
    """
    print(f"bigstyle-gui: {error}", file=sys.stderr)
    if isinstance(error, OSError):
        path = error.filename
        if isinstance(error, FileNotFoundError):
            return _("{path} does not exist").format(path=path) if path else _("a file is missing")
        if isinstance(error, PermissionError):
            if path:
                return _("permission to use {path} was denied").format(path=path)
            return _("permission was denied")
        if error.strerror:
            # The C library's words, which GTK's locale already translated.
            return f"{path}: {error.strerror}" if path else error.strerror
    if isinstance(error, UnsupportedFormat):
        return _("{path} is in a format this version of BigStyle does not read").format(
            path=error.path
        )
    if theme_file and isinstance(error, ValueError):
        return _("the file is not a valid BigStyle theme")
    return str(error)
