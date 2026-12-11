"""GTK 3 lets the desktop through as GTK 4 does: once, at the part's own opacity."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from bigstyle.depth import DepthPreferences, Look
from bigstyle.gtk import generate_gtk3_css
from bigstyle.model import AppearanceProfile, SurfaceOpacity, ThemeVariant

pytestmark = pytest.mark.skipif(
    os.environ.get("BIGSTYLE_CONTRACT_DISPLAY") != "1",
    reason="set BIGSTYLE_CONTRACT_DISPLAY=1 under a dedicated display",
)


@pytest.mark.parametrize("look", [Look.FLAT, Look.SOFT, Look.MOULDED])
@pytest.mark.parametrize("variant", list(ThemeVariant))
def test_every_part_shows_its_own_opacity(
    tmp_path: Path, variant: ThemeVariant, look: Look
) -> None:
    profile = AppearanceProfile.defaults(variant).with_changes(
        surface_opacity=SurfaceOpacity(headerbar=80, sidebar=80, window=80)
    )
    sheet = tmp_path / "bigstyle-live.css"
    sheet.write_text(generate_gtk3_css(profile, DepthPreferences(look=look)))
    environment = {
        key: value
        for key, value in os.environ.items()
        if key not in ("GTK3_MODULES", "GTK_MODULES")
    }
    run = subprocess.run(
        [sys.executable, str(Path(__file__).parent / "gtk3_planes_app.py"), str(sheet)],
        env={**environment, "GTK_THEME": "adw-gtk3", "XDG_CONFIG_HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )

    alphas = json.loads(run.stdout)
    assert all(abs(alpha - 204) <= 3 for alpha in alphas.values()), alphas
