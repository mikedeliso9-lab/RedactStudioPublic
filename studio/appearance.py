"""Light or dark: Settings > Appearance is "system" (follow the system's own light / dark setting, the default),
"light" or "dark". The look itself is studio/qml/theme/Theme.qml (Theme.dark). Small and Qt-only, so the start-up
can use it for the splash before anything heavy is loaded."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication

CHOICES = ("system", "light", "dark")
DEFAULT = "system"


def choice(pref) -> str:
    """The setting, or the default for a missing or unknown one."""
    return pref if pref in CHOICES else DEFAULT


def system_dark() -> bool:
    """True when the system is set to dark mode (Windows: Settings > Personalization > Colors; macOS: Appearance)."""
    app = QGuiApplication.instance()
    if app is None:
        return False
    try:
        return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except Exception:  # an older Qt or platform without a colour scheme: light
        return False


def is_dark(pref) -> bool:
    c = choice(pref)
    return system_dark() if c == "system" else c == "dark"


def on_system_change(callback) -> None:
    """Call callback() when the system switches between light and dark."""
    try:
        QGuiApplication.styleHints().colorSchemeChanged.connect(lambda _scheme: callback())
    except Exception:
        pass
