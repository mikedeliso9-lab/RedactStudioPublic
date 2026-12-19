"""Tests for redaction areas (engine/areas.py and the workspace's area editing): shapes, rotation, clipping, own
styles, preview equals export on photos and videos, History, and "Follow this area". Synthetic media only.

Run:  .venv\\Scripts\\python tests/test_areas.py [words in test names]
"""

import os
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from hard_exit import hard_exit  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("REDACTSTUDIO_DEV", None)
os.environ["REDACTSTUDIO_ANIMATIONS"] = "0"
DATA = tempfile.mkdtemp(prefix="rs_test_areas_")
os.environ["REDACTSTUDIO_DATA"] = DATA  # never the user's real folders

import cv2  # noqa: E402
import make_test_media  # noqa: E402
import numpy as np  # noqa: E402

import core  # noqa: E402
from engine import areas  # noqa: E402

tests = []


def test(fn):
    tests.append(fn)
    return fn


def pattern(w=640, h=400):
    """A busy synthetic picture (every pixel differs from its neighbours, so any change shows)."""
    rng = np.random.default_rng(7)
    img = rng.integers(0, 255, (h, w, 3), dtype=np.uint8)
    return cv2.GaussianBlur(img, (0, 0), 1.0)


# ---------- the engine ----------


@test
def turned_ovals_and_rectangles_cover_exactly_their_shape():
    img = pattern()
    s = core.Settings(style="solid", hardened=False, feather=0.02)  # a thin soft edge inside the line
    for shape, corner in (("oval", 0.0), ("rect", 0.0), ("rect", 0.3)):
        for rotation in (0, 15, 37, -60):
            a = areas.new_area(1, 0.45, 0.55, 0.35, 0.25, shape, rotation)
            a["corner"] = corner
            out = core.blur_faces(img, areas.covers([a], 640, 400), s)
            changed = np.abs(out.astype(int) - img.astype(int)).sum(2) > 0
            m = areas.mask_of(a, 640, 400)
            assert not (changed & ~m).any(), (shape, rotation, int((changed & ~m).sum()))
            # Solid fills it: everything inside but the soft band at the line is the solid colour
            inner = cv2.erode(m.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
            assert (out[inner] == core.SOLID_COLOR).all(), (shape, rotation)


@test
def areas_past_the_edge_are_cut_off():
    img = pattern()
    s = core.Settings(style="solid", hardened=False)
    a = areas.new_area(1, 0.95, 0.02, 0.4, 0.3, "rect", 20)  # mostly outside, top right
    out = core.blur_faces(img, areas.covers([a], 640, 400), s)
    assert out.shape == img.shape
    m = areas.mask_of(a, 640, 400)
    assert m.any() and m[0, -1]  # the corner pixel inside the picture is covered
    changed = np.abs(out.astype(int) - img.astype(int)).sum(2) > 0
    assert not (changed & ~m).any()


@test
def an_area_with_its_own_style_uses_it_and_the_others_do_not():
    img = pattern()
    s = core.Settings(style="blur", hardened=False, feather=0.02)
    a = areas.new_area(1, 0.3, 0.5, 0.2, 0.3, "rect")
    b = areas.new_area(2, 0.7, 0.5, 0.2, 0.3, "rect")
    b["own"] = {"style": "solid", "hardened": False}
    out = core.blur_faces(img, areas.covers([a, b], 640, 400), s)
    inner_b = cv2.erode(areas.mask_of(b, 640, 400).astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    inner_a = cv2.erode(areas.mask_of(a, 640, 400).astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
    assert (out[inner_b] == core.SOLID_COLOR).all()
    assert not (out[inner_a] == core.SOLID_COLOR).all(axis=1).all()


@test
def the_photo_export_covers_the_areas_like_the_preview():
    d = Path(tempfile.mkdtemp())
    src = d / "pic.png"
    cv2.imwrite(str(src), pattern())
    s = core.Settings(style="solid", hardened=False)
    shapes = [areas.new_area(1, 0.3, 0.4, 0.25, 0.2, "oval", 25), areas.new_area(2, 0.7, 0.6, 0.2, 0.3, "rect", -40)]
    shapes[1]["corner"] = 0.2
    out_dir = d / "out"
    out_dir.mkdir()
    report = {}
    core.process_image(src, out_dir, core.make_detector(s), s, {"on": [], "off": [], "manual": [], "areas": shapes},
                       None, report)  # fmt: skip
    saved = cast(np.ndarray, core.load_photo(report["path"])[0])
    preview = core.blur_faces(cast(np.ndarray, core.load_photo(src)[0]), areas.covers(shapes, 640, 400), s)
    assert np.array_equal(saved, preview)  # PNG: lossless, so pixel for pixel
    assert report["faces"] >= 2 and len(report["hidden"]) >= 2


@test
def a_video_area_covers_the_same_place_at_every_frame_it_is_active():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    path = Path(tempfile.mkdtemp()) / "walk.mp4"
    make_test_media.make_video(path, seconds=2)
    s = core.Settings(style="solid", hardened=False)
    analysis = core.analyze_video(path, s, lambda f: None, threading.Event())
    assert analysis is not None
    a = areas.new_area(1, 0.75, 0.3, 0.2, 0.25, "rect", 30, start=10, end=40)
    edits = {"areas": [a]}
    cap = cv2.VideoCapture(str(path))
    frames = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        frames.append(f)
    w, h = analysis.size
    m = areas.mask_of(a, w, h)
    for i in np.linspace(0, len(frames) - 1, 10).astype(int):
        covers = core.cover_faces(analysis, int(i), s, edits, frames[i])
        mine = [c for c in covers if c.shape == "rect"]
        assert len(mine) == (1 if 10 <= i <= 40 else 0), i
        if mine:
            out = core.blur_faces(frames[i], mine, s)
            changed = np.abs(out.astype(int) - frames[i].astype(int)).sum(2) > 0
            assert not (changed & ~m).any(), i


@test
def corrections_hold_unless_eased_and_turn_the_short_way():
    a = areas.new_area(1, 0.2, 0.2, 0.1, 0.1, "oval", 0.0)
    corrections: dict[Any, Any] = {10: [0.4, 0.4, 0.1, 0.1, 170.0], "20": [0.6, 0.4, 0.1, 0.1, -170.0]}
    a["keys"] = corrections
    assert areas.geometry(a, 5) == (0.2, 0.2, 0.1, 0.1, 0.0)  # before the first correction: its own place
    assert areas.geometry(a, 15) == (0.4, 0.4, 0.1, 0.1, 170.0)  # a plain list holds (as before)
    corrections[10] = {"v": [0.4, 0.4, 0.1, 0.1, 170.0], "ease": "linear"}
    x, y, w, h, r = areas.geometry(a, 15)
    assert abs(x - 0.5) < 1e-9 and y == 0.4 and abs(abs(r) - 180.0) < 1e-9, (x, r)  # through 180, not 0
    assert areas.geometry(a, 25) == (0.6, 0.4, 0.1, 0.1, -170.0)


def moving_object_video(path, frames=60, w=640, h=360, size=70, speed=(4, 2), cut_at=None):
    """A textured square moving over a smooth background (its corners are what following follows). Returns the
    object's box (x, y, size) in each frame. cut_at: a different picture from this frame (a scene cut)."""
    rng = np.random.default_rng(3)
    texture = rng.integers(0, 255, (size, size, 3), dtype=np.uint8)
    yy, xx = np.mgrid[0:h, 0:w]
    background = np.dstack([(xx * 255 // w), (yy * 255 // h), np.full((h, w), 90)]).astype(np.uint8)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"MJPG"), 25, (w, h))
    boxes = []
    for i in range(frames):
        frame = background.copy() if cut_at is None or i < cut_at else 255 - background
        x, y = 60 + speed[0] * i, 80 + speed[1] * i
        frame[y : y + size, x : x + size] = texture
        writer.write(frame)
        boxes.append((x, y, size))
    writer.release()
    return boxes


@test
def follow_this_area_keeps_a_moving_object_covered_in_every_frame():
    path = Path(tempfile.mkdtemp()) / "moving.avi"
    boxes = moving_object_video(path)
    w, h = 640, 360
    x, y, size = boxes[0]
    pad = 8
    a = areas.new_area(1, (x + size / 2) / w, (y + size / 2) / h, (size + 2 * pad) / w, (size + 2 * pad) / h, "rect",
                       0.0, 0, len(boxes) - 1)  # fmt: skip
    result = areas.follow_area(path, a, 0, len(boxes) - 1)
    assert result is not None
    a["track"], a["unsure"] = result
    a["follow"] = True
    assert len(a["track"]) == len(boxes)
    for f, (ox, oy, s_) in enumerate(boxes):
        m = areas.mask_of(a, w, h, f)
        obj = m[oy : oy + s_, ox : ox + s_]
        assert obj.all(), (f, int((~obj).sum()), "object pixels outside the area")
    sizes = [v[2] for v in a["track"].values()]
    assert min(sizes) >= sizes[0] - 1e-9  # never shrinks


@test
def following_from_a_late_frame_of_a_variable_frame_rate_video_starts_on_that_exact_frame():
    import subprocess

    from engine.common import find_ffmpeg, imwrite

    ffmpeg = find_ffmpeg()
    if ffmpeg is None:
        print("   SKIPPED: ffmpeg is missing")
        return
    work = Path(tempfile.mkdtemp(prefix="rs_follow_vfr_"))
    n, w, h, size = 150, 640, 360, 48
    tile = np.indices((size, size)).sum(axis=0) // 8 % 2 * 255  # a checkerboard square: corners to follow
    spots = []
    for i in range(n):  # still, then from frame 90 faster each frame (1, 2, 3... px): one frame off is seen
        img = np.full((h, w, 3), 60, np.uint8)
        t = min(28, max(0, i - 90))
        x, y = 20 + t * (t + 1) // 2, 150
        img[y : y + size, x : x + size] = tile[..., None].astype(np.uint8)
        imwrite(work / f"f{i:03d}.png", img)
        spots.append((x, y))
    made = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-y", "-framerate", "50", "-i", "f%03d.png",
                           "-vf", "setpts=floor(N/2)*4+(N-2*floor(N/2))", "-fps_mode", "vfr", "-c:v", "libx264",
                           "-g", "50", "-bf", "2", "-pix_fmt", "yuv420p", "-crf", "12", "vfr.mp4"],
                          cwd=work, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")  # fmt: skip
    assert made.returncode == 0, made.stderr[-800:]
    start, end, pad = 100, 115, 6
    x, y = spots[start]
    a = areas.new_area(1, (x + size / 2) / w, (y + size / 2) / h, (size + 2 * pad) / w, (size + 2 * pad) / h, "rect",
                       0.0, start, end)  # fmt: skip
    result = areas.follow_area(work / "vfr.mp4", a, start, end)
    assert result is not None
    a["track"], a["unsure"] = result
    a["follow"] = True
    for f in range(start, end + 1):
        ox, oy = spots[f]
        obj = areas.mask_of(a, w, h, f)[oy + 4 : oy + size - 4, ox + 4 : ox + size - 4]
        assert obj.all(), (f, int((~obj).sum()), "the square is outside the area: the follow started on another frame")


@test
def following_stops_at_a_scene_cut_and_reports_it():
    path = Path(tempfile.mkdtemp()) / "cut.avi"
    boxes = moving_object_video(path, frames=40, cut_at=25)
    x, y, size = boxes[0]
    a = areas.new_area(1, (x + size / 2) / 640, (y + size / 2) / 360, (size + 16) / 640, (size + 16) / 360, "rect",
                       0.0, 0, 39)  # fmt: skip
    result = areas.follow_area(path, a, 0, 39)
    assert result is not None
    track, unsure = result
    assert 25 in unsure
    assert max(track) == 25  # nothing is read after the cut ...
    a["follow"], a["track"] = True, track
    assert areas.geometry(a, 39) == areas.geometry(a, 25)  # ... and it stays where it was at the cut


@test
def a_followed_area_never_grows_past_the_largest_area():
    path = Path(tempfile.mkdtemp()) / "grow.avi"
    moving_object_video(path, frames=40)
    a = areas.new_area(1, 0.5, 0.5, 0.2, 0.2, "rect", 0.0, 0, 39)
    real = areas._follow_step
    areas._follow_step = lambda *args: (0.0, 0.0, 2.0)  # what it follows doubles every frame
    try:
        result = areas.follow_area(path, a, 0, 39)
    finally:
        areas._follow_step = real
    assert result is not None
    track, _ = result
    assert max(v[2] for v in track.values()) <= 4.0 + 1e-6 and max(v[3] for v in track.values()) <= 4.0 + 1e-6


# ---------- the workspace ----------
APP = {}


def app() -> Any:  # PySide6 objects are found by name; their properties are not visible to pyright
    if "app" not in APP:
        from PySide6.QtCore import QMetaObject, QObject

        from studio.app import App

        a = App(["test"])
        a.studio.setPref("tutorial_seen", True)
        a.studio.setPref("advanced", True)
        a.studio.markWhatsNewSeen()
        QMetaObject.invokeMethod(cast(QObject, a.window.findChild(QObject, "whatsNew")), "close")
        a.window.resize(1440, 900)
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


def open_photo():
    a = app()
    while a.workspace.docs_list:
        a.workspace.closeCurrent()
    path = Path(tempfile.mkdtemp()) / "faces.jpg"
    cv2.imwrite(str(path), make_test_media.photo())
    a.workspace.openFiles([str(path)])
    assert wait(lambda: a.workspace.loaded and len(a.workspace.history) == 1, 30)
    return a


@test
def move_resize_rotate_and_shape_survive_undo_and_redo():
    a = open_photo()
    w = a.workspace
    w.addArea(300, 200, 700, 500)
    area_id = w.selectedArea
    assert area_id == 1 and len(w.areaList) == 1
    steps = [({"x": 0.6, "y": 0.4}, "move"), ({"w": 0.3, "h": 0.2}, "size"), ({"rotation": 30}, "rotation"),
             ({"shape": "rect"}, "shape"), ({"corner": 0.25}, "corners")]  # fmt: skip
    states = [dict(w.areaList[0])]
    for changes, what in steps:
        w.setArea(area_id, changes)
        w.commitArea(area_id, what)
        states.append(dict(w.areaList[0]))
    keys = ("x", "y", "w", "h", "rotation", "shape", "corner")
    for back in range(len(steps)):  # undo, one step at a time
        w.undo()
        got = w.areaList[0]
        assert all(got[k] == states[-2 - back][k] for k in keys), (back, got)
    for fwd in range(len(steps)):
        w.redo()
        assert all(w.areaList[0][k] == states[fwd + 1][k] for k in keys), fwd
    labels = [h["label"] for h in w.history]
    assert labels[:5] == ["Area 1: corners", "Area 1: shape", "Area 1: rotation", "Area 1: size", "Area 1: move"]
    w.doc.areas[0]["keys"] = {4: [0.5, 0.5, 0.2, 0.2, 0.0], "9": {"v": [0.1, 0.2, 0.2, 0.2, 10.0], "ease": "linear"}}
    w.duplicateArea(area_id)
    assert len(w.areaList) == 2 and w.selectedArea == 2
    assert [x["id"] for x in w.areaList] == [1, 2]
    twin = w.doc.areas[1]["keys"]  # the copy's corrections moved with it, eases kept, frames as ints
    assert twin[4] == {"v": [0.53, 0.53, 0.2, 0.2, 0.0], "ease": "hold"}, twin
    assert twin[9]["ease"] == "linear" and abs(twin[9]["v"][0] - 0.13) < 1e-9, twin
    w.deleteArea(2)
    w.undo()
    assert len(w.areaList) == 2


@test
def a_new_video_area_starts_at_the_playhead():
    a = app()
    w = a.workspace
    for size in ((640, 360), (360, 640)):  # a wide and a vertical (phone) video
        while w.docs_list:
            w.closeCurrent()
        path = Path(tempfile.mkdtemp()) / "walk.mp4"
        make_test_media.make_video(path, *size, seconds=2)
        if not path.exists():
            path = path.with_suffix(".avi")
        w.openFiles([str(path)])
        assert wait(lambda: w.loaded and len(w.history) == 1, 30)
        w.seek(24, False)
        assert wait(lambda: w.doc.index == 24, 10)
        w.addArea(100, 100, 200, 220)
        area = w.areaList[0]
        assert (area["start"], area["end"]) == (24, w.doc.total - 1), (size, area["start"], area["end"])


def open_video(path, analyze=True):
    a = app()
    w = a.workspace
    w.openFiles([str(path)])
    assert wait(lambda: w.loaded and Path(str(w.doc.path)).name == path.name, 30)
    if analyze:
        w.startAnalysis()
        assert wait(lambda: a.studio.screen == "workspace" and not w.needsAnalysis, 120)
        pump(0.5)
    return a


def boxes_on_screen(a):
    """How many area boxes the picture shows (the area layer's Repeater of boxes)."""
    from PySide6.QtCore import QObject

    layer = a.window.findChild(QObject, "areaLayer")
    reps = [c for c in layer.childItems() if c.metaObject().className() == "QQuickRepeater"]
    return max(int(r.property("count")) for r in reps)


@test
def areas_stay_with_their_file_and_survive_analyze_again():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    a = app()
    w = a.workspace
    while w.docs_list:
        w.closeCurrent()
    folder = Path(tempfile.mkdtemp())
    one, two = folder / "one.mp4", folder / "two.mp4"
    for p in (one, two):
        make_test_media.make_video(p, w=640, h=360, seconds=2)
        if not p.exists():
            raise AssertionError("no test video")
    open_video(one)
    w.addArea(300, 50, 500, 200)
    pump(0.3)
    assert len(w.areaList) == 1 and boxes_on_screen(a) == 1
    keyed = {"blur": {0: {"v": 0.2, "ease": "linear"}, 40: 0.6}}
    w.doc.edits["keys"] = keyed  # a setting keyed over time is not a face choice either
    w.startAnalysis()  # Analyze again: face choices start over, the area (and the keyed blur) stays
    assert wait(lambda: w.history and w.history[-1]["label"] == "Analyzed again", 120), w.history
    pump(0.5)
    assert len(w.areaList) == 1 and boxes_on_screen(a) == 1
    assert w.doc.edits.get("keys") == keyed, w.doc.edits.get("keys")
    w.doc.edits[1] = [(0, 10, False)]  # a face choice, so Reset faces has something to reset
    w.resetFaces()
    assert 1 not in w.doc.edits and w.doc.edits.get("keys") == keyed and len(w.areaList) == 1
    open_video(two)  # another file: its own (no) areas on screen, never the last file's
    assert len(w.areaList) == 0 and boxes_on_screen(a) == 0
    w.select(w.docs_list[0].id)
    assert wait(lambda: len(w.areaList) == 1 and boxes_on_screen(a) == 1, 10)
    while w.docs_list:
        w.closeCurrent()
    pump(0.3)
    assert boxes_on_screen(a) == 0


@test
def following_that_ends_after_another_file_was_chosen_changes_only_its_own_file():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from engine import areas as area_model

    a = app()
    w = a.workspace
    while w.docs_list:
        w.closeCurrent()
    folder = Path(tempfile.mkdtemp())
    one, two = folder / "one.mp4", folder / "two.mp4"
    for p in (one, two):
        make_test_media.make_video(p, w=640, h=360, seconds=2)
    open_video(one)
    w.addArea(300, 50, 500, 200)
    pump(0.3)
    first = w.doc
    area = first.area_list()[0]
    open_video(two)
    second = w.doc
    w.select(first.id)
    assert wait(lambda: w.doc is first, 10)
    real = area_model.follow_area

    def slow(path, snap, start, end, progress=None, stop=None):
        time.sleep(1.5)  # meanwhile the other file is chosen
        return {start: [0.5, 0.5, 0.2, 0.2]}, []

    area_model.follow_area = slow
    try:
        steps_second = len(second.history)
        w._follow(first, area, 0, "Followed Area 1")
        w.select(second.id)
        assert wait(lambda: w.doc is second, 10)
        assert wait(lambda: not w.busy, 20)
        pump(0.3)
    finally:
        area_model.follow_area = real
    assert first.history[first.pos][0] == "Followed Area 1", [h[0] for h in first.history]
    assert len(second.history) == steps_second, [h[0] for h in second.history]  # nothing pushed onto it
    while w.docs_list:
        w.closeCurrent()


@test
def a_closed_video_leaves_no_analysis_or_pictures_in_memory():
    """The analysis holds the faces' looks (they describe real faces): once the file is closed nothing keeps it."""

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return
    import gc
    import weakref

    a = app()
    w = a.workspace
    while w.docs_list:
        w.closeCurrent()
    path = Path(tempfile.mkdtemp()) / "closed.mp4"
    make_test_media.make_video(path, w=640, h=360, seconds=2)
    open_video(path)
    d = w.doc
    pump(1.0)  # (the FACES list and the timeline make their pictures)
    key = w._key(d)
    gone = weakref.ref(d.analysis)
    doc_id = d.id
    del d
    w.closeCurrent()
    pump(0.5)
    gc.collect()
    assert a.workspace.analyzer.job(key) is None
    left = [k for k in a.workspace.thumbs._images if k.startswith((f"person{doc_id}_", f"tl{doc_id}_", f"strip_{key}"))]
    assert left == [], left
    assert gone() is None, [type(r).__name__ for r in gc.get_referrers(gone())][:10]


@test
def a_player_uses_only_its_own_files_choices_after_another_file_is_chosen():
    """Playback frames still being made when the other file is chosen must not take that file's choices or cache."""

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return
    a = app()
    w = a.workspace
    while w.docs_list:
        w.closeCurrent()
    folder = Path(tempfile.mkdtemp())
    one, two = folder / "play_one.mp4", folder / "play_two.mp4"
    for p in (one, two):
        make_test_media.make_video(p, w=640, h=360, seconds=2)
    open_video(one)
    first = w.doc
    open_video(two)
    second = w.doc
    w.select(first.id)
    assert wait(lambda: w.doc is first, 10)
    w.togglePlay()
    assert wait(lambda: w.player is not None, 10)
    player = w.player
    w.select(second.id)  # the player's last frames are still being made
    assert wait(lambda: w.doc is second, 10)
    w._refresh_live()  # (the shared choices are now the second file's)
    live = player.live()
    assert live["cache"] is not None and live["cache"][1] == first.id, live["cache"]  # its own file's cache key
    assert live.get("doc") == first.id
    while w.docs_list:
        w.closeCurrent()


@test
def an_area_is_moved_with_a_real_drag_and_snaps_to_the_centre():
    from PySide6.QtCore import QObject, QPoint, QPointF, Qt
    from PySide6.QtTest import QTest

    a = open_photo()
    w = a.workspace
    w.addArea(200, 200, 500, 450)
    pump(0.5)
    layer = a.window.findChild(QObject, "areaLayer")
    area = w.areaList[0]
    start = layer.mapToScene(QPointF(area["x"] * layer.width(), area["y"] * layer.height())).toPoint()
    # aim at the picture's centre (x 0.5): close enough to snap
    target = layer.mapToScene(QPointF(0.5 * layer.width() + 2, area["y"] * layer.height() + 40)).toPoint()
    QTest.mousePress(a.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
    for i in range(1, 11):
        QTest.mouseMove(
            a.window,
            QPoint(start.x() + (target.x() - start.x()) * i // 10, start.y() + (target.y() - start.y()) * i // 10),
        )
        pump(0.02)
    QTest.mouseRelease(a.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, target)
    pump(0.3)
    moved = w.areaList[0]
    assert abs(moved["x"] - 0.5) < 1e-6, moved["x"]  # snapped to the centre line
    assert moved["y"] > area["y"]
    assert w.history[0]["label"] == "Area 1: move"


@test
def a_video_area_looks_the_same_in_the_preview_and_the_export_at_ten_times():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from engine.common import Settings

    d = Path(tempfile.mkdtemp())
    path = d / "walk.mp4"
    make_test_media.make_video(path, seconds=2)
    s = Settings(style="solid", hardened=False, feather=0.02)
    analysis = core.analyze_video(path, s, lambda f: None, threading.Event())
    assert analysis is not None
    oval = areas.new_area(1, 0.3, 0.3, 0.2, 0.25, "oval", 25, 0, 59)
    rect = areas.new_area(2, 0.75, 0.6, 0.2, 0.3, "rect", -35, 5, 50)
    rect["corner"] = 0.2
    edits = {"areas": [oval, rect]}
    out_dir = d / "out"
    out_dir.mkdir()
    report = {}
    assert core.process_video(
        path, out_dir, s, lambda m: None, lambda f: None, threading.Event(), analysis, edits, report
    )
    src, dst = cv2.VideoCapture(str(path)), cv2.VideoCapture(str(report["path"]))
    originals, exported = [], []
    while True:
        ok1, f1 = src.read()
        ok2, f2 = dst.read()
        if not (ok1 and ok2):
            break
        originals.append(f1)
        exported.append(f2)
    w, h = analysis.size
    for i in np.linspace(0, len(originals) - 1, 10).astype(int):
        preview = core.blur_faces(originals[i], core.cover_faces(analysis, int(i), s, edits, originals[i]), s)
        for a in (oval, rect):
            if not areas.active(a, int(i)):
                continue
            inner = cv2.erode(areas.mask_of(a, w, h).astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)
            assert np.abs(preview[inner].astype(int) - np.array(core.SOLID_COLOR)).max() <= 2, (
                i,
                a["id"],
            )  # (soft band)
            # the export, after video compression: the same solid shape (a few levels of compression noise)
            diff = np.abs(exported[i][inner].astype(int) - np.array(core.SOLID_COLOR)).mean()
            assert diff < 6, (i, a["id"], diff)


@test
def a_turned_area_follows_what_is_inside_its_turned_shape():
    """A thin strip turned 45 degrees over a moving thing, on a still background: the upright box around the strip
    is mostly background, so points taken from it said "not moving"."""
    rng = np.random.default_rng(11)

    def texture():
        return cv2.GaussianBlur(rng.integers(0, 255, (480, 640), dtype=np.uint8), (0, 0), 1.5)

    still, moving = texture(), texture()
    cx, cy, bw, bh, rot, dx = 320.0, 240.0, 360.0, 50.0, 45.0, 6
    strip = np.zeros((480, 640), np.uint8)
    r = np.radians(rot)
    c, s = np.cos(r), np.sin(r)
    corners = [(cx + x * c - y * s, cy + x * s + y * c) for x, y in
               ((-bw / 2, -bh / 2), (bw / 2, -bh / 2), (bw / 2, bh / 2), (-bw / 2, bh / 2))]  # fmt: skip
    cv2.fillConvexPoly(strip, np.round(np.array(corners)).astype(np.int32), 1)
    prev = np.where(strip > 0, moving, still)
    later = np.where(np.roll(strip, dx, axis=1) > 0, np.roll(moving, dx, axis=1), still)
    moved = areas._follow_step(prev, later, cx, cy, bw, bh, rot)
    assert moved is not None and abs(moved[0] - dx) < 1.5 and abs(moved[1]) < 1.5, moved
    upright = areas._follow_step(prev, later, cx, cy, bw, bh, 0.0)  # (the old way: the box around it)
    assert upright is None or abs(upright[0]) < dx / 2, upright


@test
def the_latest_track_frame_is_found_the_same_way_fast():
    track: dict[Any, list[int]] = {f: [f, 0, 0, 0] for f in range(0, 50000)}
    track.update({str(f): [f, 1, 0, 0] for f in (60000, 60005)})  # (frames from a file come back as text)
    start = time.perf_counter()
    for f in range(0, 50000, 7):
        assert areas._latest(track, f) == (f, [f, 0, 0, 0])
    assert time.perf_counter() - start < 1.0, "the latest frame is searched through every frame"
    assert areas._latest(track, 60003) == (60000, [60000, 1, 0, 0])
    assert areas._latest(track, 60005) == (60005, [60005, 1, 0, 0])
    assert areas._latest({5: "a"}, 4) == (None, None)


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
