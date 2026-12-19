"""The export queue's thumbnail (studio/export_queue.py redacted_thumb) is made by the ONE render path: the same faces,
drawn areas, crop and (for videos) analysis as the export, never the original. Synthetic media only.

Run:  .venv/Scripts/python -m pytest tests/test_queue_thumb.py -q
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("REDACTSTUDIO_DEV", None)
os.environ["REDACTSTUDIO_ANIMATIONS"] = "0"
os.environ["REDACTSTUDIO_DATA"] = tempfile.mkdtemp(prefix="rs_test_queue_thumb_")  # never the user's real folders

import cv2  # noqa: E402
import make_test_media as media  # noqa: E402
import numpy as np  # noqa: E402

import core  # noqa: E402
from engine import crop as crops  # noqa: E402
from engine import render  # noqa: E402
from engine.areas import new_area  # noqa: E402
from engine.common import imwrite  # noqa: E402
from studio.export_queue import redacted_thumb  # noqa: E402

TW, TH = 160, 100


def workdir() -> Path:
    return Path(tempfile.mkdtemp(prefix="rs_queue_thumb_"))


def centre_cut(picture: np.ndarray) -> np.ndarray:
    """The same final step as the thumbnail: fill 160 x 100, cut the middle."""
    h, w = picture.shape[:2]
    f = max(TW / w, TH / h)
    small = cv2.resize(picture, (max(TW, round(w * f)), max(TH, round(h * f))), interpolation=cv2.INTER_AREA)
    h, w = small.shape[:2]
    return np.ascontiguousarray(small[(h - TH) // 2 : (h - TH) // 2 + TH, (w - TW) // 2 : (w - TW) // 2 + TW])


def reset_noise() -> None:
    core.HARDEN_RNG = np.random.default_rng(20261112)  # the same "random" noise every time


def test_photo_with_a_drawn_face_is_the_render_path_picture_and_hides_the_face():
    path = workdir() / "faces.png"
    img_full = media.photo(1920, 1200)
    imwrite(path, img_full)
    s = core.Settings()

    reset_noise()
    thumb = redacted_thumb(path, "photos", s)
    assert thumb is not None
    assert thumb.shape == (TH, TW, 3)

    # the reference: the render path, step by step, as the export builds it (full-size detection, small render)
    loaded, _ = core.load_photo(path)
    assert loaded is not None
    img = loaded
    h, w = img.shape[:2]
    k = min(1.0, 960 / max(h, w))
    faces = core.faces_to_blur(core.detect_faces(img, core.make_detector(s), s), s, None)
    assert faces, "the drawn faces should be found"
    scene = render.Scene(s, boxes=faces, areas=None, size=(w, h))
    reset_noise()
    reference = centre_cut(render.render(img, scene, scale=k).picture)
    diff = np.abs(thumb.astype(int) - reference.astype(int)).max()
    assert diff <= 1, f"thumbnail differs from the render path by {diff}"

    # the face region differs from the original's (the first face is at (520, 520) of 1920 x 1200)
    plain = centre_cut(render.render(img, render.Scene(s, size=(w, h)), scale=k).picture)
    region = (slice(35, 55), slice(30, 58))
    gap = np.abs(thumb[region].astype(int) - plain[region].astype(int)).mean()
    assert gap > 5, f"the face is not hidden in the thumbnail (mean change {gap:.1f})"


def test_an_area_drawn_by_hand_is_hidden_in_the_thumbnail():
    # big random blocks (40 px): they stay sharp in the thumbnail, so a blur over the area shows as a change
    rng = np.random.default_rng(7)
    path = workdir() / "blocks.png"
    blocks = rng.integers(0, 256, (20, 30, 3), dtype=np.uint8)
    picture = np.repeat(np.repeat(blocks, 40, axis=0), 40, axis=1)
    imwrite(path, picture)
    s = core.Settings()
    area = new_area(1, 0.5, 0.5, 0.4, 0.4, shape="rect")
    override = {"on": [], "off": [], "manual": [], "areas": [area]}  # (the face choices, empty, and the area)

    reset_noise()
    thumb = redacted_thumb(path, "photos", s, override)
    assert thumb is not None, "an area alone must still give a thumbnail"
    assert thumb.shape == (TH, TW, 3)

    plain = redacted_thumb(path, "photos", s, None)
    assert plain is not None
    middle = (slice(40, 60), slice(60, 100))
    gap = np.abs(thumb[middle].astype(int) - plain[middle].astype(int)).mean()
    assert gap > 20, f"the drawn area is not in the thumbnail (mean change {gap:.1f})"


def test_a_crop_shows_only_what_is_inside_the_box():
    # left: red, right: green, middle: grey (BGR). A 9:16 box in the middle keeps only the grey.
    h, w = 1080, 1920
    picture = np.full((h, w, 3), (128, 128, 128), np.uint8)
    picture[:, : int(w * 0.3)] = (0, 0, 255)
    picture[:, int(w * 0.7) :] = (0, 255, 0)
    path = workdir() / "bands.png"
    imwrite(path, picture)
    s = core.Settings()
    box = crops.default("9:16", w, h)
    assert crops.is_set(box)

    cropped = redacted_thumb(path, "photos", s, None, crop=box)
    assert cropped is not None and cropped.shape == (TH, TW, 3)
    red = np.all(np.abs(cropped.astype(int) - (0, 0, 255)) < 40, axis=2)
    green = np.all(np.abs(cropped.astype(int) - (0, 255, 0)) < 40, axis=2)
    assert not red.any() and not green.any(), "pixels from outside the crop box reached the thumbnail"

    # control: without the crop, the outside colours are there
    whole = redacted_thumb(path, "photos", s, None)
    assert whole is not None
    assert np.all(np.abs(whole.astype(int) - (0, 0, 255)) < 40, axis=2).any()


def test_a_video_needs_its_analysis_and_then_gives_a_thumbnail():
    folder = workdir()
    path = folder / "walk.mp4"
    media.make_video(path, w=640, h=360, fps=30, seconds=2)
    if not path.exists():
        path = path.with_suffix(".avi")
    assert path.exists()
    s = core.Settings()

    assert redacted_thumb(path, "videos", s, analysis=None) is None, "no analysis: no picture (never the original)"

    analysis = core.analyze_video(path, s, lambda f: None, threading.Event())
    assert analysis is not None
    thumb = redacted_thumb(path, "videos", s, analysis=analysis, edits=None, trim=None)
    assert thumb is not None and thumb.shape == (TH, TW, 3)


def test_a_trimmed_video_thumbnail_is_a_kept_frame_like_the_export():
    # frame i is flat grey, 20 + 3 * i (no faces): the thumbnail's brightness names the frame it was made from
    folder = workdir()
    path = folder / "ramp.avi"
    w, h, n = 320, 240, 60
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"MJPG"), 30, (w, h))
    for i in range(n):
        writer.write(np.full((h, w, 3), 20 + 3 * i, np.uint8))
    writer.release()
    s = core.Settings()
    analysis = core.analyze_video(path, s, lambda f: None, threading.Event())
    assert analysis is not None and analysis.covers(0)

    # frames 0 to 9 are cut: the edited video is frames 10 to 59 (50 frames), one third in is edited frame 16.67,
    # which is source frame 26 (brightness 98)
    keep = [[10, 60]]
    thumb = redacted_thumb(path, "videos", s, analysis=analysis, edits=None, trim=keep)
    assert thumb is not None
    assert abs(float(thumb.mean()) - 98) < 3, f"the thumbnail is not a kept frame (brightness {thumb.mean():.1f})"

    # the model's dict form gives the same picture as the queue's list form
    as_dict = redacted_thumb(path, "videos", s, analysis=analysis, edits=None, trim={"keep": keep})
    assert as_dict is not None and np.array_equal(thumb, as_dict)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
