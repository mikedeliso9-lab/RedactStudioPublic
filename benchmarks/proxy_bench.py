"""Proxies: how long a jump to a frame not seen yet takes (a scrub), from the original 4K video and from its proxy, the
picture redacted and made ready for the screen (the ONE render path); how long making the proxy takes, and its size
on disk. Synthetic media only.

Run:  .venv\\Scripts\\python benchmarks/proxy_bench.py [--seconds 20] [--append "label"]
"""

import os
import random
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import cv2  # noqa: E402
import make_test_media  # noqa: E402

import core  # noqa: E402
from engine import proxy, render  # noqa: E402

SIDE = 1920  # the workspace shows video frames at most 1920 on the long side (studio/workspace.py VIDEO_SIDE)


def main():
    args = sys.argv[1:]
    seconds = int(args[args.index("--seconds") + 1]) if "--seconds" in args else 20
    folder = Path(tempfile.mkdtemp(prefix="rs_proxy_bench_"))
    path = folder / "uhd.mp4"
    make_test_media.make_video(path, w=3840, h=2160, seconds=seconds)
    s = core.Settings()
    analysis = core.analyze_video(path, s, lambda f: None, threading.Event())
    scene = render.Scene(s, analysis=analysis, edits={})

    t0 = time.perf_counter()
    p = proxy.build(path, proxy.new_folder(folder / "proxies"), proxy.new_key())
    build = time.perf_counter() - t0
    disk = sum(f.stat().st_size for f in p.folder.iterdir()) / 2**20

    rng = random.Random(7)
    picks = [rng.randrange(p.total) for _ in range(40)]
    cap = cv2.VideoCapture(str(path))

    def original(i):
        cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ok, frame = cap.read()
        k = min(1.0, SIDE / max(frame.shape[:2]))
        return render.render(frame, scene, i, k).picture

    def small(i):
        p.chunks.clear()  # (a frame not seen yet: nothing decrypted in memory)
        frame = p.frame(i)
        src = frame.shape[1] / 3840
        k = min(1.0, SIDE / max(frame.shape[:2]))
        return render.render(frame, scene, i, k, src).picture

    rows = []
    for name, fn in (("original 4K", original), ("proxy 720p", small)):
        times = []
        for i in picks:
            t = time.perf_counter()
            fn(i)
            times.append((time.perf_counter() - t) * 1000)
        rows.append((name, statistics.median(times), sorted(times)[int(len(times) * 0.95) - 1]))
        print(f"{name}: a jump to an unseen frame, redacted: median {rows[-1][1]:.0f} ms, p95 {rows[-1][2]:.0f} ms")
    fps = p.total / (seconds or 1)
    print(f"proxy: made in {build:.1f} s ({seconds / build:.2f}x real time), {disk:.0f} MB on disk "
          f"({disk / seconds * 60:.0f} MB per minute at {fps:.0f} fps)")  # fmt: skip
    p.remove()
    if "--append" in args:
        label = args[args.index("--append") + 1]
        lines = ["", f"## {time.strftime('%Y-%m-%d')}: proxies, {label} (benchmarks/proxy_bench.py)", "",
                 f"Machine: {os.environ.get('PROCESSOR_IDENTIFIER', '')}. A {seconds} s 3840x2160 30 fps synthetic "
                 "video, two drawn faces; 40 jumps to random unseen frames, each redacted for the screen.", "",
                 "| From | Median | p95 |", "|---|---|---|"]  # fmt: skip
        lines += [f"| {n} | {m:.0f} ms | {q:.0f} ms |" for n, m, q in rows]
        lines += ["", f"Making the proxy: {build:.1f} s ({seconds / build:.2f}x real time); {disk:.0f} MB on disk "
                  f"({disk / seconds * 60:.0f} MB per minute)."]  # fmt: skip
        with open(ROOT / "benchmarks" / "results.md", "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
