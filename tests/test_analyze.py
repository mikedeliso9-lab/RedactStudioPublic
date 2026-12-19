"""Tests for analyze first: a video opens on the ANALYZE screen (never in the workspace without an analysis), the
analysis can start automatically, CANCEL changes nothing, it goes on in the background, several videos are
analyzed in order, and the engine's progress report changes nothing in the result. Synthetic media only.

Run:  .venv\\Scripts\\python tests/test_analyze.py [words in test names]
"""

import os
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from hard_exit import hard_exit  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("REDACTSTUDIO_DEV", None)
os.environ["REDACTSTUDIO_ANIMATIONS"] = "0"
DATA = tempfile.mkdtemp(prefix="rs_test_analyze_")
os.environ["REDACTSTUDIO_DATA"] = DATA  # never the user's real folders

import cv2  # noqa: E402
import make_test_media  # noqa: E402

import core  # noqa: E402

tests = []


def test(fn):
    tests.append(fn)
    return fn


MEDIA = Path(tempfile.mkdtemp(prefix="rs_analyze_media_"))
APP = {}
SCREENS = []  # every screen change: (screen, the file on screen is a video without an analysis)


def video(name="walk.mp4", seconds=2):
    path = MEDIA / name
    if not path.exists():
        make_test_media.make_video(path, seconds=seconds)
        if not path.exists():  # no ffmpeg: an .avi was made
            path = path.with_suffix(".avi")
    return path


def photo():
    path = MEDIA / "faces.jpg"
    if not path.exists():
        cv2.imwrite(str(path), make_test_media.photo())
    return path


def app() -> Any:  # (Any: the app's Qt properties and documents are read by name; pyright cannot see them)
    if "app" not in APP:
        from PySide6.QtCore import QMetaObject, QObject

        from studio.app import App

        a = App(["test"])
        a.studio.setPref("tutorial_seen", True)
        a.studio.setPref("advanced", True)
        a.studio.markWhatsNewSeen()
        # findChild may return None; the call is passed on unchanged
        QMetaObject.invokeMethod(a.window.findChild(QObject, "whatsNew"), "close")  # pyright: ignore[reportArgumentType]
        a.studio.screenChanged.connect(lambda: SCREENS.append((a.studio.screen, a.workspace.needsAnalysis)))
        APP["app"] = a
    return APP["app"]


def pump(sec):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def wait(cond, sec=60):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + sec
    while time.time() < end and not cond():
        QCoreApplication.processEvents()
        time.sleep(0.02)
    return cond()


def fresh() -> Any:
    """Close every file, stop every analysis, forget "start automatically": each test starts the same way."""
    a = app()
    while a.workspace.docs_list:
        a.workspace.closeCurrent()
        pump(0.05)
    for job in list(a.analyzer.jobs.values()):
        job.stop.cancel()
    wait(lambda: a.analyzer.running is None, 30)
    a.analyzer.jobs.clear()
    a.studio.setPref("analyze_auto", False)
    a.studio.setPref("analyze_captions", False)
    a.studio.go("home")
    pump(0.1)
    return a


def no_dead_end():
    bad = [s for s in SCREENS if s[0] == "workspace" and s[1]]
    assert not bad, f"the workspace showed a video that was never analyzed: {bad}"


# ---------- the engine ----------


@test
def the_progress_report_changes_nothing_in_the_analysis():
    path = video()
    s = core.Settings()
    plain = core.analyze_video(path, s, lambda f: None, threading.Event())
    calls = []
    reported = core.analyze_video(
        path, s, lambda f: None, threading.Event(), seen=lambda i, pic, boxes, n: calls.append((i, pic.shape, boxes, n))
    )
    assert plain is not None and reported is not None  # (the analysis was not stopped: both are there)
    assert calls, "seen() was never called"
    assert all(len(b) == 5 for c in calls for b in c[2])
    assert max(c[3] for c in calls) >= 1, calls[-1]
    for i in range(plain.start, plain.stop):
        a = [(p.id, p.x, p.y, p.w, p.h) for p in plain.boxes_at(i)]
        b = [(p.id, p.x, p.y, p.w, p.h) for p in reported.boxes_at(i)]
        assert a == b, i


@test
def the_filmstrip_gets_the_boxes_of_faces_that_are_only_followed():
    """A frame where the detector misses a face that is still being followed (missed > 0): its box still reaches the
    filmstrip, which redacts every box it gets (the analysis redacts that face there too)."""
    from engine import tracking

    path = video()
    real = tracking.Tracker.update
    given: list[list[tuple]] = []
    calls = {"n": 0}

    def update(self, faces, *args, **kwargs):
        calls["n"] += 1
        if calls["n"] % 3 == 0:  # the detector "misses" every face on every third search
            faces = []
        tracks = real(self, faces, *args, **kwargs)
        given.append([(t.x, t.y, t.w, t.h, t.missed) for t in tracks])
        return tracks

    seen: list[list[tuple]] = []
    tracking.Tracker.update = update  # pyright: ignore[reportAttributeAccessIssue]
    try:
        core.analyze_video(path, core.Settings(), lambda f: None, threading.Event(),
                           seen=lambda i, pic, boxes, n: seen.append([b[:4] for b in boxes]))  # fmt: skip
    finally:
        tracking.Tracker.update = real
    assert len(seen) == len(given), (len(seen), len(given))
    assert any(m > 0 for g in given for *_, m in g), "the test never had a followed-only face"
    for g, s in zip(given, seen):
        assert [b[:4] for b in g] == s, "a face being followed was left out of the filmstrip"


@test
def the_filmstrip_hides_every_box_it_shows():
    import numpy as np

    from studio.analyzer import strip_frame

    img = make_test_media.photo()  # 1920 x 1200, three drawn faces
    s = core.Settings()
    faces = core.detect_faces(img, core.make_detector(s), s)
    boxes = [(float(f[0]), float(f[1]), float(f[2]), float(f[3]), 0.05) for f in faces]  # even unsure ones
    small, ovals = strip_frame(img, boxes, img.shape[1], s)
    assert small.shape[0] == 96 and len(ovals) == len(boxes) >= 1
    k = 96 / img.shape[0]
    for x, y, w, h, _ in boxes:  # the middle of every face box changed: it is hidden
        cx, cy = int((x + w / 2) * k), int((y + h / 2) * k)
        original = cv2.resize(img, (small.shape[1], 96), interpolation=cv2.INTER_AREA)
        patch = slice(max(cy - 3, 0), cy + 3), slice(max(cx - 3, 0), cx + 3)
        assert np.abs(small[patch].astype(int) - original[patch].astype(int)).mean() > 2, (x, y)


# ---------- opening ----------


@test
def every_way_of_opening_a_video_lands_on_the_analyze_screen():
    from PySide6.QtCore import QUrl

    paths = {
        "Home card / drop / File > Open (Home)": lambda a, p: a.studio.openUrls(
            [QUrl.fromLocalFile(str(p)).toString()]
        ),
        "File > Open in the workspace": lambda a, p: a.studio.openInWorkspace([QUrl.fromLocalFile(str(p)).toString()]),
        "Redact with RedactStudio / a second start (hand-over)": lambda a, p: a.receive([str(p)]),
        "MEDIA +": lambda a, p: a.workspace.openFiles([str(p)]),
        "Try a sample (video)": lambda a, p: a.studio.openSample("videos"),
    }
    from studio import workspace

    for name, how in paths.items():
        if name == "Try a sample (video)" and not (workspace.SAMPLES / "sample_video.mp4").is_file():
            print("   SKIP: the sample video (assets/samples) is not in this copy")
            continue
        a = fresh()
        how(a, video())
        assert wait(lambda a=a: a.workspace.loaded and a.workspace.isVideo, 30), name
        pump(0.2)
        assert a.studio.screen == "analyze", (name, a.studio.screen)
        assert a.workspace.needsAnalysis and a.workspace.analysisJob["status"] == "none", name
        # Enter is ready: ANALYZE VIDEO has the keyboard focus
        from PySide6.QtCore import QObject

        button = a.window.findChild(QObject, "analyzeButton")
        assert wait(lambda b=button: b is not None and b.property("activeFocus"), 3), name
    no_dead_end()


@test
def a_photo_still_opens_straight_in_the_workspace():
    a = fresh()
    a.studio.openUrls([photo().as_uri()])
    assert wait(lambda: a.workspace.loaded and not a.workspace.isVideo, 30)
    pump(0.2)
    assert a.studio.screen == "workspace"


@test
def the_workspace_button_never_shows_a_video_that_was_not_analyzed():
    a = fresh()
    a.workspace.openFiles([str(video())])
    assert wait(lambda: a.workspace.loaded, 30)
    for screen in ("home", "workspace", "queue", "workspace"):
        a.studio.go(screen)
        pump(0.05)
    assert a.studio.screen == "analyze"
    no_dead_end()


# ---------- analyzing ----------


@test
def analyze_video_then_the_workspace_with_every_person():
    a = fresh()
    a.workspace.openFiles([str(video())])
    assert wait(lambda: a.workspace.loaded and len(a.workspace.history) == 1, 30)
    history = len(a.workspace.history)
    a.workspace.startAnalysis()
    assert wait(lambda: a.workspace.analysisJob["status"] == "running", 10)
    assert wait(lambda: a.studio.screen == "workspace", 120), a.workspace.analysisJob
    assert a.workspace.analyzed and not a.workspace.needsAnalysis
    assert wait(lambda: len(a.workspace.faces) >= 1 and len(a.workspace.lanes) >= 1, 10)  # (filled in just after)
    assert len(a.workspace.history) == history  # the first analysis is not a step to undo
    no_dead_end()


@test
def start_automatically_works_and_is_remembered():
    from studio import paths

    a = fresh()
    a.studio.setPref("analyze_auto", True)
    assert paths.load_prefs().get("analyze_auto") is True  # saved in settings.json
    a.workspace.openFiles([str(video())])
    assert wait(lambda: a.workspace.analysisJob["status"] in ("running", "done"), 30)
    assert a.workspace.analysisJob.get("auto") is True or a.studio.screen == "workspace"
    assert a.studio.screen in ("analyze", "workspace")
    assert wait(lambda: a.studio.screen == "workspace", 120)
    no_dead_end()


@test
def cancel_changes_nothing():
    a = fresh()
    a.workspace.openFiles([str(video("long.mp4", seconds=8))])
    assert wait(lambda: a.workspace.loaded and len(a.workspace.history) == 1, 30)
    d = a.workspace.doc
    before = (list(a.workspace.history), dict(d.s), d.analysis, dict(d.edits))
    a.workspace.startAnalysis()
    assert wait(lambda: a.workspace.analysisJob.get("progress", 0) > 0.05, 60)
    a.workspace.cancelAnalysis()
    assert wait(lambda: a.workspace.analysisJob["status"] == "none", 30), a.workspace.analysisJob
    assert a.studio.screen == "analyze"
    after = (list(a.workspace.history), dict(d.s), d.analysis, dict(d.edits))
    for name, x, y in zip(("history", "settings", "analysis", "choices"), before, after):
        assert x == y, (name, x, y)
    assert a.analyzer.running is None


@test
def the_analysis_goes_on_while_the_user_is_on_home():
    a = fresh()
    a.workspace.openFiles([str(video())])
    assert wait(lambda: a.workspace.loaded, 30)
    d = a.workspace.doc
    a.workspace.startAnalysis()
    assert wait(lambda: a.workspace.analysisJob["status"] == "running", 10)
    a.studio.go("home")
    pump(0.1)
    docs = a.workspace.docs
    assert docs and docs[0]["analyzing"] is True  # MEDIA's ring
    assert wait(lambda: d.analysis is not None, 120)
    pump(0.2)
    assert a.studio.screen == "home"  # it did not pull the user back
    assert a.workspace.docs[0]["analyzing"] is False and a.workspace.docs[0]["needsAnalysis"] is False


@test
def two_videos_are_analyzed_one_after_the_other():
    a = fresh()
    first, second = video("one.mp4"), video("two.mp4")
    a.workspace.openFiles([str(first)])
    assert wait(lambda: a.workspace.loaded, 30)
    a.workspace.startAnalysis()
    a.workspace.openFiles([str(second)])
    assert wait(lambda: a.workspace.loaded and a.workspace.docName == second.name, 30)
    a.workspace.startAnalysis()
    seen_two = []
    a.analyzer.changed.connect(
        lambda _k: seen_two.append(sum(1 for j in a.analyzer.jobs.values() if j.status == "running"))
    )
    assert a.workspace.analysisJob["status"] in ("waiting", "running")
    assert wait(lambda: all(d.analysis is not None for d in a.workspace.docs_list), 180)
    assert max(seen_two or [0]) <= 1  # never two at once


@test
def several_videos_in_the_queue_are_analyzed_in_order():
    a = fresh()
    for _row in list(a.queue._model.rows):
        a.queue.remove(0)
    files = [str(video("q1.mp4")), str(video("q2.mp4"))]
    a.queue.addFiles(files)
    rows = list(a.queue._model.rows)
    assert len(rows) == 2 and all(r["stage"] == "analyzing" for r in rows)
    assert wait(lambda: all(r.get("analysis") is not None for r in rows), 180)
    assert all(r["stage"] == "analyzed" and r["faces"] >= 1 for r in rows)
    jobs = [a.analyzer.job(f"row{r['jobId']}") for r in rows]
    assert jobs[0].finished_at <= jobs[1].started  # in order, one at a time
    for _ in rows:
        a.queue.remove(0)


@test
def analyze_again_starts_the_face_choices_over():
    a = fresh()
    a.workspace.openFiles([str(video())])
    assert wait(lambda: a.workspace.loaded, 30)
    a.workspace.startAnalysis()
    assert wait(lambda: a.studio.screen == "workspace", 120)
    assert wait(lambda: len(a.workspace.faces) >= 1, 10)
    face = a.workspace.faces[0]
    a.workspace.setFaceHidden(face["id"], not face["hidden"])
    assert a.workspace.doc.edits
    a.workspace.setValue("speed", "Faster")  # the analysis is now out of date
    assert a.workspace.analysisStale
    a.workspace.analyze()  # (the window asks first: "Analyze again?")
    assert a.studio.screen == "analyze"
    assert wait(lambda: a.studio.screen == "workspace", 120)
    d = a.workspace.doc
    assert not d.edits and not a.workspace.analysisStale
    assert [h["label"] for h in a.workspace.history] == ["Analyzed again"]
    no_dead_end()


@test
def captions_that_fill_in_never_break_the_words_to_check():
    """While captions are made again, the words heard so far replace the old ones: the old words to check must not
    point past them (the count and F8 crashed: found by tools/click_audit.py)."""
    from engine.captions import Word
    from engine.sensitive import Finding
    from studio.captions_ctl import doc_cap
    from studio.jobs import PauseStop

    a = fresh()
    a.workspace.openFiles([str(video())])
    assert wait(lambda: a.workspace.loaded, 30)
    d = a.workspace.doc
    c = doc_cap(d)
    c.words = [Word(w, i * 0.5, i * 0.5 + 0.4, 0.9) for i, w in enumerate("one two three four five six".split())]
    c.findings = [Finding(4, 5, "name", "five six")]
    stop = PauseStop()
    a.workspace.job_stop = stop
    a.captions._partial(d, stop, c.words[:2])  # only two words heard so far
    assert c.findings == [] and len(c.words) == 2
    c.findings = [Finding(4, 5, "name", "five six")]  # an old finding left behind anyway
    assert a.captions.unresolved == 0
    assert a.captions.nextSensitive(0.0, 1) == -1.0
    a.workspace.job_stop = None


class FakeHearing:
    """Stands in for transcribe.transcribe (fast, no model): records when and how it was called; `hold` keeps it
    "listening" until released or stopped."""

    def __init__(self, a, hold=False):
        from engine import transcribe

        self.a, self.calls, self.release = a, [], threading.Event()
        if not hold:
            self.release.set()
        self.real = (transcribe.transcribe, transcribe.available)

    def __enter__(self):
        from engine import transcribe

        def fake(path, language="", progress=None, stop=None, partial=None, backend=None, **_):
            from engine.captions import Word

            self.calls.append(
                {"during_analysis": self.a.analyzer.running is not None, "backend": backend, "language": language}
            )
            while not self.release.wait(0.02):
                if stop is not None and stop.cancelled():
                    return None
                if progress:
                    progress(0.5)
            words = [Word(w, i * 0.4, i * 0.4 + 0.3, 0.9) for i, w in enumerate("hello there from the lake".split())]
            return words, "en"

        transcribe.transcribe, transcribe.available = fake, lambda *_: True
        return self

    def __exit__(self, *_):
        from engine import transcribe

        transcribe.transcribe, transcribe.available = self.real


@test
def also_make_captions_listens_while_the_faces_are_followed():
    """ "Also make captions": the transcription starts WITH the analysis (not after it), on fewer processor threads,
    and its captions go in once the analysis is done (one History step, never a second transcription)."""
    from studio.captions_ctl import doc_cap, overlap_threads

    a = fresh()
    a.studio.setPref("analyze_captions", True)
    a.studio.setPref("captions_gpu", False)
    try:
        with FakeHearing(a) as hearing:
            a.workspace.openFiles([str(video("overlap.mp4", seconds=3))])
            assert wait(lambda: a.workspace.loaded, 30)
            a.workspace.startAnalysis()
            assert wait(lambda: a.studio.screen == "workspace", 120)
            assert wait(lambda: doc_cap(a.workspace.doc).captions, 30)
            pump(1.0)  # (anything late would start a second one now)
        assert len(hearing.calls) == 1, hearing.calls
        assert hearing.calls[0]["during_analysis"], "the captions waited for the analysis"
        assert hearing.calls[0]["backend"].threads == overlap_threads()
        assert a.workspace.history[0]["label"] == "Captions made", a.workspace.history  # (newest first)
        assert not a.workspace.busy and a.captions.jobProgress == -1.0
    finally:
        a.studio.setPref("captions_gpu", True)
    no_dead_end()


@test
def also_make_captions_uses_the_language_chosen_for_it():
    """The language chosen for "Also make captions" (ANALYZE screen / Settings) is the one the captions start with."""
    a = fresh()
    a.studio.setPref("analyze_captions", True)
    a.studio.setPref("analyze_captions_language", "de")
    try:
        with FakeHearing(a) as hearing:
            a.workspace.openFiles([str(video("overlap.mp4", seconds=3))])
            assert wait(lambda: a.workspace.loaded, 30)
            a.workspace.startAnalysis()
            assert wait(lambda: hearing.calls, 120), "no captions were started"
            pump(0.5)
        assert hearing.calls[0]["language"] == "de", hearing.calls[0]
    finally:
        a.studio.setPref("analyze_captions_language", "")
    no_dead_end()


@test
def captions_still_being_made_after_the_analysis_show_the_busy_card_and_can_be_stopped():
    from studio.captions_ctl import doc_cap

    a = fresh()
    a.studio.setPref("analyze_captions", True)
    with FakeHearing(a, hold=True) as hearing:
        a.workspace.openFiles([str(video("overlap.mp4", seconds=3))])
        assert wait(lambda: a.workspace.loaded, 30)
        a.workspace.startAnalysis()
        assert wait(lambda: a.workspace.busyText.startswith("Making captions"), 120), "no busy card for the captions"
        assert a.studio.screen == "workspace" and a.workspace.canCancel, (
            a.studio.screen,
            a.workspace.canCancel,
            a.workspace.busyText,
        )
        assert a.captions.jobProgress >= 0
        hearing.release.set()
        assert wait(lambda: not a.workspace.busy and doc_cap(a.workspace.doc).captions, 30)
        assert len(hearing.calls) == 1
        # Made again (MAKE in the TRANSCRIPT), then stopped: nothing changed
        before = list(doc_cap(a.workspace.doc).captions)
        hearing.release.clear()
        a.captions.generate("")
        assert wait(lambda: a.workspace.busy, 10)
        a.workspace.cancelJob()
        assert wait(lambda: not a.workspace.busy, 10)
        pump(0.3)
        assert doc_cap(a.workspace.doc).captions == before


@test
def cancelling_the_analysis_also_stops_the_captions_started_with_it():
    from studio.captions_ctl import doc_cap

    a = fresh()
    a.studio.setPref("analyze_captions", True)
    with FakeHearing(a, hold=True) as hearing:
        a.workspace.openFiles([str(video("overlap_long.mp4", seconds=12))])
        assert wait(lambda: a.workspace.loaded, 30)
        a.workspace.startAnalysis()
        assert wait(lambda: hearing.calls, 30)
        d = a.workspace.doc
        a.workspace.cancelAnalysis()
        assert wait(lambda: getattr(d, "caption_job", None) is None, 10), "the captions went on"
        assert not doc_cap(d).captions and not a.workspace.busy
        assert a.studio.screen == "analyze"


@test
def only_an_analysis_of_10_seconds_or_more_notifies():
    from studio import analyzer
    from studio.platform import current

    a = fresh()
    sent = []
    real_notify, real_active = current.notify, a.window.isActive
    current.notify = lambda *args: sent.append(args) or True
    a.window.isActive = lambda: False  # (RedactStudio in the background)
    try:
        for key, took in (("doc901", 3.0), ("doc902", 12.0)):
            job: Any = analyzer.Job(key, "x.mp4", None, 640)  # (Any: the times are set below, as floats)
            job.started, job.finished_at = 100.0, 100.0 + took
            a.analyzer.jobs[key] = job
            a.analysis_finished(key, True)
        assert len(sent) == 1, sent  # the 3 s one did not notify
        assert "Analysis complete." in sent[0]
    finally:
        current.notify, a.window.isActive = real_notify, real_active
        a.analyzer.jobs.pop("doc901", None)
        a.analyzer.jobs.pop("doc902", None)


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
