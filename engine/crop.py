"""Crop and aspect (1.3 Part B, item 5) and the face-aware reframe that moves it (item 6).

A crop is part of the project model (Doc.crop, engine/project.py "edit"):

    crop = None                                    the whole picture
    crop = {"x", "y", "w", "h",                    the crop box: centre and size as parts of the picture (as areas)
            "rotation",                            degrees (the box turned on the picture: straightens the result)
            "aspect": "free" | "16:9" | "9:16" | "1:1" | "4:5",
            "auto": bool, "keys": {...}}           videos: reframe (item 6, engine/reframe.py)

The picture is redacted FIRST, on the whole frame, and then cut out (render.render with Scene.crop): a face cut in
half by the crop's edge keeps its redaction on the part that shows, so a crop never shows a hidden face. The
captions are drawn after the cut, for the cropped picture's shape. The export's size is the crop's size."""

from __future__ import annotations

import math

import cv2
import numpy as np

ASPECTS = {"16:9": 16 / 9, "9:16": 9 / 16, "1:1": 1.0, "4:5": 4 / 5}


def default(aspect: str, width: int, height: int) -> dict:
    """The largest box of this aspect in the middle of the picture (free: the whole picture)."""
    r = ASPECTS.get(aspect)
    if r is None or width <= 0 or height <= 0:  # (no picture to fit a box of this shape in: the whole picture)
        return {"x": 0.5, "y": 0.5, "w": 1.0, "h": 1.0, "rotation": 0.0, "aspect": "free"}
    if width / height > r:  # the picture is wider: full height
        w, h = height * r / width, 1.0
    else:
        w, h = 1.0, width / r / height
    return {"x": 0.5, "y": 0.5, "w": w, "h": h, "rotation": 0.0, "aspect": aspect}


def is_set(crop: dict | None) -> bool:
    if not crop:
        return False
    return not (
        abs(crop.get("w", 1) - 1) < 1e-6
        and abs(crop.get("h", 1) - 1) < 1e-6
        and abs(crop.get("x", 0.5) - 0.5) < 1e-6
        and abs(crop.get("y", 0.5) - 0.5) < 1e-6
        and abs(crop.get("rotation", 0)) < 1e-6
    )


def box_at(crop: dict, index: int | None = None) -> tuple[float, float, float, float, float]:
    """(cx, cy, w, h, rotation) as parts of the picture at this frame (reframe moves the centre over time)."""
    cx, cy = crop["x"], crop["y"]
    if index is not None and crop.get("auto") and crop.get("path"):
        from engine.reframe import centre_at

        cx, cy = centre_at(crop, index)
    return cx, cy, crop["w"], crop["h"], float(crop.get("rotation", 0.0))


def out_size(crop: dict, width: int, height: int, even: bool = True) -> tuple[int, int]:
    """The saved picture's size in pixels (even numbers for videos)."""
    w = max(16, int(round(crop["w"] * width)))
    h = max(16, int(round(crop["h"] * height)))
    if even:
        w, h = w - w % 2, h - h % 2
    return w, h


def corners(cx, cy, w, h, deg, width, height):
    """The four corners of the box in pixels."""
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    hw, hh = w * width / 2, h * height / 2
    px, py = cx * width, cy * height
    return [(px + dx * c - dy * s, py + dx * s + dy * c) for dx, dy in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh))]


def contain(crop: dict, width: int, height: int) -> dict:
    """The same box moved (then made smaller, keeping its shape) until it is wholly inside the picture: a crop never
    shows anything outside the frame."""
    c = dict(crop)
    if width <= 0 or height <= 0:  # no picture to stay inside
        return c
    for _ in range(40):
        pts = corners(c["x"], c["y"], c["w"], c["h"], c.get("rotation", 0.0), width, height)
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        dx = (-min(xs) if min(xs) < 0 else 0) + (width - max(xs) if max(xs) > width else 0)
        dy = (-min(ys) if min(ys) < 0 else 0) + (height - max(ys) if max(ys) > height else 0)
        if max(xs) - min(xs) > width + 0.5 or max(ys) - min(ys) > height + 0.5:
            # (a side of 0 has nothing to shrink to: it does not limit the shrink)
            span_x, span_y = max(xs) - min(xs), max(ys) - min(ys)
            k = min(width / span_x if span_x > 0 else math.inf, height / span_y if span_y > 0 else math.inf) * 0.999
            c["w"], c["h"] = c["w"] * k, c["h"] * k
            continue
        if abs(dx) < 0.01 and abs(dy) < 0.01:
            break
        c["x"] += dx / width
        c["y"] += dy / height
    return c


def matrix(box, width: int, height: int, ow: int, oh: int, scale: float = 1.0) -> np.ndarray:
    """The affine map from the OUTPUT picture (ow x oh, at `scale` of the saved size) to the source frame (its
    pixels at `scale` too): for cv2.warpAffine with WARP_INVERSE_MAP."""
    cx, cy, w, h, deg = box
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    kx, ky = w * width / ow, h * height / oh  # source pixels per output pixel (1 unless the size was rounded)
    px, py = cx * width * scale, cy * height * scale
    return np.array(
        [[c * kx, -s * ky, px - (c * kx * ow - s * ky * oh) * scale / 2],
         [s * kx, c * ky, py - (s * kx * ow + c * ky * oh) * scale / 2]],
        np.float64,
    )  # fmt: skip


def cut(picture: np.ndarray, crop: dict, index: int | None, width: int, height: int, scale: float = 1.0):
    """The cropped picture (picture is the frame at `scale` of width x height)."""
    box = box_at(crop, index)
    ow, oh = out_size(crop, width, height)
    sw, sh = max(1, int(round(ow * scale))), max(1, int(round(oh * scale)))
    m = matrix(box, width, height, ow, oh, 1.0)
    # (scale the map: output pixels at `scale`, source pixels at `scale`)
    m = m.copy()
    m[:, 2] *= scale
    return cv2.warpAffine(picture, m, (sw, sh), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                          borderMode=cv2.BORDER_REPLICATE)  # fmt: skip


def cover_in_crop(cover, crop: dict, index: int | None, width: int, height: int):
    """A Cover (full-size source pixels) moved into the cropped picture's pixels (full saved size)."""
    from dataclasses import replace

    cx, cy, w, h, deg = box_at(crop, index)
    ow, oh = out_size(crop, width, height)
    a = math.radians(-deg)
    c, s = math.cos(a), math.sin(a)
    kx = ow / (w * width) if w * width > 0 else 1.0  # (a box of no size: the cover keeps its size)
    ky = oh / (h * height) if h * height > 0 else 1.0
    mx, my = cover.x + cover.w / 2 - cx * width, cover.y + cover.h / 2 - cy * height
    ux, uy = (mx * c - my * s) * kx + ow / 2, (mx * s + my * c) * ky + oh / 2
    nw, nh = cover.w * kx, cover.h * ky
    return replace(cover, x=ux - nw / 2, y=uy - nh / 2, w=nw, h=nh, angle=cover.angle - deg)
