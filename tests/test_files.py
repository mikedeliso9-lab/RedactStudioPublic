"""Odd files: every EXIF orientation, PNG text, damaged / huge / tiny / grayscale / CMYK photos, unusual videos, and
a fuzz test of the JPEG metadata stripper. Synthetic files only.

Run:  python tests/test_files.py          (or with a name filter:  python tests/test_files.py fuzz)
"""

import random
import subprocess
import sys
import tempfile
import threading
import traceback
from pathlib import Path
from typing import Any, cast

import cv2
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import make_test_media as media  # noqa: E402

import core  # noqa: E402

tests = []
FAKE = (b"FakeCam", b"T-1000", b"2026:01:02", b"Grandma")


def test(fn):
    tests.append(fn)
    return fn


def tmp():
    return Path(tempfile.mkdtemp(prefix="rs_files_"))


def exif_bytes(orientation=None):
    exif = Image.Exif()
    exif[0x010F] = "FakeCam"
    exif[0x0110] = "T-1000"
    exif[0x0132] = "2026:01:02 03:04:05"
    exif[0x013B] = "Grandma"
    exif[0x8825] = {1: "N", 2: (52.0, 22.0, 11.0)}
    if orientation:
        exif[0x0112] = orientation
    return exif.tobytes()


def no_leftovers(path):
    """The saved file carries no metadata at all (not even pieces of it)."""
    data = Path(path).read_bytes()
    assert core.metadata_found(path) == [], core.metadata_found(path)
    assert core.check_saved(path)[0], core.check_saved(path)
    for marker in FAKE + (b"Exif\x00\x00",):
        assert marker not in data, (marker, path)


def faces_scene():
    """The three drawn faces, shrunk (not cropped) to 1200 x 750."""
    return cv2.resize(media.photo(), (1200, 750), interpolation=cv2.INTER_AREA)


# ---------- orientation ----------

# How to store an upright picture so that EXIF orientation n turns it upright again
STORE = {
    1: lambda a: a,
    2: lambda a: a[:, ::-1],
    3: lambda a: a[::-1, ::-1],
    4: lambda a: a[::-1, :],
    5: lambda a: np.ascontiguousarray(a.transpose(1, 0, 2)),
    6: lambda a: np.ascontiguousarray(np.rot90(a, 1)),
    7: lambda a: np.ascontiguousarray(a.transpose(1, 0, 2)[::-1, ::-1]),
    8: lambda a: np.ascontiguousarray(np.rot90(a, 3)),
}


@test
def every_exif_orientation_is_turned_upright_and_cleaned():
    d = tmp()
    upright = faces_scene()
    s = core.Settings()
    for n, store in STORE.items():
        stored = np.ascontiguousarray(store(upright))
        path = d / f"o{n}.jpg"
        Image.fromarray(stored[..., ::-1]).save(path, quality=98, exif=exif_bytes(n))
        img = cast(np.ndarray, core.load_photo(path)[0])
        assert img.shape == upright.shape, (n, img.shape)
        assert np.abs(img.astype(int) - upright).mean() < 4, n
        assert core.is_sideways(path) == (n != 1), n
        cleaned = d / f"clean{n}.jpg"
        core.clean_photo(path, cleaned)
        back = cast(np.ndarray, cv2.imread(str(cleaned)))
        assert back.shape == upright.shape and np.abs(back.astype(int) - upright).mean() < 5, n
        no_leftovers(cleaned)
        report = {}
        assert core.process_image(path, d, core.make_detector(s), s, None, None, report) == 3, n
        assert cast(np.ndarray, cv2.imread(str(report["path"]))).shape == upright.shape
        no_leftovers(report["path"])


# ---------- photos ----------


@test
def png_text_chunks_are_removed():
    from PIL import PngImagePlugin

    d = tmp()
    info = PngImagePlugin.PngInfo()
    info.add_text("Author", "Grandma")
    info.add_text("Description", "FakeCam holiday " * 20, zip=True)
    info.add_itxt("Comment", "T-1000 notes")
    src = d / "t.png"
    Image.fromarray(faces_scene()[..., ::-1]).save(src, pnginfo=info, exif=exif_bytes())
    assert "text notes (software, dates, sometimes descriptions)" in core.metadata_found(src)
    out = d / "clean.png"
    core.clean_photo(src, out)
    no_leftovers(out)
    assert np.array_equal(cast(np.ndarray, cv2.imread(str(out))), cast(np.ndarray, cv2.imread(str(src))))


@test
def a_damaged_jpeg_never_crashes_a_batch_and_leaves_nothing_behind():
    d = tmp()
    good = d / "good.jpg"
    Image.fromarray(faces_scene()[..., ::-1]).save(good, quality=90, exif=exif_bytes())
    data = good.read_bytes()
    (d / "in").mkdir()
    (d / "in" / "cut.jpg").write_bytes(data[: len(data) // 3])
    (d / "in" / "garbage.jpg").write_bytes(b"\xff\xd8\xff\xe1\x00\x10Exif\x00\x00" + bytes(range(256)) * 4)
    (d / "in" / "empty.jpg").write_bytes(b"")
    (d / "in" / "text.jpg").write_bytes(b"not a picture at all")
    for clean in (False, True):
        out = d / ("out_clean" if clean else "out_hide")
        lines = []
        core.run_batch(
            "photos", d / "in", out, core.Settings(), lines.append, lambda f: None, threading.Event(), clean_only=clean
        )
        assert lines[-1] == "Done.", lines
        for f in out.glob("*"):
            no_leftovers(f)


@test
def a_very_large_and_a_tiny_photo_work():
    d = tmp()
    s = core.Settings()
    big = cv2.resize(media.photo(), (8000, 5000), interpolation=cv2.INTER_LINEAR)
    path = d / "big.jpg"
    Image.fromarray(big[..., ::-1]).save(path, quality=85, exif=exif_bytes())
    report = {}
    count = cast(int, core.process_image(path, d, core.make_detector(s), s, None, None, report))
    assert count >= 3, count
    assert cast(np.ndarray, cv2.imread(str(report["path"]))).shape == big.shape
    no_leftovers(report["path"])
    for size in ((1, 1), (8, 8), (31, 17)):
        tiny = d / f"tiny{size[0]}.png"
        cv2.imwrite(str(tiny), np.full((size[1], size[0], 3), 128, np.uint8))
        r = {}
        assert core.process_image(tiny, d, core.make_detector(s), s, None, None, r) == 0
        assert cast(np.ndarray, cv2.imread(str(r["path"]))).shape[:2] == (size[1], size[0])
        out = d / f"tinyclean{size[0]}.png"
        core.clean_photo(tiny, out)
        no_leftovers(out)


@test
def grayscale_and_cmyk_jpegs_work():
    d = tmp()
    s = core.Settings()
    scene = faces_scene()
    grey = d / "grey.jpg"
    Image.fromarray(cv2.cvtColor(scene, cv2.COLOR_BGR2GRAY)).save(grey, quality=95, exif=exif_bytes())
    cmyk = d / "cmyk.jpg"
    Image.fromarray(scene[..., ::-1]).convert("CMYK").save(cmyk, quality=95, exif=exif_bytes())
    for path in (grey, cmyk):
        img, _ = core.load_photo(path)
        assert img is not None and img.shape[2] == 3
        report = {}
        assert cast(int, core.process_image(path, d, core.make_detector(s), s, None, None, report)) >= 2, path
        no_leftovers(report["path"])
        out = d / ("clean_" + path.name)
        core.clean_photo(path, out)
        no_leftovers(out)
        a, b = cast(np.ndarray, cv2.imread(str(path))), cast(np.ndarray, cv2.imread(str(out)))
        assert a.shape == b.shape and np.abs(a.astype(int) - b).mean() < 2, path  # the picture is untouched


# ---------- videos ----------


def write_video(path, frames, fps, size=(480, 270)):
    w = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"MJPG"), fps, size)
    base = media.background(size[0], size[1], 4)
    for i in range(frames):
        f = base.copy()
        media.draw_face(f, int(size[0] * (0.3 + 0.4 * i / frames)), size[1] // 2, int(min(size) * 0.42), 0, 0)
        w.write(f)
    w.release()


def ffmpeg(*args):
    subprocess.run([cast(str, core.find_ffmpeg()), "-y", "-loglevel", "error", *map(str, args)], check=True)


def export(path, out):
    s = core.Settings()
    report = {}
    lines = []
    ok = core.process_video(path, out, s, lines.append, lambda f: None, threading.Event(), report=report)
    assert ok and "path" in report, lines
    no_leftovers(report["path"])
    leak = cast(
        dict[str, Any],
        core.leak_check(
            report["path"],
            lambda i: [core.cover_box(p) for p in core.hidden_boxes(report["analysis"], i, s, {})],
            None,
            s.coverage,
        ),
    )
    assert leak["leaks"] == [], core.describe_leaks(leak)
    return report, lines


def probe(path):
    r = subprocess.run(
        [cast(str, core.find_ffmpeg()), "-hide_banner", "-i", str(path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return r.stderr


def frame_count(path):
    cap = cv2.VideoCapture(str(path))
    n = 0
    while cap.read()[0]:
        n += 1
    cap.release()
    return n


@test
def unusual_videos_export_cleanly():
    if core.find_ffmpeg() is None:
        print("   (skipped: no ffmpeg)")
        return
    d = tmp()
    raw = d / "raw.avi"
    write_video(raw, 60, 30)
    tags = [
        "-metadata",
        "location=+52.3+004.9/",
        "-metadata",
        "creation_time=2026-01-02T03:04:05Z",
        "-movflags",
        "use_metadata_tags",
    ]

    # Without sound
    silent = d / "silent.mp4"
    ffmpeg("-i", raw, "-c:v", "libx264", "-pix_fmt", "yuv420p", *tags, silent)
    report, _ = export(silent, d / "o1")
    assert "Audio:" not in probe(report["path"])
    assert frame_count(report["path"]) == 60

    # With sound
    sound = d / "sound.mp4"
    ffmpeg(
        "-i",
        raw,
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=2",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-shortest",
        *tags,
        sound,
    )
    report, _ = export(sound, d / "o2")
    assert "Audio:" in probe(report["path"])

    # 60 frames a second
    raw60 = d / "raw60.avi"
    write_video(raw60, 120, 60)
    fast = d / "fast.mp4"
    ffmpeg("-i", raw60, "-c:v", "libx264", "-pix_fmt", "yuv420p", *tags, fast)
    report, _ = export(fast, d / "o3")
    assert "60 fps" in probe(report["path"]) and frame_count(report["path"]) == 120

    # Variable frame rate: the frames come at uneven times
    vfr = d / "vfr.mp4"
    ffmpeg(
        "-i",
        raw,
        "-vf",
        "setpts='N/30/TB+if(gt(N,30),(N-30)/45/TB,0)'",
        "-fps_mode",
        "vfr",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        *tags,
        vfr,
    )
    report, _ = export(vfr, d / "o4")
    assert abs(frame_count(report["path"]) - frame_count(vfr)) <= 1

    # Portrait, stored sideways with a "turn 90 degrees" instruction
    side = d / "side.mp4"
    ffmpeg("-display_rotation", "90", "-i", silent, "-c", "copy", *tags, side)  # landscape frames + "turn 90"
    assert "rotation" in probe(side).lower() or "displaymatrix" in probe(side).lower(), probe(side)
    report, _ = export(side, d / "o5")
    cap = cv2.VideoCapture(str(report["path"]))
    ok, frame = cap.read()
    cap.release()
    assert ok and frame.shape[0] > frame.shape[1], frame.shape  # saved upright (portrait)...
    assert "displaymatrix" not in probe(report["path"]).lower()  # ...with no turn instruction left to apply twice


# ---------- fuzz: the JPEG metadata stripper ----------


def corrupt(data, rng):
    data = bytearray(data)
    how = rng.randrange(6)
    if how == 0:  # random bytes changed (anywhere)
        for _ in range(rng.randrange(1, 40)):
            data[rng.randrange(len(data))] = rng.randrange(256)
    elif how == 1:  # cut short
        data = data[: rng.randrange(2, len(data))]
    elif how == 2:  # a segment length broken
        i = data.find(b"\xff\xe1")
        if i >= 0:
            data[i + 2 : i + 4] = rng.randrange(65536).to_bytes(2, "big")
    elif how == 3:  # bytes in the header area changed
        for _ in range(rng.randrange(1, 10)):
            data[rng.randrange(2, min(len(data), 600))] = rng.randrange(256)
    elif how == 4:  # a chunk of the middle repeated
        a = rng.randrange(2, len(data) - 1)
        b = min(len(data), a + rng.randrange(1, 300))
        data[a:a] = data[a:b]
    else:  # a marker made up in the header area
        i = rng.randrange(2, min(len(data), 400))
        data[i : i + 2] = bytes([0xFF, rng.choice([0xE1, 0xED, 0xFE, 0xDA, 0xD9, 0xE2, 0x01, 0xD0])])
    return bytes(data)


@test
def photos_with_any_name_open_and_export():
    """OpenCV alone can't open names with letters outside the system code page, or very long paths, on Windows
    (found by the stress run: every such photo was refused as damaged). Each must open, export and pass the check."""
    d = tmp()
    s = core.Settings()
    det = core.make_detector(s)
    names = ["Fête d'été à Zürich", "東京の休日 写真", "Семейный отпуск", "عطلة العائلة", "emoji 😀 party 🎉",
             "long_" + "name_" * 45]  # fmt: skip
    for name in names:
        folder = d / ("Ordner Ü " + name[:12]).strip()
        folder.mkdir()
        photo = folder / f"{name}.jpg"
        assert core.imwrite(photo, faces_scene()), name
        img, _ = core.load_photo(photo)
        assert img is not None, name
        out = folder / "Output"
        out.mkdir()
        report = {}
        assert cast(int, core.process_image(photo, out, det, s, None, None, report)) >= 1, name
        assert core.check_saved(report["path"])[0], (name, core.check_saved(report["path"]))
        core.clean_photo(photo, out / "clean.jpg")
        assert core.metadata_found(out / "clean.jpg") == [], name
    assert len(str(photo)) > 260  # the last one really is a long path


@test
def fuzz_the_jpeg_stripper_with_200_corrupted_files():
    d = tmp()
    rng = random.Random(2026)
    from PIL import ImageCms

    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    base = d / "base.jpg"
    Image.fromarray(media.photo(320, 240)[..., ::-1]).save(
        base,
        quality=85,
        exif=exif_bytes(),
        comment="Grandma",
        icc_profile=icc,
        xmp=b'<x:xmpmeta xmlns:x="adobe:ns:meta/">FakeCam</x:xmpmeta>',
    )
    data = base.read_bytes()
    written = refused = 0
    for n in range(200):
        bad = d / f"bad{n}.jpg"
        bad.write_bytes(corrupt(data, rng))
        out = d / f"out{n}.jpg"
        try:
            core.metadata_found(bad)
            core.inspect_metadata(bad)
            core.clean_photo(bad, out)
        except Exception:
            refused += 1  # refusing is fine (the app says "Couldn't clean this file"); a crash is not
        if out.exists():
            written += 1
            got = out.read_bytes()
            for marker in FAKE + (b"Exif\x00\x00", b"xmpmeta", b"ICC_PROFILE"):
                assert marker not in got, (n, marker)
            assert core.metadata_found(out) == [], (n, core.metadata_found(out))
    print(f"   200 corrupted JPEGs: {written} cleaned, {refused} refused, 0 with metadata left")


if __name__ == "__main__":
    failed = 0
    only = sys.argv[1:]
    run = [fn for fn in tests if not only or any(o in fn.__name__ for o in only)]
    for fn in run:
        try:
            fn()
            print("PASS", fn.__name__)
        except Exception:
            failed += 1
            print("FAIL", fn.__name__)
            traceback.print_exc()
    print()
    print(f"{len(run) - failed} of {len(run)} passed")
    sys.exit(1 if failed else 0)
