"""The design tokens in `roles.json`.

The package installs the file to `/usr/share/bigstyle`, so the compositor can
read the static numbers (radii, elevation, springs) without Python.
"""

import json
from functools import cache
from pathlib import Path
from typing import Any

from bigstyle.model import AppearanceProfile


@cache
def roles_file() -> dict[str, Any]:
    """Return the whole of `roles.json`."""
    tokens: dict[str, Any] = json.loads(
        Path(__file__).with_name("roles.json").read_text(encoding="utf-8")
    )
    return tokens


def scheme_shade(profile: AppearanceProfile) -> str:
    """Return the shade of `profile`'s scheme, which big-compositor's shadows take by default."""
    shade: str = roles_file()["elevation"][profile.variant.value]["shade"]
    return shade


def corner_radii(radius: int) -> dict[str, int]:
    """Return the radius series of the Corners step a control radius is nearest to.

    The window's is the radius libadwaita and adw-gtk3 windows wear at that step.
    """
    # Imported here: appearance reaches this module through the stylesheets.
    from bigstyle.appearance import CORNER_STEPS, nearest_step

    series = roles_file()["radius"]
    step = CORNER_STEPS[nearest_step(CORNER_STEPS, radius)].label
    return dict(zip(series["names"], series["corners"][step], strict=True))


def token_declarations(profile: AppearanceProfile) -> str:
    """Return the radii, spacing, elevation, motion and glass of `profile` as declarations.

    The radii follow the Corners step (`corner_radii`), and a pill stays a
    pill. The rim (`--rim`, which both elevations draw) is `--ink`, or
    libadwaita's text color while the color roles are refused, at the
    scheme's own alpha where it has one, else the elevation's. Dark ink over
    a light plane moves CIE L* less than the same alpha of light ink moves a
    dark plane, so the light scheme takes a stronger one.
    """
    tokens = roles_file()
    scheme = profile.variant.value
    values = {
        f"r-{name}": f"{value}px" for name, value in corner_radii(profile.corner_radius).items()
    }
    values["r-pill"] = f"{tokens['radius']['pill']}px"
    values.update((f"space-{space}", f"{space}px") for space in tokens["space"])
    elevation = tokens["elevation"]
    own = elevation[scheme]
    rim = own.get("rim", elevation["rim"])
    values["rim"] = f"alpha(var(--ink, var(--window-fg-color)), {rim:g})"
    rims = ["0 0 0 1px var(--rim)"]
    if own["top_light"]:
        rims.insert(0, f"inset 0 1px 0 alpha(white, {own['top_light']:g})")
    shade = own["shade"]
    shadows = [
        f"0 {shadow['y']}px {shadow['blur']}px {shadow['spread']}px alpha({shade}, {alpha:g})"
        for shadow, alpha in zip(elevation["shadows"], own["shadow_alpha"], strict=True)
    ]
    values["elev-1"] = ", ".join(rims)
    values["elev-2"] = ", ".join([*rims, *shadows])
    values["veil"] = f"alpha({shade}, {own['veil']:g})"
    motion = tokens["motion"]
    values.update(
        (f"dur-{name}", f"{motion['springs'][spring]['settles_ms']}ms")
        for name, spring in motion["durations"].items()
    )
    values.update(
        (f"ease-{name}", f"cubic-bezier({', '.join(f'{point:g}' for point in curve)})")
        for name, curve in motion["curves"].items()
    )
    values["glass-opacity"] = f"{tokens['glass_opacity'][scheme]}%"
    return "\n".join(f"  --{name}: {value};" for name, value in values.items())


def reduced_motion_root() -> str:
    """Return a `:root` that makes every CSS duration instant, for reduced motion."""
    lines = [f"  --dur-{name}: 0ms;" for name in roles_file()["motion"]["durations"]]
    return ":root {\n" + "\n".join(lines) + "\n}\n"
