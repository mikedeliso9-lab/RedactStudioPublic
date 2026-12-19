"""Trim and split (1.3 Part B, item 4): the kept segments (engine/edit.py), the export of only those frames with the
sound and the captions cut the same way, and the app (marks, split, remove with the gap closed, undo, stepping over a
removed part). Every exported frame is redacted as its own source frame: the leak check runs over every frame of a
trimmed export. Synthetic media only.

Run:  .venv\\Scripts\\python tests/test_trim.py [words in test names]
"""

import os
import subprocess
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
os.environ.pop("REDACTSTUDIO_DEV", None)
os.environ["REDACTSTUDIO_ANIMATIONS"] = "0"
os.environ.setdefault("REDACTSTUDIO_SOUND", "null")
os.environ["REDACTSTUDIO_DATA"] = tempfile.mkdtemp(prefix="rs_test_trim_")  # never the user's real folders

import cv2  # noqa: E402
import make_test_media  # noqa: E402
import numpy as np  # noqa: E402

import core  # noqa: E402
from engine import edit  # noqa: E402
from engine.common import find_ffmpeg, imwrite  # noqa: E402

tests = []
MEDIA = Path(tempfile.mkdtemp(prefix="rs_trim_media_"))
APP: dict[str, Any] = {}


def test(fn):
    tests.append(fn)
    return fn


def walk(seconds=6):
    path = MEDIA / "walk.mp4"
    if not path.exists():
        make_test_media.make_video(path, w=960, h=540, seconds=seconds)
    return path


def frames_of(path):
    cap = cv2.VideoCapture(str(path))
    out = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        out.append(f)
    cap.release()
    return out


def sound_seconds(path):
    r = subprocess.run([cast(str, find_ffmpeg()), "-hide_banner", "-nostdin", "-i", str(path), "-map", "0:a:0", "-f", "null", "-"],
                       capture_output=True, text=True, errors="replace")  # fmt: skip
    times = [ln.split("time=")[1].split()[0] for ln in r.stderr.splitlines() if "time=" in ln]
    h, m, s = times[-1].split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


# ---------- engine/edit.py ----------


@test
def segments_map_both_ways_and_edits_close_the_gap():
    segs = edit.segments(None, 100)
    assert segs == [[0, 100]] and not edit.is_cut(None, 100)
    segs = edit.split(segs, 40)
    assert segs == [[0, 40], [40, 100]] and edit.is_cut(edit.as_trim(segs, 100), 100)
    segs = edit.remove(segs, 20, 50)  # ripple delete of 20..49
    assert segs == [[0, 20], [50, 100]] and edit.length(segs) == 70
    assert edit.edit_of(10, segs) == 10 and edit.edit_of(50, segs) == 20 and edit.edit_of(30, segs) == 20
    for e in range(70):
        assert edit.edit_of(edit.source_of(e, segs), segs) == e
    assert edit.snap(30, segs) == 50 and edit.snap(30, segs, -1) == 19
    assert edit.keep_only(segs, 10, 60) == [[10, 20], [50, 60]]
    assert edit.remove([[0, 100]], 0, 100) == [[0, 100]]  # never everything
    assert edit.as_trim([[0, 100]], 100) is None
    # A damaged or hand-edited project: out of order and overlapping parts never show or export a frame twice
    assert edit.segments({"keep": [[50, 80], [0, 30], [20, 60], [90, 200]]}, 100) == [[0, 30], [30, 60], [60, 80],
                                                                                         [90, 100]]  # fmt: skip
    assert edit.segments({"keep": [[0, 40], [40, 100]]}, 100) == [[0, 40], [40, 100]]  # a split stays a split


@test
def captions_move_up_with_the_video_and_removed_ones_go():
    from engine.captions import Caption, Word

    fps = 10.0
    caps = [Caption([Word("a", 1.0, 1.5)], 1.0, 1.5), Caption([Word("b", 3.0, 3.5)], 3.0, 3.5),
            Caption([Word("c", 6.0, 7.0)], 6.0, 7.0)]  # fmt: skip
    segs = [[0, 20], [50, 100]]  # 2.0 s .. 5.0 s removed
    out = edit.cut_captions(caps, segs, fps)
    assert [round(c.start, 2) for c in out] == [1.0, 3.0], [(c.start, c.end) for c in out]
    assert round(out[1].end, 2) == 4.0 and caps[2].start == 6.0  # (the originals are not changed)


@test
def caption_words_said_in_a_removed_part_are_left_out():
    from engine.captions import Caption, Word, refresh_lines

    fps = 10.0
    words = [Word(" Meet", 1.0, 1.4), Word(" Anna", 2.2, 2.6), Word(" Smith", 2.7, 3.0), Word(" today.", 4.0, 4.5)]
    caps = [Caption(words, 1.0, 4.5)]
    refresh_lines(caps)
    segs = [[0, 20], [35, 100]]  # 2.0 s .. 3.5 s removed: "Anna Smith"
    src = edit.keep_words(caps, segs, fps)
    assert len(src) == 1 and "Anna" not in src[0].text() and "Smith" not in src[0].text(), src[0].text()
    assert src[0].start == 1.0 and "Meet" in src[0].text() and "today" in src[0].text()  # still the source clock
    out = edit.cut_captions(caps, segs, fps)
    assert [w.clean for w in out[0].words] == ["Meet", "today."], [w.clean for w in out[0].words]
    assert round(out[0].words[1].start, 2) == 2.5  # 4.0 s, moved up by the 1.5 s removed
    assert "Anna" in caps[0].text()  # (the originals are not changed)


@test
def the_sound_of_a_removed_part_is_cut_to_the_sample():
    import wave

    ffmpeg = find_ffmpeg()
    if ffmpeg is None:
        print("   SKIPPED: ffmpeg is missing")
        return
    rate, folder = 48000, Path(tempfile.mkdtemp())
    t = np.arange(int(4.0 * rate)) / rate
    loud = ((t >= 1.0) & (t < 2.5)) * 20000 * np.sin(2 * np.pi * 440 * t)  # only the part that is removed
    src, out = folder / "src.wav", folder / "out.wav"
    with wave.open(str(src), "wb") as f:
        f.setnchannels(1), f.setsampwidth(2), f.setframerate(rate)
        f.writeframes(loud.astype("<i2").tobytes())
    segs = [[0, 10], [25, 40]]  # at 10 fps: 0-1 s and 2.5-4 s kept
    subprocess.run([ffmpeg, "-nostdin", "-y", "-loglevel", "error", "-i", str(src), "-af", edit.audio_filter(segs, 10.0),
                    "-c:a", "pcm_s16le", str(out)], check=True)  # fmt: skip
    with wave.open(str(out), "rb") as f:
        kept = np.frombuffer(f.readframes(f.getnframes()), "<i2")
    assert abs(len(kept) - int(2.5 * rate)) <= 2, len(kept)
    assert np.abs(kept.astype(np.int32)).max() < 50, int(np.abs(kept.astype(np.int32)).max())  # not one loud scrap


# ---------- the export ----------


@test
def a_trimmed_export_has_only_the_kept_frames_each_redacted_as_before():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    path = walk()
    s = core.Settings()
    analysis = core.analyze_video(path, s, lambda f: None, threading.Event())
    assert analysis is not None
    full_dir, cut_dir = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
    full, cut = {}, {}
    assert core.render_video(path, full_dir, analysis, s, {}, lambda m: None, lambda f: None, threading.Event(), full)
    keep = [[10, 60], [120, 170]]  # (a 2 s part removed from the middle, the end dropped)
    from engine.video_io import ExportExtras

    assert core.render_video(path, cut_dir, analysis, s, {}, lambda m: None, lambda f: None, threading.Event(), cut,
                             ExportExtras(keep=keep))  # fmt: skip
    a, b = frames_of(full["path"]), frames_of(cut["path"])
    assert len(b) == edit.length(keep), (len(b), edit.length(keep))
    for i in range(0, len(b), 7):
        src = int(edit.source_of(i, keep))
        diff = np.abs(b[i].astype(int) - a[src]).mean()
        assert diff < 4.0, (i, src, diff)  # the same frame, redacted the same (video compression only)
    assert abs(sound_seconds(cut["path"]) - edit.length(keep) / 30.0) < 0.15


@test
def the_leak_check_passes_on_every_frame_of_a_trimmed_export():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from studio.export_queue import run_leak_check

    path = walk()
    s = core.Settings()
    analysis = core.analyze_video(path, s, lambda f: None, threading.Event())
    assert analysis is not None
    keep = [[0, 40], [90, 150]]
    from engine.video_io import ExportExtras

    report = {}
    out = Path(tempfile.mkdtemp())
    assert core.render_video(path, out, analysis, s, {}, lambda m: None, lambda f: None, threading.Event(), report,
                             ExportExtras(keep=keep))  # fmt: skip
    report["analysis"] = analysis
    row = {"kind": "videos", "edits": {}, "trim": keep}
    result = run_leak_check(row, report, s, lambda f: None, threading.Event())
    assert result is not None
    assert result["frames"] == edit.length(keep), result["frames"]
    assert not result["leaks"], result["leaks"][:3]


@test
def a_long_cut_lands_on_the_exact_frame_in_a_variable_frame_rate_video():
    ffmpeg = find_ffmpeg()
    if ffmpeg is None:
        print("skipped: FFmpeg not found")
        return
    from engine.hdr import open_video
    from engine.video_io import ExportExtras

    work = Path(tempfile.mkdtemp(prefix="rs_trim_vfr_"))
    n = 150
    for i in range(n):  # frame i: flat grey, 20 + 37i mod 211 (all different; frames up to 5 apart differ by 26+)
        imwrite(work / f"f{i:03d}.png", np.full((240, 320, 3), 20 + (37 * i) % 211, np.uint8))
    # Timing on a 1/50 s grid: frame 2k starts at 0.08k s, frame 2k+1 at 0.08k + 0.02 s (gaps 0.02 s and 0.06 s)
    made = subprocess.run([cast(str, ffmpeg), "-hide_banner", "-nostdin", "-y", "-framerate", "50", "-i", "f%03d.png",
                           "-vf", "setpts=floor(N/2)*4+(N-2*floor(N/2))", "-fps_mode", "vfr", "-c:v", "libx264",
                           "-g", "50", "-bf", "2", "-pix_fmt", "yuv420p", "-crf", "12", "vfr.mp4"],
                          cwd=work, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")  # fmt: skip
    assert made.returncode == 0, made.stderr[-800:]
    path = work / "vfr.mp4"
    cap = open_video(path)
    count = 0
    while cap.read()[0]:
        count += 1
    cap.release()
    assert count == n, f"the test video has {count} frames, not {n}"
    s = core.Settings()
    analysis = core.analyze_video(path, s, lambda f: None, threading.Event())
    assert analysis is not None
    keep = [[0, 10], [100, 130]]  # a 90-frame removed part (longer than 30 frames: the seek path)
    full: dict = {}
    cut: dict = {}
    assert core.render_video(path, Path(tempfile.mkdtemp()), analysis, s, {}, lambda m: None, lambda f: None,
                             threading.Event(), full)  # fmt: skip
    assert core.render_video(path, Path(tempfile.mkdtemp()), analysis, s, {}, lambda m: None, lambda f: None,
                             threading.Event(), cut, ExportExtras(keep=keep))  # fmt: skip
    base, got = frames_of(full["path"]), frames_of(cut["path"])  # (the colour round trip of YUV is the same for both)
    assert len(got) == 40 == edit.length(keep), (len(got), edit.length(keep))
    for j, frame in enumerate(got):
        src = int(edit.source_of(j, keep))
        diff = abs(float(frame.mean()) - float(base[src].mean()))
        assert diff <= 2.5, (j, src, diff, float(frame.mean()), float(base[src].mean()))


# ---------- the app ----------


@test
def a_redacted_word_cut_in_half_is_still_checked_in_the_saved_video():
    """A word that starts in a removed part and ends in a kept one is heard in the saved video: the speech check and
    the silence check get it (on the edited clock, from the joint); a word wholly in a removed part does not."""
    from engine.captions import Caption, Word
    from studio.captions_export import CaptionExport

    fps = 30.0
    keep = [[0, 30], [60, 120]]  # 0-1 s kept, 1-2 s removed, 2-4 s kept
    words = [
        Word(" hello", 0.2, 0.6),
        Word(" gone", 1.2, 1.6, redacted=True),  # wholly removed
        Word(" secret", 1.8, 2.4, redacted=True),  # starts removed, ends kept
        Word(" there", 2.6, 3.0),
    ]
    snap = {"options": {}, "captions": [Caption(list(words), 0.2, 3.0)], "words": words, "language": "en"}
    job = CaptionExport(snap, MEDIA / "none.mp4", keep=keep, fps=fps)
    try:
        cut = {w.clean: w for w in job.snap["words_cut"]}
        assert set(cut) == {"hello", "secret", "there"}, sorted(cut)
        assert cut["secret"].redacted
        assert abs(cut["secret"].start - 1.0) < 1e-6 and abs(cut["secret"].end - 1.4) < 1e-6, cut["secret"]
        assert abs(cut["there"].start - 1.6) < 1e-6, cut["there"]
        assert words[2].start == 1.8, "the original words must not change"
    finally:
        job.tmp.cleanup()


def app() -> Any:
    if "app" not in APP:
        from PySide6.QtCore import QMetaObject, QObject

        from studio.app import App

        a = App(["test"])
        a.studio.setPref("tutorial_seen", True)
        a.studio.setPref("advanced", True)
        a.studio.markWhatsNewSeen()
        QMetaObject.invokeMethod(cast(QObject, a.window.findChild(QObject, "whatsNew")), "close")
        APP["app"] = a
    return APP["app"]


def wait(cond, sec=60):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + sec
    while time.time() < end and not cond():
        QCoreApplication.processEvents()
        time.sleep(0.02)
    return cond()


@test
def marks_split_and_remove_in_the_app_with_undo_and_export():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    a = app()
    w = a.workspace
    w.openFiles([str(walk())])
    assert wait(lambda: w.loaded and not w.busy, 60)
    w.analyze()
    assert wait(lambda: w.analyzed and not w.busy, 240)
    d = w.doc
    total = d.total
    # Marks I / O, then Shift Delete: that part goes, the rest closes up
    w.seek(30, False)
    w.setMarkIn()
    w.seek(59, False)
    w.setMarkOut()
    w.deleteSection()
    assert w.keepRanges == [[0, 30], [60, total]], w.keepRanges
    assert w.editTotal == total - 30 and w.history[0]["label"] == "Removed a part of the video"
    # The playhead steps over the removed part, and a seek into it lands after it
    w.seek(29, False)
    w.step(1)
    assert wait(lambda: d.index == 60, 10), d.index
    w.seek(45, False)
    assert d.index == 60
    # Undo brings the whole video back; redo removes the part again
    w.undo()
    assert w.keepRanges == [] and w.editTotal == total
    w.redo()
    assert w.keepRanges == [[0, 30], [60, total]]
    # S splits at the playhead; the selected part goes with Shift Delete
    w.seek(120, False)
    w.splitVideo()
    assert w.keepRanges == [[0, 30], [60, 120], [120, total]], w.keepRanges
    w.selectSegment(2)
    w.deleteSection()
    assert w.keepRanges == [[0, 30], [60, 120]], w.keepRanges
    # The timeline shows the edited video: a Video lane with two parts
    from PySide6.QtCore import QObject

    lane = a.window.findChild(QObject, "videoLane")
    assert (
        lane is not None
        and len(
            lane.property("parts").toVariant()
            if hasattr(lane.property("parts"), "toVariant")
            else lane.property("parts")
        )
        == 2
    )
    # The export has the kept frames only and passes the leak check
    w.exportCurrent()
    assert wait(lambda: a.queue._model.rows and a.queue._model.rows[-1]["status"] in ("done", "failed"), 300)
    row = a.queue._model.rows[-1]
    assert row["status"] == "done" and row["receipt"]["checkPassed"], row["receipt"]
    assert len(frames_of(row["receipt"]["outPath"])) == 90


# ---------- guards: an empty segment list, a caption dragged past its neighbour ----------
@test
def a_frame_snaps_without_an_error_when_nothing_is_kept():
    assert edit.snap(5, []) == 5
    assert edit.snap(5, [[0, 10]]) == 5
    assert edit.snap(12, [[0, 10]], -1) == 9


def _block(a: float, b: float) -> Any:
    from engine.captions import Caption, Word

    return Caption([Word(" hi", a, b)], a, b)


@test
def a_caption_dragged_past_its_next_neighbour_stays_before_it():
    from engine.captions import retime

    caps = [_block(0.0, 1.0), _block(1.0, 2.0), _block(2.1, 3.0)]
    out = retime(caps, 1, 2.3, 2.5)
    assert abs(out[1].start - 1.9) < 1e-9 and abs(out[1].end - 2.1) < 1e-9, (out[1].start, out[1].end)
    assert out[0] is caps[0] and out[2] is caps[2]


@test
def a_caption_retimed_between_close_neighbours_stays_between_them():
    from engine.captions import retime

    caps = [_block(0.0, 1.0), _block(1.0, 1.5), _block(1.1, 2.0)]
    out = retime(caps, 1, 1.05, 1.5)
    assert 1.0 <= out[1].start <= out[1].end <= 1.1, (out[1].start, out[1].end)


@test
def a_caption_retimed_inside_its_gap_keeps_the_same_times():
    from engine.captions import retime

    caps = [_block(0.0, 1.0), _block(1.0, 2.0), _block(2.1, 3.0)]
    out = retime(caps, 1, 1.2, 1.8)
    assert abs(out[1].start - 1.2) < 1e-9 and abs(out[1].end - 1.8) < 1e-9, (out[1].start, out[1].end)


def _late_sound_video() -> Path:
    """3 s of picture; its sound starts 0.5 s after the first frame and beeps from picture time 1.5 s to 2.0 s."""
    path = MEDIA / "late_sound.mp4"
    if not path.exists():
        ffmpeg = cast(str, find_ffmpeg())
        beep = "aevalsrc='between(t,1,1.5)*0.5*sin(2*PI*1000*t)':s=48000:d=2.5"
        subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x240:r=30:d=3",
                        "-itsoffset", "0.5", "-f", "lavfi", "-i", beep, "-map", "0:v", "-map", "1:a",
                        "-c:v", "libx264", "-c:a", "aac", str(path)], check=True)  # fmt: skip
    return path


def _beep_starts(samples: np.ndarray, rate: int) -> float:
    loud = np.nonzero(np.abs(samples.reshape(-1)) > 0.2)[0]
    assert len(loud), "no beep"
    return float(loud[0]) / rate


@test
def sound_that_starts_after_the_picture_stays_with_the_picture_when_read_and_when_trimmed():
    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from engine import speech

    path = _late_sound_video()
    read = speech.read_audio(path, rate=16000, channels=1)
    assert read is not None
    assert abs(_beep_starts(read, 16000) - 1.5) < 0.03, _beep_starts(read, 16000)  # (the old reading: 1.0, early)
    # Kept: 0-1 s and 1.5-3 s of picture. The beep (picture 1.5 s) comes right after the joint, at 1.0 s
    ffmpeg = cast(str, find_ffmpeg())
    graph = edit.audio_filter([[0, 30], [45, 90]], 30.0)
    out = subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-i", str(path), "-vn", "-af", graph, "-ac", "1",
                          "-ar", "16000", "-f", "f32le", "-"], capture_output=True, check=True).stdout  # fmt: skip
    cut = np.frombuffer(out, np.float32)
    assert abs(_beep_starts(cut, 16000) - 1.0) < 0.03, _beep_starts(cut, 16000)  # (the old cut: 0.5)
    assert abs(len(cut) / 16000 - 2.5) < 0.05, len(cut) / 16000  # 1 s + 1.5 s, the picture's length


if __name__ == "__main__":
    failed = 0
    only = sys.argv[1:]
    chosen = [fn for fn in tests if not only or any(o in fn.__name__ for o in only)]
    for fn in chosen:
        try:
            fn()
            print("PASS", fn.__name__, flush=True)
        except Exception:
            failed += 1
            print("FAIL", fn.__name__, flush=True)
            traceback.print_exc()
    print()
    print(f"{len(chosen) - failed} of {len(chosen)} passed")
    hard_exit(1 if failed else 0)
