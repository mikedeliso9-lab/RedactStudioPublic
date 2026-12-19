"""Design-system audit of the QML: spacing / margins / paddings off the 4 px grid, font sizes outside the type scale,
icon sizes other than 16 / 20 (and the few named larger ones), and radii not taken from Theme. Prints a list; exits
1 if anything is off (so it can be a check).

Font sizes: a size written as a plain number (font.pixelSize: 14 instead of Theme.px(14) or a Theme size) is a
finding, except in Splash.qml (shown before the theme loads, in a window of fixed size).

Run:  .venv\\Scripts\\python tools\\design_audit.py"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QML = ROOT / "studio" / "qml"
TYPE_SCALE = {10, 11, 12, 13, 14, 15, 16, 20, 22, 24, 26, 30, 46, 72}  # Theme sizes, headings, 2 display sizes
ICON_SIZES = {12, 14, 16, 20, 22, 24, 28, 30}  # 16 / 20 in controls; 12-14 glyphs in chips; 22+ = feature icons
SPACING = re.compile(r"\b(spacing|[a-z]*[mM]argins?|[a-z]*[pP]adding)\s*:\s*(\d+(?:\.\d+)?)\b")
FONT = re.compile(r"font\.pixelSize\s*:\s*(?:Theme\.px\()?(\d+)\b")
BARE_FONT = re.compile(r"font\.pixelSize\s*:\s*\d")  # a plain number right after the colon (no Theme.px / Theme size)
ICON = re.compile(r"\b(?:iconSize|size)\s*:\s*(\d+)\b")
RADIUS = re.compile(r"\bradius\s*:\s*(\d+)\b")


BARE_FONT_ALLOWED = {"Splash.qml"}


def audit(bare_fonts: bool = True) -> list[tuple[str, str]]:
    """Every finding as (file:line, what is wrong). bare_fonts switches on the plain-number font rule."""
    found: list[tuple[str, str]] = []
    for f in sorted(QML.rglob("*.qml")):
        if f.parent.name == "theme":
            continue
        lines = f.read_text(encoding="utf-8").splitlines()
        for n, line in enumerate(lines, 1):
            where = f"{f.relative_to(QML)}:{n}"
            for m in SPACING.finditer(line):
                v = float(m.group(2))
                if v not in (0, 1, 2, 3) and v % 4 != 0:  # 1-3 px: hairline nudges, allowed
                    found.append((where, f"{m.group(1)} {m.group(2)} (not on the 4 px grid)"))
            for m in FONT.finditer(line):
                if int(m.group(1)) not in TYPE_SCALE:
                    found.append((where, f"font size {m.group(1)} (not in the type scale)"))
            if bare_fonts and f.name not in BARE_FONT_ALLOWED and BARE_FONT.search(line):
                found.append((where, "font size written as a plain number (use Theme.px(n) or a Theme size)"))
            if "Icon" in line or "iconSize" in line:
                for m in ICON.finditer(line):
                    if int(m.group(1)) not in ICON_SIZES:
                        found.append((where, f"icon size {m.group(1)}"))
            for m in RADIUS.finditer(line):
                v = int(m.group(1))
                near = "\n".join(lines[max(0, n - 7) : n])
                pill = re.search(rf"\b(height|width)\s*:\s*{2 * v}\b", near)  # a pill: radius = half its size
                if v not in (0, 1, 2, 3) and not pill and "height / 2" not in line and "width / 2" not in line:
                    found.append((where, f"radius {v} (use Theme.radius / radiusPanel / radiusCard, or a pill)"))
    return found


def main(argv: list[str]) -> int:
    found = audit()
    for where, what in found:
        print(f"{where}: {what}")
    print(f"{len(found)} findings")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
