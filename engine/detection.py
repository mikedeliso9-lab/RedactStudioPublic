"""Finding faces in photos (OpenCV YuNet, searched at several sizes) and deciding which are hidden."""

from __future__ import annotations

from collections.abc import Sequence

import cv2
import numpy as np

from engine.common import MODEL, Settings


def make_detector(s: Settings, floor: float | None = None) -> cv2.FaceDetectorYN:
    """floor is the lowest score to report. By default it follows the settings."""
    detector = cv2.FaceDetectorYN.create(MODEL, "", (320, 320))
    lowest = min(s.score, s.follow_score) if floor is None else min(floor, s.follow_score)
    detector.setScoreThreshold(lowest)
    return detector


def iou(a: Sequence[float], b: Sequence[float]) -> float:
    """How much two boxes overlap (0 = not at all, 1 = identical)."""
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2 = min(a[0] + a[2], b[0] + b[2])
    iy2 = min(a[1] + a[3], b[1] + b[3])
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 0 else 0


def detect_faces(img: np.ndarray, detector: cv2.FaceDetectorYN, s: Settings) -> np.ndarray:
    """Search the image at each size in s.scales and merge the results.

    Returns an array with one row per face: [x, y, w, h, score], in the
    original image's pixel coordinates.
    """
    h, w = img.shape[:2]
    found = []
    for scale in s.scales:
        if int(w * scale) < 16 or int(h * scale) < 16:
            continue  # too small to hold a face (and a tiny photo would shrink to nothing)
        if scale == 1.0:
            resized = img
        else:
            method = cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
            resized = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=method)
        rh, rw = resized.shape[:2]
        detector.setInputSize((rw, rh))
        _, faces = detector.detect(resized)
        if faces is None:
            continue
        for f in faces:
            found.append(np.append(f[:4] / scale, f[-1]))

    # The same face is often found at several sizes, so keep only the best of each
    found.sort(key=lambda b: -b[4])
    kept = []
    for box in found:
        if all(iou(box, k) < 0.4 for k in kept):
            kept.append(box)
    return np.array(kept) if kept else np.empty((0, 5))


# ---------- photos ----------


def faces_to_blur(candidates: np.ndarray, s: Settings, override: dict | None = None) -> list[np.ndarray]:
    """Decide which faces in a photo get blurred.

    candidates: rows of [x, y, w, h, score]
    override: the user's choices for this photo:
              {"on": [boxes], "off": [boxes], "manual": [boxes]}

    A face is blurred if its score passes the cutoff, unless the user switched
    it off. Faces the user switched on are blurred even if the score is too low.
    Manual boxes are ones the user drew by hand where no face was found.
    """
    off = override.get("off", []) if override else []
    on = override.get("on", []) if override else []
    manual = override.get("manual", []) if override else []
    boxes = []
    for f in candidates:
        if f[4] >= s.score and not any(iou(f, b) > 0.3 for b in off):
            boxes.append(np.asarray(f[:4], dtype=float))
    for b in list(on) + list(manual):
        boxes.append(np.asarray(b[:4], dtype=float))
    return boxes
