"""Face-aware auto-reframe (1.3 Part B, item 6): a crop narrower (or shorter) than the video, e.g. 9:16, 1:1 or 4:5 of
a 16:9 video, follows the main people, frame by frame.

1. Aim: in each frame, the centre of the faces there, weighted by how big each face is and how long its person is
   in the video (the main people count most). A frame with no face holds the aim of the frames around it.
2. Two-way smoothing (engine/tracking._gaussian, past and future alike, as the steady ovals): no jitter, and the
   box starts moving a little BEFORE a person walks, as a camera operator would. Never across a scene cut.
3. Corrections: dragging the box at a frame stores that place there (crop["keys"]); from that frame to the next
   correction or scene cut the automatic path is moved by the same amount.
4. The box stays inside the picture.

The path is stored in the crop (crop["path"]: one [x, y] per frame, parts of the picture), so preview, playback and
export use the very same boxes. Redaction is done on the whole frame before the cut (engine/render.py), so a face at
the box's edge stays redacted where it shows."""

from __future__ import annotations

import numpy as np

from engine.tracking import _gaussian

SMOOTH_SECONDS = 0.7  # the camera's smoothing (Gaussian sigma)
AUTO_ASPECTS = ("9:16", "1:1", "4:5")  # the shapes the prompt names (any narrower box works the same)


def available(crop: dict | None, width: int, height: int) -> bool:
    """Reframe makes sense when the box is narrower or shorter than the picture and not turned."""
    return bool(crop) and abs(crop.get("rotation", 0.0)) < 1e-6 and (crop["w"] < 0.999 or crop["h"] < 0.999)


def centre_at(crop: dict, index: int) -> tuple[float, float]:
    path = crop.get("path") or []
    if not path:
        return crop["x"], crop["y"]
    i = max(0, min(len(path) - 1, int(index) - int(crop.get("path_start", 0))))
    return float(path[i][0]), float(path[i][1])


def make_path(analysis, crop: dict, width: int, height: int, total: int, keys: dict | None = None) -> list:
    """The box's centre in every frame [[x, y], ...] (parts of the picture), from frame 0 to total - 1."""
    n = max(1, int(total))
    if width <= 0 or height <= 0:  # no picture to aim at: the box holds its place
        return [[round(float(crop["x"]), 5), round(float(crop["y"]), 5)] for _ in range(n)]
    half_w, half_h = crop["w"] / 2, crop["h"] / 2
    tx, ty, wt = np.full(n, crop["x"]), np.full(n, crop["y"]), np.zeros(n)
    tracks = getattr(analysis, "tracks", {}) or {}
    length = {t: max(1, v.get("last", 0) - v.get("first", 0) + 1) for t, v in tracks.items()}
    for i in range(n):
        faces = analysis.boxes_at(i) if analysis is not None else []
        if not faces:
            continue
        sx = sy = sw = 0.0
        main, main_w = None, -1.0
        for p in faces:
            weight = (p.w * p.h) * length.get(p.id, 1)
            sx += (p.x + p.w / 2) * weight
            sy += (p.y + p.h / 2) * weight
            sw += weight
            if weight > main_w:
                main, main_w = p, weight
        if sw > 0:
            assert main is not None  # (sw > 0: there is at least one face, so main was set)
            cx, cy = sx / sw / width, sy / sw / height
            # When everyone does not fit, the main person does: wholly inside, with a little room
            mx, my = (main.x + main.w / 2) / width, (main.y + main.h / 2) / height
            room_x = max(0.0, half_w - main.w / width * 0.75)
            room_y = max(0.0, half_h - main.h / height * 0.75)
            cx = min(max(cx, mx - room_x), mx + room_x)
            cy = min(max(cy, my - room_y), my + room_y)
            tx[i], ty[i], wt[i] = cx, cy, 1.0
    # Frames with no face hold the nearest aim (before, else after)
    known = np.flatnonzero(wt > 0)
    if len(known):
        idx = np.searchsorted(known, np.arange(n), side="right") - 1
        idx = np.where(idx < 0, 0, idx)
        tx, ty = tx[known[idx]], ty[known[idx]]
    # Two-way smoothing, scene by scene
    fps = float(getattr(analysis, "fps", 30.0) or 30.0)
    sigma = max(1.0, SMOOTH_SECONDS * fps)
    bounds = [0] + sorted(c for c in getattr(analysis, "scene_cuts", []) or [] if 0 < c < n) + [n]
    ox, oy = tx.copy(), ty.copy()
    for a, b in zip(bounds[:-1], bounds[1:], strict=False):
        if b > a:
            ox[a:b] = _gaussian(list(tx[a:b]), [1.0] * (b - a), sigma)
            oy[a:b] = _gaussian(list(ty[a:b]), [1.0] * (b - a), sigma)
    # Corrections: from a key to the next key or scene cut, the path moved by the key's offset
    for f in sorted(int(k) for k in (keys or {})):
        if not 0 <= f < n:
            continue
        key = (keys or {}).get(f) or (keys or {}).get(str(f))
        assert key is not None  # (f is a key: one of the two lookups finds it)
        kx, ky = key
        dx, dy = kx - ox[f], ky - oy[f]
        nexts = [int(k) for k in (keys or {}) if int(k) > f] + [c for c in bounds if c > f]
        end = min(nexts) if nexts else n
        ox[f:end] += dx
        oy[f:end] += dy
    # The centre stays inside the picture; a box wider (or taller) than the picture is centred (no inverted limits)
    ox = np.clip(ox, min(half_w, 0.5), max(1 - half_w, 0.5))
    oy = np.clip(oy, min(half_h, 0.5), max(1 - half_h, 0.5))
    return [[round(float(x), 5), round(float(y), 5)] for x, y in zip(ox, oy, strict=True)]
