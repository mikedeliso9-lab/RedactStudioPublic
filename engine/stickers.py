"""Sticker covers: a friendly picture (an emoji from the Noto Emoji project, Apache License 2.0, bundled in
assets/stickers/; THIRD-PARTY-NOTICES.txt) on an OPAQUE disc in the face's oval.

What is covered never depends on the sticker: the oval is exactly the oval Solid covers (engine/redaction.py
hide_one blends this picture into the same soft-edged mask), and the disc under the emoji is one solid colour,
so no pixel of the face shows through the emoji's transparent parts. The emoji is turned with the face (the
oval's tilt) and, in videos, moves with it like every cover.
"""

from __future__ import annotations

import threading
from pathlib import Path

import cv2
import numpy as np

from engine.common import RESOURCE_DIR, imread

FOLDER = "stickers"
# id -> (file, the name people see, the disc's colour BGR). The order is the order in the app.
STICKERS = {
    "smile": ("emoji_u1f60a.png", "Smiling face", (150, 222, 255)),
    "grin": ("emoji_u1f600.png", "Grinning face", (150, 222, 255)),
    "cool": ("emoji_u1f60e.png", "Face with sunglasses", (150, 222, 255)),
    "sun": ("emoji_u1f31e.png", "Sun", (170, 232, 255)),
    "flower": ("emoji_u1f33c.png", "Flower", (196, 236, 214)),
    "cat": ("emoji_u1f431.png", "Cat", (214, 232, 246)),
    "bear": ("emoji_u1f43b.png", "Bear", (196, 218, 236)),
    "heart": ("emoji_u2764.png", "Heart", (222, 214, 255)),
    "star": ("emoji_u2b50.png", "Star", (236, 214, 196)),
}
DEFAULT = "smile"
EMOJI_SIZE = 0.96  # the emoji's side, as a part of the oval's smaller diameter (it stays inside the oval)

_LOCK = threading.Lock()
_ORIGINALS: dict[str, np.ndarray | None] = {}  # id -> the sticker's picture, BGRA, or None: missing (read once)


def folders() -> list[Path]:
    """Where the pictures are: the bundled app's resources, then the source checkout."""
    return [RESOURCE_DIR / "assets" / FOLDER, Path(__file__).resolve().parent.parent / "assets" / FOLDER]


def known(sticker_id: object) -> str:
    """The sticker's id, or the default for an unknown one (an older or newer project, a typo, not even text)."""
    return sticker_id if isinstance(sticker_id, str) and sticker_id in STICKERS else DEFAULT


def path_of(sticker_id: str) -> Path | None:
    name = STICKERS[known(sticker_id)][0]
    for folder in folders():
        if (folder / name).exists():
            return folder / name
    return None


def original(sticker_id: str) -> np.ndarray | None:
    """The sticker's picture (BGRA, 512 px), or None if its file is missing (the disc alone covers the face then)."""
    sid = known(sticker_id)
    with _LOCK:
        if sid in _ORIGINALS:
            return _ORIGINALS[sid]
    path = path_of(sid)
    img = imread(path, cv2.IMREAD_UNCHANGED) if path is not None else None
    if img is not None and (img.ndim != 3 or img.shape[2] != 4):
        img = None
    if img is not None:
        img = np.ascontiguousarray(img)
        img.setflags(write=False)  # (shared by every thread that draws it: never changed)
    with _LOCK:
        _ORIGINALS[sid] = img  # (a missing file too: not looked for again for every face of every frame)
    return img


def patch(
    shape: tuple[int, ...], cx: float, cy: float, ax: float, ay: float, angle: float, sticker_id: str
) -> np.ndarray:
    """A BGR picture of this shape (h, w, ...): the sticker's disc colour everywhere, and the emoji drawn on it centred
    at (cx, cy), as wide as the oval's smaller diameter (ax, ay: its half sizes before turning), turned by `angle`
    degrees like the oval (OpenCV's ellipse angle). Fully opaque: hide_one cuts it to the oval."""
    h, w = shape[:2]
    sid = known(sticker_id)
    out = np.empty((h, w, 3), np.uint8)
    out[:] = STICKERS[sid][2]
    emoji = original(sid)
    side = int(round(2 * min(ax, ay) * EMOJI_SIZE))
    if emoji is None or side < 2:
        return out
    # Smaller than the picture: shrunk first (INTER_AREA, sharp and smooth). Bigger: enlarged by the warp itself, so a
    # huge face (or an area larger than the frame) never makes a huge copy: the memory is the patch's own size.
    small = emoji
    if side < emoji.shape[0]:
        small = cv2.resize(emoji, (side, side), interpolation=cv2.INTER_AREA)
    n = small.shape[0]
    # Place it: centre (cx, cy), turned like the oval. warpAffine puts it straight into the patch's size.
    m = cv2.getRotationMatrix2D((n / 2, n / 2), -float(angle), side / n)
    m[0, 2] += cx - n / 2
    m[1, 2] += cy - n / 2
    placed = cv2.warpAffine(
        small, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0)
    )
    alpha = placed[..., 3:4].astype(np.float32) / 255.0
    blended = placed[..., :3].astype(np.float32) * alpha + out.astype(np.float32) * (1.0 - alpha)
    return np.clip(blended + 0.5, 0, 255).astype(np.uint8)


def listing() -> list[dict]:
    """The stickers for the app: id, the name people see, and the file (for the picker)."""
    out = []
    for sid, (_, name, _) in STICKERS.items():
        p = path_of(sid)
        out.append({"id": sid, "name": name, "path": str(p) if p else ""})
    return out
