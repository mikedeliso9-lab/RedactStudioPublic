"""HDR video (1.3 Part B, item 2): PQ and HLG videos are found and tone-mapped to standard video as they are decoded, the
same way for the preview and the export (no washed-out or clipped pictures; numbers below), and the saved video is
standard (no HDR tags). Synthetic clips made with the bundled FFmpeg (a test pattern; PQ with highlights up to 1000
nits). Skipped without FFmpeg.

Run:  .venv\\Scripts\\python tests/test_hdr.py [words in test names]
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
os.environ["REDACTSTUDIO_DATA"] = tempfile.mkdtemp(prefix="rs_test_hdr_")  # never the user's real folders

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import core  # noqa: E402
from engine import hdr  # noqa: E402
from engine.common import find_ffmpeg  # noqa: E402

tests = []
FFMPEG = cast(str, find_ffmpeg())
MEDIA = Path(tempfile.mkdtemp(prefix="rs_hdr_media_"))
PATTERN = "testsrc2=size=1280x720:rate=30:duration=2"
# x 1 at the left edge to x 4.9 (about 1000 nits) at x = 320: highlights above standard white
BOOST = "if(lt(X\\,320)\\,{c}(X\\,Y)*(1+3.9*X/320)\\,{c}(X\\,Y))"


def test(fn):
    tests.append(fn)
    return fn


def make(name, transfer):
    path = MEDIA / f"{name}.mp4"
    if path.exists():
        return path
    if transfer == "smpte2084_plain":  # (the same, without highlights)
        transfer = "smpte2084"
        vf = ("format=gbrpf32le,zscale=tin=bt709:t=linear:pin=bt709:p=bt2020:npl=203,"
              "zscale=tin=linear:t=smpte2084:m=bt2020nc:npl=203,format=yuv420p10le")  # fmt: skip
    elif transfer == "smpte2084":
        boost = ",geq=r='{}':g='{}':b='{}'".format(*(BOOST.format(c=c) for c in "rgb"))
        vf = (f"format=gbrpf32le,zscale=tin=bt709:t=linear:pin=bt709:p=bt2020:npl=203{boost},"
              "zscale=tin=linear:t=smpte2084:m=bt2020nc:npl=203,format=yuv420p10le")  # fmt: skip
    elif transfer == "arib-std-b67":
        vf = "format=gbrpf32le,zscale=tin=bt709:t=arib-std-b67:pin=bt709:p=bt2020:m=bt2020nc:npl=203,format=yuv420p10le"
    else:
        vf = "format=yuv420p"
    tags = []
    if transfer != "bt709":
        tags = ["-x265-params", f"log-level=error:colorprim=bt2020:transfer={transfer}:colormatrix=bt2020nc",
                "-color_primaries", "bt2020", "-color_trc", transfer, "-colorspace", "bt2020nc"]  # fmt: skip
    codec = ["-c:v", "libx265"] if transfer != "bt709" else ["-c:v", "libx264"]
    subprocess.run([FFMPEG, "-hide_banner", "-v", "error", "-y", "-f", "lavfi", "-i", PATTERN, "-vf", vf, *codec, *tags,
                    str(path)], check=True)  # fmt: skip
    return path


def pattern_frame():
    raw = subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", PATTERN, "-frames:v", "1", "-f", "rawvideo",
                          "-pix_fmt", "bgr24", "-"], capture_output=True, check=True).stdout  # fmt: skip
    return np.frombuffer(raw, np.uint8).reshape(720, 1280, 3)


def first_frame(reader) -> np.ndarray:
    ok, frame = reader.read()
    reader.release()
    assert ok
    assert frame is not None
    return frame


@test
def pq_and_hlg_are_found_and_standard_video_is_not():
    assert hdr.is_hdr(make("pq", "smpte2084")) == "PQ"
    assert hdr.is_hdr(make("hlg", "arib-std-b67")) == "HLG"
    assert hdr.is_hdr(make("sdr", "bt709")) == ""
    assert isinstance(hdr.open_video(make("sdr", "bt709")), cv2.VideoCapture)


@test
def a_cover_picture_before_the_video_does_not_hide_that_it_is_hdr():
    # (FFmpeg's MP4 writer puts a cover last, but other files can list it first: FFmpeg's own words, cover first)
    said = (
        "  Stream #0:0[0x0]: Video: png, rgb24(pc, gbr/unknown/unknown), 64x64, 90k tbn (attached pic)\n"
        "  Stream #0:1[0x2](und): Video: hevc (Main 10) (hev1 / 0x31766568), "
        "yuv420p10le(tv, bt2020nc/bt2020/smpte2084, progressive), 1280x720, 30 fps (default)\n"
    )
    # ... and only that first real stream counts: an untagged standard stream first is standard (0:V:0 decodes it)
    untagged_first = (
        "  Metadata:\n    title           : Stream #0:0: Video: x, yuv420p10le(tv, bt2020nc/bt2020/smpte2084)\n"
        "  Stream #0:0: Video: h264 (High), yuv420p, 1920x1080, 30 fps (default)\n"
        "  Stream #0:1: Video: hevc (Main 10), yuv420p10le(tv, bt2020nc/bt2020/smpte2084, progressive), 1280x720\n"
    )
    real_run, real_find = hdr.subprocess.run, hdr.find_ffmpeg
    hdr.find_ffmpeg = lambda: "ffmpeg"  # (the words are given: no FFmpeg needed)
    try:
        for text, expected in ((said, "PQ"), (untagged_first, "")):
            hdr.subprocess.run = lambda *a, t=text, **k: subprocess.CompletedProcess([], 1, "", t)  # type: ignore[assignment]
            colour = hdr._probe.__wrapped__("probe.mp4", 1, 1.0)
            assert colour.hdr == expected, (expected, colour)
    finally:
        hdr.subprocess.run, hdr.find_ffmpeg = real_run, real_find


@test
def a_variable_frame_rate_hdr_video_gives_each_frame_once():
    """Numbered as OpenCV numbers them (the analysis and the export agree): no frame added for a slow stretch."""
    path = MEDIA / "vfr_pq.mp4"
    steps = "if(lt(N,30),N/30,if(lt(N,60),1+(N-30)/10,4+(N-60)/30))/TB"  # 30 fps, then 10 fps, then 30 fps
    subprocess.run([FFMPEG, "-hide_banner", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc2=size=320x240:rate=30:duration=3", "-vf", f"setpts='{steps}',format=yuv420p10le",
                    "-fps_mode", "vfr", "-c:v", "libx265", "-x265-params",
                    "log-level=error:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc",
                    "-color_primaries", "bt2020", "-color_trc", "smpte2084", "-colorspace", "bt2020nc", str(path)],
                   check=True)  # fmt: skip
    plain = cv2.VideoCapture(str(path))
    expected = 0
    while plain.read()[0]:
        expected += 1
    plain.release()
    reader = hdr.open_video(path)
    assert isinstance(reader, hdr.ToneMapped)
    got = 0
    while reader.read()[0]:
        got += 1
    assert got == expected == 90, (got, expected)


@test
def a_tone_mapped_reader_refuses_a_size_or_frame_rate_that_makes_no_sense():
    class Odd:
        def __init__(self, fps, w, h):
            self.values = {cv2.CAP_PROP_FPS: fps, cv2.CAP_PROP_FRAME_COUNT: float("nan"),
                           cv2.CAP_PROP_FRAME_WIDTH: w, cv2.CAP_PROP_FRAME_HEIGHT: h}  # fmt: skip

        def isOpened(self):  # noqa: N802 (OpenCV's name)
            return True

        def get(self, prop):
            return self.values.get(prop, 0.0)

        def release(self):
            pass

    colour = hdr.VideoColour("yuv420p10le", "bt2020nc", "bt2020", "smpte2084")
    real = hdr.cv2.VideoCapture
    try:
        for fps, w, h, ok in ((float("nan"), 640, 360, True), (0.0, 0, 360, False), (30.0, 640, 99999, False)):
            odd = Odd(fps, w, h)
            hdr.cv2.VideoCapture = lambda *a, o=odd: o  # type: ignore[assignment]
            reader = hdr.ToneMapped("odd.mp4", colour)
            assert reader.fps == 30.0 or fps == 30.0, reader.fps
            assert reader.total == 0 and (reader.isOpened() == ok or reader.ffmpeg is None), (fps, w, h)
    finally:
        hdr.cv2.VideoCapture = real


@test
def colour_names_from_a_file_never_add_filters():
    plain = hdr.tonemap_filter(hdr.VideoColour("yuv420p10le", "bt2020nc", "bt2020", "arib-std-b67"))
    assert "tin=arib-std-b67:" in plain and "pin=bt2020:" in plain and "min=bt2020nc:" in plain, plain
    crafted = hdr.VideoColour("x", "bt2020nc,drawtext=text=x", "bt2020:p=bt601", "smpte2084;[a]null")
    chain = hdr.tonemap_filter(crafted)
    assert chain == hdr.tonemap_filter(hdr.VideoColour()), chain  # every odd name falls back to the HDR defaults


@test
def hdr_is_tone_mapped_not_washed_out_or_clipped():
    """On the standard part of the picture (x >= 400): contrast near the original's, close to it; nothing clipped. As
    OpenCV decoded it before: grey (a third of the contrast)."""
    src = pattern_frame()[:, 400:]
    for name, transfer in (("pq", "smpte2084"), ("hlg", "arib-std-b67")):
        path = make(name, transfer)
        before = first_frame(cv2.VideoCapture(str(path)))
        after = first_frame(hdr.open_video(path))
        b, a = before[:, 400:], after[:, 400:]
        diff_b = np.abs(b.astype(int) - src).mean()
        diff_a = np.abs(a.astype(int) - src).mean()
        print(f"   {name}: contrast {b.std():.0f} -> {a.std():.0f} (original {src.std():.0f}); difference from the "
              f"original {diff_b:.0f} -> {diff_a:.0f}; clipped {(after >= 254).mean() * 100:.1f} %")  # fmt: skip
        assert a.std() > 0.8 * src.std() and diff_a < 30 and diff_a < diff_b / 3, name
        assert (after >= 254).mean() < 0.01, name
    # The highlights (x 1 at the left edge .. x 4.9 standard white at x = 320) keep getting brighter than the same
    # picture without them, from left to right: compressed, not cut off
    lit = first_frame(hdr.open_video(make("pq", "smpte2084")))[:, :320].astype(float).mean(axis=(0, 2))
    plain = first_frame(hdr.open_video(make("pq_plain", "smpte2084_plain")))[:, :320].astype(float).mean(axis=(0, 2))
    gain = np.convolve(lit - plain, np.ones(32) / 32, mode="valid")[::32]
    print(f"   highlights brighter than without them, left to right: {np.round(gain).astype(int).tolist()}")
    assert gain[0] < 3 and gain[-3:].mean() > gain[:3].mean() + 5 and (gain > -1).all(), gain


@test
def frames_always_come_at_the_size_the_reader_expects():
    """The frames are cut from FFmpeg's pipe at the reader's width x height. A file with several video streams can give
    OpenCV's size from another stream than the one decoded (0:V:0): FFmpeg is made to send exactly that size, so every
    frame is whole (never a frame cut across two, shifted or garbled); at the right size nothing changes."""
    path = make("pq", "smpte2084")
    plain = first_frame(hdr.open_video(path))
    reader = hdr.open_video(path)
    assert isinstance(reader, hdr.ToneMapped)
    reader.width, reader.height = 640, 360  # (as if OpenCV had read a smaller second stream)
    frames = []
    for _ in range(3):
        f = reader.read()[1]
        assert f is not None and f.shape == (360, 640, 3)
        frames.append(f)
    reader.release()
    small = cv2.resize(plain, (640, 360), interpolation=cv2.INTER_AREA)
    assert np.abs(frames[0].astype(int) - small).mean() < 4.0, "the frame is garbled"
    assert np.abs(frames[2].astype(int) - small).mean() < 8.0, "a later frame is shifted"


@test
def a_jump_gives_the_same_frame_as_reading_to_it():
    path = make("pq", "smpte2084")
    r = hdr.open_video(path)
    frames = [r.read()[1] for _ in range(40)]
    r.set(cv2.CAP_PROP_POS_FRAMES, 30)
    ok, jumped = r.read()
    assert jumped is not None
    r.set(cv2.CAP_PROP_POS_FRAMES, 5)
    ok2, back = r.read()
    assert back is not None
    r.release()
    assert ok and ok2
    assert np.abs(jumped.astype(int) - frames[30]).mean() < 1.0
    assert np.abs(back.astype(int) - frames[5]).mean() < 1.0
    assert r.get(cv2.CAP_PROP_FRAME_COUNT) == 60


@test
def the_export_is_standard_video_and_matches_the_preview():
    path = make("pq", "smpte2084")
    out = Path(tempfile.mkdtemp(prefix="rs_hdr_out_"))
    report = {}
    s = core.Settings()
    assert core.process_video(path, out, s, lambda m: None, lambda f: None, threading.Event(), report=report)
    saved = Path(report["path"])
    assert hdr.is_hdr(saved) == "" and hdr.colour_of(saved).transfer in ("", "bt709", "unknown"), hdr.colour_of(saved)
    exported = first_frame(cv2.VideoCapture(str(saved)))
    preview = first_frame(hdr.open_video(path))  # what the workspace shows (the same reader)
    diff = np.abs(exported.astype(int) - preview.astype(int)).mean()
    print(f"   export vs preview: mean difference {diff:.2f} (video compression only)")
    assert diff < 3.0


@test
def a_trimmed_hdr_export_has_each_kept_frame_once_and_the_right_one():
    """A trim steps over the removed frames of a tone-mapped video (ToneMapped.grab for a short gap, a jump for a long
    one): each kept frame must be the source frame it stands for, as in the untrimmed export."""
    from engine import edit
    from engine.video_io import ExportExtras

    path = make("pq", "smpte2084")
    s = core.Settings()
    analysis = core.analyze_video(path, s, lambda f: None, threading.Event())
    assert analysis is not None
    keep = [[2, 10], [14, 20], [52, 60]]  # a 4-frame gap (stepped over) and a 32-frame gap (jumped)
    full: dict = {}
    cut: dict = {}
    assert core.render_video(path, Path(tempfile.mkdtemp(prefix="rs_hdr_full_")), analysis, s, {}, lambda m: None,
                             lambda f: None, threading.Event(), full)  # fmt: skip
    assert core.render_video(path, Path(tempfile.mkdtemp(prefix="rs_hdr_cut_")), analysis, s, {}, lambda m: None,
                             lambda f: None, threading.Event(), cut, ExportExtras(keep=keep))  # fmt: skip

    def frames(p):
        cap, out = cv2.VideoCapture(str(p)), []
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            out.append(frame.astype(np.int16))
        cap.release()
        return out

    base, got = frames(full["path"]), frames(cut["path"])
    assert len(got) == edit.length(keep), (len(got), edit.length(keep))
    for j, frame in enumerate(got):
        src = int(edit.source_of(j, keep))
        diff = float(np.abs(frame - base[src]).mean())
        near = min(float(np.abs(frame - base[k]).mean()) for k in (src - 1, src + 1) if 0 <= k < len(base))
        assert diff < 3.0 and diff < near, (j, src, diff, near)  # that frame, not its neighbour


@test
def the_app_says_when_a_video_is_hdr():
    from PySide6.QtCore import QCoreApplication

    from studio.app import App

    a: Any = App(["test"])
    a.studio.setPref("tutorial_seen", True)
    a.studio.setPref("advanced", True)
    said = []
    real = a.studio.say
    a.studio.say = lambda text: said.append(text) or real(text)
    a.workspace.openFiles([str(make("hlg", "arib-std-b67"))])
    end = time.time() + 30
    while time.time() < end and not (a.workspace.loaded and any("HDR" in t for t in said)):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    assert a.workspace.doc.hdr == "HLG"
    assert any("HDR video" in t for t in said), said


@test
def stopping_a_reader_ends_ffmpeg_even_when_kill_is_refused():
    """Each step of the stop has its own try: a kill that raises still falls back to terminate, closes the pipe and
    waits for the process (no zombie, no open pipe). Stand-in process: no FFmpeg needed."""

    class Pipe:
        closed = False

        def close(self) -> None:
            self.closed = True

    class Proc:
        def __init__(self) -> None:
            self.stdout = Pipe()
            self.calls: list[str] = []

        def kill(self) -> None:
            self.calls.append("kill")
            raise PermissionError("refused")

        def terminate(self) -> None:
            self.calls.append("terminate")
            raise OSError("refused too")

        def wait(self, timeout: float | None = None) -> int:
            self.calls.append("wait")
            return 0

    reader: Any = hdr.ToneMapped.__new__(hdr.ToneMapped)  # (no FFmpeg started: only the stop is under test)
    proc = Proc()
    reader.proc = proc
    reader._stop()
    assert reader.proc is None
    assert proc.stdout.closed and proc.calls == ["kill", "terminate", "wait"], proc.calls


@test
def a_reader_dropped_without_release_ends_its_ffmpeg():
    import gc

    reader: Any = hdr.open_video(make("pq", "smpte2084"))
    assert reader.read()[0]
    proc = reader.proc
    assert proc is not None and proc.poll() is None
    del reader
    gc.collect()
    assert proc.poll() is not None


@test
def the_pipe_reads_ahead_at_most_one_frame():
    """The pipe's read-ahead buffer is one frame (memory stays bounded whatever the video's length)."""
    real = hdr.subprocess.Popen
    sizes: list[object] = []

    def popen(*a: Any, **k: Any) -> Any:
        if a and "rawvideo" in a[0]:  # (only the picture pipe: the probe runs its own FFmpeg)
            sizes.append(k.get("bufsize"))
        return real(*a, **k)

    hdr.subprocess.Popen = popen  # type: ignore[assignment]
    try:
        reader = hdr.open_video(make("pq", "smpte2084"))
        assert reader.read()[0]
        reader.release()
    finally:
        hdr.subprocess.Popen = real
    assert sizes == [1280 * 720 * 3], sizes


if __name__ == "__main__":
    if FFMPEG is None:
        print("SKIP: no FFmpeg")
        hard_exit(0)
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
