"""Tests for THE render path (engine/render.py): the workspace preview equals the export at 30 random times (every
style, Hardened on and off, turned areas with their own style, burned-in captions with every effect and animation),
and the CPU and GPU back ends (each GPU here, through OpenCL) redact exactly the same pixels. Synthetic media only.

Run:  .venv\\Scripts\\python tests/test_render.py [words in test names]
"""

import json
import os
import subprocess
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
os.environ["REDACTSTUDIO_ANIMATIONS"] = "1"  # the preview animates captions like the export
DATA = tempfile.mkdtemp(prefix="rs_test_render_")
os.environ["REDACTSTUDIO_DATA"] = DATA

import cv2  # noqa: E402
import make_test_media  # noqa: E402
import numpy as np  # noqa: E402

import core  # noqa: E402
from engine import areas, caption_style, project, render  # noqa: E402
from engine import captions as cap  # noqa: E402

tests = []
STATE = {}
TIMES = 30
STYLES = [(style, hardened) for style in core.STYLES for hardened in (False, True)]


def test(fn):
    tests.append(fn)
    return fn


FX = dict(outline=4.0, shadow=8.0, glow=10.0, extrude=4.0, box="rounded", gradient=["#ff5f6d", "#ffc371"],
          highlight="color", animation="pop_word")  # fmt: skip


def words_for(seconds):
    text = "Meet Anna at the north gate tomorrow morning and bring the blue folder please".split()
    out, t = [], 0.1
    while t < seconds - 0.4:
        for word in text:
            if t >= seconds - 0.4:
                break
            out.append(cap.Word(" " + word, t, t + 0.25))
            t += 0.3
    return out


def material():
    """A 1280 x 720 synthetic video (shown at full size, so preview and export are the same size), its analysis, face
    choices with two turned areas (one with its own style) and captions with every effect."""
    if "video" not in STATE:
        work = Path(tempfile.mkdtemp(prefix="rs_render_media_", dir=DATA))
        path = work / "walk.mp4"
        make_test_media.make_video(path, 1280, 720, fps=30, seconds=3)
        a = core.analyze_video(path, core.Settings(), lambda f: None, threading.Event())
        assert a is not None  # (never stopped here: the edits below read it at once)
        oval = areas.new_area(1, 0.3, 0.3, 0.2, 0.25, "oval", 25, 0, 80)
        rect = areas.new_area(2, 0.72, 0.62, 0.22, 0.3, "rect", -35, 5, 89)
        rect["corner"] = 0.2
        rect["own"] = {"style": "pixelate", "hardened": True, "blur": 0.35}
        edits = {min(a.tracks): [(20, 40, False)], "areas": [oval, rect]}
        words = words_for(a.stop / a.fps)
        words[1].redacted = True
        rng = np.random.default_rng(2026)
        times = sorted(int(i) for i in rng.choice(np.arange(a.start, a.stop), TIMES, replace=False))
        STATE.update(video=path, analysis=a, edits=edits, words=words, times=times)
    return STATE


def psnr(a, b, mask=None):
    diff = a.astype(np.float64) - b.astype(np.float64)
    if mask is not None:
        diff = diff[mask]
    mse = float((diff**2).mean()) if diff.size else 0.0
    return float("inf") if mse == 0 else 10 * np.log10(255.0**2 / mse)


# ---------- preview = export ----------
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
        APP["app"] = a
    return APP["app"]


def wait(cond, sec: float = 120):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + sec
    while time.time() < end and not cond():
        QCoreApplication.processEvents()
        time.sleep(0.005)
    return cond()


def frames_of(path):
    capv, out = cv2.VideoCapture(str(path)), []
    while True:
        ok, f = capv.read()
        if not ok:
            break
        out.append(f)
    capv.release()
    return out


def export_frames(path, job):
    """The export's frames before encoding: the queue's own pieces (captions snapshot + render_video)."""
    import engine.video_io as vio
    from studio.captions_export import CaptionExport

    got = []

    class Recorder:
        fourcc = staticmethod(cv2.VideoWriter.fourcc)

        def __init__(self, *args):
            pass

        def isOpened(self):
            return True

        def write(self, frame):
            got.append(frame.copy())

        def release(self, *args):
            return True

        def abort(self):
            pass

    # (FFmpeg's pipe when FFmpeg is there, OpenCV's writer when not: both are recorded)
    real, pipe, audio = vio.cv2.VideoWriter, vio._PipeWriter, vio.add_audio
    vio.cv2.VideoWriter, vio.add_audio = Recorder, (lambda *args, **kw: None)
    vio._PipeWriter = Recorder  # pyright: ignore[reportAttributeAccessIssue]
    try:
        extras = CaptionExport(job["captions"], path).extras() if job["captions"] else None
        core.render_video(path, Path(DATA), job["analysis"], job["settings"], job["edits"], lambda m: None,
                          lambda f: None, threading.Event(), None, extras)  # fmt: skip
    finally:
        vio.cv2.VideoWriter, vio._PipeWriter, vio.add_audio = real, pipe, audio
    return got


@test
def the_preview_equals_the_export_at_30_random_times_in_every_style():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from studio.captions_ctl import CapDoc

    m = material()
    a = app()
    ws = a.workspace
    ws.openFiles([str(m["video"])])
    assert wait(lambda: ws.doc is not None and ws.doc.loaded)
    d = ws.doc
    d.analysis = m["analysis"]
    d.edits = json.loads(json.dumps(project.pack_choices(m["edits"], True)))
    d.edits = project.unpack_choices(d.edits, True)
    d.cap = CapDoc(words=m["words"], language="en", captions=cap.build_captions(m["words"]),
                   style=caption_style.preset("fx", **FX))  # fmt: skip
    a.captions._doc_changed()
    ws.docChanged.emit()
    ws.route()
    sources = frames_of(m["video"])
    worst, compared = float("inf"), 0
    for style, hardened in STYLES:
        d.s["style"], d.s["hardened"] = style, hardened
        previews = {}
        for i in m["times"]:
            before = ws.view.serial
            ws._request_frame(i)
            assert wait(lambda before=before: ws.view.serial > before)
            wait(lambda: False, 0.05)
            assert wait(lambda i=i: d.raw is not None and d.raw[0] == i)
            with ws.view.lock:
                image = ws.view.image
            previews[i] = qimage_array(image)
        exported = export_frames(m["video"], ws._job_for(d))
        s = core.Settings(style=style, hardened=hardened)
        for i in m["times"]:
            p, e, src = previews[i], exported[i], sources[i]
            assert p.shape == e.shape == src.shape
            covers = render.covers_at(render.Scene(s, analysis=d.analysis, edits=d.edits), src, i)
            mask = render.coverage(src.shape, covers, s)
            changed_p = (p != src).any(axis=2)
            changed_e = (e != src).any(axis=2)
            # The redaction coverage is identical: the same pixels changed in both
            assert np.array_equal(changed_p, changed_e), (style, hardened, i, int((changed_p ^ changed_e).sum()))
            if not np.array_equal(p, e):
                where = (p != e).any(axis=2)
                ys, xs = np.nonzero(where)
                raise AssertionError((style, hardened, i, psnr(p, e), int(where.sum()), int((where & mask).sum()),
                                      (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())),
                                      int(np.abs(p.astype(int) - e.astype(int)).max())))  # fmt: skip
            assert mask.any() or not covers
            worst = min(worst, psnr(p, e))
            compared += 1
    print(f"   {compared} pictures (30 times x 6 styles): preview = export, PSNR {worst} dB (identical)")
    ws.closeCurrent()


def qimage_array(image):
    from PySide6.QtGui import QImage

    image = image.convertToFormat(QImage.Format.Format_BGR888)
    w, h = image.width(), image.height()
    data = np.frombuffer(image.constBits(), np.uint8).reshape(h, image.bytesPerLine())
    return data[:, : w * 3].reshape(h, w, 3).copy()


# ---------- the back ends ----------
WORKER = r"""
import json, os, sys
import numpy as np
sys.path.insert(0, {root!r})
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtGui import QGuiApplication
qt = QGuiApplication([])
import core
from engine import project, redaction, render, caption_style
from engine import captions as cap
from studio import caption_render as cr
cr.load_caption_fonts(core.RESOURCE_DIR / "fonts")
m = json.load(open({model!r}, encoding="utf-8"))
model = project.unpack(m["model"])
a = model["analysis"]
a.__dict__["noise_id"] = "same"
c = model["cap"]
style = c["style"]
fps = a.fps
def overlay(frame, index, covers):
    t = index / fps
    k = cap.caption_at(c["captions"], t)
    if k is None:
        return frame
    h, w = frame.shape[:2]
    faces = [(x.x, x.y, x.w, x.h) for x in covers or []]
    return cr.composite(frame, cr.render(k, style, t, w, h, True, faces, cap.REDACT_BAR))
used = render.set_backend({backend!r})
import cv2
capv = cv2.VideoCapture({video!r})
frames = {{}}
i = 0
want = set(m["times"])
while True:
    ok, f = capv.read()
    if not ok:
        break
    if i in want:
        frames[i] = f
    i += 1
out = {{}}
for style_name, hardened in m["styles"]:
    s = core.Settings(style=style_name, hardened=hardened)
    scene = render.Scene(s, analysis=a, edits=model["choices"], overlay=overlay)
    for t in m["times"]:
        redaction.NOISE_PATTERNS.clear()
        core.HARDEN_RNG = np.random.default_rng(t)
        done = render.render(frames[t], scene, t)
        out[f"{{style_name}}_{{hardened}}_{{t}}"] = done.picture
        out[f"mask_{{style_name}}_{{hardened}}_{{t}}"] = render.coverage(frames[t].shape, done.covers, s)
np.savez_compressed({out!r}, **out)
print("BACKEND", used, render.gpu_name() if used == "gpu" else "", flush=True)
os._exit(0)
"""


def gpu_devices():
    """The OpenCL GPUs here, as OPENCV_OPENCL_DEVICE values (each checked in its own process)."""
    found = []
    for vendor in ("NVIDIA", "Intel", "AMD", "Advanced Micro Devices"):
        code = "import cv2; print(cv2.ocl.haveOpenCL() and cv2.ocl.Device.getDefault().name())"
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120,
                           env={**os.environ, "OPENCV_OPENCL_DEVICE": f"{vendor}:GPU:"})  # fmt: skip
        name = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""
        if name and name != "False" and name not in [n for _, n in found]:
            found.append((f"{vendor}:GPU:", name))
    return found


@test
def the_cpu_and_every_gpu_redact_exactly_the_same_pixels():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    m = material()
    work = Path(tempfile.mkdtemp(prefix="rs_backends_", dir=DATA))
    words = m["words"]
    capdoc: Any = type("C", (), {})()  # (a plain stand-in for CapDoc: its fields are set below)
    capdoc.words, capdoc.language, capdoc.captions = words, "en", cap.build_captions(words)
    capdoc.style, capdoc.overrides, capdoc.options = caption_style.preset("fx", **FX), {}, {}
    capdoc.findings, capdoc.shown = [], True
    a = m["analysis"]
    model = project.make(project.source_info(m["video"], "videos", a.size[0], a.size[1], a.fps, a.stop), {},
                         m["edits"], capdoc, analysis=a)  # fmt: skip
    model_file = work / "model.json"
    model_file.write_text(json.dumps({"model": model, "times": m["times"], "styles": STYLES}), encoding="utf-8")
    runs = [("cpu", "", "cpu")] + [("gpu", dev, name) for dev, name in gpu_devices()]
    results = {}
    for backend, device, name in runs:
        out = work / f"{backend}_{len(results)}.npz"
        script = work / f"worker_{len(results)}.py"
        script.write_text(WORKER.format(root=str(ROOT), model=str(model_file), backend=backend,
                                        video=str(m["video"]), out=str(out)), encoding="utf-8")  # fmt: skip
        env = {**os.environ, **({"OPENCV_OPENCL_DEVICE": device} if device else {})}
        r = subprocess.run([sys.executable, "-u", str(script)], capture_output=True, text=True, timeout=1200, env=env)
        line = next((x for x in r.stdout.splitlines() if x.startswith("BACKEND")), "")
        assert line, r.stderr[-2000:]
        used = line.split()[1]
        assert used == backend, (name, line)
        results[name] = np.load(out)
        print(f"   {line}")
    if len(runs) == 1:
        print("   no OpenCL GPU here: only the CPU was checked")
    names = list(results)
    base = results[names[0]]
    for other in names[1:]:
        got = results[other]
        worst = float("inf")
        for style, hardened in STYLES:
            for t in m["times"]:
                key = f"{style}_{hardened}_{t}"
                mask = base["mask_" + key]
                assert np.array_equal(mask, got["mask_" + key]), (other, key)  # the coverage is IDENTICAL
                pa, pb = base[key], got[key]
                outside = ~mask
                assert np.array_equal(pa[outside], pb[outside]), (other, key)  # nothing else differs at all
                if mask.any():
                    worst = min(worst, psnr(pa, pb, mask))
        print(f"   {names[0]} vs {other}: coverage identical in {len(STYLES) * TIMES} pictures; redacted pixels "
              f"PSNR {worst:.1f} dB at worst")  # fmt: skip
        assert worst >= 40.0, (other, worst)
    if len(names) > 2:
        g1, g2 = names[1], names[2]
        worst = min(psnr(results[g1][k], results[g2][k]) for k in results[g1].files if not k.startswith("mask_"))
        print(f"   {g1} vs {g2}: whole pictures PSNR {worst:.1f} dB at worst")


@test
def automatic_picks_the_faster_back_end_and_falls_back_to_the_cpu():
    # Start from the CPU: the app started by an earlier test ran Automatic, and where the CPU and the GPU are close
    # (the development PC: about 49 ms each) it may have picked the GPU
    render.set_backend("cpu")
    times = render.measure(2)
    assert times["cpu"] > 0 and times["faster"] in ("cpu", "gpu")
    if times["gpu"] is not None:
        assert times["faster"] == ("gpu" if times["gpu"] < times["cpu"] else "cpu")
    print(f"   CPU {times['cpu']:.1f} ms, GPU {times['gpu'] and round(times['gpu'], 1)} ms per 1080p frame: "
          f"{times['faster']}")  # fmt: skip
    assert render.backend() == "cpu"  # measuring leaves the back end as it was
    # While it measures (at start, in the background), the app's own renders keep their back end (a preview drawn
    # meanwhile once used the GPU for a moment and differed from its export by a level)
    from engine import redaction

    seen = set()
    worker = threading.Thread(target=render.measure, args=(3,))
    worker.start()
    while worker.is_alive():
        seen.add(redaction.accel())
    worker.join()
    assert seen == {None}, seen
    real = render.gpu_available
    render.gpu_available = lambda: False
    try:
        assert render.set_backend("gpu") == "cpu"  # no OpenCL: the CPU
    finally:
        render.gpu_available = real
    render.set_backend("cpu")


# ---------- the render cache ----------


def shown_now(ws):
    with ws.view.lock:
        return qimage_array(ws.view.image)


def fresh_picture(ws, d, i):
    """The frame drawn again from scratch (the cache emptied first)."""
    ws.cache.clear()
    before = ws.view.serial
    ws._request_frame(i)
    assert wait(lambda: ws.view.serial > before and d.raw is not None and d.raw[0] == i)
    wait(lambda: False, 0.05)
    return shown_now(ws)


@test
def scrubbing_over_seen_frames_is_instant_and_any_change_draws_them_again():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from studio.captions_ctl import CapDoc

    m = material()
    a = app()
    ws = a.workspace
    while ws.docs_list:
        ws.closeCurrent()
    files_before = sorted(p.relative_to(DATA) for p in Path(DATA).rglob("*") if p.is_file())
    ws.openFiles([str(m["video"])])
    assert wait(lambda: ws.doc is not None and ws.doc.loaded)
    d = ws.doc
    d.analysis = m["analysis"]
    d.edits = project.unpack_choices(json.loads(json.dumps(project.pack_choices(m["edits"], True))), True)
    d.cap = CapDoc(words=m["words"], language="en", captions=cap.build_captions(m["words"]),
                   style=caption_style.preset("fx", **FX))  # fmt: skip
    a.captions._doc_changed()
    ws.docChanged.emit()
    ws.route()
    seen = m["times"][:12]
    first = {}
    for i in seen:  # the first pass: every frame decoded and drawn
        before = ws.view.serial
        ws._request_frame(i)
        assert wait(lambda before=before, i=i: ws.view.serial > before and d.raw is not None and d.raw[0] == i)
        wait(lambda: False, 0.05)
        first[i] = shown_now(ws)
    assert ws.cache.bytes > 0
    # Scrubbing back over them: each exact picture is on screen at once (no decoding, no drawing)
    hits = ws.cache.hits
    slow = []
    for i in reversed(seen):
        before = ws.view.serial
        started = time.perf_counter()
        ws.seek(i, True)
        took = time.perf_counter() - started
        assert ws.view.serial == before + 1, "not shown at once"
        slow.append(took)
        assert np.array_equal(shown_now(ws), first[i]), i
    assert ws.cache.hits - hits == len(seen)
    print(f"   scrubbing over seen frames: {max(slow) * 1000:.1f} ms at most per frame ({len(seen)} frames)")
    i = seen[3]
    ws.seek(i, False)
    wait(lambda: d.raw is not None and d.raw[0] == i)

    other = seen[7]

    def check_after(change, label):
        change()
        wait(lambda: False, 0.3)
        # Every picture kept is of the state now (the frame on screen is drawn again in it at once)
        state = ws.cache.states[d.id]
        assert all(k[3] == state for k in ws.cache.items if k[0] == d.id), label
        misses = ws.cache.misses
        ws.seek(other, True)  # another frame seen before the change: never its old picture
        assert ws.cache.misses > misses, label
        before = ws.view.serial
        ws.seek(i, True)
        ws.endSeek()
        assert wait(lambda: ws.view.serial > before and d.raw is not None and d.raw[0] == i)
        wait(lambda: False, 0.3)
        now = shown_now(ws)
        assert np.array_equal(now, fresh_picture(ws, d, i)), label
        return now

    styled = check_after(lambda: ws.setStyle("solid"), "style")
    assert not np.array_equal(styled, first[i])
    check_after(lambda: ws.setValue("coverage", 1.4) or ws.commit("coverage"), "coverage")
    face = min(d.analysis.tracks)
    check_after(lambda: ws.setFaceHidden(f"t{face}", False), "a face shown")
    check_after(lambda: (d.areas[0].update(rotation=70.0), ws._push("turn"), ws.render()), "an area turned")
    check_after(lambda: a.captions.setShown(False), "captions hidden")
    a.captions.setShown(True)
    check_after(lambda: (setattr(d.cap.style, "color", "#00ff00"), ws._push("colour"), ws.render()), "caption colour")
    while ws.canUndo:  # every change undone: the first picture again
        ws.undo()
    wait(lambda: False, 0.3)
    assert np.array_equal(fresh_picture(ws, d, i), first[i])
    # The limit holds, and nothing was written to the disk
    ws.setCacheLimit(1)
    assert ws.cache.bytes <= 1024 * 1024
    ws.setCacheLimit(512)
    files_after = sorted(p.relative_to(DATA) for p in Path(DATA).rglob("*") if p.is_file())
    # (settings.json and window.ini change; Recovery holds the encrypted autosave copies, studio/projects.py)
    new = [f for f in files_after if f not in files_before and f.parts[0] not in ("Recovery",)
           and f.name not in ("settings.json", "window.ini")]  # fmt: skip
    assert not new, new
    source = (ROOT / "studio" / "render_cache.py").read_text(encoding="utf-8")
    assert "open(" not in source and "write" not in source
    ws.closeCurrent()
    assert ws.cache.bytes == 0


if __name__ == "__main__":
    failed = 0
    only = sys.argv[1:]
    chosen = [fn for fn in tests if not only or any(o in fn.__name__ for o in only)]
    for fn in chosen:
        try:
            started = time.time()
            fn()
            print(f"PASS {fn.__name__} ({time.time() - started:.1f} s)", flush=True)
        except Exception:
            failed += 1
            print("FAIL", fn.__name__, flush=True)
            traceback.print_exc()
    print()
    print(f"{len(chosen) - failed} of {len(chosen)} passed")
    sys.stdout.flush()
    hard_exit(1 if failed else 0)
