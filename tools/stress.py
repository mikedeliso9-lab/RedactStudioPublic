"""Stress and safety runs (synthetic media only, everything in a scratch folder). Each prints what it found.

Run:  .venv\\Scripts\\python tools\\stress.py <scenario> <scratch folder> [minutes] [width height]
  long        a long video (default 30 minutes, 1920 x 1080): analysis, export and leak check, with the process's memory
              sampled every 5 s (it must stay bounded, not grow with the length)
  photos300   300 photos through the real export queue (in this process, offscreen)
  names       long and non-English file and folder names, opened and exported
  readonly    an Output folder that can't be written to (Windows permissions on the scratch folder only)
  fulldisk    the disk "fills up" while a photo and a video are written (simulated: every write fails with ENOSPC)
  cancel      a video export cancelled half-way, and one whose process is killed half-way
"""

import ctypes
import errno
import os
import shutil
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))


class PMC(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def memory_mb():
    """(working set, peak working set) of this process in MB."""
    pmc = PMC()
    pmc.cb = ctypes.sizeof(PMC)
    fn = ctypes.windll.psapi.GetProcessMemoryInfo
    fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
    fn.restype = wintypes.BOOL
    if not fn(wintypes.HANDLE(-1), ctypes.byref(pmc), pmc.cb):  # -1: this process
        raise OSError("GetProcessMemoryInfo failed")
    return pmc.WorkingSetSize / 2**20, pmc.PeakWorkingSetSize / 2**20


class Sampler(threading.Thread):
    """Samples the working set every `every` seconds while a stage runs."""

    def __init__(self, every=5.0):
        super().__init__(daemon=True)
        self.every, self.samples, self.stage, self.stop = every, [], "", threading.Event()

    def run(self):
        start = time.time()
        while not self.stop.wait(self.every):
            self.samples.append((time.time() - start, self.stage, memory_mb()[0]))


def make_long_video(path, minutes, w, h):
    """A one-minute synthetic clip (two drawn people walking, with sound), looped by FFmpeg to `minutes`."""
    import make_test_media as m

    clip = path.with_name(f"clip_{w}x{h}.mp4")
    if not clip.exists():
        m.make_video(clip, w, h, 30, 60)
    ffmpeg = shutil.which("ffmpeg")
    loops = max(0, int(minutes) - 1)
    assert ffmpeg is not None
    subprocess.run(
        [ffmpeg, "-y", "-loglevel", "error", "-stream_loop", str(loops), "-i", str(clip), "-c", "copy", str(path)],
        check=True,
    )
    return path


def long(work, minutes=30, w=1920, h=1080):
    import core

    work.mkdir(parents=True, exist_ok=True)
    src = make_long_video(work / f"long_{minutes}min_{w}x{h}.mp4", minutes, w, h)
    out = work / "out"
    out.mkdir(exist_ok=True)
    s = core.Settings()
    sampler = Sampler()
    sampler.start()
    t0 = time.time()
    sampler.stage = "analysis"
    analysis = core.analyze_video(src, s, lambda f: None, threading.Event())
    assert analysis is not None
    t1 = time.time()
    sampler.stage = "export"
    report = {}
    core.render_video(src, out, analysis, s, {}, lambda m: None, lambda f: None, threading.Event(), report)
    t2 = time.time()
    sampler.stage = "leak check"

    def hidden(i):
        return [core.cover_box(p) for p in core.hidden_boxes(analysis, i, s, {})]

    result = core.leak_check(report["path"], hidden, None, s.coverage)
    assert result is not None
    t3 = time.time()
    sampler.stop.set()
    frames = result["frames"]
    peak = memory_mb()[1]
    by_stage = {}
    for _, stage, mb in sampler.samples:
        by_stage.setdefault(stage, []).append(mb)
    print(f"LONG {minutes} min {w}x{h}: {frames} frames")
    print(
        f"  analysis {t1 - t0:.0f} s ({(t1 - t0) / frames * 1000:.1f} ms/frame), export {t2 - t1:.0f} s "
        f"({(t2 - t1) / frames * 1000:.1f} ms/frame), leak check {t3 - t2:.0f} s; total {(t3 - t0) / 60:.1f} min"
    )
    print(
        f"  persons {len(analysis.listed(s.follow_score))}, leak check: {core.describe_leaks(result) if hasattr(core, 'describe_leaks') else result['leaks'][:3]}"
    )
    for stage, values in by_stage.items():
        first, last = values[: max(1, len(values) // 10)], values[-max(1, len(values) // 10) :]
        print(
            f"  memory during {stage}: start {sum(first) / len(first):.0f} MB, end {sum(last) / len(last):.0f} MB, "
            f"max {max(values):.0f} MB ({len(values)} samples)"
        )
    print(
        f"  peak working set {peak:.0f} MB; saved {Path(report['path']).stat().st_size / 2**20:.0f} MB; "
        f"metadata left {core.video_metadata_found(report['path'])}"
    )
    for p in (src, Path(report["path"])):
        p.unlink(missing_ok=True)  # the long files are big: removed again


def queue_app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from studio.app import App

    a = App(["stress"])
    a.studio.setPref("tutorial_seen", True)
    a.studio.setPref("advanced", True)
    return a


def pump(cond, seconds):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + seconds
    while time.time() < end and not cond():
        QCoreApplication.processEvents()
        time.sleep(0.02)
    return cond()


def photos300(work):
    import cv2
    import make_test_media as m

    work.mkdir(parents=True, exist_ok=True)
    os.environ["REDACTSTUDIO_DATA"] = str(work / "data")
    src = work / "in"
    src.mkdir(exist_ok=True)
    base = m.photo(1600, 1000)
    for n in range(300):
        cv2.imwrite(str(src / f"photo_{n:03d}.jpg"), base, [cv2.IMWRITE_JPEG_QUALITY, 85])
    a = queue_app()
    before = memory_mb()[0]
    t0 = time.time()
    a.queue.addFiles([str(p) for p in sorted(src.iterdir())])
    a.queue.start()
    rows = a.queue._model.rows
    ok = pump(lambda: rows and all(r["status"] in ("done", "failed", "cancelled") for r in rows), 3600)
    took = time.time() - t0
    statuses = {}
    for r in rows:
        statuses[r["status"]] = statuses.get(r["status"], 0) + 1
    passed = sum(1 for r in rows if r.get("receipt") and r["receipt"].get("checkPassed"))
    print(
        f"PHOTOS300: finished {ok} in {took:.0f} s ({took / max(1, len(rows)):.2f} s each); {statuses}; "
        f"receipts passed {passed}; memory {before:.0f} MB -> {memory_mb()[0]:.0f} MB (peak {memory_mb()[1]:.0f} MB)"
    )


NAMES = [
    "photo_" + "long_name_" * 18 + "end",  # about 200 characters
    "Fête d'été à Zürich (été 2026)",
    "東京の休日 写真",
    "Ελληνικές διακοπές",
    "عطلة العائلة",
    "Семейный отпуск",
    "emoji 😀 party 🎉",
    "spaces   and   tabs",
]


def names(work):
    import cv2
    import make_test_media as m

    import core

    work.mkdir(parents=True, exist_ok=True)
    s = core.Settings()
    det = core.make_detector(s)
    clip = work / "clip.mp4"
    m.make_video(clip, 640, 360, 15, 2)
    for n, name in enumerate(NAMES):
        folder = work / ("Ordner Ünïcode " + name[:20]).strip() / "Output"
        folder.mkdir(parents=True, exist_ok=True)
        photo = folder.parent / f"{name}.jpg"
        ok = cv2.imencode(".jpg", m.photo(960, 600))[1].tofile(str(photo)) is None and photo.exists()
        report = {}
        count = core.process_image(photo, folder, det, s, None, lambda msg: None, report)
        saved = report.get("path")
        check = core.check_saved(saved) if saved else (False, ["nothing saved"])
        video = folder.parent / f"{name}.mp4"
        shutil.copyfile(clip, video)
        vreport = {}
        core.process_video(video, folder, s, lambda msg: None, lambda f: None, threading.Event(), None, None, vreport)
        vsaved = vreport.get("path")
        print(
            f"NAMES {n + 1}: {name[:40]!r} ({len(name)} chars): photo written {ok}, {count} faces, saved "
            f"{Path(saved).name if saved else None}, check {check[0]}; video saved {Path(vsaved).name if vsaved else None}"
        )


def readonly(work):
    import make_test_media as m

    import core

    work.mkdir(parents=True, exist_ok=True)
    out = work / "locked_output"
    out.mkdir(exist_ok=True)
    user = os.environ.get("USERNAME", "")
    subprocess.run(["icacls", str(out), "/deny", f"{user}:(W,AD,WD)"], check=True, capture_output=True)
    try:
        s = core.Settings()
        logs = []
        photo = work / "faces.jpg"
        import cv2

        cv2.imwrite(str(photo), m.photo(960, 600))
        try:
            core.process_image(photo, out, core.make_detector(s), s, None, logs.append, {})
            photo_result = "no error raised"
        except Exception as e:  # what the queue turns into a calm message
            photo_result = f"{type(e).__name__} (the queue shows a calm message)"
        clip = work / "clip.mp4"
        m.make_video(clip, 640, 360, 15, 2)
        finished = core.process_video(clip, out, s, logs.append, lambda f: None, threading.Event())
    finally:
        subprocess.run(["icacls", str(out), "/remove:d", user], capture_output=True)
    left = list(out.iterdir())
    print(
        f"READONLY: photo -> {photo_result}; video -> finished={finished}, messages {logs[-2:]}; "
        f"files left in the locked folder {left}"
    )


def fulldisk(work):
    """Every write fails with 'No space left on device' half-way (simulated in this process)."""
    import cv2
    import make_test_media as m

    import core
    from engine import photo_io

    work.mkdir(parents=True, exist_ok=True)
    out = work / "out"
    out.mkdir(exist_ok=True)
    real = photo_io.imwrite

    def full(path, img, params=None):
        Path(path).write_bytes(b"\xff\xd8 the start of a jpeg")
        raise OSError(errno.ENOSPC, "No space left on device")

    photo = work / "faces.jpg"
    cv2.imwrite(str(photo), m.photo(960, 600))
    s = core.Settings()
    photo_io.imwrite = full
    try:
        try:
            core.process_image(photo, out, core.make_detector(s), s, None, lambda msg: None, {})
            result = "no error"
        except OSError as e:
            result = f"OSError {e.errno} (the queue shows: not saved, original unchanged)"
    finally:
        photo_io.imwrite = real
    print(f"FULLDISK photo: {result}; files left {sorted(p.name for p in out.iterdir())}")
    # Video: the writer stops accepting frames half-way
    real_writer = cv2.VideoWriter

    class FullWriter:
        fourcc = staticmethod(real_writer.fourcc)

        def __init__(self, *a, **k):
            self.w, self.n = real_writer(*a, **k), 0

        def isOpened(self):
            return self.w.isOpened()

        def write(self, frame):
            self.n += 1
            if self.n > 10:
                raise OSError(errno.ENOSPC, "No space left on device")
            self.w.write(frame)

        def release(self):
            self.w.release()

    from engine import video_io

    clip = work / "clip.mp4"
    m.make_video(clip, 640, 360, 15, 2)
    video_io.cv2.VideoWriter = FullWriter
    try:
        try:
            core.process_video(clip, out, s, lambda msg: None, lambda f: None, threading.Event())
            result = "no error"
        except OSError as e:
            result = f"OSError {e.errno}"
    finally:
        video_io.cv2.VideoWriter = real_writer
    left = sorted(p.name for p in out.iterdir())
    core.delete_leftovers(out)  # what the next start does
    print(
        f"FULLDISK video: {result}; files left right after {left}; after the next start "
        f"{sorted(p.name for p in out.iterdir())}"
    )


def cancel(work):
    import make_test_media as m

    import core

    work.mkdir(parents=True, exist_ok=True)
    clip = work / "clip.mp4"
    m.make_video(clip, 1280, 720, 30, 20)
    out = work / "out"
    out.mkdir(exist_ok=True)
    stop = threading.Event()
    s = core.Settings()

    def progress(f):
        if f > 0.5:
            stop.set()

    finished = core.process_video(clip, out, s, lambda msg: None, progress, stop)
    print(f"CANCEL: finished={finished}; files left {sorted(p.name for p in out.iterdir())}")
    # Killed: a separate process exports, and is killed half-way through writing
    code = (
        "import sys, threading; sys.path.insert(0, r'%s'); import core; "
        "core.process_video(r'%s', r'%s', core.Settings(), print, lambda f: None, threading.Event())"
        % (ROOT, clip, out)
    )
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.time() + 120
    while time.time() < end and not list(out.glob(core.TEMP_PREFIX + "*")):
        time.sleep(0.2)
    time.sleep(2)
    p.kill()
    p.wait()
    left = sorted(x.name for x in out.iterdir())
    time.sleep(3)  # Windows lets go of a killed program's files a moment later; a real next start is much later
    core.delete_leftovers(out)  # what the next start does
    after = sorted(x.name for x in out.iterdir())
    print(f"KILLED: files right after the kill {left}; after the next start {after}")


def main():
    scenario, work = sys.argv[1], Path(sys.argv[2])
    os.environ.setdefault("REDACTSTUDIO_DATA", str(work / "data"))
    if scenario == "long":
        minutes = float(sys.argv[3]) if len(sys.argv) > 3 else 30
        w, h = (int(sys.argv[4]), int(sys.argv[5])) if len(sys.argv) > 5 else (1920, 1080)
        long(work, int(minutes), w, h)
    else:
        {"photos300": photos300, "names": names, "readonly": readonly, "fulldisk": fulldisk, "cancel": cancel}[
            scenario
        ](work)
    sys.stdout.flush()
    from hard_exit import hard_exit  # (the same end as the tests: os._exit can crash in Qt / OpenCV shutdown)

    hard_exit(0)


if __name__ == "__main__":
    main()
