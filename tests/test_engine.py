"""Engine tests for the leak check, hardened redaction, the metadata inspector and odd files. Synthetic media only
(drawn faces from tools/make_test_media.py; no real people).

Run:  python tests/test_engine.py
"""

import io
import sys
import tempfile
import threading
import traceback
from pathlib import Path
from typing import cast

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import make_test_media as media  # noqa: E402

import core  # noqa: E402

tests = []


def test(fn):
    tests.append(fn)
    return fn


def tmp():
    return Path(tempfile.mkdtemp(prefix="rs_engine_"))


def photo_file(folder, name="faces.jpg"):
    path = folder / name
    cv2.imwrite(str(path), media.photo())
    return path


_VIDEO = {}


def small_video(fps=15, seconds=3, w=640, h=360):
    """A short synthetic video with two drawn faces moving (cached for the session)."""
    key = (fps, seconds, w, h)
    if key not in _VIDEO:
        path = tmp() / "walk.avi"
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"MJPG"), fps, (w, h))
        base = media.background(w, h, 2)
        n = fps * seconds
        for i in range(n):
            frame = base.copy()
            t = i / n
            media.draw_face(frame, int(120 + 200 * t), 180, 110, 0, 0)
            media.draw_face(frame, int(520 - 100 * t), 170, 90, 1, 0)
            writer.write(frame)
        writer.release()
        _VIDEO[key] = path
    return _VIDEO[key]


def save_photo(override=None):
    folder = tmp()
    src = photo_file(folder)
    s = core.Settings()
    report = {}
    core.process_image(src, folder, core.make_detector(s), s, override, None, report)
    return report, s


# ---------- 1. leak check ----------


@test
def a_photo_with_every_face_hidden_has_no_leak():
    report, s = save_photo()
    assert report["faces"] == 3
    result = core.leak_check(report["path"], report["hidden"], [], s.coverage)
    assert result is not None
    assert result["leaks"] == [], result
    assert core.describe_leaks(result) == "Leak check: 0 visible faces in the photo."


@test
def a_face_left_uncovered_on_a_photo_is_caught():
    s = core.Settings()
    faces = core.detect_faces(media.photo(), core.make_detector(s), s)
    first = min(faces, key=lambda f: f[0])
    override = {"on": [], "off": [list(first[:4])], "manual": []}
    report, s = save_photo(override)
    assert report["faces"] == 2
    result = core.leak_check(report["path"], report["hidden"], None, s.coverage)
    assert result is not None
    assert len(result["leaks"]) == 1, result
    leak = result["leaks"][0]
    assert abs(leak["x"] + leak["w"] / 2 - (first[0] + first[2] / 2)) < first[2] / 2
    assert "WARNING" in core.describe_leaks(result)
    # Shown on purpose: listed apart, not a leak
    chosen = core.leak_check(report["path"], report["hidden"], [core.as_cover(first[:4])], s.coverage)
    assert chosen is not None
    assert chosen["leaks"] == [] and chosen["shown"] == 1


@test
def a_video_with_a_face_left_uncovered_is_caught_with_its_times():
    path = small_video()
    s = core.Settings()
    analysis = core.analyze_video(path, s, lambda f: None, threading.Event())
    assert analysis is not None
    listed = analysis.listed(s.follow_score)
    assert len(listed) >= 2, analysis.tracks
    out = tmp()

    def export(edits):
        report = {}
        core.render_video(path, out, analysis, s, edits, lambda m: None, lambda f: None, threading.Event(), report)
        return report

    def hidden_for(edits):
        return lambda i: [core.cover_box(p) for p in core.hidden_boxes(analysis, i, s, edits)]

    safe = export({})
    clean = core.leak_check(safe["path"], hidden_for({}), None, s.coverage)
    assert clean is not None
    assert clean["frames"] >= 40 and core.serious_leaks(clean) == [], core.describe_leaks(clean)

    # Deliberately uncover one person for the whole video: the check must catch it
    tid = min(listed, key=lambda t: listed[t]["first"])
    edits = {tid: [(0, core.FOREVER, False)]}
    leaky = export(edits)
    found = core.leak_check(leaky["path"], hidden_for(edits), None, s.coverage)
    assert found is not None
    assert len({leak["frame"] for leak in found["leaks"]}) >= found["frames"] // 2, core.describe_leaks(found)
    text = core.describe_leaks(found)
    assert text.startswith("Leak check: WARNING") and "0:00.00" in text, text
    assert len(core.serious_leaks(found)) >= found["frames"] // 2


@test
def unsure_shapes_are_listed_but_do_not_fail_the_check():
    r = {
        "frames": 240,
        "shown": 0,
        "error": None,
        "leaks": [{"frame": 200, "time": 6.67, "x": 0, "y": 0, "w": 60, "h": 60, "score": 0.35}],
    }
    assert core.serious_leaks(r) == []
    assert (
        core.describe_leaks(r)
        == "Leak check: 0 clear faces in 240 frames; something that may be a face is worth a look at 0:06.67."
    )
    r["leaks"].append({"frame": 10, "time": 0.33, "x": 0, "y": 0, "w": 60, "h": 60, "score": 0.9})
    assert len(core.serious_leaks(r)) == 1 and core.describe_leaks(r).startswith("Leak check: WARNING")


@test
def the_leak_check_finds_a_small_far_face_in_a_big_photo_and_a_big_face_over_a_small_cover():
    def leaks(path, hidden):
        result = core.leak_check(path, hidden, [], 1.0)
        assert result is not None
        return result["leaks"]

    folder = Path(tempfile.mkdtemp())
    big = media.background(4000, 2600, 1).copy()
    media.draw_face(big, 2500, 1500, 48, 0, 0)  # about 15 pixels once the picture is shrunk to 1280
    path = folder / "far.png"
    assert core.imwrite(path, big)
    found = leaks(path, [])
    assert any(abs(f["x"] + f["w"] / 2 - 2500) < 40 and f["score"] >= 0.5 for f in found), found

    near = media.background(1200, 900, 2).copy()
    media.draw_face(near, 600, 450, 360, 1, 0)
    path = folder / "near.png"
    assert core.imwrite(path, near)
    face = leaks(path, [])[0]
    middle = core.as_cover((face["x"] + face["w"] / 2 - 30, face["y"] + face["h"] / 2 - 30, 60, 60))
    found = leaks(path, [middle])  # a small cover on the middle of the face only
    assert len(found) == 1, found
    whole = core.as_cover((face["x"], face["y"], face["w"], face["h"]))
    assert leaks(path, [whole]) == []  # a cover the face's size: not a leak


@test
def two_overlapping_covers_count_together_and_a_far_cover_never_helps():
    """Two faces side by side blur into one face-shaped blob as big as both covers: covered. A big face over one
    small cover is still a leak, also when another cover is somewhere else in the picture."""
    from engine import leak

    a, b = core.as_cover((400, 300, 200, 240)), core.as_cover((540, 330, 200, 240))
    blob = (400, 300, 340, 270, 0.6)  # spans both covers
    assert leak._sort_faces([blob], [a, b], [], 1.0) == ([], [])
    small = core.as_cover((560, 420, 60, 60))
    far = core.as_cover((1400, 100, 200, 240))
    big = (430, 300, 320, 300, 0.6)  # its middle is on the small cover
    leaks, _ = leak._sort_faces([big], [small, far], [], 1.0)
    assert len(leaks) == 1, leaks
    # A crowd: many small covers, and one big missed face in front whose middle is on one of them (the covers it
    # touches together span it, but hide only a quarter of it): a leak
    crowd = [core.as_cover((300 + 80 * (i % 5), 200 + 90 * (i // 5), 60, 70)) for i in range(15)]
    front = (420, 230, 300, 360, 0.7)
    leaks, _ = leak._sort_faces([front], crowd, [], 1.0)
    assert len(leaks) == 1, "a big face in front of a crowd of small covers was counted as covered"


@test
def turned_covers_are_checked_as_drawn():
    """A turned cover redacts its turned shape, not the upright box around it: a face beside a thin 45 degree strip
    is a leak, a face inside a turned rectangle or a tilted face oval is covered."""
    import math

    from engine import leak
    from engine.redaction import Cover

    strip = Cover(0, 0, 400, 40, angle=45, shape="rect", exact=True)  # middle (200, 20)
    off = 99 / math.sqrt(2)  # 99 px from the strip's middle line, square to it
    face = (200 - off - 50, 20 + off - 50, 100, 100, 0.8)
    leaks, _ = leak._sort_faces([face], [strip], [], 1.0)
    assert len(leaks) == 1, "a face beside a turned strip was counted as covered"
    on = (200 - 50, 20 - 50, 100, 100, 0.8)  # on the strip's middle: still mostly NOT under a 40 px strip
    leaks, _ = leak._sort_faces([on], [strip], [], 1.0)
    assert len(leaks) == 1
    box = Cover(0, 0, 300, 300, angle=30, shape="rect", exact=True)
    assert leak._sort_faces([(100, 100, 100, 100, 0.8)], [box], [], 1.0) == ([], [])
    tilted = Cover(400, 300, 200, 240, angle=25)  # a tilted face's own oval
    assert leak._sort_faces([(420, 320, 160, 200, 0.8)], [tilted], [], 1.0) == ([], [])


@test
def the_leak_check_uses_the_shape_as_drawn_rounded_corners_included():
    """Rectangle areas with rounded corners: a point in a cut-off corner is NOT under the cover. The leak check's
    shape agrees with the drawn mask (render.coverage) everywhere but a thin edge."""
    from engine import leak, render
    from engine.redaction import Cover

    s = core.Settings(style="solid")
    for corner, angle in ((0.5, 0.0), (0.25, 0.0), (0.3, 35.0), (0.0, 20.0)):
        c = Cover(60, 50, 280, 200, angle=angle, shape="rect", corner=corner, exact=True)
        mask = render.coverage((300, 400, 3), [c], s)
        ys, xs = np.mgrid[0:300, 0:400]
        inside = leak._in_shape(xs + 0.5, ys + 0.5, c, 1.0)
        edge = cv2.dilate(mask.astype(np.uint8), np.ones((5, 5), np.uint8)) != cv2.erode(
            mask.astype(np.uint8), np.ones((5, 5), np.uint8))  # fmt: skip
        wrong = (inside != mask) & ~edge
        assert not wrong.any(), (corner, angle, int(wrong.sum()))
    rounded = Cover(0, 0, 200, 200, shape="rect", corner=0.5, exact=True)  # a circle
    assert not leak._in_shape(8.0, 8.0, rounded, 1.0), "a cut-off corner was counted as covered"
    assert leak._in_shape(100.0, 100.0, rounded, 1.0)


@test
def leaks_are_grouped_into_moments():
    leaks = [{"time": t} for t in (1.0, 1.1, 1.2, 5.0, 5.05)]
    assert core.leak_moments(leaks) == [(1.0, 1.2, 3), (5.0, 5.05, 2)]


# ---------- 2. hardened redaction ----------


def _guess_match(style, strength=None, trials=12):
    """How well the hidden face matches a CORRECT guess (the true face hidden the plain, predictable way) and the
    best WRONG guess (other drawn faces in the same place). Returns (plain right, plain wrong, hard right, hard
    wrong, look change), averaged over trials (the hardened noise is new each time)."""

    def grey(a):
        return cv2.cvtColor(a, cv2.COLOR_BGR2GRAY).astype(np.float32)

    def corr(a, b):
        a, b = a - a.mean(), b - b.mean()
        return float((a * b).sum() / np.sqrt((a * a).sum() * (b * b).sum()))

    bg = media.background(900, 700, 5)

    def scene(skin, tilt, dx=0):
        im = bg.copy()
        media.draw_face(im, 450 + dx, 330, 240, skin, tilt)
        return im

    true, wrongs = scene(0, 0), [scene(1, 0), scene(2, 8), scene(3, -6), scene(0, 12, 10)]
    c = core.Cover(330, 190, 240, 300)
    box = (slice(250, 430), slice(380, 520))
    strength = core.strength_range(style)[0] if strength is None else strength
    plain = core.Settings(style=style, blur=strength, hardened=False)
    hard = core.Settings(style=style, blur=strength, hardened=True)
    guess = grey(core.blur_faces(true, [c], plain))[box]
    wrong_guesses = [grey(core.blur_faces(w, [c], plain))[box] for w in wrongs]
    rows = []
    core.HARDEN_RNG = np.random.default_rng(20261028)  # repeatable: the same noise every test run
    for _ in range(trials):
        out = grey(core.blur_faces(true, [c], hard))[box]
        rows.append((corr(out, guess), max(corr(out, g) for g in wrong_guesses), float(np.abs(out - guess).mean())))
    core.HARDEN_RNG = None
    plain_wrong = max(corr(guess, g) for g in wrong_guesses)
    hr, hw, change = np.mean(rows, axis=0)
    return 1.0, plain_wrong, float(hr), float(hw), float(change)


@test
def hardened_blur_and_pixelate_cant_be_matched_against_a_guess():
    for style in ("blur", "pixelate"):
        pr, pw, hr, hw, change = _guess_match(style)
        print(
            f"   {style}: plain matches the right guess {pr:.3f} (best wrong {pw:.3f}); "
            f"hardened right {hr:.3f}, best wrong {hw:.3f}; look change {change:.1f} of 255"
        )
        assert pw < 0.9995  # plain: only the right guess matches exactly...
        assert hr - hw < 0.02, (hr, hw)  # ...hardened: the right guess does no better than a wrong one
        assert change < 12, change  # and it still looks the same at normal viewing


@test
def hardened_is_on_by_default_and_solid_is_unchanged():
    assert core.Settings().hardened is True
    img = media.photo()
    c = [core.Cover(400, 300, 240, 300)]
    a = core.blur_faces(img, c, core.Settings(style="solid", hardened=True))
    b = core.blur_faces(img, c, core.Settings(style="solid", hardened=False))
    assert np.array_equal(a, b)


@test
def hardened_noise_is_new_every_time():
    img = media.photo()
    c = [core.Cover(400, 300, 240, 300)]
    s = core.Settings(style="blur")
    assert not np.array_equal(core.blur_faces(img, c, s), core.blur_faces(img, c, s))


@test
def hardened_video_face_keeps_its_pattern_so_it_doesnt_flicker():
    """In a video each face has one noise pattern (noise_key): a still frame looks the same every time; another
    face (or another analysis) gets a different pattern."""
    img = media.photo()
    for style in ("blur", "pixelate"):
        s = core.Settings(style=style)
        one = [core.Cover(400, 300, 240, 300, noise_key=("test", 1))]
        other = [core.Cover(400, 300, 240, 300, noise_key=("test", 2))]
        assert np.array_equal(core.blur_faces(img, one, s), core.blur_faces(img, one, s)), style
        assert not np.array_equal(core.blur_faces(img, one, s), core.blur_faces(img, other, s)), style
        assert one[0].scaled(0.5).noise_key == ("test", 1)


# ---------- saved files are never seen half-written ----------


@test
def a_new_saved_name_never_shares_its_name_part_with_another_file():
    """IMG_0001.mp4 + its IMG_0001.srt / .vtt are there: a .mov must not become IMG_0001.mov (its caption files
    would overwrite, or on a failed export remove, the other video's)."""
    from engine import names

    class Picks:  # the "random" numbers 1, 2, then 5: the first two names clash by their name part only
        def __init__(self):
            self.left = [1, 2, 5]

        def randrange(self, n):
            return self.left.pop(0)

        def choice(self, seq):
            return seq[0]

    d = tmp()
    for name in ("VID_0001.mp4", "VID_0001.srt", "vid_0002.VTT"):
        (d / name).write_bytes(b"")
    real = names.new_file_name
    names.new_file_name = lambda *a, **k: real(*a, **k, rng=Picks())  # pyright: ignore[reportAttributeAccessIssue]
    try:
        picked = names.saved_path(d, core.Settings(name_style="phone"), True, ".mov")
    finally:
        names.new_file_name = real
    assert picked.name == "VID_0005.mov", picked.name


@test
def a_saved_copy_is_written_under_a_temporary_name_and_renamed_when_complete():
    from engine import metadata, names, photo_io

    d = tmp()
    final = d / "IMG_0001.jpg"
    seen = []
    real = names.finish

    def spy(temp, out):
        seen.append((Path(temp).name, Path(temp).exists(), Path(out).exists()))
        real(temp, out)

    photo_io.finish = metadata.finish = spy
    try:
        core.save_photo(final, media.photo())
        core.clean_photo(photo_file(d), d / "IMG_0002.jpg")
    finally:
        photo_io.finish = metadata.finish = real
    assert len(seen) == 2, seen
    for name, temp_was_there, final_was_there in seen:
        assert name.startswith(core.TEMP_PREFIX) and temp_was_there and not final_was_there, seen
    assert final.exists() and not list(d.glob(core.TEMP_PREFIX + "*"))


@test
def a_failed_save_leaves_nothing_behind():
    from engine import photo_io

    d = tmp()
    real = photo_io.imwrite

    def half_then_fail(path, img, params=None):
        Path(path).write_bytes(b"\xff\xd8 half a jpeg")  # what a crash in the middle would leave
        return False

    photo_io.imwrite = half_then_fail
    try:
        try:
            core.save_photo(d / "IMG_0003.jpg", media.photo())
            raise AssertionError("the failed save was not reported")
        except ValueError:
            pass
    finally:
        photo_io.imwrite = real
    assert list(d.iterdir()) == [], list(d.iterdir())
    # A damaged video can't be cleaned: no saved copy and no temporary file stay
    bad = d / "bad.mp4"
    bad.write_bytes(b"not a video at all" * 100)
    assert core.clean_video(bad, d / "VID_0001.mp4", lambda m: None) is False
    assert sorted(p.name for p in d.iterdir()) == ["bad.mp4"], list(d.iterdir())


@test
def leftovers_of_a_killed_export_are_deleted_at_the_next_start():
    d = tmp()
    (d / (core.TEMP_PREFIX + "1a2b3c4d.jpg")).write_bytes(b"half")
    (d / (core.TEMP_PREFIX + "5e6f7a8b.mp4")).write_bytes(b"half")
    (d / "IMG_0004.jpg").write_bytes(b"a real result")
    core.delete_leftovers(d)
    assert sorted(p.name for p in d.iterdir()) == ["IMG_0004.jpg"]


# ---------- 3. metadata inspector ----------


def _exif_bytes():
    from PIL import Image

    exif = Image.Exif()
    exif[0x010F] = "FakeCam"
    exif[0x0110] = "Model T-1000"
    exif[0x0132] = "2026:01:02 03:04:05"
    exif[0x8825] = {1: "N", 2: (52.0, 22.0, 11.0), 3: "E", 4: (4.0, 53.0, 7.0)}
    return exif.tobytes()


XMP = (
    b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
    b'<rdf:Description xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmlns:exif="http://ns.adobe.com/exif/1.0/" '
    b'xmp:CreateDate="2026-01-02T03:04:05" exif:GPSLatitude="52,22.18N" xmp:CreatorTool="FakeEditor 1.0"/>'
    b"</rdf:RDF></x:xmpmeta>"
)


def _iptc_segment():
    records = b""
    for ds, value in ((120, b"A caption with a name"), (90, b"Amsterdam"), (80, b"A Photographer")):
        records += bytes([0x1C, 2, ds]) + len(value).to_bytes(2, "big") + value
    body = b"Photoshop 3.0\x00" + b"8BIM" + b"\x04\x04" + b"\x00\x00" + len(records).to_bytes(4, "big") + records
    return b"\xff\xed" + (len(body) + 2).to_bytes(2, "big") + body


def rich_jpeg(path):
    from PIL import Image, ImageCms

    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    Image.fromarray(np.full((64, 80, 3), 120, np.uint8)).save(
        path, quality=90, exif=_exif_bytes(), xmp=XMP, comment="taken at grandma's house", icc_profile=icc
    )
    data = Path(path).read_bytes()
    Path(path).write_bytes(data[:2] + _iptc_segment() + data[2:])


@test
def the_inspector_names_every_kind_of_photo_metadata():
    d = tmp()
    jpg = d / "rich.jpg"
    rich_jpeg(jpg)
    items = core.inspect_metadata(jpg)
    names = {(i["group"], i["name"]) for i in items}
    for want in [
        ("EXIF", "Make"),
        ("EXIF", "Model"),
        ("EXIF", "DateTime"),
        ("GPS", "GPSLatitude"),
        ("GPS", "GPSLongitude"),
        ("XMP", "xmp:CreateDate"),
        ("XMP", "exif:GPSLatitude"),
        ("XMP", "xmp:CreatorTool"),
        ("IPTC", "caption"),
        ("IPTC", "city"),
        ("IPTC", "byline (author)"),
        ("Comment", "comment"),
        ("Colour profile", "ICC profile"),
    ]:
        assert want in names, (want, sorted(names))
    values = {i["name"]: i["value"] for i in items}
    assert values["city"] == "Amsterdam" and values["comment"] == "taken at grandma's house"

    from PIL import Image, PngImagePlugin

    png = d / "rich.png"
    info = PngImagePlugin.PngInfo()
    info.add_text("Author", "Someone")
    info.add_text("Comment", "a long description " * 10, zip=True)
    info.add_itxt("XML:com.adobe.xmp", XMP.decode())
    Image.fromarray(np.full((40, 40, 3), 90, np.uint8)).save(png, pnginfo=info, exif=_exif_bytes())
    data = png.read_bytes()
    import struct
    import zlib

    chunk = b"tIME" + struct.pack(">HBBBBB", 2026, 1, 2, 3, 4, 5)
    time_chunk = struct.pack(">I", 7) + chunk + struct.pack(">I", zlib.crc32(chunk) & 0xFFFFFFFF)
    png.write_bytes(data[:33] + time_chunk + data[33:])
    pnames = {(i["group"], i["name"]) for i in core.inspect_metadata(png)}
    for want in [
        ("PNG text", "Author"),
        ("PNG text", "Comment"),
        ("XMP", "xmp:CreateDate"),
        ("Date", "last changed"),
        ("GPS", "GPSLatitude"),
    ]:
        assert want in pnames, (want, sorted(pnames))

    webp = d / "rich.webp"
    Image.fromarray(np.full((40, 40, 3), 90, np.uint8)).save(webp, exif=_exif_bytes(), xmp=XMP)
    wnames = {(i["group"], i["name"]) for i in core.inspect_metadata(webp)}
    assert ("GPS", "GPSLatitude") in wnames and ("XMP", "xmp:CreateDate") in wnames, wnames


@test
def after_cleaning_the_diff_shows_everything_removed():
    d = tmp()
    for name in ("rich.jpg",):
        src = d / name
        rich_jpeg(src)
        for out, make in (
            (d / ("clean_" + name), lambda o, src=src: core.clean_photo(src, o)),
            (d / ("hidden_" + name), lambda o, src=src: core.save_photo(o, cast(np.ndarray, core.load_photo(src)[0]))),
        ):
            make(out)
            diff = core.metadata_diff(src, out)
            assert diff["kept"] == [] and diff["added"] == [], diff
            assert len(diff["removed"]) >= 13, len(diff["removed"])
            assert core.inspect_metadata(out) == []


@test
def the_inspector_lists_video_tags_and_boxes():
    if core.find_ffmpeg() is None:
        print("   (skipped: no ffmpeg)")
        return
    import subprocess

    d = tmp()
    raw, tagged, clean = d / "raw.avi", d / "tagged.mp4", d / "clean.mp4"
    w = cv2.VideoWriter(str(raw), cv2.VideoWriter.fourcc(*"MJPG"), 10, (160, 120))
    for i in range(10):
        w.write(np.full((120, 160, 3), i * 20, np.uint8))
    w.release()
    subprocess.run(
        [
            cast(str, core.find_ffmpeg()),
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(raw),
            "-c:v",
            "libx264",
            "-metadata",
            "location=+52.3676+004.9041/",
            "-metadata",
            "creation_time=2026-01-02T03:04:05Z",
            "-metadata",
            "make=FakeCam",
            "-metadata",
            "model=T-1000",
            "-metadata",
            "comment=at home",
            "-movflags",
            "use_metadata_tags",
            str(tagged),
        ],
        check=True,
    )
    items = core.inspect_metadata(tagged)
    names = {i["name"] for i in items}
    assert {"location", "creation_time", "make", "model", "comment"} <= names, names
    assert any(i["group"] == "Date" and "2026-01-02" in i["value"] for i in items), items
    assert core.clean_video(tagged, clean, lambda m: None)
    after = core.inspect_metadata(clean)
    left = {i["name"] for i in after}
    assert not left & {"location", "creation_time", "make", "model", "comment"}, left
    assert not any(i["group"] == "Date" for i in after), after
    diff = core.metadata_diff(tagged, clean)
    assert {i["name"] for i in diff["removed"]} >= {"location", "make", "comment"}
    print("   after cleaning, still listed (technical only):", sorted(left))


@test
def a_cleaned_video_drops_its_cover_picture_and_the_tags_of_each_track():
    import subprocess

    ffmpeg = core.find_ffmpeg()
    if ffmpeg is None:
        print("   SKIPPED: ffmpeg is missing")
        return
    d = Path(tempfile.mkdtemp())
    base, cover, tagged, clean = d / "base.mp4", d / "cover.jpg", d / "tagged.mp4", d / "clean.mp4"

    def run(*args):
        subprocess.run([ffmpeg, "-nostdin", "-y", "-loglevel", "error", *args], check=True)

    run("-f", "lavfi", "-i", "testsrc=size=320x240:rate=10:duration=1", "-f", "lavfi", "-i", "sine=duration=1",
        "-c:v", "libx264", "-c:a", "aac", "-shortest", str(base))  # fmt: skip
    run("-f", "lavfi", "-i", "color=red:size=64x64", "-frames:v", "1", str(cover))  # a picture of its own
    run("-i", str(base), "-i", str(cover), "-map", "0", "-map", "1", "-c", "copy", "-disposition:v:1", "attached_pic",
        "-metadata:s:v:0", "title=SECRET_TRACK_TITLE", "-metadata:s:a:0", "handler_name=SECRET_HANDLER", str(tagged))  # fmt: skip
    assert core.clean_video(tagged, clean, lambda m: None)
    probe = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-i", str(clean)], capture_output=True, text=True,
                           errors="replace")  # fmt: skip
    streams = [line for line in probe.stderr.splitlines() if "Stream #" in line]
    assert len(streams) == 2 and "h264" in streams[0] and "aac" in streams[1], streams  # the video and its sound
    assert "attached pic" not in probe.stderr and "mjpeg" not in probe.stderr, probe.stderr
    assert b"SECRET" not in clean.read_bytes()


@test
def with_speech_redaction_the_original_sound_is_never_used():
    import subprocess

    from engine.video_io import ExportExtras, add_audio

    ffmpeg = core.find_ffmpeg()
    if ffmpeg is None:
        print("   SKIPPED: ffmpeg is missing")
        return
    d = Path(tempfile.mkdtemp())
    original, video_only = d / "original.mp4", d / "video_only.mp4"
    for out, extra in (
        (original, ["-f", "lavfi", "-i", "sine=duration=1", "-c:a", "aac", "-shortest"]),
        (video_only, ["-metadata", "title=PRIVATE_TAG"]),
    ):
        subprocess.run([ffmpeg, "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        "testsrc=size=160x120:rate=10:duration=1", *extra, "-c:v", "libx264", str(out)], check=True)  # fmt: skip

    def has_sound(path):
        r = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-i", str(path)], capture_output=True, text=True)
        return "Audio:" in r.stderr

    assert has_sound(original) and not has_sound(video_only)
    final, said = d / "saved.mp4", []
    srt = "1\n00:00:00,000 --> 00:00:00,900\nhello\n"
    extras = ExportExtras(redacted_sound=True, subtitles=srt)  # the WAV couldn't be made
    add_audio(original, video_only, final, said.append, extras)
    assert final.exists() and not has_sound(final), said
    assert any("without sound" in m for m in said), said
    # ... and it still gets the export's own pass: no tags from the frames' file, the caption track added
    r = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-i", str(final)], capture_output=True, text=True)
    assert "PRIVATE_TAG" not in r.stderr and "Subtitle:" in r.stderr, r.stderr
    # The usual case, for comparison: a sound given, so it has sound, the caption track and no tags
    with_sound, said = d / "with_sound.mp4", []
    frames = d / "frames_again.mp4"
    subprocess.run([ffmpeg, "-nostdin", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc=size=160x120:rate=10:duration=1", "-metadata", "title=PRIVATE_TAG", "-c:v", "libx264",
                    str(frames)], check=True)  # fmt: skip
    add_audio(original, frames, with_sound, said.append, ExportExtras(audio=original, subtitles=srt))
    r = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-i", str(with_sound)], capture_output=True, text=True)
    assert has_sound(with_sound) and "Subtitle:" in r.stderr and "PRIVATE_TAG" not in r.stderr, (said, r.stderr)


# ---------- 4. JPEG cleaning keeps only the picture (engine/metadata.py _clean_jpeg) ----------

ALLOWED_JPEG_MARKERS = {0xC0, 0xC1, 0xC2, 0xC4, 0xD9, 0xDA, 0xDB, 0xDD, 0xE0, 0xEE}


def _jpeg_pixels(data) -> np.ndarray:
    pixels = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    assert pixels is not None, "the cleaned JPEG does not decode"
    return np.asarray(pixels)


def _jpeg_bytes(img):
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
    assert ok
    return buf.tobytes()


def _jpeg_markers(data):
    """The marker codes of a JPEG in order (scan data skipped), from the start to the end of the picture."""
    out, i = [], 2
    while i + 2 <= len(data):
        assert data[i] == 0xFF, (i, data[i : i + 4].hex())
        m = data[i + 1]
        if m == 0xFF:  # fill byte
            i += 1
            continue
        if m == 0xD9:
            out.append(m)
            break
        if m == 0x01 or 0xD0 <= m <= 0xD7:
            i += 2
            continue
        out.append(m)
        size = int.from_bytes(data[i + 2 : i + 4], "big")
        i += 2 + size
        if m == 0xDA:  # skip the compressed scan data up to the next real marker
            j = i
            while True:
                j = data.find(b"\xff", j)
                if j < 0 or j + 1 >= len(data):
                    break
                nxt = data[j + 1]
                if nxt == 0xFF:
                    j += 1
                elif nxt == 0x00 or 0xD0 <= nxt <= 0xD7:
                    j += 2
                else:
                    break
            i = j
    return out


def _raises(exc, fn, *args):
    try:
        fn(*args)
    except exc:
        return
    raise AssertionError(f"expected {exc.__name__}")


def _picture():
    return media.background(320, 240, 3)


@test
def jpeg_motion_photo_keeps_only_the_picture():
    from engine.metadata import _clean_jpeg

    base = _jpeg_bytes(_picture())
    mp4 = b"\x00\x00\x00\x18ftypmp42" + b"GPS 52.37,4.90 SECRETVIDEO" * 50
    out = _clean_jpeg(base + mp4)
    assert out.endswith(b"\xff\xd9"), out[-8:]
    assert b"ftyp" not in out and b"SECRET" not in out
    assert np.array_equal(_jpeg_pixels(out), _jpeg_pixels(base))


@test
def jpeg_unknown_blocks_and_a_second_picture_without_an_end_marker_carry_nothing_through():
    from engine.metadata import _clean_jpeg

    base = _jpeg_bytes(_picture())
    secret = b"GPS 52.37,4.90 SECRETBLOCK"
    for marker in (0xF0, 0xC8, 0x02, 0xBF):  # an extension, the reserved JPG and two reserved markers: never kept
        block = bytes([0xFF, marker]) + (len(secret) + 2).to_bytes(2, "big") + secret
        out = _clean_jpeg(base[:2] + block + base[2:])
        assert b"SECRET" not in out, hex(marker)
        assert np.array_equal(_jpeg_pixels(out), _jpeg_pixels(base))
    adobe = b"Adobe\x00\x64\x00\x00\x00\x00\x01" + secret  # a valid Adobe block with bytes hidden after it
    out = _clean_jpeg(base[:2] + b"\xff\xee" + (len(adobe) + 2).to_bytes(2, "big") + adobe + base[2:])
    assert b"SECRET" not in out and b"\xff\xee\x00\x0eAdobe" in out
    app1 = b"\xff\xe1" + (len(secret) + 2).to_bytes(2, "big") + secret
    second = base[:2] + app1 + base[2:]  # a whole second JPEG with its own EXIF-like block...
    out = _clean_jpeg(base[:-2] + second)  # ...right after the first picture, whose end marker is missing
    assert b"SECRET" not in out and out.count(b"\xff\xd8") == 1


@test
def jpeg_mpf_second_picture_and_its_metadata_are_dropped():
    from PIL import Image

    from engine.metadata import _clean_jpeg

    img = _picture()
    base = _jpeg_bytes(img)
    app2 = b"\xff\xe2" + (14).to_bytes(2, "big") + b"MPF\x00" + b"MM\x00\x2a\x00\x00\x00\x08"
    with_mpf = base[:2] + app2 + base[2:]
    exif = Image.Exif()
    exif[0x013B] = "SECRETSECOND"  # Artist tag in the second picture's EXIF
    buf = io.BytesIO()
    Image.fromarray(img[..., ::-1].copy()).save(buf, "JPEG", exif=exif.tobytes())
    second = buf.getvalue()
    assert b"SECRETSECOND" in second and second.startswith(b"\xff\xd8\xff")
    out = _clean_jpeg(with_mpf + second)
    assert b"MPF\x00" not in out and b"SECRETSECOND" not in out
    assert out.count(b"\xff\xd8\xff") == 1
    assert np.array_equal(_jpeg_pixels(out), _jpeg_pixels(base))


@test
def jpeg_progressive_drops_comment_and_exif_between_scans():
    from PIL import Image

    from engine.metadata import _clean_jpeg

    img = _picture()
    buf = io.BytesIO()
    exif = Image.Exif()
    exif[0x013B] = "SECRETEXIF"
    Image.fromarray(img[..., ::-1].copy()).save(buf, "JPEG", progressive=True, quality=85, exif=exif.tobytes())
    base = buf.getvalue()
    first = base.find(b"\xff\xda")
    second = base.find(b"\xff\xda", first + 2)
    assert second > 0, "not a progressive JPEG (only one scan)"
    com = b"\xff\xfe" + (2 + len(b"SECRETCOM")).to_bytes(2, "big") + b"SECRETCOM"
    data = base[:second] + com + base[second:]
    assert b"SECRETCOM" in data
    out = _clean_jpeg(data)
    assert b"SECRETCOM" not in out and b"SECRET" not in out
    marks = _jpeg_markers(out)
    assert 0xE1 not in marks and 0xFE not in marks, [hex(m) for m in marks]
    assert marks.count(0xDA) == base.count(b"\xff\xda"), [hex(m) for m in marks]
    assert np.array_equal(_jpeg_pixels(out), _jpeg_pixels(base))


@test
def jpeg_thumbnail_is_removed_from_the_jfif_header():
    from engine.metadata import _clean_jpeg

    base = _jpeg_bytes(_picture())
    assert base[2:4] == b"\xff\xe0"
    size = int.from_bytes(base[4:6], "big")
    thumb = bytes([0x11, 0x22, 0x33]) * 4  # a 2 x 2 RGB thumbnail
    app0 = b"\xff\xe0" + (28).to_bytes(2, "big") + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x02\x02" + thumb
    data = base[:2] + app0 + base[4 + size :]
    assert np.array_equal(_jpeg_pixels(data), _jpeg_pixels(base))
    out = _clean_jpeg(data)
    expected = b"\xff\xe0\x00\x10" + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01" + b"\x00\x00"
    assert out[2:20] == expected, out[2:24].hex()
    assert len(expected) == 18
    assert thumb not in out
    assert np.array_equal(_jpeg_pixels(out), _jpeg_pixels(base))


@test
def jpeg_restart_markers_are_kept_and_fill_bytes_are_skipped():
    from PIL import Image

    from engine.metadata import _clean_jpeg

    buf = io.BytesIO()
    Image.fromarray(_picture()[..., ::-1].copy()).save(buf, "JPEG", quality=85, restart_marker_blocks=2)
    base = buf.getvalue()
    rst = sum(base.count(b"\xff" + bytes([m])) for m in range(0xD0, 0xD8))
    assert rst > 0, "no restart markers were written"
    data = base[:2] + b"\xff" + base[2:]  # an extra fill byte before the first marker
    out = _clean_jpeg(data)
    assert out[:2] == b"\xff\xd8" and out[2] == 0xFF and out[3] != 0xFF
    assert sum(out.count(b"\xff" + bytes([m])) for m in range(0xD0, 0xD8)) == rst
    assert np.array_equal(_jpeg_pixels(out), _jpeg_pixels(base))


@test
def jpeg_cleaning_rejects_other_files_and_broken_layouts_with_value_error():
    from engine.metadata import _clean_jpeg

    _raises(ValueError, _clean_jpeg, b"\x89PNG\r\n\x1a\n....")
    base = _jpeg_bytes(_picture())
    for cut in (10, 30, 60):  # cut inside the header blocks (APP0, then DQT)
        _raises(ValueError, _clean_jpeg, base[:cut])


@test
def ffmpeg_reads_only_local_files_whatever_their_names():
    import shutil
    import subprocess

    from engine.common import FFMPEG_PIPE_INPUT, ffmpeg_input, find_ffmpeg

    ffmpeg = find_ffmpeg()
    if ffmpeg is None:
        print("   SKIPPED: ffmpeg is missing")
        return
    folder = Path(tempfile.mkdtemp())
    base = folder / "base.mp4"
    media.make_video(base, w=320, h=240, fps=10, seconds=1)

    def reads(args, stdin=subprocess.DEVNULL, data=None):
        r = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-v", "error", *args, "-f", "null", "-"],
                           input=data, stdin=None if data else stdin, capture_output=True)  # fmt: skip
        return r.returncode == 0, r.stderr.decode("utf-8", "replace")

    for name in ("-y.mp4", "http_x.mp4", "concat_x.mp4", "Café été — 東京.mp4"):  # an option, addresses, any letters
        shutil.copy(base, folder / name)
        ok, err = reads(ffmpeg_input(folder / name))
        assert ok, (name, err)
    args = ffmpeg_input(folder / "x.mp4")
    assert args[:2] == ["-protocol_whitelist", "file"] and args[3].startswith("file:")
    ok, err = reads(["-protocol_whitelist", "file", "-i", "http://127.0.0.1:9/x.mp4"])  # never fetched
    assert not ok and "whitelist" in err, err
    ok, err = reads(["-f", "s16le", "-ar", "8000", "-ac", "1", *FFMPEG_PIPE_INPUT], data=b"\x00" * 16000)
    assert ok, err


@test
def inspecting_a_png_text_that_unpacks_to_hundreds_of_megabytes_stays_small():
    import time
    import zlib

    def chunk(kind, body):
        return len(body).to_bytes(4, "big") + kind + body + zlib.crc32(kind + body).to_bytes(4, "big")

    ok, enc = cv2.imencode(".png", np.full((8, 8, 3), 120, np.uint8))
    assert ok
    png = enc.tobytes()
    bomb = chunk(b"zTXt", b"Comment\x00\x00" + zlib.compress(b"\x00" * (200 << 20), 9))  # 200 MiB in ~200 KB
    note = chunk(b"zTXt", b"Author\x00\x00" + zlib.compress(b"Sample owner"))
    path = Path(tempfile.mkdtemp()) / "bomb.png"
    path.write_bytes(png[:33] + bomb + note + png[33:])  # after the 8-byte signature and the IHDR block
    start = time.perf_counter()
    items = {i["name"]: i["value"] for i in core.inspect_metadata(path)}
    assert items.get("Comment") == "(compressed)", items.get("Comment")
    assert items.get("Author") == "Sample owner", items
    assert time.perf_counter() - start < 5


@test
def the_hidden_data_check_reads_the_whole_file_and_never_past_a_block():
    import zlib

    folder = Path(tempfile.mkdtemp())
    ok, enc = cv2.imencode(".jpg", np.full((32, 32, 3), 128, np.uint8))
    assert ok
    jpg = enc.tobytes()
    xmp = b"http://ns.adobe.com/xap/1.0/\x00<x:xmpmeta>place</x:xmpmeta>"
    late = jpg[:-2] + b"\xff\xe1" + (len(xmp) + 2).to_bytes(2, "big") + xmp + b"\xff\xd9"  # after the scan
    for name, data, expect in (
        ("late.jpg", late, "XMP data"),
        ("tail.jpg", jpg + b"....ftypmp42 a motion photo's video", "second picture"),
        ("png_named.jpg", None, "text notes"),
        (
            "thumb.jpg",
            jpg[:2] + b"\xff\xe0\x00\x13JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x01\x01\x80\x80\x80" + jpg[2:],
            "thumbnail",
        ),
    ):
        if data is None:  # a PNG with a text note, named .jpg
            ok, p = cv2.imencode(".png", np.zeros((8, 8, 3), np.uint8))
            body = b"Comment\x00at home"
            text = len(body).to_bytes(4, "big") + b"tEXt" + body + zlib.crc32(b"tEXt" + body).to_bytes(4, "big")
            data = p.tobytes()[:33] + text + p.tobytes()[33:]
        (folder / name).write_bytes(data)
        found = core.metadata_found(folder / name)
        assert any(expect in f for f in found), (name, found)
    broken = jpg[:2] + b"\xff\xe1\x00\x00" + b"x" * 64  # a block length of 0
    (folder / "broken.jpg").write_bytes(broken)
    assert core.metadata_found(folder / "broken.jpg") == []
    plain = folder / "plain.jpg"
    plain.write_bytes(jpg)
    assert core.metadata_found(plain) == []  # an ordinary saved picture: nothing


@test
def the_cleaner_goes_by_what_a_file_is_not_by_its_name():
    import zlib

    def chunk(kind, body):
        return len(body).to_bytes(4, "big") + kind + body + zlib.crc32(kind + body).to_bytes(4, "big")

    folder = Path(tempfile.mkdtemp())
    pixels = np.random.default_rng(3).integers(0, 255, (40, 60, 3), np.uint8)
    ok, enc = cv2.imencode(".png", pixels)
    assert ok
    png = enc.tobytes()
    named_jpg = folder / "a_png.jpg"  # a PNG with a location note, named .jpg (a real-world case)
    named_jpg.write_bytes(png[:33] + chunk(b"tEXt", b"GPS\x0052.37 N 4.89 E") + png[33:])
    out = folder / "out.jpg"
    core.clean_photo(named_jpg, out)
    data = out.read_bytes()
    assert data[:3] == b"\xff\xd8\xff" and b"52.37" not in data and core.inspect_metadata(out) == []
    back = core.imread(out)
    assert back is not None and back.shape == pixels.shape

    ok, enc = cv2.imencode(".webp", pixels, [cv2.IMWRITE_WEBP_QUALITY, 101])  # lossless
    assert ok
    webp = enc.tobytes()
    odd = b"ZZZZ" + (16).to_bytes(4, "little") + b"secret-location!"  # a block no cleaner knows
    body = webp[12:] + odd
    tagged = folder / "tagged.webp"
    tagged.write_bytes(b"RIFF" + (len(body) + 4).to_bytes(4, "little") + b"WEBP" + body)
    out = folder / "out.webp"
    core.clean_photo(tagged, out)
    assert b"secret" not in out.read_bytes()
    back = core.imread(out)
    assert back is not None and np.array_equal(back, pixels)

    bmp = folder / "plain.bmp"
    ok, enc = cv2.imencode(".bmp", pixels)
    assert ok
    bmp.write_bytes(enc.tobytes())
    out = folder / "out.bmp"
    core.clean_photo(bmp, out)
    back = core.imread(out)
    assert back is not None and np.array_equal(back, pixels)  # saved again, the very same pixels


@test
def jpeg_clean_photo_on_a_motion_photo_file_leaves_no_metadata():
    from engine.metadata import clean_photo, metadata_found

    d = tmp()
    src = d / "motion.jpg"
    mp4 = b"\x00\x00\x00\x18ftypmp42" + b"GPS 52.37,4.90 SECRETVIDEO" * 50
    src.write_bytes(_jpeg_bytes(_picture()) + mp4)
    out = d / "IMG_0001.jpg"
    clean_photo(src, out)
    assert metadata_found(out) == [], metadata_found(out)
    data = out.read_bytes()
    assert b"ftyp" not in data and b"SECRET" not in data


@test
def ffmpeg_in_a_packaged_app_is_never_taken_from_the_path():
    import os
    from unittest import mock

    from engine import common

    bundled = tmp()  # no ffmpeg next to the app
    planted = tmp()
    (planted / common.FFMPEG_NAME).write_bytes(b"")
    with (
        mock.patch.object(common, "APP_DIR", bundled),
        mock.patch.object(common, "RESOURCE_DIR", bundled),
        mock.patch.object(common, "FROZEN", True),
        mock.patch.dict(os.environ, {"PATH": str(planted)}),
    ):
        assert common.find_ffmpeg() is None


@test
def ffmpeg_in_a_developer_run_is_found_on_the_path_only_by_absolute_folder():
    import os
    from unittest import mock

    from engine import common

    if os.environ.get("CI_SIM") == "1":  # tools/ci_sim.py replaces find_ffmpeg; a real run checks this lookup
        print("   SKIP: the no-FFmpeg simulation replaces find_ffmpeg (tools/ci_sim.py)")
        return
    bundled = tmp()
    here = tmp()  # the folder the user opened from: a planted copy must never run
    (here / common.FFMPEG_NAME).write_bytes(b"")
    cwd = os.getcwd()
    os.chdir(here)
    try:
        with (
            mock.patch.object(common, "APP_DIR", bundled),
            mock.patch.object(common, "RESOURCE_DIR", bundled),
            mock.patch.object(common, "FROZEN", False),
            mock.patch.dict(os.environ, {"PATH": os.pathsep.join(["", "."])}),
        ):
            assert common.find_ffmpeg() is None
        other = tmp()
        (other / common.FFMPEG_NAME).write_bytes(b"")
        with (
            mock.patch.object(common, "APP_DIR", bundled),
            mock.patch.object(common, "RESOURCE_DIR", bundled),
            mock.patch.object(common, "FROZEN", False),
            mock.patch.dict(os.environ, {"PATH": os.pathsep.join([".", str(other)])}),
        ):
            found = common.find_ffmpeg()
        assert found is not None and os.path.isabs(found), found
        assert os.path.samefile(found, other / common.FFMPEG_NAME), found
    finally:
        os.chdir(cwd)


@test
def a_picture_opencv_fails_on_is_read_as_none_and_written_as_failed():
    from unittest import mock

    from engine.common import imread, imwrite

    d = tmp()
    src = d / "faces é.jpg"  # a name outside the system code page: the bytes path
    src.write_bytes(cv2.imencode(".jpg", media.photo())[1].tobytes())
    assert imread(src) is not None
    with mock.patch.object(cv2, "imdecode", side_effect=MemoryError):
        assert imread(src) is None
    with mock.patch.object(cv2, "imread", side_effect=cv2.error("broken")):
        assert imread(d / "faces.jpg") is None
    with mock.patch.object(cv2, "imencode", side_effect=cv2.error("too big")):
        assert imwrite(d / "out.jpg", media.photo()) is False
    with mock.patch.object(cv2, "imencode", side_effect=MemoryError):
        assert imwrite(d / "out2.jpg", media.photo()) is False


@test
def names_never_start_with_a_dash_and_never_use_a_strange_extension():
    import random

    from engine.names import clean_custom_start, new_file_name

    assert clean_custom_start("--Family_1") == "Family_1"
    assert clean_custom_start("-") == ""
    rng = random.Random(7)
    for ext, video, want in (
        ("/../../evil.exe", False, ".jpg"),
        ("..\\..\\x.mp4", True, ".mp4"),
        (".jpg:stream", False, ".jpg"),
        ("..", True, ".mp4"),
        (".PNG", False, ".PNG"),
    ):
        name = new_file_name("phone", "", video, ext, rng=rng)
        assert name.endswith(want) and "/" not in name and "\\" not in name and ".." not in name, (ext, name)


@test
def one_locked_leftover_does_not_stop_the_others_from_being_deleted():
    import os
    from unittest import mock

    from engine import names

    d = tmp()
    for n in ("~export_1a.mp4", "~export_2b.mp4", "~export_3c.mp4"):
        (d / n).write_bytes(b"half written")
    (d / "IMG_0001.jpg").write_bytes(b"a result")  # not a leftover: never touched
    real_remove = os.remove
    calls = []

    def locked_first(path):  # the first file is "in use" (another program has it open)
        calls.append(path)
        if len(calls) == 1:
            raise PermissionError("in use")
        real_remove(path)

    with (
        mock.patch.object(os, "remove", side_effect=locked_first),
        mock.patch.object(os, "unlink", side_effect=locked_first),
    ):
        names.delete_leftovers(d)
    assert len(calls) == 3, calls
    assert len(list(d.glob("~export_*"))) == 1  # only the locked one is left
    assert (d / "IMG_0001.jpg").exists()


@test
def a_bad_photo_is_reported_and_the_batch_goes_on():
    import threading
    from unittest import mock

    from engine import export
    from engine.common import Settings

    d = tmp()
    out = d / "out"
    good = photo_file(d, "good.jpg")
    bad = d / "bad.jpg"
    bad.write_bytes(b"not a picture")
    real = export.process_image

    def flaky(path, *args, **kwargs):
        if Path(path).name == "bad.jpg":
            raise RuntimeError("disk full")
        return real(path, *args, **kwargs)

    logs = []
    with mock.patch.object(export, "process_image", side_effect=flaky):
        export.run_batch(
            "photos", d, out, Settings(), logs.append, lambda f: None, threading.Event(), files=[bad, good]
        )
    assert logs[-1] == "Done.", logs
    assert any("couldn't be read" in line for line in logs), logs
    assert any(line.startswith("[2/2]") for line in logs), logs
    assert len(list(out.iterdir())) == 1  # the good photo was saved


@test
def a_folder_named_like_a_picture_is_skipped_in_a_folder_batch():
    import threading

    from engine import export
    from engine.common import Settings

    d = tmp()
    inp = d / "in"
    inp.mkdir()
    photo_file(inp, "good.jpg")
    (inp / "fake.jpg").mkdir()
    logs = []
    export.run_batch("photos", inp, d / "out", Settings(), logs.append, lambda f: None, threading.Event())
    assert not any("fake.jpg" in line for line in logs), logs
    assert any("good.jpg" in line for line in logs), logs


@test
def only_real_srgb_profile_names_count_as_srgb():
    """A profile named like sRGB but not sRGB ("Linear sRGB", "Not sRGB") is converted, not taken as sRGB."""
    from engine import photo_io

    for name in (
        "sRGB IEC61966-2.1",
        "sRGB built-in",
        "sRGB",
        "  srgb   iec61966-2.1 ",
        "sRGB2014",
        "sRGB IEC61966-2-1 black scaled",
        "sRGB v4 ICC preference perceptual intent beta",
        "sRGB v1.31 (Canon)",
        "Nikon sRGB 4.0.0.3001",
        "GIMP built-in sRGB",
        "sRGB display profile with display hardware configuration data derived from calibration",
    ):
        assert photo_io.is_srgb(name), name
    for name in (
        "Linear sRGB",
        "Not sRGB",
        "sRGB-like Display P3",
        "Display P3",
        "Adobe RGB (1998)",
        "scRGB",
        "ProPhoto RGB",
        "Rec. 2020 (sRGB-like curve)",
        "unnamed profile",
    ):
        assert not photo_io.is_srgb(name), name
    assert not photo_io.is_srgb(None)


@test
def the_transform_cache_is_bounded_and_keyed_by_a_hash_of_the_profile():
    """The cache keeps the most recent profiles only (16), keyed by the SHA-256 of their bytes, and a profile in it is
    never built again. The profile and transform builders are stand-ins: only the cache is under test."""
    import hashlib

    from engine import photo_io

    built: list[bytes] = []
    real_profile, real_build = photo_io.ImageCms.ImageCmsProfile, photo_io.ImageCms.buildTransform
    photo_io.ImageCms.ImageCmsProfile = lambda f: f.getvalue()  # type: ignore[assignment,misc]
    photo_io.ImageCms.buildTransform = lambda src, *a, **k: (built.append(src), object())[1]  # type: ignore[assignment]
    photo_io._transforms.clear()
    try:
        profiles = [f"profile {i}".encode() for i in range(20)]
        for p in profiles:
            photo_io._transform_for(p)
        assert len(photo_io._transforms) == photo_io._TRANSFORMS_MAX == 16, len(photo_io._transforms)
        assert set(photo_io._transforms) == {hashlib.sha256(p).hexdigest() for p in profiles[-16:]}
        built.clear()
        photo_io._transform_for(profiles[-1])  # still there: no new transform
        assert built == [], built
        photo_io._transform_for(profiles[0])  # gone (the oldest): built again, and the cache stays bounded
        assert built == [profiles[0]] and len(photo_io._transforms) == 16
    finally:
        photo_io.ImageCms.ImageCmsProfile, photo_io.ImageCms.buildTransform = real_profile, real_build
        photo_io._transforms.clear()


def _whole_picture_to_srgb(img: np.ndarray, m: np.ndarray) -> np.ndarray:
    """The nclx conversion as it was before strips: the whole picture at once (the reference)."""
    v = img[..., ::-1].astype(np.float32) / 255.0
    lin = np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)
    out = np.clip(lin @ m.T.astype(np.float32), 0.0, 1.0)
    enc = np.where(out <= 0.0031308, out * 12.92, 1.055 * np.power(out, 1 / 2.4) - 0.055)
    return np.ascontiguousarray((np.clip(enc, 0, 1) * 255 + 0.5).astype(np.uint8)[..., ::-1])


@test
def nclx_conversion_in_strips_gives_the_same_pixels_with_far_less_memory():
    """Display P3 numbers (nclx): the strip-wise result is IDENTICAL to the whole-picture one (arrays compared, with
    many strips forced), and its peak memory is a fraction of the whole picture's."""
    import tracemalloc

    from engine import photo_io

    rng = np.random.default_rng(5)
    nclx = {"color_primaries": 12, "transfer_characteristics": 13}
    m = photo_io._TO_SRGB[12][1]
    img = rng.integers(0, 256, (2000, 3000, 3), dtype=np.uint8)  # 6 MP: the strips are a small part of it
    ref = _whole_picture_to_srgb(img, m)
    got, name = photo_io.nclx_to_srgb(img, nclx)
    assert name == "Display P3" and got.shape == img.shape and got.dtype == np.uint8
    assert np.array_equal(got, ref), int(np.abs(got.astype(int) - ref).max())
    real = photo_io._STRIP_VALUES
    try:
        photo_io._STRIP_VALUES = 3 * 64  # one row or a few rows per strip: many strips, odd boundaries
        small = rng.integers(0, 256, (101, 37, 3), dtype=np.uint8)
        assert np.array_equal(photo_io.nclx_to_srgb(small, nclx)[0], _whole_picture_to_srgb(small, m))
    finally:
        photo_io._STRIP_VALUES = real

    def peak(fn) -> int:
        tracemalloc.start()
        try:
            fn()
            return tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()

    before = peak(lambda: _whole_picture_to_srgb(img, m))
    after = peak(lambda: photo_io.nclx_to_srgb(img, nclx))
    print(f"   nclx peak memory: whole picture {before / 2**20:.0f} MB, strips {after / 2**20:.0f} MB "
          f"(picture {img.nbytes / 2**20:.0f} MB)")  # fmt: skip
    assert after * 3 < before, (before, after)


if __name__ == "__main__":
    failed = 0
    only = sys.argv[1:]
    for fn in tests:
        if only and not any(o in fn.__name__ for o in only):
            continue
        try:
            fn()
            print("PASS", fn.__name__)
        except Exception:
            failed += 1
            print("FAIL", fn.__name__)
            traceback.print_exc()
    print()
    print(f"{len(tests) - failed} of {len(tests)} passed" if not only else f"{failed} failed")
    sys.exit(1 if failed else 0)
