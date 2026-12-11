"""The window's writes to the desktop, each in a thread of its own, off the main loop.

`window.py` applies the draft and saves the person's themes through it, and
`style_page.py` switches the blur and writes big-compositor's outline and shadow
keys. The window closes only once none is left running
(`BigStyleWindow._on_close_request`).
"""

import threading
from collections.abc import Callable
from typing import Any, TypeVar

from gi.repository import GLib

Result = TypeVar("Result")


class BackgroundWrites:
    """Runs writes off the main loop and hands each outcome back on it.

    The threads are not daemons: a program quit in the middle of a write
    still finishes it. `settled` is called on the main loop whenever the last
    write running has ended, after that write's own callback, which may have
    started the next one.
    """

    def __init__(self, settled: Callable[[], None]) -> None:
        self._settled = settled
        self._running = 0

    @property
    def busy(self) -> bool:
        return self._running > 0

    def start(
        self,
        name: str,
        work: Callable[[], Result],
        done: Callable[[Result], None],
        failed: Callable[[Exception], None],
    ) -> None:
        """Run `work` in a thread named `name`, then `done` with its result, or
        `failed` with the error."""
        self._running += 1

        def run() -> None:
            try:
                result = work()
            # Every failure reaches the person: a write that died unreported
            # would leave its control waiting for an answer forever.
            except Exception as error:  # noqa: BLE001 reported to the person
                GLib.idle_add(self._finish, failed, error)
            else:
                GLib.idle_add(self._finish, done, result)

        threading.Thread(target=run, name=name).start()

    def _finish(self, callback: Callable[[Any], None], outcome: object) -> bool:
        self._running -= 1
        callback(outcome)
        if not self._running:
            self._settled()
        return GLib.SOURCE_REMOVE
