"""The options of `bigstyle-gui`, as a program that starts it sees them."""

import os
import subprocess
import sys

import pytest


def _gui(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "bigstyle_gui.app", *arguments],
        capture_output=True,
        check=False,
        encoding="utf-8",
        # In English, and from this checkout rather than an installed copy.
        env={**os.environ, "LANGUAGE": "C", "LC_ALL": "C", "PYTHONPATH": os.pathsep.join(sys.path)},
        timeout=30,
    )


def test_help_lists_the_program_options() -> None:
    shown = _gui("--help")

    assert shown.returncode == 0, shown.stderr
    for option in ("--app=ID", "--app-name=NAME", "--new"):
        assert option in shown.stdout


@pytest.mark.parametrize("arguments", [("--new",), ("--app-name", "Terminal")])
def test_program_option_needs_app(arguments: tuple[str, ...]) -> None:
    refused = _gui(*arguments)

    assert refused.returncode == 1
    assert "--app" in refused.stderr
    assert "Unknown option" not in refused.stderr


def test_app_refuses_invalid_program_id() -> None:
    refused = _gui("--app", "Big Term")

    assert refused.returncode == 1
    assert "Not a program id: 'Big Term'" in refused.stderr
