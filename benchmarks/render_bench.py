"""Preview, playback and export speed on synthetic media (drawn faces), through the app's own code: the workspace
preview (a frame shown after the playhead moves), playback (the Player at real speed: how many frames it shows), and
the video export. Uses only what 1.2.0 already had, so the same file times 1.2.0 and later versions (run it from a
checkout of each). Prints one line per measurement; --append "label" also writes them to benchmarks/results.md.

Run:  python benchmarks/render_bench.py [--append "label"]
"""

import os
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # (copied into a checkout of an older version, it times that one)
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("REDACTSTUDIO_SOUND", "null")  # tools play videos silently (studio/playback.py)
os.environ.pop("REDACTSTUDIO_DEV", None)
os.environ["REDACTSTUDIO_ANIMATIONS"] = "0"
os.environ["REDACTSTUDIO_DATA"] = tempfile.mkdtemp(prefix="rs_render_bench_")

import make_test_media as media  # noqa: E402

import core  # noqa: E402


def wait(cond, sec=600):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + sec
    while time.time() < end and not cond():
        QCoreApplication.processEvents()
        time.sleep(0.002)
    return cond()


def main():
    from studio.app import App
    from studio.video import Player
    from studio.workspace import VIDEO_SIDE, to_core

    work = Path(tempfile.mkdtemp(prefix="rs_render_bench_media_"))
    a = App(["bench"])
    a.studio.setPref("tutorial_seen", True)
    a.studio.setPref("advanced", True)
    ws = a.workspace
    rows = []
    for label, (w, h), seconds in (("1080p", (1920, 1080), 4), ("4K", (3840, 2160), 2)):
        path = work / f"{label}.mp4"
        media.make_video(path, w, h, fps=30, seconds=seconds)
        ws.openFiles([str(path)])
        wait(lambda: ws.doc is not None and ws.doc.loaded)
        d = ws.doc
        d.s["style"], d.s["hardened"] = "blur", True
        ws.start_analysis(d)
        wait(lambda d=d: d.analysis is not None)
        wait(lambda: a.studio.screen == "workspace")
        # The preview: a frame on screen after the playhead moves to a frame seen before (decoded already)
        times = []
        for rnd in range(2):
            for i in range(0, d.total, max(1, d.total // 15)):
                before = ws.view.serial
                started = time.perf_counter()
                ws._request_frame(i)
                wait(lambda before=before: ws.view.serial > before)
                if rnd:
                    times.append(time.perf_counter() - started)
        rows.append(
            (f"Preview, {label}: a seen frame on screen", f"{statistics.median(times) * 1000:.1f} ms", "median")
        )
        # Playback at real speed: frames shown out of frames played
        shown = []
        done = threading.Event()
        live = {"s": to_core(d.s), "edits": d.edits, "reveal": False, "captions": None}
        started = time.perf_counter()
        Player(d.path, d.analysis, 0, 1.0, VIDEO_SIDE, lambda live=live: live,
               lambda i, p, r, n, shown=shown: shown.append(i), lambda *x, done=done: done.set())  # fmt: skip
        wait(done.is_set)
        seconds_played = time.perf_counter() - started
        rows.append((f"Playback, {label} at 30 fps", f"{len(shown) / seconds_played:.1f} fps",
                     f"{len(shown)} of {d.total} frames shown"))  # fmt: skip
        # The export (redact + write + sound)
        s = to_core(d.s, a.studio.prefs)
        out = work / f"out_{label}"
        out.mkdir()
        started = time.perf_counter()
        core.process_video(path, out, s, lambda m: None, lambda f: None, threading.Event(), d.analysis, d.edits, {})
        took = time.perf_counter() - started
        rows.append(
            (f"Video export, {label} ({d.total} frames)", f"{took:.2f} s", f"{took / d.total * 1000:.1f} ms per frame")
        )
        ws.closeCurrent()
    for r in rows:
        print(" | ".join(r), flush=True)
    if "--append" in sys.argv:
        import datetime

        label = sys.argv[sys.argv.index("--append") + 1]
        with open(ROOT / "benchmarks" / "results.md", "a", encoding="utf-8") as f:
            f.write(f"\n## {datetime.datetime.now():%Y-%m-%d %H:%M}: {label} (benchmarks/render_bench.py)\n\n")
            f.write("| What | Time | Notes |\n|---|---|---|\n")
            for r in rows:
                f.write(f"| {' | '.join(r)} |\n")
    a.shutdown()


if __name__ == "__main__":
    main()
    sys.stdout.flush()
    os._exit(0)
