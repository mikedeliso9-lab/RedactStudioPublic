"""Face-aware auto-reframe (1.3 Part B, item 6): a 9:16 box on a 16:9 video follows a face walking across, smoothly
(no jitter), a drag at a frame corrects it from there, and a reframed export keeps every face redacted where it
shows (the leak check on every frame). Synthetic media only.

Run:  .venv\\Scripts\\python tests/test_reframe.py [words in test names]
"""

import math
import os
import sys
import tempfile
import threading
import time
import traceback
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from hard_exit import hard_exit  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("REDACTSTUDIO_DEV", None)
os.environ["REDACTSTUDIO_ANIMATIONS"] = "0"
os.environ.setdefault("REDACTSTUDIO_SOUND", "null")
os.environ["REDACTSTUDIO_DATA"] = tempfile.mkdtemp(prefix="rs_test_reframe_")  # never the user's real folders

import cv2  # noqa: E402
import make_test_media  # noqa: E402
import numpy as np  # noqa: E402

import core  # noqa: E402
from engine import (  # noqa: E402
    caption_box,
    caption_style,
    reframe,  # noqa: E402
)
from engine import crop as crops  # noqa: E402
from engine.redaction import Cover  # noqa: E402

tests = []
MEDIA = Path(tempfile.mkdtemp(prefix="rs_reframe_media_"))
DATA: dict[str, Any] = {}
APP: dict[str, Any] = {}


def test(fn):
    tests.append(fn)
    return fn


def walking() -> tuple[Path, Any]:
    """A face walking from left to right across a 16:9 video (make_test_media: the first face moves 1100 px)."""
    if "a" not in DATA:
        path = MEDIA / "walk.mp4"
        make_test_media.make_video(path, w=1920, h=1080, seconds=6)
        s = core.Settings()
        DATA["path"], DATA["a"] = path, core.analyze_video(path, s, lambda f: None, threading.Event())
    return DATA["path"], DATA["a"]


def main_face(a, i):
    faces = a.boxes_at(i)
    if not faces:
        return None
    p = max(faces, key=lambda q: q.w * q.h * (a.tracks[q.id]["last"] - a.tracks[q.id]["first"] + 1))
    return (p.x + p.w / 2) / 1920, (p.y + p.h / 2) / 1080


@test
def a_9_16_box_follows_the_main_face_smoothly():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    path, a = walking()
    c = crops.default("9:16", 1920, 1080)
    c["path"] = reframe.make_path(a, c, 1920, 1080, 180)
    assert len(c["path"]) == 180
    xs = np.array([p[0] for p in c["path"]])
    inside, counted = 0, 0
    for i in range(180):
        f = main_face(a, i)
        if f is None:
            continue
        counted += 1
        inside += abs(f[0] - xs[i]) <= c["w"] / 2 * 0.8  # (well inside, not at the edge)
    assert counted > 100 and inside / counted >= 0.95, (inside, counted)
    assert xs[-1] - xs[0] > 0.3, "the box did not follow the walk"
    steps = np.abs(np.diff(xs))
    jerk = np.abs(np.diff(xs, 2))
    print(f"   largest move per frame {steps.max() * 1920:.1f} px; largest change of speed {jerk.max() * 1920:.2f} px")
    assert steps.max() * 1920 < 25 and jerk.max() * 1920 < 3, "jitter"
    assert ((xs >= c["w"] / 2 - 1e-6) & (xs <= 1 - c["w"] / 2 + 1e-6)).all()  # inside the picture


@test
def a_correction_moves_the_path_from_that_frame_on():
    path, a = walking()
    c = crops.default("9:16", 1920, 1080)
    auto = reframe.make_path(a, c, 1920, 1080, 180)
    fixed = reframe.make_path(a, c, 1920, 1080, 180, {"90": [auto[90][0] - 0.1, auto[90][1]]})
    assert fixed[:90] == auto[:90]
    assert abs(fixed[90][0] - (auto[90][0] - 0.1)) < 1e-4
    assert all(abs((fixed[i][0] - auto[i][0]) + 0.1) < 1e-4 or fixed[i][0] <= c["w"] / 2 + 1e-4 for i in range(90, 180))


@test
def a_reframed_export_keeps_every_face_redacted_where_it_shows():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from engine.video_io import ExportExtras
    from studio.export_queue import run_leak_check

    path, a = walking()
    s = core.Settings()
    c = crops.default("9:16", 1920, 1080)
    c.update(auto=True, path=reframe.make_path(a, c, 1920, 1080, 180), path_start=0)
    report = {}
    out = Path(tempfile.mkdtemp())
    assert core.render_video(path, out, a, s, {}, lambda m: None, lambda f: None, threading.Event(), report,
                             ExportExtras(crop=c))  # fmt: skip
    cap = cv2.VideoCapture(str(report["path"]))
    assert (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))) == crops.out_size(
        c, 1920, 1080
    )
    cap.release()
    report["analysis"] = a
    result = run_leak_check({"kind": "videos", "edits": {}, "crop": c}, report, s, lambda f: None, threading.Event())
    assert result is not None
    assert result["frames"] == 180 and not result["leaks"], result["leaks"][:3]


def app() -> Any:
    if "app" not in APP:
        from PySide6.QtCore import QMetaObject, QObject

        from studio.app import App

        x = App(["test"])
        x.studio.setPref("tutorial_seen", True)
        x.studio.setPref("advanced", True)
        x.studio.markWhatsNewSeen()
        QMetaObject.invokeMethod(cast(QObject, x.window.findChild(QObject, "whatsNew")), "close")
        APP["app"] = x
    return APP["app"]


def wait(cond, sec=60):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + sec
    while time.time() < end and not cond():
        QCoreApplication.processEvents()
        time.sleep(0.02)
    return cond()


@test
def reframe_in_the_app_with_a_correction_and_undo():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    path, _ = walking()
    x = app()
    w = x.workspace
    w.openFiles([str(path)])
    assert wait(lambda: w.loaded and not w.busy, 60)
    w.analyze()
    assert wait(lambda: w.analyzed and not w.busy, 240)
    w.setCropAspect("9:16")
    assert w.crop["canReframe"] is True
    w.setReframe(True)
    assert w.crop["auto"] is True and w.history[0]["label"] == "Crop: reframe automatically"
    w.seek(20, False)
    wait(lambda: w.frameIndex == 20, 10)
    x20 = w.crop["x"]
    w.seek(160, False)
    assert wait(lambda: w.frameIndex == 160 and w.crop["x"] > x20 + 0.2, 10), "the box did not follow the face"
    # A drag at this frame: a correction from here. While dragging only this frame's point moves at once (the full
    # path waits for a pause); the History step always keeps the exact path.
    w.setCrop({"x": w.crop["x"] - 0.05})
    assert w.crop_path_timer.isActive()
    w.commitCrop("move")
    assert not w.crop_path_timer.isActive()
    d = w.doc
    exact = reframe.make_path(w._analysis_current(), d.crop, d.width, d.height, d.total, d.crop.get("keys"))
    assert d.crop["path"] == exact and d.history[d.pos][1]["crop"]["path"] == exact
    assert w.crop["corrections"] == 1
    # A save, autosave or export in the middle of a drag takes the exact path too; cancelling the drag restores it
    stored = d.history[d.pos][1]["crop"]["path"]
    w.setCrop({"x": w.crop["x"] + 0.02})
    assert w.crop_path_timer.isActive()
    snap = w._snapshot(d)
    assert not w.crop_path_timer.isActive()
    assert snap["crop"]["path"] == reframe.make_path(
        w._analysis_current(), d.crop, d.width, d.height, d.total, d.crop.get("keys")
    )
    w.cancelCrop()
    assert d.crop["path"] == stored and w.crop["corrections"] == 1
    w.undo()
    assert w.crop["corrections"] == 0 and w.crop["auto"] is True
    w.setReframe(False)
    assert w.crop["auto"] is False and w.crop["set"] is True


@test
def backwards_play_skips_cut_frames_and_presses_again_run_one_chain():
    """J steps back through the kept frames only; pressing J again speeds up the one chain (never a second one)."""
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    path, _ = walking()
    x = app()
    w = x.workspace
    if w.doc is None or not w.doc.video:
        w.openFiles([str(path)])
        assert wait(lambda: w.loaded and not w.busy, 60)
    d = w.doc
    assert d is not None
    old_trim = d.trim
    d.trim = {"keep": [[0, 40], [100, 180]]}
    asked: list[int] = []

    def request(i):
        asked.append(i)
        d.index = i

    wait(lambda: False, 2)  # (frames still on their way from earlier seeks land first)
    w._request_frame = request  # (records each step; no decoding)
    try:
        d.index = 110
        w.shuttle(-1)
        w.shuttle(-1)  # 2x: steps of 2, still one chain
        wait(lambda: w.rate == 0.0, 10)
    finally:
        del w._request_frame
        d.trim = old_trim
    assert asked and asked[-1] == 0, asked
    assert not any(40 <= i < 100 for i in asked), asked
    steps = [a - b for a, b in zip(asked, asked[1:], strict=False)]
    assert all(s > 0 for s in steps), asked  # (two chains would step back and forth: 108, 109, 106, 107...)
    assert 39 in asked or 38 in asked, asked  # (the jump over the cut lands just before it)
    assert asked[:2] == [109, 107], asked  # (J again at once: 2x, steps of 2)


# ---------- guards: zero sizes, a box wider than the picture, bad style numbers (no change for valid input) ----------
def _face(x: float, y: float, w: float, h: float, id_: int = 1) -> Any:
    return SimpleNamespace(x=x, y=y, w=w, h=h, id=id_)


def _analysis(frames: list[list[Any]] | None = None) -> Any:
    faces = frames or []
    return SimpleNamespace(
        boxes_at=lambda i: faces[i] if i < len(faces) else [],
        tracks={},
        fps=30.0,
        scene_cuts=[],
    )


@test
def a_crop_or_picture_of_no_size_gives_a_sensible_result():
    assert crops.default("9:16", 1920, 0) == {"x": 0.5, "y": 0.5, "w": 1.0, "h": 1.0, "rotation": 0.0, "aspect": "free"}
    zero = {"x": 0.5, "y": 0.5, "w": 0.0, "h": 0.0, "rotation": 0.0, "aspect": "free"}
    out = crops.contain(zero, 1920, 1080)
    assert all(math.isfinite(out[k]) for k in ("x", "y", "w", "h")), out
    cover = crops.cover_in_crop(Cover(100, 100, 40, 40), zero, None, 1920, 1080)
    assert all(math.isfinite(v) for v in (cover.x, cover.y, cover.w, cover.h)), cover


@test
def a_crop_wider_than_the_picture_shrinks_without_dividing_by_zero():
    wide = {"x": 0.5, "y": 0.5, "w": 3.0, "h": 0.0, "rotation": 0.0, "aspect": "free"}
    out = crops.contain(wide, 1920, 1080)
    assert math.isfinite(out["w"]) and math.isfinite(out["h"]) and out["w"] <= 1.0, out


@test
def a_reframe_of_a_picture_of_no_size_holds_the_box():
    crop = {"x": 0.3, "y": 0.6, "w": 0.5, "h": 0.5, "rotation": 0.0, "aspect": "9:16"}
    with_face = _analysis([[_face(100, 100, 50, 50)]] * 3)
    for analysis in (None, with_face):
        path = reframe.make_path(analysis, crop, 0, 0, 3)
        assert path == [[0.3, 0.6]] * 3, path


@test
def a_reframe_box_wider_than_the_picture_is_centred_not_pushed_outside():
    wide = {"x": 0.5, "y": 0.5, "w": 1.6, "h": 0.5, "rotation": 0.0, "aspect": "free"}
    path = reframe.make_path(_analysis(), wide, 1920, 1080, 4)
    assert path == [[0.5, 0.5]] * 4, path


@test
def a_caption_box_nudged_or_resized_from_no_size_does_not_crash():
    moved = caption_box.nudge(caption_box.Box(0.5, 0.5, 0.8, 0.0, 0.0), 1, 1, 0, 0)
    assert 0 <= moved.x <= 1 and 0 <= moved.y <= 1, moved
    grown, ts = caption_box.resize(caption_box.Box(0.5, 0.5, 0.0, 0.0, 0.0), 0.1, 0.0, 0.1, True, 0.0)
    assert grown.w >= caption_box.MIN_W and math.isfinite(ts) and ts > 0, (grown, ts)


@test
def a_caption_box_scaled_in_proportion_keeps_its_numbers():
    grown, ts = caption_box.resize(caption_box.Box(0.5, 0.5, 0.4, 0.0, 0.0), 0.1, 0.0, 0.1, True, 1.0)
    assert abs(grown.w - 0.5) < 1e-9 and abs(ts - 1.25) < 1e-9, (grown, ts)


@test
def a_style_file_with_nan_or_infinity_keeps_the_defaults():
    base = caption_style.CaptionStyle()
    style, notes = caption_style.from_dict(
        {"size": math.nan, "shadow": math.inf, "weight": -math.inf, "opacity": math.nan}
    )
    assert (style.size, style.shadow, style.weight, style.opacity) == (
        base.size,
        base.shadow,
        base.weight,
        base.opacity,
    )
    assert len(notes) == 4, notes


@test
def a_style_file_with_a_huge_number_keeps_the_default():
    base = caption_style.CaptionStyle()
    style, _ = caption_style.from_dict({"shadow": 10**400})
    assert style.shadow == base.shadow, style.shadow


@test
def a_style_file_number_outside_the_slider_range_is_brought_to_the_limit():
    style, _ = caption_style.from_dict(
        {"size": 5.0, "shadow": 1000, "weight": 50, "letter_spacing": -99, "opacity": 2, "box_padding": 900, "speed": 0}
    )
    assert style.size == 0.12 and style.shadow == 30.0 and style.weight == 100, style
    assert style.letter_spacing == -2.0 and style.opacity == 1.0 and style.box_padding == 40.0, style
    assert style.speed == 0.25, style
    style, _ = caption_style.from_dict({"weight": 700.9})
    assert style.weight == 700, style.weight


@test
def an_unknown_highlight_becomes_none():
    assert caption_style.from_dict({"highlight": "sparkle"})[0].highlight == "none"
    assert caption_style.from_dict({"highlight": "box"})[0].highlight == "box"


@test
def every_built_in_preset_comes_back_from_a_style_file_unchanged():
    for p in caption_style.PRESETS:
        back, notes = caption_style.from_dict(asdict(p))
        assert asdict(back) == asdict(p) and notes == [], p.name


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
    hard_exit(1 if failed else 0)
