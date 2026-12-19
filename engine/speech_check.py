"""The speech check after an export: each redacted word is listened for again in the SAVED video (a short window
around it is transcribed), and must be gone. The result goes on the receipt ("Speech check: 6 words muted, 0 still
audible")."""

from __future__ import annotations

import re

import numpy as np

from engine.captions import Word
from engine.speech import FADE, RATE, merged, read_audio

WINDOW = 1.0  # seconds of context on each side (Whisper needs some to hear a word)
SILENT = 0.01  # RMS below this: nothing can be heard
EDGE = FADE + 0.05  # seconds left out at each end of a silenced stretch: its fades, and a frame of rounding (trim)


def sound_is_redacted(audio48: np.ndarray, start: float, end: float, mode: str) -> bool:
    """The sound in a word's time is what redaction leaves: (near) silence, or for a bleep, almost all energy in the
    bleep tone. Whisper alone can't prove a word is gone: in a silent gap it sometimes writes the likely word (a
    name said elsewhere in the video), so a word counts as still audible only if BOTH tests say so."""
    both = audio48[int(start * RATE) : int(end * RATE)]
    if both.shape[0] < 32:
        return True
    # Each channel on its own (never their average: a voice in opposite phase on left and right averages to silence)
    levels = np.sqrt(np.mean(both.astype(np.float64) ** 2, axis=0))
    part = both[:, int(np.argmax(levels))]
    rms = float(levels.max())
    if rms < SILENT:
        return True
    if mode != "bleep":
        return False
    spectrum = np.abs(np.fft.rfft(part)) ** 2
    freqs = np.fft.rfftfreq(part.size, 1 / RATE)
    band = spectrum[(freqs > 900) & (freqs < 1100)].sum()
    return band / max(spectrum.sum(), 1e-12) > 0.9


def _norm(text: str) -> str:
    return re.sub(r"[^\w]", "", text.lower())


def check_redactions(saved, words: list[Word], language: str = "", model=None, mode: str = "mute") -> dict:
    """{"muted": n, "audible": [words still heard], "checked": n} for every redacted word of the export."""
    redacted = [w for w in words if w.redacted and _norm(w.clean)]
    result = {"muted": len(redacted), "audible": [], "checked": 0}
    if not redacted:
        return result
    audio = read_audio(saved, rate=16000)  # both channels: a mono mix can cancel a voice (opposite phase)
    audio48 = read_audio(saved)
    if audio is None or audio48 is None:
        result["error"] = "the saved video has no sound to check"
        return result
    if model is None:
        from engine.transcribe import load_model

        model = load_model()
    spans = merged([(w.start, w.end) for w in redacted], WINDOW)
    for a, b in spans:
        both = audio[int(a * 16000) : int(b * 16000)].astype(np.float32)
        same = both.shape[1] == 1 or np.allclose(both[:, 0], both[:, -1], atol=1e-3)
        heard = set()
        for ch in [0] if same else range(both.shape[1]):  # different channels: each one is listened to
            part = both[:, ch]
            if part.size < 16000:  # (a short stretch, at the very start or end: padded with silence, never skipped)
                part = np.pad(part, (0, 16000 - part.size))
            segments, _ = model.transcribe(part, language=language or None, word_timestamps=False, beam_size=5,
                                           vad_filter=False, condition_on_previous_text=False)  # fmt: skip
            heard |= {_norm(x) for s in segments for x in s.text.split()}
        for w in redacted:
            if a <= w.start and w.end <= b:
                result["checked"] += 1
                # the word's own time, a little inside its edges (the safety margin is muted too)
                inner_a, inner_b = w.start + 0.03, max(w.start + 0.04, w.end - 0.03)
                if _norm(w.clean) in heard and not sound_is_redacted(audio48, inner_a, inner_b, mode):
                    result["audible"].append(w.clean)
    return result


WINDOW_S, HOP_S = 0.05, 0.025  # the silence check measures short windows: a burst of voice in a long stretch counts


def loudest(part: np.ndarray, rate: int = RATE) -> float:
    """The highest RMS of any short window (WINDOW_S, every HOP_S) in any channel of part (n, channels)."""
    if part.size == 0:
        return 0.0
    power = (part.astype(np.float64) ** 2).max(axis=1)  # the louder channel at each sample
    w, hop = max(1, int(WINDOW_S * rate)), max(1, int(HOP_S * rate))
    if len(power) <= w:
        return float(np.sqrt(power.mean()))
    total = np.concatenate([[0.0], np.cumsum(power)])
    starts = np.arange(0, len(power) - w + 1, hop)
    if starts[-1] != len(power) - w:  # the last window ends at the last sample: a word at the very end counts
        starts = np.append(starts, len(power) - w)
    # (a difference of two big sums can be a hair below 0 in silence: never the square root of a negative number)
    return float(np.sqrt(np.maximum((total[starts + w] - total[starts]) / w, 0.0).max()))


def check_silence(saved, ranges, exclude=()) -> dict:
    """Silence ("Replace the voice with silence"): the SAVED sound must be (near) silent in every stretch (None: the
    whole video): no short window anywhere in it reaches SILENT. Left out: the fades at a stretch's edges (EDGE, less
    for a short stretch), anything after the sound's end, and `exclude` (bleeped words: the tone is not the voice).
    {"stretches": n, "loud": [[start, end] still with sound], "checked": n}, or with "error" (no sound to check)."""
    result: dict = {"stretches": 1 if ranges is None else len(ranges), "loud": [], "checked": 0}
    audio48 = read_audio(saved)
    if audio48 is None:
        result["error"] = "the saved video has no sound to check"
        return result
    end_all = len(audio48) / RATE
    spans = [(0.0, end_all)] if ranges is None else [(float(a), float(b)) for a, b in ranges]
    skip = merged([(float(x), float(y)) for x, y in exclude])
    for a, b in spans:
        result["checked"] += 1
        b_in = min(b, end_all)  # (past the sound's end there is nothing to hear; its fade-out is at the end)
        if b_in <= a:
            continue
        edge = min(EDGE, (b_in - a) / 4)
        inner_a, inner_b = a + edge, b_in - edge
        part = audio48[int(inner_a * RATE) : int(inner_b * RATE)].copy()
        for x, y in skip:
            lo, hi = max(int((x - inner_a) * RATE), 0), min(int((y - inner_a) * RATE), len(part))
            if hi > lo:
                part[lo:hi] = 0.0
        if loudest(part) >= SILENT:
            result["loud"].append([a, b])
    return result


def describe_silence(result: dict) -> str:
    if "error" in result:
        return f"Silence check: not made ({result['error']})."
    n, loud = result["stretches"], len(result["loud"])
    if loud:
        return f"Silence check: sound found in {loud} of {n} {'stretch' if n == 1 else 'stretches'}."
    return "Silence check: no sound where the voice was replaced with silence."


def describe(result: dict, mode: str = "mute") -> str:
    verb = "bleeped" if mode == "bleep" else "muted"
    n, left = result["muted"], len(result["audible"])
    if n == 0:
        return ""
    if "error" in result:
        return f"Speech check: not made ({result['error']})."
    words = "word" if n == 1 else "words"
    text = f"Speech check: {n} {words} {verb}, {left} still audible"
    unchecked = n - result.get("checked", n)
    if unchecked > 0:
        text += f"; {unchecked} could not be checked"
    return text + "."


__all__ = ["RATE", "check_redactions", "check_silence", "describe", "describe_silence"]
