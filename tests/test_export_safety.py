"""Opsec: a video export never writes a frame its analysis has not seen (such a frame could show a face).

A partial analysis (made for playback: `count` frames, or starting later) must never lead to unredacted frames
in the saved copy: render_video leaves uncovered frames out, export_video analyzes the whole video again.
"""

import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from make_test_media import make_video  # noqa: E402  # type: ignore[import-not-found]

import core  # noqa: E402
from engine import video_io  # noqa: E402
from engine.common import ffmpeg_input, find_ffmpeg  # noqa: E402
from engine.names import TEMP_PREFIX  # noqa: E402
from engine.tracking import hidden_boxes  # noqa: E402
from studio.captions_export import CaptionExport, delete_leftover_folders  # noqa: E402


def frames_in(path: Path) -> int:
    cap = cv2.VideoCapture(str(path))
    n = 0
    while cap.read()[0]:
        n += 1
    cap.release()
    return n


def only_video(folder: Path) -> Path:
    found = [p for p in folder.iterdir() if p.suffix == ".mp4" and not p.name.startswith("~")]
    assert len(found) == 1, found
    return found[0]


def test_render_video_leaves_out_frames_the_analysis_did_not_cover(tmp_path):
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        pytest.skip("needs ffmpeg")

    src = tmp_path / "walk.mp4"
    make_video(src, w=640, h=360, fps=30, seconds=2)
    total = frames_in(src)
    s = core.Settings()
    part = core.analyze_video(src, s, lambda f: None, threading.Event(), start=0, count=20)
    assert part is not None and part.stop == 20 < total
    lines: list[str] = []
    out = tmp_path / "out"
    report: dict = {}
    assert core.render_video(src, out, part, s, {}, lines.append, lambda f: None, threading.Event(), report)
    assert report["left_out"] > 0
    assert frames_in(only_video(out)) == 20, "frames past the analysis were written"
    assert any("not analyzed" in line for line in lines), lines


def test_process_video_analyzes_again_when_the_analysis_starts_later(tmp_path):
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        pytest.skip("needs ffmpeg")

    src = tmp_path / "walk.mp4"
    make_video(src, w=640, h=360, fps=30, seconds=2)
    total = frames_in(src)
    s = core.Settings()
    late = core.analyze_video(src, s, lambda f: None, threading.Event(), start=10, count=20)
    assert late is not None and late.start == 10
    lines: list[str] = []
    out = tmp_path / "out"
    report: dict = {}
    assert core.process_video(
        src, out, s, lines.append, lambda f: None, threading.Event(), analysis=late, report=report
    )
    assert any("analyzed again" in line for line in lines), lines
    assert report["analysis"].start == 0 and report["analysis"].stop == total
    assert frames_in(only_video(out)) == total


def test_render_video_refuses_an_analysis_that_starts_later(tmp_path):
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        pytest.skip("needs ffmpeg")

    src = tmp_path / "walk.mp4"
    make_video(src, w=640, h=360, fps=30, seconds=1)
    s = core.Settings()
    late = core.analyze_video(src, s, lambda f: None, threading.Event(), start=5, count=10)
    assert late is not None and late.start == 5
    lines: list[str] = []
    out = tmp_path / "out"
    assert core.render_video(src, out, late, s, {}, lines.append, lambda f: None, threading.Event())
    assert not out.exists() or not [p for p in out.iterdir() if p.suffix == ".mp4"], "a video was saved"
    assert any("not analyzed" in line for line in lines), lines


def test_process_video_analyzes_again_when_the_analysis_stops_early(tmp_path):
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        pytest.skip("needs ffmpeg")

    src = tmp_path / "walk.mp4"
    make_video(src, w=640, h=360, fps=30, seconds=1)
    total = frames_in(src)
    s = core.Settings()
    whole = core.analyze_video(src, s, lambda f: None, threading.Event())
    part = core.analyze_video(src, s, lambda f: None, threading.Event(), start=0, count=10)
    assert whole is not None and whole.complete and whole.stop == total
    assert part is not None and not part.complete
    lines: list[str] = []
    report: dict = {}
    out = tmp_path / "out"
    assert core.process_video(
        src, out, s, lines.append, lambda f: None, threading.Event(), analysis=part, report=report
    )
    assert any("analyzed again" in line for line in lines), lines
    assert report["analysis"].complete and frames_in(only_video(out)) == total


def _snap() -> dict:
    return {"options": {}, "captions": [], "words": [], "style": None, "overrides": {}, "language": "en"}


def _age(folder: Path, seconds: float) -> None:
    """Set a folder's modified time `seconds` into the past (set last: adding files changes it)."""
    past = time.time() - seconds
    os.utime(folder, (past, past))


def test_caption_export_discard_removes_its_folder_and_is_safe_twice(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    job = CaptionExport(_snap(), tmp_path / "walk.mp4")
    made = Path(job.tmp.name)
    assert made.is_dir() and made.parent == tmp_path and made.name.startswith("rs_cap_")
    (made / "sound.wav").write_bytes(b"RIFF")
    job.discard()
    assert not made.exists()
    job.discard()  # a second call: no error, nothing to remove
    assert not made.exists()


def test_delete_leftover_folders_removes_only_old_caption_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    old = tmp_path / "rs_cap_old"
    old.mkdir()
    (old / "sound.wav").write_bytes(b"RIFF")
    _age(old, 26 * 3600)
    fresh = tmp_path / "rs_cap_fresh"  # a second window's export, running now
    fresh.mkdir()
    (fresh / "sound.wav").write_bytes(b"RIFF")
    other = tmp_path / "other_old"  # not ours: never touched, however old
    other.mkdir()
    _age(other, 26 * 3600)
    stray = tmp_path / "rs_cap_stray.txt"  # a file with our name: not a folder, kept
    stray.write_text("x", encoding="utf-8")
    _age(stray, 26 * 3600)
    assert delete_leftover_folders() == 1
    assert not old.exists()
    assert fresh.is_dir() and (fresh / "sound.wav").exists()
    assert other.is_dir()
    assert stray.is_file()
    assert delete_leftover_folders() == 0  # nothing left to remove the second time


def test_delete_leftover_folders_never_raises_without_a_temp_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "missing"))
    assert delete_leftover_folders() == 0


def test_video_io_temp_prefix_matches_the_leftover_clean_up():
    # A killed mux leaves its caption folder behind; start-up removes folders by this prefix, so both must agree.
    from engine import video_io
    from studio import captions_export

    assert video_io.LEFTOVER_PREFIX == captions_export.LEFTOVER_PREFIX == "rs_cap_"


# --- Partial analysis, saved copy: the sound length and the redaction of every saved frame -----------------------

FACE_MIN_DIFF = 20.0  # mean colour difference (0-255) in the middle of a hidden face: a blurred face is far from it
BACKGROUND_MAX_DIFF = (
    6.0  # the same measure in a corner with no face: must stay close (the check looks at the right place)
)
SOUND_MARGIN = 0.1  # seconds: AAC's own padding and the last frame


def seconds_of_sound(path: Path) -> float | None:
    """The length of the first sound track, measured by decoding it with the FFmpeg the engine uses.
    None when the file has no sound track."""
    ffmpeg = find_ffmpeg()
    assert ffmpeg, "FFmpeg is needed to measure the sound"
    result = subprocess.run(
        [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "info", *ffmpeg_input(path), "-map", "0:a:0",
         "-f", "null", "-"],
        capture_output=True,
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )  # fmt: skip
    if result.returncode != 0:
        return None
    stamps = re.findall(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)", result.stderr)
    if not stamps:
        return None
    hours, minutes, secs = stamps[-1]
    return int(hours) * 3600 + int(minutes) * 60 + float(secs)


def _partial_export(tmp_path: Path, seconds: int = 1, count: int = 12):
    """A 1080p clip (the detector finds its faces) analysed for its first `count` frames only, then saved."""
    src = tmp_path / "walk.mp4"
    make_video(src, w=1920, h=1080, fps=30, seconds=seconds)
    if not src.exists():  # no FFmpeg: make_video wrote an .avi
        src = src.with_suffix(".avi")
    s = core.Settings()
    part = core.analyze_video(src, s, lambda f: None, threading.Event(), start=0, count=count)
    assert part is not None and part.start == 0 and part.stop == count < frames_in(src)
    out = tmp_path / "out"
    report: dict = {}
    assert core.render_video(src, out, part, s, {}, lambda line: None, lambda f: None, threading.Event(), report)
    assert report["left_out"] > 0, "the trailing frames were not left out"
    return src, part, s, only_video(out)


def test_saved_sound_is_as_long_as_the_saved_picture_after_frames_are_left_out(tmp_path):
    if find_ffmpeg() is None:
        pytest.skip("FFmpeg is not installed: the sound length can't be measured (the check is skipped, not passed)")
    src, part, _s, saved = _partial_export(tmp_path)
    heard = seconds_of_sound(src)
    assert heard is not None, "the test video has no sound track (make_video needs FFmpeg)"
    sound = seconds_of_sound(saved)
    assert sound is not None, "the saved copy has no sound track"
    cap = cv2.VideoCapture(str(saved))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    cap.release()
    picture = frames_in(saved) / fps
    assert picture == pytest.approx(part.stop / fps, abs=1 / fps), "the saved picture is not the analysed part"
    assert abs(sound - picture) <= 1 / fps + SOUND_MARGIN, f"sound {sound:.3f} s, picture {picture:.3f} s"


def test_every_saved_frame_redacts_the_face_region(tmp_path):
    src, part, s, saved = _partial_export(tmp_path)
    before_cap = cv2.VideoCapture(str(src))
    after_cap = cv2.VideoCapture(str(saved))
    checked = 0
    try:
        for index in range(part.stop):
            ok_before, before = before_cap.read()
            ok_after, after = after_cap.read()
            assert ok_before and ok_after, f"frame {index} is missing"
            faces = hidden_boxes(part, index, s, {})
            assert faces, f"no face was hidden in frame {index}: the test video has no face there"
            for p in faces:
                x, y, w, h = int(p.x), int(p.y), int(p.w), int(p.h)
                # the middle half of the face: the blur covers it, the edge of the frame or the box does not matter
                region = (slice(y + h // 4, y + 3 * h // 4), slice(x + w // 4, x + 3 * w // 4))
                diff = float(np.abs(after[region].astype(float) - before[region].astype(float)).mean())
                assert diff > FACE_MIN_DIFF, f"frame {index}: face {p.id} is not redacted (difference {diff:.1f})"
                checked += 1
            corner = (slice(0, 60), slice(0, 100))  # top left: no face there (checked on its own, not the whole frame)
            background = float(np.abs(after[corner].astype(float) - before[corner].astype(float)).mean())
            assert background < BACKGROUND_MAX_DIFF, f"frame {index}: the picture outside the face changed"
        assert not after_cap.read()[0], "the saved copy has more frames than the analysis covers"
    finally:
        before_cap.release()
        after_cap.release()
    assert checked == part.stop, f"only {checked} face regions were compared"


# --- Saving the video: the sound step, the container, odd sizes, metadata, long trims, frames left out ---------------

MATROSKA_MAGIC = b"\x1a\x45\xdf\xa3"  # the first bytes of every .mkv file


def _ffmpeg() -> str:
    ffmpeg = find_ffmpeg()
    if ffmpeg is None:
        pytest.skip("FFmpeg is not installed: the sound step can't be tested (the check is skipped, not passed)")
    return ffmpeg


def _make(ffmpeg: str, out: Path, *args: str) -> Path:
    subprocess.run([ffmpeg, "-nostdin", "-y", "-loglevel", "error", *args, str(out)], check=True)
    return out


def _picture(tmp_path: Path, size: str = "320x240") -> Path:
    """A silent picture as the export writes it: MPEG-4 in an MP4 (OpenCV's writer)."""
    return _make(_ffmpeg(), tmp_path / "picture.mp4", "-f", "lavfi", "-i", f"testsrc=size={size}:rate=30:duration=1",
                 "-c:v", "mpeg4", "-pix_fmt", "yuv420p")  # fmt: skip


def _sound(tmp_path: Path, *tags: str) -> Path:
    return _make(_ffmpeg(), tmp_path / "sound.m4a", "-f", "lavfi", "-i", "sine=duration=1", "-c:a", "aac", *tags)


def _info(path: Path) -> str:
    """FFmpeg's own description of a file (its streams, sizes and tags)."""
    r = subprocess.run([_ffmpeg(), "-hide_banner", "-nostdin", "-i", str(path)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")  # fmt: skip
    return r.stderr


def _leftovers(folder: Path) -> list[str]:
    """Half-written files of an export still in the folder (none may be left after an export)."""
    if not folder.is_dir():
        return []
    return [p.name for p in folder.iterdir() if p.name.startswith(TEMP_PREFIX)]


def test_an_odd_sized_picture_is_saved_with_its_sound_at_even_sides(tmp_path):
    # H.264 needs even sides. An odd-sized picture used to fail the sound step, so the video was saved without sound.
    picture = _picture(tmp_path, size="641x359")
    sound = _sound(tmp_path)
    final = tmp_path / "out" / "VID_0001.mp4"
    final.parent.mkdir()
    lines: list[str] = []
    saved = video_io.add_audio(sound, picture, final, lines.append)
    info = _info(final)
    assert "Audio:" in info, lines
    assert "640x358" in info, info  # the last column and row are cut off; nothing is scaled
    assert saved is True


def test_an_odd_sized_video_exports_with_its_sound(tmp_path):
    ffmpeg = _ffmpeg()
    src = _make(ffmpeg, tmp_path / "odd.mp4", "-f", "lavfi", "-i", "testsrc=size=641x359:rate=30:duration=1",
                "-f", "lavfi", "-i", "sine=duration=1", "-c:v", "mpeg4", "-pix_fmt", "yuv420p", "-c:a", "aac",
                "-shortest")  # fmt: skip
    s = core.Settings()
    analysis = core.analyze_video(src, s, lambda f: None, threading.Event())
    assert analysis is not None and analysis.complete
    report: dict = {}
    out = tmp_path / "out"
    assert core.render_video(src, out, analysis, s, {}, lambda m: None, lambda f: None, threading.Event(), report)
    info = _info(Path(report["path"]))
    assert "Audio:" in info and "640x358" in info, info


def test_a_failed_sound_step_never_leaves_the_wrong_container_under_a_result_name(tmp_path):
    # The sound step fails (its input is no sound). An MP4 renamed to .mkv was saved before: a real Matroska file
    # or nothing may carry the result name.
    picture = _picture(tmp_path)
    broken = tmp_path / "broken.m4a"
    broken.write_bytes(b"not a sound file " * 50)
    out = tmp_path / "out"
    final = out / "VID_0002.mkv"
    out.mkdir()
    lines: list[str] = []
    saved = video_io.add_audio(broken, picture, final, lines.append)
    assert _leftovers(out) == [], "a half-written file was left behind"
    if final.exists():
        assert final.read_bytes()[:4] == MATROSKA_MAGIC, "a file under the .mkv name is not Matroska"
    assert saved is final.exists(), lines
    assert not picture.exists(), "the silent picture was not removed"


def test_a_failed_sound_step_saves_the_picture_encoded_again_not_the_raw_file(tmp_path):
    picture = _picture(tmp_path)
    broken = tmp_path / "broken.m4a"
    broken.write_bytes(b"not a sound file " * 50)
    out = tmp_path / "out"
    final = out / "VID_0003.mp4"
    out.mkdir()
    lines: list[str] = []
    saved = video_io.add_audio(broken, picture, final, lines.append)
    info = _info(final)
    assert "h264" in info and "Audio:" not in info, info  # the same encoder and settings as any saved video
    assert _leftovers(out) == []
    assert any("sound couldn't be added" in line for line in lines), lines
    assert saved is True


def test_stop_before_the_sound_step_leaves_no_file(tmp_path):
    picture = _picture(tmp_path)
    sound = _sound(tmp_path)
    out = tmp_path / "out"
    final = out / "VID_0004.mp4"
    out.mkdir()
    stop = threading.Event()
    stop.set()
    assert video_io.add_audio(sound, picture, final, lambda m: None, None, stop, 1.0) is False
    assert not final.exists()
    assert _leftovers(out) == []
    assert not picture.exists()


def test_an_ffmpeg_run_past_its_time_limit_is_killed_and_counts_as_failed(monkeypatch, tmp_path):
    monkeypatch.setattr(video_io, "FFMPEG_MIN_SECONDS", 0.5)
    monkeypatch.setattr(video_io, "FFMPEG_SECONDS_PER_VIDEO_SECOND", 0.0)
    started = time.monotonic()
    assert video_io._run_ffmpeg([sys.executable, "-c", "import time; time.sleep(120)"], None, 0.0, tmp_path) is False
    assert time.monotonic() - started < 30


def test_the_saved_video_keeps_no_tags_of_the_original_and_no_encoder_name(tmp_path):
    sound = _sound(tmp_path, "-metadata", "title=SecretPlace", "-metadata:s:a:0", "comment=SecretNote")
    picture = _picture(tmp_path)
    final = tmp_path / "out" / "VID_0005.mp4"
    final.parent.mkdir()
    saved = video_io.add_audio(sound, picture, final, lambda m: None)
    info = _info(final)
    assert "SecretPlace" not in info and "SecretNote" not in info, info
    assert "Lavc" not in info and "Lavf" not in info, info
    assert saved is True


def test_left_out_counts_every_frame_the_analysis_did_not_cover(tmp_path):
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        pytest.skip("needs ffmpeg")

    src = tmp_path / "walk.mp4"
    make_video(src, w=640, h=360, fps=30, seconds=2)
    total = frames_in(src)
    s = core.Settings()
    part = core.analyze_video(src, s, lambda f: None, threading.Event(), start=0, count=20)
    assert part is not None and part.stop == 20
    report: dict = {}
    assert core.render_video(src, tmp_path / "out", part, s, {}, lambda m: None, lambda f: None, threading.Event(),
                             report)  # fmt: skip
    assert report["left_out"] == total - 20
    trimmed: dict = {}
    extras = video_io.ExportExtras(keep=[[0, 10], [30, 50]])  # only the kept frames from 30 on are left out: 20
    assert core.render_video(src, tmp_path / "out2", part, s, {}, lambda m: None, lambda f: None, threading.Event(),
                             trimmed, extras)  # fmt: skip
    assert trimmed["left_out"] == 20


def test_a_trim_with_hundreds_of_kept_parts_saves_every_part_and_its_sound(tmp_path):
    # A Windows command line holds 32 767 characters: a long list of kept parts made the sound step fail.
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        pytest.skip("needs ffmpeg")

    src = tmp_path / "long.mp4"
    make_video(src, w=320, h=240, fps=30, seconds=40)
    total = frames_in(src)
    s = core.Settings()
    analysis = core.analyze_video(src, s, lambda f: None, threading.Event())
    assert analysis is not None and analysis.complete
    keep = [[2 * k, 2 * k + 1] for k in range(min(600, total // 2))]
    out = tmp_path / "out"
    report: dict = {}
    extras = video_io.ExportExtras(keep=keep)
    assert core.render_video(src, out, analysis, s, {}, lambda m: None, lambda f: None, threading.Event(), report,
                             extras)  # fmt: skip
    saved = Path(report["path"])
    assert frames_in(saved) == len(keep)
    heard = seconds_of_sound(saved)
    assert heard is not None and heard == pytest.approx(len(keep) / 30, abs=0.3), heard
    assert _leftovers(out) == []


def _analyzed(tmp_path: Path, w: int = 320, h: int = 240):
    src = tmp_path / "walk.mp4"
    make_video(src, w=w, h=h, fps=30, seconds=1)
    s = core.Settings()
    analysis = core.analyze_video(src, s, lambda f: None, threading.Event())
    assert analysis is not None
    return src, s, analysis


def test_with_ffmpeg_the_picture_is_encoded_once_and_the_sound_step_copies_it(tmp_path, monkeypatch):
    if find_ffmpeg() is None:
        pytest.skip("needs ffmpeg")
    src, s, analysis = _analyzed(tmp_path, 321, 241)  # (odd sides: cut to even in the one encoding)
    calls: list[bool] = []
    real = video_io._encode

    def spy(*args, **kwargs):
        calls.append(bool(args[9] if len(args) > 9 else kwargs.get("encoded", False)))
        return real(*args, **kwargs)

    monkeypatch.setattr(video_io, "_encode", spy)
    out, report = tmp_path / "out", {}
    assert core.render_video(src, out, analysis, s, {}, lambda m: None, lambda f: None, threading.Event(), report)
    assert calls == [True], calls  # copied, never encoded a second time
    info = _info(Path(report["path"]))
    assert "h264" in info and "320x240" in info and "Audio:" in info, info
    assert "Lavc" not in info and "Lavf" not in info, info
    assert frames_in(Path(report["path"])) == frames_in(src)
    assert _leftovers(out) == []


def test_when_the_encoder_will_not_start_opencvs_writer_still_saves_the_video(tmp_path, monkeypatch):
    if find_ffmpeg() is None:
        pytest.skip("needs ffmpeg")
    src, s, analysis = _analyzed(tmp_path)
    monkeypatch.setattr(video_io._PipeWriter, "isOpened", lambda self: False)
    out, report = tmp_path / "out", {}
    assert core.render_video(src, out, analysis, s, {}, lambda m: None, lambda f: None, threading.Event(), report)
    info = _info(Path(report["path"]))
    assert "h264" in info, info  # (OpenCV's file, encoded by the sound step as before)
    assert frames_in(Path(report["path"])) == frames_in(src)
    assert _leftovers(out) == []


def test_an_encoder_that_fails_at_the_end_leaves_no_file_and_says_so(tmp_path, monkeypatch):
    if find_ffmpeg() is None:
        pytest.skip("needs ffmpeg")
    src, s, analysis = _analyzed(tmp_path)
    real = video_io._PipeWriter.release

    def broken(self, seconds=0.0):
        real(self, seconds)
        return False

    monkeypatch.setattr(video_io._PipeWriter, "release", broken)
    out, report, lines = tmp_path / "out", {}, []
    assert core.render_video(src, out, analysis, s, {}, lines.append, lambda f: None, threading.Event(), report)
    assert "path" not in report
    assert [p for p in out.iterdir() if p.suffix == ".mp4"] == [], list(out.iterdir())
    assert any("couldn't be saved" in line for line in lines), lines


def test_stop_during_the_encoding_ends_ffmpeg_and_leaves_no_file(tmp_path):
    if find_ffmpeg() is None:
        pytest.skip("needs ffmpeg")
    src, s, analysis = _analyzed(tmp_path)
    stop = threading.Event()
    seen = []

    def progress(f):
        seen.append(f)
        if len(seen) == 2:
            stop.set()

    out, report = tmp_path / "out", {}
    assert core.render_video(src, out, analysis, s, {}, lambda m: None, progress, stop, report) is False
    assert "path" not in report
    assert list(out.iterdir()) == [], list(out.iterdir())


def test_an_encoder_that_ends_at_the_first_frame_leaves_no_file_and_says_so(tmp_path, monkeypatch):
    """FFmpeg can start, then end before taking a frame (a full disk, an Output folder it can't write to): the next
    write breaks the pipe. That is the calm message and no file, never an error out of the export."""
    if find_ffmpeg() is None:
        pytest.skip("needs ffmpeg")
    src, s, analysis = _analyzed(tmp_path)

    def gone(self, frame):
        self.abort()
        raise BrokenPipeError("the encoder ended")

    monkeypatch.setattr(video_io._PipeWriter, "write", gone)
    out, report, lines = tmp_path / "out", {}, []
    assert core.render_video(src, out, analysis, s, {}, lines.append, lambda f: None, threading.Event(), report)
    assert "path" not in report
    assert list(out.iterdir()) == [], list(out.iterdir())
    assert any("couldn't be saved" in line for line in lines), lines
