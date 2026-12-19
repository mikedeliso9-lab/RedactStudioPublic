"""Shared by the whole engine: where the app and its files are, the settings, the file types it opens, FFmpeg."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)
# Folder the app lives in (next to RedactStudio.exe once packaged)
APP_DIR = Path(sys.executable).parent if FROZEN else Path(__file__).parent.parent
# Where bundled files, like the model, are stored
RESOURCE_DIR = (
    Path(getattr(sys, "_MEIPASS", APP_DIR)) if FROZEN else Path(__file__).parent.parent
)  # (PyInstaller sets _MEIPASS)
MODEL = str(RESOURCE_DIR / "face_detection_yunet_2023mar.onnx")
HEIF_EXTENSIONS = {".heic", ".heif", ".hif"}  # read with pi-heif (libheif + libde265, decode only); saved as JPG
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"} | HEIF_EXTENSIONS
VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".m4v"}

PathLike = str | os.PathLike  # a file or folder: a string or a Path

START_MIN_SCORE = 0.25  # weakest detection that can start following a face (so weak ones can be switched on by hand)
FOREVER = 10**9  # "to the end of the video" in a face edit


@dataclass
class Settings:
    score: float = 0.6  # photos: cutoff for every face. videos: a face is blurred if its best detection reaches this
    follow_score: float = 0.4  # videos: lowest score that can keep a face being followed
    coverage: float = 1.0  # size of the hidden oval (0.65 x 0.75 of the face box at 1.0)
    feather: float = 0.15  # edge softness
    blur: float = 0.3  # blur strength, or block size when pixelating (strength_range)
    video_step: int = 1  # video: search faces on every frame (1), every 2nd or every 3rd
    scales: tuple = (1.0, 0.5)  # image sizes to search at (1.0 = original size)
    style: str = "blur"  # how faces are hidden: "blur", "pixelate", "solid" or "sticker"
    name_style: str = "phone"  # saved file names: "phone", "random" or "custom" (see new_file_name)
    custom_start: str = ""  # the start of each name for "custom"
    hardened: bool = True  # Blur and Pixelate: noise and heavy shrinking first, so detail can't be recovered
    sticker: str = "smile"  # Sticker: which picture (engine/stickers.py STICKERS), on an opaque disc


STYLES = ("blur", "pixelate", "solid", "sticker")
OPAQUE_STYLES = ("solid", "sticker")  # covers nothing shows through (Hardened has nothing to add to them)
SOLID_COLOR = (17, 17, 17)  # BGR color used by the "solid" style (near black)


# ---------- videos: writing the result ----------


def no_socket_probe() -> None:
    """Import urllib3 without its IPv6 test. spaCy and faster-whisper bring it in (through requests and
    huggingface_hub); on its first import it opens a socket and binds it to ::1 to test for IPv6. RedactStudio
    never uses it, so it is imported once here with that test switched off: no socket is opened at all.
    Call before importing spaCy or faster-whisper."""
    import socket

    if "urllib3" in sys.modules:
        return
    was = socket.has_ipv6
    socket.has_ipv6 = False
    try:
        import urllib3.util.connection  # noqa: F401
    except ImportError:  # not installed (a build without the captions pack)
        pass
    finally:
        socket.has_ipv6 = was


FFMPEG_NAME = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"  # macOS: static arm64 (docs/BUILDING-MAC.md)


def find_ffmpeg() -> str | None:
    """ffmpeg.exe (macOS: ffmpeg) next to the app (or bundled with it), else one on the PATH.
    A packaged app never looks on the PATH. In a developer run the PATH is searched by hand: only absolute entries
    count (an empty or relative entry means the current folder, where a planted ffmpeg.exe could sit), and the
    result is an absolute path to a file."""
    for folder in (APP_DIR, RESOURCE_DIR):
        if (folder / FFMPEG_NAME).is_file():
            return str(folder / FFMPEG_NAME)
    if FROZEN:
        return None
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if not entry or not os.path.isabs(entry):
            continue
        candidate = os.path.join(entry, FFMPEG_NAME)
        if os.path.isfile(candidate):
            return os.path.abspath(candidate)
    return None


def ffmpeg_input(path: PathLike) -> list[str]:
    """FFmpeg's arguments to read ONE local file: only the file protocol is allowed for it, and the path is given as
    file:<absolute path>, so a name that starts with "-" or looks like an address ("http:", "concat:", "data:") is
    never read as an option or a network source. (A network share the user picked stays readable: that is the
    system's own file access, not the app connecting anywhere.)"""
    return ["-protocol_whitelist", "file", "-i", "file:" + os.path.abspath(os.fspath(path))]


# FFmpeg's arguments to read what the app itself pipes in (stdin): only the pipe protocol. ("pipe:0", not "-": FFmpeg
# reads "-" through its "fd" protocol, which this list would refuse.)
FFMPEG_PIPE_INPUT = ["-protocol_whitelist", "pipe", "-i", "pipe:0"]

# The first audio filter wherever a video's sound is read: sound that starts after the picture (its first sample is
# stamped later than the first frame) gets silence in front, so sample 0 is the first frame's moment. Without it the
# decoded sound, the transcript times and every cut by time would be early by that gap. (Gaps of 10 ms and more;
# smaller ones are below what anyone can hear. Sound that starts first is left as it is. The clock starts at the file's
# earliest stream: a data or timecode stream starting before the picture leaves the sound late by that much; the
# mutes stay right, as every path reads the same samples.)
SOUND_ON_PICTURE_CLOCK = "aresample=async=1:min_hard_comp=0.01:first_pts=0"


def os_path(path: PathLike) -> str:
    """The path as Windows can always open it: very long paths (260 characters and more) get the \\\\?\\ prefix."""
    p = os.path.abspath(str(path))
    if len(p) >= 248 and not p.startswith("\\\\?\\") and os.name == "nt":
        return ("\\\\?\\UNC\\" + p[2:]) if p.startswith("\\\\") else "\\\\?\\" + p
    return p


def imread(path: PathLike, flags: int | None = None):
    """cv2.imread that works with any file name: OpenCV's own can't open names with letters outside the system code
    page (é, 東京, emoji...) or very long paths on Windows. The bytes are read here and decoded in memory (photos
    stored sideways are still turned upright, as imread does). None if it can't be read."""
    import cv2
    import numpy as np

    flags = cv2.IMREAD_COLOR if flags is None else flags
    plain = str(path)
    try:
        if plain.isascii() and len(os.path.abspath(plain)) < 248:
            return cv2.imread(plain, flags)  # OpenCV's own reader: also shows what is there of a cut-off JPEG
        try:
            data = np.fromfile(os_path(path), dtype=np.uint8)
        except (OSError, ValueError):
            return None
        if data.size == 0:
            return None
        return cv2.imdecode(data, flags)
    except (cv2.error, MemoryError):  # a broken or huge picture: None, so one file can't stop a batch
        return None


def imwrite(path: PathLike, img, params=()) -> bool:
    """cv2.imwrite that works with any file name (see imread). The format comes from the name's ending."""
    import cv2

    try:
        ok, buf = cv2.imencode(Path(path).suffix, img, list(params))
    except (cv2.error, MemoryError):  # a picture OpenCV can't encode (too big, broken): saved as failed
        return False
    if not ok:
        return False
    buf.tofile(os_path(path))
    return True
