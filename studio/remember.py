"""What the app remembers between runs that isn't a setting: the window (size, place, maximized), the panel sizes and
the last folders used. Kept with QSettings in an .ini file next to settings.json (never in the registry). Only folders
are stored, never the names of the user's own files."""

from pathlib import Path
from typing import cast

from PySide6.QtCore import QRect, QSettings

from . import paths

MIN_VISIBLE = 120  # at least this much of the window (pixels, each way) must be on a screen to be restored


def store():
    return QSettings(str(paths.SETTINGS_DIR / "window.ini"), QSettings.Format.IniFormat)


def safe_geometry(saved, screens, size_default=(1440, 900)):
    """Where to put the window: the saved rectangle (x, y, w, h) if enough of it is on one of the screens' available
    areas (QRects); otherwise the saved size (or the default), centred on the first screen, never bigger than it.
    Returns (x, y, w, h)."""
    if not screens:
        return saved or (0, 0, *size_default)
    if saved:
        rect = QRect(*saved)
        for area in screens:
            overlap = rect.intersected(area)
            if overlap.width() >= MIN_VISIBLE and overlap.height() >= MIN_VISIBLE:
                return saved
    area = screens[0]
    w, h = (saved[2], saved[3]) if saved else size_default
    w, h = min(w, area.width()), min(h, area.height())
    return (area.x() + (area.width() - w) // 2, area.y() + (area.height() - h) // 2, w, h)


def load_window():
    s = store()
    rect = s.value("window/rect")
    try:
        rect = tuple(int(v) for v in rect) if rect else None
    except (TypeError, ValueError):
        rect = None
    maximized = str(s.value("window/maximized", "true")).lower() == "true"
    return rect, maximized


def save_window(rect, maximized):
    s = store()
    s.setValue("window/rect", [int(v) for v in rect])
    s.setValue("window/maximized", bool(maximized))
    s.sync()


def panel(name, default):
    try:
        return int(cast("str | int", store().value(f"panels/{name}", default)))
    except (TypeError, ValueError):
        return default


def save_panel(name, value):
    s = store()
    s.setValue(f"panels/{name}", int(value))
    s.sync()


def last_folder(kind):
    """The folder last used to open files of this kind ("photos", "videos", "any"), if it still exists."""
    value = store().value(f"folders/{kind}")
    return Path(value) if value and Path(value).is_dir() else None


def save_folder(kind, folder):
    """Remember a FOLDER (never a file name). A folder is stored as it is; a file (or a path that is not there, like a
    file that was just deleted) gives its parent folder; if that is not a folder either, nothing is stored."""
    path = Path(folder)
    if path.is_dir():
        target = path
    elif path.parent.is_dir():
        target = path.parent
    else:
        return
    s = store()
    s.setValue(f"folders/{kind}", str(target))
    s.sync()
