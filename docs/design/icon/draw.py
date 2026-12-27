"""Draws Fleur's app icon: a lantana cluster on oatmeal. `python3 docs/design/icon/draw.py` (needs Pillow).

Pim chose it on Dec 27, 2026, from the iPhone test (docs/look-and-feel.md, Her app icon). It is drawn at 1024 pixels
and scaled down, so every size is the same drawing.
"""

import math
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).parent
SIZES = (1024, 512, 192, 180)
ADD_ON = HERE.parents[2] / "extension"
ADD_ON_SIZES = (16, 32, 48, 128)  # the Chrome add-on's toolbar, settings page and notification sizes
OATMEAL, LEAVES = "#f4efe6", ("#5f7d5a", "#6b8a64")
RINGS = (  # distance from the middle, florets, petal colour, eye colour: lantana opens from the edge in
    (300, 12, "#c2477a", "#f6d6e2"),
    (195, 9, "#e8845f", "#fbe0d2"),
    (95, 6, "#f2c14e", "#e8845f"),
)


def draw() -> Image.Image:
    n = 1024
    img = Image.new("RGB", (n, n), OATMEAL)
    d = ImageDraw.Draw(img)
    cx, cy = n / 2, n / 2 + 10
    for angle, colour in zip((215, 325), LEAVES):
        a = math.radians(angle)
        x, y = cx + 250 * math.cos(a), cy - 250 * math.sin(a) + 120
        d.ellipse([x - 150, y - 70, x + 150, y + 70], fill=colour)
    for r, count, petal, eye in RINGS:
        size = {12: 78, 9: 70, 6: 62}[count]
        for i in range(count):
            a = 2 * math.pi * i / count + (0.3 if count == 9 else 0)
            x, y = cx + r * math.cos(a), cy - 60 + r * math.sin(a) * 0.82
            d.ellipse([x - size, y - size, x + size, y + size], fill=petal)
            d.ellipse([x - size * 0.18, y - size * 0.18, x + size * 0.18, y + size * 0.18], fill=eye)
    d.ellipse([cx - 60, cy - 120, cx + 60, cy], fill=RINGS[2][2])
    return img


if __name__ == "__main__":
    master = draw()
    for size in SIZES:
        master.resize((size, size), Image.LANCZOS).save(HERE / f"fleur-{size}.png", optimize=True)
    for size in ADD_ON_SIZES:
        master.resize((size, size), Image.LANCZOS).save(ADD_ON / f"icon{size}.png", optimize=True)
    print("drew", ", ".join(f"fleur-{s}.png" for s in SIZES), "and the add-on's", ", ".join(map(str, ADD_ON_SIZES)))
