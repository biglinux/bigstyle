import os
import select
import time
from pathlib import Path

import pytest
from bigstyle.background_effect import BlurAnnouncement

pytestmark = pytest.mark.skipif(
    os.environ.get("BIGSTYLE_CONTRACT_DISPLAY") != "1" or not os.environ.get("WAYLAND_DISPLAY"),
    reason="needs a dedicated Wayland display",
)


def _heard(announcement: BlurAnnouncement, blurs: bool) -> bool:
    deadline = time.monotonic() + 5
    while announcement.blurs != blurs and time.monotonic() < deadline:
        if select.select([announcement], [], [], 0.1)[0]:
            announcement.dispatch()
    return announcement.blurs == blurs


def test_announcement_follows_the_compositor() -> None:
    named = os.environ.get("BIGSTYLE_COMPOSITOR_CONFIG")
    if not named:
        pytest.skip("needs BIGSTYLE_COMPOSITOR_CONFIG, the file of the compositor in use")
    config = Path(named)
    original = config.read_text() if config.exists() else ""
    if "[effects]" in original:
        pytest.skip("the compositor's configuration already sets its effects")
    announcement = BlurAnnouncement()
    try:
        config.write_text(f"{original}\n[effects]\nblur = false\n")
        assert _heard(announcement, False)
        config.write_text(f"{original}\n[effects]\nblur = true\n")
        assert _heard(announcement, True)
    finally:
        config.write_text(original)
        announcement.close()
