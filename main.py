"""Launch BigStyle directly from the development source tree."""

import sys
from importlib import import_module
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
SOURCE_PATHS = (
    PROJECT_ROOT / "packages" / "core" / "src",
    PROJECT_ROOT / "packages" / "gui" / "src",
)
sys.path[:0] = [str(path) for path in SOURCE_PATHS]


if __name__ == "__main__":
    application = import_module("bigstyle_gui.app")
    raise SystemExit(application.main())
