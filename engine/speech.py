"""Speech redaction in the audio: redacted words muted or bleeped, voice disguise (pitch and formant shift), and
the voice replaced with silence. Audio is decoded with FFmpeg into memory (48 kHz floats), changed here, and written
to a temporary WAV that the export adds to the saved video. Nothing is kept afterwards."""

from __future__ import annotations

import math
import subprocess
from dataclasses import dataclass, field

import numpy as np

from engine.common import FFMPEG_PIPE_INPUT, SOUND_ON_PICTURE_CLOCK, PathLike, ffmpeg_input, find_ffmpeg

RATE = 48000
SAFETY = 0.08  # seconds added before and after each redacted word (word timestamps are not exact)
FADE = 0.01  # short fades at the edges of a muted / bleeped stretch, so it doesn't click
BLEEP_HZ = 1000.0
BLEEP_LEVEL = 0.25


@dataclass
class AudioPlan:
    """What happens to the sound of one export."""

    redact: list[tuple[float, float]] = field(default_factory=list)  # word times (seconds) to remove
    mode: str = "mute"  # "mute" or "bleep"
    disguise: bool = False
    pitch: float = 4.0  # semitones (voice disguise)
    formant: float = 3.0  # semitones (voice disguise)
    disguise_ranges: list[tuple[float, float]] | None = None  # None = the whole video
    silence: bool = False  # replace the voice with silence (the strongest option)
    silence_ranges: list[tuple[float, float]] | None = None  # None = the whole video

    def changes_audio(self) -> bool:
        return bool(self.redact) or self.disguise or self.silence


def _run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), **kw)


HARD_COMP = 0.01  # (SOUND_ON_PICTURE_CLOCK's min_hard_comp: a gap this long or longer is filled with silence)


def sound_start(path: PathLike) -> float | None:
    """How much silence SOUND_ON_PICTURE_CLOCK puts in front of this file's sound (its first sound sample's time; 0.0
    when it is below HARD_COMP or there is no sound; None when it can't be told: FFmpeg missing, failing or too slow).
    Transcripts made before the sound was read on the picture's clock are moved by this (studio/projects.py)."""
    import re

    ffmpeg = find_ffmpeg()
    if ffmpeg is None:
        return None
    try:
        r = _run([ffmpeg, "-hide_banner", "-nostdin", *ffmpeg_input(path), "-map", "0:a:0", "-af", "ashowinfo",
                  "-frames:a", "1", "-f", "null", "-"], timeout=60)  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.search(rb"pts_time:\s*(-?[0-9.]+)", r.stderr or b"")
    if m is None:  # (no sound stream: nothing to move; anything else: can't tell)
        return 0.0 if b"matches no streams" in (r.stderr or b"") else None
    try:
        first = float(m.group(1))
    except ValueError:
        return None
    return first if math.isfinite(first) and first >= HARD_COMP else 0.0


def read_audio(path: PathLike, rate: int = RATE, channels: int = 2) -> np.ndarray | None:
    """The sound of a file as float32 samples (n, channels), or None if it has no sound / FFmpeg is missing."""
    ffmpeg = find_ffmpeg()
    if ffmpeg is None:
        return None
    r = _run(
        [
            ffmpeg,
            "-v",
            "error",
            "-nostdin",
            *ffmpeg_input(path),
            "-vn",
            "-af",
            SOUND_ON_PICTURE_CLOCK,
            "-ac",
            str(channels),
            "-ar",
            str(rate),
            "-f",
            "f32le",
            "-",
        ]
    )
    if r.returncode != 0 or not r.stdout:
        return None
    return _floats(r.stdout, channels).copy()


def pcm16(samples: np.ndarray) -> np.ndarray:
    """Float samples as 16-bit little-endian integers (clipped to full scale)."""
    return (np.clip(samples, -1, 1) * 32767).astype("<i2")


def write_wav(samples: np.ndarray, path: PathLike, rate: int = RATE) -> None:
    """A 16-bit WAV (no metadata chunks)."""
    import wave

    pcm = pcm16(samples)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(samples.shape[1])
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


def merged(ranges: list[tuple[float, float]], margin: float = 0.0) -> list[tuple[float, float]]:
    out: list[list[float]] = []
    for a, b in sorted((max(0.0, a - margin), b + margin) for a, b in ranges):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def _envelope(n: int, rate: int) -> np.ndarray:
    """1 in the middle, short ramps at both ends."""
    env = np.ones(n, np.float32)
    k = min(n // 2, int(FADE * rate))
    if k > 0:
        ramp = np.linspace(0, 1, k, dtype=np.float32)
        env[:k] = ramp
        env[-k:] = ramp[::-1]
    return env


# Blocks: the preview plays the sound in blocks while it is decoded (a whole long video's sound would not fit in
# memory), the export changes it in one piece. Both use the functions below: `start` is where samples[0] is in the
# whole sound (in samples) and `total` the whole sound's length. Every fade and bleep is worked out over its WHOLE
# range and only the part inside the block is applied, so a block comes out exactly as that part of the export.


def _pieces(ranges, rate, start, n, total):
    """For each range: (whole-range start, whole-range end, block slice start, block slice end), in samples."""
    for a, b in ranges:
        i, j = int(a * rate), min(total, int(b * rate))
        if j <= i:
            continue
        lo, hi = max(i, start), min(j, start + n)
        if hi > lo:
            yield i, j, lo - start, hi - start


def redact_words(
    samples: np.ndarray, ranges, mode: str = "mute", rate: int = RATE, margin: float = SAFETY, start: int = 0,
    total: int | None = None,
):  # fmt: skip
    """Mute or bleep every range (with the safety margin). Changes and returns samples (a block: see above)."""
    total = start + len(samples) if total is None else total
    for i, j, p, q in _pieces(merged(ranges, margin), rate, start, len(samples), total):
        env = _envelope(j - i, rate)[start + p - i : start + q - i, None]
        samples[p:q] *= 1 - env  # the speech fades out (to nothing in the middle)
        if mode == "bleep":
            t = np.arange(j - i, dtype=np.float32) / rate  # the whole range's tone (a block gets its own part)
            tone = (BLEEP_LEVEL * np.sin(2 * np.pi * BLEEP_HZ * t)).astype(np.float32)[
                start + p - i : start + q - i, None
            ]
            samples[p:q] += tone * env
    return samples


def silence(samples: np.ndarray, ranges=None, rate: int = RATE, start: int = 0, total: int | None = None):
    """The voice replaced with silence: all of it, or only the ranges (a block: see above)."""
    if ranges is None:
        samples[:] = 0
        return samples
    total = start + len(samples) if total is None else total
    for i, j, p, q in _pieces(merged(ranges), rate, start, len(samples), total):
        samples[p:q] *= 1 - _envelope(j - i, rate)[start + p - i : start + q - i, None]
    return samples


def blend_disguise(
    samples: np.ndarray, changed: np.ndarray, ranges, rate: int = RATE, start: int = 0, total: int | None = None
) -> np.ndarray:
    """Voice disguise put in: `changed` (the disguised sound of the same samples) everywhere, or blended into the
    ranges only (a block: see above). Returns a new array."""
    n = min(len(changed), len(samples))
    if ranges is None:
        out = np.zeros_like(samples)
        out[:n] = changed[:n]
        return out
    out = samples.copy()
    total = start + n if total is None else total
    for i, j, p, q in _pieces(merged(ranges), rate, start, n, total):
        env = _envelope(j - i, rate)[start + p - i : start + q - i, None]
        out[p:q] = samples[p:q] * (1 - env) + changed[p:q] * env
    return out


FORMANT_LIMIT = 6.0  # semitones: the range the "Voice colour" slider offers (TranscriptPanel.qml, -6 to 6)
ATEMPO_MIN, ATEMPO_MAX = 0.5, 2.0  # FFmpeg's atempo filter accepts only this range in one filter


def _atempo(factor: float) -> str:
    """atempo filters that together change the tempo by `factor` (FFmpeg's documented way: one filter per step
    inside its range, so any factor works). A factor inside the range is one filter, as before."""
    steps: list[float] = []
    while factor > ATEMPO_MAX:
        steps.append(ATEMPO_MAX)
        factor /= ATEMPO_MAX
    while factor < ATEMPO_MIN:
        steps.append(ATEMPO_MIN)
        factor /= ATEMPO_MIN
    steps.append(factor)
    return ",".join(f"atempo={s:.6f}" for s in steps)


def disguise_chain(pitch: float, formant: float, rate: int = RATE) -> str:
    """The FFmpeg audio filters of the voice disguise (the export and the preview use the same). The formant is
    kept within FORMANT_LIMIT, so the tempo factor always works."""
    formant = min(FORMANT_LIMIT, max(-FORMANT_LIMIT, float(formant)))
    f = 2 ** (formant / 12)
    p = 2 ** ((pitch - formant) / 12)  # what is left of the pitch change after the formant shift
    return f"asetrate={rate * f:.3f},aresample={rate},{_atempo(1 / f)},rubberband=pitch={p:.6f}:formant=preserved"


def _floats(data: bytes, channels: int) -> np.ndarray:
    """FFmpeg's f32le output as (n, channels). A stream cut off mid-sample (FFmpeg stopped, a damaged file) ends
    with a part of a frame: it is left out, never a crash."""
    whole = len(data) // (4 * channels) * 4 * channels
    return np.frombuffer(data, np.float32, count=whole // 4).reshape(-1, channels)


def disguise(samples: np.ndarray, pitch: float, formant: float, ranges=None, rate: int = RATE) -> np.ndarray:
    """Voice disguise with FFmpeg: the formants (the timbre) move by `formant` semitones (a sample-rate change, then
    the tempo put back), and the pitch ends up `pitch` semitones from the original (rubberband, formants kept).
    It CAN SOMETIMES BE REVERSED. Applied to the whole sound, or blended into the ranges only.
    The original voice goes to FFmpeg through a pipe, never through a file on disk (16-bit, as a WAV would carry it)."""
    ffmpeg = find_ffmpeg()
    if ffmpeg is None:
        raise RuntimeError("ffmpeg is missing")
    channels = str(samples.shape[1])
    r = _run([ffmpeg, "-v", "error", "-f", "s16le", "-ar", str(rate), "-ac", channels, *FFMPEG_PIPE_INPUT,
              "-af", disguise_chain(pitch, formant, rate), "-ac", channels, "-ar", str(rate), "-f", "f32le", "-"],
             input=memoryview(pcm16(samples)))  # fmt: skip
    if r.returncode != 0:
        raise RuntimeError("voice disguise failed: " + r.stderr.decode("utf-8", "replace")[-300:])
    changed = _floats(r.stdout, samples.shape[1])
    return blend_disguise(samples, changed, ranges, rate)


def apply_plan(video: PathLike, plan: AudioPlan, out_wav: PathLike) -> bool:
    """Make the export's sound: True if out_wav was written (False: the file has no sound, keep it as it is)."""
    samples = read_audio(video)
    if samples is None:
        return False
    # Disguise first: its pitch / formant processing spreads sound into the stretches around it, so the silence and
    # the redacted words are put in last and come out exactly silent (or exactly the bleep).
    if plan.disguise:
        samples = disguise(samples, plan.pitch, plan.formant, plan.disguise_ranges)
    if plan.silence:
        samples = silence(samples, plan.silence_ranges)
    if plan.redact:
        samples = redact_words(samples, plan.redact, plan.mode)
    write_wav(samples, out_wav)
    return True


def level(samples: np.ndarray, a: float, b: float, rate: int = RATE) -> float:
    """RMS loudness of a stretch (the checks use it: a muted word is near 0)."""
    part = samples[int(a * rate) : int(b * rate)]
    return float(np.sqrt(np.mean(part**2))) if part.size else 0.0


__all__ = ["AudioPlan", "apply_plan", "disguise", "level", "merged", "read_audio", "redact_words", "silence"]
