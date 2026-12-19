"""Crop and aspect (1.3 Part B, item 5): the box's maths (pixels and redactions move together, also turned), it stays
inside the picture, photos and videos are saved at the box's size, a face cut by the box's edge stays redacted where
it shows (the leak check, every frame), and the app (Crop tool, aspect, undo, Preview shows the cut picture).
Synthetic media only.

Run:  .venv\\Scripts\\python tests/test_crop.py [words in test names]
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
os.environ.setdefault("REDACTSTUDIO_SOUND", "null")
os.environ["REDACTSTUDIO_DATA"] = tempfile.mkdtemp(prefix="rs_test_crop_")  # never the user's real folders

import cv2  # noqa: E402
import make_test_media  # noqa: E402
import numpy as np  # noqa: E402

import core  # noqa: E402
from engine import crop as crops  # noqa: E402
from engine.redaction import Cover  # noqa: E402

tests = []
MEDIA = Path(tempfile.mkdtemp(prefix="rs_crop_media_"))
APP = {}


def test(fn):
    tests.append(fn)
    return fn


@test
def pixels_and_redactions_move_into_the_box_together():
    img = np.zeros((400, 600, 3), np.uint8)
    cv2.circle(img, (400, 150), 20, (255, 255, 255), -1)
    for deg in (0, 30, -45):
        c = {"x": 0.6, "y": 0.4, "w": 0.5, "h": 0.5, "rotation": deg}
        out = crops.cut(img, c, None, 600, 400)
        assert out.shape == (200, 300, 3)
        ys, xs = np.where(out[..., 0] > 128)
        cov = crops.cover_in_crop(Cover(380, 130, 40, 40), c, None, 600, 400)
        assert abs(xs.mean() - (cov.x + cov.w / 2)) < 1.0 and abs(ys.mean() - (cov.y + cov.h / 2)) < 1.0, deg
        assert abs(cov.angle + deg) < 1e-9
    # Kept inside the picture (moved, then made smaller), every shape the right size
    inside = crops.contain({"x": 0.95, "y": 0.5, "w": 0.5, "h": 0.5, "rotation": 30}, 600, 400)
    for x, y in crops.corners(inside["x"], inside["y"], inside["w"], inside["h"], 30, 600, 400):
        assert -0.6 <= x <= 600.6 and -0.6 <= y <= 400.6, (x, y)
    for aspect, ratio in crops.ASPECTS.items():
        c = crops.default(aspect, 1920, 1080)
        w, h = crops.out_size(c, 1920, 1080)
        assert abs(w / h - ratio) < 0.01 and w % 2 == 0 and h % 2 == 0 and w <= 1920 and h <= 1080, aspect


@test
def a_cropped_photo_is_saved_at_the_box_size_and_a_face_cut_by_the_edge_stays_redacted():
    photo = make_test_media.photo()  # 1920 x 1200, drawn faces
    path = MEDIA / "faces.jpg"
    cv2.imwrite(str(path), photo)
    s = core.Settings()
    faces = core.detect_faces(photo, core.make_detector(s), s)
    fx, fy, fw, fh = faces[0][:4]
    # A box whose left edge cuts the first face through its middle
    w, h = 0.4, 0.5
    c = {"x": (fx + fw / 2) / 1920 + w / 2, "y": (fy + fh / 2) / 1200, "w": w, "h": h, "rotation": 0.0}
    c = crops.contain(c, 1920, 1200)
    out = Path(tempfile.mkdtemp())
    report = {}
    core.process_image(path, out, core.make_detector(s), s, report=report, crop=c)
    saved = cast(np.ndarray, core.imread(report["path"]))
    assert (saved.shape[1], saved.shape[0]) == crops.out_size(c, 1920, 1200, even=False) or saved.shape[:2] == (
        round(c["h"] * 1200),
        round(c["w"] * 1920),
    ), saved.shape
    plain = crops.cut(photo, c, None, 1920, 1200)
    assert plain.shape == saved.shape
    # The half face at the left edge is redacted (differs from the plain cut there)
    cov = crops.cover_in_crop(Cover(fx, fy, fw, fh), c, None, 1920, 1200)
    x0, x1 = 0, max(2, int(cov.x + cov.w))
    y0, y1 = max(0, int(cov.y + cov.h * 0.3)), int(cov.y + cov.h * 0.7)
    diff = np.abs(saved[y0:y1, x0:x1].astype(int) - plain[y0:y1, x0:x1]).mean()
    assert diff > 8, f"the cut face was not redacted ({diff:.1f})"
    # The leak check, with what was hidden moved into the box, finds nothing
    from studio.export_queue import run_leak_check

    result = cast(
        dict[str, Any], run_leak_check({"kind": "photos", "override": None, "crop": c}, report, s, None, None)
    )
    assert not result["leaks"], result["leaks"]


@test
def a_cropped_video_is_saved_at_the_box_size_and_passes_the_leak_check_on_every_frame():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from engine.video_io import ExportExtras
    from studio.export_queue import run_leak_check

    path = MEDIA / "walk.mp4"
    make_test_media.make_video(path, w=960, h=540, seconds=4)
    s = core.Settings()
    analysis: Any = core.analyze_video(path, s, lambda f: None, threading.Event())
    c = crops.default("9:16", 960, 540)
    c["x"] = 0.4
    c = crops.contain(c, 960, 540)
    report = {}
    out = Path(tempfile.mkdtemp())
    assert core.render_video(path, out, analysis, s, {}, lambda m: None, lambda f: None, threading.Event(), report,
                             ExportExtras(crop=c))  # fmt: skip
    cap = cv2.VideoCapture(str(report["path"]))
    size = (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
    cap.release()
    assert size == crops.out_size(c, 960, 540), size
    report["analysis"] = analysis
    result = cast(
        dict[str, Any],
        run_leak_check({"kind": "videos", "edits": {}, "crop": c}, report, s, lambda f: None, threading.Event()),
    )
    assert result["frames"] == 120 and not result["leaks"], (result["frames"], result["leaks"][:3])


def app() -> Any:
    if "app" not in APP:
        from PySide6.QtCore import QMetaObject, QObject

        from studio.app import App

        a = App(["test"])
        a.studio.setPref("tutorial_seen", True)
        a.studio.setPref("advanced", True)
        a.studio.markWhatsNewSeen()
        QMetaObject.invokeMethod(cast(QObject, a.window.findChild(QObject, "whatsNew")), "close")
        APP["app"] = a
    return APP["app"]


def wait(cond, sec: float = 60):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + sec
    while time.time() < end and not cond():
        QCoreApplication.processEvents()
        time.sleep(0.02)
    return cond()


@test
def the_app_crops_with_an_aspect_undo_and_preview_shows_the_cut_picture():
    a = app()
    w: Any = a.workspace
    path = MEDIA / "photo.jpg"
    cv2.imwrite(str(path), make_test_media.photo())
    w.openFiles([str(path)])
    assert wait(lambda: w.loaded and not w.busy and w.view is not None and w.view.serial > 0, 60)
    assert w.crop["set"] is False
    w.setCropAspect("1:1")
    c = w.crop
    assert c["set"] and c["aspect"] == "1:1" and c["outW"] == c["outH"] == 1200, c
    assert w.history[0]["label"] == "Crop: aspect"
    # Preview shows the cut picture: square
    before = w.view.serial
    w.previewOn = True
    assert wait(lambda: w.view.serial > before, 20)
    wait(lambda: False, 0.5)
    img = w.view.image if hasattr(w.view, "image") else None
    if img is not None:
        assert abs(img.width() - img.height()) <= 2, (img.width(), img.height())
    w.previewOn = False
    # A drag the system takes away (cancelled) puts the box back, with no History step
    steps, kept = len(w.history), dict(w.crop)
    w.setCrop({"w": 0.2})
    assert w.crop["outW"] != kept["outW"]
    w.cancelCrop()
    assert w.crop["outW"] == kept["outW"] and len(w.history) == steps, (w.crop, kept)
    # A live drag keeps the shape, and is one History step when let go
    w.setCrop({"w": 0.3})
    w.commitCrop("size")
    c = w.crop
    assert abs(c["outW"] - c["outH"]) <= 2 and w.history[0]["label"] == "Crop: size", c
    w.undo()
    w.undo()
    assert w.crop["set"] is False
    w.redo()
    assert w.crop["set"] is True
    # The export is the box
    w.exportCurrent()
    assert wait(lambda: a.queue._model.rows and a.queue._model.rows[-1]["status"] in ("done", "failed"), 120)
    row = a.queue._model.rows[-1]
    assert row["status"] == "done" and row["receipt"]["checkPassed"], row["receipt"]
    saved = cast(np.ndarray, core.imread(row["receipt"]["outPath"]))
    assert saved.shape[:2] == (1200, 1200), saved.shape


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
