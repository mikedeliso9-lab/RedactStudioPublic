"""The checks after a video export with redacted speech (engine/speech_check.py): the silence check measures the SAVED
sound in every stretch where the voice was replaced with silence; a check that can't run says so (never "0 still
audible"). Synthetic sound only (needs FFmpeg, like the export).

Run:  .venv/Scripts/python -m pytest tests/test_speech_check.py -q
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import speech, speech_check  # noqa: E402
from engine.common import find_ffmpeg  # noqa: E402

pytestmark = pytest.mark.skipif(find_ffmpeg() is None, reason="needs ffmpeg")


def _voice(seconds=4.0):
    t = np.arange(int(speech.RATE * seconds)) / speech.RATE
    mono = (0.3 * np.sin(2 * np.pi * 180 * t)).astype(np.float32)
    return np.stack([mono, mono], 1)


def test_silenced_stretches_pass_and_sound_left_fails(tmp_path):
    ranges = [[0.5, 1.5], [2.5, 3.0]]
    done = tmp_path / "silenced.wav"
    speech.write_wav(speech.silence(_voice(), ranges), done)
    ok = speech_check.check_silence(done, ranges)
    assert ok["checked"] == 2 and ok["loud"] == [] and "error" not in ok
    assert "no sound" in speech_check.describe_silence(ok)
    missed = tmp_path / "missed.wav"
    speech.write_wav(speech.silence(_voice(), ranges[:1]), missed)  # the second stretch was not silenced
    bad = speech_check.check_silence(missed, ranges)
    assert bad["loud"] == [[2.5, 3.0]], bad
    assert "1 of 2 stretches" in speech_check.describe_silence(bad)


def test_whole_video(tmp_path):
    done = tmp_path / "all.wav"
    speech.write_wav(speech.silence(_voice(), None), done)
    assert speech_check.check_silence(done, None)["loud"] == []
    loud = tmp_path / "loud.wav"
    speech.write_wav(_voice(), loud)
    assert speech_check.check_silence(loud, None)["loud"] == [[0.0, 4.0]]


def test_a_check_that_cannot_run_says_so(tmp_path):
    nothing = tmp_path / "no_sound.txt"
    nothing.write_text("not a video")
    silent = speech_check.check_silence(nothing, None)
    assert "error" in silent and "not made" in speech_check.describe_silence(silent)
    words = speech_check.describe({"muted": 3, "audible": [], "checked": 0, "error": "the saved video has no sound"})
    assert "not made" in words and "0 still audible" not in words


def test_stretches_follow_a_trim():
    from studio.captions_export import cut_ranges

    keep = [[0, 30], [60, 120]]  # frames at 30 fps: 0-1 s kept, 1-2 s removed, 2-4 s kept
    assert cut_ranges([[0.5, 2.5]], keep, 30.0) == [[0.5, 1.0], [1.0, 1.5]]  # across the cut: two pieces, joined
    assert cut_ranges([[1.2, 1.8]], keep, 30.0) == []  # inside the removed part: gone


def test_a_short_burst_in_a_long_silence_is_found(tmp_path):
    sound = speech.silence(_voice(60.0), None)
    burst = _voice(2.0) * (0.2 / 0.3)
    sound[30 * speech.RATE : 32 * speech.RATE] = burst  # 2 s of voice left in a minute of silence
    path = tmp_path / "burst.wav"
    speech.write_wav(sound, path)
    assert speech_check.check_silence(path, None)["loud"] == [[0.0, 60.0]]


def test_a_very_short_stretch_is_checked_not_skipped(tmp_path):
    path = tmp_path / "short.wav"
    speech.write_wav(_voice(), path)  # the voice was NOT silenced in [1.0, 1.15]
    got = speech_check.check_silence(path, [[1.0, 1.15]])
    assert got["checked"] == 1 and got["loud"] == [[1.0, 1.15]], got


def test_a_stretch_past_the_end_of_the_sound_is_no_false_alarm(tmp_path):
    path = tmp_path / "end.wav"
    speech.write_wav(speech.silence(_voice(4.0), [[3.0, 4.1]]), path)
    assert speech_check.check_silence(path, [[3.0, 4.1]])["loud"] == []


def test_a_bleep_inside_a_silenced_stretch_is_left_out(tmp_path):
    sound = speech.silence(_voice(), [[1.0, 3.0]])
    sound = speech.redact_words(sound, [(1.8, 2.0)], "bleep")
    path = tmp_path / "bleep.wav"
    speech.write_wav(sound, path)
    assert speech_check.check_silence(path, [[1.0, 3.0]])["loud"] == [[1.0, 3.0]]  # the tone is sound...
    margin = speech.SAFETY + speech.FADE
    assert speech_check.check_silence(path, [[1.0, 3.0]], [(1.8 - margin, 2.0 + margin)])["loud"] == []  # ...not voice


def test_a_voice_in_opposite_phase_on_left_and_right_is_not_silence():
    voice = _voice(1.0)
    voice[:, 1] = -voice[:, 0]  # the average of the two channels is silence; each one alone is loud
    assert not speech_check.sound_is_redacted(voice, 0.1, 0.9, "mute")
    assert speech_check.sound_is_redacted(np.zeros_like(voice), 0.1, 0.9, "mute")


def test_the_report_says_when_some_words_could_not_be_checked():
    text = speech_check.describe({"muted": 3, "audible": [], "checked": 2})
    assert "3 words muted, 0 still audible" in text and "1 could not be checked" in text
    assert "could not" not in speech_check.describe({"muted": 3, "audible": [], "checked": 3})


def test_a_word_in_opposite_phase_is_heard_by_the_whole_check(tmp_path):
    from types import SimpleNamespace

    from engine.captions import Word

    class Ears:  # stands in for Whisper: "hears" the word when what it is given is loud
        def transcribe(self, part, **_):
            loud = float(np.sqrt(np.mean(np.square(part)))) > 0.05
            return ([SimpleNamespace(text=" Anna")] if loud else []), None

    voice = _voice(4.0)
    voice[:, 1] = -voice[:, 0]  # left and right cancel in a mono mix
    saved = tmp_path / "opposite.wav"
    speech.write_wav(voice, saved)
    word = Word(" Anna", 1.5, 2.0, redacted=True)
    result = speech_check.check_redactions(saved, [word], model=Ears())
    assert result["audible"] == ["Anna"], result
    quiet = tmp_path / "quiet.wav"
    speech.write_wav(np.zeros_like(voice), quiet)
    assert speech_check.check_redactions(quiet, [word], model=Ears())["audible"] == []


def test_a_burst_in_the_last_samples_is_measured_and_silence_is_never_nan():
    rate = speech_check.RATE
    part = np.zeros((rate + 1100, 2), np.float32)  # (not a whole number of hops: the last window used to be skipped)
    part[-1000:] = 0.5  # after the end of the last whole hop
    assert speech_check.loudest(part, rate) > 0.1, "a burst in the last samples was not measured"
    quiet = np.full((rate * 3, 1), 1e-9, np.float32)
    quiet[: rate // 2] = 0.9  # big sums first, then near silence: the differences can round below zero
    assert np.isfinite(speech_check.loudest(quiet[rate:], rate))
    assert np.isfinite(speech_check.loudest(quiet, rate))


def test_ffmpeg_output_cut_off_mid_sample_is_read_without_a_crash():
    whole = np.arange(12, dtype=np.float32).tobytes()
    assert speech._floats(whole + b"\x00\x01\x02", 2).shape == (6, 2)
    assert speech._floats(whole[:-4], 2).shape == (5, 2)  # half a frame at the end: left out
    assert speech._floats(b"", 2).shape == (0, 2)
