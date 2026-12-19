"""Playback while editing, through the app's own workspace (offscreen, synthetic media only): for each test clip,
frames shown and dropped at real speed, the gaps between frames shown (smoothness), the interface thread's time per
frame, how long a seek to a frame not seen yet takes, memory, and (when the app plays sound) the sound / picture
offset. The clips: 1080p 30 fps, 1080p 60 fps, 4K 30 fps, a phone-style portrait clip with a varying frame rate, and
a clip with a tone and speech.

Run:  .venv\\Scripts\\python benchmarks/playback_bench.py [--append "label"] [--quick]
"""

import ctypes
import os
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # (copied into a checkout of an older version, it times that one)
if not (ROOT / "core.py").exists() and (Path.cwd() / "core.py").exists():
    ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("REDACTSTUDIO_DEV", None)
os.environ["REDACTSTUDIO_ANIMATIONS"] = "0"
os.environ.setdefault(
    "REDACTSTUDIO_SOUND", "null"
)  # the sound path runs, nothing is heard (REDACTSTUDIO_SOUND= to hear it)
os.environ["REDACTSTUDIO_DATA"] = tempfile.mkdtemp(prefix="rs_playback_bench_")

import make_test_media as media  # noqa: E402

FFMPEG = shutil.which("ffmpeg") or str(ROOT / "ffmpeg.exe")


def memory_mb():
    """This process's memory now and at its peak (Windows working set), in MB."""
    if sys.platform != "win32":
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
        return peak, peak

    class Counters(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong)] + [
            (n, ctypes.c_size_t)
            for n in (
                "PeakWorkingSetSize",
                "WorkingSetSize",
                "QuotaPeakPagedPoolUsage",
                "QuotaPagedPoolUsage",
                "QuotaPeakNonPagedPoolUsage",
                "QuotaNonPagedPoolUsage",
                "PagefileUsage",
                "PeakPagefileUsage",
            )
        ]

    c = Counters()
    c.cb = ctypes.sizeof(c)
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = ctypes.c_void_p
    k32.K32GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_ulong]
    k32.K32GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
    return c.WorkingSetSize / 2**20, c.PeakWorkingSetSize / 2**20


def make_clips(folder, quick):
    secs = 3 if quick else 6
    clips = []
    p = folder / "hd30.mp4"
    media.make_video(p, w=1920, h=1080, fps=30, seconds=secs)
    clips.append(("1080p 30 fps", p))
    p = folder / "hd60.mp4"
    media.make_video(p, w=1920, h=1080, fps=60, seconds=secs)
    clips.append(("1080p 60 fps", p))
    p = folder / "uhd30.mp4"
    media.make_video(p, w=3840, h=2160, fps=30, seconds=max(3, secs - 2))
    clips.append(("4K 30 fps", p))
    # A phone-style clip: portrait, the frame rate varies (frames 25-40 ms apart)
    raw = folder / "phone_raw.mp4"
    media.make_video(raw, w=1080, h=1920, fps=30, seconds=secs)
    p = folder / "phone_vfr.mp4"
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", str(raw), "-vf",
                    "setpts='(N/30+0.006*sin(N*1.7))/TB'", "-fps_mode", "vfr", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-c:a", "copy", str(p)], check=True)  # fmt: skip
    clips.append(("Phone, portrait, varying frame rate", p))
    # Tones and speech
    try:
        import make_speech

        speech, _ = make_speech.speech_video(folder / "speech_only.mp4", sentences=make_speech.SENTENCES[:2])
        p = folder / "speech_tones.mp4"
        subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", str(speech), "-f", "lavfi", "-i",
                        "sine=frequency=880:sample_rate=48000", "-filter_complex",
                        "[1:a]volume=0.15[t];[0:a][t]amix=inputs=2:duration=first[a]", "-map", "0:v", "-map", "[a]",
                        "-c:v", "copy", "-c:a", "aac", str(p)], check=True)  # fmt: skip
        clips.append(("Speech and tones, 960x540 25 fps", p))
    except Exception as error:  # no Windows voice here
        print("no speech clip:", error)
    return clips


def wait(cond, sec=600):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + sec
    while time.time() < end and not cond():
        QCoreApplication.processEvents()
        time.sleep(0.002)
    return cond()


def measure(app, label, path):
    w = app.workspace
    while w.docs_list:
        w.closeCurrent()
    w.openFiles([str(path)])
    assert wait(lambda: w.loaded and Path(str(w.doc.path)).name == path.name, 60), label
    w.startAnalysis()
    assert wait(lambda: app.studio.screen == "workspace" and not w.needsAnalysis, 900), label
    wait(lambda: False, 0.5)
    d = w.doc
    total, fps = d.total, d.fps or 30.0

    # Seek to frames not seen yet (before playing: afterwards everything is in the cache)
    seeks = []
    random.seed(4)
    for target in random.sample(range(5, max(6, total - 5)), min(8, max(1, total - 10))):
        before = w.view.url
        t0 = time.perf_counter()
        w.seek(target, False)
        if wait(lambda before=before, target=target: w.view.url != before and w.frameIndex == target, 10):
            seeks.append((time.perf_counter() - t0) * 1000)
    w.seek(0, False)
    wait(lambda: w.frameIndex == 0, 5)
    wait(lambda: False, 0.3)

    # Play from the start to the end, timing the interface thread's work for each frame shown
    shown, ui_ms = [], []
    original = w._show_played

    def timed():
        t0 = time.perf_counter()
        original()
        t1 = time.perf_counter()
        ui_ms.append((t1 - t0) * 1000)
        shown.append((t1, w.frameIndex))

    w._show_played = timed
    mem0, _ = memory_mb()
    try:
        started = time.perf_counter()
        w.togglePlay()
        wait(lambda: w.playing, 10)
        wait(lambda: not w.playing, total / fps * 3 + 30)
        seconds = time.perf_counter() - started
    finally:
        w._show_played = original
    mem1, peak = memory_mb()
    frames = len({i for _, i in shown})
    gaps = [(b[0] - a[0]) * 1000 for a, b in zip(shown, shown[1:])]
    row = {
        "clip": label,
        "frames": total,
        "fps_source": fps,
        "shown": frames,
        "dropped": total - frames,
        "fps": frames / seconds if seconds else 0,
        "gap_p95": statistics.quantiles(gaps, n=20)[18] if len(gaps) > 20 else max(gaps or [0]),
        "gap_max": max(gaps or [0]),
        "ui_ms": statistics.mean(ui_ms) if ui_ms else 0,
        "ui_max": max(ui_ms or [0]),
        "seek_ms": statistics.median(seeks) if seeks else float("nan"),
        "seek_max": max(seeks or [float("nan")]),
        "mem": mem1 - mem0,
        "peak": peak,
        "av": getattr(w, "avOffsetMs", None),
    }
    return row


def long_run(app, folder, minutes=20):
    """--long: a 20-minute video played from start to end; the memory every 30 s must stay flat once the preview
    memory (the render cache, bounded by its setting) is full. Returns (samples [(s, MB)], growth after warm-up)."""
    part = folder / "part.mp4"
    media.make_video(part, w=640, h=360, fps=25, seconds=20)
    p = folder / "long.mp4"
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-stream_loop", str(minutes * 3 - 1), "-i", str(part),
                    "-c", "copy", str(p)], check=True)  # fmt: skip
    w = app.workspace
    while w.docs_list:
        w.closeCurrent()
    w.openFiles([str(p)])
    assert wait(lambda: w.loaded, 60)
    w.startAnalysis()
    assert wait(lambda: app.studio.screen == "workspace" and not w.needsAnalysis, 3600)
    w.seek(0, False)
    wait(lambda: w.frameIndex == 0, 10)
    samples, started = [], time.perf_counter()
    w.togglePlay()
    wait(lambda: w.playing, 10)
    while w.playing:
        wait(lambda: not w.playing, 30)
        samples.append((time.perf_counter() - started, memory_mb()[0]))
        print(f"   {samples[-1][0]:.0f} s: {samples[-1][1]:.0f} MB, frame {w.frameIndex}", flush=True)
    warm = [m for s, m in samples if s >= 120]
    growth = (warm[-1] - warm[0]) if len(warm) > 1 else float("nan")
    return samples, growth


def main():
    quick = "--quick" in sys.argv
    if "--long" in sys.argv:
        from studio.app import App

        app = App(["bench"])
        app.studio.setPref("tutorial_seen", True)
        app.studio.setPref("advanced", True)
        samples, growth = long_run(app, Path(tempfile.mkdtemp(prefix="rs_playback_long_")))
        print(f"20-minute playback: memory after the 2-minute warm-up changed by {growth:+.0f} MB "
              f"(first {samples[0][1]:.0f} MB, peak {max(m for _, m in samples):.0f} MB)", flush=True)  # fmt: skip
        if "--append" in sys.argv:
            with open(ROOT / "benchmarks" / "results.md", "a", encoding="utf-8") as f:
                f.write(f"\n20-minute playback (640x360 25 fps, synthetic): memory after the 2-minute warm-up "
                        f"{growth:+.0f} MB; peak {max(m for _, m in samples):.0f} MB.\n")  # fmt: skip
        sys.stdout.flush()
        os._exit(0)
    folder = Path(tempfile.mkdtemp(prefix="rs_playback_clips_"))
    clips = make_clips(folder, quick)
    from studio.app import App

    app = App(["bench"])
    app.studio.setPref("tutorial_seen", True)
    app.studio.setPref("advanced", True)
    app.window.resize(1600, 1000)
    rows = []
    for label, path in clips:
        try:
            r = measure(app, label, path)
        except Exception as error:
            print("FAILED", label, error, flush=True)
            continue
        rows.append(r)
        print(
            f"{r['clip']}: {r['shown']} of {r['frames']} frames ({r['dropped']} dropped), {r['fps']:.1f} fps "
            f"(source {r['fps_source']:.0f}); gaps p95 {r['gap_p95']:.0f} ms, max {r['gap_max']:.0f} ms; interface "
            f"{r['ui_ms']:.1f} ms per frame (max {r['ui_max']:.0f}); seek {r['seek_ms']:.0f} ms (max "
            f"{r['seek_max']:.0f}); memory +{r['mem']:.0f} MB (peak {r['peak']:.0f} MB)"
            + (f"; sound / picture {r['av']:.0f} ms" if r["av"] is not None else "; no sound"),
            flush=True,
        )
    if "--append" in sys.argv:
        label = sys.argv[sys.argv.index("--append") + 1]
        cpu = os.environ.get("PROCESSOR_IDENTIFIER", "")
        lines = [
            "",
            f"## {time.strftime('%Y-%m-%d')}: playback, {label} (benchmarks/playback_bench.py)",
            "",
            f"Machine: {cpu}, {os.cpu_count()} logical cores. Offscreen window 1600 x 1000, synthetic clips.",
            "",
            "| Clip | Shown / frames | fps (source) | Gaps p95 / max | Interface per frame | Seek (unseen) "
            "| Memory | Sound / picture |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for r in rows:
            av = f"{r['av']:.0f} ms" if r["av"] is not None else "no sound"
            lines.append(
                f"| {r['clip']} | {r['shown']} / {r['frames']} | {r['fps']:.1f} ({r['fps_source']:.0f}) | "
                f"{r['gap_p95']:.0f} / {r['gap_max']:.0f} ms | {r['ui_ms']:.1f} ms (max {r['ui_max']:.0f}) | "
                f"{r['seek_ms']:.0f} ms (max {r['seek_max']:.0f}) | +{r['mem']:.0f} MB, peak {r['peak']:.0f} MB | {av} |"
            )
        with open(ROOT / "benchmarks" / "results.md", "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
