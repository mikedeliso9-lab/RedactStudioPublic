"""The caption text box: where the captions sit on the picture, how big, how turned. No UI here.

Every value is a part of the frame (0..1), so a box keeps its place on any video size, landscape or portrait:
x, y = the box's centre; w = its width (part of the frame width); h = its height (part of the frame height, 0 = as
tall as the text). Rotation in degrees, clockwise.
"""

from __future__ import annotations

from dataclasses import dataclass

MIN_W, MAX_W = 0.08, 1.0  # the box is never narrower than this (a word must fit) nor wider than the frame
MIN_H, MAX_H = 0.04, 1.0
MIN_SCALE, MAX_SCALE = 0.3, 4.0
ACTION_SAFE = 0.05  # nothing important outside this margin (televisions may cut it off)
TITLE_SAFE = 0.10  # text inside this margin
SNAP_PX = 6  # on screen: closer than this to a guide snaps to it
ROTATION_STEP = 15  # Shift while turning


@dataclass
class Box:
    x: float = 0.5
    y: float = 0.85
    w: float = 0.8
    h: float = 0.0
    rotation: float = 0.0


@dataclass
class Guide:
    axis: str  # "x" (a vertical line at this part of the width) or "y"
    at: float
    kind: str  # "centre", "action", "title", "edge"


def guides() -> list[Guide]:
    """Every line a box can snap to: the centre lines, the safe areas and the frame's edges."""
    out = []
    for axis in ("x", "y"):
        out.append(Guide(axis, 0.5, "centre"))
        for at, kind in ((ACTION_SAFE, "action"), (TITLE_SAFE, "title"), (0.0, "edge")):
            out += [Guide(axis, at, kind), Guide(axis, 1.0 - at, kind)]
    return out


def snap(box: Box, height: float, frame_w: int, frame_h: int, scale: float, free: bool = False):
    """Snap a moving box to the guides. `height`: the box's real height (part of the frame; the text's height when
    box.h is 0). `scale`: screen pixels per frame pixel (the zoom), so snapping feels the same at any zoom.
    Returns the snapped box and the guides it now touches. `free` (Ctrl held): no snapping."""
    if free:
        return box, []
    out = Box(box.x, box.y, box.w, box.h, box.rotation)
    touched = []
    for axis, size, frame in (("x", box.w, frame_w), ("y", height, frame_h)):
        near = SNAP_PX / max(1e-6, scale * frame)  # the snap distance as a part of the frame
        centre = getattr(out, axis)
        best = None
        for g in (g for g in guides() if g.axis == axis):
            # the centre snaps to the centre line; an edge of the box snaps to every other line
            candidates = (
                [(centre, 0.0)]
                if g.kind == "centre"
                else [(centre - size / 2, size / 2), (centre + size / 2, -size / 2)]
            )
            for value, shift in candidates:
                d = abs(value - g.at)
                if d <= near and (best is None or d < best[0]):
                    best = (d, g.at + shift, g)
        if best is not None:
            setattr(out, axis, best[1])
            touched.append(best[2])
    return out, touched


def clamp(box: Box) -> Box:
    """Sizes within their limits, the centre inside the frame, the rotation in -180..180."""
    r = ((box.rotation + 180.0) % 360.0) - 180.0
    h = 0.0 if box.h <= 0 else min(MAX_H, max(MIN_H, box.h))
    return Box(min(1.0, max(0.0, box.x)), min(1.0, max(0.0, box.y)), min(MAX_W, max(MIN_W, box.w)), h, r)


def nudge(box: Box, dx_px: float, dy_px: float, frame_w: int, frame_h: int) -> Box:
    """Move by whole video pixels (arrow keys: 1 px, Shift: 10 px). A frame size of 0 counts as 1 px."""
    return clamp(Box(box.x + dx_px / max(1, frame_w), box.y + dy_px / max(1, frame_h), box.w, box.h, box.rotation))


def resize(box: Box, dw: float, dh: float, height: float, scale_mode: bool, text_scale: float):
    """Change the size by dw / dh (parts of the frame). Wrap mode: the text wraps again in the new width, its size
    stays. Scale mode (Alt): the box and the text grow together, in proportion (the width decides).
    Returns the new box and the new text scale."""
    if scale_mode:
        w0 = max(box.w, MIN_W)  # a box is never narrower than MIN_W (guards a width of 0)
        k = max(MIN_W, min(MAX_W, w0 + dw)) / w0
        ts = max(MIN_SCALE, text_scale)  # guards a text size of 0
        k = max(MIN_SCALE / ts, min(MAX_SCALE / ts, k))
        h = box.h * k if box.h > 0 else 0.0
        return clamp(Box(box.x, box.y, w0 * k, h, box.rotation)), ts * k
    h = box.h
    if dh:
        h = max(MIN_H, (box.h if box.h > 0 else height) + dh)
    return clamp(Box(box.x, box.y, box.w + dw, h, box.rotation)), text_scale


def turn(rotation: float, snap_steps: bool) -> float:
    """The rotation, snapped to 15 degree steps with Shift."""
    r = ((rotation + 180.0) % 360.0) - 180.0
    return round(r / ROTATION_STEP) * ROTATION_STEP if snap_steps else r


def describe(box: Box) -> str:
    """For screen readers: 'Caption box, x 50%, y 88%, width 70%'."""
    text = f"Caption box, x {box.x:.0%}, y {box.y:.0%}, width {box.w:.0%}"
    if box.h > 0:
        text += f", height {box.h:.0%}"
    if abs(box.rotation) > 0.05:
        text += f", turned {box.rotation:.0f} degrees"
    return text
