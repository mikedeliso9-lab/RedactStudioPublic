"""Start-up. The splash (logo + a progress bar) is shown first, before anything heavy is loaded; OpenCV, NumPy and the
engine are imported on a background thread, then the main window is built and shown, and the face model is loaded in
the background after that. Only PySide6 and the app's small modules are imported here."""

import sys
import time
from pathlib import Path
from typing import Any, Callable, cast

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QFontDatabase, QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow

from . import appearance, brand, crash, instance, motion, privacy
from .jobs import background, on_ui, start_poster

FROZEN = getattr(sys, "frozen", False)
RESOURCES = (
    Path(getattr(sys, "_MEIPASS", ""))
    if FROZEN and hasattr(sys, "_MEIPASS")
    else (Path(sys.executable).parent if FROZEN else Path(__file__).resolve().parent.parent)
)
QML = RESOURCES / "studio" / "qml" if FROZEN else Path(__file__).parent / "qml"


def load_fonts():
    """The app's typeface (studio/brand.py), bundled in fonts/ (private to this app). Returns the family name, or a
    fallback."""
    family = None
    for path in brand.font_paths(RESOURCES):
        font_id = QFontDatabase.addApplicationFont(str(path))
        if font_id >= 0 and family is None:
            family = QFontDatabase.applicationFontFamilies(font_id)[0]
    return family or brand.FALLBACK_FONT


def logo_url():
    path = brand.logo_path(RESOURCES)
    return QUrl.fromLocalFile(str(path)).toString() if path else ""


def load_app_module() -> Any:
    """The heavy import (OpenCV, NumPy, the engine, the window's code). Runs on a background thread; raises if it fails."""
    from . import app as app_module

    return app_module


def start_import(state: dict[str, Any], close_splash: Callable[[], None], build: Callable[[], None]) -> None:
    """Loads the app's modules on a background thread, then builds the window on the interface thread. If the load
    fails, the splash closes at once and the error goes on to the crash window (the thread error hook)."""

    def heavy() -> None:
        try:
            state["module"] = load_app_module()
        except BaseException:
            on_ui(close_splash)
            raise
        on_ui(build)

    background(heavy, name="load")


def is_second_start(files: list[str], open_kind: str | None) -> bool:
    """True when this start must stop without a window: another RedactStudio is open (its window took the files), or
    one holds the claim but is still starting (it may be the window of several files right-clicked at once). A start
    that gets the claim is the first window (False). The other window's channel is never touched here: a start that
    cannot hand over just stops (removing a live channel would break the first window's hand-overs, on macOS too)."""
    if instance.hand_off(files, open_kind=open_kind):
        return True
    if instance.claim():
        return False
    instance.hand_off_patiently(files, open_kind=open_kind)  # (its answer is not needed: this start stops either way)
    return True


def main() -> int:
    mark: dict[str, Any] = {}
    privacy.harden_environment()
    privacy.use_own_taskbar_button()
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    qt = instance.Application(sys.argv)
    qt.setApplicationName("RedactStudio")
    reporter = crash.Crash(qt)  # from here on, any error shows the calm "Something went wrong" window
    # Already open? Hand this start's files to it (or just bring it forward) and stop here
    files = [str(Path(a).resolve()) for a in sys.argv[1:] if Path(a).is_file()]
    open_kind = instance.open_request(sys.argv[1:])  # the jump list's "Open photo" / "Open video"
    if is_second_start(files, open_kind):
        return 0
    listener = instance.Listener()
    listener.listen()
    icon = RESOURCES / "assets" / "RedactStudio.ico"
    if icon.exists():
        qt.setWindowIcon(QIcon(str(icon)))
    start_poster()
    font = load_fonts()

    # The splash: tiny, so it is on screen at once
    splash = QQmlApplicationEngine()
    locks = privacy.protect_engine(splash)
    ctx = splash.rootContext()
    ctx.setContextProperty("splashLogo", logo_url())
    ctx.setContextProperty("splashFont", font)
    ctx.setContextProperty("splashMotion", motion.animations_on())
    ctx.setContextProperty("splashDark", appearance.system_dark())  # (settings.json is read later, with the engine)
    splash.load(QUrl.fromLocalFile(str(QML / "Splash.qml")))
    splash_window = cast(QQuickWindow, splash.rootObjects()[0]) if splash.rootObjects() else None

    def splash_shown():
        mark.setdefault("splash", time.time())

    if splash_window is not None:
        splash_window.frameSwapped.connect(splash_shown)

    def close_splash() -> None:
        if splash_window is not None:
            splash_window.close()

    state: dict[str, Any] = {"pending": []}

    def received(files):
        if "app" in state:
            state["app"].receive(files)
        else:
            state["pending"] += files  # still starting: opened once the window is there

    # This start's own files and every hand-over go through one Burst, so a right-click on several files queues them
    # all together (even when RedactStudio was not open yet)
    burst = instance.Burst()
    burst.ready.connect(received)
    listener.filesReceived.connect(burst.add)
    qt.filesOpened.connect(burst.add)  # macOS: files opened from Finder or dropped on the Dock icon

    def open_dialog(kind):
        if "app" in state:
            state["app"].studio.openDialogRequested.emit(kind)
        else:
            state["open"] = kind  # shown once the window is there

    listener.openRequested.connect(open_dialog)
    if open_kind:
        state["open"] = open_kind
    if files:
        burst.add(files)

    def build() -> None:
        try:
            state["app"] = state["module"].App(qt=qt, font=font)
            window = state["app"].window
            # Once only: the splash closes at the first picture of the window, and the slot is then gone
            window.frameSwapped.connect(close_splash, Qt.ConnectionType.SingleShotConnection)
            state["app"].start(mark, open_arguments=False)
        except Exception:
            close_splash()  # never a splash left on screen; the error goes to the calm window (crash.py)
            raise
        if state.get("open"):
            kind = state.pop("open")
            open_timer.timeout.connect(lambda: state["app"].studio.openDialogRequested.emit(kind))
            open_timer.start(400)
        if state["pending"]:
            state["app"].receive(state["pending"])

    open_timer = QTimer(qt)  # (a child of the app: it can never fire after the app is gone)
    open_timer.setSingleShot(True)
    start_import(state, close_splash, build)  # while the splash animates
    code = qt.exec()
    open_timer.stop()
    burst.timer.stop()
    listener.close()
    if "app" in state:
        state["app"].shutdown()
    state.clear()
    del splash, locks, reporter
    return code
