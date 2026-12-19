"""The leak check: is any face still visible in a SAVED file?"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np

from engine.common import VIDEO_EXTENSIONS, PathLike, imread
from engine.detection import iou
from engine.redaction import radii
from engine.tracking import Detectors, _resize_to, find_in

# ---------- leak check: is any face still visible in a SAVED file? ----------
#
# After saving, the saved file itself is searched for faces, every frame of a video. A face found inside an area
# that was hidden is fine (a blurred head can still look a little like a face); a face the user chose to show is
# listed apart; anything else is a possible leak and is reported with its frame, time and position.

LEAK_SCORE = 0.3  # a face at least this sure is listed...
LEAK_WARN = 0.5  # ...and from this score on it is a WARNING (below: "worth a look", e.g. a blurred chin)
LEAK_SIDE = 1280  # frames are searched at most this many pixels on the long side
LEAK_SCALES = (1.0, 0.5)
TILE_OVERLAP = 256  # pixels shared by neighbouring full-resolution tiles (a face on a seam is whole in one of them)
TILE_EVERY = 0.5  # seconds: a video bigger than LEAK_SIDE is also searched at full resolution this often
COVERED_SHARE = 0.75  # a found face counts as covered only if at least this share of its MIDDLE is inside the covers
COVERED_MIDDLE = 0.6  # its middle: this share of its width and height (eyes, nose, mouth; a detector's box is wider)
COVER_GRID = 32  # ...measured on COVER_GRID x COVER_GRID points over the face


def _in_shape(px, py, c, coverage, room=1.0):
    """Are the points (px, py) (numbers or NumPy arrays) inside cover c's shape, as drawn: turned by its angle, an
    oval or a rectangle? room > 1 gives a little extra room (on the squared distance, as before)."""
    ax, ay = radii(c, coverage)
    dx, dy = px - (c.x + c.w / 2), py - (c.y + c.h / 2)
    if c.angle:  # the drawing turns the shape by +angle (rect_outline, cv2.ellipse): turn the points back
        r = math.radians(c.angle)
        cos, sin = math.cos(r), math.sin(r)
        dx, dy = dx * cos + dy * sin, -dx * sin + dy * cos
    if c.shape == "rect":
        # The box with its corners rounded as drawn (redaction.hide_one: radius corner x the shorter side), all of it
        # grown by sqrt(room): a point in a cut-off corner is NOT covered
        k = math.sqrt(room)
        bx, by = max(ax, 1) * k, max(ay, 1) * k
        r = max(0.0, min(float(getattr(c, "corner", 0.0) or 0.0) * 2 * min(ax, ay) * k, bx, by))
        ux, uy = abs(dx), abs(dy)
        qx, qy = np.maximum(ux - (bx - r), 0.0), np.maximum(uy - (by - r), 0.0)
        return (ux <= bx) & (uy <= by) & (qx * qx + qy * qy <= r * r + 1e-9)
    u, v = dx / max(ax, 1), dy / max(ay, 1)
    return u * u + v * v <= room


def _inside_cover(cx, cy, c, coverage):
    """Is the point (cx, cy) inside cover c's shape (a little extra room)?"""
    return bool(_in_shape(cx, cy, c, coverage, 1.2))


def _covered(x, y, w, h, hidden, coverage):
    """Is a found face (x, y, w, h) covered? Its middle must be inside a cover, and almost all of its middle part
    (COVERED_SHARE of the inner COVERED_MIDDLE of the box, measured on a grid of points) must be inside the covers
    TOGETHER: two overlapping faces blur into one face-sized blob that fits neither cover alone (measured 0.87 and
    up), but a big face whose middle happens to be over a small cover (0.16), also in a crowd of small covers (0.65),
    is NOT covered."""
    cx, cy = x + w / 2, y + h / 2
    if not any(_inside_cover(cx, cy, c, coverage) for c in hidden):
        return False
    m = COVERED_MIDDLE
    steps = (np.arange(COVER_GRID) + 0.5) / COVER_GRID
    px, py = np.meshgrid(x + w * (1 - m) / 2 + steps * w * m, y + h * (1 - m) / 2 + steps * h * m)
    inside = np.zeros(px.shape, bool)
    for c in hidden:
        inside |= _in_shape(px, py, c, coverage)
    return float(inside.mean()) >= COVERED_SHARE


def _sort_faces(faces, hidden, shown, coverage):
    """Split found faces (x, y, w, h, score) into (leaks, shown on purpose); faces inside hidden areas are dropped."""
    leaks, chosen = [], []
    for f in faces:
        x, y, w, h, score = [float(v) for v in f[:5]]
        cx, cy = x + w / 2, y + h / 2
        if _covered(x, y, w, h, hidden, coverage):
            continue
        if any(_inside_cover(cx, cy, c, 1.0) or iou((x, y, w, h), (c.x, c.y, c.w, c.h)) > 0.3 for c in shown):
            chosen.append((x, y, w, h, score))
        else:
            leaks.append((x, y, w, h, score))
    return leaks, chosen


def _find_for_leaks(img, detectors, tiles=True):
    """Faces (x, y, w, h, score) in full-size pixels: the picture at most LEAK_SIDE wide, and (tiles) a picture
    bigger than that also at full resolution, in overlapping LEAK_SIDE tiles (small faces far away)."""
    h, w = img.shape[:2]
    small = _resize_to(img, LEAK_SIDE)
    k = w / small.shape[1]
    found = [(f.x * k, f.y * k, f.w * k, f.h * k, f.score) for f in find_in(small, detectors, LEAK_SCALES, LEAK_SCORE)]
    if tiles and max(w, h) > LEAK_SIDE:
        found += _find_in_tiles(img, detectors)
    kept = []  # the surest of boxes that are one face
    for f in sorted(found, key=lambda f: -f[4]):
        if all(iou(f[:4], g[:4]) <= 0.3 for g in kept):
            kept.append(f)
    return kept


def _tile_starts(size):
    """Where the tiles along one side start: LEAK_SIDE apart minus the overlap, the last one flush with the edge."""
    if size <= LEAK_SIDE:
        return [0]
    starts = list(range(0, size - LEAK_SIDE, LEAK_SIDE - TILE_OVERLAP))
    return starts + [size - LEAK_SIDE]


def _find_in_tiles(img, detectors):
    h, w = img.shape[:2]
    out = []
    for y0 in _tile_starts(h):
        for x0 in _tile_starts(w):
            part = img[y0 : y0 + LEAK_SIDE, x0 : x0 + LEAK_SIDE]
            out += [(f.x + x0, f.y + y0, f.w, f.h, f.score) for f in find_in(part, detectors, (1.0,), LEAK_SCORE)]
    return out


def leak_check(
    path: PathLike,
    hidden=None,
    shown=None,
    coverage: float = 1.0,
    progress: Callable[[float], None] | None = None,
    stop=None,
) -> dict | None:
    """Search a SAVED photo or video for faces still visible. hidden / shown: the areas (Covers, original pixels)
    that were hidden / deliberately left visible: lists for a photo, functions frame -> list for a video (None =
    unknown, every face found counts). Returns {"frames", "leaks": [{"frame", "time", "x", "y", "w", "h",
    "score"}], "shown": number of faces found where the user chose to show one, "error"}, or None if stopped."""
    path = Path(path)
    detectors = Detectors()
    result = {"frames": 0, "leaks": [], "shown": 0, "error": None}
    if path.suffix.lower() not in VIDEO_EXTENSIONS:
        img = imread(path)
        if img is None:
            result["error"] = "could not read the saved photo"
            return result
        leaks, chosen = _sort_faces(_find_for_leaks(img, detectors), hidden or [], shown or [], coverage)
        result["frames"] = 1
        result["shown"] = len(chosen)
        result["leaks"] = [
            {"frame": 0, "time": 0.0, "x": x, "y": y, "w": w, "h": h, "score": s} for x, y, w, h, s in leaks
        ]
        return result
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        result["error"] = "could not open the saved video"
        return result
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    tile_step = max(1, round(fps * TILE_EVERY))
    index = 0
    try:
        while True:
            if stop is not None and stop.is_set():
                return None
            ok, frame = cap.read()
            if not ok:
                break
            here_hidden = hidden(index) if callable(hidden) else (hidden or [])
            here_shown = shown(index) if callable(shown) else (shown or [])
            leaks, chosen = _sort_faces(
                _find_for_leaks(frame, detectors, index % tile_step == 0), here_hidden, here_shown, coverage
            )
            result["shown"] += len(chosen)
            for x, y, w, h, s in leaks:
                result["leaks"].append(
                    {"frame": index, "time": index / fps, "x": x, "y": y, "w": w, "h": h, "score": s}
                )
            index += 1
            if progress and total > 0 and index % 5 == 0:
                progress(min(index / total, 1.0))
    finally:
        cap.release()
    result["frames"] = index
    return result


def leak_moments(leaks: list[dict], gap_seconds: float = 0.5) -> list[tuple[float, float, int]]:
    """Leaks grouped into stretches of time (a leak lasting 2 s is one moment): [(start s, end s, faces)]."""
    out = []
    for leak in sorted(leaks, key=lambda q: q["time"]):
        if out and leak["time"] - out[-1][1] <= gap_seconds:
            out[-1] = (out[-1][0], leak["time"], out[-1][2] + 1)
        else:
            out.append((leak["time"], leak["time"], 1))
    return out


def serious_leaks(result: dict | None) -> list[dict]:
    """The leaks the detector is fairly sure are faces (a failed check)."""
    return [q for q in (result or {}).get("leaks", []) if q["score"] >= LEAK_WARN]


def describe_leaks(result: dict | None) -> str:
    """The leak check in plain words, for the log and the receipt."""
    if result is None:
        return "Leak check: stopped."
    if result.get("error"):
        return "Leak check: " + result["error"] + "."
    frames = result["frames"]
    where = f"{frames} frame{'s' if frames != 1 else ''}" if frames != 1 else "the photo"
    extra = f" ({result['shown']} shown by your choice)" if result["shown"] else ""

    def times(leaks):
        return ", ".join(
            f"{int(a // 60)}:{a % 60:05.2f}" + (f"-{int(b // 60)}:{b % 60:05.2f}" if b > a else "")
            for a, b, _ in leak_moments(leaks)[:8]
        )

    serious = serious_leaks(result)
    unsure = [q for q in result["leaks"] if q["score"] < LEAK_WARN]
    if not result["leaks"]:
        return f"Leak check: 0 visible faces in {where}{extra}."
    if serious:
        text = (
            f"Leak check: WARNING, {len(serious)} face(s) still visible in the photo"
            if frames == 1
            else f"Leak check: WARNING, faces still visible in {where} at {times(serious)}"
        )
    else:
        text = f"Leak check: 0 clear faces in {where}"
    if unsure:
        text += "; something that may be a face is worth a look" + ("" if frames == 1 else f" at {times(unsure)}")
    return text + extra + "."
