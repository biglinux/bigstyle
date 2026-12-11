#!/usr/bin/env python3
"""Measure what the matrix painted: measure.py OUT [--json].

For each role box it reports the surface (the most common color) and the ink
(the color that stands out most from it), their WCAG contrast, and how far each
toolkit's surface is from GTK 4's (CIE76 ΔE).
"""

import json
import sys
from collections import Counter
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "packages/core/src"))
from bigstyle.color_math import cie_lab, contrast_ratio, rgb_to_hex

TOOLKITS = ("gtk3", "gtk4", "qt5", "qt6")
TEXT_ROLES = {
    "view",
    "card",
    "button",
    "suggested",
    "destructive",
    "entry",
    "link",
    "dim",
    "selection",
    "headerbar",
    "sidebar",
}


def sample(image: Image.Image, box: list[int]) -> tuple[str, str | None]:
    x, y, width, height = box
    region = image.crop((x + 2, y + 2, x + max(width - 2, 3), y + max(height - 2, 3)))
    counts = Counter(region.get_flattened_data())
    surface = rgb_to_hex(*counts.most_common(1)[0][0])
    candidates = [rgb_to_hex(*color) for color, count in counts.items() if count >= 3]
    ink = max(candidates, key=lambda color: contrast_ratio(color, surface), default=None)
    return surface, ink


def delta_e(first: str, second: str) -> float:
    a, b = cie_lab(first), cie_lab(second)
    return sum((p - q) ** 2 for p, q in zip(a, b, strict=True)) ** 0.5


def measure(case: Path) -> dict[str, dict[str, dict[str, object]]]:
    result: dict[str, dict[str, dict[str, object]]] = {}
    for toolkit in TOOLKITS:
        png = case / f"{toolkit}.png"
        if not png.exists():
            continue
        image = Image.open(png).convert("RGB")
        boxes = json.loads((case / f"{toolkit}.png.json").read_text())
        roles = {}
        for role, box in boxes.items():
            surface, ink = sample(image, box)
            entry: dict[str, object] = {"surface": surface}
            if role in TEXT_ROLES and ink:
                entry.update(ink=ink, contrast=round(contrast_ratio(ink, surface), 2))
            roles[role] = entry
        result[toolkit] = roles
    reference = result.get("gtk4", {})
    for roles in result.values():
        for role, entry in roles.items():
            if role in reference:
                entry["delta_e"] = round(delta_e(entry["surface"], reference[role]["surface"]), 1)
    return result


def main() -> int:
    out = Path(sys.argv[1])
    report = {
        case.name: measure(case)
        for case in sorted(out.iterdir())
        if (case / "gtk4.png.json").exists()
    }
    if "--json" in sys.argv:
        print(json.dumps(report, indent=1))
        return 0
    for case, toolkits in report.items():
        print(f"## {case}")
        print("| role | " + " | ".join(toolkits) + " |")
        print("|---|" + "---|" * len(toolkits))
        roles = sorted({role for roles in toolkits.values() for role in roles})
        for role in roles:
            cells = []
            for roles_of in toolkits.values():
                entry = roles_of.get(role)
                if entry is None:
                    cells.append("")
                    continue
                cell = str(entry["surface"])
                if "contrast" in entry:
                    cell += f" {entry['contrast']}:1"
                if entry.get("delta_e"):
                    cell += f" Δ{entry['delta_e']}"
                cells.append(cell)
            print(f"| {role} | " + " | ".join(cells) + " |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
