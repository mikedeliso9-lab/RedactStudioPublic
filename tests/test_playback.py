"""Tests for playback while editing (studio/playback.py): no frame is ever shown before its redaction (also when the
redaction is slow), the sound is heard as it will be exported (redacted words), it stays in sync with the picture,
it stops cleanly, and the sound library is not even loaded before playback. The sound goes to a silent device that
keeps what it was given (REDACTSTUDIO_SOUND=null): nothing is heard while the tests run. Synthetic media only.

Run:  .venv\\Scripts\\python tests/test_playback.py [words in test names]
"""

import os
import random
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from hard_exit import hard_exit  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("REDACTSTUDIO_DEV", None)
os.environ["REDACTSTUDIO_ANIMATIONS"] = "0"
os.environ["REDACTSTUDIO_SOUND"] = "null"  # nothing is heard: the samples are kept for the checks
DATA = tempfile.mkdtemp(prefix="rs_test_playback_")
os.environ["REDACTSTUDIO_DATA"] = DATA  # never the user's real folders

import make_test_media  # noqa: E402
import numpy as np  # noqa: E402

from engine import speech  # noqa: E402
from engine.common import find_ffmpeg  # noqa: E402
from studio import playback  # noqa: E402

tests = []
APP = {}
MEDIA = Path(tempfile.mkdtemp(prefix="rs_playback_media_"))
CLIP = "clip.mp4"  # (the shutdown tests: never opened, the sound's FFmpeg is faked)


def test(fn):
    tests.append(fn)
    return fn


def app() -> Any:
    if "app" not in APP:
        from PySide6.QtCore import QMetaObject, QObject

        from studio.app import App

        a = App(["test"])
        a.studio.setPref("tutorial_seen", True)
        a.studio.setPref("advanced", True)
        a.studio.markWhatsNewSeen()
        QMetaObject.invokeMethod(cast(QObject, a.window.findChild(QObject, "whatsNew")), "close")
        a.window.resize(1440, 900)
        APP["app"] = a
    return APP["app"]


def pump(sec):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents()
        time.sleep(0.005)


def wait(cond, sec: float = 60):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + sec
    while time.time() < end and not cond():
        QCoreApplication.processEvents()
        time.sleep(0.005)
    return cond()


def tone_video(path: Path, seconds: int = 4, w: int = 960, h: int = 540, fps: int = 25) -> Path:
    """Drawn faces and a sound whose every sample is known: a slow sweep (so any shift in time shows)."""
    make_test_media.make_video(path.with_name("raw_" + path.name), w=w, h=h, fps=fps, seconds=seconds)
    subprocess.run([cast(str, find_ffmpeg()), "-y", "-v", "error", "-i", str(path.with_name("raw_" + path.name)), "-f", "lavfi",
                    "-i", f"aevalsrc=0.4*sin(2*PI*(200*t+60*t*t))|0.4*sin(2*PI*(300*t+40*t*t)):s=48000:d={seconds}",
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "pcm_s16le", str(path)], check=True)  # fmt: skip
    return path


def open_video(path: Path) -> Any:
    a = app()
    w = a.workspace
    w.openFiles([str(path)])
    assert wait(lambda: w.loaded and Path(str(w.doc.path)).name == path.name, 30)
    if w.needsAnalysis:
        w.startAnalysis()
    assert wait(lambda: a.studio.screen == "workspace" and not w.needsAnalysis, 180)
    pump(0.3)
    return a


def clip():
    p = MEDIA / "tones.mov"
    if not p.exists():
        tone_video(p)
    return p


def play_to_end(w, start=0, sec=30):
    w.seek(start, False)
    assert wait(lambda: w.frameIndex == start, 10)
    w.togglePlay()
    assert wait(lambda: w.playing, 10)
    assert wait(lambda: not w.playing, sec)
    pump(0.2)


# ---------- the safety rule: a frame is never shown before its redaction ----------


@test
def no_frame_is_shown_before_its_redaction_even_when_redacting_is_slow():
    """Every picture that reaches the screen while playing, seeking, scrubbing and stepping went through the render
    path: the render is slowed down at random (to 90 ms) and marks what it makes; the main view checks each picture."""

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return
    from engine import render

    a = open_video(clip())
    w = a.workspace
    original = render.render
    random.seed(7)

    def slow_marked(*args, **kw):
        time.sleep(random.random() * 0.09)
        done = original(*args, **kw)
        done.picture = done.picture.copy()
        done.picture[0:2, 0:2] = (1, 2, 3)  # BGR: only the render path makes this mark
        return done

    shown, unmarked = [], []
    view_show = w.view.show

    def checked_show(picture: Any):
        from PySide6.QtGui import QImage

        img = picture if isinstance(picture, QImage) else None
        if img is None:  # a numpy picture
            ok = tuple(int(v) for v in cast(Any, picture)[0, 0]) == (1, 2, 3)
        else:
            c = img.pixelColor(0, 0)
            ok = (c.red(), c.green(), c.blue()) == (3, 2, 1)
        shown.append(ok)
        if not ok:
            unmarked.append(w.frameIndex)
        view_show(picture)

    render.render = slow_marked
    w.cache.clear() if hasattr(w.cache, "clear") else None
    w.view.show = checked_show
    try:
        play_to_end(w, 0, 60)
        for target in random.sample(range(w.doc.total), 8):  # seeks
            w.seek(target, False)
            pump(0.15)
        for target in range(10, 70, 6):  # scrubbing (dragging the playhead)
            w.seek(target, True)
            pump(0.03)
        w.endSeek()
        pump(0.3)
        for _ in range(5):
            w.step(1)
            pump(0.05)
        w.shuttle(1)
        w.shuttle(1)  # 2x
        pump(1.0)
        w.shuttle(0)
        pump(0.5)
    finally:
        render.render = original
        w.view.show = view_show
    assert len(shown) > 40, len(shown)
    assert not unmarked, f"{len(unmarked)} pictures on screen did not come from the redaction: frames {unmarked[:10]}"


@test
def a_slow_machine_drops_frames_and_keeps_the_last_redacted_one():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from engine import render

    a = open_video(clip())
    w = a.workspace
    original = render.render

    def slow(*args, **kw):
        time.sleep(0.4)  # slower than the frame rate even with every worker (5 here: about 12 frames a second)
        return original(*args, **kw)

    render.render = slow
    try:
        w.seek(0, False)
        wait(lambda: w.frameIndex == 0, 5)
        w.togglePlay()
        assert wait(lambda: w.playing, 5)
        player = w.player
        assert wait(lambda: not w.playing, 40)
    finally:
        render.render = original
    assert player.dropped > 0  # it kept to the clock instead of slowing down
    assert player.scale < 1.0  # Automatic quality went down while it could not keep up
    assert w.playQuality == 1.0  # paused: full quality again


# ---------- the sound ----------


@test
def the_sound_library_is_loaded_only_when_playback_starts():
    import subprocess as sp

    code = (
        "import os, sys; os.environ['QT_QPA_PLATFORM']='offscreen'; os.environ['REDACTSTUDIO_DATA']=sys.argv[1];"
        f"sys.path.insert(0, {str(ROOT)!r});"
        "from studio.app import App; a = App(['t']); print('sounddevice' in sys.modules, '_sounddevice' in sys.modules)"
    )
    r = sp.run([sys.executable, "-c", code, tempfile.mkdtemp()], capture_output=True, text=True, timeout=120)
    assert r.stdout.strip().endswith("False False"), (r.stdout, r.stderr[-500:])


@test
def the_sound_plays_in_sync_with_the_picture():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    a = open_video(clip())
    w = a.workspace
    play_to_end(w, 0, 30)
    assert w.hasSound
    assert w.avOffsetMs < 40, w.avOffsetMs  # the picture follows the sound within 40 ms


@test
def what_you_hear_is_what_is_exported_for_redacted_words():
    """Muted and bleeped words: the samples heard while playing (from the start and from the middle) are the export's
    samples, the same engine/speech.py code changing the same stretches."""

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return
    from studio.playback import RATE, Sound

    path = clip()
    ranges = [(0.62, 0.95), (1.48, 1.71), (2.9, 3.3)]
    for mode in ("mute", "bleep"):
        plan = speech.AudioPlan(redact=ranges, mode=mode)
        out_wav = MEDIA / f"export_{mode}.wav"
        assert speech.apply_plan(path, plan, out_wav)
        exported = cast(np.ndarray, speech.read_audio(out_wav))  # (16-bit WAV: as saved)
        for start in (0.0, 1.2):
            s: Any = Sound(path, start, 1.0, plan)
            assert s.has_sound
            s.tap = []
            assert s.begin()
            wait(lambda s=s: s.drained(), 15)
            s.close()
            heard = np.concatenate(s.tap)
            at = int(round(start * RATE))
            n = min(len(heard), len(exported) - at)
            assert n > RATE, n
            diff = np.abs(heard[:n] - exported[at : at + n])
            assert diff.max() < 2.5 / 32767, (mode, start, float(diff.max()))  # equal (the export is 16-bit)
            for a_, b_ in ranges:  # and the words really are gone / bleeped in what was heard
                if a_ < start + 0.2:
                    continue
                i, j = int((a_ + 0.1 - start) * RATE), int((b_ - 0.1 - start) * RATE)
                rms = float(np.sqrt(np.mean(heard[i:j] ** 2)))
                assert (rms < 1e-3) if mode == "mute" else (0.1 < rms < 0.25), (mode, a_, rms)


@test
def the_preview_uses_the_exports_speech_plan():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from engine.captions import Word
    from studio.captions_export import snapshot

    a = open_video(clip())
    w = a.workspace
    words = [Word("hello", 0.5, 0.9, redacted=True), Word("world", 1.0, 1.4)]
    snap = snapshot(words, [], cast(Any, None), {}, {"audio_mode": "bleep"}, "en")
    real = a.captions.job
    a.captions.job = lambda d: snap
    try:
        w.seek(0, False)
        wait(lambda: w.frameIndex == 0, 5)
        w.togglePlay()
        assert wait(lambda: w.player is not None and w.player.sound is not None, 10)
        plan = w.player.sound.plan
        w.togglePlay()
    finally:
        a.captions.job = real
    assert plan.redact == [(0.5, 0.9)] and plan.mode == "bleep"


@test
def volume_and_mute_change_only_what_is_heard():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from studio.playback import Sound

    path = clip()
    level = {"v": 0.5}
    s: Any = Sound(path, 0.0, 1.0, None, volume=lambda: level["v"])
    s.tap = []
    s.begin()
    time.sleep(0.6)
    level["v"] = 0.0
    time.sleep(0.6)
    s.close()
    heard = np.concatenate(s.tap)
    full = cast(np.ndarray, speech.read_audio(path))
    half = heard[: 48000 // 4]
    assert np.allclose(half, full[: len(half)] * 0.5, atol=1e-4)
    assert np.abs(heard[-48000 // 8 :]).max() == 0.0  # muted


@test
def a_video_without_sound_plays_on_the_system_clock():
    a = app()
    p = MEDIA / "silent.avi"
    if not p.exists():
        import cv2

        writer = cv2.VideoWriter(str(p), cv2.VideoWriter.fourcc(*"MJPG"), 25, (640, 360))
        for i in range(75):
            frame = make_test_media.background(640, 360, 1).copy()
            make_test_media.draw_face(frame, 200 + 3 * i, 180, 120, 0, 0)
            writer.write(frame)
        writer.release()
    open_video(p)
    w = a.workspace
    started = time.perf_counter()
    play_to_end(w, 0, 20)
    took = time.perf_counter() - started
    assert not w.hasSound
    assert 2.5 < took < 6.0, took  # 3 s of video at real speed


@test
def stopping_and_closing_leave_no_sound_playing():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    a = open_video(clip())
    w = a.workspace
    w.seek(0, False)
    wait(lambda: w.frameIndex == 0, 5)
    w.togglePlay()
    assert wait(lambda: w.player is not None and w.player.sound is not None, 10)
    sound = w.player.sound
    pump(0.5)
    w.togglePlay()  # pause
    assert wait(lambda: not sound.alive and sound.out is not None and not sound.out.alive, 5)
    assert all(p.poll() is not None for p in sound.procs) or not sound.procs
    w.togglePlay()
    assert wait(lambda: w.player is not None and w.player.sound is not None, 10)
    sound = w.player.sound
    while w.docs_list:
        w.closeCurrent()  # closing the video while it plays
    assert wait(lambda: not sound.alive and not sound.out.alive, 5)


@test
def speed_changes_keep_the_pitch():
    """Played at 2x, the sound is twice as fast but not higher: the strongest frequency stays where it was."""

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return
    from studio.playback import RATE, Sound

    p = MEDIA / "steady.wav"
    subprocess.run([cast(str, find_ffmpeg()), "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                    "-ar", "48000", "-ac", "2", str(p)], check=True)  # fmt: skip
    s: Any = Sound(p, 0.0, 2.0, None)
    s.tap = []
    assert s.begin()
    wait(lambda: s.drained(), 10)
    s.close()
    heard = np.concatenate(s.tap)[:, 0]
    assert 1.2 * RATE < len(heard) < 1.8 * RATE, len(heard) / RATE  # 3 s in about 1.5 s
    part = heard[RATE // 4 : RATE // 4 + 16384]
    peak = np.argmax(np.abs(np.fft.rfft(part * np.hanning(len(part))))) * RATE / len(part)
    assert abs(peak - 440) < 10, peak


@test
def the_part_between_the_marks_loops_and_seconds_step():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    a = open_video(clip())
    w = a.workspace
    fps = round(w.doc.fps)
    w.seek(10, False)
    wait(lambda: w.frameIndex == 10, 5)
    w.stepSeconds(1)
    assert wait(lambda: w.frameIndex == 10 + fps, 5), w.frameIndex
    w.stepSeconds(-1)
    assert wait(lambda: w.frameIndex == 10, 5), w.frameIndex
    w.seek(20, False)
    wait(lambda: w.frameIndex == 20, 5)
    w.setMarkIn()
    w.seek(35, False)
    wait(lambda: w.frameIndex == 35, 5)
    w.setMarkOut()
    assert (w.markIn, w.markOut) == (20, 35)
    seen = []
    w.videoChanged.connect(lambda: seen.append(w.frameIndex))
    w.toggleLoop()
    assert w.looping
    assert wait(lambda: w.playing, 5)
    pump(3.5)  # 15 frames at 25 fps = 0.6 s, and starting the sound again each round: several rounds
    assert w.playing  # a loop does not stop by itself
    w.togglePlay()
    played = [i for i in seen if i >= 0]
    assert played and min(played) >= 20 and max(played) <= 35, (min(played), max(played))
    rounds = sum(1 for x, y in zip(played, played[1:]) if y < x - 5)
    assert rounds >= 2, rounds
    w.clearMarks()
    assert not w.looping and w.markIn == -1


@test
def the_speed_menu_plays_slower_and_faster():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    a = open_video(clip())
    w = a.workspace
    for rate, lo, hi in ((0.5, 1.6, 2.6), (2.0, 0.35, 0.95)):  # 1 s of video (+ starting the sound)
        w.setSpeed(rate)
        w.seek(0, False)
        wait(lambda: w.frameIndex == 0, 5)
        w.setMarkIn()
        w.seek(25, False)
        wait(lambda: w.frameIndex == 25, 5)
        w.setMarkOut()
        w.seek(0, False)
        wait(lambda: w.frameIndex == 0, 5)
        started = time.perf_counter()
        w.togglePlay()
        assert wait(lambda: w.playing, 5)
        assert wait(lambda: w.frameIndex >= 25 or not w.playing, 10)
        took = time.perf_counter() - started
        w.togglePlay() if w.playing else None
        assert lo < took < hi, (rate, took)
    w.setSpeed(1.0)
    w.clearMarks()


@test
def dragging_the_playhead_plays_a_short_bit_of_the_exported_sound():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from studio import playback

    a = open_video(clip())
    w = a.workspace
    made = []
    real = playback.Sound

    class Spy(real):
        def __init__(self, *args, **kw):
            super().__init__(*args, **kw)
            self.tap = []
            made.append(self)

    import studio.workspace as ws_module

    ws_module.Sound = Spy
    try:
        for i in range(10, 60, 2):
            w.seek(i, True)
            pump(0.03)
        w.endSeek()
        pump(1.5)
    finally:
        ws_module.Sound = real
    assert 3 <= len(made) <= 20, len(made)  # at most one every 90 ms
    for s in made:
        heard = sum(len(t) for t in s.tap)
        assert 0 < heard <= int(0.08 * playback.RATE) + 1, heard  # a short bit
    a.studio.setPref("scrub_sound", False)
    made.clear()
    ws_module.Sound = Spy
    try:
        w.seek(70, True)
        pump(0.3)
    finally:
        ws_module.Sound = real
        a.studio.setPref("scrub_sound", None)
    assert not made


# ---------- shutting down: nothing released or started while another thread uses it ----------
def wait_for(check: Any, seconds: float) -> bool:
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        if check():
            return True
        time.sleep(0.01)
    return bool(check())


# ---------- fakes for the sound's FFmpeg processes ----------
class FakePipe:
    def __init__(self, events: list[tuple[int, str, Any]], owner: int, name: str, data: bytes = b"") -> None:
        self.events, self.owner, self.name, self.data = events, owner, name, data

    def read(self, n: int = -1) -> bytes:
        out, self.data = self.data[:n], self.data[n:]
        return out

    def write(self, b: bytes) -> int:
        return len(b)

    def close(self) -> None:
        self.events.append((self.owner, f"close:{self.name}", None))


class FakeProc:
    def __init__(self, events: list[tuple[int, str, Any]], number: int, piped_in: bool) -> None:
        self.events, self.number = events, number
        self.stdin = FakePipe(events, number, "stdin") if piped_in else None
        self.stdout = FakePipe(events, number, "stdout", b"\0" * 4096)
        self.stderr = None

    def kill(self) -> None:
        self.events.append((self.number, "kill", None))

    def wait(self, timeout: float | None = None) -> int:
        self.events.append((self.number, "wait", timeout))
        return 0


class FakeFFmpeg:
    """Stands in for subprocess.Popen (every process the sound starts) and for find_ffmpeg."""

    def __init__(self) -> None:
        self.events: list[tuple[int, str, Any]] = []
        self.made: list[FakeProc] = []

    def popen(self, cmd: Any, **kwargs: Any) -> FakeProc:
        proc = FakeProc(self.events, len(self.made), kwargs.get("stdin") is not None)
        self.made.append(proc)
        return proc

    def __enter__(self) -> "FakeFFmpeg":
        self.patches = [
            mock.patch.object(subprocess, "Popen", side_effect=self.popen),
            mock.patch.object(playback, "find_ffmpeg", return_value="ffmpeg"),
        ]
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc: object) -> None:
        for p in self.patches:
            p.stop()


@test
def sound_starts_no_ffmpeg_after_close():
    """Old code: close() then the decoder started the tempo process anyway (a process after close: a leak)."""
    with FakeFFmpeg() as fake:
        sound = playback.Sound(CLIP, 0.0, rate=1.5)  # the probe is process 0
        assert sound.has_sound, "the fake FFmpeg should have given sound"
        sound.close()
        before = len(fake.made)
        sound._decode()  # what begin() runs on its own thread; rate 1.5 would start a tempo process
        started = len(fake.made) - before
        assert started == 0, f"FFmpeg was started {started} time(s) after close()"


@test
def sound_close_kills_closes_and_waits_for_each_process():
    """Old code: close() only killed each process: no close of its pipes, no wait (a zombie, a pipe left open)."""
    with FakeFFmpeg() as fake:
        sound = playback.Sound(CLIP, 0.0, rate=1.0)  # probe: process 0
        sound.procs.append(playback._popen(["ffmpeg", "-version"], stdin=subprocess.PIPE))  # process 1
        assert len(fake.made) == 2
        sound.close()
        for proc in fake.made:
            mine = [(action, arg) for owner, action, arg in fake.events if owner == proc.number]
            names = [action for action, _ in mine]
            assert "kill" in names, f"process {proc.number} was not killed"
            assert "wait" in names, f"process {proc.number} was never waited for"
            assert "close:stdout" in names, f"process {proc.number}: its stdout pipe was not closed"
            assert names.index("kill") < names.index("wait"), f"process {proc.number}: waited before the kill"
            waited = dict(mine)["wait"]
            assert waited is not None and waited <= 5, f"process {proc.number}: wait had no timeout of 5 s"
        assert sound.procs == [], "close() should drop the process list"


class FakeCapture:
    """A capture whose read() takes 1 s from frame 1 on, and whose release() is recorded in order."""

    calls: list[str] = []
    released = threading.Event()

    def __init__(self, path: str, start: float, fps: float) -> None:
        self.hardware = False

    def read(self, index: int) -> tuple[Any, float | None]:
        FakeCapture.calls.append(f"read-start:{index}")
        if index >= 1:
            time.sleep(1.0)
        FakeCapture.calls.append(f"read-end:{index}")
        # Frame 1 is due far in the future, so the presenter waits (and the test can stop the player meanwhile)
        t = 1000.0 if index == 1 else index / 30.0
        return np.zeros((8, 8, 3), np.uint8), t

    def release(self) -> None:
        FakeCapture.calls.append("release")
        FakeCapture.released.set()


class QuietPlayer(playback.Player):
    """The redaction is not needed here: each frame's picture is a stand-in."""

    def _work(self, index: int, frame: Any, scale: float) -> tuple[str, bool, int]:
        return ("picture", False, 0)


@test
def player_stop_never_releases_capture_during_read():
    """Old code: the presenter released the capture while the reader was still inside a 1 s read()."""
    FakeCapture.calls = []
    FakeCapture.released = threading.Event()
    ended = threading.Event()
    analysis = SimpleNamespace(fps=30.0, stop=10, size=(8, 8))
    with mock.patch.object(playback, "Capture", FakeCapture):
        player = QuietPlayer(CLIP, analysis, 0, 1.0, 8, lambda: {}, lambda *a: None, lambda *a: ended.set())
        assert wait_for(lambda: "read-start:2" in FakeCapture.calls, 10), f"no read started: {FakeCapture.calls}"
        player.stop()  # the reader is now inside read(2), which takes 1 s
        assert ended.wait(10), "the player never ended"
        assert FakeCapture.released.wait(10), "the capture was never released"
    calls = FakeCapture.calls
    assert "read-end:2" in calls, calls
    assert calls.index("release") > calls.index("read-end:2"), f"released during read(): {calls}"


if __name__ == "__main__":
    failed = 0
    only = sys.argv[1:]
    chosen = [fn for fn in tests if not only or any(o in fn.__name__ for o in only)]
    for fn in chosen:
        started = time.time()
        try:
            fn()
            print(f"PASS {fn.__name__} ({time.time() - started:.1f} s)", flush=True)
        except Exception:
            failed += 1
            print("FAIL", fn.__name__, flush=True)
            traceback.print_exc()
    print()
    print(f"{len(chosen) - failed} of {len(chosen)} passed")
    sys.stdout.flush()
    hard_exit(1 if failed else 0)
