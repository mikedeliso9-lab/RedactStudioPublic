"""HDR video (1.3 Part B, item 2): found, and tone-mapped to standard video (BT.709) as it is decoded, so every picture
the app makes from it (preview, scrubbing, playback, analysis, proxies, thumbnails, export) is the same standard
picture: the preview equals the export.

HDR = the PQ (SMPTE ST 2084) or HLG (ARIB STD-B67) transfer, usually with BT.2020 colours. OpenCV decodes such a video
without converting it: the picture looks grey and washed out. open_video() gives, for an HDR file, a reader with
OpenCV's VideoCapture interface (read, set / get of the frame position, release) that pipes the bundled FFmpeg:
zscale to linear light, BT.2020 -> BT.709 primaries, the tonemap filter (Hable, no desaturation) and back to BT.709;
for a standard video, OpenCV's own VideoCapture as before.

Tone-mapping operator: Hable ("filmic") by default (TONEMAP). Measured on synthetic clips (tests/test_hdr.py): no clipped highlights, contrast close to the standard original."""

from __future__ import annotations

import math
import re
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from engine.common import PathLike, ffmpeg_input, find_ffmpeg

TONEMAP = "mobius:param=0.5"  # FFmpeg tonemap filter operator (and its transition point)
HDR_TRANSFERS = {"smpte2084": "PQ", "arib-std-b67": "HLG"}
NPL = 203  # nits of standard ("diffuse") white: the BT.2408 reference white of PQ and HLG


@dataclass(frozen=True)
class VideoColour:
    pix_fmt: str = ""
    matrix: str = ""
    primaries: str = ""
    transfer: str = ""

    @property
    def hdr(self) -> str:
        """ "PQ", "HLG" or "" (a standard video)."""
        return HDR_TRANSFERS.get(self.transfer, "")


_STREAM = re.compile(r"Stream #\S+.*?Video: .*?, (\w+)\(([^)]*)\)")
_VIDEO_LINE = re.compile(r"^\s*Stream #\S+.*?Video: ")  # (at a line's start: a title or comment can't pass as one)


@lru_cache(maxsize=64)
def _probe(path: str, size: int, mtime: float) -> VideoColour:
    ffmpeg = find_ffmpeg()
    if ffmpeg is None:
        return VideoColour()
    try:
        r = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", *ffmpeg_input(path)], capture_output=True, text=True,
                           errors="replace", timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return VideoColour()
    # THE stream the tone-mapping decodes (0:V:0): the first video stream that is not a cover picture. Its colours
    # only: one without colour words is standard video, whatever streams come after it
    line = next((x for x in r.stderr.splitlines() if _VIDEO_LINE.match(x) and "(attached pic)" not in x), "")
    m = _STREAM.search(line)
    if m is None:
        return VideoColour()
    fmt, inner = m.group(1), m.group(2)
    # "tv, bt2020nc/bt2020/smpte2084, progressive" or "tv, bt709" or "tv, progressive"
    parts = [p.strip() for p in inner.split(",")]
    colours = next((p for p in parts if "/" in p), "")
    if colours:
        matrix, primaries, transfer = (colours.split("/") + ["", "", ""])[:3]
    else:
        one = next((p for p in parts[1:] if p not in ("progressive", "tt", "bb", "tb", "bt")), "")
        matrix = primaries = transfer = one
    return VideoColour(fmt, matrix, primaries, transfer)


def colour_of(path: PathLike) -> VideoColour:
    """The video's colour description (read once per file version)."""
    p = Path(path)
    try:
        st = p.stat()
    except OSError:
        return VideoColour()
    return _probe(str(p), st.st_size, st.st_mtime)


def is_hdr(path: PathLike) -> str:
    """ "PQ", "HLG" or "" for a standard video (or one that can't be read)."""
    return colour_of(path).hdr


_WORD = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")


def _word(value: str, default: str) -> str:
    """A colour name from the file goes into the filter text only if it is a plain name: a crafted file could otherwise
    add its own filters (":", ",", "=", ";", "[" ...)."""
    return value if value and _WORD.fullmatch(value) else default


def tonemap_filter(colour: VideoColour) -> str:
    """The FFmpeg filter chain: HDR -> linear light -> BT.709 primaries -> tone-mapped -> BT.709, 8-bit BGR."""
    tin = _word(colour.transfer, "smpte2084")
    pin = _word(colour.primaries, "bt2020")
    min_ = _word(colour.matrix, "bt2020nc")
    return (f"zscale=tin={tin}:t=linear:pin={pin}:p=bt709:min={min_}:npl={NPL},format=gbrpf32le,"
            f"tonemap=tonemap={TONEMAP}:desat=0,zscale=t=bt709:m=bt709:r=tv,format=bgr24")  # fmt: skip


MAX_SIDE = 16384  # (a larger frame is a damaged or hostile file: one frame would be gigabytes)


class ToneMapped:
    """OpenCV VideoCapture's interface for an HDR video, through FFmpeg with tone mapping. Frames are numbered as
    OpenCV numbers them (counted from the start); set(CAP_PROP_POS_FRAMES, n) starts FFmpeg again at frame n."""

    def __init__(self, path: PathLike, colour: VideoColour):
        self.path = str(path)
        self.colour = colour
        info = cv2.VideoCapture(self.path)
        self.ok = info.isOpened()
        fps = info.get(cv2.CAP_PROP_FPS)
        self.fps = fps if math.isfinite(fps) and 0 < fps < 1000 else 30.0
        count = info.get(cv2.CAP_PROP_FRAME_COUNT)
        self.total = int(count) if math.isfinite(count) and count > 0 else 0
        # The size as OpenCV gives it: upright, as FFmpeg sends the frames (both apply a phone's rotation tag; the
        # stream's own size would be the unturned one). A size that makes no sense: the video is not opened
        self.width = int(info.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.height = int(info.get(cv2.CAP_PROP_FRAME_HEIGHT))
        info.release()
        if not (0 < self.width <= MAX_SIDE and 0 < self.height <= MAX_SIDE):
            self.ok = False
        self.ffmpeg = find_ffmpeg()
        self.proc = None
        self.pos = 0
        if self.ffmpeg is None:
            self.ok = False

    def _start(self, index: int) -> None:
        self._stop()
        cmd = [self.ffmpeg, "-hide_banner", "-v", "error", "-nostdin"]
        if index > 0:  # (a quarter frame early: the first frame out is frame `index`)
            cmd += ["-ss", f"{max(0.0, (index - 0.25) / self.fps):.6f}"]
        # (passthrough: every decoded frame once, never one added or dropped for a frame rate: a variable frame
        # rate video keeps OpenCV's numbering)
        # (the frames are cut from the pipe at width x height: FFmpeg sends exactly that size, even when OpenCV's size
        # came from another video stream than 0:V:0; at the same size the scale step passes frames through unchanged)
        vf = f"{tonemap_filter(self.colour)},scale={self.width}:{self.height}"
        cmd += [*ffmpeg_input(self.path), "-map", "0:V:0", "-an", "-sn", "-vf", vf,
                "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]  # fmt: skip
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                     bufsize=self.width * self.height * 3,  # (one frame: the most read ahead here)
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # fmt: skip
        self.pos = index

    def _stop(self) -> None:
        """Ends FFmpeg and closes its pipe. Each step has its own try: one that fails (a kill that is refused) never
        leaves the others undone (a running FFmpeg, an open pipe, a zombie)."""
        proc = getattr(self, "proc", None)
        self.proc = None
        if proc is None:
            return
        try:
            proc.kill()
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass
        if proc.stdout is not None:  # (opened with a PIPE)
            try:
                proc.stdout.close()
            except Exception:
                pass
        try:
            proc.wait(timeout=5)
        except Exception:
            pass

    def __del__(self) -> None:
        """A reader that is dropped without release() still ends its FFmpeg."""
        try:
            self._stop()
        except Exception:
            pass

    # --- VideoCapture's interface ---
    def isOpened(self) -> bool:  # noqa: N802 (OpenCV's name)
        return self.ok

    def _next(self) -> bytes | None:
        """The next frame's bytes, or None at the end (or on an error)."""
        if not self.ok:
            return None
        if self.proc is None:
            self._start(self.pos)
        n = self.width * self.height * 3
        assert self.proc is not None and self.proc.stdout is not None  # (started above, with a PIPE)
        buf = self.proc.stdout.read(n)
        if buf is None or len(buf) < n:
            self._stop()
            return None
        self.pos += 1
        return buf

    def read(self):
        """The next frame. Memory held here is bounded: the pipe's read-ahead buffer is one frame (see _start), so a
        read holds at most about three frames at once (buffer, the bytes, the copy handed out), whatever the length."""
        buf = self._next()
        if buf is None:
            return False, None
        return True, np.frombuffer(buf, np.uint8).reshape(self.height, self.width, 3).copy()

    def grab(self) -> bool:
        """Step over exactly one frame (read and dropped): as cv2.VideoCapture.grab, for frame-exact skipping."""
        return self._next() is not None

    def set(self, prop, value) -> bool:
        if prop == cv2.CAP_PROP_POS_FRAMES:
            index = max(0, int(value))
            if index != self.pos or self.proc is None:
                self._stop()
                self.pos = index  # (started at the next read)
            return True
        return False

    def get(self, prop) -> float:
        return {
            cv2.CAP_PROP_FPS: self.fps,
            cv2.CAP_PROP_FRAME_COUNT: float(self.total),
            cv2.CAP_PROP_FRAME_WIDTH: float(self.width),
            cv2.CAP_PROP_FRAME_HEIGHT: float(self.height),
            cv2.CAP_PROP_POS_FRAMES: float(self.pos),
            cv2.CAP_PROP_POS_MSEC: self.pos * 1000.0 / self.fps,
        }.get(prop, 0.0)

    def release(self) -> None:
        self._stop()
        self.ok = False


def open_video(path: PathLike, *args):
    """A reader for any video: OpenCV's own for a standard one, ToneMapped for HDR (args go to OpenCV only)."""
    colour = colour_of(path)
    if colour.hdr:
        return ToneMapped(path, colour)
    return cv2.VideoCapture(str(path), *args)
