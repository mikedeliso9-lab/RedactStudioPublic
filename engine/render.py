"""THE render path: (source frame + model + time) -> the picture as it will be saved. Every picture the user sees or
saves comes from render(): the workspace preview (photos and videos), scrubbing, playback, the photo and video
export, and the MEDIA thumbnails (made from the preview). Never redact a picture any other way: preview equals export
because they are the same call.

Scene: what a picture depends on besides the frame and the time (settings, the analysis and face choices, the
photo's faces, the areas, the captions overlay). covers_at() lists what is redacted (full-size video / photo
pixels); render() shrinks the frame for the screen when asked, redacts it, and draws the captions over it.

Back ends: the heavy steps (blurs, shrinking and enlarging) run on the CPU or on the GPU (OpenCV OpenCL, set_backend).
WHERE a picture is redacted (the mask) is always worked out on the CPU, so the redaction coverage is identical on
both; the redacted pixels may differ by a level or two (tests/test_render.py reports the PSNR)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, cast

import cv2
import numpy as np

from engine import redaction
from engine.common import Settings
from engine.redaction import Cover, as_cover, blur_faces

if TYPE_CHECKING:
    from engine.tracking import Analysis

BACKENDS = ("cpu", "gpu")


@dataclass
class Scene:
    """Everything a picture depends on apart from the source frame and the time.

    s         the style settings
    analysis  videos: tracking.Analysis (None: no analysis yet, `faces` are this frame's detections)
    edits     videos: face choices, merges and areas (edits["areas"])
    boxes     photos: the face boxes to redact (detection.faces_to_blur), full-size pixels
    areas     photos: the areas drawn by hand (override["areas"])
    faces     videos before an analysis: the faces found in this frame ([x, y, w, h, score]), None for none
    size      photos: the full-size width and height (areas are parts of it)
    overlay   burned-in captions: overlay(picture, index, covers at the picture's scale) -> picture
    crop      engine/crop.py: the picture is redacted whole, THEN cut out (None: the whole picture), then the
              captions are drawn for the cut picture. Only the export and Preview set it (editing shows the whole
              picture with the crop box)"""

    s: Settings
    analysis: object = None
    edits: dict | None = None
    boxes: list = field(default_factory=list)
    areas: list | None = None
    faces: np.ndarray | None = None
    size: tuple = (0, 0)
    overlay: Callable | None = None
    crop: dict | None = None


def covers_at(scene: Scene, frame: np.ndarray, index: int | None = None, src_scale: float = 1.0) -> list[Cover]:
    """What is redacted in this picture, in FULL-SIZE pixels. frame: the source picture, src_scale of the full size
    (a scrub picture is smaller); it is only used to leave out estimated boxes over plain picture."""
    from engine.areas import covers as area_covers
    from engine.detection import faces_to_blur
    from engine.tracking import AREAS, cover_faces

    s = scene.s
    if scene.analysis is not None:
        # (index may be None: boxes_at and area_covers take None as "no frame" at run time)
        return cover_faces(cast("Analysis", scene.analysis), cast(int, index), s, scene.edits, frame, src_scale)
    if scene.faces is not None or scene.edits is not None:  # a video before its analysis
        faces = scene.faces if scene.faces is not None else np.empty((0, 5))
        out = [as_cover(b) for b in faces_to_blur(faces, s)]
        h, w = frame.shape[:2]
        return out + area_covers((scene.edits or {}).get(AREAS), round(w / src_scale), round(h / src_scale), index)
    out = [as_cover(b) for b in scene.boxes]
    width, height = scene.size if scene.size[0] else (frame.shape[1] / src_scale, frame.shape[0] / src_scale)
    return out + area_covers(scene.areas, width, height, None)


def shrink(frame: np.ndarray, scale: float) -> np.ndarray:
    """The frame at scale (the screen's size); the same pixels as before 1.3 (cv2.resize with fx / fy, INTER_AREA)."""
    if scale == 1.0:
        return frame
    return _resize(frame, None, scale, cv2.INTER_AREA)


@dataclass
class Rendered:
    picture: np.ndarray  # as it will be saved (captions drawn)
    redacted: np.ndarray  # the same before the captions (the Text Style gallery and the eyedropper use it)
    covers: list  # what was redacted, at the picture's scale


def render(
    frame: np.ndarray,
    scene: Scene,
    index: int | None = None,
    scale: float = 1.0,
    src_scale: float = 1.0,
    covers: list[Cover] | None = None,
) -> Rendered:
    """The picture as it will be saved, at `scale` of the source frame (the source is src_scale of full size).
    covers: already worked out (full size), or None."""
    if covers is None:
        covers = covers_at(scene, frame, index, src_scale)
    k = scale * src_scale
    shown = [c.scaled(k) for c in covers] if k != 1.0 else covers
    base = shrink(frame, scale)
    redacted = blur_faces(base, shown, settings_at(scene, index)) if shown else base
    if scene.crop:  # redacted whole, THEN cut out: a face at the crop's edge stays redacted where it shows
        from engine import crop as crops

        if crops.is_set(scene.crop):
            fw, fh = full_size(scene, frame, src_scale)
            redacted = crops.cut(redacted, scene.crop, index, fw, fh, k)
            shown = [crops.cover_in_crop(c, scene.crop, index, fw, fh).scaled(k) for c in covers]
    picture = scene.overlay(redacted, index, shown) if scene.overlay is not None else redacted
    return Rendered(picture, redacted, shown)


KEYS = "keys"  # videos: edits["keys"] = {setting name: engine/keys track}: a setting that changes over the frames
ANIMATED = ("blur", "feather")  # the settings that may: how strong and how soft, never WHERE a face is covered


def settings_at(scene: Scene, index: int | None) -> Settings:
    """The style settings for this frame: scene.s, with each keyed setting (edits["keys"]) at its value there.
    Before a setting's first key it is the value set in the panel; after its last key, the last key's value."""
    tracks = (scene.edits or {}).get(KEYS) if index is not None else None
    if not tracks:
        return scene.s
    from engine import keys

    changes = {}
    for name in ANIMATED:
        if tracks.get(name):
            changes[name] = float(cast(float, keys.value_at(tracks[name], cast(int, index), getattr(scene.s, name))))
    return replace(scene.s, **changes) if changes else scene.s


def full_size(scene: Scene, frame: np.ndarray, src_scale: float = 1.0) -> tuple[int, int]:
    """The full-size picture's width and height."""
    size = getattr(scene.analysis, "size", None)
    if scene.analysis is not None and size:
        return int(size[0]), int(size[1])
    if scene.size and scene.size[0]:
        return int(scene.size[0]), int(scene.size[1])
    return int(round(frame.shape[1] / src_scale)), int(round(frame.shape[0] / src_scale))


def coverage(shape, covers: list[Cover], s: Settings) -> np.ndarray:
    """Where the covers redact (a boolean mask of a picture of this shape): the exact pixels render() changes for
    redaction, the same on every back end."""
    from dataclasses import replace

    mask = np.zeros(shape[:2], np.float32)
    for c in covers:
        placed = redaction.placeable(c)  # (as hide_one)
        if placed is None:
            continue
        c = placed
        cs = replace(s, **{k: v for k, v in c.settings.items() if k in redaction.OWN_SETTINGS}) if (
            c.settings) else s  # fmt: skip
        edge = redaction.hide_sizes(c.strength_width if c.strength_width > 0 else c.w, cs)[0]
        redaction.soft_oval(mask, c, cs.coverage, 0, 0, edge)
    return mask > (0.5 / 255)


# ---------- back ends ----------
_STATE: dict[str, Any] = {"backend": "cpu", "measured": None}


def gpu_available() -> bool:
    try:
        return bool(cv2.ocl.haveOpenCL())
    except cv2.error:
        return False


def gpu_name() -> str:
    try:
        return cv2.ocl.Device.getDefault().name() if gpu_available() else ""
    except cv2.error:
        return ""


def set_backend(name: str) -> str:
    """ "cpu" or "gpu" (the GPU only if OpenCL works here). Returns the back end now in use."""
    use = "gpu" if name == "gpu" and gpu_available() else "cpu"
    if use == "gpu":
        cv2.ocl.setUseOpenCL(True)  # (never switched off here: the rest of OpenCV keeps its own default)
    _STATE["backend"] = use
    redaction.ACCEL = _accel if use == "gpu" else None
    return use


def backend() -> str:
    return _STATE["backend"]


def _resize(img, dsize, f, interpolation):
    gpu = redaction.accel()
    if gpu is not None and img.shape[0] * img.shape[1] >= redaction.ACCEL_MIN_PIXELS:
        return gpu("resize", img, dsize, f, interpolation)
    if dsize is None:
        return cv2.resize(img, None, fx=f, fy=f, interpolation=interpolation)
    return cv2.resize(img, dsize, interpolation=interpolation)


_ACCEL_LOCK = threading.Lock()  # guards _ACCEL_FAILED (set once when the card throws; checked by every thread)
_ACCEL_FAILED: dict[str, bool] = {"failed": False}


def _cpu_step(op, img, *args):
    """The same heavy step on the processor (the fallback when the card can't run it)."""
    if op == "resize":
        dsize, f, interpolation = args
        if dsize is None:
            return cv2.resize(img, None, fx=f, fy=f, interpolation=interpolation)
        return cv2.resize(img, dsize, interpolation=interpolation)
    (sigma,) = args  # "blur"
    return cv2.GaussianBlur(img, (0, 0), sigma)


def _accel(op, img, *args):
    """The GPU's version of a heavy step (OpenCL through cv2.UMat): the same OpenCV function, on the card.
    If the card throws an OpenCV error, that step (and every later one) runs on the processor instead."""
    with _ACCEL_LOCK:
        failed = _ACCEL_FAILED["failed"]
    if failed:
        return _cpu_step(op, img, *args)
    try:
        u = cv2.UMat(np.ascontiguousarray(img))  # pyright: ignore[reportCallIssue, reportArgumentType]  # (the stubs say UMat; the constructor takes an array)
        if op == "resize":
            dsize, f, interpolation = args
            out = cv2.resize(u, None, fx=f, fy=f, interpolation=interpolation) if dsize is None else cv2.resize(
                u, dsize, interpolation=interpolation)  # fmt: skip
        else:  # "blur"
            (sigma,) = args
            out = cv2.GaussianBlur(u, (0, 0), sigma)
        return out.get()
    except cv2.error:
        with _ACCEL_LOCK:
            _ACCEL_FAILED["failed"] = True
        return _cpu_step(op, img, *args)


def measure(frames: int = 3) -> dict:
    """Which back end is faster here: renders a synthetic 1080p frame with five faces on each (about half a second).
    Returns {"cpu": ms, "gpu": ms or None, "faster": name}. Only this thread switches back end while measuring: the
    app's renders on other threads keep theirs (a preview drawn meanwhile still equals its export)."""
    frames = max(1, frames)  # (never divide by zero: at least one timed frame)
    rng = np.random.default_rng(3)
    frame = cv2.GaussianBlur(rng.integers(0, 255, (1080, 1920, 3), dtype=np.uint8), (0, 0), 2)
    covers = [Cover(150 + 340 * i, 300, 220, 280) for i in range(5)]
    # (not Hardened: its noise would use up random numbers a test may have fixed; the steps timed are the same)
    scene = Scene(Settings(style="blur", hardened=False), boxes=covers, size=(1920, 1080))
    times: dict[str, Any] = {"cpu": None, "gpu": None}
    was_opencl = cv2.ocl.useOpenCL()  # the app's own OpenCL setting: put back exactly as it was, even on an error
    try:
        for name in BACKENDS:
            if name == "gpu":
                if not gpu_available():
                    continue
                cv2.ocl.setUseOpenCL(True)  # (needed for the timed GPU steps; restored below)
            redaction.THREAD.accel = _accel if name == "gpu" else None
            render(frame, scene)
            started = time.perf_counter()
            for _ in range(frames):
                render(frame, scene)
            times[name] = (time.perf_counter() - started) / frames * 1000
    except cv2.error:
        times["gpu"] = None  # the card failed while measuring: the processor is the answer
    finally:
        cv2.ocl.setUseOpenCL(was_opencl)
        redaction.THREAD.__dict__.pop("accel", None)
    gpu_t, cpu_t = times["gpu"], times["cpu"]
    times["faster"] = "gpu" if gpu_t is not None and cpu_t is not None and gpu_t < cpu_t else "cpu"
    _STATE["measured"] = times
    return times
