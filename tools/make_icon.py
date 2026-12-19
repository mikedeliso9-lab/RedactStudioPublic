"""Draw RedactStudio's logo, "Pixel lens" (an original drawing, no third-party art): a rounded tile in a deep navy to
teal gradient, a clean white ring for a face, whose right half dissolves into rounded pixels that fade out. Writes
assets/logo.png (512 px: the title bar, About, the splash) and assets/RedactStudio.ico (16-256 px: the window, the
taskbar, the installer).

Run:  .venv\\Scripts\\python tools\\make_icon.py
"""

from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
NAVY, TEAL = (14, 30, 48), (12, 128, 120)  # the tile's gradient, top-left to bottom-right
WHITE = (255, 255, 255)


def _layer(base: Image.Image, color, mask: Image.Image) -> None:
    """Paint `color` over base through mask (0-255), blending (never cutting a hole in the tile)."""
    layer = Image.new("RGBA", base.size, color + (0,))
    layer.putalpha(mask)
    base.alpha_composite(layer)


def draw(s: int = 1024) -> Image.Image:
    # The tile: a diagonal gradient, rounded corners (a squircle-like 22.5% radius)
    t = (np.add.outer(np.arange(s), np.arange(s)) / (2 * (s - 1)))[..., None]
    grad = (np.array(NAVY) * (1 - t) + np.array(TEAL) * t).round().astype(np.uint8)
    tile_mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(tile_mask).rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.225), fill=255)
    out = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    out.paste(Image.fromarray(grad, "RGB").convert("RGBA"), (0, 0), tile_mask)

    # The ring's left half: the face, crisp
    cx, cy, r, w = s * 0.5, s * 0.5, s * 0.30, s * 0.06
    ring = Image.new("L", (s, s), 0)
    d = ImageDraw.Draw(ring)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
    d.ellipse([cx - r + w, cy - r + w, cx + r - w, cy + r - w], fill=0)
    left = Image.new("L", (s, s), 0)
    ImageDraw.Draw(left).rectangle([0, 0, cx, s], fill=255)
    _layer(out, WHITE, ImageChops.multiply(ring, left))

    # The right half: rounded pixels inside the disc, fading out to the right (the face being covered)
    pixels = Image.new("L", (s, s), 0)
    d = ImageDraw.Draw(pixels)
    step = s * 0.072
    size = step * 0.78
    for i in range(12):
        for j in range(12):
            x = cx + i * step + (step - size) / 2
            y = cy - r + j * step + (step - size) / 2
            mx, my = x + size / 2, y + size / 2
            if mx < cx or (mx - cx) ** 2 + (my - cy) ** 2 > (r + step * 0.1) ** 2:
                continue
            alpha = int(255 * max(0.18, 1 - (mx - cx) / (r * 1.15)))
            d.rounded_rectangle([x, y, x + size, y + size], radius=size * 0.28, fill=alpha)
    _layer(out, WHITE, pixels)
    return out


def main():
    big = draw(1024)
    big.resize((512, 512), Image.Resampling.LANCZOS).save(ASSETS / "logo.png", optimize=True)
    sizes = [(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 128, 256)]
    big.resize((256, 256), Image.Resampling.LANCZOS).save(ASSETS / "RedactStudio.ico", sizes=sizes)
    print("wrote assets/logo.png and assets/RedactStudio.ico")


if __name__ == "__main__":
    main()
