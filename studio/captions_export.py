"""Captions in an export (on the export queue's thread): the burned-in captions (the ONE caption renderer), the
speech-redacted sound, the caption track, the .srt / .vtt files next to the saved video (same neutral name), and the
speech check for the receipt. The job carries a snapshot made when EXPORT was pressed (row["captions"])."""

from __future__ import annotations

import copy
import shutil
import tempfile
import time
from pathlib import Path

import cv2

from engine import captions as cap
from engine import speech, speech_check
from engine.caption_style import CaptionStyle
from engine.hdr import open_video
from engine.video_io import LEFTOVER_PREFIX, ExportExtras  # (rs_cap_: also add_audio's folder)

LEFTOVER_AGE_S = 24 * 3600.0  # older than a day: never an export still running (in another run sharing the temp folder)


def snapshot(words, caps, style: CaptionStyle, overrides: dict, options: dict, language: str) -> dict:
    """What the export needs, copied (the user may go on editing while the queue works)."""
    return {
        "words": copy.deepcopy(words),
        "captions": copy.deepcopy(caps),
        "style": copy.deepcopy(style),
        "overrides": copy.deepcopy(overrides),  # caption index -> CaptionStyle
        "options": dict(options),
        "language": language,
    }


def cut_ranges(ranges, keep: list, fps: float) -> list[list[float]]:
    """Stretches in seconds of the original, as they are in the trimmed video (a stretch across a cut becomes one
    piece per kept part; a removed one is gone)."""
    from engine.edit import edit_of

    out = []
    for a, b in ranges:
        for sa, sb in keep:
            lo, hi = max(float(a) * fps, sa), min(float(b) * fps, sb)
            if hi > lo:
                out.append([edit_of(lo, keep) / fps, edit_of(hi, keep) / fps])
    return out


def plan_of(snap: dict) -> speech.AudioPlan:
    o = snap["options"]
    return speech.AudioPlan(
        redact=[(w.start, w.end) for w in snap["words"] if w.redacted],
        mode=o.get("audio_mode", "mute"),
        disguise=bool(o.get("disguise")),
        pitch=float(o.get("pitch", 4.0)),
        formant=float(o.get("formant", 3.0)),
        disguise_ranges=o.get("disguise_ranges"),
        silence=bool(o.get("silence")),
        silence_ranges=o.get("silence_ranges"),
    )


class CaptionExport:
    """Made for one queue row; use extras() before the export and finish() after it."""

    def __init__(self, snap: dict, video: Path, keep: list | None = None, fps: float = 30.0):
        self.redact_as = cap.REDACT_WORD if snap["options"].get("redact_as") == "word" else cap.REDACT_BAR
        self.keep = keep
        # Trimmed / split (engine/edit.py): the caption track, the files and the speech check use the EDITED clock
        if keep:
            from engine.edit import cut_captions, edit_of

            snap = dict(snap)
            snap["captions_cut"] = cut_captions(snap["captions"], keep, fps, self.redact_as)
            # Every word heard in the saved video, also one that starts in a removed part and ends in a kept one:
            # its kept tail is redacted in the sound, so the speech check must listen there (and the silence check
            # must know the bleep is there)
            words = []
            for w in snap["words"]:
                if any(w.start * fps < b and w.end * fps > a for a, b in keep):
                    w2 = copy.deepcopy(w)
                    w2.start, w2.end = edit_of(w.start * fps, keep) / fps, edit_of(w.end * fps, keep) / fps
                    words.append(w2)
            snap["words_cut"] = words
            silenced = snap["options"].get("silence_ranges")
            if silenced is not None:
                snap["silence_cut"] = cut_ranges(silenced, keep, fps)
        self.snap = snap
        self.video = Path(video)
        self.tmp = tempfile.TemporaryDirectory(prefix=LEFTOVER_PREFIX)

    def extras(self, container: str = ".mp4") -> ExportExtras:
        o, snap = self.snap["options"], self.snap
        extras = ExportExtras(language=snap["language"], container=container)
        if o.get("burn") and snap["captions"]:
            from . import caption_render as cr

            capv = open_video(self.video)  # (HDR: tone-mapped, as the picture is: engine/hdr.py)
            try:
                fps = capv.get(cv2.CAP_PROP_FPS) or 30.0
            finally:
                capv.release()
            caps = snap["captions"]
            if self.keep:  # (source clock, as the frames are drawn; never a word said in a removed part)
                from engine.edit import keep_words

                caps = keep_words(caps, self.keep, fps, self.redact_as)
            overrides = snap["overrides"]

            def style_of(c):
                i = caps.index(c)
                return overrides.get(i, snap["style"])

            def overlay(frame, index, covers):
                faces = [(c.x, c.y, c.w, c.h) for c in (covers or [])]
                t = index / fps
                c = cap.caption_at(caps, t)
                if c is None or not c.words:
                    return frame
                fh, fw = frame.shape[:2]  # (the picture as saved: already cut when the video is cropped)
                img = cr.render(c, style_of(c), t, fw, fh, True, faces, self.redact_as)
                return cr.composite(frame, img)

            extras.overlay = overlay
        plan = plan_of(snap)
        if plan.changes_audio():
            extras.redacted_sound = True  # (if the sound below can't be made, the video is saved silent)
            wav = Path(self.tmp.name) / "sound.wav"
            if speech.apply_plan(self.video, plan, wav):
                extras.audio = wav
        if o.get("track") and snap["captions"]:
            extras.subtitles = cap.to_srt(snap.get("captions_cut", snap["captions"]), self.redact_as)
        return extras

    def discard(self) -> None:
        """The export did not finish (cancelled, failed): remove the temporary folder. Safe to call twice."""
        try:
            self.tmp.cleanup()
        except Exception:
            pass

    def finish(self, saved: Path, receipt: dict) -> None:
        """After the export: .srt / .vtt next to the saved video, and the speech check on the receipt."""
        o, snap = self.snap["options"], self.snap
        saved = Path(saved)
        written = []
        if o.get("files") and snap["captions"]:
            from engine.names import finish, temp_name

            shown = snap.get("captions_cut", snap["captions"])
            for suffix, text in ((".srt", cap.to_srt(shown, self.redact_as)),
                                 (".vtt", cap.to_vtt(shown, self.redact_as))):  # fmt: skip
                target = saved.with_suffix(suffix)
                temp = temp_name(target)
                temp.write_text(text, encoding="utf-8")
                finish(temp, target)
                written.append(target.name)
        receipt["captionFiles"] = written
        plan = plan_of(snap)
        if plan.redact:
            words = snap.get("words_cut", snap["words"])  # (the saved video's clock)
            result = speech_check.check_redactions(saved, words, snap["language"], mode=plan.mode)
            receipt["speechCheck"] = speech_check.describe(result, plan.mode)
            receipt["speechOk"] = not result["audible"] and "error" not in result
            if result["audible"]:
                receipt["checkPassed"] = False
                receipt["findings"] = receipt.get("findings", []) + [
                    "Speech check: still audible: " + ", ".join(result["audible"])
                ]
        if plan.silence:  # the voice replaced with silence: the saved sound must be silent there
            ranges = snap.get("silence_cut", plan.silence_ranges)
            bleeped = []  # a bleep is the tone, not the voice: those words are left out of the silence check
            if plan.redact and plan.mode == "bleep":
                margin = speech.SAFETY + speech.FADE
                bleeped = [
                    (w.start - margin, w.end + margin) for w in snap.get("words_cut", snap["words"]) if w.redacted
                ]
            silent = speech_check.check_silence(saved, ranges, bleeped)
            receipt["silenceCheck"] = speech_check.describe_silence(silent)
            receipt["silenceOk"] = not silent["loud"] and "error" not in silent
            if silent["loud"]:
                receipt["checkPassed"] = False
                where = ", ".join(f"{a:.1f}-{b:.1f} s" for a, b in silent["loud"])
                receipt["findings"] = receipt.get("findings", []) + [f"Silence check: sound left at {where}"]
        if plan.disguise:  # nothing to measure (a voice is still there): said plainly, with its limit
            receipt["disguiseNote"] = "Voice disguise: applied. It can sometimes be reversed."
        self.tmp.cleanup()


def delete_leftover_folders() -> int:
    """At start: remove the rs_cap_ folders left by an export that was killed or crashed. Only folders older than a
    day (LEFTOVER_AGE_S): another run sharing the temp folder (tests, a second window) may be exporting now.
    Returns how many were removed; never raises (a folder that cannot be removed, e.g. one still open, is skipped)."""
    removed = 0
    try:
        root = Path(tempfile.gettempdir())
        cutoff = time.time() - LEFTOVER_AGE_S
        for folder in root.glob(LEFTOVER_PREFIX + "*"):
            try:
                if folder.is_symlink() or not folder.is_dir():
                    continue
                if folder.stat().st_mtime >= cutoff:
                    continue
                shutil.rmtree(folder)
                removed += 1
            except Exception:
                pass
    except Exception:
        pass
    return removed
