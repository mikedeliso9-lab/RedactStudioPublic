"""Drawn stand-in samples for "Try a sample". Official builds ship licensed Pexels media in assets/samples instead
(assets/samples/SOURCES.txt): running this replaces whatever assets/samples holds.

The samples behind "Try a sample" on Home: a photo and a 10-second video with ILLUSTRATED faces (drawn, not real
people), carrying clearly fake hidden data (location, camera, date) so the receipt has something to remove. Also
writes where the photo's faces are (sample_photo.json), which the app uses if the detector ever misses one.

Run:  .venv\\Scripts\\python tools\\make_samples.py        (writes assets/samples/; needs ffmpeg on the PATH)
"""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import make_test_media as m  # noqa: E402

OUT = ROOT / "assets" / "samples"


def sample_exif():
    """Obviously fake hidden data: a location, a camera, a date and an owner."""
    from PIL import Image

    exif = Image.Exif()
    exif[0x010F] = "Sample Camera"
    exif[0x0110] = "RedactStudio sample"
    exif[0x0132] = "2026:01:02 03:04:05"
    exif[0x013B] = "Sample owner"
    exif[0x8825] = {1: "N", 2: (52.0, 22.0, 11.0), 3: "E", 4: (4.0, 53.0, 7.0)}
    ifd = exif.get_ifd(0x8769)
    ifd[0x9003] = "2026:01:02 03:04:05"
    return exif.tobytes()


def make_photo():
    from PIL import Image

    import core

    img = m.photo()
    path = OUT / "sample_photo.jpg"
    Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)).save(path, quality=88, exif=sample_exif())
    s = core.Settings(score=0.2, follow_score=0.2)
    faces = core.detect_faces(img, core.make_detector(s), s)
    boxes = [[round(float(v), 1) for v in f[:4]] for f in faces if f[4] >= 0.5]
    digest = hashlib.sha256(path.read_bytes()).hexdigest()  # the app uses the list only for this exact photo
    (OUT / "sample_photo.json").write_text(json.dumps({"sha256": digest, "faces": boxes}, indent=1), encoding="utf-8")
    return path, len(boxes)


def make_video(seconds=10, fps=30, w=1280, h=720):
    raw = OUT / "sample_raw.avi"
    writer = cv2.VideoWriter(str(raw), cv2.VideoWriter.fourcc(*"MJPG"), fps, (w, h))
    base = m.background(w, h, 3)
    n = seconds * fps
    for i in range(n):
        frame = base.copy()
        t = i / n
        m.draw_face(frame, int(180 + 520 * t), int(380 + 12 * np.sin(t * 9)), 170, 0, 5 * np.sin(t * 6))
        if i > fps * 1.5:  # a second person comes in after 1.5 s (the two never cross)
            m.draw_face(frame, int(1120 - 120 * t), int(280 + 30 * np.sin(t * 4)), 130, 1, 0)
        writer.write(frame)
    writer.release()
    path = OUT / "sample_video.mp4"
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        sys.exit("ffmpeg is needed to make the sample video (on the PATH).")
    subprocess.run(
        [ffmpeg, "-y", "-loglevel", "error", "-i", str(raw),
         "-f", "lavfi", "-i", f"anoisesrc=color=brown:amplitude=0.03:duration={seconds}",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "27", "-preset", "slow", "-c:a", "aac", "-b:a", "64k",
         "-shortest",
         "-metadata", "location=+52.3676+004.9041/", "-metadata", "creation_time=2026-01-02T03:04:05Z",
         "-metadata", "make=Sample Camera", "-metadata", "model=RedactStudio sample",
         "-metadata", "com.apple.quicktime.location.ISO6709=+52.3676+004.9041/",
         "-movflags", "use_metadata_tags", str(path)],
        check=True,
    )  # fmt: skip
    raw.unlink()
    return path


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    photo, faces = make_photo()
    video = make_video()
    for p in (photo, video):
        print(f"{p.relative_to(ROOT)}: {p.stat().st_size // 1024} KB")
    print(f"sample_photo.json: {faces} faces")


if __name__ == "__main__":
    main()
