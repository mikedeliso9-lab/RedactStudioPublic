"""Developer tool: how fast captions are made, and how much memory it takes, on a long synthetic speech video.
The speech is Windows' own offline voices (tools/make_speech.py), looped by FFmpeg to the length asked for.
Results go to benchmarks/results.md by hand.

Run:  .venv\\Scripts\\python tools/caption_bench.py [minutes]
"""

import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import make_speech  # noqa: E402
from stress import Sampler, memory_mb  # noqa: E402

from engine import transcribe  # noqa: E402


def main():
    minutes = float(sys.argv[1]) if len(sys.argv) > 1 else 10.0
    if not transcribe.available():
        print("The captions pack is not installed (models/whisper-medium).")
        return 1
    folder = Path(tempfile.mkdtemp(prefix="rs_capbench_"))
    clip, text = make_speech.speech_video(folder / "clip.mp4")
    long = folder / "long.mp4"
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg is not None
    subprocess.run(
        [ffmpeg, "-v", "error", "-nostdin", "-stream_loop", "-1", "-i", str(clip),
         "-t", str(minutes * 60), "-c", "copy", str(long)],
        check=True,
    )  # fmt: skip
    print(f"{minutes:g} min of speech: {long}", flush=True)
    sampler = Sampler(every=2.0)
    sampler.stage = "transcribe"
    sampler.start()
    before = memory_mb()[0]
    start = time.time()
    found = transcribe.transcribe(long, "en", lambda f: None, None)
    assert found is not None
    words, lang = found
    took = time.time() - start
    sampler.stop.set()
    peak = max([m for _, _, m in sampler.samples] + [memory_mb()[1]])
    print(f"words {len(words)}  language {lang}")
    print(f"time {took:.0f} s for {minutes * 60:.0f} s of video = {minutes * 60 / took:.2f}x real time")
    print(f"memory before {before:.0f} MB, peak {peak:.0f} MB (includes the model)")
    shutil.rmtree(folder, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
