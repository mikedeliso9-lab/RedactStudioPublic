"""Calm, specific messages for files RedactStudio can't open: what happened, and what to do. Plain words only."""

from pathlib import Path

import cv2

import core
from engine.common import HEIF_EXTENSIONS
from engine.photo_io import heif_ready

from .i18n import tr

PHOTO_TYPES = "JPG, PNG, HEIC, WEBP or BMP"
VIDEO_TYPES = "MP4, MOV, MKV, AVI or M4V"
NO_HEIF = (
    "is an iPhone photo (HEIC), which this copy of RedactStudio can't open. On the iPhone choose "
    "Settings > Camera > Formats > Most Compatible, or save the photo as a JPG first, then open that."
)
OTHER = {
    (".gif",): "is a GIF picture, which RedactStudio can't open. Save it as a PNG or JPG first, then open that.",
    (
        ".tif",
        ".tiff",
    ): "is a TIFF picture, which RedactStudio can't open. Save it as a JPG or PNG first, then open that.",
    (
        ".cr2",
        ".cr3",
        ".nef",
        ".arw",
        ".dng",
        ".raf",
        ".orf",
        ".rw2",
    ): "is a camera RAW photo, which RedactStudio can't open. Export it as a JPG first (from your photo app), then "
    "open that.",
    (
        ".wmv",
        ".webm",
        ".3gp",
        ".mpg",
        ".mpeg",
        ".flv",
        ".mts",
        ".m2ts",
        ".vob",
        ".ts",
    ): "is a kind of video RedactStudio can't open. Convert it to MP4 first, then open that.",
    (".pdf", ".doc", ".docx", ".txt", ".zip"): "is not a photo or a video.",
}


def why_not(path):
    """Why this file can't be opened, as a calm sentence, or None if it looks fine."""
    path = Path(path)
    name = path.name
    if not path.exists():
        return tr("{name} isn't there any more. It may have been moved or deleted.", name=name)
    if path.is_dir():
        return None
    suffix = path.suffix.lower()
    if suffix in HEIF_EXTENSIONS and not heif_ready():  # (only when the HEIC reader is missing)
        return tr("{name} " + NO_HEIF, name=name)
    for kinds, text in OTHER.items():
        if suffix in kinds:
            return tr("{name} " + text, name=name)
    if suffix not in core.IMAGE_EXTENSIONS and suffix not in core.VIDEO_EXTENSIONS:
        return tr(
            "{name} can't be opened: RedactStudio opens photos ({photos}) and videos ({videos}).",
            name=name,
            photos=PHOTO_TYPES,
            videos=VIDEO_TYPES,
        )
    try:
        if path.stat().st_size == 0:
            return tr("{name} is empty (0 bytes), so there is nothing to open.", name=name)
    except OSError:
        return tr("{name} can't be read. Check that it isn't open in another app, then try again.", name=name)
    return None


def damaged(path):
    """The message for a file of the right type that still can't be read."""
    name = Path(path).name
    if Path(path).suffix.lower() in core.VIDEO_EXTENSIONS:
        return tr(
            "{name} can't be played: it may be damaged, or use a kind of video RedactStudio can't read. "
            "Try converting it to MP4, then open that.",
            name=name,
        )
    return tr(
        "{name} can't be read: it may be damaged. Try opening it in another app and saving a new copy, then open that.",
        name=name,
    )


def video_readable(path):
    """True if a video opens and gives at least one frame."""
    cap = cv2.VideoCapture(str(path))
    try:
        return cap.isOpened() and cap.read()[0]
    finally:
        cap.release()
