"""Captions made at the same time as the face analysis ("Also make captions" on the ANALYZE screen) against one after
the other: total time, and how long each takes, for the speech model's thread counts given. Synthetic media only (a
1080p 30 fps video of drawn faces walking, with Windows' offline voice reading sentences).

Run:  .venv\\Scripts\\python benchmarks/overlap_bench.py [--minutes 3] [--threads 8,4] [--backend cpu|cuda]
          [--append "label"]
"""

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "benchmarks"))

import make_test_media  # noqa: E402

import core  # noqa: E402
from engine import transcribe  # noqa: E402

FFMPEG = shutil.which("ffmpeg") or str(ROOT / "ffmpeg.exe")


def make_clip(folder, minutes):
    import captions_bench
    import make_speech

    walk = folder / "walk.mp4"
    make_test_media.make_video(walk, seconds=15)
    talk, _script, _spans, _secs = captions_bench.build(folder, "talk", make_speech.SENTENCES, minutes=minutes)
    out = folder / f"faces_speech_{minutes}min.mp4"
    subprocess.run([FFMPEG, "-y", "-v", "error", "-stream_loop", "-1", "-i", str(walk), "-i", str(talk), "-map", "0:v",
                    "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-shortest", str(out)], check=True)  # fmt: skip
    return out


def analysis(path):
    t0 = time.perf_counter()
    a = core.analyze_video(path, core.Settings(), lambda f: None, threading.Event())
    assert a is not None
    return time.perf_counter() - t0


def captions(path, backend):
    t0 = time.perf_counter()
    words, _lang = transcribe.transcribe(path, "en", backend=backend)
    assert words
    return time.perf_counter() - t0


def together(path, backend):
    took = {}

    def run(name, fn):
        took[name] = fn()

    t0 = time.perf_counter()
    jobs = [threading.Thread(target=run, args=("analysis", lambda: analysis(path))),
            threading.Thread(target=run, args=("captions", lambda: captions(path, backend)))]  # fmt: skip
    for j in jobs:
        j.start()
    for j in jobs:
        j.join()
    return time.perf_counter() - t0, took


def main():
    args = sys.argv[1:]
    minutes = int(args[args.index("--minutes") + 1]) if "--minutes" in args else 3
    device = args[args.index("--backend") + 1] if "--backend" in args else "cpu"
    logical = os.cpu_count() or 4
    threads = [int(t) for t in (args[args.index("--threads") + 1] if "--threads" in args else "0").split(",")]
    if device == "cuda" and not transcribe.cuda_ready():
        sys.exit("No NVIDIA graphics card with the CUDA libraries here.")
    folder = Path(tempfile.mkdtemp(prefix="rs_overlap_"))
    path = make_clip(folder, minutes)
    rows = []
    a_alone = analysis(path)
    print(f"analysis alone: {a_alone:.1f} s", flush=True)
    for t in threads:
        if device == "cuda":
            backend = transcribe.Backend(device="cuda", compute_type="float16", threads=t)
        else:
            backend = transcribe.Backend(threads=t)
        transcribe.load_model(backend=backend)  # (loaded once, before the clock starts, as in the app)
        c_alone = captions(path, backend)
        total, took = together(path, backend)
        label = f"{device}, {t or logical - 1} speech threads"
        rows.append((label, a_alone, c_alone, a_alone + c_alone, total, took["analysis"], took["captions"]))
        print(f"{label}: captions alone {c_alone:.1f} s; one after the other {a_alone + c_alone:.1f} s; together "
              f"{total:.1f} s (analysis {took['analysis']:.1f} s, captions {took['captions']:.1f} s)", flush=True)  # fmt: skip
    if "--append" in args:
        label = args[args.index("--append") + 1]
        lines = ["", f"## {time.strftime('%Y-%m-%d')}: analysis + captions together, {label} "
                 "(benchmarks/overlap_bench.py)", "",
                 f"Machine: {os.environ.get('PROCESSOR_IDENTIFIER', '')}, {logical} logical cores. A {minutes} min "
                 "1080p 30 fps video of drawn faces with speech (synthetic).", "",
                 "| Speech model | Analysis alone | Captions alone | One after the other | Together | Analysis (together) "
                 "| Captions (together) |", "|---|---|---|---|---|---|---|"]  # fmt: skip
        for r in rows:
            lines.append("| " + r[0] + " | " + " | ".join(f"{v:.0f} s" for v in r[1:]) + " |")
        with open(ROOT / "benchmarks" / "results.md", "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
