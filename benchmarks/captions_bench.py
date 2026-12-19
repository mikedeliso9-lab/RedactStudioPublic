"""Captions: speed AND accuracy per backend, on synthetic speech with a known script (Windows' offline voice, nothing
downloaded). For the "same accuracy" rule of the faster-captions run: a speed-up is kept only if the word error rate
is not worse by more than 0.5 percentage points and the recall of names and numbers (what speech redaction needs) is
not lower at all.

Clips (each sentence's place in the sound is known): 1, 5 and 10 minutes of speech; speech with long silences and
music between the sentences; sentences full of names, numbers and places.
Per backend: x real time (sound length / time to transcribe), peak memory, word error rate, name / number recall,
and word times (the share of words whose start and end lie inside a spoken sentence, 0.25 s margin).

Run:  .venv\\Scripts\\python benchmarks/captions_bench.py [--backends cpu,cpu-batched,cuda,cuda-batched,cpu-8]
          [--clips 1,5,10,music,names] [--append "label"]
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import make_speech  # noqa: E402
from stress import memory_mb  # noqa: E402

from engine import transcribe  # noqa: E402

FFMPEG = shutil.which("ffmpeg") or str(ROOT / "ffmpeg.exe")
GAP = 0.6
NAMES = [  # names, numbers and places: what speech redaction must find
    "My name is Sarah Johnson and my brother is David Miller.",
    "We moved from Chicago to Rotterdam in twenty nineteen.",
    "Her phone number is 555 0187 and her flat is number 42.",
    "The meeting with Peter Nowak is at the Grand Hotel in Vienna.",
    "Send the forms to 17 Elm Street, Springfield, before the 3rd of June.",
    "Doctor Emily Carter works at Saint Mary's Hospital in Boston.",
]
KEYS = ["sarah", "johnson", "david", "miller", "chicago", "rotterdam", "555", "0187", "42", "peter", "nowak", "vienna",
        "17", "elm", "springfield", "emily", "carter", "mary", "boston"]  # fmt: skip


def norm_words(text):
    t = text.lower().replace("'s", "s")
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    return t.split()


def wer(ref, hyp):
    r, h = norm_words(ref), norm_words(hyp)
    prev = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        cur = [i] + [0] * len(h)
        for j in range(1, len(h) + 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r[i - 1] != h[j - 1]))
        prev = cur
    return prev[-1] / max(1, len(r))


def recall(hyp, times=1):
    """The share of the key names / numbers heard (each must appear as often as it was said)."""
    words = norm_words(hyp)
    joined = "".join(words)
    found = 0
    for k in KEYS:
        n = words.count(k) if not k.isdigit() else joined.count(k)
        found += min(n, times)
    return found / (len(KEYS) * times)


def wav_seconds(p):
    with wave.open(str(p)) as w:
        return w.getnframes() / w.getframerate()


def build(folder, name, sentences, minutes=None, silence=0.0, music=False):
    """A sound file of the sentences (each said once, GAP s apart; with silence / music between them if asked),
    looped to `minutes`. Returns (path, script, [(start, end) of every sentence], seconds)."""
    parts, spans, t = [], [], 0.0
    for n, s in enumerate(sentences):
        wav = folder / f"{name}_{n}.wav"
        if not wav.exists() and not make_speech.say(s, wav):
            raise RuntimeError("no offline Windows voice")
        d = wav_seconds(wav)
        parts.append((wav, d))
        spans.append((t, t + d))
        t += d + GAP + silence + (8.0 if music else 0.0)
    one = folder / f"{name}_once.wav"
    inputs, filters = [], []
    for n, (p, _) in enumerate(parts):
        inputs += ["-i", str(p)]
        pad = GAP + silence
        chain = f"[{n}:a]aresample=16000,aformat=channel_layouts=mono,apad=pad_dur={pad}"
        if music:  # 8 s of chords after each sentence (no words in it)
            chain += f"[s{n}];aevalsrc='0.08*sin(2*PI*220*t)+0.06*sin(2*PI*277*t)+0.06*sin(2*PI*330*t)':s=16000:d=8[m{n}];[s{n}][m{n}]concat=n=2:v=0:a=1"
        filters.append(chain + f"[a{n}]")
    filters.append("".join(f"[a{n}]" for n in range(len(parts))) + f"concat=n={len(parts)}:v=0:a=1[out]")
    subprocess.run([FFMPEG, "-y", "-v", "error", *inputs, "-filter_complex", ";".join(filters), "-map", "[out]",
                    "-ar", "16000", "-ac", "1", str(one)], check=True)  # fmt: skip
    period = wav_seconds(one)
    script = " ".join(sentences)
    if minutes is None:
        return one, script, spans, period
    loops = max(1, round(minutes * 60 / period))
    out = folder / f"{name}_{minutes}min.wav"
    subprocess.run([FFMPEG, "-y", "-v", "error", "-stream_loop", str(loops - 1), "-i", str(one), "-c", "copy",
                    str(out)], check=True)  # fmt: skip
    all_spans = [(a + k * period, b + k * period) for k in range(loops) for a, b in spans]
    return out, " ".join([script] * loops), all_spans, period * loops


def timing(words, spans, margin=0.25):
    """The share of words whose start and end lie inside a spoken sentence."""
    if not words:
        return 0.0
    ok = 0
    j = 0
    for w in words:
        while j < len(spans) and spans[j][1] + margin < w.start:
            j += 1
        if j < len(spans) and spans[j][0] - margin <= w.start and w.end <= spans[j][1] + margin:
            ok += 1
    return ok / len(words)


BACKENDS = {
    "cpu": transcribe.Backend(),
    "cpu-8": transcribe.Backend(threads=os.cpu_count() // 2 or 4),  # physical cores (SMT on: half the logical)
    "cpu-batched": transcribe.Backend(batched=True),
    "cuda": transcribe.Backend(device="cuda", compute_type="float16"),
    "cuda-batched": transcribe.Backend(device="cuda", compute_type="float16", batched=True),
}


def run(backend_name, clip):
    path, script, spans, seconds = clip
    backend = BACKENDS[backend_name]
    transcribe.load_model(backend=backend)  # (not timed: loaded once per backend in the app)
    peak = [memory_mb()[0]]
    done = threading.Event()

    def sample():
        while not done.wait(1.0):
            peak.append(memory_mb()[0])

    threading.Thread(target=sample, daemon=True).start()
    t0 = time.perf_counter()
    words, lang = transcribe.transcribe(path, "en", backend=backend)
    took = time.perf_counter() - t0
    done.set()
    text = "".join(w.text for w in words)
    times = script.lower().count("sarah") or 1
    return {
        "backend": backend_name,
        "xrt": seconds / took,
        "seconds": took,
        "wer": wer(script, text) * 100,
        "recall": recall(text, times) * 100 if "sarah" in script.lower() else None,
        "timing": timing(words, spans) * 100,
        "mem": max(peak),
        "words": len(words),
    }


def main():
    args = sys.argv[1:]
    names = (args[args.index("--backends") + 1] if "--backends" in args else "cpu,cuda").split(",")
    which = (args[args.index("--clips") + 1] if "--clips" in args else "1,5,10,music,names").split(",")
    if "cuda" in "".join(names) and not transcribe.cuda_ready():
        print("No NVIDIA graphics card with the CUDA libraries here: the cuda backends are left out.")
        names = [n for n in names if not n.startswith("cuda")]
    folder = Path(tempfile.mkdtemp(prefix="rs_capbench2_"))
    clips = {}
    for c in which:
        if c.isdigit():
            clips[f"{c} min speech"] = build(folder, "talk", make_speech.SENTENCES, minutes=int(c))
        elif c == "music":
            clips["silences + music"] = build(folder, "music", make_speech.SENTENCES, silence=10.0, music=True)
        elif c == "names":
            clips["names + numbers"] = build(folder, "names", NAMES, minutes=2)
    rows = []
    for b in names:
        for label, clip in clips.items():
            r = run(b, clip)
            r["clip"] = label
            rows.append(r)
            print(f"{b:13} {label:18} {r['xrt']:5.2f}x real time ({r['seconds']:.0f} s), WER {r['wer']:.1f} %, "
                  + (f"names/numbers {r['recall']:.0f} %, " if r["recall"] is not None else "")
                  + f"word times {r['timing']:.0f} %, memory {r['mem']:.0f} MB", flush=True)  # fmt: skip
    (folder / "results.json").write_text(json.dumps(rows, indent=1))
    if "--append" in args:
        label = args[args.index("--append") + 1]
        lines = ["", f"## {time.strftime('%Y-%m-%d')}: captions, {label} (benchmarks/captions_bench.py)", "",
                 f"Machine: {os.environ.get('PROCESSOR_IDENTIFIER', '')}, {os.cpu_count()} logical cores. Whisper "
                 "medium, beam 5, voice activity filter on. Speech: Windows' offline voice (synthetic).", "",
                 "| Backend | Clip | x real time | Word error rate | Names / numbers | Word times | Memory |",
                 "|---|---|---|---|---|---|---|"]  # fmt: skip
        for r in rows:
            rec = f"{r['recall']:.0f} %" if r["recall"] is not None else "-"
            lines.append(f"| {r['backend']} | {r['clip']} | {r['xrt']:.2f}x | {r['wer']:.1f} % | {rec} | "
                         f"{r['timing']:.0f} % | {r['mem']:.0f} MB |")  # fmt: skip
        with open(ROOT / "benchmarks" / "results.md", "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
