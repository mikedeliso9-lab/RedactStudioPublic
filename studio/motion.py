"""Accessibility and appearance settings of the system (animations, contrast), through studio.platform.
REDACTSTUDIO_ANIMATIONS / REDACTSTUDIO_HIGH_CONTRAST force them for testing."""

import os

from .platform import current


def animations_on():
    """False when the user turned animations off (Windows: "Show animations in Windows"; macOS: "Reduce motion"),
    or REDACTSTUDIO_ANIMATIONS=0, for testing."""
    forced = os.environ.get("REDACTSTUDIO_ANIMATIONS")
    if forced in ("0", "1"):
        return forced == "1"
    return current.animations_on()


def high_contrast_on():
    """True when Windows' Contrast themes or macOS' "Increase contrast" is on (or REDACTSTUDIO_HIGH_CONTRAST=1)."""
    forced = os.environ.get("REDACTSTUDIO_HIGH_CONTRAST")
    if forced in ("0", "1"):
        return forced == "1"
    return current.high_contrast_on()


def text_scale():
    """How much bigger text is: the system's text size (Windows "Make text bigger"), or REDACTSTUDIO_TEXT_SCALE for
    testing (tools/ui_audit.py). 1.0 to 2.25."""
    forced = os.environ.get("REDACTSTUDIO_TEXT_SCALE")
    try:
        value = float(forced) if forced else current.text_scale()
    except ValueError:
        value = 1.0
    return min(max(value, 1.0), 2.25)


SYS_COLORS = ("window", "text", "highlight", "highlightText", "buttonFace", "grayText", "buttonText", "hotlight")


def system_colors():
    """The current system colours as "#rrggbb" (in a Windows contrast theme: the theme's own colours). Empty if they
    can't be read. Developer only (REDACTSTUDIO_DEV=1): REDACTSTUDIO_SYS_COLORS='{"window": "#000000", ...}' stands in
    for a theme, to look at one without changing Windows."""
    forced = os.environ.get("REDACTSTUDIO_SYS_COLORS") if os.environ.get("REDACTSTUDIO_DEV") == "1" else None
    if forced:
        import json

        try:
            return {k: str(v) for k, v in json.loads(forced).items() if k in SYS_COLORS}
        except ValueError:
            pass
    return current.system_colors()
