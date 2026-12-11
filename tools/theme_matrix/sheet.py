#!/usr/bin/env python3
"""Put the four toolkit renders of each case side by side: sheet.py OUT."""

import sys
from pathlib import Path

from PIL import Image, ImageDraw

TOOLKITS = ("gtk3", "gtk4", "qt5", "qt6")

for case in sorted(path for path in Path(sys.argv[1]).iterdir() if (path / "gtk4.png").exists()):
    images = [Image.open(case / f"{name}.png").convert("RGB") for name in TOOLKITS]
    width = max(image.width for image in images)
    height = max(image.height for image in images)
    sheet = Image.new("RGB", (width * 2 + 30, height * 2 + 60), "#808080")
    draw = ImageDraw.Draw(sheet)
    for index, (name, image) in enumerate(zip(TOOLKITS, images, strict=True)):
        x, y = (index % 2) * (width + 10) + 10, (index // 2) * (height + 25) + 20
        draw.text((x, y - 15), f"{case.name} {name}", fill="black")
        sheet.paste(image, (x, y))
    sheet.save(case / "sheet.png")
    print(case / "sheet.png")
