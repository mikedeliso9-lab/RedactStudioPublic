"""Videos: writing the result (hidden frames, then FFmpeg adds the sound back without metadata)."""

from __future__ import annotations

import os
import secrets
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Protocol

import cv2

from engine.common import SOUND_ON_PICTURE_CLOCK, PathLike, Settings, ffmpeg_input, find_ffmpeg
from engine.hdr import open_video
from engine.names import TEMP_PREFIX, finish, saved_path, temp_name
from engine.render import Scene, render
from engine.tracking import Analysis, analysis_signature, analyze_video, hidden_boxes

# The temp folder prefix for the caption file. studio/captions_export.py removes leftover folders by this prefix.
LEFTOVER_PREFIX = "rs_cap_"
LANG3 = {"en": "eng", "nl": "dut", "de": "ger", "fr": "fre", "es": "spa", "it": "ita", "pt": "por", "pl": "pol",
         "tr": "tur", "ar": "ara", "zh": "chi", "ja": "jpn"}  # fmt: skip


@dataclass
class ExportExtras:
    """What a video export adds beyond hiding faces (captions, speech redaction). All optional.
    overlay(frame, index, covers) -> frame: burned-in captions (drawn by the studio's caption renderer).
    audio: a prepared sound file (speech redaction) used instead of the original sound.
    redacted_sound: speech redaction is on, so the ORIGINAL sound must never be used: without `audio` the video is
    saved silent.
    subtitles: SRT text added as a selectable caption track (mov_text in MP4 / MOV, SubRip in MKV), with only a
    language tag. container: ".mp4", ".mov" or ".mkv"."""

    overlay: Callable | None = None
    audio: PathLike | None = None
    redacted_sound: bool = False
    subtitles: str | None = None
    language: str = ""
    container: str = ".mp4"
    keep: list | None = None  # trim / split (engine/edit.py): only these source frames, the sound cut the same way
    fps: float = 0.0  # (the video's frame rate, for the sound's cut: set by render_video)
    crop: dict | None = None  # crop / reframe (engine/crop.py): the saved video is this box's size


class StopFlag(Protocol):
    """The export's stop object: is_set() is True once the user pressed Stop (or the app is closing)."""

    def is_set(self) -> bool: ...


# FFmpeg's time limit: FFMPEG_MIN_SECONDS plus FFMPEG_SECONDS_PER_VIDEO_SECOND per second of video. A run past it is
# killed and counts as failed (a hung encoder must not block the export for ever).
FFMPEG_MIN_SECONDS = 300.0
FFMPEG_SECONDS_PER_VIDEO_SECOND = 20.0
# An audio filter longer than this goes in a script file (a Windows command line holds at most 32 767 characters).
FILTER_SCRIPT_MIN = 4000
# H.264 needs even sides: an odd side loses its last column or row (as OpenCV already keeps them). Never scaled.
EVEN_SIDES = "crop=trunc(iw/2)*2:trunc(ih/2)*2:0:0"  # (anchored top-left: only the right / bottom go)
# Every saved video: no global or per-stream metadata, no chapters, no encoder version string (an empty value removes
# the "encoder" tag that libx264 writes itself, which -map_metadata does not remove), and the same bytes from any build.
SAVE_OPTIONS = [
    "-map_metadata", "-1", "-map_metadata:s", "-1", "-metadata:s", "encoder=", "-map_chapters", "-1",
    "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact",
]  # fmt: skip


def _stopped(stop: StopFlag | None) -> bool:
    return stop is not None and stop.is_set()


def _discard(path: Path) -> None:
    """Delete one of this export's own temporary files. A locked one stays; it is deleted at the next start."""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _run_ffmpeg(args: list[str], stop: StopFlag | None, seconds: float, cwd: Path) -> bool:
    """Run FFmpeg and wait. True when it finished with exit code 0. Stop, or the time limit, kills it (False).
    Its messages are read as UTF-8 with replacements: a message in any language never stops the export."""
    limit = FFMPEG_MIN_SECONDS + FFMPEG_SECONDS_PER_VIDEO_SECOND * max(seconds, 0.0)
    proc = subprocess.Popen(
        args, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )  # fmt: skip
    started = time.monotonic()
    try:
        while True:
            try:
                proc.communicate(timeout=0.5)  # (waits half a second, then checks Stop and the time limit)
                return proc.returncode == 0
            except subprocess.TimeoutExpired:
                if _stopped(stop) or time.monotonic() - started > limit:
                    proc.kill()
                    proc.communicate()
                    return False
    finally:
        if proc.poll() is None:  # (never leave FFmpeg running, whatever raised)
            proc.kill()
            proc.communicate()


# The picture's encoding, used once: straight from the redacted frames (_PipeWriter), or from OpenCV's file (no pipe)
H264 = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18"]


class _PipeWriter:
    """The redacted frames go straight into FFmpeg (H.264, metadata-free), so the picture is encoded ONCE: the sound
    step then copies it. Same calls as cv2.VideoWriter (isOpened, write, release) plus abort (Stop, an error).
    Nothing but the frames reaches FFmpeg: raw pictures on its input pipe, no file name of the original."""

    def __init__(self, ffmpeg: str, out: Path, size: tuple[int, int], fps: float):
        rate = Fraction(fps if fps > 0 else 30.0).limit_denominator(100000)  # (29.97 as 30000/1001: no drift)
        args = [
            ffmpeg, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{size[0]}x{size[1]}",
            "-r", f"{rate.numerator}/{rate.denominator}", "-i", "pipe:0", "-an", "-vf", EVEN_SIDES, *H264,
            *SAVE_OPTIONS, str(out),
        ]  # fmt: skip
        self.size = size
        self.proc: subprocess.Popen | None = None
        try:
            self.proc = subprocess.Popen(
                args, cwd=out.parent, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )  # fmt: skip
        except OSError:
            self.proc = None

    def isOpened(self) -> bool:  # noqa: N802 (cv2.VideoWriter's name)
        return self.proc is not None and self.proc.poll() is None

    def write(self, frame) -> None:
        """One frame. A frame of another size never reaches FFmpeg (it would shift every later picture)."""
        if self.proc is None or self.proc.stdin is None:
            raise OSError("the video encoder is not running")
        if frame.shape[:2] != (self.size[1], self.size[0]):
            raise ValueError("a frame of the wrong size")
        self.proc.stdin.write(memoryview(frame.astype("uint8", copy=False).tobytes()))  # (BrokenPipe: FFmpeg ended)

    def release(self, seconds: float = 0.0) -> bool:
        """The last frame was written: FFmpeg finishes the file. True when it did (exit code 0)."""
        if self.proc is None:
            return False
        try:
            if self.proc.stdin is not None:
                self.proc.stdin.close()
            limit = FFMPEG_MIN_SECONDS + FFMPEG_SECONDS_PER_VIDEO_SECOND * max(seconds, 0.0)
            return self.proc.wait(timeout=limit) == 0
        except (OSError, subprocess.TimeoutExpired):
            return False
        finally:
            self.abort()

    def abort(self) -> None:
        """Stop FFmpeg at once (Stop, an error); its half-written file is the caller's to delete."""
        proc = self.proc
        if proc is None:
            return
        if proc.poll() is None:
            proc.kill()
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass


def _cut_args(extras: ExportExtras, final: Path, made: list[Path]) -> list[str]:
    """The sound of the kept parts only, closed up like the picture. A long filter goes in a script file in the output
    folder (a temporary name, listed in `made` so it is removed); FFmpeg reads it by name, run in that folder."""
    if not extras.keep:
        return ["-af", SOUND_ON_PICTURE_CLOCK]  # (the sound placed on the picture's clock, see engine.common)
    from engine.edit import audio_filter

    graph = audio_filter(extras.keep, extras.fps or 30.0)
    if len(graph) <= FILTER_SCRIPT_MIN:
        return ["-af", graph]
    script = temp_name(final).with_suffix(".txt")
    made.append(script)
    script.write_text(graph, encoding="utf-8")
    # (a plain name: FFmpeg runs in the output folder, so no path is read as an option)
    return ["-/filter:a", script.name]


def _encode(
    ffmpeg: str,
    picture: Path,
    out: Path,
    final: Path,
    extras: ExportExtras,
    sound: str | None,
    stop: StopFlag | None,
    seconds: float,
    made: list[Path],
    encoded: bool = False,
) -> bool:
    """FFmpeg writes `out` from the silent picture, with the sound from `sound` (a file), or with no sound at all.
    encoded: the picture is already the final H.264 (_PipeWriter): copied as it is, never encoded twice."""
    # (every input first: FFmpeg gives an option written before an -i to that input)
    inputs, sound_out = [*ffmpeg_input(picture)], ["-an"]
    if sound is not None:
        inputs += ffmpeg_input(sound)
        sound_out = ["-map", "1:a:0?", *_cut_args(extras, final, made), "-c:a", "aac", "-shortest"]
    args = [
        ffmpeg, "-nostdin", "-y", "-loglevel", "error", *inputs, "-map", "0:v:0", *sound_out,
        *(["-c:v", "copy"] if encoded else ["-vf", EVEN_SIDES, *H264]), *SAVE_OPTIONS, str(out),
    ]  # fmt: skip
    return _run_ffmpeg(args, stop, seconds, final.parent)


def _add_track(
    ffmpeg: str,
    picture: Path,
    final: Path,
    extras: ExportExtras,
    srt_text: str,
    stop: StopFlag | None,
    seconds: float,
    made: list[Path],
) -> Path | None:
    """The caption track goes in a second step (video and sound copied as they are): -shortest with a subtitle input
    made FFmpeg wait for ever. Only a language tag; no other metadata. Returns the new file, or None if it failed."""
    with tempfile.TemporaryDirectory(prefix=LEFTOVER_PREFIX) as tmp:
        srt = Path(tmp) / "captions.srt"
        srt.write_text(srt_text, encoding="utf-8")
        with_track = temp_name(final)
        made.append(with_track)
        codec = "srt" if final.suffix.lower() == ".mkv" else "mov_text"
        args = [
            ffmpeg, "-nostdin", "-y", "-loglevel", "error", *ffmpeg_input(picture), *ffmpeg_input(srt),
            "-map", "0:v:0", "-map", "0:a?", "-map", "1:s:0", "-c:v", "copy", "-c:a", "copy", "-c:s", codec,
            "-metadata:s:s:0", f"language={LANG3.get(extras.language, 'und')}", *SAVE_OPTIONS, str(with_track),
        ]  # fmt: skip
        ok = _run_ffmpeg(args, stop, seconds, final.parent)
    return with_track if ok else None


def _save_without_ffmpeg(video_only: Path, final: Path, log: Callable[[str], None]) -> bool:
    """Without FFmpeg the silent picture (an MP4 from OpenCV) can only be the result as an MP4. A MOV or MKV is never
    made from it under that name: the wrong container under a result name is refused."""
    if final.suffix.lower() != ".mp4":
        _discard(video_only)
        log(
            f"  This video can't be saved as {final.suffix.lower()} without ffmpeg.exe (put it in the same folder as "
            "RedactStudio.exe). It was skipped; your original is unchanged."
        )
        return False
    finish(video_only, final)
    log(
        "  Saved without sound: ffmpeg.exe is missing (put it in the same folder as RedactStudio.exe). "
        "Hidden data was still removed."
    )
    return True


def add_audio(
    original: PathLike,
    video_only: Path,
    final: Path,
    log: Callable[[str], None],
    extras: ExportExtras | None = None,
    stop: StopFlag | None = None,
    seconds: float = 0.0,
    encoded: bool = False,
) -> bool:
    """Write `final` from the silent picture `video_only` and the sound (FFmpeg); video_only is removed at the end.
    encoded: video_only is already the final H.264 (made by _PipeWriter): it is copied, not encoded again.
    Returns True when `final` was saved under its name (complete). False: no file under the result name was made
    (Stop, or FFmpeg failed even without the sound). seconds: the video's length (sets the time limit)."""
    extras = extras or ExportExtras()
    final = Path(os.path.abspath(final))  # (FFmpeg runs in the output folder: every name it gets is absolute)
    ffmpeg = find_ffmpeg()
    if ffmpeg is None:
        return _save_without_ffmpeg(video_only, final, log)
    # The redacted sound couldn't be made: never the original's. The video then gets no sound at all.
    silent = extras.redacted_sound and not extras.audio
    sound = None if silent else str(extras.audio or original)
    made: list[Path] = [video_only]  # every file this step may leave: removed at the end, on every path
    fallback = False
    try:
        temp = temp_name(final)
        made.append(temp)
        ok = _encode(ffmpeg, video_only, temp, final, extras, sound, stop, seconds, made, encoded)
        if not ok and sound is not None and not _stopped(stop):
            # The sound step failed: the picture alone, encoded the same way (never the raw OpenCV file)
            ok = _encode(ffmpeg, video_only, temp, final, extras, None, stop, seconds, made, encoded)
            fallback = ok
        if ok and extras.subtitles and not _stopped(stop):
            with_track = _add_track(ffmpeg, temp, final, extras, extras.subtitles, stop, seconds, made)
            if with_track is None:
                log("  The caption track couldn't be added; the video was saved without it.")
            else:
                temp = with_track
        if not ok or _stopped(stop):
            if not _stopped(stop):
                log("  The video couldn't be saved, so no file was made. Your original is unchanged.")
            return False
        finish(temp, final)
    finally:
        for path in made:
            _discard(path)
    if fallback:
        log("  The sound couldn't be added, so the video was saved without sound. Hidden data was still removed.")
        return True
    if silent:
        log("  The redacted sound couldn't be made, so the video was saved without sound.")
    log("  Location, device, date and time removed.")
    return True


def _frames_left(index: int, total: int, keep: list | None) -> int:
    """How many frames from `index` on are left out of the saved copy (after a trim: only the kept ones count).
    At least 1, the frame just read. total comes from the file's header (it may be 0 when unknown)."""
    if not keep:
        left = total - index
    else:
        left = sum(max(0, b - max(a, index)) for a, b in keep)
    return max(1, left)


def render_video(
    path: PathLike,
    output_dir: PathLike,
    analysis: Analysis,
    s: Settings,
    edits: dict | None,
    log: Callable[[str], None],
    progress: Callable[[float], None],
    stop,
    report: dict | None = None,
    extras: ExportExtras | None = None,
) -> bool:
    """Write the blurred video from an analysis. Returns False if stopped.
    report: an optional dict, filled with "path" (the saved file) and "faces" (the faces hidden somewhere)."""
    if analysis.start > 0:  # (frames before it were never looked at; skipping them would also put the sound out)
        log("  Part of this video was not analyzed, so it was not saved. Analyze the whole video, then save again.")
        return True
    cap = open_video(path)  # (HDR: tone-mapped, as in the preview: engine/hdr.py)
    if not cap.isOpened():
        log("  This video couldn't be opened (it may be damaged). It was skipped; your original is unchanged.")
        return True
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

    output_dir = Path(output_dir)
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass  # the writer below fails then, and says so
    temp = output_dir / f"{TEMP_PREFIX}{secrets.token_hex(4)}.mp4"
    extras = extras or ExportExtras()
    final = saved_path(
        output_dir, s, True, extras.container if extras.container in (".mp4", ".mov", ".mkv") else ".mp4"
    )
    from engine import crop as crops

    crop = extras.crop if crops.is_set(extras.crop) else None
    size = crops.out_size(crop, w, h) if crop else (w, h)  # (the saved video's size follows the crop)
    ffmpeg = find_ffmpeg()
    writer: _PipeWriter | cv2.VideoWriter | None = None
    if ffmpeg is not None:  # encoded once, straight from the frames; OpenCV's writer if FFmpeg won't start
        writer = _PipeWriter(ffmpeg, temp, size, fps)
    encoded = writer is not None and writer.isOpened()
    if not encoded:
        if isinstance(writer, _PipeWriter):  # (it may still hold the temporary file: ended first)
            writer.abort()
            _discard(temp)
        writer = cv2.VideoWriter(str(temp), cv2.VideoWriter.fourcc(*"mp4v"), fps, size)
    assert writer is not None

    def abort() -> None:
        if isinstance(writer, _PipeWriter):
            writer.abort()
        else:
            writer.release()
        _discard(temp)

    if not writer.isOpened():
        cap.release()
        abort()
        log("  Couldn't save this video (the Output folder can't be written to). It was skipped.")
        return True

    index = 0
    outside = 0  # frames read that the analysis does not cover (left out)
    hidden = set()
    scene = Scene(s, analysis=analysis, edits=edits, overlay=extras.overlay, crop=crop)  # the ONE render path
    keep = extras.keep  # trim / split: only these source frames are written, each redacted as that frame
    extras.fps = fps
    todo = sum(b - a for a, b in keep) if keep else total
    written = 0
    try:
        while True:
            if stop.is_set():
                cap.release()
                abort()
                return False
            if keep:
                nxt = next((a for a, b in keep if b > index), None)
                if nxt is None:
                    break  # (past the last kept frame)
                if nxt > index:  # a removed part: step over it frame by frame, never seek
                    # (seeking is not frame-exact on variable frame rates, edit lists or the HDR pipe: the frame
                    # landed on would get another frame's redaction. grab() skips without making the picture.)
                    if not cap.grab():
                        break
                    index += 1
                    continue  # (one frame per turn: Cancel is still checked on long removed parts)
            ok, frame = cap.read()
            if not ok:
                break
            assert frame is not None  # (read() gives a picture when ok)
            if not analysis.covers(index):  # never write a frame the analysis has not seen: it could show a face
                if not outside:
                    log("  Part of this video was not analyzed, so that part was left out of the saved copy.")
                outside = _frames_left(index, total, keep)
                break  # (start is 0 here: an uncovered frame is past the analysis's end)
            if report is not None:
                hidden.update(p.id for p in hidden_boxes(analysis, index, s, edits))
            picture = render(frame, scene, index).picture  # captions drawn over the redacted frame
            try:
                writer.write(picture)
            except OSError:  # FFmpeg ended early (a full disk, a folder it can't write to): no file, the calm words
                if not isinstance(writer, _PipeWriter):
                    raise
                cap.release()
                abort()
                if stop.is_set():
                    return False
                log(
                    "  The video couldn't be saved (the Output folder may be full or can't be written to), so no "
                    "file was made. Your original is unchanged."
                )
                return True
            index += 1
            written += 1
            if todo > 0 and written % 5 == 0:
                progress(min(written / todo, 1.0))
        cap.release()
        if isinstance(writer, _PipeWriter):
            if not writer.release(written / fps):
                _discard(temp)
                if stop.is_set():
                    return False
                log("  The video couldn't be saved, so no file was made. Your original is unchanged.")
                return True
        else:
            writer.release()
        saved = add_audio(path, temp, final, log, extras, stop, written / fps, encoded)
    except BaseException:  # disk full, an error, the app closing: no half-written file stays behind
        cap.release()
        abort()
        raise
    if not saved:  # (no file under the result name and no report path: the queue says it was not saved)
        return not stop.is_set()
    if report is not None:
        report.update(path=final, faces=len(hidden), left_out=outside)  # left_out: frames not saved
    log(f"  Saved as {final.name}")
    return True


def process_video(
    path: PathLike,
    output_dir: PathLike,
    s: Settings,
    log: Callable[[str], None],
    progress: Callable[[float], None],
    stop,
    analysis: Analysis | None = None,
    edits: dict | None = None,
    report: dict | None = None,
    extras: ExportExtras | None = None,
) -> bool:
    """Analyze a video (unless an up-to-date analysis is given), then write the
    blurred version. Returns False if the user pressed Stop."""
    if analysis is not None and not getattr(analysis, "complete", False):  # (a part, analysed for playback)
        log("  Your analysis covers only part of this video, so it is analyzed again.")
        analysis = None
    if analysis is not None and analysis.signature == analysis_signature(s):
        log("  Using your analysis.")
        render_progress = progress
    else:
        if analysis is not None:
            log("  The settings changed since the analysis, so it is analyzed again.")
        analysis = analyze_video(path, s, lambda f: progress(f * 0.6), stop)
        if analysis is None:
            if stop.is_set():
                return False
            log("  This video couldn't be opened (it may be damaged). It was skipped; your original is unchanged.")
            return True

        def render_progress(f: float, /) -> None:
            progress(0.6 + f * 0.4)

    edited = sum(1 for k, v in (edits or {}).items() if v and isinstance(k, int))  # faces, not areas or merges
    if edited:
        log(f"  Your choices for {edited} face{'s' if edited != 1 else ''} are used.")
    if report is not None:
        report["analysis"] = analysis
    return render_video(path, output_dir, analysis, s, edits, log, render_progress, stop, report, extras)
