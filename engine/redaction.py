"""Hiding faces: a port of the Android app's Hider. Each face is hidden on its own, at its own size."""

from __future__ import annotations

import math
import secrets
import threading
from collections import OrderedDict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace

import cv2
import numpy as np

from engine.common import OPAQUE_STYLES, SOLID_COLOR, Settings

# ---------- hiding faces (a port of the Android app's Hider, MainActivity.kt) ----------

BLUR_MIN = 0.15  # the weakest Blur strength that still makes a face unrecognizable...
BLOCK_MIN = 0.25  # ...and the smallest Pixelate block size
STRENGTH_MAX = 0.5
SOLID_EDGE = 0.25  # Solid's (and Sticker's) soft edge, as a share of Blur's and Pixelate's
OWN_SETTINGS = ("style", "hardened", "blur", "feather", "sticker")  # what an area's own style may set


@dataclass
class Cover:
    """One area to hide: a face box (its oval is 0.65 x 0.75 of the box, times Coverage),
    tilted by angle degrees. strength_width is the face width the blur strength, block
    size and soft edge are measured from (0 = the box's own width). exact: a hand-drawn
    area, which covers exactly its oval (Coverage doesn't change it). noise_key: the same key in every frame of a
    video (one face of one analysis) gives that face ONE hardened noise pattern that moves with it, so it doesn't
    flicker; None (photos) = fresh noise."""

    x: float
    y: float
    w: float
    h: float
    angle: float = 0.0
    strength_width: float = 0.0
    exact: bool = False
    noise_key: object = None
    # A redaction area (engine/areas.py): "oval" fills its box exactly, "rect" is the box itself with corners
    # rounded by `corner` (a part of its shorter side, 0-0.5). "face": the face oval (0.65 x 0.75 of the box).
    shape: str = "face"
    corner: float = 0.0
    settings: dict | None = None  # the area's own style (style, hardened, blur, feather), or None: the shared one

    def scaled(self, f):
        return Cover(
            self.x * f,
            self.y * f,
            self.w * f,
            self.h * f,
            self.angle,
            self.strength_width * f,
            self.exact,
            self.noise_key,
            self.shape,
            self.corner,
            self.settings,
        )


def as_cover(box: Cover | Sequence[float]) -> Cover:
    """A Cover from a Cover or from a plain box (x, y, w, h, ...)."""
    if isinstance(box, Cover):
        return box
    x, y, w, h = [float(v) for v in np.asarray(box[:4])]
    return Cover(x, y, w, h)


def strength_range(style: str) -> tuple[float, float]:
    return (BLOCK_MIN if style == "pixelate" else BLUR_MIN), STRENGTH_MAX


def placeable(f: Cover) -> Cover | None:
    """The cover as it is drawn, or None for one smaller than a pixel. A turn that is not a real number (NaN,
    infinity) is drawn upright: the face is still covered. A box that is not real numbers can't be placed: an
    error, never a face left out without a word."""
    if not all(math.isfinite(v) for v in (f.x, f.y, f.w, f.h)):
        raise ValueError("a redaction's box is not a real number")
    if f.w < 1 or f.h < 1:
        return None
    return f if math.isfinite(f.angle) else replace(f, angle=0.0)


def _finite(value: float, default: float) -> float:
    return float(value) if math.isfinite(value) else default


def hide_sizes(face_width: float, s: Settings) -> tuple[float, float, int]:
    """How strongly one face is hidden, from that face's OWN width: (edge sigma, blur sigma, block size).
    A strength below the style's minimum (an older saved setting) is raised to it. A setting that is not a real
    number (NaN, infinity: a damaged file) is the default setting; a width that isn't, 1 pixel."""
    low, high = strength_range(s.style)
    strength = min(max(_finite(s.blur, Settings.blur), low), high)
    feather = _finite(s.feather, Settings.feather)
    face_width = face_width if math.isfinite(face_width) and face_width > 0 else 1.0
    edge = max(face_width * feather * (SOLID_EDGE if s.style in OPAQUE_STYLES else 1.0), 1.0)
    blur = max(face_width * strength, 3.0) if s.style == "blur" else 0.0
    block = max(int(face_width * strength * 0.55), 3)
    return edge, blur, block


def radii(f: Cover, coverage: float) -> tuple[float, float]:
    """The shape's half width and half height before it is turned: a face's oval is 0.65 x 0.75 of its box (times
    Coverage, unless drawn by hand); an area's oval and rectangle are its box exactly."""
    if f.shape in ("oval", "rect"):
        return f.w / 2, f.h / 2
    cov = 1.0 if f.exact else coverage
    return f.w * 0.65 * cov, f.h * 0.75 * cov


def oval_reach(f: Cover, coverage: float) -> tuple[float, float]:
    """How far a face's oval (or an area's shape) reaches from its middle, sideways and up/down, once turned."""
    ax, ay = radii(f, coverage)
    if f.angle == 0:
        return ax, ay
    r = math.radians(f.angle)
    c, s = math.cos(r), math.sin(r)
    if f.shape == "rect":  # a turned rectangle reaches as far as its corners
        return abs(ax * c) + abs(ay * s), abs(ax * s) + abs(ay * c)
    return math.sqrt(ax * ax * c * c + ay * ay * s * s), math.sqrt(ax * ax * s * s + ay * ay * c * c)


def rect_outline(ax, ay, corner_r, angle, cx, cy, steps=8):
    """The points of a (rounded) rectangle of half sizes ax, ay, turned by angle degrees around (cx, cy)."""
    corner_r = max(0.0, min(corner_r, ax, ay))
    pts = []
    if corner_r < 0.5:
        pts = [(-ax, -ay), (ax, -ay), (ax, ay), (-ax, ay)]
    else:
        for qx, qy, start in ((ax, -ay, -90), (ax, ay, 0), (-ax, ay, 90), (-ax, -ay, 180)):
            ox, oy = qx - math.copysign(corner_r, qx), qy - math.copysign(corner_r, qy)
            for i in range(steps + 1):
                t = math.radians(start + 90 * i / steps)
                pts.append((ox + corner_r * math.cos(t), oy + corner_r * math.sin(t)))
    r = math.radians(angle)
    c, s = math.cos(r), math.sin(r)
    return [(cx + x * c - y * s, cy + x * s + y * c) for x, y in pts]


def draw_oval(mask, f, coverage, left, top, inset=0.0):
    """Draw a face's filled oval (value 1) into mask, whose top-left is (left, top) in the picture:
    tilted, placed to 1/16 of a pixel."""
    k = 16.0
    ax, ay = radii(f, coverage)
    if f.shape == "rect":
        inner_ax, inner_ay = max(ax - inset, 0.5), max(ay - inset, 0.5)
        corner_r = max(0.0, f.corner * 2 * min(ax, ay) - inset)
        pts = rect_outline(inner_ax, inner_ay, corner_r, f.angle, f.x + f.w / 2 - left, f.y + f.h / 2 - top)
        poly = np.array([[int(round(x * k)), int(round(y * k))] for x, y in pts], np.int32)
        cv2.fillPoly(mask, [poly], 1.0, cv2.LINE_8, 4)
        return
    cv2.ellipse(
        mask,
        (int(round((f.x + f.w / 2 - left) * k)), int(round((f.y + f.h / 2 - top) * k))),
        (int(round(max(ax - inset, 0.5) * k)), int(round(max(ay - inset, 0.5) * k))),
        float(f.angle),
        0,
        360,
        1.0,
        -1,
        cv2.LINE_8,
        4,
    )


def soft_oval(mask, f, coverage, left, top, edge):
    """Add a face's mask (0 to 1) into mask, with its soft edge INSIDE the oval: fully covered up to
    about edge x 2 inside the line, fading to nothing AT the line, nothing outside. So the oval drawn
    is exactly the area covered. The edge is at most half the oval's smaller radius."""
    ax, ay = radii(f, coverage)
    band = min(2 * edge, 0.5 * min(ax, ay))
    sigma = band / 4
    reach_x, reach_y = oval_reach(f, coverage)
    margin = int(math.ceil(4 * sigma)) + 2  # OpenCV's kernel reaches 4 sigma for float pictures
    cx, cy = f.x + f.w / 2 - left, f.y + f.h / 2 - top
    if cx + reach_x < -2 or cy + reach_y < -2 or cx - reach_x > mask.shape[1] + 2 or cy - reach_y > mask.shape[0] + 2:
        return  # wholly outside this mask: nothing to add (OpenCV can't even take such far-off numbers)
    x0, y0 = int(cx - reach_x) - margin, int(cy - reach_y) - margin
    x1, y1 = int(math.ceil(cx + reach_x)) + margin + 1, int(math.ceil(cy + reach_y)) + margin + 1
    if band < 1.0 or x0 < 0 or y0 < 0 or x1 > mask.shape[1] or y1 > mask.shape[0]:
        # A hard edge, or an oval running off the picture (OpenCV trims those slightly differently in a smaller
        # area): the whole mask is worked on
        x0, y0, x1, y1 = 0, 0, mask.shape[1], mask.shape[0]
    # Otherwise only the oval and the softening's reach around it are worked on: everything further out is 0
    # either way, so the result is the same as working on the whole mask, several times faster.
    one = np.zeros((y1 - y0, x1 - x0), np.float32)
    if band < 1.0:
        draw_oval(one, f, coverage, left, top)
        np.maximum(mask, one, out=mask)
        return
    # The middle, a little smaller, softened: about 1 at band inside the line, about 0 at the line...
    draw_oval(one, f, coverage, left + x0, top + y0, inset=band / 2)
    one = cv2.GaussianBlur(one, (0, 0), sigma)
    # ...and cut off exactly at the line
    hard = np.zeros(one.shape, np.float32)
    draw_oval(hard, f, coverage, left + x0, top + y0)
    part = mask[y0:y1, x0:x1]
    np.maximum(part, one * hard, out=part)


def pixel_blocks(img, clip, ax, ay, block):
    """Pixelate blocks for the area clip (x, y, w, h) of img, on a grid anchored at (ax, ay) (the face's
    middle), so the blocks move with the face. Blocks past the picture's edge use its edge pixels."""
    cx, cy, cw, ch = clip

    def up(d):
        return 0 if d <= 0 else (d + block - 1) // block

    l = ax - up(ax - cx) * block
    t = ay - up(ay - cy) * block
    r = ax + up(cx + cw - ax) * block
    b = ay + up(cy + ch - ay) * block
    il, it_, ir, ib = max(l, 0), max(t, 0), min(r, img.shape[1]), min(b, img.shape[0])
    padded = cv2.copyMakeBorder(img[it_:ib, il:ir], it_ - t, b - ib, il - l, r - ir, cv2.BORDER_REPLICATE)
    small = _resize(padded, (max(1, (r - l) // block), max(1, (b - t) // block)), cv2.INTER_AREA)
    big = _resize(small, (padded.shape[1], padded.shape[0]), cv2.INTER_NEAREST)
    return big[cy - t : cy - t + ch, cx - l : cx - l + cw].copy()


def pixelate(img, block):
    """Shrink the image so each block becomes one pixel, then enlarge it with hard edges."""
    h, w = img.shape[:2]
    small = cv2.resize(img, (max(1, w // block), max(1, h // block)), interpolation=cv2.INTER_AREA)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)


def blur_faces(img: np.ndarray, boxes: Iterable[Cover | Sequence[float]], s: Settings) -> np.ndarray:
    """A copy of img with each face in boxes hidden by an oval patch, in the style s.style.
    Each face (and each hand-drawn area) is hidden on its own, with the blur, block size and soft
    edge measured from ITS OWN width, so a big face among small ones is hidden as strongly as when
    it is alone. Only the area around each face is worked on. boxes: Covers or (x, y, w, h, ...)."""
    out = img.copy()
    for box in boxes:
        hide_one(out, as_cover(box), s)
    return out


FAST_BLUR_SIGMA = 4.0  # a stronger blur is worked out on a picture shrunk until its blur is this size

# The GPU back end (engine/render.py set_backend): None = the CPU. Else a function (op, picture, ...) that does a heavy
# step (a "resize" or a "blur") on the graphics card with the same OpenCV function. Only the redacted pixels' values
# can change with it, never where the redaction is (the mask is always made here, on the CPU).
ACCEL = None
ACCEL_MIN_PIXELS = 64 * 64  # smaller pictures always stay on the CPU (sending them costs more)
THREAD = threading.local()  # THREAD.accel: this thread only (engine/render.py measure), never the app's renders


def accel():
    """The back end for this thread: its own (while measuring), else the app's."""
    return getattr(THREAD, "accel", ACCEL)


def _resize(img, dsize, interpolation):
    gpu = accel()
    if gpu is not None and img.shape[0] * img.shape[1] >= ACCEL_MIN_PIXELS:
        return gpu("resize", img, dsize, None, interpolation)
    return cv2.resize(img, dsize, interpolation=interpolation)


def _gauss(img, sigma):
    gpu = accel()
    if gpu is not None and img.shape[0] * img.shape[1] >= ACCEL_MIN_PIXELS:
        return gpu("blur", img, sigma)
    return cv2.GaussianBlur(img, (0, 0), sigma)


HARDEN_NOISE = 40.0  # Hardened: random noise added (standard deviation, 0-255 levels) to the shrunk face...
HARDEN_SHRINK = 0.5  # ...shrunk to this many pixels per blur sigma (Blur), or to its blocks (Pixelate)
HARDEN_BLOCK_NOISE = 14.0  # Pixelate: each block's colour changes this much at random (standard deviation)
HARDEN_RNG = None  # tests only: a numpy Generator for repeatable noise; None = fresh random noise


def _harden_rng():
    if HARDEN_RNG is not None:
        return HARDEN_RNG
    return np.random.default_rng(secrets.randbits(128))


NOISE_PATTERNS: OrderedDict = OrderedDict()  # noise_key -> (Blur pattern, Pixelate pattern); memory only, never saved
PATTERNS_KEPT = 512  # the patterns of the faces drawn last (about 75 MB); an older face gets a new one if it comes back
_PATTERNS_LOCK = threading.Lock()  # playback redacts frames on several threads: one pattern per face
PATTERN_SIDE = 96


def _noise(shape, sd, key, which):
    """Random noise of this shape (h, w, channels), standard deviation sd. Without a key: new every time. With a key:
    that face's own pattern (made once, from fresh randomness), stretched to this size, so in a video it stays the
    same and moves with the face: no flicker, and it can't be averaged away over many frames."""
    if key is None:
        return _harden_rng().normal(0.0, sd, shape).astype(np.float32)
    with _PATTERNS_LOCK:  # two threads drawing the same new face must not make two patterns (it would flicker)
        pattern = NOISE_PATTERNS.get(key)
        if pattern is not None:
            NOISE_PATTERNS.move_to_end(key)  # drawn now: the last to be forgotten
        else:
            while len(NOISE_PATTERNS) >= PATTERNS_KEPT:  # forget the face drawn longest ago, one at a time
                NOISE_PATTERNS.popitem(last=False)
            rng = _harden_rng()
            pattern = (
                rng.standard_normal((PATTERN_SIDE, PATTERN_SIDE, 3)).astype(np.float32),
                rng.standard_normal((PATTERN_SIDE, PATTERN_SIDE)).astype(np.float32),
            )
            NOISE_PATTERNS[key] = pattern
    out = cv2.resize(pattern[which], (shape[1], shape[0]), interpolation=cv2.INTER_NEAREST)
    if out.ndim == 2:
        out = out[..., None]
    return np.broadcast_to(out, shape) * np.float32(sd)


def harden(part: np.ndarray, shrink: float, key=None) -> np.ndarray:
    """Hardened redaction: the area is shrunk `shrink` times (its fine detail is gone, not just softened) and strong
    random noise is added, before it is blurred or pixelated. What is left can't be sharpened back into the face:
    the noise is random and isn't saved anywhere (key: see _noise). Returns a picture of the same size."""
    h, w = part.shape[:2]
    shrink = max(shrink, 2.0)
    small = _resize(part, (max(1, round(w / shrink)), max(1, round(h / shrink))), cv2.INTER_AREA)
    noisy = small.astype(np.float32) + _noise(small.shape, HARDEN_NOISE, key, 0)
    small = np.clip(noisy, 0, 255).astype(np.uint8)
    return _resize(small, (w, h), cv2.INTER_LINEAR)


def harden_blocks(blocks, block, ax, ay, key=None):
    """Hardened Pixelate: each block's colour gets its own random change, so the blocks can't be matched exactly
    against a guessed face (noise added to the pixels first would just average away inside each block). The grid
    stays anchored at (ax, ay), the face's middle, like pixel_blocks."""
    h, w = blocks.shape[:2]
    ox, oy = ax % block, ay % block
    gw, gh = (w + ox + block - 1) // block + 1, (h + oy + block - 1) // block + 1
    jitter = np.ascontiguousarray(_noise((gh, gw, 1), HARDEN_BLOCK_NOISE, key, 1))
    big = cv2.resize(jitter, (gw * block, gh * block), interpolation=cv2.INTER_NEAREST)
    if big.ndim == 2:
        big = big[..., None]
    start_x, start_y = (block - ox) % block, (block - oy) % block
    grid = big[start_y : start_y + h, start_x : start_x + w]
    return np.clip(blocks.astype(np.float32) + grid, 0, 255).astype(np.uint8)


def strong_blur(img: np.ndarray, sigma: float) -> np.ndarray:
    """A Gaussian blur of the given strength. A large one (a face blurred at its own size is often 30-150
    px) is made on a shrunk copy and enlarged again: the same look, about 50 times faster than blurring
    every pixel with a huge kernel. Never weaker: shrinking and enlarging only blur a little more."""
    h, w = img.shape[:2]
    if sigma <= FAST_BLUR_SIGMA * 2 or min(w, h) < 16:
        return _gauss(img, sigma)
    k = sigma / FAST_BLUR_SIGMA
    small = _resize(img, (max(1, round(w / k)), max(1, round(h / k))), cv2.INTER_AREA)
    small = _gauss(small, FAST_BLUR_SIGMA)
    return _resize(small, (w, h), cv2.INTER_CUBIC)


def hide_one(img: np.ndarray, f: Cover, s: Settings) -> None:
    """Hide one face (or area) in img (a BGR image), changing img itself. An area with its own style uses it."""
    placed = placeable(f)
    if placed is None:
        return
    f = placed
    if f.settings:
        s = replace(s, **{k: v for k, v in f.settings.items() if k in OWN_SETTINGS})
    coverage = s.coverage
    edge, blur, block = hide_sizes(f.strength_width if f.strength_width > 0 else f.w, s)
    pad = 3 * edge + 3 * blur + 2
    cx, cy = f.x + f.w / 2, f.y + f.h / 2
    ax, ay = oval_reach(f, coverage)
    rows, cols = img.shape[:2]
    if cx + ax + pad <= 0 or cy + ay + pad <= 0 or cx - ax - pad >= cols or cy - ay - pad >= rows:
        return  # wholly outside the picture: nothing to change (and no huge Pixelate grid reaching out to it)
    left = min(max(int(cx - ax - pad), 0), cols - 1)
    top = min(max(int(cy - ay - pad), 0), rows - 1)
    right = min(max(int(cx + ax + pad), left + 1), cols)
    bottom = min(max(int(cy + ay + pad), top + 1), rows)
    part = img[top:bottom, left:right]

    mask_f = np.zeros(part.shape[:2], np.float32)
    soft_oval(mask_f, f, coverage, left, top, edge)
    mask = cv2.convertScaleAbs(mask_f, alpha=255.0)

    if s.style == "pixelate":
        cover = pixel_blocks(img, (left, top, right - left, bottom - top), int(round(cx)), int(round(cy)), block)
        if s.hardened:
            cover = harden_blocks(cover, block, int(round(cx)) - left, int(round(cy)) - top, f.noise_key)
    elif s.style == "solid":
        cover = np.empty_like(part)
        cover[:] = SOLID_COLOR
    elif s.style == "sticker":  # an opaque disc with the picture on it, turned with the face; cut to the same oval
        from engine import stickers

        sx, sy = radii(f, coverage)
        cover = stickers.patch(part.shape, cx - left, cy - top, sx, sy, f.angle, s.sticker)
    else:
        cover = strong_blur(harden(part, blur * HARDEN_SHRINK, f.noise_key) if s.hardened else part, blur)

    # Blend: picture x (255 - mask) + cover x mask, written straight back into img. Only where the mask is not 0
    # (the oval): around it the picture stays exactly as it is either way.
    bx, by, bw, bh = cv2.boundingRect(mask)
    if bw == 0 or bh == 0:
        return
    m = mask[by : by + bh, bx : bx + bw]
    mask3 = cv2.merge([m, m, m])
    keep = cv2.multiply(part[by : by + bh, bx : bx + bw], cv2.bitwise_not(mask3), scale=1 / 255)
    cover = cv2.multiply(cover[by : by + bh, bx : bx + bw], mask3, scale=1 / 255)
    img[top + by : top + by + bh, left + bx : left + bx + bw] = cv2.add(keep, cover)
