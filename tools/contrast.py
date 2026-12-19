"""Text contrast of every text / background pair the app uses (WCAG 2 formula). Transparent colours are blended
over Black as the app draws them. Text on pictures is checked against the worst case (a white picture under the
glass). Disabled text is listed but exempt (as in WCAG).

Run:  python tools/contrast.py
"""

BLACK, OFF_WHITE, RED, DARK_RED = (0, 0, 0), (255, 240, 221), (196, 7, 6), (171, 0, 0)
WHITE = (255, 255, 255)


def blend(fg, alpha, bg):
    return tuple(round(f * alpha + b * (1 - alpha)) for f, b in zip(fg, bg))


def ow(a, over=BLACK):
    return blend(OFF_WHITE, a, over)


def lum(c):
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = (ch(v) for v in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


PANEL, FIELD, POPUP, HOVER = ow(0.035), ow(0.05), ow(0.07), ow(0.07)
PAIRS = [
    ("Body text (Off-White) on Black", OFF_WHITE, BLACK, True),
    ("Secondary text (72%) on Black", ow(0.72), BLACK, True),
    ("Quiet notes (62%) on Black", ow(0.62), BLACK, True),
    ("Quiet notes (62%) on a panel", ow(0.62, PANEL), PANEL, True),
    ("Secondary text (72%) on a selected row", ow(0.72, ow(0.09)), ow(0.09), True),
    ("Shortcut caps (72%) on a field", ow(0.72, FIELD), FIELD, True),
    ("Text on menus / tooltips / messages", OFF_WHITE, POPUP, True),
    ("Quiet text on menus (62%)", ow(0.62, POPUP), POPUP, True),
    ("Main button label (Off-White) on Red", OFF_WHITE, RED, True),
    ("Main button label on Dark Red (hover / pressed)", OFF_WHITE, DARK_RED, True),
    ("Selected segment (Black on Off-White)", BLACK, OFF_WHITE, True),
    ("Face label, hidden (Off-White on Red)", OFF_WHITE, RED, True),
    ("Face label, shown (Black on Off-White)", BLACK, OFF_WHITE, True),
    ("Receipt warning (Off-White on Dark Red)", OFF_WHITE, DARK_RED, True),
    ("Canvas pill text over a WHITE picture, glass 55% Black (before)", OFF_WHITE, blend(BLACK, 0.55, WHITE), True),
    ("Canvas pill text over a WHITE picture, glass 72% Black (now)", OFF_WHITE, blend(BLACK, 0.72, WHITE), True),
    ("Disabled text (32%) on Black (exempt)", ow(0.32), BLACK, False),
]


def main():
    print("| Text / background | Contrast | 4.5:1 |")
    print("|---|---|---|")
    bad = 0
    for name, fg, bg, needed in PAIRS:
        r = ratio(fg, bg)
        ok = r >= 4.5
        bad += needed and not ok and "(before)" not in name
        print(f"| {name} | {r:.1f}:1 | {'yes' if ok else ('exempt' if not needed else 'NO')} |")
    return bad


if __name__ == "__main__":
    raise SystemExit(main())
