"""Golden comparison: exact results of the engine on synthetic media (face boxes, every video frame's boxes and covers,
hidden pixels for every style, saved photo bytes, metadata findings), written as hashes. Used to prove a refactor
changes nothing.

Run:  python tools/golden.py write <file.json>     then, after the change:  python tools/golden.py check <file.json>
"""

import hashlib
import json
import shutil
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import make_test_media as media  # noqa: E402

import core  # noqa: E402


def h(value):
    if isinstance(value, np.ndarray):
        data = value.tobytes() + str(value.shape).encode()
    elif isinstance(value, bytes):
        data = value
    else:
        data = json.dumps(value, sort_keys=True, default=str).encode()
    return hashlib.sha256(data).hexdigest()[:16]


def rnd(v):
    return round(float(v), 6)


def results() -> dict[str, Any]:
    work = Path(tempfile.mkdtemp(prefix="rs_golden_"))  # this run's scratch folder: removed at the end, pass or fail
    try:
        return compute(work)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def compute(work: Path) -> dict[str, Any]:
    out: dict[str, Any] = {}
    photo = media.photo()
    for name, scales in (("normal", (1.0, 0.5)), ("thorough", (1.0, 0.5, 1.5))):
        s = core.Settings(score=0.2, follow_score=0.2, scales=scales)
        faces = core.detect_faces(photo, core.make_detector(s), s)
        out[f"photo faces {name}"] = [[rnd(v) for v in f] for f in faces]
    s = core.Settings()
    faces = core.detect_faces(photo, core.make_detector(s), s)
    override = {"on": [], "off": [list(faces[0][:4])], "manual": [[50.0, 60.0, 120.0, 140.0]]}
    boxes: list[Any] = core.faces_to_blur(faces, s, override)
    out["faces_to_blur"] = [[rnd(v) for v in b] for b in boxes]
    for style in core.STYLES:
        for hardened in (False, True):
            core.HARDEN_RNG = np.random.default_rng(7)
            img = core.blur_faces(
                photo, boxes, core.Settings(style=style, hardened=hardened, feather=0.2, coverage=1.1)
            )
            core.HARDEN_RNG = None
            out[f"hidden pixels {style} hardened={hardened}"] = h(img)
    src = work / "p.jpg"
    cv2.imwrite(str(src), photo, [cv2.IMWRITE_JPEG_QUALITY, 92])
    for hardened in (False, True):
        core.HARDEN_RNG = np.random.default_rng(3)
        report = {}
        d = work / f"out{hardened}"
        d.mkdir()
        core.process_image(src, d, core.make_detector(s), core.Settings(hardened=hardened), override, None, report)
        core.HARDEN_RNG = None
        out[f"saved photo bytes hardened={hardened}"] = h(Path(report["path"]).read_bytes())
        out[f"saved photo report hardened={hardened}"] = [
            report["faces"],
            [[rnd(c.x), rnd(c.y), rnd(c.w), rnd(c.h)] for c in report["hidden"]],
        ]

    # A synthetic video: every frame's boxes, steady ovals, covers and hidden pixels
    video = work / "v.avi"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter.fourcc(*"MJPG"), 15, (640, 360))
    base = media.background(640, 360, 2)
    for i in range(45):
        f = base.copy()
        media.draw_face(f, int(120 + 200 * i / 45), 180, 110, 0, 3)
        if i > 10:
            media.draw_face(f, int(520 - 100 * i / 45), 170, 90, 1, 0)
        writer.write(f)
    writer.release()
    for step in (1, 2):
        vs = core.Settings(video_step=step)
        a = core.analyze_video(video, vs, lambda f: None, threading.Event())
        assert a is not None  # (the clip is analyzed: a missing analysis would crash below anyway)
        frames = []
        for i in range(a.start, a.stop):
            frames.append(
                [
                    [
                        p.id,
                        rnd(p.x),
                        rnd(p.y),
                        rnd(p.w),
                        rnd(p.h),
                        p.kind,
                        rnd(p.score),
                        rnd(p.vx),
                        rnd(p.vy),
                        [rnd(v) for v in (p.oval or ())],
                        rnd(p.angle),
                        rnd(p.strength_width),
                    ]
                    for p in a.boxes_at(i)
                ]
            )
        out[f"video boxes step={step}"] = h(frames)
        out[f"video tracks step={step}"] = h(
            {str(k): [v["first"], v["last"], rnd(v["peak"]), v["frames"]] for k, v in a.tracks.items()}
        )
        edits = {min(a.tracks): [(5, 20, False)]}
        cap = cv2.VideoCapture(str(video))
        pixels, covers = [], []
        core.HARDEN_RNG = np.random.default_rng(11)
        for i in range(a.start, a.stop):
            ok, frame = cap.read()
            c = core.cover_faces(a, i, vs, edits, frame)
            covers.append([[rnd(q.x), rnd(q.y), rnd(q.w), rnd(q.h), rnd(q.angle)] for q in c])
            pixels.append(h(core.blur_faces(frame, c, vs)))
        core.HARDEN_RNG = None
        cap.release()
        out[f"video covers step={step}"] = h(covers)
        out[f"video hidden pixels step={step}"] = h(pixels)
        out[f"check moments step={step}"] = core.check_moments(a, vs, edits)
        out[f"scrub frames step={step}"] = len(a.scrub)

    # Metadata
    media.make(work / "m")
    for name in ("faces.jpg", "faces.png"):
        p = work / "m" / name
        out[f"metadata_found {name}"] = core.metadata_found(p)
        out[f"inspect {name}"] = core.inspect_metadata(p)
        clean = work / f"clean_{name}"
        core.clean_photo(p, clean)
        out[f"clean bytes {name}"] = h(clean.read_bytes())
    leak = core.leak_check(work / "m" / "faces.jpg", [], None, 1.0)
    assert leak is not None  # (no cancel here: a missing result would crash below anyway)
    out["leak check"] = [len(leak["leaks"]), [[q["frame"], rnd(q["x"]), rnd(q["score"])] for q in leak["leaks"]]]
    out["names"] = [core.example_file_name(k, "Family") for k in core.NAME_STYLES]
    return out


if __name__ == "__main__":
    mode, path = sys.argv[1], Path(sys.argv[2])
    now = results()
    if mode == "write":
        path.write_text(json.dumps(now, indent=1, default=str), encoding="utf-8")
        print(f"wrote {len(now)} results")
    else:
        before = json.loads(path.read_text(encoding="utf-8"))
        now = json.loads(json.dumps(now, default=str))
        diff = [k for k in sorted(set(before) | set(now)) if before.get(k) != now.get(k)]
        for k in diff:
            print("DIFFERENT:", k)
        print(f"{len(before)} results compared, {len(diff)} different")
        sys.exit(1 if diff else 0)
