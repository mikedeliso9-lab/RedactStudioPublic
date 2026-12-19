"""Benchmarks on synthetic media (drawn faces, no real people): photo detection, video analysis per frame, export and
the leak check. Appends the results, with the date, to benchmarks/results.md.

Run:  python benchmarks/run.py "label"      (for example "before the cleanup")
"""

import datetime
import os
import platform
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import make_test_media as media  # noqa: E402

import core  # noqa: E402

RESULTS = Path(__file__).parent / "results.md"


def timed(fn, repeat=3):
    """The median time of fn() over repeat runs (seconds) and its last result."""
    times, result = [], None
    for _ in range(repeat):
        start = time.perf_counter()
        result = fn()
        times.append(time.perf_counter() - start)
    return statistics.median(times), result


def cpu_name():
    try:
        import subprocess

        out = subprocess.run(["wmic", "cpu", "get", "name"], capture_output=True, text=True, timeout=10).stdout
        return [line.strip() for line in out.splitlines() if line.strip() and line.strip() != "Name"][0]
    except Exception:
        return platform.processor()


def main():
    label = sys.argv[1] if len(sys.argv) > 1 else "run"
    work = Path(tempfile.mkdtemp(prefix="rs_bench_"))
    rows = []

    # ---- photos ----
    s = core.Settings()
    for name, img in (
        ("1920 x 1200 photo, 3 faces", media.photo()),
        ("4000 x 2500 photo, 3 faces", cv2.resize(media.photo(), (4000, 2500))),
    ):
        path = work / f"{img.shape[1]}.jpg"
        cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
        detector = core.make_detector(s)
        t, faces = timed(lambda img=img, detector=detector: core.detect_faces(img, detector, s), 5)
        rows.append((f"Photo detection: {name}", f"{t * 1000:.0f} ms", f"{len(faces)} faces"))
        t, _ = timed(lambda path=path, detector=detector: core.process_image(path, work, detector, s), 3)
        rows.append((f"Photo export (detect + hide + save): {name}", f"{t * 1000:.0f} ms", "Blur, hardened"))

    # ---- video ----
    video = work / "walk.mp4"
    media.make_video(video)  # 1920 x 1080, 30 fps, 8 s, 2 faces (falls back to .avi)
    if not video.exists():
        video = video.with_suffix(".avi")
    cap = cv2.VideoCapture(str(video))
    frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()
    for speed, step in (("Best", 1), ("Faster", 2)):
        vs = core.Settings(video_step=step)
        t, analysis = timed(lambda vs=vs: core.analyze_video(video, vs, lambda f: None, threading.Event()), 2)
        rows.append(
            (
                f"Video analysis, 1080p, {speed} ({frames} frames)",
                f"{t:.2f} s",
                f"{t / frames * 1000:.1f} ms per frame, {len(analysis.tracks)} tracks",
            )
        )
    analysis = core.analyze_video(video, s, lambda f: None, threading.Event())
    out = work / "out"
    report = {}
    t, _ = timed(
        lambda: core.render_video(
            video, out, analysis, s, {}, lambda m: None, lambda f: None, threading.Event(), report
        ),
        2,
    )
    rows.append(
        (
            f"Video export (hide + write + sound), 1080p ({frames} frames)",
            f"{t:.2f} s",
            f"{t / frames * 1000:.1f} ms per frame",
        )
    )
    t, leak = timed(
        lambda: core.leak_check(
            report["path"],
            lambda i: [core.cover_box(p) for p in core.hidden_boxes(analysis, i, s, {})],
            None,
            s.coverage,
        ),
        1,
    )
    rows.append(
        (
            f"Leak check, 1080p ({leak['frames']} frames)",
            f"{t:.2f} s",
            f"{t / max(1, leak['frames']) * 1000:.1f} ms per frame, {len(leak['leaks'])} leaks",
        )
    )

    # ---- write ----
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        f"## {now}: {label}",
        "",
        f"Machine: {cpu_name()}, {os.cpu_count()} logical cores; Python {platform.python_version()}, "
        f"OpenCV {cv2.__version__}",
        "",
        "| What | Time | Notes |",
        "|---|---|---|",
    ]
    lines += [f"| {a} | {b} | {c} |" for a, b, c in rows]
    text = "\n".join(lines) + "\n\n"
    if not RESULTS.exists():
        RESULTS.write_text(
            "# Benchmarks\n\nSynthetic media only (drawn faces). Made by `python benchmarks/run.py`.\n\n",
            encoding="utf-8",
        )
    with open(RESULTS, "a", encoding="utf-8") as f:
        f.write(text)
    print(text)


if __name__ == "__main__":
    main()
