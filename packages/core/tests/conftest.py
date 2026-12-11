"""Session setup shared by the rendering fixtures."""

import os
import tempfile
from pathlib import Path

import pytest

# GTK loads the user's gtk.css from XDG_CONFIG_HOME and big-compositor's session
# gives windows its own frame, so a rendering run gets an empty configuration and
# no session name before GTK is imported, and draws only the stylesheet under test.
if os.environ.get("BIGSTYLE_CONTRACT_DISPLAY") == "1":
    os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="bigstyle-gallery-config-")
    os.environ.pop("XDG_CURRENT_DESKTOP", None)


@pytest.fixture(autouse=True)
def home_of_its_own(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Keep the suite out of the home directory of whoever is running it.

    A function given an environment without ``HOME`` falls back to
    ``Path.home()``, where it would write the developer's own configuration.
    """
    home = tmp_path_factory.mktemp("home")
    previous = {name: os.environ.get(name) for name in ("HOME", "XDG_CONFIG_HOME")}
    os.environ["HOME"] = str(home)
    os.environ["XDG_CONFIG_HOME"] = str(home / ".config")
    try:
        yield home
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
