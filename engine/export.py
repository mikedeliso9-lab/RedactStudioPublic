"""Saving: one photo, one video, or a whole folder (run_batch, used by the interfaces)."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import cv2

from engine.common import IMAGE_EXTENSIONS, VIDEO_EXTENSIONS, PathLike, Settings, os_path
from engine.detection import detect_faces, faces_to_blur, make_detector
from engine.metadata import clean_photo, clean_video, describe_removed
from engine.names import path_key, saved_path
from engine.photo_io import load_photo, save_photo
from engine.render import Scene, covers_at, render
from engine.video_io import process_video


def process_image(
    path: Path,
    output_dir: PathLike,
    detector: cv2.FaceDetectorYN,
    s: Settings,
    override: dict | None = None,
    log: Callable[[str], None] | None = None,
    report: dict | None = None,
    crop: dict | None = None,
) -> int | None:
    """Returns the number of faces blurred, or None if the file can't be read.
    report: an optional dict, filled with "path" (the saved file), "faces" (the number hidden) and "hidden" (the
    areas hidden, as Covers)."""
    img, note = load_photo(path)
    if img is None:
        return None
    if note and log:
        log("  " + note)
    candidates = detect_faces(img, detector, s)
    # The ONE render path (engine/render.py): the faces to redact and the areas drawn by hand (parts of the picture)
    scene = Scene(s, boxes=faces_to_blur(candidates, s, override), areas=(override or {}).get("areas"),
                  size=(img.shape[1], img.shape[0]), crop=crop)  # fmt: skip
    boxes = covers_at(scene, img)
    count = len(boxes)
    img_w, img_h = img.shape[1], img.shape[0]
    img = render(img, scene, covers=boxes).picture
    out_path = saved_path(output_dir, s, False, path.suffix)
    save_photo(out_path, img)
    if report is not None:
        report.update(path=out_path, faces=count, hidden=list(boxes), size=(img_w, img_h))
    if log:
        log(f"  Saved as {out_path.name}")
    return count


def run_batch(
    kind,
    input_dir,
    output_dir,
    s,
    log,
    progress,
    stop,
    overrides=None,
    files=None,
    video_edits=None,
    analyses=None,
    clean_only=False,
):
    """kind is 'photos' or 'videos'. log, progress and stop come from the GUI.
    overrides: the user's per-photo face choices, keyed by path_key().
    video_edits: per-video face edits, {path_key: {face number: [intervals]}}.
    analyses: finished analyses the GUI already has, {path_key: Analysis}.
    If files is given, only those files are processed instead of the whole folder.
    clean_only: don't blur anything, just save copies with the metadata removed."""
    output_dir = Path(output_dir)
    if files is None:
        input_dir = Path(input_dir)
        if not os.path.isdir(os_path(input_dir)):
            log("The Input folder isn't there any more. It may have been moved; choose it again with BROWSE.")
            return
        extensions = IMAGE_EXTENSIONS if kind == "photos" else VIDEO_EXTENSIONS
        entries = sorted(input_dir / name for name in os.listdir(os_path(input_dir)))
        # Regular files only: a folder whose name ends like a picture is not a picture
        files = [p for p in entries if p.suffix.lower() in extensions and os.path.isfile(os_path(p))]
        if not files:
            log(f"There are no {kind} in the Input folder.")
            return
    else:
        files = [Path(p) for p in files]
    os.makedirs(os_path(output_dir), exist_ok=True)

    detector = make_detector(s) if kind == "photos" and not clean_only else None
    for i, path in enumerate(files, 1):
        if stop.is_set():
            log("Stopped.")
            return
        log(f"[{i}/{len(files)}] {path.name}")
        key = path_key(path)
        if clean_only:
            try:
                # A video keeps its own container (.mov stays .mov), since nothing is re-encoded
                out_path = saved_path(output_dir, s, kind == "videos", path.suffix)
                if kind == "photos":
                    note = clean_photo(path, out_path)
                    log(f"  Saved as {out_path.name}")
                    log(describe_removed(path))
                    if note:
                        log("  " + note)
                elif clean_video(path, out_path, log):
                    log(f"  Saved as {out_path.name}")
                    log("  Location, device, date and time removed.")
            except Exception:
                log("  This file couldn't be cleaned (it may be damaged). It was skipped; your original is unchanged.")
        elif kind == "photos":
            override = (overrides or {}).get(key)
            assert detector is not None  # (photos are only searched when not clean_only: the detector was made)
            try:
                count = process_image(path, output_dir, detector, s, override, log)
            except Exception:  # one bad file is reported below like an unreadable one; the batch goes on
                count = None
            edited = " (with your face choices)" if override and any(override.values()) else ""
            if count is None:
                log("  This file couldn't be read (it may be damaged). It was skipped; your original is unchanged.")
            else:
                if count == 0:
                    log(f"  No faces redacted{edited}.")
                else:
                    log(f"  {count} face{'s' if count != 1 else ''} redacted{edited}.")
                log(describe_removed(path))
        else:
            try:
                finished = process_video(
                    path,
                    output_dir,
                    s,
                    log,
                    lambda f, i=i: progress((i - 1 + f) / len(files)),
                    stop,
                    (analyses or {}).get(key),
                    (video_edits or {}).get(key),
                )
            except Exception:  # one bad video is skipped, the batch goes on (its original is never changed)
                log(
                    "  This video couldn't be saved (it may be damaged, or the Output folder may be full). It was skipped; your "
                    "original is unchanged."
                )
                finished = True
            if not finished:
                log("Stopped.")
                return
        progress(i / len(files))
    log("Done.")
