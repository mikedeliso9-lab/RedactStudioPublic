"""Threads in the app's workspace pieces: the video decoder lets a closed file go once and never opens it again from a
request asked before the close; the proxy manager stops a building proxy and waits for it before its files go (and a
failed proxy can be built again); the render cache counts every array an entry holds; and the analyzer runs a restart
asked during a cancel once the cancelled job has ended. Synthetic media only.

Run:  .venv\\Scripts\\python tests/test_studio_threads.py [words in test names]
"""

import os
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from hard_exit import hard_exit  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("REDACTSTUDIO_DEV", None)
os.environ["REDACTSTUDIO_ANIMATIONS"] = "0"
os.environ.setdefault("REDACTSTUDIO_SOUND", "null")
DATA = tempfile.mkdtemp(prefix="rs_test_threads_")
os.environ["REDACTSTUDIO_DATA"] = DATA  # never the user's real folders

import make_test_media  # noqa: E402
import numpy as np  # noqa: E402
from PySide6.QtCore import QCoreApplication  # noqa: E402

import core  # noqa: E402
from engine import proxy as engine_proxy  # noqa: E402
from studio import analyzer as studio_analyzer  # noqa: E402
from studio import paths, render_cache  # noqa: E402
from studio import playback as studio_playback  # noqa: E402
from studio import proxies as studio_proxies  # noqa: E402
from studio import video as studio_video  # noqa: E402
from studio.jobs import start_poster  # noqa: E402

tests: list[Any] = []


def test(fn):
    tests.append(fn)
    return fn


MEDIA = Path(tempfile.mkdtemp(prefix="rs_threads_media_"))


def clip(seconds: int = 1) -> Path:
    """A small synthetic video (made once per length)."""
    path = MEDIA / f"clip{seconds}.mp4"
    if not path.exists() and not path.with_suffix(".avi").exists():
        make_test_media.make_video(path, w=320, h=240, seconds=seconds)
    return path if path.exists() else path.with_suffix(".avi")


def wait_for(pred, seconds: float = 10.0, app: Any = None) -> bool:
    """Poll until pred() is true (the Qt event loop runs in between when app is given)."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if app is not None:
            app.processEvents()
        if pred():
            return True
        time.sleep(0.01)
    return bool(pred())


# ---------- the decoder ----------

SPIES: list[Any] = []
REAL_OPEN = studio_video.open_video


class Spy:
    """Wraps a video reader: counts how often it is released (the real reader does the work)."""

    def __init__(self, real: Any) -> None:
        self.real = real
        self.releases = 0

    def release(self) -> None:
        self.releases += 1
        self.real.release()

    def __getattr__(self, name: str) -> Any:
        return getattr(self.real, name)


def spy_open(path: Any, *args: Any) -> Spy:
    spy = Spy(REAL_OPEN(path, *args))
    SPIES.append(spy)
    return spy


def request(path: Path, index: int) -> dict[str, Any]:
    return {"path": str(path), "index": index, "detect": False, "scales": None}


@test
def a_closed_file_is_let_go_once_and_is_not_opened_again():
    SPIES.clear()
    p = clip()
    got: list[Any] = []
    d = studio_video.Decoder(lambda req, index, frame, faces, error: got.append((index, error)))
    with mock.patch.object(studio_video, "open_video", spy_open):
        d.ask(request(p, 3))
        assert wait_for(lambda: len(got) >= 1), "no frame"
        assert got[0][1] is None and len(SPIES) == 1 and SPIES[0].releases == 0
        d.close(str(p))
        assert wait_for(lambda: SPIES[0].releases == 1), "the file was not let go of"
        time.sleep(0.3)
        assert SPIES[0].releases == 1 and len(SPIES) == 1, "a closed file was opened again"
        assert d.cap is None and d.path is None
        d.stop()  # (stopping after a close must not release it a second time)
        time.sleep(0.2)
        assert SPIES[0].releases == 1, SPIES[0].releases
        d.ask(request(p, 2))  # nothing is done once stopped
        time.sleep(0.3)
        assert len(got) == 1 and len(SPIES) == 1


@test
def a_close_is_not_undone_by_a_later_request_and_a_pending_one_is_dropped():
    SPIES.clear()
    p, q = clip(), clip(2)  # q: another file, asked for after p is closed
    entered, gate = threading.Event(), threading.Event()
    got: list[Any] = []

    def deliver(req, index, frame, faces, error):
        got.append(index)
        if len(got) == 1:
            entered.set()
            gate.wait(10)  # the decoder thread is held here while the next request and the close come in

    d = studio_video.Decoder(deliver)
    with mock.patch.object(studio_video, "open_video", spy_open):
        d.ask(request(p, 3))
        assert entered.wait(10), "no first frame"
        d.ask(request(p, 5))  # pending, for the file about to be closed
        d.close(str(p))  # drops the pending request; the close must not be undone by the request below
        d.ask(request(q, 0))  # asked after the close: it is the one decoded
        gate.set()
        assert wait_for(lambda: len(got) == 2 and len(SPIES) == 2 and SPIES[0].releases == 1), (got, len(SPIES))
        time.sleep(0.3)
        assert got == [3, 0], got  # request 5 (for p) was never answered
        assert len(SPIES) == 2 and SPIES[0].releases == 1, "p was not let go of exactly once"
        assert SPIES[1].releases == 0, "the file asked for after the close was let go of too early"
        d.stop()


@test
def stop_lets_go_of_the_open_file_once_on_the_decoder_thread():
    SPIES.clear()
    p = clip()
    got: list[Any] = []
    d = studio_video.Decoder(lambda req, index, frame, faces, error: got.append(index))
    with mock.patch.object(studio_video, "open_video", spy_open):
        d.ask(request(p, 4))
        assert wait_for(lambda: len(got) >= 1), "no frame"
        d.stop()
        assert wait_for(lambda: SPIES[0].releases == 1), "stop did not let the file go"
        time.sleep(0.3)
        assert SPIES[0].releases == 1 and d.cap is None
        d.ask(request(p, 6))
        time.sleep(0.3)
        assert len(got) == 1 and len(SPIES) == 1, "a stopped decoder decoded again"


# ---------- the proxies ----------


class Doc:
    """What the proxy manager reads from a document."""

    def __init__(self, doc_id: int, path: Path, total: int) -> None:
        self.id = doc_id
        self.path = str(path)
        self.video = True
        self.width, self.height = 320, 240
        self.total = total


def proxy_manager(root: Path) -> studio_proxies.Proxies:
    paths.PROXY_DIR = root  # (never the user's real cache folder)
    return studio_proxies.Proxies(lambda d: None)


@test
def removing_a_building_proxy_leaves_no_proxy_files():
    start_poster()
    root = MEDIA / "proxies_remove"
    proxies = proxy_manager(root)
    p = clip(3)  # 90 frames: several chunks, so the build is still going when it is removed
    d = Doc(101, p, 90)
    real_build = engine_proxy.build

    def slow_build(path, folder, key, progress=None, stop=None, proxy=None):
        def slow(f: float) -> None:
            time.sleep(0.2)
            if progress is not None:
                progress(f)

        return real_build(path, folder, key, slow, stop, proxy=proxy)

    with mock.patch.object(engine_proxy, "build", slow_build):
        proxies.start(d)
        assert wait_for(lambda: proxies.progress(d) > 0.0), "the build never started"
        made = proxies.get(d)
        assert made is not None
        folder = made.folder
        thread = proxies.jobs[d.id][2]
        proxies.remove(d)
        assert not thread.is_alive(), "remove() returned before the build stopped"
        assert not folder.exists(), "proxy files are left after remove()"
        time.sleep(0.5)  # a build that went on would write here
        assert not folder.exists() and not any(root.iterdir()), list(root.iterdir())
        assert proxies.get(d) is None


@test
def a_failed_proxy_can_be_built_again():
    start_poster()
    root = MEDIA / "proxies_retry"
    proxies = proxy_manager(root)
    p = clip(2)
    d = Doc(202, MEDIA / "missing.mp4", 60)  # no such file: the build fails at once
    proxies.start(d)
    assert wait_for(lambda: d.id not in proxies.jobs), "a failed proxy stayed in the jobs"
    assert proxies.get(d) is None and proxies.progress(d) == -1.0
    d.path = str(p)  # the same document, now with a file that can be read
    d.total = 60
    proxies.start(d)  # must start again (a new folder)
    done = proxies.get(d)
    assert wait_for(lambda: done is not None and done.last is not None), "no proxy built"
    assert done is not None and done.made > 0 and done.refused is False
    proxies.remove(d)


# ---------- the render cache ----------


@test
def the_cache_counts_every_array_an_entry_holds():
    cache = render_cache.RenderCache(limit_mb=2)  # 1 MB = 1 048 576 bytes
    cache.note_state("doc", "s1")
    picture = np.zeros(400_000, np.uint8)
    redacted = np.zeros(400_000, np.uint8)
    cache.put(("doc", 0, 720, "s1"), picture, (redacted, 3))
    assert cache.bytes == 800_000, cache.bytes  # the redacted picture is counted too
    cache.put(("doc", 1, 720, "s1"), picture, (picture, 0))  # (the same array twice counts once)
    assert cache.bytes == 1_200_000, cache.bytes
    cache.drop("doc")
    assert cache.bytes == 0
    cache.set_limit(1)
    cache.note_state("doc", "s1")
    first, second = ("doc", 0, 720, "s1"), ("doc", 1, 720, "s1")
    cache.put(first, picture, (redacted, 1))
    cache.put(second, np.zeros(400_000, np.uint8), (np.zeros(400_000, np.uint8), 1))  # 800 KB more: over the limit
    assert cache.get(first) is None, "the first picture was kept over the limit"
    assert cache.get(second) is not None
    assert cache.bytes == 800_000, cache.bytes
    cache.put(("doc", 2, 720, "s1"), np.zeros(1_100_000, np.uint8))  # bigger than the whole limit
    assert cache.get(("doc", 2, 720, "s1")) is None


# ---------- the analyzer ----------


@test
def playback_ends_when_the_video_cannot_be_opened():
    ended: list[tuple[int, int]] = []

    def broken(*args: Any) -> Any:
        raise OSError("can't open")

    analysis = mock.Mock(fps=25.0, stop=50, size=(320, 240))
    with mock.patch.object(studio_playback, "Capture", broken):
        studio_playback.Player("missing.mp4", analysis, 3, 1.0, 320, lambda: {}, lambda *a: None,
                               lambda p, last, shown, sec: ended.append((last, shown)))  # fmt: skip
        assert wait_for(lambda: bool(ended), seconds=5), "ended() was never called: the interface waits forever"
    assert ended == [(3, 0)]


@test
def a_job_that_ends_after_the_app_closed_reports_nothing():
    """At exit Qt deletes the poster: a background job ending then must not raise into the crash window."""
    import shiboken6

    from studio import jobs

    QCoreApplication.instance() or QCoreApplication([])
    saved = jobs._poster
    jobs.start_poster()
    shiboken6.delete(jobs._poster)  # (as Qt does when the app goes)
    try:
        with mock.patch.object(QCoreApplication, "instance", staticmethod(lambda: None)):
            jobs.on_ui(lambda: None)  # must not raise
        raised = False
        try:
            jobs.on_ui(lambda: None)  # the app is still running: a deleted poster is a real error
        except RuntimeError:
            raised = True
        assert raised, "a deleted poster while the app runs was hidden"
    finally:
        jobs._poster = saved


@test
def a_restart_asked_during_a_cancel_runs_once_after_it():
    app = QCoreApplication.instance() or QCoreApplication([])
    start_poster()
    calls: list[str] = []

    def fake_analyze(path: str, s: Any, progress: Any, stop: Any, seen: Any = None) -> Any:
        calls.append(path)
        if path == "x.mp4":  # runs until cancelled
            while not stop.is_set():
                time.sleep(0.01)
            return None
        return f"analysis of {path}"

    with mock.patch.object(core, "analyze_video", fake_analyze):
        a = studio_analyzer.Analyzer(None)
        job1 = a.start("doc1", "x.mp4", None, 320)
        assert wait_for(lambda: "x.mp4" in calls, app=app), "the first analysis never started"
        a.cancel("doc1")
        assert job1.stop.cancelled() and job1.status == "running"  # cancelled, its thread has not ended yet
        a.start("doc1", "z.mp4", None, 320)  # asked during the cancel
        again = a.start("doc1", "y.mp4", None, 320)  # the newest request wins
        assert again is job1, "the restart was not queued"
        assert wait_for(lambda: a.jobs.get("doc1") not in (None, job1) and a.jobs["doc1"].status == "done", app=app), (
            "the restart never ran"
        )
        assert calls == ["x.mp4", "y.mp4"], calls  # once, and only the newest request
        assert a.jobs["doc1"].analysis == "analysis of y.mp4"
        assert wait_for(lambda: not a.busy(), app=app)


@test
def a_failed_app_import_closes_the_splash_and_reaches_the_crash_hook():
    from studio import boot

    app = QCoreApplication.instance() or QCoreApplication([])
    start_poster()
    closed: list[bool] = []
    built: list[bool] = []
    errors: list[BaseException] = []
    state: dict[str, Any] = {}

    def hook(args: Any) -> None:  # what crash.py gets for an error on a background thread
        errors.append(args.exc_value)

    with mock.patch.dict(sys.modules, {"studio.app": None}), mock.patch.object(threading, "excepthook", hook):
        boot.start_import(state, lambda: closed.append(True), lambda: built.append(True))
        assert wait_for(lambda: bool(closed) and bool(errors), app=app), "the splash never closed"
    assert built == [] and "module" not in state, "the window was built after a failed import"
    assert isinstance(errors[0], ImportError), errors


@test
def a_second_start_never_removes_the_first_windows_channel():
    from studio import boot, instance

    start_poster()
    with (
        mock.patch.object(instance, "hand_off", return_value=False) as hand_off,
        mock.patch.object(instance, "claim", return_value=False),
        mock.patch.object(instance, "hand_off_patiently", return_value=False) as patient,
        mock.patch.object(instance.QLocalServer, "removeServer") as remove,
    ):
        assert boot.is_second_start(["a.jpg"], None) is True, "a second start must stop, not open a window"
        assert hand_off.call_count == 1 and patient.call_count == 1
        remove.assert_not_called()  # the first window's server is left alone when the hand-over times out
    with (
        mock.patch.object(instance, "hand_off", return_value=False),
        mock.patch.object(instance, "claim", return_value=True),
        mock.patch.object(instance.QLocalServer, "removeServer") as remove,
    ):
        assert boot.is_second_start([], None) is False, "the first start must become the window"
        remove.assert_not_called()


# ---------- the workspace: the interface thread keeps what the background writes ----------


def new_workspace() -> Any:
    """A bare workspace on a mock studio (no window): the jobs and the interface thread's pieces, as in the app."""
    from PySide6.QtCore import QCoreApplication

    from studio import workspace as ws_mod

    QCoreApplication.instance() or QCoreApplication([])
    start_poster()
    studio = mock.MagicMock()
    studio.prefs = {}
    studio.screen = "home"
    return ws_mod.Workspace(studio, mock.MagicMock())


def pump_for(seconds: float) -> None:
    from PySide6.QtCore import QCoreApplication

    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def video_doc(name: str = "gallery.mp4") -> Any:
    from studio.workspace import Doc, default_settings

    d = Doc(MEDIA / name, default_settings({}))
    d.loaded = True
    d.total = 10
    d.fps = 25.0
    d.width = 320
    d.height = 240
    return d


@test
def a_slow_render_never_overwrites_the_gallery_picture_of_a_newer_frame():
    from types import SimpleNamespace

    from PySide6.QtCore import QCoreApplication

    from engine import render as eng_render

    ws = new_workspace()
    d = video_doc()
    ws.docs_list = [d]
    ws.doc = d
    frame = np.zeros((240, 320, 3), np.uint8)
    faces = np.empty((0, 5))
    started, release = threading.Event(), threading.Event()

    def fake_render(frame_in: Any, scene: Any, index: Any, k: Any, src: Any, *rest: Any, **more: Any) -> Any:
        if index == 4:  # the frame asked first is slow
            started.set()
            release.wait(10)
        return SimpleNamespace(picture=np.zeros((240, 320, 3), np.uint8), redacted=f"redacted {index}", covers=[])

    with mock.patch.object(eng_render, "render", fake_render):
        d.raw = (4, frame, faces)
        ws.render()  # the job for frame 4 starts and waits
        assert started.wait(10), "the first render never started"
        ws.token += 1  # the playhead moved on (what _request_frame does): frame 5 is on screen now
        d.raw = (5, frame, faces)
        release.set()  # the old frame's job ends now
        pump_for(1.0)
        assert d.redacted_frame is None, f"a stale frame overwrote the gallery picture: {d.redacted_frame}"
        ws.render()  # the current frame's picture is kept
        end = time.monotonic() + 10
        while d.redacted_frame is None and time.monotonic() < end:
            QCoreApplication.processEvents()
            time.sleep(0.01)
        assert d.redacted_frame == (5, "redacted 5"), f"the current frame was not kept: {d.redacted_frame}"


class NoReadCap:
    """A video that opens but gives no first picture; counts how often it is let go of."""

    def __init__(self) -> None:
        self.releases = 0

    def isOpened(self) -> bool:
        return True

    def read(self) -> tuple[bool, Any]:
        return False, None

    def release(self) -> None:
        self.releases += 1


@test
def a_background_file_that_cannot_be_read_is_let_go_of_and_removed():
    from engine import hdr as engine_hdr

    ws = new_workspace()
    broken = video_doc("unreadable.mp4")
    other = video_doc("other.mp4")
    ws.docs_list = [broken, other]
    ws.doc = other  # the file on screen is not this one: it loads in the background
    cap = NoReadCap()

    def fake_open(path: Any, *args: Any) -> NoReadCap:
        return cap

    with mock.patch.object(engine_hdr, "open_video", fake_open):
        ws._load(broken)
        end = time.monotonic() + 10
        while broken in ws.docs_list and time.monotonic() < end:
            pump_for(0.02)
    assert cap.releases == 1, f"the capture was not let go of ({cap.releases} releases)"
    assert broken not in ws.docs_list, "the unreadable background file stayed in the list"
    assert ws.docs_list == [other] and ws.doc is other, "the file on screen changed"


@test
def an_analysis_that_ends_after_its_file_was_closed_revives_nothing_and_a_background_file_is_autosaved():
    from types import SimpleNamespace

    ws = new_workspace()
    closed = video_doc("closed.mp4")
    open_doc = video_doc("open.mp4")
    ws.docs_list = [open_doc]
    ws.doc = open_doc
    projects = mock.MagicMock()
    ws.projects = projects
    analysis = mock.MagicMock()
    job = SimpleNamespace(status="done")
    ws._analyzed(closed, job, analysis)  # closed while its analysis ran: no longer in the list
    assert closed.analysis is None, "a closed file was revived by its analysis"
    projects.autosave_now.assert_not_called()
    projects.edited.assert_not_called()
    # still in the list, but not on screen: its analysis is kept and it is autosaved at once
    background = video_doc("background.mp4")
    ws.docs_list = [open_doc, background]
    ws._analyzed(background, job, analysis)
    assert background.analysis is analysis, "the background file's analysis was lost"
    assert background.autosave_due is True and projects.autosave_now.call_count == 1, "not autosaved"


if __name__ == "__main__":
    failed = 0
    only = sys.argv[1:]
    chosen = [fn for fn in tests if not only or any(o in fn.__name__ for o in only)]
    for fn in chosen:
        try:
            fn()
            print("PASS", fn.__name__, flush=True)
        except Exception:
            failed += 1
            print("FAIL", fn.__name__, flush=True)
            traceback.print_exc()
    print()
    print(f"{len(chosen) - failed} of {len(chosen)} passed")
    sys.stdout.flush()
    hard_exit(1 if failed else 0)
