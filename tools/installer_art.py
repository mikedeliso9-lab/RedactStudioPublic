"""The installer's wizard pictures in the app's look (a light background, the logo, Nunito, the teal accent), as BMP
files in build/installer/art, at the sizes Inno Setup uses for 100% to 200% screen scaling. Run tools/make_icon.py
first (the logo).

Run:  python tools/installer_art.py
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from studio import brand  # noqa: E402  (the app's name and words)

OUT = ROOT / "build" / "installer" / "art"
BACKGROUND, INK, QUIET, ACCENT = (244, 246, 247), (20, 33, 42), (74, 86, 100), (11, 114, 104)  # Theme.qml (light)
LOGO = Image.open(ROOT / "assets" / brand.LOGO).convert("RGBA")


def font(size, bold=True):
    f = ImageFont.truetype(str(ROOT / "fonts" / brand.FONT_FILES[0]), size)
    try:
        f.set_variation_by_name("Bold" if bold else "Regular")
    except Exception:  # (a font without named styles: its default)
        pass
    return f


def large(w, h):
    k = w / 164
    img = Image.new("RGB", (w, h), BACKGROUND)
    d = ImageDraw.Draw(img)
    side = int(72 * k)
    logo = LOGO.resize((side, side), Image.Resampling.LANCZOS)
    img.paste(logo, (int(22 * k), int(40 * k)), logo)
    d.text((int(22 * k), int(126 * k)), brand.NAME, font=font(int(19 * k)), fill=INK)
    d.rounded_rectangle([int(22 * k), int(156 * k), int(62 * k), int(160 * k)], radius=int(2 * k), fill=ACCENT)
    y = int(176 * k)
    for line in ("Cover faces", "before you share."):
        d.text((int(22 * k), y), line, font=font(int(11 * k), False), fill=INK)
        y += int(15 * k)
    d.text((int(22 * k), h - int(32 * k)), "Everything stays on", font=font(int(8 * k), False), fill=QUIET)
    d.text((int(22 * k), h - int(21 * k)), "this computer.", font=font(int(8 * k), False), fill=QUIET)
    return img


def small(s):
    img = Image.new("RGB", (s, s), BACKGROUND)
    side = int(s * 0.72)
    logo = LOGO.resize((side, side), Image.Resampling.LANCZOS)
    img.paste(logo, ((s - side) // 2, (s - side) // 2), logo)
    return img


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for w, h in ((164, 314), (246, 471), (328, 628)):
        large(w, h).save(OUT / f"wizard_{w}.bmp")
    for s in (55, 83, 110):
        small(s).save(OUT / f"small_{s}.bmp")
    print("wrote", sorted(p.name for p in OUT.iterdir()))


if __name__ == "__main__":
    main()
