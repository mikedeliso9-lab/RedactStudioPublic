"""Videos: finding and following faces (a port of the Android tracking), steady ovals, what is hidden."""

from __future__ import annotations

import math
import os
import queue
import secrets
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

from engine import identity
from engine.common import MODEL, START_MIN_SCORE, PathLike, Settings
from engine.hdr import open_video
from engine.redaction import Cover

CHECK_NEAR = 0.1  # a face whose best score is this close to How sure is worth a second look...
CHECK_GUESS_SECONDS = 0.5  # ...and so is a hidden face only estimated (not seen) for this long


def check_moments(analysis: Analysis, s: Settings, edits: dict | None = None) -> list[tuple[int, int, str]]:
    """Moments in a video worth a second look: [(frame, face number, reason)], in time order.
    "unsure": where a face first appears, if its best score is close to the How-sure cutoff (it may be
    hidden or shown wrongly). "estimated": the start of a stretch longer than CHECK_GUESS_SECONDS where a
    hidden face was only followed or filled in, not seen."""
    out = []
    peaks = identity.group_peaks(analysis, edits)  # a merged person: its surest face decides
    for tid, info in analysis.tracks.items():
        if abs(peaks[tid] - s.score) <= CHECK_NEAR:
            out.append((info["first"], tid, "unsure"))
    need = max(int(CHECK_GUESS_SECONDS * analysis.fps), 1)
    runs = {}
    for index in range(analysis.start, analysis.stop):
        guessed = {p.id for p in hidden_boxes(analysis, index, s, edits) if not p.seen}
        for tid in guessed:
            runs.setdefault(tid, [index, 0])[1] += 1
        for tid in [t for t in runs if t not in guessed]:
            begin, length = runs.pop(tid)
            if length >= need:
                out.append((begin, tid, "estimated"))
    out += [(begin, tid, "estimated") for tid, (begin, length) in runs.items() if length >= need]
    return sorted(out)


# ---------- videos: following faces ----------
#
# A port of the Android app's tracking (VideoAnalysis.kt, Follow.kt, Steady.kt, FaceSnap.kt), with the
# same numbers. In short: faces are searched on a 720 px copy of each frame (plus a sharper copy now and
# then for small faces), every face is also followed with the picture's own movement (optical flow) on
# every frame, new faces are followed backwards so they are covered from when they came into view, and
# after the last frame each face's boxes become a steady oval worked out over its whole track.

DETECT_SIDE = 720  # frames are shrunk to this before looking for faces
BRIDGE_MAX_SECONDS = 0.5  # a face lost for up to this long and found again is the same face; the gap is filled in
PAD_FRAMES = 3  # frames covered just before a face is first seen and just after it is last seen
EDGE_MARGIN = 0.01  # a box this close to the picture's edge (share of its width/height) is "at the edge"
FOLLOW_KEEP_SECONDS = 0.5  # a face the detector lost is still followed with the picture (and hidden) this long
BACK_SECONDS = 0.5  # a new face is followed backwards up to this long
SMALL_EVERY_BEST = 3  # Best: the sharper (2x) search for small faces on every 3rd frame...
SMALL_EVERY = 6  # ...Faster and Fastest: on every 6th frame
SMALL_FACE_MAX = 48  # ...and only faces smaller than this (in the 720 px picture) are taken from it
GROW_FRAMES = 1.5  # a moving face's oval grows by this many frames of its movement, each way...
GROW_MAX = 1.0  # ...but by at most this many face sizes in all
FAST_SEARCH = 0.04  # Faster / Fastest also search a frame when a face moving at least this many face
# widths a frame could not be followed with the picture
ESTIMATE_MARGIN = 0.1  # a box not seen in its own frame is this much bigger
MOTION_LEARN = 0.5  # how much each new sighting changes a face's estimated speed
MAX_JUMP = 1.0  # a sighting can be this many face widths from where the face was expected...
MAX_JUMP_NEW = 1.6  # ...for a face seen only once
MIN_SIZE_RATIO = 0.6  # a sighting can be this much smaller or (1 / this) bigger than the face
HANDOVER_FRAMES = 3  # a face that starts on top of an earlier one within this many frames is that face
HANDOVER_OVERLAP = 0.3
RESCORE_FROM = 0.3  # a second look at sightings at least this sure...
RESCORE_BELOW = 0.75  # ...of faces whose best score so far is under this
RESCORE_TRIES = 3  # at most this many second looks per face
RESCORE_AREA = 3.0  # the crop: this many times the face's box, around it
RESCORE_SCALES = (1.5, 2.0)  # ...searched this much larger
PIPELINE_FRAMES = 3  # the reader reads at most this many frames ahead of the work on them
SCORE_FLOOR = 0.25  # the detector reports nothing below this score
SCRUB_PER_SECOND = 10  # small frames kept for dragging the time slider: about this many a second...
SCRUB_MAX = 2000  # ...at most this many in all...
SCRUB_SIDE = 480  # ...this many pixels on the long side (JPEG, in memory only, never on disk)
SEARCH_WORKERS = max(1, min(4, (os.cpu_count() or 2) // 2))  # threads searching frames for faces ahead of the
# tracking (each frame's search doesn't depend on any other, so the result is the same)

# Following with the picture (Follow.kt)
FOLLOW_MIN_POINTS = 6  # a face is followed only if this many points inside it can be followed
FOLLOW_MAX_ERROR = 1.0  # a point is trusted if following it forward and back lands within this many pixels
CUT_DIFFERENCE = 20.0  # a scene cut: the average brightness change of a tiny copy is above this (0-255)
# ... even with the tiny copy moved up to this many of its pixels (32 x 18) sideways and up or down: a fast pan moves
# the whole picture and is not a cut. Measured on a real video: three whip pans went from 20-34 to at most 12.3
# (each frame of them had started every face over as a new person); its real cuts stayed at 24 and up.
CUT_SHIFT = (4, 2)
KEEP_DETAIL = 0.4  # a lost face is followed only while its area keeps this share of its detail
FOLLOW_WINDOW = 31  # the optical flow's search window
PLAIN_DETAIL = 4.0  # an area whose brightness varies less than this is plain: no face

# Steady ovals (Steady.kt)
POSITION_SIGMA = 1.5  # light smoothing of the centre (frames, Gaussian)
SIZE_SIGMA = 6.0  # strong smoothing of size and tilt (frames)
ENVELOPE_FRAMES = 3  # the detector's jitter is taken from the real boxes within this many frames
SHRINK_SECONDS = 0.3  # a smaller face's oval is back to its size within about this long (growing is at once)
COVER_MAX = 1.6  # the covered oval is at most this many times the face's width and height
OUTLIER_MOVE = 0.15  # a one-frame jump of more than this many face sizes that comes back is ignored...
OUTLIER_SIZE = 0.12  # ...or a one-frame size change of more than this share...
OUTLIER_TILT = 10.0  # ...or a one-frame tilt change of more than this many degrees
ESTIMATE_WEIGHT = 0.3  # how much a box that was not seen counts for position...
ESTIMATE_SIZE_WEIGHT = 0.05  # ...and for size
STRETCH_MAX = 0.5  # movement stretches the oval by at most this many face sizes in all
STRETCH_FROM = 0.02  # ...and only while the face moves at least this many face widths a frame
STRETCH_FADE = 0.55  # after the movement stops, the stretch keeps this share each frame

SEEN, BETWEEN, BRIDGED, PADDED, FOLLOWED = "seen", "between", "bridged", "padded", "followed"


class Face:
    """One detection: its box, how sure the detector was, and its five points
    (right eye, left eye, nose tip, right and left mouth corner) when known."""

    __slots__ = ("x", "y", "w", "h", "score", "marks")

    def __init__(self, x, y, w, h, score, marks=None):
        self.x, self.y, self.w, self.h, self.score, self.marks = x, y, w, h, score, marks

    def scaled(self, f):
        return Face(
            self.x * f,
            self.y * f,
            self.w * f,
            self.h * f,
            self.score,
            None if self.marks is None else [m * f for m in self.marks],
        )


class Detectors:
    """YuNet detectors, one kept ready per picture size (re-sizing one detector for every frame is slow)."""

    def __init__(self):
        self.sized = {}

    def get(self, w, h):
        if len(self.sized) > 12:
            self.sized.clear()
        d = self.sized.get((w, h))
        if d is None:
            d = cv2.FaceDetectorYN.create(MODEL, "", (w, h), SCORE_FLOOR, 0.3, 5000)
            self.sized[(w, h)] = d
        return d


def merge_faces(faces):
    """Keep the best of any boxes that overlap a lot (the same face found twice)."""
    kept = []
    for f in sorted(faces, key=lambda f: -f.score):
        if all(_face_overlap(k, f) <= 0.3 for k in kept):
            kept.append(f)
    return kept


def _face_overlap(a, b):
    return _box_overlap(a, b)  # (one overlap for every pair of boxes with x, y, w, h; defined below)


def find_in(bgr, detectors, scales, min_score):
    """Search a BGR picture at each size in scales, merge duplicates, keep faces at least min_score sure."""
    found = []
    for scale in scales:
        if scale == 1.0:
            img = bgr
        else:
            how = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
            img = cv2.resize(bgr, None, fx=scale, fy=scale, interpolation=how)
        if img.shape[1] >= 32 and img.shape[0] >= 32:
            yunet = detectors.get(img.shape[1], img.shape[0])
            yunet.setScoreThreshold(SCORE_FLOOR)
            _, rows = yunet.detect(img)
            if rows is not None:
                for r in rows:
                    found.append(
                        Face(
                            r[0] / scale,
                            r[1] / scale,
                            r[2] / scale,
                            r[3] / scale,
                            float(r[14]),
                            [float(v) / scale for v in r[4:14]],
                        )
                    )
    return [f for f in merge_faces(found) if f.score >= min_score]


def clamp_rect(x, y, w, h, max_w, max_h):
    """Keep a box inside a picture of max_w x max_h; None if less than 8 x 8 is left."""
    l, t = min(max(x, 0), max_w), min(max(y, 0), max_h)
    r, b = min(max(x + w, 0), max_w), min(max(y + h, 0), max_h)
    return (l, t, r - l, b - t) if r - l >= 8 and b - t >= 8 else None


def follow_boxes(src, dst, boxes):
    """Where each box (x, y, w, h, in the grey pictures' pixels) has moved from grey picture src to dst:
    corner points inside each face are followed with optical flow forward and back, and only points that
    come back to where they started are trusted. A box moves by the median movement of its points.
    An answer is None when that face can't be followed."""
    points, owner = [], []
    rows, cols = src.shape[:2]
    for k, (x, y, w, h) in enumerate(boxes):
        # The middle of the face (the edges often show the background, which moves differently)
        left = min(max(int(x + w * 0.15), 0), cols - 1)
        top = min(max(int(y + h * 0.1), 0), rows - 1)
        right = min(max(int(x + w * 0.85), left + 1), cols)
        bottom = min(max(int(y + h * 0.9), top + 1), rows)
        if right - left < 6 or bottom - top < 6:
            continue
        corners = cv2.goodFeaturesToTrack(
            src[top:bottom, left:right], 40, 0.01, max(2.0, min(right - left, bottom - top) / 10.0)
        )
        if corners is None or len(corners) < FOLLOW_MIN_POINTS:
            continue
        for p in corners.reshape(-1, 2):
            points.append((p[0] + left, p[1] + top))
            owner.append(k)
    answers: list[tuple | None] = [None] * len(boxes)
    if not points:
        return answers
    start = np.array(points, np.float32).reshape(-1, 1, 2)
    criteria = (cv2.TERM_CRITERIA_COUNT + cv2.TERM_CRITERIA_EPS, 20, 0.03)
    win = (FOLLOW_WINDOW, FOLLOW_WINDOW)
    ahead, ok_ahead, _ = cv2.calcOpticalFlowPyrLK(
        src, dst, start, np.empty_like(start), winSize=win, maxLevel=3, criteria=criteria
    )
    back, ok_back, _ = cv2.calcOpticalFlowPyrLK(
        dst, src, ahead, np.empty_like(ahead), winSize=win, maxLevel=3, criteria=criteria
    )
    s, a, b = start.reshape(-1, 2), ahead.reshape(-1, 2), back.reshape(-1, 2)
    good = (
        (ok_ahead.ravel() != 0)
        & (ok_back.ravel() != 0)
        & (np.abs(b[:, 0] - s[:, 0]) <= FOLLOW_MAX_ERROR)
        & (np.abs(b[:, 1] - s[:, 1]) <= FOLLOW_MAX_ERROR)
    )
    owner = np.array(owner)
    for k, (x, y, w, h) in enumerate(boxes):
        mine = good & (owner == k)
        if mine.sum() < FOLLOW_MIN_POINTS:
            continue
        ex = np.sort(a[mine, 0] - s[mine, 0])
        ey = np.sort(a[mine, 1] - s[mine, 1])
        mx, my = float(ex[len(ex) // 2]), float(ey[len(ey) // 2])
        # The points must agree: a face moves as one piece
        if np.count_nonzero(np.abs(ex - mx) <= max(2.0, w * 0.1)) < len(ex) // 2:
            continue
        nx, ny = x + mx, y + my
        cx, cy = nx + w / 2, ny + h / 2
        if cx < 0 or cy < 0 or cx > cols or cy > rows:
            continue
        answers[k] = (nx, ny, w, h)
    return answers


def detail_in(grey, x, y, w, h):
    """How much the middle of box (x, y, w, h) in a grey picture varies (standard deviation, 0-255)."""
    area = clamp_rect(int(x + w * 0.15), int(y + h * 0.15), int(w * 0.7), int(h * 0.7), grey.shape[1], grey.shape[0])
    if area is None or area[2] < 4 or area[3] < 4:
        return 0.0
    l, t, aw, ah = area
    return float(cv2.meanStdDev(grey[t : t + ah, l : l + aw])[1][0][0])


def still_like_face(detail, seen_detail):
    """Is the content under a face that is no longer seen still like the face's? Not when it has become
    plain or lost most of the detail it had when last seen. seen_detail 0 = not known."""
    return detail >= PLAIN_DETAIL and (seen_detail <= 0 or detail >= seen_detail * KEEP_DETAIL)


def tiny_copy(grey):
    return cv2.resize(grey, (32, 18), interpolation=cv2.INTER_AREA)


def is_scene_cut(before, after):
    if float(cv2.mean(cv2.absdiff(before, after))[0]) <= CUT_DIFFERENCE:
        return False
    h, w = before.shape[:2]
    a, b = before.astype(np.int16), after.astype(np.int16)
    for dx in range(-CUT_SHIFT[0], CUT_SHIFT[0] + 1):
        for dy in range(-CUT_SHIFT[1], CUT_SHIFT[1] + 1):
            moved = np.abs(
                a[max(0, dy) : h + min(0, dy), max(0, dx) : w + min(0, dx)]
                - b[max(0, -dy) : h + min(0, -dy), max(0, -dx) : w + min(0, -dx)]
            )
            if float(moved.mean()) <= CUT_DIFFERENCE:
                return False  # the same picture, moved: a pan
    return True


class Track:
    def __init__(self, id, x, y, w, h, peak):
        self.id, self.x, self.y, self.w, self.h = id, x, y, w, h
        self.missed, self.peak, self.score = 0, peak, peak
        self.vx = self.vy = 0.0
        self.sightings = 1
        self.face = None
        self.px, self.py = x, y  # where it is expected now
        self.seen_x, self.seen_y = x, y  # where it was last seen
        self.advanced = 0  # frames moved by advance() since the last update
        self.followed = False  # the last advance() moved it with the picture
        self.gone = False  # following it showed it has left the picture
        self.seen_detail = 0.0


def _iou_xywh(x, y, w, h, d):
    iw = max(0.0, min(x + w, d.x + d.w) - max(x, d.x))
    ih = max(0.0, min(y + h, d.y + d.h) - max(y, d.y))
    inter = iw * ih
    union = w * h + d.w * d.h - inter
    return inter / union if union > 0 else 0.0


class Tracker:
    """Follows faces from frame to frame and gives each one a lasting number. step: video frames between
    searches. Each face has an estimated speed; sightings are matched to where each face should be now,
    closest pairs first. advance() (every frame) moves faces with the picture itself, so a face the detector
    loses but that can still be followed keeps its number for follow_frames."""

    def __init__(self, step, hold_frames=15, follow_frames=None, follow_score=0.4):
        self.step = step
        self.hold_frames = hold_frames
        self.follow_frames = hold_frames if follow_frames is None else follow_frames
        self.follow_score = follow_score
        self.tracks = []
        self.next_id = 1

    def advance(self, src, dst, scale):
        """One video frame on: move every face along with the picture from grey src to dst (scale turns
        video pixels into grey pixels). A face that can't be followed moves on by its speed."""
        followable = [t for t in self.tracks if t.peak >= self.follow_score]
        moved = follow_boxes(src, dst, [(t.x * scale, t.y * scale, t.w * scale, t.h * scale) for t in followable])
        new_place = {id(t): m for t, m in zip(followable, moved) if m is not None}
        for t in self.tracks:
            place = new_place.get(id(t))
            if place is not None:
                detail = detail_in(dst, *place)
                if t.missed == 0:
                    t.seen_detail = detail
                elif not still_like_face(detail, t.seen_detail):
                    t.gone = True
                    place = None
            if place is not None:
                nx, ny = place[0] / scale, place[1] / scale
                t.vx = MOTION_LEARN * (nx - t.x) + (1 - MOTION_LEARN) * t.vx
                t.vy = MOTION_LEARN * (ny - t.y) + (1 - MOTION_LEARN) * t.vy
                t.x, t.y = nx, ny
                t.followed = True
            else:
                t.x += t.vx
                t.y += t.vy
                t.followed = False
                cx, cy = (t.x + t.w / 2) * scale, (t.y + t.h / 2) * scale
                if cx < 0 or cy < 0 or cx > dst.shape[1] or cy > dst.shape[0]:
                    t.gone = True
            t.advanced += 1

    def cut(self):
        """A scene cut: no face carries over to the new scene."""
        self.tracks.clear()

    def update(self, detections, since=None):
        """since: video frames since the last update."""
        since = self.step if since is None else since
        for t in self.tracks:
            frames = max(t.missed + since - t.advanced, 0)
            t.px, t.py = t.x + t.vx * frames, t.y + t.vy * frames
        pairs = []
        for t in self.tracks:
            size = max(t.w, t.h)
            reach = (MAX_JUMP if t.sightings > 1 else MAX_JUMP_NEW) * size
            needed = START_MIN_SCORE if t.sightings > 1 else self.follow_score
            for i, d in enumerate(detections):
                if d.score < needed or size <= 0 or t.w <= 0 or d.w <= 0:
                    continue  # (a box of no size can never be paired: no division by zero, no log(0))
                ratio = d.w / t.w
                if ratio < MIN_SIZE_RATIO or ratio > 1 / MIN_SIZE_RATIO:
                    continue
                dx = (d.x + d.w / 2) - (t.px + t.w / 2)
                dy = (d.y + d.h / 2) - (t.py + t.h / 2)
                distance = math.sqrt(dx * dx + dy * dy)
                overlap = _iou_xywh(t.px, t.py, t.w, t.h, d)
                if distance > reach and overlap < 0.2:
                    continue
                pairs.append((distance / size - overlap + abs(math.log(ratio)), len(pairs), t, i))
        pairs.sort(key=lambda p: (p[0], p[1]))
        used, matched = set(), set()
        for _, _, t, i in pairs:
            if i in used or id(t) in matched:
                continue
            used.add(i)
            matched.add(id(t))
            d = detections[i]
            frames = max(1, t.missed + since)  # (since=0: two updates on one frame)
            seen_vx = ((d.x + d.w / 2) - (t.seen_x + t.w / 2)) / frames
            seen_vy = ((d.y + d.h / 2) - (t.seen_y + t.h / 2)) / frames
            if t.sightings == 1:
                t.vx, t.vy = seen_vx, seen_vy
            else:
                t.vx = MOTION_LEARN * seen_vx + (1 - MOTION_LEARN) * t.vx
                t.vy = MOTION_LEARN * seen_vy + (1 - MOTION_LEARN) * t.vy
            # The box is the sighting itself: smoothing would leave it behind a moving face
            t.x, t.y, t.w, t.h = d.x, d.y, d.w, d.h
            t.seen_x, t.seen_y = d.x, d.y
            t.missed = 0
            t.face = d
            t.sightings += 1
            t.score = d.score
            t.peak = max(t.peak, d.score)
            t.gone = False
        for t in self.tracks:
            if id(t) not in matched:
                t.missed += since
            t.advanced = 0
        # Detections nobody claimed start new faces, unless they sit on top of one already followed
        for i, d in enumerate(detections):
            if i in used or d.score < START_MIN_SCORE:
                continue
            if any(
                _iou_xywh(t.px, t.py, t.w, t.h, d) > 0.3 or _iou_xywh(t.x, t.y, t.w, t.h, d) > 0.3 for t in self.tracks
            ):
                continue
            t = Track(self.next_id, d.x, d.y, d.w, d.h, d.score)
            t.face = d
            self.tracks.append(t)
            self.next_id += 1
        self.tracks = [
            t
            for t in self.tracks
            if not t.gone and t.missed <= (self.follow_frames if t.followed and t.sightings > 1 else self.hold_frames)
        ]
        return self.tracks


class Placed:
    """One followed face in one frame: its lasting number and box (video pixels), where the box came from
    (kind; every kind except SEEN is an estimate), the detector's score when seen, its speed (pixels per
    frame), its five points, and its steady oval (x, y, w, h), tilt and strength width (Steady)."""

    __slots__ = ("id", "x", "y", "w", "h", "kind", "score", "vx", "vy", "marks", "oval", "angle", "strength_width")

    def __init__(
        self,
        id,
        x,
        y,
        w,
        h,
        kind=SEEN,
        score=0.0,
        vx=0.0,
        vy=0.0,
        marks=None,
        oval=None,
        angle=0.0,
        strength_width=None,
    ):
        self.id, self.x, self.y, self.w, self.h = id, x, y, w, h
        self.kind, self.score, self.vx, self.vy, self.marks = kind, score, vx, vy, marks
        self.oval, self.angle = oval, angle
        self.strength_width = w if strength_width is None else strength_width

    @property
    def seen(self):
        return self.kind == SEEN

    @property
    def box(self):
        return np.array([self.x, self.y, self.w, self.h], dtype=float)


def cover_box(p: Placed) -> Cover:
    """The area to hide for one face box: its steady oval when it has one, else the box, a little bigger
    when it is an estimate and stretched in the direction it moves."""
    if p.oval is not None:
        x, y, w, h = p.oval
        return Cover(x, y, w, h, p.angle, p.strength_width)
    margin = 0.0 if p.seen else ESTIMATE_MARGIN
    grow_x = min(abs(p.vx) * GROW_FRAMES * 2, GROW_MAX * p.w)
    grow_y = min(abs(p.vy) * GROW_FRAMES * 2, GROW_MAX * p.h)
    w = p.w * (1 + margin) + grow_x
    h = p.h * (1 + margin) + grow_y
    return Cover(p.x + p.w / 2 - w / 2, p.y + p.h / 2 - h / 2, w, h, 0.0, p.w)


class Analysis:
    """Where every face is in every frame (from frame start up to, not including, stop), with a lasting
    number for each face. signature records the settings it was made with."""

    def __init__(self, fps, start, signature):
        self.fps = fps
        self.start = start
        self.stop = start
        self.signature = signature
        self.frames = {}  # frame number -> [Placed, ...]
        self.detected = {}  # frame number -> True where faces were really looked for
        self.tracks = {}  # face number -> {"first", "last", "peak", "frames"}
        self.seconds = 0.0
        self.scrub = {}  # frame number -> small JPEG of that frame (for the time slider; memory only)
        self.size: tuple[int, int] = (0, 0)  # the video's width and height
        self.scrub_every = 1  # a small frame is kept every this many frames
        self.looks = {}  # face number -> [(frame, look)]: engine/identity.py (memory only, never saved)
        self.scene_cuts: list[int] = []  # frames where a new scene starts (reframe smooths scene by scene)
        self.complete = False  # True: read from frame 0 to the video's end (only such an analysis is exported)

    def covers(self, index):
        return self.start <= index < self.stop

    def covers_range(self, first, end):
        return self.start <= first and end <= self.stop

    def boxes_at(self, index):
        return self.frames.get(index, [])

    def scrub_near(self, index):
        """The small frame closest to index: (its frame number, BGR picture), or None."""
        if not self.scrub:
            return None
        every = self.scrub_every
        k = self.start + round((index - self.start) / every) * every
        for candidate in (k, k - every, k + every):
            data = self.scrub.get(candidate)
            if data is not None:
                img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
                if img is not None:
                    return candidate, img
        return None

    def put(self, index, boxes, was_detected, peaks):
        self.frames[index] = boxes
        self.detected[index] = was_detected
        for b in boxes:
            info = self.tracks.setdefault(b.id, {"first": index, "last": index, "peak": 0.0, "frames": 0})
            info["first"] = min(info["first"], index)
            info["last"] = max(info["last"], index)
            info["peak"] = max(info["peak"], peaks.get(b.id, 0.0))
            info["frames"] += 1

    def listed(self, follow_score):
        """The faces worth listing: those the detector was at least fairly sure of at some point."""
        return {k: v for k, v in self.tracks.items() if v["peak"] >= follow_score}


def analysis_signature(s: Settings) -> tuple:
    """The settings an analysis depends on. If they change, it must be redone."""
    return (
        round(s.follow_score, 3),
        tuple(s.scales),
        s.video_step,
        "android-port-1",
        BRIDGE_MAX_SECONDS,
        PAD_FRAMES,
        FOLLOW_KEEP_SECONDS,
        BACK_SECONDS,
        SMALL_FACE_MAX,
        CUT_DIFFERENCE,
    )


def rescore_face(bgr, f):
    """The score of the face in box f (in bgr's pixels) when a crop around it is searched larger; 0 if not found."""
    cw, ch = f.w * RESCORE_AREA, f.h * RESCORE_AREA
    area = clamp_rect(
        int(f.x + f.w / 2 - cw / 2), int(f.y + f.h / 2 - ch / 2), int(cw), int(ch), bgr.shape[1], bgr.shape[0]
    )
    if area is None or area[2] < 12 or area[3] < 12:
        return 0.0
    l, t, w, h = area
    # Not the same detectors as the frame search: a crop's sizes vary
    found = find_in(bgr[t : t + h, l : l + w], _crop_detectors, RESCORE_SCALES, RESCORE_FROM)
    best = 0.0
    for g in found:
        mx, my = g.x + g.w / 2 + l, g.y + g.h / 2 + t
        if f.x <= mx <= f.x + f.w and f.y <= my <= f.y + f.h:
            best = max(best, g.score)
    return best


class _PerThreadDetectors:
    """The crop detectors, one set per thread: an OpenCV detector must not be used by two threads at once, and two
    analyses can run on different threads (each thread builds and keeps its own)."""

    def __init__(self) -> None:
        self._local = threading.local()

    def get(self, w: int, h: int) -> cv2.FaceDetectorYN:
        sets = getattr(self._local, "detectors", None)
        if sets is None:
            sets = Detectors()
            self._local.detectors = sets
        return sets.get(w, h)


_crop_detectors = _PerThreadDetectors()


def place_faces(
    sightings, looked, fps, width, height, followed=None, before=None, peaks=None, cuts=None, follow_score=0.4
):
    """Every frame's boxes, from each face's real sightings and from following it with the picture
    (tracking Part 2 and the video fixes): followed boxes fill gaps and the time after the last sighting
    (faces the detector was fairly sure of); boxes followed backwards cover a face from when it came into
    view. Where no followed box exists: skipped frames slide between sightings (BETWEEN), a short loss is
    filled in (BRIDGED) unless the face was at the edge and came back elsewhere, otherwise PAD_FRAMES of
    padding (PADDED) with the sighting's own box, never across a cut. Returns a list per frame."""
    followed = followed or {}
    before = before or {}
    peaks = peaks or {}
    cuts = cuts or []
    count = len(looked)
    looked_before = [0] * (count + 1)
    for i in range(count):
        looked_before[i + 1] = looked_before[i] + (1 if looked[i] else 0)
    margin_x, margin_y = width * EDGE_MARGIN, height * EDGE_MARGIN

    def at_edge(s):
        return s.x <= margin_x or s.y <= margin_y or s.x + s.w >= width - margin_x or s.y + s.h >= height - margin_y

    def stayed(a, b):
        return math.hypot((b.x + b.w / 2) - (a.x + a.w / 2), (b.y + b.h / 2) - (a.y + a.h / 2)) <= a.w / 2

    def inside(x, y, w, h):
        return x >= 0 and y >= 0 and x + w <= width and y + h <= height

    def is_cut(i):
        return 0 <= i < len(cuts) and cuts[i]

    bridge_frames = BRIDGE_MAX_SECONDS * fps
    faces = {}
    for fid, sl in sightings.items():
        s = sorted(sl, key=lambda q: q.frame)
        if not s:
            continue
        boxes = faces.setdefault(fid, {})
        follow = followed.get(fid, {})

        def put(f, b, boxes=boxes):
            if 0 <= f < count and f not in boxes:
                boxes[f] = b

        def pad(src, direction, limit, put=put):
            if not inside(src.x, src.y, src.w, src.h):
                return
            for k in range(1, min(PAD_FRAMES, limit) + 1):
                f = src.frame + direction * k
                if not 0 <= f < count:
                    return
                if is_cut(f + 1 if direction < 0 else f):
                    return
                put(f, (src.x, src.y, src.w, src.h, PADDED, 0.0, None))

        back = before.get(fid, {})
        for f, b in back.items():
            put(f, (b[0], b[1], b[2], b[3], FOLLOWED, 0.0, None))
        earliest = min(back) if back else None
        if earliest is None:
            pad(s[0], -1, PAD_FRAMES)
        elif s[0].frame - earliest < PAD_FRAMES:
            b = back[earliest]
            pad(Sighting(earliest, b[0], b[1], b[2], b[3], 0.0), -1, PAD_FRAMES - (s[0].frame - earliest))
        for i, a in enumerate(s):
            boxes[a.frame] = (a.x, a.y, a.w, a.h, SEEN, a.score, a.marks)
            if i + 1 >= len(s):
                break
            b = s[i + 1]
            if b.frame - a.frame <= 1:
                continue
            missed_looks = looked_before[b.frame] - looked_before[a.frame + 1]
            gap = range(a.frame + 1, b.frame)
            if all(f in follow for f in gap):
                kind = BETWEEN if missed_looks == 0 else FOLLOWED
                for f in gap:
                    fb = follow[f]
                    put(f, (fb[0], fb[1], fb[2], fb[3], kind, 0.0, None))
                continue
            if missed_looks == 0:
                kind = BETWEEN
            elif b.frame - a.frame <= bridge_frames and (not at_edge(a) or stayed(a, b)):
                kind = BRIDGED
            else:
                kind = None
            if kind is not None:
                for f in gap:
                    fb = follow.get(f)
                    if fb is not None:
                        put(f, (fb[0], fb[1], fb[2], fb[3], kind, 0.0, None))
                        continue
                    t = (f - a.frame) / (b.frame - a.frame)
                    put(
                        f,
                        (
                            a.x + (b.x - a.x) * t,
                            a.y + (b.y - a.y) * t,
                            a.w + (b.w - a.w) * t,
                            a.h + (b.h - a.h) * t,
                            kind,
                            0.0,
                            None,
                        ),
                    )
            else:
                for f in gap:
                    fb = follow.get(f)
                    if fb is not None:
                        put(f, (fb[0], fb[1], fb[2], fb[3], FOLLOWED, 0.0, None))
                g = b.frame - a.frame - 1
                after = min(PAD_FRAMES, g // 2)
                pad(a, +1, after)
                pad(b, -1, min(PAD_FRAMES, g - after))
        last = s[-1]
        trailing = sorted(f for f in follow if f > last.frame)
        used = 0
        if peaks.get(fid, 0.0) >= follow_score:
            for f in trailing:
                if f != last.frame + used + 1:
                    break
                fb = follow[f]
                put(f, (fb[0], fb[1], fb[2], fb[3], FOLLOWED, 0.0, None))
                used += 1
        if used == 0:
            pad(last, +1, PAD_FRAMES)
        elif used < PAD_FRAMES:
            fb = follow[last.frame + used]
            pad(Sighting(last.frame + used, fb[0], fb[1], fb[2], fb[3], 0.0), +1, PAD_FRAMES - used)

    # Speeds from the boxes on either side (pixels per frame)
    frames = [[] for _ in range(count)]
    for fid, boxes in faces.items():
        keys = sorted(boxes)
        for n, f in enumerate(keys):
            b = boxes[f]
            prev = keys[n - 1] if n > 0 and f - keys[n - 1] <= 3 else None
            nxt = keys[n + 1] if n + 1 < len(keys) and keys[n + 1] - f <= 3 else None

            def cx(q):
                return q[0] + q[2] / 2

            def cy(q):
                return q[1] + q[3] / 2

            if prev is not None and nxt is not None:
                pb, nb = boxes[prev], boxes[nxt]
                vx, vy = (cx(nb) - cx(pb)) / (nxt - prev), (cy(nb) - cy(pb)) / (nxt - prev)
            elif prev is not None:
                pb = boxes[prev]
                vx, vy = (cx(b) - cx(pb)) / (f - prev), (cy(b) - cy(pb)) / (f - prev)
            elif nxt is not None:
                nb = boxes[nxt]
                vx, vy = (cx(nb) - cx(b)) / (nxt - f), (cy(nb) - cy(b)) / (nxt - f)
            else:
                vx = vy = 0.0
            frames[f].append(Placed(fid, b[0], b[1], b[2], b[3], b[4], b[5], vx, vy, b[6]))
    return frames


class Sighting:
    """One real sighting of a followed face: frame, box (as the detector saw it), score and five points."""

    __slots__ = ("frame", "x", "y", "w", "h", "score", "marks")

    def __init__(self, frame, x, y, w, h, score, marks=None):
        self.frame, self.x, self.y, self.w, self.h, self.score, self.marks = frame, x, y, w, h, score, marks


# ----- steady ovals (Steady.kt) -----


def _gaussian(values, weights, sigma):
    """Weighted Gaussian smoothing over the whole list (past and future alike). A value with weight 0 is
    ignored; if nothing near a frame counts, its own value stays."""
    reach = max(int(3 * sigma), 1)
    kernel = np.exp(-(np.arange(-reach, reach + 1) ** 2) / (2 * sigma * sigma)).astype(np.float64)
    v = np.asarray(values, np.float64)
    wt = np.asarray(weights, np.float64)
    # "full" then cut, so a list shorter than the kernel keeps its own length
    n = len(v)
    total = np.convolve(wt, kernel)[reach : reach + n]
    summed = np.convolve(v * wt, kernel)[reach : reach + n]
    out = v.copy()
    ok = total > 1e-6
    out[ok] = summed[ok] / total[ok]
    return out


def _drop_outliers(v, weights, limit):
    """Single-frame jumps that come back the next frame get weight 0."""
    for i in range(1, len(v) - 1):
        if weights[i - 1] <= 0 or weights[i + 1] <= 0:
            continue
        between = (v[i - 1] + v[i + 1]) / 2
        lim = limit(i)
        if abs(v[i] - between) > lim and abs(v[i + 1] - v[i - 1]) < lim / 2:
            weights[i] = 0.0


def _measure(run):
    """Each box as centre, size and tilt. With the five points (seen boxes) the centre comes from between
    the eyes moved toward the nose by the face's usual offset, and the size and tilt from the eye distance
    and angle; otherwise the box itself, and the tilt doesn't count.
    Returns rows of (cx, cy, w, h, tilt, weight, size weight, tilt weight)."""

    def eyes(p):
        m = p.marks
        if m is None or len(m) < 6:
            return None
        d = math.hypot(m[2] - m[0], m[3] - m[1])
        if d < 2:
            return None
        return ((m[0] + m[2]) / 2, (m[1] + m[3]) / 2, d, math.atan2(m[3] - m[1], m[2] - m[0]))

    kw, kh, ox, oy = [], [], [], []
    for p in run:
        e = eyes(p)
        if e is None or not p.seen:
            continue
        mx, my, d, ang = e
        kw.append(p.w / d)
        kh.append(p.h / d)
        dx, dy = (p.x + p.w / 2) - mx, (p.y + p.h / 2) - my
        c, s = math.cos(-ang), math.sin(-ang)
        ox.append((dx * c - dy * s) / d)
        oy.append((dx * s + dy * c) / d)

    def median(a):
        return sorted(a)[len(a) // 2] if a else 0.0

    usable = len(kw) >= 3
    mw, mh, mox, moy = median(kw), median(kh), median(ox), median(oy)
    out = []
    for p in run:
        e = eyes(p) if usable and p.seen else None
        weight = min(max(p.score, 0.2), 1.0) if p.seen else ESTIMATE_WEIGHT
        if e is None:
            out.append(
                (p.x + p.w / 2, p.y + p.h / 2, p.w, p.h, 0.0, weight, weight if p.seen else ESTIMATE_SIZE_WEIGHT, 0.0)
            )
        else:
            mx, my, d, ang = e
            c, s = math.cos(ang), math.sin(ang)
            out.append(
                (
                    mx + (mox * c - moy * s) * d,
                    my + (mox * s + moy * c) * d,
                    mw * d,
                    mh * d,
                    math.degrees(ang),
                    weight,
                    weight,
                    weight,
                )
            )
    return out


_CIRCLE = np.array([k * math.pi / 8 for k in range(16)])
_COS16, _SIN16 = np.cos(_CIRCLE), np.sin(_CIRCLE)


def _hold_scale_at(cx, cy, w, h, tilt, qx, qy, qw, qh):
    """How much an oval of size w x h (tilted) at (cx, cy) must grow to hold box q's own oval (1 = it does)."""
    a, b = 0.65 * w, 0.75 * h
    if a < 1e-3 or b < 1e-3:
        return 1.0
    r = math.radians(-tilt)
    c, s = math.cos(r), math.sin(r)
    px = qx + _COS16 * 0.65 * qw - cx
    py = qy + _SIN16 * 0.75 * qh - cy
    rx = px * c - py * s
    ry = px * s + py * c
    return max(math.sqrt(float(np.max((rx / a) ** 2 + (ry / b) ** 2))), 1.0)


def _hold_size(cx, cy, tilt, qx, qy, qw, qh):
    """The smallest box size centred at (cx, cy) whose oval holds the oval of a box qw x qh centred at (qx, qy)."""
    r = math.radians(-tilt)
    c, s = math.cos(r), math.sin(r)
    dx = (qx - cx) * c - (qy - cy) * s
    dy = (qx - cx) * s + (qy - cy) * c
    w = qw + abs(dx) / 0.65
    h = qh + abs(dy) / 0.75
    more = _hold_scale_at(cx, cy, w, h, tilt, qx, qy, qw, qh)
    if more > 1:
        w *= more
        h *= more
    return w, h


def steady_boxes(frames, fps, width, height, cuts=None):
    """Every frame's boxes with a steady hiding oval, worked out face by face over each run of consecutive
    frames (a run never crosses a scene cut)."""
    cuts = cuts or []
    out = [[] for _ in frames]
    by_face = {}
    for f, lst in enumerate(frames):
        for p in lst:
            by_face.setdefault(p.id, []).append((f, p))
    for all_ in by_face.values():
        start = 0
        while start < len(all_):
            end = start
            while (
                end + 1 < len(all_)
                and all_[end + 1][0] == all_[end][0] + 1
                and not (all_[end + 1][0] < len(cuts) and cuts[all_[end + 1][0]])
            ):
                end += 1
            run = all_[start : end + 1]
            for k, p in enumerate(_steady_run([q for _, q in run], fps, width, height)):
                out[run[k][0]].append(p)
            start = end + 1
    return out


def _unwrap_tilts(ts, weights):
    """The eye line's angle jumps from +180 to -180 degrees when an upside-down face turns a little: the tilts that
    count are made continuous (each within 180 degrees of the last one that counts), so smoothing never averages
    +179 and -179 into a face turned the other way, and the jump is not taken for a one-frame outlier."""
    last = None
    for i, (t, wt) in enumerate(zip(ts, weights, strict=True)):
        if wt <= 0:
            continue
        if last is not None:
            t += 360.0 * round((last - t) / 360.0)
            ts[i] = t
        last = t


def _steady_run(run, fps, width, height, trace=None):
    """One face over consecutive frames of one scene: the same boxes, each with its steady oval.
    trace (tests only) is called with (k, smoothed width, smoothed height) for each frame."""
    n = len(run)
    m = _measure(run)
    cxs = [r[0] for r in m]
    cys = [r[1] for r in m]
    ws = [r[2] for r in m]
    hs = [r[3] for r in m]
    ts = [r[4] for r in m]
    pw = [r[5] for r in m]
    sw = [r[6] for r in m]
    tw = [r[7] for r in m]
    _unwrap_tilts(ts, tw)
    # 2. Outliers
    _drop_outliers(cxs, pw, lambda i: OUTLIER_MOVE * ws[i])
    _drop_outliers(cys, pw, lambda i: OUTLIER_MOVE * hs[i])
    _drop_outliers(ws, sw, lambda i: OUTLIER_SIZE * ws[i])
    _drop_outliers(hs, sw, lambda i: OUTLIER_SIZE * hs[i])
    _drop_outliers(ts, tw, lambda i: OUTLIER_TILT)
    # 3. Two-way smoothing
    cx = _gaussian(cxs, pw, POSITION_SIGMA)
    cy = _gaussian(cys, pw, POSITION_SIGMA)
    w0 = _gaussian(ws, sw, SIZE_SIGMA)
    h0 = _gaussian(hs, sw, SIZE_SIGMA)
    tilt = _gaussian(ts, tw, SIZE_SIGMA)
    # 4. Safety: hold this frame's own box and the detector's jitter (the real boxes around it, moved here)
    need_w, need_h = [0.0] * n, [0.0] * n
    own_w, own_h = [0.0] * n, [0.0] * n
    for i in range(n):
        nw, nh = w0[i], h0[i]
        for j in range(max(0, i - ENVELOPE_FRAMES), min(n - 1, i + ENVELOPE_FRAMES) + 1):
            if pw[j] <= 0:
                continue
            q = run[j]
            margin = 1.0 if q.seen else 1.0 + ESTIMATE_MARGIN
            bw, bh = _hold_size(
                cx[i],
                cy[i],
                tilt[i],
                cx[i] + (q.x + q.w / 2 - cx[j]),
                cy[i] + (q.y + q.h / 2 - cy[j]),
                q.w * margin,
                q.h * margin,
            )
            nw, nh = max(nw, bw), max(nh, bh)
            if j == i:
                own_w[i], own_h[i] = bw, bh
        need_w[i], need_h[i] = nw, nh

    def widest(a):
        return [max(a[max(0, i - ENVELOPE_FRAMES) : min(n - 1, i + ENVELOPE_FRAMES) + 1]) for i in range(n)]

    need_wide, need_tall = widest(need_w), widest(need_h)
    # 5. Grow at once, shrink back within SHRINK_SECONDS
    shrink = 1 - math.exp(-3 / (SHRINK_SECONDS * (fps if fps > 0 else 30.0)))  # (a file with no frame rate)

    def hysteresis(need):
        o = [0.0] * n
        for i in range(n):
            o[i] = need[i] if i == 0 or need[i] >= o[i - 1] else o[i - 1] + (need[i] - o[i - 1]) * shrink
        return o

    w, h = hysteresis(need_wide), hysteresis(need_tall)
    # 7. Movement stretch
    stretch_x = stretch_y = 0.0
    result = []
    for i in range(n):
        a, b = max(0, i - 2), min(n - 1, i + 2)
        vx = (cx[b] - cx[a]) / (b - a) if b > a else 0.0
        vy = (cy[b] - cy[a]) / (b - a) if b > a else 0.0
        moving = math.hypot(vx, vy) >= STRETCH_FROM * max(1.0, w0[i])
        stretch_x = max(abs(vx) * GROW_FRAMES * 2 if moving else 0.0, stretch_x * STRETCH_FADE)
        stretch_y = max(abs(vy) * GROW_FRAMES * 2 if moving else 0.0, stretch_y * STRETCH_FADE)
        total = stretch_x / max(w0[i], 1.0) + stretch_y / max(h0[i], 1.0)
        k = STRETCH_MAX / total if total > STRETCH_MAX else 1.0
        p = run[i]
        fw, fh = max(w0[i], p.w), max(h0[i], p.h)
        limit_w = max(fw * COVER_MAX / 1.3, w0[i] + stretch_x * k)
        limit_h = max(fh * COVER_MAX / 1.5, h0[i] + stretch_y * k)
        ocx, ocy = float(cx[i]), float(cy[i])
        hold_w, hold_h = own_w[i], own_h[i]
        if pw[i] > 0 and (hold_w > limit_w or hold_h > limit_h):
            bx, by = p.x + p.w / 2, p.y + p.h / 2
            room_x = max(0.0, 0.65 * (limit_w - p.w))
            room_y = max(0.0, 0.75 * (limit_h - p.h))
            dx, dy = bx - ocx, by - ocy
            if abs(dx) > room_x:
                ocx += dx - room_x * math.copysign(1, dx)
            if abs(dy) > room_y:
                ocy += dy - room_y * math.copysign(1, dy)
            margin = 1.0 if p.seen else 1.0 + ESTIMATE_MARGIN
            hold_w, hold_h = _hold_size(ocx, ocy, tilt[i], bx, by, p.w * margin, p.h * margin)
        ow = max(min(max(w[i], w0[i] + stretch_x * k), limit_w), hold_w)
        oh = max(min(max(h[i], h0[i] + stretch_y * k), limit_h), hold_h)
        mx = min(max(ocx, 0.0), float(width))
        my = min(max(ocy, 0.0), float(height))
        if trace:
            trace(i, float(w0[i]), float(h0[i]))
        result.append(
            Placed(
                p.id,
                p.x,
                p.y,
                p.w,
                p.h,
                p.kind,
                p.score,
                vx,
                vy,
                p.marks,
                oval=(mx - ow / 2, my - oh / 2, ow, oh),
                angle=float(tilt[i]),
                strength_width=float(w0[i]),
            )
        )
    return result


def _box_overlap(a, b):
    iw = max(0.0, min(a.x + a.w, b.x + b.w) - max(a.x, b.x))
    ih = max(0.0, min(a.y + a.h, b.y + b.h) - max(a.y, b.y))
    inter = iw * ih
    union = a.w * a.h + b.w * b.h - inter
    return inter / union if union > 0 else 0.0


def link_handovers(analysis):
    """A face that starts where an earlier face still is (overlapping in one of its first HANDOVER_FRAMES
    frames) counts as the same face for hiding: both get the surer one's peak. This only ever hides more."""
    parent = {}

    def root(i):
        r = i
        while parent.get(r, r) != r:
            r = parent[r]
        return r

    for bid, b in analysis.tracks.items():
        for f in range(b["first"], min(b["first"] + HANDOVER_FRAMES, analysis.stop)):
            boxes = analysis.boxes_at(f)
            mine = next((p for p in boxes if p.id == bid), None)
            if mine is None:
                continue
            for a in boxes:
                if a.id == bid:
                    continue
                other = analysis.tracks.get(a.id)
                if other is None or other["first"] >= b["first"]:
                    continue
                if _box_overlap(a, mine) >= HANDOVER_OVERLAP:
                    parent[root(bid)] = root(a.id)
    if not parent:
        return
    best = {}
    for tid, t in analysis.tracks.items():
        best[root(tid)] = max(best.get(root(tid), 0.0), t["peak"])
    for tid, t in analysis.tracks.items():
        t["peak"] = best.get(root(tid), t["peak"])


def _follow_back(t, at, greys, now, scale, limit, cut_at):
    """Follow a newly found face backwards through the grey pictures kept (newest last), from frame `at`,
    for at most `limit` frames and never past a scene cut. Returns {frame: box} (video pixels) or None."""
    out = {}
    x, y, w, h = t.x * scale, t.y * scale, t.w * scale, t.h * scale
    src = now
    seen_detail = detail_in(now, x, y, w, h)
    for frame, grey in reversed(greys):
        if frame >= at:
            continue
        if at - frame > limit or frame < cut_at:
            break
        moved = follow_boxes(src, grey, [(x, y, w, h)])[0]
        if moved is None:
            break
        if not still_like_face(detail_in(grey, moved[0], moved[1], w, h), seen_detail):
            break
        x, y = moved[0], moved[1]
        out[frame] = (x / scale, y / scale, t.w, t.h)
        src = grey
    return out or None


def _resize_to(img, side):
    """img shrunk so its longest side is at most side (never enlarged)."""
    h, w = img.shape[:2]
    if max(w, h) <= side:
        return img
    f = side / max(w, h)
    return cv2.resize(img, (max(1, round(w * f)), max(1, round(h * f))), interpolation=cv2.INTER_AREA)


def _frame_search(given, width, index, scales, small_every, detectors):
    """The face search of one frame (a 720 px copy, plus the sharper picture now and then for small faces).
    Returns (the 720 px copy, the faces in video pixels). The same on any thread."""
    normal = _resize_to(given, DETECT_SIDE)
    up = width / normal.shape[1]
    faces = [f.scaled(up) for f in find_in(normal, detectors, scales, START_MIN_SCORE)]
    if normal is not given and index % small_every == 0:
        up_sharp = width / given.shape[1]
        more = [f.scaled(up_sharp) for f in find_in(given, detectors, (1.0,), START_MIN_SCORE)]
        faces = merge_faces(faces + [f for f in more if f.w / up < SMALL_FACE_MAX])
    return normal, faces


def analyze_video(
    path: PathLike,
    s: Settings,
    progress: Callable[[float], None],
    stop,
    start: int = 0,
    count: int | None = None,
    seen: Callable[[int, np.ndarray, list, int], None] | None = None,
) -> Analysis | None:
    """Find and follow every face through a video (or through `count` frames from `start`). Faces are looked
    for on every s.video_step-th frame (and the last), small faces with a sharper picture every few frames,
    and every face is moved with the picture on every frame. Returns an Analysis, or None if it was stopped
    or can't be opened. `stop` is anything with an is_set() method.
    seen(frame, picture, boxes, faces): after each frame searched for faces, for showing progress: the small
    BGR picture the search used (do not change it), the boxes seen in it as (x, y, w, h, score) in video pixels,
    and how many faces have been sure enough to follow so far. It changes nothing in the result."""
    started = time.perf_counter()
    cap = open_video(path)  # (HDR: tone-mapped, as everywhere: engine/hdr.py)
    if not cap.isOpened():
        return None
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if width <= 0 or height <= 0:  # (a stream that gives no picture size: it can't be analysed, as if not opened)
        cap.release()
        return None
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    want = count if count is not None else max(total - start, 0)
    if start:
        cap.set(cv2.CAP_PROP_POS_FRAMES, start)

    step = max(1, int(s.video_step))
    follow_score = s.follow_score
    analysis = Analysis(fps, start, analysis_signature(s))
    analysis.size = (width, height)
    expected = want if want else int(fps * 60)
    analysis.scrub_every = max(1, round(fps / SCRUB_PER_SECOND), math.ceil(expected / SCRUB_MAX))
    bridge_frames = int(BRIDGE_MAX_SECONDS * fps)
    tracker = Tracker(step, max(bridge_frames - step, step), int(FOLLOW_KEEP_SECONDS * fps), follow_score)
    back_frames = max(int(BACK_SECONDS * fps), 1)
    small_every = SMALL_EVERY_BEST if step == 1 else SMALL_EVERY
    sharp_side = min(DETECT_SIDE * 2, max(width, height))
    sharp = sharp_side > DETECT_SIDE * 1.2
    detectors = Detectors()
    looker = identity.Looker()

    # Reading runs on its own thread, a few frames ahead of the work (OpenCV lets both run at once). Frames the
    # schedule searches anyway are searched for faces on SEARCH_WORKERS threads as soon as they are read; the
    # tracking below takes the answers in order (a search the tracking asks for itself is done on the spot).
    workers = SEARCH_WORKERS
    pool = ThreadPoolExecutor(workers, thread_name_prefix="face-search") if workers > 1 else None
    local = threading.local()

    def search_ahead(picture, index):
        if not hasattr(local, "detectors"):
            local.detectors = Detectors()
        return _frame_search(picture, width, index, s.scales, small_every, local.detectors)

    frames_q = queue.Queue(max(PIPELINE_FRAMES, 2 * workers))
    reader_stop = threading.Event()
    reached_end = threading.Event()  # the reader came to the end of the video
    reader_failed: list[BaseException] = []  # a frame that couldn't be read or prepared: the analysis fails, never
    # ends early as if the video were shorter (its later faces would never be found)

    def read():
        index = 0
        try:
            while not reader_stop.is_set() and (count is None or index < count):
                ok, frame = cap.read()
                if not ok:
                    reached_end.set()
                    break
                assert frame is not None  # (read() gives a picture when ok)
                side = sharp_side if sharp and index % small_every == 0 else DETECT_SIDE
                picture = _resize_to(frame, side)
                grey = cv2.cvtColor(
                    picture if side == DETECT_SIDE else _resize_to(frame, DETECT_SIDE), cv2.COLOR_BGR2GRAY
                )
                planned = pool is not None and (index % step == 0 or index == want - 1)
                try:
                    ahead = pool.submit(search_ahead, picture, index) if planned and pool is not None else None
                except RuntimeError:  # the analysis was stopped and its pool shut down just now: stop reading
                    break
                while not reader_stop.is_set():
                    try:
                        frames_q.put((index, picture, grey, ahead), timeout=0.1)
                        break
                    except queue.Full:
                        pass
                index += 1
        except BaseException as e:  # noqa: BLE001 (handed to the analysis thread, which raises it)
            reader_failed.append(e)
        finally:
            frames_q.put(None)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()

    sightings, looks, looked_at = {}, {}, {}
    followed, before, peaks = {}, {}, {}
    looked, cuts = [], []
    greys = []  # the last few grey pictures, newest last: (frame, grey)
    tiny_before = None
    cut_at = -1
    last_index = -1
    stopped = False

    def fast_face():
        return step > 1 and any(
            t.peak >= follow_score and math.hypot(t.vx, t.vy) >= FAST_SEARCH * t.w and not t.followed
            for t in tracker.tracks
        )

    try:
        while True:
            item = frames_q.get()
            if item is None:
                break
            if stop.is_set():
                stopped = True
                break
            index, given, grey, ahead = item
            looked.append(False)
            cuts.append(False)
            searched = index > last_index and (index % step == 0 or index == want - 1 or fast_face())
            grey_scale = grey.shape[1] / width
            tiny = tiny_copy(grey)
            if tiny_before is not None and is_scene_cut(tiny_before, tiny):
                tracker.cut()
                cut_at = index
                cuts[index] = True
                greys.clear()
            tiny_before = tiny
            if greys:
                tracker.advance(greys[-1][1], grey, grey_scale)
            if index % analysis.scrub_every == 0 and len(analysis.scrub) < SCRUB_MAX:
                ok, jpg = cv2.imencode(".jpg", _resize_to(given, SCRUB_SIDE), [cv2.IMWRITE_JPEG_QUALITY, 80])
                if ok:
                    analysis.scrub[start + index] = jpg.tobytes()
            if searched:
                if ahead is not None:
                    normal, faces = ahead.result()
                else:
                    normal, faces = _frame_search(given, width, index, s.scales, small_every, detectors)
                up = width / normal.shape[1]
                known = {t.id for t in tracker.tracks}
                tracks = tracker.update(faces, step if last_index < 0 else index - last_index)
                looked[index] = True
                for t in tracks:
                    if t.missed != 0:
                        continue
                    score = t.score
                    n = looks.get(t.id, 0)
                    if (
                        score >= RESCORE_FROM
                        and t.peak < RESCORE_BELOW
                        and n < RESCORE_TRIES
                        and score > looked_at.get(t.id, 0.0)
                    ):
                        looks[t.id] = n + 1
                        looked_at[t.id] = score
                        better = rescore_face(normal, Face(t.x / up, t.y / up, t.w / up, t.h / up, score))
                        if better > score:
                            score = better
                            t.peak = max(t.peak, better)
                    sightings.setdefault(t.id, []).append(
                        Sighting(index, t.x, t.y, t.w, t.h, score, t.face.marks if t.face else None)
                    )
                    peaks[t.id] = t.peak
                    if t.face is not None:
                        looker.maybe(analysis.looks, t.id, start + index, fps, given, given.shape[1] / width, t.face)
                    if t.id not in known:
                        back = _follow_back(t, index, greys, grey, grey_scale, back_frames, cut_at)
                        if back:
                            before[t.id] = back
                last_index = index
                if seen is not None:
                    # every box the tracker still holds, also a face the detector missed in this frame (missed > 0):
                    # the filmstrip redacts every box it gets (it may redact more than the final analysis, never less)
                    boxes = [(t.x, t.y, t.w, t.h, t.score) for t in tracks]
                    seen(start + index, given, boxes, sum(1 for v in peaks.values() if v >= follow_score))
            for t in tracker.tracks:
                if looked[index] and t.missed == 0:
                    continue
                if t.followed:
                    followed.setdefault(t.id, {})[index] = (t.x, t.y, t.w, t.h)
            greys.append((index, grey))
            if len(greys) > back_frames + 1:
                greys.pop(0)
            if want and (index + 1) % 5 == 0:
                progress(min((index + 1) / want, 1.0))
    finally:
        reader_stop.set()
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)
        while reader.is_alive():
            try:
                frames_q.get(timeout=0.1)
            except queue.Empty:
                pass
        if pool is not None:  # the reader has ended: wait for searches already running (none keeps on after this)
            pool.shutdown(wait=True)
        cap.release()
    if stopped or stop.is_set():
        return None
    if reader_failed:
        raise reader_failed[0]

    n = len(looked)
    placed = steady_boxes(
        place_faces(sightings, looked, fps, width, height, followed, before, peaks, cuts, follow_score),
        fps,
        width,
        height,
        cuts,
    )
    for i in range(n):
        analysis.put(start + i, placed[i], looked[i], peaks)
    analysis.stop = start + n
    analysis.complete = start == 0 and reached_end.is_set()
    # The scene cuts found (frame numbers): auto-reframe (engine/reframe.py) never glides across one. Memory only
    # (not in a project file; a reopened project keeps its reframe path, made with them)
    analysis.scene_cuts = [start + i for i, c in enumerate(cuts[:n]) if c]
    link_handovers(analysis)
    analysis.seconds = time.perf_counter() - started
    return analysis


AREAS = "areas"  # edits[AREAS]: the video's hand-drawn areas (engine/areas.py); the other keys are face numbers


def track_blurred(track_id: int, frame: int, peak: float, s: Settings, edits: dict | None) -> bool:
    """Is this face blurred in this frame?

    By default a face is blurred if its best detection reached the confidence
    cutoff. The user's edits are intervals, and the latest one covering the
    frame wins: edits = {face number: [(first frame, last frame, blurred?), ...]}
    """
    state = peak >= s.score
    for first, last, value in (edits or {}).get(track_id, []):
        if first <= frame <= last:
            state = value
    return state


def hidden_boxes(analysis: Analysis, index: int, s: Settings, edits: dict | None) -> list[Placed]:
    """The face boxes (Placed) hidden in one frame."""
    peaks = identity.group_peaks(analysis, edits)
    return [p for p in analysis.boxes_at(index) if track_blurred(p.id, index, peaks[p.id], s, edits)]


def is_plain(frame, p, scale=1.0):
    """True if the middle of box p is plain, even picture (empty background): no face can be there.
    frame: the frame as a BGR picture; scale turns video pixels into its pixels."""
    area = clamp_rect(
        int((p.x + p.w * 0.15) * scale),
        int((p.y + p.h * 0.15) * scale),
        int(p.w * 0.7 * scale),
        int(p.h * 0.7 * scale),
        frame.shape[1],
        frame.shape[0],
    )
    if area is None or area[2] < 6 or area[3] < 6:
        return False
    l, t, w, h = area
    grey = cv2.cvtColor(frame[t : t + h, l : l + w], cv2.COLOR_BGR2GRAY)
    return float(cv2.meanStdDev(grey)[1][0][0]) < PLAIN_DETAIL


def cover_faces(
    analysis: Analysis, index: int, s: Settings, edits: dict | None, frame: np.ndarray | None = None, scale: float = 1.0
) -> list[Cover]:
    """The areas to hide in one frame, in video pixels: every hidden face's steady oval. An estimated box
    over plain picture is left out (frame: the frame's BGR picture, or None for no such check). The preview,
    clips and export all use this, so what is shown is what is saved."""
    out = []
    # Each face of this analysis keeps one hardened noise pattern through the whole video (no flicker)
    noise_id = analysis.__dict__.setdefault("noise_id", secrets.token_hex(8))
    for p in hidden_boxes(analysis, index, s, edits):
        if not p.seen and frame is not None and is_plain(frame, p, scale):
            continue
        cover = cover_box(p)
        cover.noise_key = (noise_id, p.id)
        out.append(cover)
    # The areas drawn by hand (edits["areas"], engine/areas.py), on top of the faces, in video pixels
    from engine.areas import covers as area_covers

    width, height = analysis.size
    for c in area_covers((edits or {}).get(AREAS), width, height, index):
        c.noise_key = (noise_id, c.noise_key)
        out.append(c)
    return out


def boxes_for_frame(analysis: Analysis, index: int, s: Settings, edits: dict | None) -> list[np.ndarray]:
    """The face boxes hidden in one frame (the detector's boxes, not the ovals)."""
    return [p.box for p in hidden_boxes(analysis, index, s, edits)]
