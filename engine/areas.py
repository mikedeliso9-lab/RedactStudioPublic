"""Redaction areas: shapes the user draws and changes by hand (Add area), on photos and videos. No UI here.

An area is a plain dict, so it copies into History and travels with the face choices:
  id                 a number, unique in its file ("Area 1" is id 1)
  x, y, w, h         its box: centre and size, as parts of the picture (0..1), so it is right at any resolution
  rotation           degrees, clockwise
  shape              "oval" (fills its box) or "rect" (the box; `corner` rounds it: a part of the shorter side, 0-0.5)
  own                None (the shared style) or {"style", "hardened", "blur", "feather"}: its own style
Videos also:
  start, end         the frames it is active (end included)
  follow             True: it follows what is under it ("Follow this area", follow_area below)
  keys               {frame: [x, y, w, h, rotation]}: corrections made by hand at a frame, used from that frame on;
                     an engine/keys track, so a correction may be {"v": [...], "ease": ...} and ease to the next one
                     (a plain list holds until the next correction)
  track              {frame: [x, y, w, h]}: where following found it (parts of the picture); made from the latest
                     correction (or the start) on
  unsure             [frames] where following was unsure (shown as moments to check)
The covered region is exactly the drawn shape; past the picture's edge it is cut off.
"""

from __future__ import annotations

import bisect
import math
from typing import cast

import numpy as np

from engine import keys
from engine.common import FOREVER
from engine.hdr import open_video
from engine.redaction import Cover

SHAPES = ("oval", "rect")
MIN_PX = 8  # an area is never smaller than this on screen (the UI keeps it there)
SNAP_PX = 6  # closer than this (screen pixels) to a guide snaps to it
ROTATION_STEP = 15


def new_area(area_id, x, y, w, h, shape="oval", rotation=0.0, start=0, end=FOREVER):
    return {
        "id": int(area_id),
        "x": float(x),
        "y": float(y),
        "w": float(w),
        "h": float(h),
        "rotation": float(rotation),
        "shape": shape if shape in SHAPES else "oval",
        "corner": 0.0,
        "own": None,
        "start": int(start),
        "end": int(end),
        "follow": False,
        "keys": {},
        "track": {},
        "unsure": [],
    }


def active(area, frame):
    return frame is None or area.get("start", 0) <= frame <= area.get("end", FOREVER)


_SORTED: dict[int, tuple[dict, int, list[int]]] = {}  # id(d) -> (d, its size, its frames sorted)


def _frames_sorted(d) -> list[int]:
    """The frames of a {frame: value} dict, sorted, kept while the dict lives and keeps its size (the dict itself is
    held, so its id is never another dict's). A track is never changed in place: it is only replaced or grown
    (a change that kept its size would read stale frames here)."""
    hit = _SORTED.get(id(d))
    if hit is not None and hit[0] is d and hit[1] == len(d):
        return hit[2]
    frames = sorted(int(k) for k in d)
    if len(_SORTED) >= 32:
        _SORTED.clear()
    _SORTED[id(d)] = (d, len(d), frames)
    return frames


def _latest(d, frame):
    """The value of a {frame: value} dict at its latest frame not after `frame` (None if there is none)."""
    if frame in d or str(frame) in d:  # (a followed area has every frame: no search through all of them per frame)
        frame = int(frame)
        return frame, d.get(frame, d.get(str(frame)))
    frames = _frames_sorted(d)  # (after a track's end: a binary search, never a pass over every frame per frame)
    i = bisect.bisect_right(frames, frame) - 1
    if i < 0:
        return None, None
    best = frames[i]
    return best, d.get(best, d.get(str(best)))


def geometry(area, frame=None):
    """(x, y, w, h, rotation) of the area at this frame (None: its own values). Followed: where following found it,
    unless a correction made later than that is newer; fixed: its values, or the latest correction."""
    x, y, w, h, r = area["x"], area["y"], area["w"], area["h"], area["rotation"]
    if frame is None:
        return x, y, w, h, r
    corrections = area.get("keys") or {}
    kf = max((f for f in keys.frames(corrections) if f <= frame), default=None)
    if kf is not None:  # from the first correction on: the corrections, eased between keys (plain lists hold)
        x, y, w, h, r = cast(list, keys.value_at(corrections, frame, angles=(4,)))
    if area.get("follow"):
        tf, t = _latest(area.get("track", {}), frame)
        if t is not None and (kf is None or cast(int, tf) >= kf):  # (a value is never found without its frame)
            x, y, w, h = t
    return float(x), float(y), float(w), float(h), float(r)


def cover(area, width, height, frame=None, scale=1.0):
    """The area as a Cover in picture pixels (times scale), or None if it is not active at this frame."""
    if not active(area, frame):
        return None
    x, y, w, h, r = geometry(area, frame)
    pw, ph = w * width, h * height
    return Cover(
        (x * width - pw / 2) * scale,
        (y * height - ph / 2) * scale,
        pw * scale,
        ph * scale,
        r,
        0.0,
        True,
        ("area", area["id"]),
        area.get("shape", "oval"),
        float(area.get("corner", 0.0)),
        area.get("own") or None,
    )


def covers(areas, width, height, frame=None, scale=1.0):
    """Every active area as Covers, in their order (later ones on top)."""
    out = []
    for a in areas or []:
        c = cover(a, width, height, frame, scale)
        if c is not None:
            out.append(c)
    return out


# ---------- editing helpers (the UI calls these; values are parts of the picture) ----------


def clamp(area):
    """Sizes and rotation within their limits. An area may reach past the picture's edge (it is cut off there)."""
    area["w"] = min(4.0, max(1e-4, area["w"]))
    area["h"] = min(4.0, max(1e-4, area["h"]))
    area["rotation"] = ((area["rotation"] + 180.0) % 360.0) - 180.0
    area["corner"] = min(0.5, max(0.0, float(area.get("corner", 0.0))))
    return area


def guides(areas, skip_id=None):
    """Lines an area snaps to: the picture's centre and edges, and the other areas' edges and centres."""
    out = [("x", 0.5, "centre"), ("y", 0.5, "centre"), ("x", 0.0, "edge"), ("x", 1.0, "edge"), ("y", 0.0, "edge"),
           ("y", 1.0, "edge")]  # fmt: skip
    for a in areas or []:
        if a["id"] == skip_id:
            continue
        out += [("x", a["x"], "area"), ("x", a["x"] - a["w"] / 2, "area"), ("x", a["x"] + a["w"] / 2, "area"),
                ("y", a["y"], "area"), ("y", a["y"] - a["h"] / 2, "area"), ("y", a["y"] + a["h"] / 2, "area")]  # fmt: skip
    return out


def snap(x, y, w, h, areas, skip_id, width, height, zoom, free=False):
    """Snap a moving area (its centre or an edge) to the guides. zoom: screen pixels per picture pixel. Returns
    (x, y, [guides touched as (axis, at)])."""
    if free:
        return x, y, []
    touched = []
    out = {"x": x, "y": y}
    for axis, size, frame in (("x", w, width), ("y", h, height)):
        near = SNAP_PX / max(1e-6, zoom * frame)
        best = None
        for g_axis, at, _kind in guides(areas, skip_id):
            if g_axis != axis:
                continue
            centre = out[axis]
            for value, shift in ((centre, 0.0), (centre - size / 2, size / 2), (centre + size / 2, -size / 2)):
                d = abs(value - at)
                if d <= near and (best is None or d < best[0]):
                    best = (d, at + shift, at)
        if best is not None:
            out[axis] = best[1]
            touched.append((axis, best[2]))
    return out["x"], out["y"], touched


def turn(rotation, snap_steps):
    r = ((rotation + 180.0) % 360.0) - 180.0
    return round(r / ROTATION_STEP) * ROTATION_STEP if snap_steps else r


def describe(area, frame=None, hidden=True):
    """What a screen reader says: "Area 2, rectangle, 18% by 12%, rotated 15 degrees, redacted"."""
    x, y, w, h, r = geometry(area, frame)
    parts = [f"Area {area['id']}", "rectangle" if area.get("shape") == "rect" else "oval",
             f"{round(w * 100)}% by {round(h * 100)}%"]  # fmt: skip
    if abs(r) >= 0.5:
        parts.append(f"rotated {round(r)} degrees")
    parts.append("redacted" if hidden else "shown")
    return ", ".join(parts)


def nudge(area, dx_px, dy_px, width, height):
    area["x"] += dx_px / max(1, width)
    area["y"] += dy_px / max(1, height)
    return area


def mask_of(area, width, height, frame=None):
    """(Tests) a boolean picture of where the area's shape is, cut off at the picture's edge."""

    from engine.redaction import draw_oval

    c = cover(area, width, height, frame)
    m = np.zeros((height, width), np.float32)
    if c is not None:
        draw_oval(m, c, 1.0, 0, 0)
    return m > 0.5


def unit_rect(area, frame=None):
    """(Tests) the turned box's four corners, in parts of the picture."""
    x, y, w, h, r = geometry(area, frame)
    a = math.radians(r)
    c, s = math.cos(a), math.sin(a)
    return [(x + dx * c - dy * s, y + dx * s + dy * c) for dx, dy in ((-w / 2, -h / 2), (w / 2, -h / 2),
                                                                      (w / 2, h / 2), (-w / 2, h / 2))]  # fmt: skip


# ---------- "Follow this area" ----------
FOLLOW_POINTS = 80  # feature points looked for inside the area
FOLLOW_MIN_POINTS = 6  # fewer followed than this: unsure at this frame (the area stays where it was)
FOLLOW_GIVE_UP = 15  # this many unsure frames in a row: following stops (the area stays where it was last sure)
FOLLOW_SIDE = 640  # frames are followed at this width (fast; the result is in parts of the picture)
FB_ERROR = 1.5  # forward-backward check: a point that does not come back within this many pixels is dropped


def follow_area(path, area, start, end, progress=None, stop=None):
    """Follow what is under the area from frame `start` (its place there: a correction, or its own values) to `end`.
    Returns (track {frame: [x, y, w, h]} in parts of the picture, unsure frames). Rules, as for faces: the area
    never shrinks (it may grow with what it follows); it never jumps (a frame that can't be followed keeps the last
    place, and is reported); following stops at a scene cut and after FOLLOW_GIVE_UP unsure frames in a row. The
    rotation stays as it is. None if stopped or the video can't be read."""
    import cv2

    from engine.tracking import is_scene_cut, tiny_copy

    cap = open_video(path)  # (HDR: tone-mapped: engine/hdr.py)
    if not cap.isOpened():
        return None
    # Stepped to `start` frame by frame, never a seek: in a variable frame rate video a seek can land on another
    # frame than the one the export (which reads in order) calls `start`, and the track would cover the wrong frames
    skip = int(start)
    share = skip / (skip + max(1, int(end) - skip + 1))  # (the bar moves while stepping to `start` too)
    for i in range(skip):
        if progress is not None and i % 30 == 0:
            progress(share * i / max(1, skip))
        if stop is not None and stop.is_set():
            cap.release()
            return None
        if not cap.grab():
            cap.release()
            return None
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 1
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 1
    k = min(1.0, FOLLOW_SIDE / width)
    x, y, w, h, rotation = geometry(area, start)
    cx, cy, bw, bh = x * width * k, y * height * k, w * width * k, h * height * k
    track, unsure = {}, []
    prev, tiny_prev, lost, following = None, None, 0, True
    total = max(1, int(end) - int(start) + 1)
    try:
        for n in range(total):
            if stop is not None and stop.is_set():
                return None
            ok, frame = cap.read()
            if not ok:
                break
            assert frame is not None  # (read() gives a picture when ok)
            f = int(start) + n
            grey = cv2.cvtColor(cv2.resize(frame, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
            tiny = tiny_copy(grey)
            if prev is not None and following:
                if tiny_prev is not None and is_scene_cut(tiny_prev, tiny):
                    following = False  # a new shot: what was under the area is gone
                    unsure.append(f)
                else:
                    moved = _follow_step(prev, grey, cx, cy, bw, bh, rotation)
                    if moved is None:
                        lost += 1
                        unsure.append(f)
                        if lost >= FOLLOW_GIVE_UP:
                            following = False
                    else:
                        lost = 0
                        dx, dy, scale = moved
                        cx, cy = cx + dx, cy + dy
                        grow = max(1.0, scale)  # never smaller: it may only grow with what it follows
                        # ... and never past an area's largest size (clamp: 4 x the picture)
                        bw, bh = min(bw * grow, 4.0 * width * k), min(bh * grow, 4.0 * height * k)
            prev, tiny_prev = grey, tiny
            track[f] = [cx / (width * k), cy / (height * k), bw / (width * k), bh / (height * k)]
            if not following:
                break  # it keeps this place from here on (geometry: the latest frame followed); nothing more to read
            if progress is not None and n % 5 == 0:
                progress(share + (1 - share) * min(1.0, (n + 1) / total))
    finally:
        cap.release()
    return track, _runs_start(unsure)


def _follow_step(prev, grey, cx, cy, bw, bh, rotation=0.0):
    """How what was inside the box moved from prev to grey: (dx, dy, scale), or None if too few points followed.
    A turned area takes its points from inside its turned shape (an upright box around a thin turned strip is
    mostly something else, which moves differently). (prev is at most FOLLOW_SIDE wide: the mask is small.)"""
    import cv2

    hgt, wid = prev.shape[:2]
    x0, y0 = int(max(0, cx - bw / 2)), int(max(0, cy - bh / 2))
    x1, y1 = int(min(wid, cx + bw / 2)), int(min(hgt, cy + bh / 2))
    mask = np.zeros_like(prev)
    if not math.isfinite(rotation) or rotation % 180.0 == 0.0:  # (upright, half way round: the same box; a broken
        # rotation from a damaged file: followed as upright)
        if x1 - x0 < 4 or y1 - y0 < 4:
            return None
        mask[y0:y1, x0:x1] = 255
    else:  # turned as drawn (engine/redaction.py rect_outline): (cx + x cos - y sin, cy + x sin + y cos)
        r = math.radians(rotation)
        c, s = math.cos(r), math.sin(r)
        corners = [(cx + px * c - py * s, cy + px * s + py * c) for px, py in
                   ((-bw / 2, -bh / 2), (bw / 2, -bh / 2), (bw / 2, bh / 2), (-bw / 2, bh / 2))]  # fmt: skip
        cv2.fillConvexPoly(mask, np.round(np.array(corners)).astype(np.int32), 255)
        if np.count_nonzero(mask) < 16:
            return None
    pts = cv2.goodFeaturesToTrack(prev, FOLLOW_POINTS, 0.01, 3, mask=mask)
    if pts is None or len(pts) < FOLLOW_MIN_POINTS:
        return None
    # (OpenCV takes None for the output points; the stubs say UMat)
    nxt, st, _ = cv2.calcOpticalFlowPyrLK(prev, grey, pts, None, winSize=(21, 21), maxLevel=3)  # pyright: ignore[reportCallIssue, reportArgumentType]
    back, st2, _ = cv2.calcOpticalFlowPyrLK(grey, prev, nxt, None, winSize=(21, 21), maxLevel=3)  # pyright: ignore[reportCallIssue, reportArgumentType]
    good = (st.ravel() == 1) & (st2.ravel() == 1) & (np.linalg.norm((back - pts).reshape(-1, 2), axis=1) < FB_ERROR)
    if good.sum() < FOLLOW_MIN_POINTS:
        return None
    a, b = pts.reshape(-1, 2)[good], nxt.reshape(-1, 2)[good]
    d = np.median(b - a, axis=0)
    ca, cb = np.median(a, axis=0), np.median(b, axis=0)
    ra, rb = np.median(np.linalg.norm(a - ca, axis=1)), np.median(np.linalg.norm(b - cb, axis=1))
    scale = float(rb / ra) if ra > 1 else 1.0
    return float(d[0]), float(d[1]), min(max(scale, 0.9), 1.1)


def _runs_start(frames):
    """The first frame of each run of consecutive frames (one moment to check per run)."""
    out, last = [], None
    for f in sorted(set(frames)):
        if last is None or f != last + 1:
            out.append(f)
        last = f
    return out
