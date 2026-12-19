"""Background work. Heavy work (analysis, export, decoding) runs on its own threads; results come back to the
interface thread through on_ui(), so the window never freezes."""

import threading
import time

from PySide6.QtCore import QObject, Qt, Signal


class _Poster(QObject):
    call = Signal(object)

    def __init__(self):
        super().__init__()
        self.call.connect(self._run, Qt.ConnectionType.QueuedConnection)

    def _run(self, fn):
        fn()


_poster = None


def start_poster():
    """Call once on the interface thread, before any background work."""
    global _poster
    _poster = _Poster()


def on_ui(fn):
    """Run fn on the interface thread (soon)."""
    if _poster is None:
        raise RuntimeError("start_poster() was not called")
    try:
        _poster.call.emit(fn)
    except RuntimeError:
        # The app has closed and Qt deleted the poster: a background job that ends now has no window to report to
        # (it must not reach the crash window at exit)
        from PySide6.QtCore import QCoreApplication

        if QCoreApplication.instance() is not None and not QCoreApplication.closingDown():
            raise


def background(fn, *args, name=None):
    thread = threading.Thread(target=fn, args=args, daemon=True, name=name)
    thread.start()
    return thread


class Throttle:
    """Lets a progress value through at most `per_second` times a second (always the last one, 1.0)."""

    def __init__(self, send, per_second=30):
        self.send = send
        self.gap = 1.0 / per_second
        self.last = 0.0

    def __call__(self, value):
        now = time.perf_counter()
        if value >= 1.0 or now - self.last >= self.gap:
            self.last = now
            self.send(value)


def seconds_left(started: float | None, progress: float, now: float, from_progress: float, after: float = 0.0) -> float:
    """Time left for a job that is `progress` (0-1) done, at the pace so far (the analysis and the captions both use
    it). -1.0 = no usable estimate yet: not started, less than `from_progress` done, or less than `after` seconds
    spent. `now` is time.monotonic() at the moment asked."""
    if started is None or progress < from_progress:
        return -1.0
    spent = now - started
    if spent < after or progress <= 0.0:
        return -1.0
    return max(0.0, spent / progress * (1.0 - progress))


class PauseStop:
    """The `stop` object core.py checks on every frame. is_set() WAITS while paused and is True once cancelled,
    so pausing works in the middle of an analysis or an export without any change to core.py."""

    def __init__(self):
        self._cancel = threading.Event()
        self._go = threading.Event()
        self._go.set()

    def is_set(self):
        while not self._go.is_set() and not self._cancel.is_set():
            self._go.wait(0.1)
        return self._cancel.is_set()

    def cancelled(self):
        return self._cancel.is_set()

    def pause(self):
        self._go.clear()

    def resume(self):
        self._go.set()

    def cancel(self):
        self._cancel.set()
        self._go.set()

    @property
    def paused(self):
        return not self._go.is_set()
