"""Tests for captions, speech redaction and text styles. Synthetic media only (drawn faces; speech made by Windows'
own offline voices). The transcription tests need the captions pack (models/whisper-medium) and are skipped,
saying so, without it.

Run:  .venv\\Scripts\\python tests/test_captions.py [words in test names]
"""

import os
import re
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from hard_exit import hard_exit  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402

from engine import caption_style, captions, sensitive, speech, transcribe  # noqa: E402
from engine.captions import BreakRules, Word  # noqa: E402

tests = []
SPEECH: dict[str, Any] = {}


def test(fn):
    tests.append(fn)
    return fn


def tmp():
    return Path(tempfile.mkdtemp(prefix="rs_cap_"))


def words_of(text, step=0.35, length=0.3):
    out, t = [], 0.0
    for tok in text.split():
        out.append(Word(" " + tok, t, t + length))
        t += step
    return out


@test
def the_packaged_app_loads_cuda_only_from_its_own_folder():
    import site

    other = tmp()
    (other / "nvidia" / "cublas" / "bin").mkdir(parents=True)  # NVIDIA libraries somewhere else on the computer
    saved = site.getsitepackages, site.getusersitepackages, transcribe.FROZEN
    site.getsitepackages, site.getusersitepackages = (lambda: [str(other)]), (lambda: str(other))
    try:
        transcribe.FROZEN = False
        assert other / "nvidia" / "cublas" / "bin" in transcribe.cuda_folders()  # development: pip's copies
        transcribe.FROZEN = True
        assert all(other not in f.parents for f in transcribe.cuda_folders())  # packaged: never
    finally:
        site.getsitepackages, site.getusersitepackages, transcribe.FROZEN = saved


def speech_clip():
    """The synthetic speech video (made once per run) and its text."""
    if "clip" not in SPEECH:
        import make_speech

        path, text = make_speech.speech_video(tmp() / "speech.mp4")
        SPEECH["clip"] = (path, text)
    return SPEECH["clip"]


def wer(reference, hypothesis):
    """Word error rate (lower case, punctuation and number formatting ignored)."""

    def norm(s):
        s = s.lower().replace("-", " ")
        s = re.sub(r"[^\w\s@]", " ", s)
        return s.split()

    r, h = norm(reference), norm(hypothesis)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = d[j]
            d[j] = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev = cur
    return d[len(h)] / max(1, len(r))


# ---------- A2: the caption data model ----------
@test
def captions_are_broken_into_short_lines_and_never_cross_a_scene_cut():
    ws = words_of("This is a fairly long sentence that should be split into readable caption lines for viewers. " * 3)
    caps = captions.build_captions(ws, BreakRules(max_chars=32), cuts=[4.0])
    for c in caps:
        assert len(c.lines) <= 2 and all(len(line) <= 32 for line in c.lines), c.lines
        assert not (c.start < 4.0 < c.end), (c.start, c.end)  # nothing runs across the cut
        assert c.end - c.start <= 7.0 + 1e-6
    assert " ".join(" ".join(c.lines) for c in caps).split() == " ".join(w.clean for w in ws).split()
    short = captions.build_captions(words_of("Hi."), BreakRules(min_duration=1.0))
    assert short[0].end - short[0].start >= 1.0  # a short caption stays on screen long enough


@test
def captions_can_be_split_merged_and_moved():
    caps = captions.build_captions(words_of("one two three four five six seven eight"), BreakRules(max_chars=60))
    assert len(caps) == 1
    two = captions.split_caption(caps, 0, 1.0)
    assert len(two) == 2 and two[0].end <= two[1].start + 1e-6
    one = captions.merge_captions(two, 0)
    assert len(one) == 1 and one[0].text().split() == caps[0].text().split()
    moved = captions.retime(two, 1, 0.1, 5.0)
    assert moved[1].start >= two[0].end  # kept after its neighbour


@test
def a_word_redacted_later_never_shows_and_a_split_leaves_the_other_captions_alone():
    ws = words_of("Meet Anna here. Then we go home and rest a while now.")
    caps = captions.build_captions(ws, BreakRules(max_chars=20, max_duration=2.0))
    assert len(caps) >= 2 and "Anna" in caps[0].text()
    ws[1].redacted = True  # without refresh_lines: the stored lines still say "Anna"
    assert "Anna" in " ".join(caps[0].lines) and "Anna" not in caps[0].text(), caps[0].text()
    assert captions.REDACT_WORD in caps[0].text(captions.REDACT_WORD)
    before = [list(c.lines) for c in caps]
    t = (caps[-1].words[0].end + caps[-1].words[1].start) / 2
    out = captions.split_caption(caps, len(caps) - 1, t, captions.REDACT_WORD)
    assert [list(c.lines) for c in caps] == before  # the old list (History's) is not changed
    assert all(a is b for a, b in zip(out[:-2], caps[:-1]))  # the other captions are the same objects
    merged = captions.merge_captions(out, 0, captions.REDACT_WORD)
    assert captions.REDACT_WORD in " ".join(merged[0].lines) and "Anna" not in merged[0].text()


@test
def srt_and_vtt_files_hide_redacted_words():
    ws = words_of("My name is John Smith and I live here.")
    ws[3].redacted = True
    caps = captions.build_captions(ws)
    srt, vtt = captions.to_srt(caps), captions.to_vtt(caps)
    assert "John" not in srt and "John" not in vtt and captions.REDACT_BAR in srt
    assert vtt.startswith("WEBVTT")
    blocks = captions.parse_srt(srt)
    assert len(blocks) == len(caps) and abs(blocks[0][0] - caps[0].start) < 0.002
    assert "[redacted]" in captions.to_srt(caps, captions.REDACT_WORD)


# ---------- B1: sensitive words ----------
@test
def sensitive_words_are_found_with_a_reason():
    ws = words_of(
        "My name is John Smith and I live at 42 Baker Street in London. Call me on 555 0134 or mail "
        "john@example.com or visit www.example.org and follow @johnsmith today. John Smith agrees."
    )
    found = sensitive.find_sensitive(ws, "en")
    reasons = {f.reason for f in found}
    for want in ("a street address", "a phone number", "an e-mail address", "a web address",
                 "a social media handle"):  # fmt: skip
        assert want in reasons, (want, [(f.reason, f.text) for f in found])
    if sensitive.load_spacy() is not None:
        assert "a name" in reasons and "a place (city, country)" in reasons, reasons
        name = next(f for f in found if f.reason == "a name")
        assert len(sensitive.same_name_everywhere(ws, name)) == 2  # "Redact all of this name"
    # other languages: patterns only
    nl = sensitive.find_sensitive(words_of("Bel mij op 06 12345678 of mail jan@voorbeeld.nl"), "nl")
    assert {f.reason for f in nl} >= {"a phone number", "an e-mail address"}, [(f.reason, f.text) for f in nl]


@test
def number_plates_with_spaces_or_hyphens_are_found_and_ordinary_text_is_not():
    for plate in ("AB 12 CDE", "AB12 CDE", "AB-123-C"):
        ws = words_of(f"my car is {plate} parked here")  # patterns only: no spaCy needed
        plates = [f for f in sensitive.find_sensitive(ws, "nl") if f.reason == "a number plate"]
        assert len(plates) == 1, (plate, plates)
        last = 3 + len(plate.split()) - 1  # the plate spans every word it is written with
        assert (plates[0].first, plates[0].last) == (3, last), (plate, plates[0])
    for text in ("in 2024", "at 10 30", "the year 1999", "ABC"):
        found = sensitive.find_sensitive(words_of(text), "nl")
        assert not [f for f in found if f.reason == "a number plate"], (text, found)


# ---------- B2 / B3: the audio ----------
@test
def redacted_words_are_muted_or_bleeped_and_the_rest_is_kept():
    s = np.full((speech.RATE * 3, 2), 0.5, np.float32)
    speech.redact_words(s, [(1.0, 1.4)], "mute")
    assert speech.level(s, 1.1, 1.3) < 1e-6 and abs(speech.level(s, 2.2, 2.6) - 0.5) < 1e-6
    assert speech.level(s, 0.95, 1.0) < 0.5  # the safety margin starts before the word
    b = np.zeros((speech.RATE * 3, 2), np.float32)
    speech.redact_words(b, [(1.0, 1.4)], "bleep")
    assert speech.level(b, 1.1, 1.3) > 0.1
    q = np.full((speech.RATE * 2, 2), 0.3, np.float32)
    speech.silence(q)
    assert speech.level(q, 0, 2) == 0.0


@test
def voice_disguise_changes_the_voice_and_can_be_limited_to_ranges():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    t = np.arange(speech.RATE * 2) / speech.RATE
    v = (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)[:, None].repeat(2, 1)
    whole = speech.disguise(v, pitch=4, formant=3)
    assert whole.shape == v.shape and np.abs(whole - v).mean() > 0.05
    part = speech.disguise(v, pitch=4, formant=3, ranges=[(0.5, 1.0)])
    assert np.allclose(part[: int(0.4 * speech.RATE)], v[: int(0.4 * speech.RATE)])  # outside: untouched
    assert (
        np.abs(
            part[int(0.6 * speech.RATE) : int(0.9 * speech.RATE)] - v[int(0.6 * speech.RATE) : int(0.9 * speech.RATE)]
        ).mean()
        > 0.05
    )


@test
def voice_disguise_filters_run_for_every_formant_the_slider_can_send():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    import subprocess

    from engine.common import ffmpeg_input, find_ffmpeg

    ffmpeg = find_ffmpeg()
    assert ffmpeg is not None, "ffmpeg is missing"
    t = np.arange(speech.RATE) / speech.RATE
    src = tmp() / "sine.wav"
    speech.write_wav((0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)[:, None].repeat(2, 1), src)
    for formant in (-20.0, -6.0, 0.0, 3.0, 6.0, 20.0):  # beyond the slider's range too
        chain = speech.disguise_chain(4.0, formant)
        r = subprocess.run(
            [ffmpeg, "-v", "error", "-nostdin", *ffmpeg_input(src), "-af", chain, "-f", "null", "-"],
            capture_output=True,
        )
        assert r.returncode == 0, (formant, chain, r.stderr[-300:])
    # a tempo factor outside FFmpeg's single-filter range is split into steps: 3.17 x (1 / 0.315) and 0.315 both work
    for factor in (3.17, 0.315):
        chain = speech._atempo(factor)
        assert chain.count("atempo=") >= 2, chain
        r = subprocess.run(
            [ffmpeg, "-v", "error", "-nostdin", *ffmpeg_input(src), "-af", chain, "-f", "f32le", "-ac", "1", "-"],
            capture_output=True,
        )
        assert r.returncode == 0, (chain, r.stderr[-300:])
        n = len(r.stdout) // 4
        assert abs(n - speech.RATE / factor) < 0.05 * speech.RATE / factor, (factor, n)  # the length follows the factor


@test
def silenced_and_redacted_stretches_stay_exactly_silent_after_voice_disguise():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    t = np.arange(speech.RATE * 3) / speech.RATE
    v = (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)[:, None].repeat(2, 1)
    d = tmp()
    src, out = d / "voice.wav", d / "out.wav"
    speech.write_wav(v, src)
    plan = speech.AudioPlan(disguise=True, silence=True, silence_ranges=[(0.6, 1.3)], redact=[(2.0, 2.4)])
    assert speech.apply_plan(src, plan, out)
    got = cast(np.ndarray, speech.read_audio(out))
    quiet = 10 ** (-90 / 20)  # -90 dBFS
    # silenced stretch, leaving out the 10 ms fades at its two edges (by design): the old order leaked the voice
    # back into the first and last ~0.1 s of it through the disguise's processing
    assert np.abs(got[int(0.62 * speech.RATE) : int(1.28 * speech.RATE)]).max() < quiet
    assert np.abs(got[int(2.1 * speech.RATE) : int(2.3 * speech.RATE)]).max() < quiet  # muted word
    assert speech.level(got, 0.1, 0.4) > 0.05  # the voice is still there outside them
    # the bleep is exactly the tone, not disguised voice
    bleep = speech.AudioPlan(disguise=True, redact=[(2.0, 2.4)], mode="bleep")
    assert speech.apply_plan(src, bleep, out)
    b = cast(np.ndarray, speech.read_audio(out))
    seg = b[int(2.15 * speech.RATE) : int(2.25 * speech.RATE), 0]
    assert speech.level(b, 2.15, 2.25) > 0.1 and abs(float(seg.max()) - speech.BLEEP_LEVEL) < 0.02


# ---------- C: styles ----------
@test
def style_files_keep_only_style_fields():
    styles, notes = caption_style.load_style_file(
        '{"font": "Bangers", "color": "not a colour", "owner": "Jane Doe", "path": "C:/Users/jane", "size": 0.07}'
    )
    s = styles[0]
    assert s.font == "Bangers" and s.size == 0.07 and s.color == caption_style.CaptionStyle().color
    assert "ignored: owner" in notes and "ignored: path" in notes
    again, _ = caption_style.load_style_file(caption_style.save_style_file(caption_style.PRESETS))
    assert [x.name for x in again] == [x.name for x in caption_style.PRESETS]
    assert len(caption_style.PRESETS) >= 12


@test
def every_preset_renders_and_a_missing_font_falls_back_to_nunito():
    from PySide6.QtGui import QGuiApplication

    from studio import caption_render as cr

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    families = cr.load_caption_fonts(ROOT / "fonts")
    for family in ("Montserrat", "Oswald", "Bebas Neue", "Anton", "Archivo Black", "Playfair Display", "Merriweather",
                   "Roboto Slab", "Space Mono", "JetBrains Mono", "Permanent Marker", "Caveat", "Bangers", "Lobster"):  # fmt: skip
        assert family in families, family
    for folder in (ROOT / "fonts").iterdir():
        if folder.is_dir():
            assert (folder / "OFL.txt").exists() or (folder / "LICENSE.txt").exists(), folder  # licence present
    cap = captions.build_captions(words_of("Hello there, this is a caption."))[0]
    frame = np.full((540, 960, 3), 90, np.uint8)
    for st in caption_style.PRESETS:
        img = cr.render(cap, st, 0.5, 960, 540, animate=False)
        out = cr.composite(frame, img)
        assert np.abs(out.astype(int) - frame).sum() > 1000, st.name  # something was drawn
    _, note = cr.make_font(caption_style.preset("x", font="No Such Font"), 540)
    assert note and "Nunito" in note


# ---------- A1: transcription (needs the captions pack) ----------
@test
def speech_is_transcribed_accurately_with_word_times():
    if not transcribe.available():
        print("   SKIPPED: the captions pack (models/whisper-medium) is not installed")
        return
    path, text = speech_clip()
    stop = threading.Event()
    seen = []
    t0 = time.time()
    words, lang = cast(tuple[list[Word], str], transcribe.transcribe(path, "", seen.append, stop))
    took = time.time() - t0
    hyp = " ".join(w.clean for w in words)
    rate = wer(text, hyp)
    dur = cast(np.ndarray, speech.read_audio(path, 16000, 1)).shape[0] / 16000
    print(f"   language {lang}, word error rate {rate:.1%}, {dur:.1f} s of speech in {took:.1f} s "
          f"({dur / took:.2f}x real time)")  # fmt: skip
    assert lang == "en" and rate < 0.15, (rate, hyp)
    assert seen and seen[-1] == 1.0 and all(a <= b for a, b in zip(seen, seen[1:]))  # progress only goes forward
    assert all(w.start <= w.end for w in words) and all(a.start <= b.start for a, b in zip(words, words[1:]))
    # timing: every word's time lies inside the speech (sound louder than silence there)
    s = cast(np.ndarray, speech.read_audio(path, 16000, 1))[:, 0]
    loud = [np.sqrt(np.mean(s[int(w.start * 16000) : int(w.end * 16000) + 1] ** 2)) for w in words]
    quiet = np.sqrt(np.mean(s[-int(0.4 * 16000) :] ** 2))  # the pause at the end
    inside = np.mean([lv > quiet * 3 for lv in loud])
    print(f"   {inside:.0%} of word times fall on speech")
    assert inside > 0.9


def transcript():
    """The speech clip's words (transcribed once per run)."""
    if "words" not in SPEECH:
        path, _ = speech_clip()
        SPEECH["words"] = transcribe.transcribe(path)
    import copy

    words, lang = cast(tuple[list[Word], str], SPEECH["words"])
    return copy.deepcopy(words), lang


def export_with_captions(options, redact_name=True, path=None, style=None):
    """Export the speech clip (or another video with the same speech) through the real queue path pieces
    (CaptionExport + process_video)."""
    from PySide6.QtGui import QGuiApplication

    import core
    from studio import caption_render as cr
    from studio.captions_export import CaptionExport, snapshot

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    cr.load_caption_fonts(ROOT / "fonts")
    path = path or speech_clip()[0]
    words, lang = transcript()
    if redact_name:
        name = next(f for f in sensitive.find_sensitive(words, lang) if f.reason == "a name")
        for i in range(name.first, name.last + 1):
            words[i].redacted = True
    caps = captions.build_captions(words)
    opts = {**{"burn": True, "track": True, "files": True, "audio_mode": "mute", "redact_as": "bar"}, **options}
    job = CaptionExport(snapshot(words, caps, style or caption_style.PRESETS[0], {}, opts, lang), path)
    report, out = {}, tmp()
    core.process_video(path, out, core.Settings(), lambda m: None, lambda f: None, threading.Event(), None, None,
                       report, job.extras(opts.get("container", ".mp4")))  # fmt: skip
    receipt = {"checkPassed": True, "findings": []}
    job.finish(Path(report["path"]), receipt)
    return Path(report["path"]), receipt, words, caps


@test
def an_export_with_captions_hides_the_redacted_name_everywhere():
    if not transcribe.available():
        print("   SKIPPED: the captions pack is not installed")
        return
    import json
    import subprocess

    import core

    saved, receipt, words, _ = export_with_captions({})
    assert core.video_metadata_found(saved) == [] and core.check_saved(saved)[0]
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                                       "stream=codec_type,codec_name:stream_tags=language", "-of", "json", str(saved)],
                                      capture_output=True, text=True).stdout)["streams"]  # fmt: skip
    assert ("subtitle", "mov_text", "eng") in [(s["codec_type"], s["codec_name"], s.get("tags", {}).get("language"))
                                               for s in probe], probe  # fmt: skip
    track = subprocess.run(["ffmpeg", "-v", "error", "-i", str(saved), "-map", "0:s:0", "-f", "srt", "-"],
                           capture_output=True, text=True, encoding="utf-8").stdout  # fmt: skip
    srt = saved.with_suffix(".srt").read_text(encoding="utf-8")
    vtt = saved.with_suffix(".vtt").read_text(encoding="utf-8")
    for text in (track, srt, vtt):
        assert "John" not in text and "Smith" not in text and captions.REDACT_BAR in text
    assert receipt["captionFiles"] == [saved.with_suffix(".srt").name, saved.with_suffix(".vtt").name]
    audio = cast(np.ndarray, speech.read_audio(saved))
    for w in words:
        if w.redacted:
            assert speech.level(audio, w.start + 0.03, w.end - 0.03) < 0.01, w.clean
    print("  ", receipt["speechCheck"])
    assert receipt["speechCheck"] == "Speech check: 2 words muted, 0 still audible." and receipt["speechOk"]


@test
def the_speech_check_reports_a_word_that_is_still_audible():
    """Negative control: run the check on the ORIGINAL clip, where the name is still spoken: it must be reported."""
    if not transcribe.available():
        print("   SKIPPED: the captions pack is not installed")
        return
    from engine import speech_check

    path, _ = speech_clip()
    words, lang = transcript()
    name = next(f for f in sensitive.find_sensitive(words, lang) if f.reason == "a name")
    for i in range(name.first, name.last + 1):
        words[i].redacted = True
    result = speech_check.check_redactions(path, words, lang)
    assert set(result["audible"]) >= {"John", "Smith"}, result


@test
def the_preview_matches_the_export_for_burned_in_captions():
    """The SAME renderer draws the preview and the export: frames at 20 times compared. The caption area of the saved
    video differs from the preview only by video compression (measured against the compression of the frame
    without captions)."""
    if not transcribe.available():
        print("   SKIPPED: the captions pack is not installed")
        return
    import cv2

    import core
    from studio import caption_render as cr

    styles = [caption_style.preset("fx", outline=4.0, shadow=8.0, glow=10.0, extrude=4.0, box="rounded",
                                   gradient=["#ff5f6d", "#ffc371"], highlight="color", animation="pop_word")]  # fmt: skip
    saved, _, words, caps = export_with_captions({"track": False, "files": False}, redact_name=False)
    path, _ = speech_clip()
    a, b = cv2.VideoCapture(str(path)), cv2.VideoCapture(str(saved))
    fps = a.get(cv2.CAP_PROP_FPS)
    total = int(a.get(cv2.CAP_PROP_FRAME_COUNT))
    diffs, base = [], []
    _ = styles
    for k in range(20):
        index = int((k + 0.5) * total / 20)
        a.set(cv2.CAP_PROP_POS_FRAMES, index)
        b.set(cv2.CAP_PROP_POS_FRAMES, index)
        ok1, raw = a.read()
        ok2, out = b.read()
        if not (ok1 and ok2):
            continue
        t = index / fps
        c = captions.caption_at(caps, t)
        img = cr.render(c, caption_style.PRESETS[0], t, raw.shape[1], raw.shape[0], True) if c else None
        if img is None:
            continue
        preview = cr.composite(raw, img)  # what the workspace shows (no face covers here: the drawn face is far up)
        alpha = cr.composite(np.zeros_like(raw), img).max(axis=2) > 0
        if not alpha.any():
            continue
        diffs.append(float(np.abs(preview.astype(int) - out.astype(int))[alpha].mean()))
        base.append(float(np.abs(raw.astype(int) - out.astype(int))[~alpha].mean()))
    print(f"   {len(diffs)} frames with captions: preview vs export in the caption area {np.mean(diffs):.2f} levels; "
          f"compression alone elsewhere {np.mean(base):.2f}")  # fmt: skip
    assert len(diffs) >= 10 and np.mean(diffs) < max(4.0, 3 * np.mean(base)), (diffs, base)
    _ = core


@test
def a_preset_change_moves_smoothly_from_the_old_style_to_the_new():
    a = caption_style.PRESETS[0]  # a bar behind the text
    b = caption_style.preset("b", color="#000000", size=0.1, box="none", weight=400, gradient=["#ff0000", "#00ff00"])
    assert caption_style.blend(a, b, 0.0) == caption_style.CaptionStyle(**{**a.__dict__, "name": "b"})
    assert caption_style.blend(a, b, 1.0).box_opacity == 0.0  # the bar has faded out...
    end = caption_style.blend(a, b, 1.0)
    assert (end.color, end.size, end.weight, end.gradient) == (b.color, b.size, b.weight, b.gradient)
    mid = caption_style.blend(a, b, 0.5)
    assert mid.color == "#808080" and abs(mid.size - (a.size + b.size) / 2) < 1e-9 and mid.weight == 550
    assert mid.box == "bar" and abs(mid.box_opacity - a.box_opacity / 2) < 1e-9
    assert mid.gradient == ["#ff0000", "#00ff00"] and caption_style.blend(a, b, 0.4).gradient == []


QT: dict[str, Any] = {}


def studio_app() -> Any:
    """The real app (offscreen, its own data folder) with the synthetic speech video open."""
    if "app" not in QT:
        from PySide6.QtCore import QCoreApplication

        os.environ.pop("REDACTSTUDIO_DEV", None)
        os.environ["REDACTSTUDIO_DATA"] = tempfile.mkdtemp(prefix="rs_cap_data_")
        from PySide6.QtGui import QGuiApplication

        from studio import privacy
        from studio.app import App

        qt = QGuiApplication.instance()  # made by an earlier test here (the renderer needs one)
        if qt is not None:  # what App does itself when it makes the application
            from studio.jobs import start_poster

            privacy.harden_environment()
            start_poster()
        a = App(["test"], qt=qt)
        a.studio.setPref("tutorial_seen", True)
        a.studio.setPref("advanced", True)
        path, _ = speech_clip()
        a.workspace.openFiles([str(path)])
        deadline = time.time() + 30
        while time.time() < deadline and not a.workspace.loaded:
            QCoreApplication.processEvents()
            time.sleep(0.02)
        assert a.workspace.loaded
        QT["app"] = a
    return QT["app"]


def give_captions(a, text):
    from studio.captions_ctl import doc_cap

    words = words_of(text)
    c = doc_cap(a.workspace.doc)
    c.words, c.language = words, "English"
    c.findings = sensitive.find_sensitive(words, "en")
    c.captions = captions.build_captions(words)
    a.captions._commit("Captions made")
    return c


@test
def the_transcript_actions_change_the_captions_and_are_history_steps():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    a = studio_app()
    ctl = a.captions
    c = give_captions(a, "My name is John Smith. Later John Smith called again from London.")
    flagged = ctl.unresolved
    assert flagged >= 3, [f.reason for f in c.findings]
    first_name = next(f for f in c.findings if c.words[f.first].clean == "John")
    # F8 goes to the first word to check, then on; handled words are skipped
    t1 = ctl.nextSensitive(-1.0, 1)
    assert t1 == c.words[first_name.first].start
    ctl.redact(first_name.first, first_name.last, True)
    assert all(c.words[i].redacted for i in range(first_name.first, first_name.last + 1))
    assert ctl.nextSensitive(-1.0, 1) > t1
    assert ctl.unresolved == flagged - 1
    assert captions.REDACT_BAR in c.captions[0].text()
    # Redact everywhere: the second "John Smith" too
    ctl.redactAllOf(first_name.first, first_name.last)
    assert sum(1 for w in c.words if w.redacted) == 4
    # OK to keep: London stays, and is no longer "to check"
    london = next(i for i, w in enumerate(c.words) if w.clean.strip(".,") == "London")
    ctl.keep(london, london, True)
    assert ctl.unresolved == 0 and ctl.nextSensitive(-1.0, 1) == -1.0
    # Each action is one History step; Undo brings the words back
    for _ in range(3):
        a.workspace.undo()
    from studio.captions_ctl import doc_cap

    c = doc_cap(a.workspace.doc)
    assert not any(w.redacted or w.keep for w in c.words)
    # Split at a time, then merge again
    n = len(c.captions)
    ctl.splitAt(c.words[2].start + 0.01)
    assert len(doc_cap(a.workspace.doc).captions) == n + 1
    ctl.merge(0)
    assert len(doc_cap(a.workspace.doc).captions) == n


@test
def the_style_gallery_is_drawn_on_the_redacted_frame_never_the_original():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from PySide6.QtCore import QCoreApplication

    a = studio_app()
    give_captions(a, "Hello there, this is a test of the gallery.")
    d = a.workspace.doc
    a.workspace.render()
    deadline = time.time() + 10
    while time.time() < deadline and getattr(d, "redacted_frame", None) is None:
        QCoreApplication.processEvents()
        time.sleep(0.02)
    index, shown = d.redacted_frame
    raw = d.raw[1]
    assert shown is not raw  # the faces were redacted on a copy
    # The eyedropper reads the frame as shown: in the middle of the drawn face it gets the redacted colour
    import cv2

    small = cv2.resize(raw, (shown.shape[1], shown.shape[0]), interpolation=cv2.INTER_AREA)
    assert float(np.abs(small.astype(int) - shown.astype(int)).mean()) > 0.5


@test
def the_preview_moves_captions_off_a_face_exactly_as_the_export_does():
    """render() gives the overlay its covers at the picture's scale: a quarter-size preview must avoid the face
    where it is on that picture (the preview used to shrink the covers a second time and miss it)."""
    from types import SimpleNamespace

    from PySide6.QtGui import QGuiApplication

    from engine.redaction import Cover
    from studio import caption_render as cr
    from studio.captions_ctl import CapDoc, Captions

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    cr.load_caption_fonts(ROOT / "fonts")
    words = [Word(" Hello", 0.0, 0.6), Word(" there", 0.7, 1.1)]
    doc = SimpleNamespace(video=True, fps=30.0, width=1920, height=1080, trim=None, total=300,
                          cap=CapDoc(words=words, captions=captions.build_captions(words), shown=True))  # fmt: skip
    ctl = SimpleNamespace(_changing=None, _redact_as=Captions._redact_as)  # only what overlay() reads
    draw = cast(Any, Captions.overlay(cast(Any, ctl), doc))
    frame = np.full((270, 480, 3), 90, np.uint8)  # the preview, a quarter of 1920 x 1080
    face = Cover(240, 225, 300, 80)  # over the bottom caption, at the preview's scale (as render() gives it)
    shown = draw(frame.copy(), 9, [face])
    k = doc.cap.captions[0]
    style = doc.cap.style
    avoided = cr.composite(
        frame.copy(), cr.render(k, style, 0.3, 480, 270, True, [(240, 225, 300, 80)], ctl._redact_as(doc.cap))
    )
    plain = cr.composite(frame.copy(), cr.render(k, style, 0.3, 480, 270, True, [], ctl._redact_as(doc.cap)))
    assert not np.array_equal(avoided, plain)  # the face really moves the caption
    assert np.array_equal(shown, avoided)


@test
def a_trimmed_preview_never_shows_a_word_said_in_a_removed_part():
    """As the export (captions_export: keep_words): "there" is said at 0.7 s, in the removed 0.5-1.0 s."""
    from types import SimpleNamespace

    from PySide6.QtGui import QGuiApplication

    from engine.edit import keep_words
    from studio import caption_render as cr
    from studio.captions_ctl import CapDoc, Captions

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    cr.load_caption_fonts(ROOT / "fonts")
    words = [Word(" Hello", 0.0, 0.6), Word(" there", 0.7, 1.1)]
    keep = [[0, 15], [30, 300]]
    doc = SimpleNamespace(video=True, fps=30.0, width=480, height=270, trim={"keep": keep}, total=300,
                          cap=CapDoc(words=words, captions=captions.build_captions(words), shown=True))  # fmt: skip
    ctl = SimpleNamespace(_changing=None, _redact_as=Captions._redact_as)
    frame = np.full((270, 480, 3), 90, np.uint8)
    shown = cast(Any, Captions.overlay(cast(Any, ctl), doc))(frame.copy(), 9, [])
    marker = ctl._redact_as(doc.cap)
    k = keep_words(doc.cap.captions, keep, 30.0, marker)[0]
    assert [w.clean for w in k.words] == ["Hello"], k.words
    expected = cr.composite(frame.copy(), cr.render(k, doc.cap.style, 0.3, 480, 270, True, [], marker))
    whole = cr.composite(frame.copy(), cr.render(doc.cap.captions[0], doc.cap.style, 0.3, 480, 270, True, [], marker))
    assert not np.array_equal(expected, whole)  # the removed word really changes the picture
    assert np.array_equal(shown, expected)


@test
def a_cropped_video_with_burned_in_captions_exports_at_the_box_size():
    """A 9:16 crop of a 960 x 540 video with captions burned in: the saved size is the box's, the captions are on
    the cut picture (bottom third), and after the last word the cut picture matches the export without captions."""

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return
    import make_test_media
    from PySide6.QtGui import QGuiApplication

    import core
    from engine import crop as crops
    from engine.video_io import ExportExtras
    from studio import caption_render as cr

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    cr.load_caption_fonts(ROOT / "fonts")
    import cv2

    from studio.captions_export import CaptionExport, snapshot

    path = tmp() / "crop_src.mp4"
    make_test_media.make_video(path, w=960, h=540, seconds=3)
    words = [Word(" Hello", 0.2, 0.6), Word(" there", 0.7, 1.1), Word(" this", 1.2, 1.5), Word(" is", 1.6, 1.8),
             Word(" a", 1.9, 2.0), Word(" test", 2.1, 2.5)]  # fmt: skip
    caps = captions.build_captions(words)
    opts = {"burn": True, "track": False, "files": False, "audio_mode": "none", "redact_as": "bar"}
    job = CaptionExport(snapshot(words, caps, caption_style.PRESETS[0], {}, opts, "en"), path)
    s = core.Settings()
    analysis: Any = core.analyze_video(path, s, lambda f: None, threading.Event())
    c = crops.contain(crops.default("9:16", 960, 540), 960, 540)
    extras = job.extras(".mp4")
    extras.crop = c
    report = {}
    assert core.render_video(path, tmp(), analysis, s, {}, lambda m: None, lambda f: None, threading.Event(), report,
                             extras)  # fmt: skip
    job.finish(Path(report["path"]), {"checkPassed": True, "findings": []})
    plain_report = {}
    assert core.render_video(path, tmp(), analysis, s, {}, lambda m: None, lambda f: None, threading.Event(),
                             plain_report, ExportExtras(crop=c))  # fmt: skip

    def frame_at(p, sec):
        cap = cv2.VideoCapture(str(p))
        cap.set(cv2.CAP_PROP_POS_FRAMES, round(sec * 30))
        ok, frame = cap.read()
        size = (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
        cap.release()
        assert ok, (p, sec)
        return frame, size

    burned, size = frame_at(report["path"], 1.0)
    assert size == crops.out_size(c, 960, 540), size
    assert burned.shape[1] == size[0] and burned.shape[0] == size[1]
    plain, _ = frame_at(plain_report["path"], 1.0)
    h = burned.shape[0]
    bottom = np.abs(burned.astype(int) - plain.astype(int))[h * 2 // 3 :].mean()
    assert bottom > 2, f"no caption in the bottom third ({bottom:.2f})"
    late, _ = frame_at(report["path"], 2.9)
    late_plain, _ = frame_at(plain_report["path"], 2.9)
    diff = np.abs(late.astype(int) - late_plain.astype(int)).mean()
    assert diff < 3, f"a caption after the last word ({diff:.2f})"


# ---------- portrait (phone) videos ----------

SHAPES = [(1920, 1080), (1080, 1920), (720, 1280), (540, 960), (1080, 1080), (1080, 1350)]
LONG = "My name is John Smith and I live at 42 Baker Street in London, call me tomorrow at ten"


def caption_rows(img):
    return np.nonzero(img.max(axis=2) > 0)[0]


@test
def captions_fit_portrait_landscape_and_square_frames():
    """Captions are sized from the frame's short side: on a portrait (phone) video the text is as big as on a
    landscape video of the same quality, stays inside the frame and covers little of the picture. Every preset, six
    frame shapes."""
    from PySide6.QtGui import QGuiApplication

    from studio import caption_render as cr

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    cr.load_caption_fonts(ROOT / "fonts")
    c = captions.build_captions(words_of(LONG, step=0.2, length=0.18))[0]
    t = c.start + 0.9 * (c.end - c.start)  # every animation finished
    sizes = {}
    for w, h in SHAPES:
        for st in caption_style.PRESETS:
            img = cr.render(c, st, t, w, h, False)
            alpha = cr.composite(np.zeros((h, w, 3), np.uint8), img).max(axis=2) > 0
            ys, xs = np.nonzero(alpha)
            where = f"{st.name} on {w}x{h}"
            assert len(xs), where
            if st.box != "band":  # a band is full width on purpose
                assert xs.min() >= 0.01 * w and xs.max() <= 0.99 * w, (where, xs.min(), xs.max())
            assert ys.max() <= h * (1 - cr.SAFE) + 0.03 * h, (where, "below the safe area", ys.max())
            assert (ys.max() - ys.min()) <= 0.34 * h, (where, "covers too much", (ys.max() - ys.min()) / h)
        sizes[(w, h)] = cr.make_font(caption_style.PRESETS[0], cr.short_side(w, h))[0].pixelSize()
    assert sizes[(1920, 1080)] == sizes[(1080, 1920)] == sizes[(1080, 1080)], sizes  # the same text size
    # Face avoidance works in portrait too: a redacted face where the caption would be moves the caption up
    w, h = 1080, 1920
    blank = np.zeros((h, w, 3), np.uint8)
    plain = cr.composite(blank, cr.render(c, caption_style.PRESETS[0], t, w, h, False))
    face = (w * 0.3, h * 0.8, w * 0.4, h * 0.12)
    moved = cr.composite(blank, cr.render(c, caption_style.PRESETS[0], t, w, h, False, [face]))
    assert caption_rows(moved).min() < caption_rows(plain).min()
    assert caption_rows(moved).max() <= face[1] + 2, (caption_rows(moved).max(), face)


@test
def the_style_gallery_shows_the_caption_on_portrait_videos_too():
    """Gallery tiles are 16:9: a portrait frame is cut to the 16:9 part around the caption (not the middle)."""
    from PySide6.QtGui import QGuiApplication

    from studio import caption_render as cr
    from studio.captions_ctl import caption_alpha, gallery_tile

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    cr.load_caption_fonts(ROOT / "fonts")
    c = captions.build_captions(words_of(LONG, step=0.2, length=0.18))[0]
    t = c.start + 0.9 * (c.end - c.start)
    for w, h in ((480, 270), (480, 853), (480, 480)):
        img = cr.render(c, caption_style.PRESETS[0], t, w, h, False)
        tile = gallery_tile(cr.composite(np.zeros((h, w, 3), np.uint8), img), img)
        assert tile.shape[:2] == (min(h, round(w * 9 / 16)), w), (w, h, tile.shape)
        inside = (tile.max(axis=2) > 0).sum()
        assert inside >= 0.95 * caption_alpha(img).sum(), (w, h, "the caption is cut off")


def vertical_clips():
    """The speech clip as a phone video, two ways: real portrait pixels (540 x 960), and landscape pixels stored with
    a "turn 90 degrees" instruction (how many phones save video)."""
    if "vertical" not in SPEECH:
        import subprocess

        import make_speech

        d = tmp()
        portrait, _ = make_speech.speech_video(d / "portrait.mp4", w=540, h=960)
        flat, _ = make_speech.speech_video(d / "flat.mp4")
        sideways = d / "sideways.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-display_rotation", "90", "-i", str(flat), "-c", "copy",
                        str(sideways)], check=True)  # fmt: skip
        SPEECH["vertical"] = {"portrait": portrait, "sideways": sideways}
    return SPEECH["vertical"]


@test
def vertical_videos_get_upright_captions_that_match_the_preview():
    """Both kinds of phone video: the saved video is upright portrait with the caption at the bottom of the upright
    picture, the name is hidden in the .srt, the speech check passes, and the preview matches the export."""
    if not transcribe.available():
        print("   SKIPPED: the captions pack is not installed")
        return
    import subprocess

    import cv2

    from studio import caption_render as cr

    for kind, path in vertical_clips().items():
        saved, receipt, words, caps = export_with_captions({"track": False, "files": True}, path=path)
        a, b = cv2.VideoCapture(str(path)), cv2.VideoCapture(str(saved))  # OpenCV turns the sideways one upright
        ok1, first = a.read()
        ok2, out = b.read()
        assert ok1 and ok2 and first.shape == out.shape == (960, 540, 3), (kind, first.shape, out.shape)
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_entries", "stream_side_data",
                                str(saved)], capture_output=True, text=True).stdout.lower()  # fmt: skip
        assert "displaymatrix" not in probe, kind  # no turn instruction left to apply twice
        srt = saved.with_suffix(".srt").read_text(encoding="utf-8")
        assert "John" not in srt and "Smith" not in srt and captions.REDACT_BAR in srt, kind
        assert receipt["speechOk"], (kind, receipt.get("speechCheck"))
        fps = a.get(cv2.CAP_PROP_FPS)
        total = int(a.get(cv2.CAP_PROP_FRAME_COUNT))
        diffs, base, heights = [], [], []
        for k in range(20):
            index = int((k + 0.5) * total / 20)
            a.set(cv2.CAP_PROP_POS_FRAMES, index)
            b.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok1, raw = a.read()
            ok2, got = b.read()
            c = captions.caption_at(caps, index / fps)
            if not (ok1 and ok2) or c is None:
                continue
            img = cr.render(c, caption_style.PRESETS[0], index / fps, raw.shape[1], raw.shape[0], True)
            if img is None:
                continue
            alpha = cr.composite(np.zeros_like(raw), img).max(axis=2) > 0
            if not alpha.any():
                continue
            preview = cr.composite(raw, img)
            diffs.append(float(np.abs(preview.astype(int) - got.astype(int))[alpha].mean()))
            base.append(float(np.abs(raw.astype(int) - got.astype(int))[~alpha].mean()))
            heights.append(np.nonzero(alpha)[0].mean() / raw.shape[0])
        a.release()
        b.release()
        print(f"   {kind}: {len(diffs)} frames, preview vs export {np.mean(diffs):.2f} levels (compression "
              f"elsewhere {np.mean(base):.2f}); caption at {np.mean(heights):.0%} of the height; "
              f"{receipt['speechCheck']}")  # fmt: skip
        assert len(diffs) >= 6 and np.mean(diffs) < max(4.0, 3 * np.mean(base)), (kind, diffs, base)
        assert np.mean(heights) > 0.75, (kind, "the caption is not at the bottom of the upright picture")


# ---------- the caption text box ----------


@test
def the_text_box_snaps_to_centre_safe_areas_and_edges_and_ctrl_moves_freely():
    from engine import caption_box as cb

    fw, fh, zoom = 1920, 1080, 0.5  # 6 screen px = 12 video px at this zoom
    # the centre snaps to the centre lines
    box, touched = cb.snap(cb.Box(0.503, 0.497, 0.4, 0.2), 0.2, fw, fh, zoom)
    assert (box.x, box.y) == (0.5, 0.5) and {g.kind for g in touched} == {"centre"}
    # a left edge 8 px from the action-safe line (5%) snaps onto it; the top edge onto the title-safe line (10%)
    box, touched = cb.snap(cb.Box(0.05 + 0.2 + 8 / fw, 0.10 + 0.1 + 5 / fh, 0.4, 0.2), 0.2, fw, fh, zoom)
    assert abs(box.x - 0.25) < 1e-9 and abs(box.y - 0.2) < 1e-9, box
    assert sorted(g.kind for g in touched) == ["action", "title"]
    # the right edge snaps to the frame's edge
    box, _ = cb.snap(cb.Box(0.8 - 7 / fw, 0.6, 0.4, 0.2), 0.2, fw, fh, zoom)
    assert abs(box.x + 0.2 - 1.0) < 1e-9
    # too far away (30 px): nothing; Ctrl held: nothing
    assert cb.snap(cb.Box(0.5 + 30 / fw, 0.3, 0.4, 0.2), 0.2, fw, fh, zoom)[1] == []
    box, touched = cb.snap(cb.Box(0.503, 0.497, 0.4, 0.2), 0.2, fw, fh, zoom, free=True)
    assert (box.x, box.y, touched) == (0.503, 0.497, [])
    # the snap distance is the same on screen at any zoom: at 4x zoom 8 video px is 32 screen px, too far
    assert cb.snap(cb.Box(0.5 + 8 / fw, 0.3, 0.4, 0.2), 0.2, fw, fh, 4.0)[1] == []


@test
def the_text_box_keeps_its_limits_turns_in_steps_and_describes_itself():
    from engine import caption_box as cb

    b = cb.clamp(cb.Box(1.4, -0.2, 0.01, 5.0, 370))
    assert (b.x, b.y, b.w, b.h) == (1.0, 0.0, cb.MIN_W, cb.MAX_H) and abs(b.rotation - 10) < 1e-9
    assert cb.clamp(cb.Box(0.5, 0.5, 3.0, 0.0, 0)).w == cb.MAX_W and cb.clamp(cb.Box(h=0.01)).h == cb.MIN_H
    assert cb.turn(37, True) == 30 and cb.turn(38, True) == 45 and abs(cb.turn(37.4, False) - 37.4) < 1e-9
    assert cb.turn(-172, True) == -165 and abs(cb.turn(190, False) + 170) < 1e-9
    n = cb.nudge(cb.Box(0.5, 0.5, 0.4, 0, 0), 10, -1, 1920, 1080)
    assert abs(n.x - (0.5 + 10 / 1920)) < 1e-12 and abs(n.y - (0.5 - 1 / 1080)) < 1e-12
    # Wrap: the box gets wider, the text keeps its size; Scale: box and text grow together, in proportion
    b, ts = cb.resize(cb.Box(0.5, 0.5, 0.4, 0.2, 0), 0.2, 0, 0.2, False, 1.0)
    assert (round(b.w, 9), b.h, ts) == (0.6, 0.2, 1.0)
    b, ts = cb.resize(cb.Box(0.5, 0.5, 0.4, 0.2, 0), 0.2, 0, 0.2, True, 1.0)
    assert (round(b.w, 9), round(b.h, 9), round(ts, 9)) == (0.6, 0.3, 1.5)
    b, ts = cb.resize(cb.Box(0.5, 0.5, 0.4, 0.2, 0), 2.0, 0, 0.2, True, 3.0)  # held at the largest text
    assert ts <= cb.MAX_SCALE + 1e-9 and b.w <= cb.MAX_W
    assert cb.describe(cb.Box(0.5, 0.88, 0.7, 0, 0)) == "Caption box, x 50%, y 88%, width 70%"
    assert cb.describe(cb.Box(0.5, 0.88, 0.7, 0.2, -15)).endswith("height 20%, turned -15 degrees")


def box_render(style, w, h):
    from PySide6.QtGui import QGuiApplication

    from studio import caption_render as cr

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    cr.load_caption_fonts(ROOT / "fonts")
    c = captions.build_captions(words_of(LONG, step=0.2, length=0.18))[0]
    img = cr.render(c, style, c.start + 0.9 * (c.end - c.start), w, h, False)
    return cr.composite(np.zeros((h, w, 3), np.uint8), img).max(axis=2) > 0


@test
def text_wraps_inside_the_box_and_scale_mode_keeps_the_proportions():
    from studio import caption_render as cr

    for w, h in ((1920, 1080), (1080, 1920), (1280, 720)):
        for bw in (0.3, 0.5, 0.8):
            st = caption_style.preset("t", position="custom", x=0.5, y=0.5, max_width=bw, box="none")
            ys, xs = np.nonzero(box_render(st, w, h))
            pad = st.box_padding * cr.short_side(w, h) / 1080
            assert xs.min() >= 0.5 * w - bw * w / 2 + pad - 2 and xs.max() <= 0.5 * w + bw * w / 2 - pad + 2, (w, h, bw)
        # left and top: the text starts at the box's padding
        st = caption_style.preset("t", position="custom", x=0.5, y=0.5, max_width=0.6, box_h=0.5, align="left",
                                  valign="top", box="none")  # fmt: skip
        ys, xs = np.nonzero(box_render(st, w, h))
        pad = st.box_padding * cr.short_side(w, h) / 1080
        assert abs(xs.min() - (0.2 * w + pad)) < 0.02 * w and abs(ys.min() - (0.25 * h + pad)) < 0.03 * h, (w, h)
    # Scale mode: twice the text scale, twice the letters (ink height of one line at the same box)
    one = caption_style.preset("s", position="custom", x=0.5, y=0.5, max_width=1.0, box="none", case="upper")
    two = caption_style.preset("s", position="custom", x=0.5, y=0.5, max_width=1.0, box="none", case="upper",
                               text_scale=2.0)  # fmt: skip
    short = captions.build_captions(words_of("HELLO THERE", step=0.2, length=0.18))[0]
    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    heights = []
    for st in (one, two):
        img = cr.render(short, st, short.start + 0.3, 1920, 1080, False)
        ys = np.nonzero(cr.composite(np.zeros((1080, 1920, 3), np.uint8), img).max(axis=2) > 0)[0]
        heights.append(ys.max() - ys.min())
    assert abs(heights[1] / heights[0] - 2.0) < 0.08, heights
    # a turned box: the ink is turned (its bounding box is taller than the flat one's)
    flat = box_render(
        caption_style.preset("r", position="custom", x=0.5, y=0.5, max_width=0.5, box="rounded"), 1920, 1080
    )
    turned = box_render(caption_style.preset("r", position="custom", x=0.5, y=0.5, max_width=0.5, box="rounded",
                                             rotation=30), 1920, 1080)  # fmt: skip
    span = lambda a: np.ptp(np.nonzero(a)[0])  # noqa: E731
    # (the same amount of ink, give or take the soft edges a turn adds)
    assert span(turned) > 1.3 * span(flat) and abs(flat.sum() - turned.sum()) < 0.15 * flat.sum()


@test
def box_changes_are_history_steps_and_one_caption_can_have_its_own_box():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    a = studio_app()
    ctl = a.captions
    from studio.captions_ctl import doc_cap

    give_captions(a, "First caption here. " * 3 + "And a second one comes later in the video.")
    c = doc_cap(a.workspace.doc)
    assert len(c.captions) >= 2
    t0 = c.captions[0].start + 0.05
    start = ctl.boxAt(t0)
    assert start["custom"] is False and start["index"] == 0
    ctl.setBox({"x": 0.3, "y": 0.2}, 0, False)
    ctl.commitBox("move")
    assert c.style.position == "custom" and (c.style.x, c.style.y) == (0.3, 0.2)
    assert ctl.boxAt(c.captions[1].start + 0.05)["x"] == 0.3  # the shared box moves every caption
    # this caption only: its own box (never moved off a face), marked on the lane; the others keep the shared one
    ctl.boxThisCaption(0)
    ctl.setBox({"rotation": 20}, 0, True)
    ctl.commitBox("rotation")
    assert c.overrides[0].rotation == 20 and c.overrides[0].avoid_faces is False and c.style.rotation == 0
    assert ctl.blocks[0]["own"] and not ctl.blocks[1]["own"]
    assert "turned 20 degrees" in ctl.boxAt(t0)["label"]
    ctl.resetBox(0)  # back to the shared box
    assert 0 not in c.overrides and ctl.boxAt(t0)["rotation"] == 0
    # every change was one History step: undo them all, back to the bottom
    for _ in range(4):
        a.workspace.undo()
    c = doc_cap(a.workspace.doc)
    assert c.style.position == "bottom" and not c.overrides
    # the shared box reset puts it back at the bottom
    ctl.setBox({"x": 0.7}, 0, False)
    ctl.commitBox("move")
    ctl.resetBox(-1)
    assert doc_cap(a.workspace.doc).style.position == "bottom"


@test
def a_moved_resized_and_turned_box_looks_the_same_in_the_export():
    """Preview vs export at 10 times, three resolutions (landscape 960 x 540, 1280 x 720, portrait 540 x 960)."""
    if not transcribe.available():
        print("   SKIPPED: the captions pack is not installed")
        return
    import cv2
    import make_speech

    from studio import caption_render as cr

    clips = {"960x540": speech_clip()[0], "540x960": vertical_clips()["portrait"]}
    clips["1280x720"], _ = make_speech.speech_video(tmp() / "hd.mp4", w=1280, h=720)
    style = caption_style.preset("box", position="custom", x=0.62, y=0.3, max_width=0.55, box_h=0.22, rotation=-12,
                                 align="left", valign="top", box="rounded", text_scale=1.2)  # fmt: skip
    for name, path in clips.items():
        saved, _, _, caps = export_with_captions({"track": False, "files": False}, path=path, style=style)
        a, b = cv2.VideoCapture(str(path)), cv2.VideoCapture(str(saved))
        fps, total = a.get(cv2.CAP_PROP_FPS), int(a.get(cv2.CAP_PROP_FRAME_COUNT))
        diffs, base = [], []
        for k in range(20):
            index = int((k + 0.5) * total / 20)
            a.set(cv2.CAP_PROP_POS_FRAMES, index)
            b.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok1, raw = a.read()
            ok2, got = b.read()
            c = captions.caption_at(caps, index / fps)
            if not (ok1 and ok2) or c is None:
                continue
            img = cr.render(c, style, index / fps, raw.shape[1], raw.shape[0], True)
            alpha = cr.composite(np.zeros_like(raw), img).max(axis=2) > 0 if img is not None else None
            if alpha is None or not alpha.any():
                continue
            diffs.append(float(np.abs(cr.composite(raw, img).astype(int) - got.astype(int))[alpha].mean()))
            base.append(float(np.abs(raw.astype(int) - got.astype(int))[~alpha].mean()))
            if len(diffs) == 10:
                break
        a.release()
        b.release()
        print(f"   {name}: {len(diffs)} times, preview vs export {np.mean(diffs):.2f} levels (compression elsewhere "
              f"{np.mean(base):.2f})")  # fmt: skip
        assert len(diffs) == 10 and np.mean(diffs) < max(4.0, 3 * np.mean(base)), (name, diffs, base)


@test
def transcription_can_be_stopped():
    if not transcribe.available():
        print("   SKIPPED: the captions pack is not installed")
        return
    path, _ = speech_clip()
    stop = threading.Event()
    stop.set()
    assert transcribe.transcribe(path, "en", None, stop) is None


# ---------- faster captions: the backends (engine/transcribe.py) ----------


@test
def the_processor_is_used_when_the_graphics_card_is_not_allowed():
    assert transcribe.choose(prefer_gpu=False) == transcribe.CPU
    assert transcribe.CPU.words() == "Using the processor"
    assert transcribe.Backend(device="cuda", compute_type="float16").words() == "Using NVIDIA graphics"


@test
def the_nvidia_card_hears_the_same_words_as_the_processor():
    """Same model, same beam: the words on CUDA (float16) are the processor's (int8) words, with the same names."""
    if not transcribe.available() or not transcribe.cuda_ready():
        print("   SKIPPED: no NVIDIA graphics card with the CUDA libraries here")
        return
    path, text = speech_clip()
    cpu_words, _ = transcript()
    gpu = transcribe.choose(prefer_gpu=True)
    assert gpu.device == "cuda"
    gpu_words, lang = cast(tuple[list[Word], str], transcribe.transcribe(path, "", backend=gpu))
    assert lang == "en"

    def plain(ws):
        return " ".join("".join(c for c in w.text.lower() if c.isalnum()) for w in ws).split()

    a, b = plain(cpu_words), plain(gpu_words)
    same = sum(1 for x, y in zip(a, b) if x == y) / max(len(a), len(b))
    print(f"   {same:.0%} of the words are the same ({len(a)} / {len(b)})")
    assert same > 0.9
    for name in ("john", "smith", "baker", "london"):  # what speech redaction needs
        assert (name in a) == (name in b), name
    for x, y in zip(cpu_words, gpu_words):  # word times agree too (within a tenth of a second)
        if x.text.strip().lower() == y.text.strip().lower():
            assert abs(x.start - y.start) < 0.15 and abs(x.end - y.end) < 0.15, (x, y)


@test
def a_graphics_card_that_cannot_load_the_model_falls_back_to_the_processor():
    if not transcribe.available():
        print("   SKIPPED: the captions pack is not installed")
        return
    import faster_whisper

    real = faster_whisper.WhisperModel

    class Broken(real):
        def __init__(self, *args, device="cpu", **kw):
            if device == "cuda":
                raise RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")
            super().__init__(*args, device=device, **kw)

    faster_whisper.WhisperModel = Broken
    saved = dict(transcribe._CUDA), dict(transcribe._MODEL)
    try:
        transcribe._MODEL.clear()
        model = transcribe.load_model(backend=transcribe.Backend(device="cuda", compute_type="float16"))
        assert model.model.device == "cpu"
        assert transcribe._CUDA["ok"] is False and transcribe.choose(True) == transcribe.CPU
    finally:
        faster_whisper.WhisperModel = real
        transcribe._CUDA.clear()
        transcribe._CUDA.update(saved[0])
        transcribe._MODEL.clear()
        transcribe._MODEL.update(saved[1])


@test
def stretches_are_sorted_merged_kept_inside_the_video_and_half_a_second_long():
    from studio.captions_ctl import normalized_stretches

    assert normalized_stretches([], 10) == []
    assert normalized_stretches([[5, 7], [1, 2]], 10) == [[1.0, 2.0], [5.0, 7.0]]  # sorted by start
    assert normalized_stretches([[1, 3], [2, 4]], 10) == [[1.0, 4.0]]  # overlapping: merged
    assert normalized_stretches([[1, 2], [2, 3]], 10) == [[1.0, 3.0]]  # touching: merged
    assert normalized_stretches([[-2, 1]], 10) == [[0.0, 1.0]]  # starts at 0 at the earliest
    assert normalized_stretches([[8, 20]], 10) == [[8.0, 10.0]]  # ends at the length at the latest
    assert normalized_stretches([[3, 3.2]], 10) == [[3.0, 3.5]]  # too short: the end moves
    assert normalized_stretches([[9.9, 9.95]], 10) == [[9.5, 10.0]]  # too short at the end: the start moves
    assert normalized_stretches([[20, 20.1]], None) == [[20.0, 20.5]]  # length not known yet
    assert normalized_stretches([[-1, -0.5]], 10) == [[0.0, 0.5]]
    assert all(type(x) is float for r in normalized_stretches([(1, 2)], 10) for x in r)  # plain floats for QML
    # The engine: an empty list means nothing (so the last stretch can never be removed); None means the whole video
    samples = np.ones((speech.RATE, 1), np.float32)
    assert np.all(speech.silence(samples.copy(), []) == 1.0)
    assert np.all(speech.silence(samples.copy(), None) == 0.0)


@test
def voice_disguise_and_silence_keep_their_own_stretches_and_each_change_is_one_history_step():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from studio.captions_ctl import doc_cap

    a = studio_app()
    ctl = a.captions
    d = a.workspace.doc
    length = d.total / d.fps
    now = d.index / d.fps
    assert now + 5.0 <= length and length >= 8, (now, length)  # the speech clip is long enough for two stretches
    ctl.setReach("disguise", "all")
    ctl.setReach("silence", "all")
    ctl.setReach("disguise", "parts")  # from the playhead, 5 s
    assert doc_cap(d).options["disguise_ranges"] == [[now, now + 5.0]]
    assert doc_cap(d).options["silence_ranges"] is None  # the other kind keeps the whole video
    ctl.addStretch("disguise", 6.0, 7.0)
    assert doc_cap(d).options["disguise_ranges"] == [[now, now + 5.0], [6.0, 7.0]]
    ctl.setStretch("disguise", 1, 6.0, 6.2)  # too short: the end moves to half a second
    assert doc_cap(d).options["disguise_ranges"] == [[now, now + 5.0], [6.0, 6.5]]
    ctl.removeStretch("disguise", 0)
    assert doc_cap(d).options["disguise_ranges"] == [[6.0, 6.5]]
    ctl.removeStretch("disguise", 0)  # the last stretch stays
    assert doc_cap(d).options["disguise_ranges"] == [[6.0, 6.5]]
    # each change above was one History step: Undo goes back one at a time
    a.workspace.undo()
    assert doc_cap(a.workspace.doc).options["disguise_ranges"] == [[now, now + 5.0], [6.0, 6.5]]
    a.workspace.undo()
    assert doc_cap(a.workspace.doc).options["disguise_ranges"] == [[now, now + 5.0], [6.0, 7.0]]
    a.workspace.undo()
    assert doc_cap(a.workspace.doc).options["disguise_ranges"] == [[now, now + 5.0]]
    # silence gets its own stretches, separate from voice disguise
    ctl.setReach("silence", "parts")
    assert doc_cap(d).options["silence_ranges"] == [[now, now + 5.0]]
    assert doc_cap(d).options["disguise_ranges"] == [[now, now + 5.0]]
    ctl.setReach("silence", "all")
    ctl.setReach("disguise", "all")
    assert doc_cap(d).options["silence_ranges"] is None and doc_cap(d).options["disguise_ranges"] is None


# ---------- the time left while captions are made (busy card) ----------


@test
def the_caption_time_left_follows_the_pace_and_waits_for_a_few_seconds():
    from studio.captions_ctl import CaptionJob

    job = CaptionJob(None, None, started=100.0)
    assert job.seconds_left(now=100.0) == -1.0  # nothing done: no estimate
    job.progress = 0.05
    assert job.seconds_left(now=102.0) == -1.0  # two seconds gone: still no estimate
    assert abs(job.seconds_left(now=104.0) - 76.0) < 1e-6  # 4 s for 5 %: 76 s left
    # Fake progress, 10 % every 10 s: the time left falls by 10 s each time
    left = []
    for p, t in [(0.10, 110.0), (0.20, 120.0), (0.30, 130.0), (0.40, 140.0), (0.50, 150.0), (0.60, 160.0)]:
        job.progress = p
        left.append(job.seconds_left(now=t))
    assert all(a > b for a, b in zip(left, left[1:])), left
    assert abs(left[0] - 90.0) < 1e-6 and abs(left[-1] - 40.0) < 1e-6, left
    job.progress = 1.0
    assert job.seconds_left(now=170.0) == 0.0


@test
def the_busy_card_gets_the_time_left_only_when_there_is_an_estimate():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    ws = studio_app().workspace
    ws._set_busy(True, "Making captions", 0.1, cancel=True)
    assert ws.busySeconds == -1.0  # no estimate yet: nothing extra on the card
    ws._set_progress(0.2, 75.0)
    assert ws.busySeconds == 75.0 and ws.busyProgress == 0.2
    ws._set_progress(0.3)  # a caller without an estimate (area follow, analysis) clears it
    assert ws.busySeconds == -1.0
    ws._set_progress(0.4, 30.0)
    ws._set_busy(False)
    assert ws.busySeconds == -1.0 and not ws.busy


@test
def captions_break_at_the_scene_cuts_the_analysis_found():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from types import SimpleNamespace

    ctl = studio_app().captions
    # the analysis keeps scene cuts as frame numbers (scene_cuts); the captions use them in seconds
    video = SimpleNamespace(analysis=SimpleNamespace(scene_cuts=[30, 90]), fps=30.0)
    assert ctl._cuts(video) == [1.0, 3.0], ctl._cuts(video)
    assert ctl._cuts(SimpleNamespace(analysis=None, fps=30.0)) == []
    cuts = ctl._cuts(video)
    caps = captions.build_captions(words_of("a b c d e f g h"), cuts=cuts)
    assert len(caps) >= 2
    assert not any(k.start < 1.0 < k.end for k in caps), [(k.start, k.end) for k in caps]


@test
def transcript_actions_with_indexes_out_of_range_change_nothing():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from studio.captions_ctl import doc_cap

    a = studio_app()
    ctl = a.captions
    give_captions(a, "Hello John Smith here.")
    c = doc_cap(a.workspace.doc)
    n = len(c.words)
    before = [(w.redacted, w.keep) for w in c.words]
    steps = len(a.workspace.doc.history)
    ctl.redact(n, n + 2, True)  # past the end
    ctl.redact(-3, 1, True)  # before the start
    ctl.redact(2, 1, True)  # last before first
    ctl.keep(n + 5, n + 5, True)
    ctl.keep(-1, 0, True)
    ctl.redactAllOf(n, n + 1)
    ctl.redactAllOf(-1, 2)
    assert [(w.redacted, w.keep) for w in c.words] == before
    assert len(a.workspace.doc.history) == steps  # no History step either


@test
def editing_a_caption_keeps_the_redaction_of_every_word_it_keeps():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from studio.captions_ctl import doc_cap

    a = studio_app()
    ctl = a.captions
    give_captions(a, "Hello John Smith here.")
    c = doc_cap(a.workspace.doc)
    assert len(c.captions) == 1, len(c.captions)
    john = next(i for i, w in enumerate(c.words) if w.clean == "John")
    ctl.redact(john, john, True)
    ctl.editText(0, "Hello John Smith again")
    k = doc_cap(a.workspace.doc).captions[0]
    assert [w.clean for w in k.words] == ["Hello", "John", "Smith", "again"], [w.clean for w in k.words]
    assert [w.redacted for w in k.words] == [False, True, False, False]
    assert captions.REDACT_BAR in k.text() and "John" not in k.text(), k.text()
    assert all(k.start <= w.start and w.end <= k.end + 1e-9 for w in k.words), [(w.start, w.end) for w in k.words]
    # a redacted word that is replaced by other text stays redacted (the new text takes its place)
    ctl.editText(0, "Hello Jim Smith again")
    k = doc_cap(a.workspace.doc).captions[0]
    assert [w.redacted for w in k.words] == [False, True, False, False], [w.clean for w in k.words]
    assert "Jim" not in k.text()


@test
def a_redacted_name_never_shows_in_captions_after_the_user_types_it():
    """The editor opens with the caption as shown (a redacted word is its marker). Leaving the marker keeps the
    transcript's own redacted word (shown again with the transcript); a retyped word follows the transcript word said
    at the same time; a redacted name typed somewhere else in the caption stays redacted. Both markers."""

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return
    from studio.captions_ctl import doc_cap

    a = studio_app()
    ctl = a.captions
    for marker_option, marker in (("bar", captions.REDACT_BAR), ("word", captions.REDACT_WORD)):
        give_captions(a, "Hello Jon Smith said hi.")
        ctl.setOption("redact_as", marker_option)
        c = doc_cap(a.workspace.doc)
        jon = next(i for i, w in enumerate(c.words) if w.clean == "Jon")
        ctl.redact(jon, jon, True)
        # 1. the user edits the text as the editor shows it (the marker in place): the word is still the transcript's
        k = c.captions[0]
        prefilled = k.text(marker).replace("\n", " ")
        assert marker in prefilled and "Jon" not in prefilled, prefilled
        ctl.editText(0, prefilled.replace("said", "says"))
        k = doc_cap(a.workspace.doc).captions[0]
        assert any(w is c.words[jon] for w in k.words), "the marker lost its link to the transcript word"
        ctl.redact(jon, jon, False)  # shown again in TRANSCRIPT: the caption shows it too (no orphan bar)
        k = doc_cap(a.workspace.doc).captions[0]
        assert "Jon" in k.text(marker) and marker not in k.text(marker), k.text(marker)
        # 2. a retyped spelling ("John") follows the transcript word said at the same time
        ctl.editText(0, k.text(marker).replace("\n", " ").replace("Jon", "John"))
        ctl.redact(jon, jon, True)
        k = doc_cap(a.workspace.doc).captions[0]
        assert "John" not in k.text(marker) and marker in k.text(marker), k.text(marker)
        ctl.redact(jon, jon, False)
        ctl.redactAllOf(jon, jon)
        k = doc_cap(a.workspace.doc).captions[0]
        assert "John" not in k.text(marker), k.text(marker)
        # 3. the redacted name typed again somewhere else in the caption stays redacted
        ctl.editText(0, k.text(marker).replace("\n", " ") + " Jon")
        k = doc_cap(a.workspace.doc).captions[0]
        assert "Jon" not in k.text(marker).replace("Jonathan", ""), k.text(marker)
    # 4. a typed word spanning two redacted spoken words: showing one of them again keeps it redacted
    give_captions(a, "Hello Jon Smith said hi.")
    ctl.setOption("redact_as", "bar")
    c = doc_cap(a.workspace.doc)
    jon = next(i for i, w in enumerate(c.words) if w.clean == "Jon")
    ctl.redact(jon, jon + 1, True)  # Jon Smith
    k = c.captions[0]
    typed = captions.Word(" Jonny", c.words[jon].start, c.words[jon + 1].end, redacted=True)
    k.words = [w for w in k.words if w is not c.words[jon] and w is not c.words[jon + 1]]
    k.words.insert(1, typed)
    ctl.redact(jon + 1, jon + 1, False)  # Smith shown again; Jon still muted
    assert typed.redacted, "a typed word over a still-redacted name was shown"
    ctl.redact(jon, jon, False)  # both shown again: now it shows
    assert not typed.redacted


@test
def a_style_change_still_on_screen_never_reaches_the_file_opened_next():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from types import SimpleNamespace

    a = studio_app()
    ctl, ws = a.captions, a.workspace
    shown = ws.doc
    ctl._move_style(caption_style.CaptionStyle(), caption_style.PRESETS[0])  # a change on the file on screen
    assert ctl._change is not None and ctl._changing is not None
    other = SimpleNamespace(video=True, path=shown.path, fps=30.0, total=10, index=0, cap=None, analysis=None)
    try:
        ws.doc = other  # the file is changed while the change is on its way
        ctl._doc_changed()
        assert ctl._change is None and ctl._changing is None
        assert ctl._change_timer is not None and not ctl._change_timer.isActive()
        ctl._style_step()  # a late step does nothing
        assert ctl._changing is None
    finally:
        ws.doc = shown


@test
def a_finished_caption_job_clears_only_its_own_busy_card():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from studio.captions_ctl import CaptionJob, doc_cap
    from studio.jobs import PauseStop

    a = studio_app()
    ctl, ws = a.captions, a.workspace
    d = ws.doc
    c = doc_cap(d)
    same = (list(c.words), list(c.captions), list(c.findings), c.shown)  # (what the job restores: nothing changes)
    # its own card: cleared when the job ends
    own = CaptionJob(d=d, stop=PauseStop(), attached=True, done=True, before=same)
    ws.job_stop = own.stop
    ws._set_busy(True, "Making captions", 0.5, cancel=True)
    ctl._job_done(own)
    assert not ws.busy and ws.job_stop is None and not own.attached
    # another job's card is on screen now: a caption job that ends leaves it alone
    other = PauseStop()
    ws.job_stop = other
    ws._set_busy(True, "Following Area 1 through the video", 0.2, cancel=True)
    late = CaptionJob(d=d, stop=PauseStop(), attached=True, done=True, before=same)
    ctl._job_done(late)
    assert ws.busy and ws.busyText == "Following Area 1 through the video" and ws.job_stop is other
    ws.job_stop = None
    ws._set_busy(False)


# ---------- the caption picture: animations, stacked faces, blank lines, shadows ----------
@test
def redacted_words_never_draw_their_text_and_the_animations_count_the_laid_out_words():
    """A blank word (no text) in the caption must not move the count of typewriter characters or the pop of the
    words after it, and the animations count the redaction mark the words actually show ("[redacted]" here is
    longer than the bar). The picture never depends on the hidden name."""
    from dataclasses import replace

    from PySide6.QtGui import QGuiApplication

    from studio import caption_render as cr

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    cr.load_caption_fonts(ROOT / "fonts")
    mark = captions.REDACT_WORD

    def make(name):
        words = [Word(" Hello", 0.0, 0.3), Word("  ", 0.35, 0.38), Word(f" {name}", 0.4, 0.7, redacted=True),
                 Word(" there", 0.8, 1.1)]  # fmt: skip
        return captions.Caption(words=words, start=0.0, end=1.5)

    def picture(cap, style, t):
        return cr.composite(np.zeros((540, 960, 3), np.uint8), cr.render(cap, style, t, 960, 540, True, None, mark))

    def typed(
        t, redacted_text
    ):  # what the typewriter shows: "Hello", the mark, "there" (the blank word is not laid out)
        count = 0
        for text, start, end in (("Hello", 0.0, 0.3), (redacted_text, 0.4, 0.7), ("there", 0.8, 1.1)):
            if t >= end:
                count += len(text) + 1
            elif t > start:
                count += int(len(text) * (t - start) / max(0.05, end - start))
                break
            else:
                break
        return count

    cap = make("Smith")
    placed, _, _ = cr.layout(cap, caption_style.preset("Classic"), 960, 540, mark)
    assert len(placed) == 3  # the blank word is not laid out
    for anim in ("typewriter", "pop_word"):
        style = replace(caption_style.preset("Classic"), animation=anim, speed=1.0)
        for t in (0.1, 0.35, 0.5, 0.6, 0.75, 0.9, 1.2):
            if anim == "typewriter":
                assert cr.animation_state(style, cap, t, True)["chars"] == typed(t, captions.REDACT_BAR), (anim, t)
            else:
                scales = cr.animation_state(style, cap, t, True)["word_scale"]
                assert sorted(scales) == [0, 1, 2], (t, scales)  # one entry per laid-out word
                for i, start in enumerate((0.0, 0.4, 0.8)):
                    want = 0.0 if t < start else 0.6 + 0.4 * cr._ease_out_back(min(1.0, (t - start) / 0.18))
                    assert abs(scales[i] - want) < 1e-9, (t, i)
            # the hidden name is never drawn: the picture is the same whatever the redacted word was
            assert np.array_equal(picture(cap, style, t), picture(make("Jones"), style, t)), (anim, t)
    # the typewriter counts the mark the words show when a longer mark is chosen ("[redacted]")
    style = replace(caption_style.preset("Classic"), animation="typewriter", speed=1.0)
    for t in (0.1, 0.35, 0.5, 0.6, 0.75, 0.9, 1.2):
        assert cr.animation_state(style, cap, t, True, mark)["chars"] == typed(t, mark), t


@test
def a_caption_lifted_off_stacked_faces_covers_neither_or_stays_put_when_no_room():
    """Two faces one above the other: the lift must clear both (the block's own bottom counts, not its bottom after
    the last lift), in either order, in landscape and portrait frames. No room above the title-safe margin: 0."""
    from PySide6.QtCore import QRectF

    from studio import caption_render as cr

    for w, h in ((960, 540), (540, 960)):
        block = QRectF(0.3 * w, 0.6 * h, 0.4 * w, 0.06 * h)
        low = (0.3 * w, 0.64 * h, 0.4 * w, 0.02 * h)
        high = (0.3 * w, 0.56 * h, 0.4 * w, 0.02 * h)
        for faces in ([low, high], [high, low]):
            dy = cr.avoid(block, faces, h)
            moved = block.translated(0, -dy)
            assert dy > 0, (w, h, faces)
            for fx, fy, fw, fh in faces:
                assert not moved.intersects(QRectF(fx, fy, fw, fh)), (w, h, faces)
        # a face that reaches the top safe margin: no place is free, so the block does not move
        assert cr.avoid(QRectF(0.3 * w, 0.1 * h, 0.4 * w, 0.06 * h), [(0.3 * w, 0.12 * h, 0.4 * w, 0.08 * h)], h) == 0.0


@test
def a_blank_line_keeps_its_height_and_no_word_is_lost_or_read_twice():
    """A line with no words (blank) is laid out as an empty line of normal height; the words of the other lines are
    placed once each. (It used to count a blank line as one word: the words ran past the end of the list.)"""
    from PySide6.QtGui import QFontMetricsF, QGuiApplication

    from studio import caption_render as cr

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    cr.load_caption_fonts(ROOT / "fonts")
    words = [Word(" Hello", 0.0, 0.3), Word(" there", 0.4, 0.7), Word(" again", 0.8, 1.1)]
    cap = captions.Caption(words=words, start=0.0, end=1.5)
    style = caption_style.preset("Classic")
    real = cr.split_lines
    cr.split_lines = lambda ws, n, ra=captions.REDACT_BAR: ["Hello there", "", "again"]  # a blank middle line
    try:
        placed, block, font = cr.layout(cap, style, 960, 540, captions.REDACT_BAR)
    finally:
        cr.split_lines = real
    assert [p.line for p in placed] == [0, 0, 2]
    line_h = QFontMetricsF(font).height() * style.line_height
    assert abs(block.height() - 3 * line_h) < 1e-6
    assert cr._line_counts(["", "a b", ""], ["a", "b"]) == [0, 2, 0]  # the counts always add up to the words


@test
def the_shadow_and_glow_blur_only_their_area_and_match_a_blur_of_the_whole_frame():
    """_blur_layer blurs the caption's area, not the frame: its pixels are those of a blur of the whole frame (checked
    at several radii, offsets and at the frame's edge)."""
    import cv2
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath

    from studio import caption_render as cr

    w, h = 480, 270

    def reference(path, radius, color, offset):  # the old whole-frame code
        mask = np.zeros((h, w), np.uint8)
        img = QImage(mask.data, w, h, w, QImage.Format.Format_Grayscale8)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(*offset)
        p.fillPath(path, QColor(255, 255, 255))
        p.end()
        k = max(1, int(radius) | 1)
        soft = cv2.GaussianBlur(mask, (0, 0), sigmaX=max(0.5, radius / 2.5)) if k > 1 else mask
        rgba = np.zeros((h, w, 4), np.uint8)
        a = (soft.astype(np.float32) * color.alphaF()).astype(np.uint8)
        rgba[..., 3] = a
        rgba[..., 0] = (a.astype(np.float32) * color.blue() / 255).astype(np.uint8)
        rgba[..., 1] = (a.astype(np.float32) * color.green() / 255).astype(np.uint8)
        rgba[..., 2] = (a.astype(np.float32) * color.red() / 255).astype(np.uint8)
        return rgba

    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    for text, at in (("Shadow", QPointF(120, 150)), ("Edge", QPointF(3, 12))):
        path = QPainterPath()
        path.addText(at, QFont("Nunito", 48), text)
        for radius, offset in ((3.0, (0.0, 0.0)), (9.0, (7.5, -4.0)), (14.5, (2.0, 3.0))):
            color = QColor(10, 200, 30, 180)
            img = cr._blur_layer(path, w, h, radius, color, offset)
            got = np.frombuffer(img.constBits(), np.uint8, count=img.sizeInBytes()).reshape(h, w, 4)
            assert np.array_equal(got, reference(path, radius, color, offset)), (text, radius, offset)


@test
def the_caption_fonts_are_listed_once_and_threads_can_ask_for_them_together():
    import threading

    from PySide6.QtGui import QGuiApplication

    from studio import caption_render as cr

    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    cr.load_caption_fonts(ROOT / "fonts")
    assert isinstance(cr._FONTS["families"], set) and "Montserrat" in cr._FONTS["families"]
    results: list[bool] = []
    threads = [threading.Thread(target=lambda: results.append(cr.font_exists("Montserrat"))) for _ in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert results == [True] * 8


@test
def style_files_say_what_was_limited_or_replaced_and_valid_styles_give_no_notes():
    from dataclasses import asdict

    _, notes = caption_style.from_dict({"size": 5, "color": "red", "animation": "spin"})
    assert "limited: size" in notes and "replaced: color" in notes and "replaced: animation" in notes, notes
    s, notes = caption_style.from_dict({"size": 5})
    assert s.size == 0.12 and notes == ["limited: size"], notes
    _, notes = caption_style.from_dict({"x": 3, "rotation": 370, "text_scale": 9})
    assert set(notes) == {"limited: x", "limited: rotation", "limited: text_scale"}, notes
    _, notes = caption_style.from_dict({"rotation": 180, "box": "wavy"})
    assert notes == ["replaced: box"], notes  # 180 degrees is a valid turn: no note
    _, notes = caption_style.from_dict(asdict(caption_style.CaptionStyle()))
    assert notes == [], notes
    for p in caption_style.PRESETS:
        assert caption_style.from_dict(asdict(p))[1] == [], p.name


@test
def colours_with_alpha_mix_alpha_and_six_digit_colours_stay_six_digit():
    mix = caption_style._mix_hex
    assert mix("#ffffff80", "#000000", 0.5) == "#808080c0", mix("#ffffff80", "#000000", 0.5)
    assert mix("#ffffff", "#00000080", 0.0) == "#ffffffff"  # a missing alpha counts as ff
    assert mix("#ffffff", "#00000080", 1.0) == "#00000080"
    assert mix("#ffffff", "#000000ff", 0.5) == "#808080ff"
    assert mix("#ffffff", "#000000", 0.5) == "#808080"  # 6 digits stay 6 digits
    # the presets' colours blend exactly as before (no alpha involved)
    assert caption_style.blend(caption_style.PRESETS[2], caption_style.PRESETS[3], 0.5).color == "#fff0a6"


@test
def e_mail_addresses_with_several_dots_are_found_whole():
    ws = words_of("Mail jan@mail.example.co.uk now")
    mails = [f for f in sensitive.find_sensitive(ws, "nl") if f.reason == "an e-mail address"]
    assert [f.text for f in mails] == ["jan@mail.example.co.uk"], mails
    spoken = words_of("write to john at mail dot example dot com today")
    mails = [f for f in sensitive.find_sensitive(spoken, "nl") if f.reason == "an e-mail address"]
    assert len(mails) == 1 and (mails[0].first, mails[0].last) == (2, 8), [(f.first, f.last, f.text) for f in mails]


if __name__ == "__main__":
    failed = 0
    only = sys.argv[1:]
    chosen = [fn for fn in tests if not only or any(o in fn.__name__ for o in only)]
    for fn in chosen:
        try:
            fn()
            print("PASS", fn.__name__)
        except Exception:
            failed += 1
            print("FAIL", fn.__name__)
            traceback.print_exc()
    print()
    print(f"{len(chosen) - failed} of {len(chosen)} passed")
    sys.stdout.flush()
    hard_exit(1 if failed else 0)
