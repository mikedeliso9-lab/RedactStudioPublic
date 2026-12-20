"""Golden comparison for everything that DRAWS a redacted picture: the workspace preview (photos and videos, every
style, Hardened, areas, captions with effects, a scaled-down 2.4K video and a portrait video), playback (Player) and
the video export's frames (before encoding). Written as hashes, so a change to the render path can be proved to
change nothing. Synthetic media only; runs offscreen.

Run:  python tools/golden_render.py write <file.json>   then, after the change:   python tools/golden_render.py check
<file.json>   (check prints every picture that differs, and how much)
"""

import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("REDACTSTUDIO_SOUND", "null")  # tools play videos silently (studio/playback.py)
os.environ.pop("REDACTSTUDIO_DEV", None)
os.environ["REDACTSTUDIO_ANIMATIONS"] = "0"
DATA_DIR = tempfile.mkdtemp(prefix="rs_golden_render_")  # this run's app data: removed at the end (see __main__)
os.environ["REDACTSTUDIO_DATA"] = DATA_DIR

import cv2  # noqa: E402
import make_test_media as media  # noqa: E402
import numpy as np  # noqa: E402
from hard_exit import hard_exit  # noqa: E402

import core  # noqa: E402
from engine import areas, caption_style  # noqa: E402
from engine import captions as cap  # noqa: E402

PICTURES = {}  # name -> picture (kept for the report of a check)


def h(img):
    img = np.ascontiguousarray(img)
    return hashlib.sha256(img.tobytes() + str(img.shape).encode()).hexdigest()[:16]


def as_array(image):
    """A QImage (any format) as a BGR array."""
    from PySide6.QtGui import QImage

    image = image.convertToFormat(QImage.Format.Format_BGR888)
    w, hgt = image.width(), image.height()
    data = np.frombuffer(image.constBits(), np.uint8).reshape(hgt, image.bytesPerLine())
    return data[:, : w * 3].reshape(hgt, w, 3).copy()


def wait(cond, sec=120):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + sec
    while time.time() < end and not cond():
        QCoreApplication.processEvents()
        time.sleep(0.01)
    return cond()


def fresh_noise(seed):
    from engine import redaction

    redaction.NOISE_PATTERNS.clear()
    core.HARDEN_RNG = np.random.default_rng(seed)


def words_for(seconds):
    out, t = [], 0.1
    text = "Meet Anna at the north gate tomorrow morning and bring the blue folder please".split()
    while t < seconds - 0.4:
        for word in text:
            if t >= seconds - 0.4:
                break
            out.append(cap.Word(" " + word, t, t + 0.25))
            t += 0.3
    return out


FX = caption_style.preset("fx", outline=4.0, shadow=8.0, glow=10.0, extrude=4.0, box="rounded",
                          gradient=["#ff5f6d", "#ffc371"], highlight="color")  # fmt: skip


def shown(a, before):
    """Wait for a new picture on screen; returns it as an array."""
    ws = a.workspace
    wait(lambda: ws.view.serial > before and not ws.busy, 60)
    time.sleep(0.05)
    with ws.view.lock:
        image = ws.view.image
    return as_array(image)


def results() -> dict[str, Any]:
    work = Path(tempfile.mkdtemp(prefix="rs_golden_media_"))  # this run's media: removed at the end, pass or fail
    try:
        return compute(work)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def compute(work: Path) -> dict[str, Any]:
    from studio import paths
    from studio.app import App
    from studio.captions_ctl import CapDoc

    out: dict[str, Any] = {}
    # One render back end for the whole run: the processor. Settings > Graphics card "auto" would measure the
    # card in the background at start and switch to it mid-run (its pictures differ by 1 level): set before the app.
    paths.save_prefs({"gpu": "off"})
    a = App(["golden"])
    a.studio.setPref("tutorial_seen", True)
    a.studio.setPref("advanced", True)
    a.studio.markWhatsNewSeen()
    ws: Any = a.workspace  # (its properties are QML-driven: pyright sees them as Property objects)
    # The Video lane's thumbnails are drawn on their own thread (workspace.thumb_maker) and draw the same random
    # Hardened noise from the same generator (core.HARDEN_RNG) as the preview: they interleave with the preview's
    # draws, so the noise of a picture depended on timing. They are not compared here, so they are not made.
    ws.thumb_maker.submit = lambda fn: None

    # ---------- a photo: every style, Hardened on and off, with two areas ----------
    photo = work / "photo.png"
    core.imwrite(photo, media.photo())
    ws.openFiles([str(photo)])
    wait(lambda: ws.doc is not None and ws.doc.loaded and ws.view.serial > 0)
    d = ws.doc
    d.area_list().extend([areas.new_area(1, 0.2, 0.25, 0.15, 0.2, "oval", 20),
                          areas.new_area(2, 0.8, 0.75, 0.2, 0.15, "rect", -30)])  # fmt: skip
    d.areas[1]["corner"] = 0.25
    for style in core.STYLES:
        for hardened in (False, True):
            d.s["style"], d.s["hardened"] = style, hardened
            fresh_noise(5)
            before = ws.view.serial
            ws.render()
            pic = shown(a, before)
            name = f"photo preview {style} hardened={hardened}"
            out[name], PICTURES[name] = h(pic), pic
    core.HARDEN_RNG = None
    ws.closeCurrent()

    # ---------- videos: landscape, 2.4K (shown scaled down), portrait ----------
    for label, (vw, vh) in (("wide", (1280, 720)), ("2.4K", (2400, 1350)), ("portrait", (720, 1280))):
        path = work / f"{label}.mp4"
        media.make_video(path, vw, vh, fps=30, seconds=2)
        ws.openFiles([str(path)])
        wait(lambda: ws.doc is not None and ws.doc.loaded)
        d = ws.doc
        d.s["style"], d.s["hardened"] = "blur", True
        ws.start_analysis(d)
        wait(lambda d=d: d.analysis is not None, 300)
        wait(lambda: a.studio.screen == "workspace")
        d.area_list().extend([areas.new_area(1, 0.3, 0.3, 0.2, 0.25, "oval", 25, 0, 50),
                              areas.new_area(2, 0.7, 0.6, 0.25, 0.2, "rect", -35, 10, 59)])  # fmt: skip
        d.area_list()[0]["keys"] = {
            12: [0.4, 0.35, 0.2, 0.25, 160.0],
            "30": [0.5, 0.4, 0.25, 0.2, -170.0],
        }  # corrections
        first = min(d.analysis.tracks)
        d.edits[first] = [(20, 35, False)]  # one face shown for a while
        words = words_for(d.total / d.fps)
        words[1].redacted = True
        c = CapDoc(words=words, language="en", captions=cap.build_captions(words), style=FX)
        d.cap = c
        a.captions._doc_changed()
        # A video bigger than 1080p gets a proxy (720p copy) made in the background; while it is being made, the
        # picture of a frame comes from the proxy only once that chunk of frames is ready. Wait until it is done, so
        # every picture below comes from the same source in every run.
        if ws.proxies.wanted(d):
            assert wait(lambda d=d: ws.proxies.progress(d) >= 1.0, 300), "the proxy was not made in time"
        frames = list(range(0, d.total, max(1, d.total // 12)))
        for style in core.STYLES:
            d.s["style"] = style
            for i in frames:
                fresh_noise(9)
                before = ws.view.serial
                ws._request_frame(i)
                pic = shown(a, before)
                name = f"{label} preview {style} frame {i}"
                out[name], PICTURES[name] = h(pic), pic
        d.s["style"] = "pixelate"

        # Playback (the Player), slowly so that no frame is skipped
        from studio.video import Player
        from studio.workspace import VIDEO_SIDE, to_core

        got = {}
        fresh_noise(13)
        live = {"s": to_core(d.s), "edits": d.edits, "reveal": False, "captions": a.captions.overlay(d)}
        done = threading.Event()
        Player(d.path, d.analysis, 0, 0.25, VIDEO_SIDE, lambda live=live: live,
               lambda i, p, r, n, got=got: got.setdefault(i, as_array(p)), lambda *x, done=done: done.set())  # fmt: skip
        wait(done.is_set, 120)
        for i in frames:
            if i in got:
                name = f"{label} playback frame {i}"
                out[name], PICTURES[name] = h(got[i]), got[i]

        # The export's frames, before encoding (the queue's pieces: captions snapshot + render_video)
        from studio.captions_export import CaptionExport

        job = ws._job_for(d)
        exported = []

        class Recorder:
            def __init__(self, *args):
                pass

            def isOpened(self):
                return True

            def write(self, frame, exported=exported):
                exported.append(frame.copy())

            def release(self, seconds=0.0):
                return True

            def abort(self):
                pass

        real = cv2.VideoWriter
        import engine.video_io as vio

        fresh_noise(13)
        extras = CaptionExport(job["captions"], path).extras()
        real_pipe = vio._PipeWriter
        vio._PipeWriter = Recorder  # pyright: ignore[reportAttributeAccessIssue]  (the frames FFmpeg would get)
        vio.cv2.VideoWriter = Recorder
        vio.cv2.VideoWriter.fourcc = real.fourcc  # pyright: ignore[reportAttributeAccessIssue]  (the stand-in class borrows cv2's fourcc)
        old_audio = vio.add_audio
        vio.add_audio = lambda *args, **kw: None
        try:
            core.render_video(path, work / "out", job["analysis"], job["settings"], job["edits"], lambda m: None,
                              lambda f: None, threading.Event(), None, extras)  # fmt: skip
        finally:
            vio.cv2.VideoWriter = real
            vio._PipeWriter = real_pipe
            vio.add_audio = old_audio
        for i in frames:
            if i < len(exported):
                name = f"{label} export frame {i}"
                out[name], PICTURES[name] = h(exported[i]), exported[i]
        core.HARDEN_RNG = None
        ws.closeCurrent()
    a.shutdown()
    return out


def main():
    if len(sys.argv) < 3 or sys.argv[1] not in ("write", "check"):
        print(__doc__)
        return 2
    target = Path(sys.argv[2])
    got = results()
    if sys.argv[1] == "write":
        target.write_text(json.dumps(got, indent=1, sort_keys=True))
        keep = target.with_suffix(".npz")
        np.savez_compressed(keep, **{k.replace(" ", "_"): v for k, v in PICTURES.items()})
        print(f"wrote {len(got)} pictures to {target} (and the pictures to {keep.name})")
        return 0
    want = json.loads(target.read_text())
    keep = target.with_suffix(".npz")
    old = np.load(keep) if keep.exists() else None
    bad = 0
    played = [k for k in want if "playback" in k and k in got]
    if len(played) < 6:
        print(f"only {len(played)} playback frames in both runs")
        bad += 1
    for k in sorted(set(want) | set(got)):
        if want.get(k) == got.get(k):
            continue
        if "playback" in k and (k not in want or k not in got):
            continue  # playback skips late frames: which ones depends on timing
        bad += 1
        more = ""
        key = k.replace(" ", "_")
        if old is not None and key in old.files and k in PICTURES and old[key].shape == PICTURES[k].shape:
            diff = np.abs(old[key].astype(int) - PICTURES[k].astype(int))
            more = f": {int((diff.max(axis=2) > 0).sum())} pixels differ, at most {int(diff.max())} levels"
        print(f"DIFFERENT  {k}{more}" if k in want and k in got else f"MISSING  {k}")
    print(f"{len(want)} pictures, {bad} different")
    return 1 if bad else 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        shutil.rmtree(DATA_DIR, ignore_errors=True)  # (the hard exit below skips atexit, so this runs first)
    hard_exit(code)
