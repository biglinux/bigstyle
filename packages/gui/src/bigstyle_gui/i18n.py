"""Gettext setup for the BigStyle graphical interface."""

import gettext

_translation = gettext.translation("bigstyle", fallback=True)
_ = _translation.gettext
