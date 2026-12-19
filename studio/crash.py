"""When something goes wrong: every uncaught error (on the interface thread, on background threads, and Qt's fatal
messages) shows a calm window: "Something went wrong. Your original files are safe." with COPY DETAILS and CLOSE.

The details (app version, Windows version, the error and where it happened) have every path, file name and the
Windows user name replaced by placeholders. NOTHING is sent anywhere and NOTHING is written to disk: the details
only reach the clipboard when the user presses COPY DETAILS."""

import getpass
import os
import platform
import re
import sys
import threading
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import cast

from PySide6.QtCore import Property, QObject, QtMsgType, QUrl, Signal, Slot, qInstallMessageHandler
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow

from . import privacy

APP_ROOT = Path(__file__).resolve().parent.parent
MEDIA = (
    r"jpe?g|png|bmp|webp|gif|heic|heif|avif|tiff?|mp4|mov|avi|mkv|m4v|wmv|3gp|webm"
    r"|redact|rsrec|srt|vtt|wav|mp3|m4a|aac"
)  # photos, videos, projects, recovery copies, captions, sound


def scrub(text):
    """Remove everything that could identify the user or their files: paths outside the app -> <path>, the app's own
    files -> <app>\\..., photo / video names -> <file>, the Windows user name -> <user>."""
    root = str(APP_ROOT)
    for form in (root, root.replace("\\", "/"), root.replace("\\", "\\\\")):
        text = text.replace(form, "<app>")
    # The user name first (it may contain spaces, which would otherwise split a path in two), each word too
    names = set()
    try:
        names.add(getpass.getuser())
    except Exception:
        pass
    for var in ("USERNAME", "USER"):
        if os.environ.get(var):
            names.add(os.environ[var])
    if os.environ.get("USERPROFILE"):
        names.add(Path(os.environ["USERPROFILE"]).name)
    computers = {platform.node(), os.environ.get("COMPUTERNAME", "")}  # the computer's name says whose it is
    computers |= {c.split(".")[0] for c in computers}
    for computer in sorted((c for c in computers if len(c) >= 3), key=len, reverse=True):
        text = re.sub(re.escape(computer), "<computer>", text, flags=re.IGNORECASE)
    text = re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "<email>", text)
    words = {w for n in names for w in re.split(r"[\s._-]+", n) if len(w) >= 3}
    for name in sorted((n for n in names | words if len(n) >= 2), key=len, reverse=True):
        text = re.sub(re.escape(name), "<user>", text, flags=re.IGNORECASE)
    # Paths outside the app, up to the end of their quote or line (taking a little too much is safe; too little is
    # not): file:/// links, C:\... or C:/..., \\server\share\..., and Git-Bash style /c/... or /Users/...
    part = r"(?:<user>|<file>|<computer>|<email>|[^\"'<>|\r\n])"  # a path may run through the placeholders above
    text = re.sub(r"file:/{2,}" + part + "+", "<path>", text)  # file:///C:/..., file://server/...
    text = re.sub(r"(?<![<\w])[A-Za-z]:[\\/]" + part + "*", "<path>", text)
    text = re.sub(r"\\\\[^\\\s\"']+\\" + part + "*", "<path>", text)
    text = re.sub(r"(?<![\w:/<>])//[^/\s\"']+/" + part + "*", "<path>", text)  # //server/share/...
    text = re.sub(r"(?<![\w<>])/(?:[a-z]/|Users/|home/|tmp/|Volumes/|private/|var/folders/)" + part + "*", "<path>",
                  text)  # fmt: skip
    text = re.sub(r"(?<![\w<>])~/" + part + "*", "<path>", text)  # macOS / Linux home
    text = re.sub(rf"[^\s\"'\\/<>|:*?]+\.(?:{MEDIA})\b", "<file>", text, flags=re.IGNORECASE)
    return text


def look_values() -> dict[str, object]:
    """The values the main window gives the Theme singleton (Main.qml), read without the main window's state: the
    typeface, text size, animations, contrast, the system colours and light / dark (the saved Appearance setting).
    A value that can't be read is left out: CrashWindow.qml keeps its own default for it."""
    from PySide6.QtGui import QFontDatabase

    from . import appearance, brand, motion

    def family() -> str:
        return brand.FONT_FAMILY if brand.FONT_FAMILY in QFontDatabase.families() else brand.FALLBACK_FONT

    def dark() -> bool:
        from . import paths

        return bool(appearance.is_dark(paths.load_prefs().get("appearance")))

    steps: dict[str, Callable[[], object]] = {
        "font": family,
        "textScale": lambda: float(motion.text_scale()),
        "animations": lambda: bool(motion.animations_on()),
        "highContrast": lambda: bool(motion.high_contrast_on()),
        "sys": lambda: {k: str(v) for k, v in motion.system_colors().items()},
        "dark": dark,
    }
    values: dict[str, object] = {}
    for key, step in steps.items():
        try:
            values[key] = step()
        except Exception:  # one value that can't be read must not stop the crash window
            pass
    return values


def details(kind, value, tb):
    import version

    lines = [
        f"RedactStudio {version.VERSION}",
        f"Windows {platform.release()} (build {platform.version()}), {platform.machine()}",
        f"Python {platform.python_version()}",
        "",
        f"Error: {kind.__name__ if isinstance(kind, type) else kind}: {value}",
        "",
    ]
    if tb is not None:
        lines += traceback.format_tb(tb)
    return scrub("\n".join(line.rstrip("\n") for line in lines))


class Crash(QObject):
    """Shows the "Something went wrong" window. One at a time; later errors update the details."""

    detailsChanged = Signal()
    reported = Signal(str)

    def __init__(self, app):
        super().__init__()
        self.app = app
        self._details = ""
        self.engine = None
        self.window = None
        self.reported.connect(self._show)
        self.previous_hook = sys.excepthook
        sys.excepthook = self._python_error
        threading.excepthook = self._thread_error
        qInstallMessageHandler(self._qt_message)

    def _python_error(self, kind, value, tb):
        if issubclass(kind, KeyboardInterrupt):
            return self.previous_hook(kind, value, tb)
        self.report(kind, value, tb)

    def _thread_error(self, args):
        if args.exc_type is SystemExit:
            return
        self.report(args.exc_type, args.exc_value, args.exc_traceback)

    def _qt_message(self, mode, context, message):
        if privacy.DEV and sys.stderr is not None:  # the packaged app (no console) has no stderr at all
            sys.stderr.write(message + "\n")
        if mode == QtMsgType.QtFatalMsg:
            self.report("Qt", message, None)

    def report(self, kind, value, tb):
        """Any thread: show the window on the interface thread (a queued signal)."""
        if privacy.DEV:
            traceback.print_exception(kind if isinstance(kind, type) else Exception, value, tb)
        self.reported.emit(details(kind, value, tb))

    @Slot(str)
    def _show(self, text):
        self._details = text
        self.detailsChanged.emit()
        if self.engine is None:
            self.engine = QQmlApplicationEngine()
            self.locks = privacy.protect_engine(self.engine)
            self.engine.rootContext().setContextProperty("crash", self)  # CrashWindow.qml sets Theme from crash.look()
            qml = Path(__file__).parent / "qml" / "CrashWindow.qml"
            if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
                qml = Path(sys._MEIPASS) / "studio" / "qml" / "CrashWindow.qml"  # pyright: ignore[reportAttributeAccessIssue] set by PyInstaller (checked with hasattr above)
            self.engine.load(QUrl.fromLocalFile(str(qml)))
            roots = self.engine.rootObjects()
            self.window = cast(QQuickWindow, roots[0]) if roots else None
        if self.window is not None:
            self.window.show()
            self.window.raise_()
            self.window.requestActivate()

    def getDetails(self):
        return self._details

    detailsText = Property(str, getDetails, notify=detailsChanged)

    @Slot(result="QVariantMap")
    def look(self) -> dict[str, object]:
        """The Theme values for CrashWindow.qml (it sets them as the main window does). Never raises."""
        try:
            return look_values()
        except Exception:
            return {}

    @Slot()
    def copy(self):
        QGuiApplication.clipboard().setText(self._details)

    @Slot()
    def close(self):
        if self.window is not None:
            self.window.hide()

    @Slot(str)
    def force(self, where):
        """Developer only: make an error to test this window."""
        if not privacy.DEV:
            return
        user_file = Path(os.environ.get("USERPROFILE", "C:/Users/someone")) / "Pictures" / "holiday_with_grandma.jpg"
        if where == "thread":

            def boom():
                raise ValueError(f"could not read {user_file}")

            threading.Thread(target=boom, daemon=True).start()
        else:
            raise RuntimeError(f"forced test error while opening {user_file} (file:///{user_file.as_posix()})")
