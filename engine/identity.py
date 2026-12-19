"""One person, several faces. When a face is lost and found again (it turned away, went behind something, a scene
cut), the analysis follows it as a new face. Here: a few looks at each face (an SFace face feature, OpenCV Model Zoo,
worked out on this computer), suggestions of faces that may be one person, and the user's merges. No UI here.

Looks are kept in memory only (Analysis.looks), never written to a file: they describe a real face.
Merges travel in the video's face choices, so History has them: edits[SAME] =
  {"to": {face number: the face it was merged into}, "not": [[a, b], ...] faces the user said are two people}
A merged person has one switch and one lane, and the surest of its faces decides for all of them whether it is
hidden by default, so a merge only ever hides more. Faces on screen at the same time are never one person.
"""

from __future__ import annotations

import threading

import cv2
import numpy as np

from engine.common import RESOURCE_DIR

SAME = "same"  # edits[SAME]: the merges (see above)
SFACE_MODEL = str(RESOURCE_DIR / "face_recognition_sface_2021dec.onnx")
LOOK_MIN_SCORE = 0.7  # only a clear sighting gives a look
LOOK_MIN_PX = 40  # ... of a face at least this wide in the picture used
LOOKS_PER_FACE = 5
LOOK_SPACING_SECONDS = 0.5  # looks of one face are at least this far apart
# Two people this alike (cosine of their mean looks) are suggested as one. Measured on a real 45 s crowd video: people
# on screen together (surely different) reached 0.60 at most; every pair from 0.65 up was the same person.
SUGGEST_FROM = 0.65


class Looker:
    """Takes looks at faces during an analysis. Without the model (a developer copy without it) it takes none,
    and nothing is suggested."""

    def __init__(self, model=SFACE_MODEL):
        self._model = model
        self._rec = None
        self._failed = False
        self._lock = threading.Lock()

    def _recognizer(self):
        with self._lock:  # (made once, also when two threads ask at the same time)
            if self._rec is None and not self._failed:
                try:
                    self._rec = cv2.FaceRecognizerSF.create(self._model, "")
                except cv2.error:
                    self._failed = True
            return self._rec

    def look(self, picture, scale, face):
        """The look (a unit vector) at one face: face in video pixels with its five points, picture = the frame at
        `scale` times video pixels. None when the face is too small or unclear, or there is no model."""
        if face.marks is None or len(face.marks) != 10 or face.score < LOOK_MIN_SCORE or face.w * scale < LOOK_MIN_PX:
            return None  # (the model needs exactly the five points: two eyes, the nose, the mouth's corners)
        rec = self._recognizer()
        if rec is None:
            return None
        row = np.array([face.x, face.y, face.w, face.h, *face.marks, 0.0], dtype=np.float32) * np.float32(scale)
        row[14] = face.score
        try:
            with self._lock:
                v = rec.feature(rec.alignCrop(picture, row)).ravel().astype(np.float32)
        except cv2.error:  # (a face the model can't align: no look, the analysis goes on)
            return None
        n = float(np.linalg.norm(v))
        return v / n if n > 0 else None

    def maybe(self, looks, tid, frame, fps, picture, scale, face):
        """Add a look at face `tid` to looks ({tid: [(frame, vector)]}) if it has few and the last is not too
        recent."""
        mine = looks.setdefault(tid, [])
        if len(mine) >= LOOKS_PER_FACE or (mine and frame - mine[-1][0] < LOOK_SPACING_SECONDS * fps):
            return
        v = self.look(picture, scale, face)
        if v is not None:
            mine.append((frame, v))


# ---------- merges ----------


def merges(edits):
    return (edits or {}).get(SAME) or {}


def root(edits, tid):
    """The face a face was merged into (itself when it was not)."""
    to = merges(edits).get("to", {})
    seen = set()
    while tid in to and tid not in seen:
        seen.add(tid)
        tid = to[tid]
    return tid


def members(edits, tid, ids):
    """Every face of ids that is the same person as tid."""
    r = root(edits, tid)
    return [t for t in ids if root(edits, t) == r]


def group_peaks(analysis, edits):
    """{face number: the peak that decides whether it is hidden by default}: the surest of its person's faces."""
    peaks = {tid: info["peak"] for tid, info in analysis.tracks.items()}
    if not merges(edits).get("to"):
        return peaks
    best = {}
    for tid, p in peaks.items():
        r = root(edits, tid)
        best[r] = max(best.get(r, 0.0), p)
    return {tid: best[root(edits, tid)] for tid in peaks}


def frames_of(analysis):
    """{face number: set of frames it is in}."""
    out = {}
    for index, boxes in analysis.frames.items():
        for p in boxes:
            out.setdefault(p.id, set()).add(index)
    return out


def together(analysis, edits, a, b, frames=None):
    """Are the people of faces a and b on screen at the same time (so they are two people)?"""
    frames = frames or frames_of(analysis)
    ids = list(analysis.tracks)
    fa = set().union(*(frames.get(t, set()) for t in members(edits, a, ids)))
    fb = set().union(*(frames.get(t, set()) for t in members(edits, b, ids)))
    return bool(fa & fb)


def merge(edits, a, b):
    """Merge the person of face b into the person of face a. Returns False when they are on screen together
    (checked by the caller) or already one person."""
    ra, rb = root(edits, a), root(edits, b)
    if ra == rb:
        return False
    same = edits.setdefault(SAME, {"to": {}, "not": []})
    same.setdefault("to", {})[rb] = ra
    return True


def separate(edits, tid, ids):
    """Make every face of this person its own person again."""
    to = merges(edits).get("to", {})
    for t in members(edits, tid, ids):
        to.pop(t, None)


def keep_apart(edits, a, b):
    """The user said faces a and b are two people: never suggest them again."""
    same = edits.setdefault(SAME, {"to": {}, "not": []})
    same.setdefault("not", []).append(sorted((root(edits, a), root(edits, b))))


def suggestions(analysis, edits, ids):
    """People that may be one person, grouped: [(first person, [(other person, how alike 0..1), ...])], people by
    their first face, the biggest group first. Each person is linked to the earlier person it looks most like, and
    linked people make a group (so a person split by many scene cuts is one suggestion, not dozens). Never two
    people on screen at the same time, and never two the user kept apart."""
    looks = getattr(analysis, "looks", None) or {}
    if not looks:
        return []
    frames = frames_of(analysis)
    people = {}
    for t in ids:
        people.setdefault(root(edits, t), []).append(t)
    apart = {tuple(sorted(p)) for p in merges(edits).get("not", [])}
    info = {}
    for r, faces in people.items():
        vs = [v for t in faces for _, v in looks.get(t, [])]
        if not vs:
            continue
        mean = np.mean(vs, axis=0)
        n = float(np.linalg.norm(mean))
        if n == 0:
            continue
        first = min(analysis.tracks[t]["first"] for t in faces)
        seen = set().union(*(frames.get(t, set()) for t in faces))
        info[r] = (first, mean / n, seen, faces)

    def kept_apart(a, b):
        return any(tuple(sorted((x, y))) in apart for x in info[a][3] for y in info[b][3])

    order = sorted(info, key=lambda r: info[r][0])
    link = {}
    for i, b in enumerate(order):
        best, best_alike = None, SUGGEST_FROM
        for a in order[:i]:
            if info[a][2] & info[b][2] or kept_apart(a, b):
                continue
            alike = float(info[a][1] @ info[b][1])
            if alike >= best_alike:
                best, best_alike = a, alike
        if best is not None:
            link[b] = best

    def top(r):
        while r in link:
            r = link[r]
        return r

    groups = {}
    for b in link:
        groups.setdefault(top(b), []).append(b)
    out = []
    for a, others in groups.items():
        ranked = sorted(((b, float(info[a][1] @ info[b][1])) for b in others), key=lambda x: -x[1])
        taken, seen = [], set(info[a][2])
        for b, alike in ranked:  # never two people of one group on screen together, nor two the user kept apart
            if not (seen & info[b][2]) and not any(kept_apart(x, b) for x in (a, *(c for c, _ in taken))):
                taken.append((b, alike))
                seen |= info[b][2]
        if taken:
            out.append((a, taken))
    return sorted(out, key=lambda g: (-len(g[1]), info[g[0]][0]))
