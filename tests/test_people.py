"""Tests for one person with several faces (engine/identity.py and the workspace's Same person? / Merge with /
Separate): looks are taken, a face that comes back is suggested, faces on screen together never are, a merge only
ever hides more, and every merge is one History step. Synthetic media only (drawn faces all look alike to the face
model, so telling people apart is checked with known looks).

Run:  .venv\\Scripts\\python tests/test_people.py [words in test names]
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
DATA = tempfile.mkdtemp(prefix="rs_test_people_")
os.environ["REDACTSTUDIO_DATA"] = DATA  # never the user's real folders

import cv2  # noqa: E402
import make_test_media  # noqa: E402
import numpy as np  # noqa: E402

import core  # noqa: E402
from core import SEEN, Analysis, Face, Placed, Settings  # noqa: E402
from engine import identity  # noqa: E402

tests = []


def test(fn):
    tests.append(fn)
    return fn


def comes_back(path, w=960, h=540, fps=30):
    """Two faces for one second; then nobody for one second; then the first face comes back somewhere else."""
    out = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"MJPG"), fps, (w, h))
    base = make_test_media.background(w, h, 3)
    size = min(w, h) * 0.28
    for i in range(90):
        f = base.copy()
        if i < 30:
            make_test_media.draw_face(f, int(w * 0.3) + i, int(h * 0.35), size, 0)
            make_test_media.draw_face(f, int(w * 0.72), int(h * 0.65), size * 0.9, 2)
        if i >= 60:
            make_test_media.draw_face(f, int(w * 0.55) + (i - 60), int(h * 0.55), size, 0)
        out.write(f)
    out.release()
    return path


def analyzed(w=960, h=540):
    path = comes_back(Path(tempfile.mkdtemp()) / "back.avi", w, h)
    a = core.analyze_video(path, Settings(), lambda f: None, threading.Event())
    assert a is not None  # (never stopped here: the callers read it at once)
    return a


def first_seen(a):
    """The faces, by when they appear: (the two of the first second, the one that comes back)."""
    early = sorted((t for t, i in a.tracks.items() if i["first"] < 30), key=lambda t: a.tracks[t]["first"])
    late = [t for t, i in a.tracks.items() if i["first"] >= 45]
    return early, late


# ---------- the engine ----------


@test
def a_face_that_comes_back_is_suggested_and_faces_on_screen_together_never_are():
    for size in ((960, 540), (540, 960)):  # a wide and a vertical (phone) video
        a = analyzed(*size)
        early, late = first_seen(a)
        assert len(early) == 2 and len(late) == 1, (size, a.tracks)
        assert all(a.looks.get(t) for t in early + late), (size, {t: len(v) for t, v in a.looks.items()})
        pairs = {(x, y) for x, others in identity.suggestions(a, {}, list(a.tracks)) for y, _ in others}
        assert (early[0], late[0]) in pairs, (size, pairs)
        assert (early[0], early[1]) not in pairs and (early[1], early[0]) not in pairs  # on screen together
        assert identity.together(a, {}, early[0], early[1]) and not identity.together(a, {}, early[0], late[0])


def made_up(looks, frames):
    """An analysis with known looks: {face: look} and {face: (first, last)}."""
    a = Analysis(30.0, 0, ())
    stop = max(last for _, last in frames.values()) + 1
    for f in range(stop):
        boxes = [Placed(t, 100 * t, 100, 80, 90, SEEN, 0.9) for t, (a0, a1) in frames.items() if a0 <= f <= a1]
        a.put(f, boxes, True, {t: 0.9 for t in frames})
    a.stop = stop
    a.looks = {t: [(frames[t][0], v / np.linalg.norm(v))] for t, v in looks.items()}
    return a


@test
def only_alike_people_are_suggested_and_not_the_same_is_remembered():
    rng = np.random.default_rng(3)
    same = rng.normal(size=128)
    other = rng.normal(size=128)
    a = made_up(
        {1: same, 2: same + 0.3 * rng.normal(size=128), 3: other},
        {1: (0, 9), 2: (20, 29), 3: (40, 49)},
    )
    got = identity.suggestions(a, {}, [1, 2, 3])
    assert [(x, [y for y, _ in others]) for x, others in got] == [(1, [2])], got  # 3 is someone else (cosine near 0)
    assert got[0][1][0][1] > 0.9
    edits = {}
    identity.keep_apart(edits, 2, 1)
    assert identity.suggestions(a, edits, [1, 2, 3]) == []
    edits = {}
    assert identity.merge(edits, 1, 2) and identity.root(edits, 2) == 1
    assert identity.suggestions(a, edits, [1, 2, 3]) == []  # one person now: nothing left to suggest
    assert not identity.merge(edits, 1, 2)
    identity.separate(edits, 2, [1, 2, 3])
    assert identity.root(edits, 2) == 2


@test
def a_person_split_by_many_cuts_is_one_suggestion():
    rng = np.random.default_rng(5)
    me = rng.normal(size=128)
    looks = {t: me + 0.4 * rng.normal(size=128) for t in range(1, 9)}
    looks[9] = rng.normal(size=128)  # someone else
    frames = {t: (20 * (t - 1), 20 * (t - 1) + 9) for t in range(1, 10)}
    frames[10] = (0, 5)  # with the first one, no look
    got = identity.suggestions(made_up(looks, frames), {}, list(range(1, 10)))
    assert len(got) == 1 and got[0][0] == 1, got
    assert sorted(b for b, _ in got[0][1]) == list(range(2, 9))


@test
def two_people_kept_apart_are_never_suggested_in_one_group():
    """1, 2 and 3 look alike and are never on screen together; the user said 2 and 3 are two people. A group led by
    1 could still offer both 2 and 3 (only 1 was checked against each): now only one of them."""
    rng = np.random.default_rng(8)
    me = rng.normal(size=128)
    a = made_up(
        {1: me, 2: me + 0.2 * rng.normal(size=128), 3: me + 0.2 * rng.normal(size=128)},
        {1: (0, 9), 2: (20, 29), 3: (40, 49)},
    )
    assert sorted(b for b, _ in identity.suggestions(a, {}, [1, 2, 3])[0][1]) == [2, 3]  # (alike: one group)
    edits = {}
    identity.keep_apart(edits, 2, 3)
    for _, others in identity.suggestions(a, edits, [1, 2, 3]):
        assert not {2, 3} <= {b for b, _ in others}, others


@test
def a_face_without_exactly_five_points_gets_no_look_and_no_error():
    looker = identity.Looker()
    face = Face(10, 10, 200, 200, 0.95, [50.0, 60.0, 150.0, 60.0])  # four numbers, not ten
    assert looker.look(np.zeros((300, 300, 3), np.uint8), 1.0, face) is None


@test
def a_merge_only_ever_hides_more():
    a = Analysis(30.0, 0, ())
    for f in range(60):
        boxes = [Placed(1, 100, 100, 80, 90, SEEN, 0.9)] if f < 20 else []
        if f >= 40:
            boxes.append(Placed(2, 300, 100, 80, 90, SEEN, 0.5))  # not sure enough to be hidden by itself
        a.put(f, boxes, True, {1: 0.9, 2: 0.5})
    a.stop = 60
    s = Settings(score=0.6)
    assert not any(p.id == 2 for p in core.hidden_boxes(a, 45, s, {}))
    edits = {}
    identity.merge(edits, 1, 2)
    assert any(p.id == 2 for p in core.hidden_boxes(a, 45, s, edits))
    assert any(p.id == 1 for p in core.hidden_boxes(a, 5, s, edits))
    # the export count of changed faces does not count the merge as a face
    assert sum(1 for k, v in edits.items() if v and isinstance(k, int)) == 0


@test
def without_the_model_nothing_is_suggested_and_nothing_breaks():
    looker = identity.Looker(model=str(Path(tempfile.mkdtemp()) / "missing.onnx"))
    face = core.Face(10, 10, 200, 200, 0.95, [60, 80, 150, 80, 105, 120, 70, 160, 140, 160])
    assert looker.look(np.zeros((300, 300, 3), np.uint8), 1.0, face) is None


# ---------- the workspace ----------
APP = {}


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
        a.window.resize(1440, 900)
        APP["app"] = a
    return APP["app"]


def wait(cond, sec=60):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + sec
    while time.time() < end and not cond():
        QCoreApplication.processEvents()
        time.sleep(0.02)
    return cond()


def pump(sec):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def open_analyzed(w=960, h=540):
    a = app()
    ws = a.workspace
    while ws.docs_list:
        ws.closeCurrent()
    path = comes_back(Path(tempfile.mkdtemp()) / "back.avi", w, h)
    ws.openFiles([str(path)])
    assert wait(lambda: ws.loaded and len(ws.history) == 1, 30)
    ws.startAnalysis()
    assert wait(lambda: a.studio.screen == "workspace", 120), ws.analysisJob
    assert wait(lambda: len(ws.faces) == 3 and len(ws.samePeople) >= 1, 30), (ws.faces, ws.samePeople)
    return a


@test
def merge_suggested_people_then_undo_redo_and_separate():
    for size in ((960, 540), (540, 960)):  # a wide and a vertical (phone) video
        merge_undo_separate(size)


def merge_undo_separate(size):
    a = open_analyzed(*size)
    ws = a.workspace
    group = ws.samePeople[0]
    assert len(group["others"]) == 1
    other = group["others"][0]
    assert group["thumb"].startswith("image://thumbs/") and other["thumb"].startswith("image://thumbs/")
    pair = {"a": group["id"], "b": other["id"], "aLabel": group["label"], "bLabel": other["label"]}
    before = len(ws.history)
    ws.mergeGroup(pair["a"], [pair["b"]], [])
    assert wait(lambda: len(ws.faces) == 2 and len(ws.lanes) == 2, 30), ws.faces
    assert len(ws.history) == before + 1
    assert ws.history[0]["label"] == f"1 person merged into {pair['aLabel']}"
    merged = next(f for f in ws.faces if f["id"] == pair["a"])
    assert merged["parts"] == 2 and "merged" in merged["range"]
    assert wait(lambda: ws.samePeople == [], 30), ws.samePeople
    # one switch for both faces
    ws.setFaceHidden(pair["a"], False)
    d = ws.doc
    assert d.edits[int(pair["a"][1:])] == [(0, core.FOREVER, False)]
    assert d.edits[int(pair["b"][1:])] == [(0, core.FOREVER, False)]
    ws.undo()
    ws.undo()
    assert wait(lambda: len(ws.faces) == 3, 30)
    ws.redo()
    assert wait(lambda: len(ws.faces) == 2, 30)
    ws.separatePerson(pair["a"])
    assert wait(lambda: len(ws.faces) == 3, 30)
    assert ws.history[0]["label"] == f"{pair['aLabel']} separated"


@test
def people_on_screen_together_cannot_be_merged_and_not_the_same_is_kept():
    a = open_analyzed()
    ws = a.workspace
    together = [f["id"] for f in ws.faces if f["first"] < 30]
    assert len(together) == 2
    assert ws.mergeChoices(together[0]) == [x for x in ws.mergeChoices(together[0]) if x["id"] != together[1]]
    before = len(ws.history)
    ws.mergePeople(together[0], together[1])
    assert len(ws.history) == before and len(ws.faces) == 3  # refused, with a message
    group = ws.samePeople[0]
    ws.mergeGroup(group["id"], [], [o["id"] for o in group["others"]])  # None of these
    assert len(ws.history) == before + 1 and ws.history[0]["label"] == f"Kept apart from {group['label']}"
    # (drawn faces all look alike: the face that came back is now suggested with the other early face; answer it)
    for _ in range(3):
        pump(1)
        if not ws.samePeople:
            break
        assert ws.samePeople[0]["id"] != group["id"]
        ws.mergeGroup(ws.samePeople[0]["id"], [], [o["id"] for o in ws.samePeople[0]["others"]])
    assert wait(lambda: ws.samePeople == [], 30), ws.samePeople
    # by hand: Merge with... still offers the one that is not on screen with it
    assert [x["id"] for x in ws.mergeChoices(group["id"])] == [group["others"][0]["id"]]
    ws.mergePeople(group["id"], group["others"][0]["id"])
    assert wait(lambda: len(ws.faces) == 2, 30)


def with_a_brief_face(path, w=960, h=540, fps=30):
    """One face for 3 seconds, and another one for 12 frames only (someone walking through)."""
    out = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"MJPG"), fps, (w, h))
    base = make_test_media.background(w, h, 4)
    for i in range(90):
        f = base.copy()
        make_test_media.draw_face(f, int(w * 0.3), int(h * 0.5), 150, 0)
        if 40 <= i < 52:
            make_test_media.draw_face(f, int(w * 0.72), int(h * 0.5), 140, 2)
        out.write(f)
    out.release()
    return path


@test
def a_face_on_screen_for_less_than_a_second_is_listed_with_the_brief_faces():
    a = app()
    ws = a.workspace
    while ws.docs_list:
        ws.closeCurrent()
    ws.openFiles([str(with_a_brief_face(Path(tempfile.mkdtemp()) / "brief.avi"))])
    assert wait(lambda: ws.loaded and len(ws.history) == 1, 30)
    ws.startAnalysis()
    assert wait(lambda: a.studio.screen == "workspace", 120)
    assert wait(lambda: len(ws.faces) == 2, 30), ws.faces
    brief = [f for f in ws.faces if f["brief"]]
    assert len(brief) == 1 and brief[0]["hidden"], ws.faces
    assert wait(lambda: [lane["id"] for lane in ws.lanes][-1:] == ["brief"], 30), ws.lanes  # one shared lane
    assert len(ws.lanes) == 2 and ws.lanes[-1]["label"] == "Brief faces"
    before = len(ws.history)
    ws.setBriefHidden(False)
    assert wait(lambda: not next(f for f in ws.faces if f["brief"])["hidden"], 10)
    assert next(f for f in ws.faces if not f["brief"])["hidden"]  # the other person is not changed
    assert len(ws.history) == before + 1 and ws.history[0]["label"] == "1 brief face shown"
    ws.undo()
    assert wait(lambda: next(f for f in ws.faces if f["brief"])["hidden"], 10)
    # "Redact everyone again": the person shown is redacted again in ONE History step, in every frame
    ws.setFaceHidden(brief[0]["id"], False)
    other = next(f for f in ws.faces if not f["brief"])
    ws.setFaceHidden(other["id"], False)
    assert wait(lambda: not any(f["hidden"] for f in ws.faces), 10), ws.faces
    before = len(ws.history)
    assert ws.redactEveryone() == 2
    assert wait(lambda: all(f["hidden"] for f in ws.faces), 10), ws.faces
    assert len(ws.history) == before + 1 and ws.history[0]["label"] == "Everyone redacted"
    d = ws.doc
    analysis = ws._analysis_current()
    peaks = core.group_peaks(analysis, d.edits)
    s = core.Settings(score=d.s["score"])
    for tid, info in analysis.tracks.items():
        for i in range(info["first"], info["last"] + 1):
            assert core.track_blurred(tid, i, peaks[tid], s, d.edits), (tid, i)
    assert ws.redactEveryone() == 0 and len(ws.history) == before + 1, "nothing to change made a step"
    ws.undo()
    assert wait(lambda: not any(f["hidden"] for f in ws.faces), 10)
    # The check before saving: each redacted person once, at a frame that is saved (never in a cut part)
    ws.redactEveryone()
    assert wait(lambda: all(f["hidden"] for f in ws.faces), 10)
    items = ws.checkItems()
    assert sorted(i["id"] for i in items) == sorted(f["id"] for f in ws.faces), items
    ws.doc.trim = {"keep": [[0, 44], [53, 89]]}  # (cut most of the brief face's frames)
    for i in ws.checkItems():
        assert i["frame"] <= 44 or i["frame"] >= 53, i
    ws.checkGo(0)
    assert wait(lambda: ws.doc.index == ws.checkItems()[0]["frame"], 10), "checkGo should move to the face"
    ws.doc.trim = None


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
