"""Synthetic speech for the captions tests: Windows' own offline text-to-speech (SAPI, through PowerShell) says known
sentences, and FFmpeg puts the speech into a synthetic video (drawn faces, no real people). Nothing is downloaded.

Run:  .venv\\Scripts\\python tools\\make_speech.py <out folder>
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import make_test_media as m  # noqa: E402

SENTENCES = [
    "Hello and welcome to the city council meeting.",
    "My name is John Smith and I live at 42 Baker Street in London.",
    "You can call me on 555 0134 or send an email to john at example dot com.",
    "The meeting starts on Monday the fifth of May at ten in the morning.",
    "Thank you all for coming today.",
]


def say(text, wav, voice="Microsoft David Desktop", rate=0):
    """Speak `text` into a WAV file with SAPI (offline). Returns False if no voice is available."""
    script = (
        "Add-Type -AssemblyName System.Speech; $v = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"try {{ $v.SelectVoice('{voice}') }} catch {{}}; $v.Rate = {int(rate)}; "
        f"$v.SetOutputToWaveFile('{wav}'); $v.Speak([Console]::In.ReadToEnd()); $v.Dispose()"
    )
    r = subprocess.run(["powershell", "-NoProfile", "-Command", script], input=text, text=True, capture_output=True)
    return r.returncode == 0 and Path(wav).exists() and Path(wav).stat().st_size > 1000


def speech_video(out, sentences=None, w=960, h=540, fps=25, voice="Microsoft David Desktop", gap=0.6):
    """A video of drawn faces with the sentences spoken one after another (gap seconds between them).
    Returns the path and the expected text."""
    sentences = sentences or SENTENCES
    out = Path(out)
    with tempfile.TemporaryDirectory() as tmp:
        parts = []
        for n, s in enumerate(sentences):
            wav = Path(tmp) / f"s{n}.wav"
            if not say(s, wav, voice):
                raise RuntimeError("no offline Windows voice is available")
            parts.append(wav)
        ffmpeg = shutil.which("ffmpeg")
        # join the sentences with a short silence between them
        inputs, filters = [], []
        for n, p in enumerate(parts):
            inputs += ["-i", str(p)]
            filters.append(f"[{n}:a]aresample=48000,apad=pad_dur={gap}[a{n}]")
        concat = "".join(f"[a{n}]" for n in range(len(parts))) + f"concat=n={len(parts)}:v=0:a=1[out]"
        speech = Path(tmp) / "speech.wav"
        assert ffmpeg is not None
        subprocess.run([ffmpeg, "-y", "-v", "error", *inputs, "-filter_complex", ";".join(filters + [concat]),
                        "-map", "[out]", str(speech)], check=True)  # fmt: skip
        import wave

        with wave.open(str(speech)) as wf:
            seconds = wf.getnframes() / wf.getframerate()
        raw = Path(tmp) / "raw.avi"
        writer = cv2.VideoWriter(str(raw), cv2.VideoWriter.fourcc(*"MJPG"), fps, (w, h))
        base = m.background(w, h, 4)
        for i in range(int(seconds * fps) + 1):
            frame = base.copy()
            m.draw_face(frame, int(w * 0.35), int(h * 0.48), 150, 0, 3 * np.sin(i / 20))
            writer.write(frame)
        writer.release()
        assert ffmpeg is not None
        subprocess.run([ffmpeg, "-y", "-v", "error", "-i", str(raw), "-i", str(speech), "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)], check=True)  # fmt: skip
    return out, " ".join(sentences)


if __name__ == "__main__":
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "test_media")
    folder.mkdir(parents=True, exist_ok=True)
    path, text = speech_video(folder / "speech.mp4")
    print(path, "|", text)
