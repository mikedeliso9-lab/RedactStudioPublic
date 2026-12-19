"""The timeline's pictures and sound (1.3 Part B, item 7): the Video lane's small pictures are REDACTED (made by the one
render path, never the original), and the Sound lane follows the sound (loud where it is loud, flat where silent).
Synthetic media only.

Run:  .venv\\Scripts\\python tests/test_timeline_media.py [words in test names]
"""

import os
import subprocess
import sys
import tempfile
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
os.environ["REDACTSTUDIO_DATA"] = tempfile.mkdtemp(prefix="rs_test_tlm_")  # never the user's real folders

import cv2  # noqa: E402
import make_test_media  # noqa: E402
import numpy as np  # noqa: E402

from engine.common import find_ffmpeg  # noqa: E402

tests = []
MEDIA = Path(tempfile.mkdtemp(prefix="rs_tlm_media_"))
APP = {}


def test(fn):
    tests.append(fn)
    return fn


def clip():
    """4 s of drawn faces; a tone for the first 2 s, then silence."""
    path = MEDIA / "half_sound.mp4"
    if not path.exists():
        walk = MEDIA / "walk.mp4"
        make_test_media.make_video(walk, w=960, h=540, seconds=4)
        subprocess.run([cast(str, find_ffmpeg()), "-v", "error", "-y", "-i", str(walk), "-f", "lavfi", "-i",
                        "sine=frequency=440:duration=2", "-filter_complex", "[1:a]apad=whole_dur=4[a]", "-map", "0:v",
                        "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-shortest", str(path)], check=True)  # fmt: skip
    return path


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


def wait(cond, sec=60):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + sec
    while time.time() < end and not cond():
        QCoreApplication.processEvents()
        time.sleep(0.02)
    return cond()


def qimage_bgr(img):
    from PySide6.QtGui import QImage

    img = img.convertToFormat(QImage.Format.Format_RGB888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    arr = np.frombuffer(img.constBits(), np.uint8).reshape(h, bpl)[:, : w * 3].reshape(h, w, 3)
    return arr[..., ::-1].copy()


@test
def the_video_lane_pictures_are_redacted_and_the_sound_lane_follows_the_sound():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    a = app()
    w: Any = a.workspace
    w.openFiles([str(clip())])
    assert wait(lambda: w.loaded and not w.busy, 60)
    w.analyze()
    assert wait(lambda: w.analyzed and not w.busy, 240)
    d = w.doc
    # The Sound lane: loud in the first half, flat in the second
    assert wait(lambda: len(w.waveform) > 0, 30)
    wave = np.array(w.waveform)
    half = len(wave) // 2
    assert abs(len(wave) - 4 * w.waveRate) <= w.waveRate // 2, len(wave)
    assert wave[5 : half - 5].mean() > 0.5 and wave[half + 5 :].max() < 0.05, (wave[:half].mean(), wave[half:].max())
    # The Video lane: each picture is the frame REDACTED (the one render path), never the original
    frames = [10, 30, 50]  # (the drawn face walks off this small clip after about frame 70)
    w.requestTimelineThumbs(frames, 36)
    assert wait(lambda: [t["frame"] for t in w.timelineThumbs] == frames, 30), w.timelineThumbs
    analysis = d.analysis
    cap = cv2.VideoCapture(str(d.path))
    for n, f in enumerate(frames):
        key = w.timelineThumbs[n]["url"].split("image://thumbs/")[1]
        thumb = qimage_bgr(a.thumbs.requestImage(key, None, None))
        cap.set(cv2.CAP_PROP_POS_FRAMES, f)
        ok, original = cap.read()
        assert ok
        k = thumb.shape[0] / original.shape[0]
        plain = cv2.resize(original, (thumb.shape[1], thumb.shape[0]), interpolation=cv2.INTER_AREA)
        faces = analysis.boxes_at(f)
        assert faces, f"no face at frame {f}"
        p = max(faces, key=lambda q: q.w * q.h)
        c: Any = type("Box", (), {"x": p.x * k, "y": p.y * k, "w": p.w * k, "h": p.h * k})
        x0, y0 = max(0, int(c.x + c.w * 0.3)), max(0, int(c.y + c.h * 0.3))
        x1, y1 = int(c.x + c.w * 0.7), int(c.y + c.h * 0.7)
        face_thumb = thumb[y0:y1, x0:x1].astype(int)
        assert np.abs(face_thumb - plain[y0:y1, x0:x1]).mean() > 6, f"frame {f}: the lane shows the original face"
    cap.release()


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
