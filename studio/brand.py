"""THE brand of RedactStudio, in one place: the name, the words that describe it, who made it, its licence, the
project page and the app's identifiers. The look (colours, typeface, shapes) is studio/qml/theme/Theme.qml; the icon is
drawn by tools/make_icon.py into assets/. Nothing else may spell these out (tests/test_brand.py checks).

The version number is NOT here: it lives only in version.py (the builds and the installer read it there).
Plain Python only (no Qt): the start-up, the builds and the tools import it.
"""

from pathlib import Path

NAME = "RedactStudio"
TAGLINE = "Cover faces before you share"
ONE_LINE = "Blur or cover faces in your photos and videos before you post them. Everything stays on your computer."
AUTHORS = "The RedactStudio authors"
COPYRIGHT = "© 2026 The RedactStudio authors"
# The licence of RedactStudio's own code (owner's choice, 2026-12-17): LICENSE, with the NVIDIA libraries permission
# in LICENSE-EXCEPTION.txt.
LICENCE = "GNU General Public License, version 3 or later"
# The project page, filled in once the repository is public. Shown as text only: the app never opens a network
# connection, so it is never a live link.
PROJECT_PAGE = "https://github.com/<account>/RedactStudio"

# The typeface (SIL Open Font License, bundled in fonts/nunito) and the pictures (assets/, from tools/make_icon.py)
FONT_FAMILY = "Nunito"
FONT_FILES = ("nunito/Nunito[wght].ttf", "nunito/Nunito-Italic[wght].ttf")
FALLBACK_FONT = "Segoe UI"
LOGO = "logo.png"
ICON = "RedactStudio.ico"

# This app's own identifiers: they must never change between versions (Windows and macOS would treat a new version as
# another app), and they differ from any earlier app's, so both can be installed on one computer.
APP_USER_MODEL_ID = "io.github.mikedeliso9lab.RedactStudio"  # Windows taskbar, jump list, notifications
MAC_BUNDLE_ID = "io.github.mikedeliso9lab.redactstudio"
INSTALLER_APP_ID = "9D0F03F1-582F-4284-985F-A3902EB4D17C"  # Inno Setup AppId (build/installer/RedactStudio.iss)


def font_paths(root: Path) -> list[Path]:
    """The typeface's files under an app folder (the source folder, or the packaged app's)."""
    return [root / "fonts" / name for name in FONT_FILES]


def logo_path(root: Path) -> Path | None:
    p = root / "assets" / LOGO
    return p if p.exists() else None


def words() -> dict:
    """The brand's words for the interface (studio.brand(key) in QML)."""
    return {
        "name": NAME,
        "tagline": TAGLINE,
        "oneLine": ONE_LINE,
        "copyright": COPYRIGHT,
        "licence": LICENCE,
        "projectPage": PROJECT_PAGE,
    }
