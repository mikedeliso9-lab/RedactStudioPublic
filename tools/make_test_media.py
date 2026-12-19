"""Synthetic test media: drawn faces (no real people), with fake hidden data (GPS, camera, dates) so the
metadata removal can be checked. Never use real people's photos or videos for testing.

Run:  python tools/make_test_media.py <output folder>
Makes: faces.jpg (3 faces, EXIF with GPS, camera and date), faces.png, faces_p3.jpg (a real Display P3 profile,
       see p3_profile()), walk.mp4 (1920x1080, 30 fps, 8 s, 2 moving faces, sound, location / device / date tags).
"""

import shutil
import struct
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

SKIN = [(160, 190, 235), (120, 160, 210), (90, 120, 170), (185, 205, 240)]  # BGR


def background(w, h, seed=0):
    """A soft gradient with a few shapes, so the picture is not plain."""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    img = np.zeros((h, w, 3), np.float32)
    img[..., 0] = 90 + 60 * x / w
    img[..., 1] = 110 + 50 * y / h
    img[..., 2] = 70 + 40 * (x + y) / (w + h)
    for _ in range(12):
        c = tuple(int(v) for v in rng.integers(40, 200, 3))
        p = (int(rng.integers(0, w)), int(rng.integers(0, h)))
        cv2.rectangle(img, p, (p[0] + int(rng.integers(40, w // 4)), p[1] + int(rng.integers(40, h // 4))), c, -1)
    img = cv2.GaussianBlur(img, (0, 0), 3)
    return np.clip(img, 0, 255).astype(np.uint8)


def draw_face(img, cx, cy, size, skin=0, tilt=0.0):
    """A simple drawn face (head, hair, eyes, brows, nose, mouth, shading), about size pixels wide."""
    s = size / 100.0
    col = SKIN[skin % len(SKIN)]
    dark = tuple(int(c * 0.55) for c in col)
    layer = np.zeros_like(img)
    mask = np.zeros(img.shape[:2], np.uint8)

    def pt(dx, dy):
        r = np.radians(tilt)
        return (int(cx + (dx * np.cos(r) - dy * np.sin(r)) * s), int(cy + (dx * np.sin(r) + dy * np.cos(r)) * s))

    def ax(a, b):
        return (max(1, int(a * s)), max(1, int(b * s)))

    # neck and shoulders
    cv2.rectangle(layer, pt(-18, 50), pt(18, 90), dark, -1)
    cv2.ellipse(layer, pt(0, 120), ax(95, 45), tilt, 180, 360, (60, 50, 40), -1)
    # hair behind, head
    cv2.ellipse(layer, pt(0, -8), ax(56, 70), tilt, 0, 360, (30, 35, 45), -1)
    cv2.ellipse(layer, pt(0, 5), ax(48, 62), tilt, 0, 360, col, -1)
    cv2.ellipse(layer, pt(0, -42), ax(50, 30), tilt, 180, 360, (30, 35, 45), -1)
    # ears
    for side in (-1, 1):
        cv2.ellipse(layer, pt(side * 48, 8), ax(8, 14), tilt, 0, 360, col, -1)
    # eyes: whites, iris, pupil; brows
    for side in (-1, 1):
        cv2.ellipse(layer, pt(side * 19, -2), ax(11, 6), tilt, 0, 360, (240, 240, 240), -1)
        cv2.circle(layer, pt(side * 19, -2), max(1, int(5 * s)), (70, 60, 40), -1)
        cv2.circle(layer, pt(side * 19, -2), max(1, int(2.5 * s)), (10, 10, 10), -1)
        cv2.line(layer, pt(side * 9, -16), pt(side * 30, -14), (40, 40, 50), max(1, int(4 * s)))
    # nose shading and mouth
    cv2.line(layer, pt(0, 0), pt(-4, 20), dark, max(1, int(3 * s)))
    cv2.ellipse(layer, pt(0, 22), ax(7, 4), tilt, 0, 180, dark, -1)
    cv2.ellipse(layer, pt(0, 36), ax(16, 6), tilt, 0, 180, (60, 60, 150), -1)
    cv2.ellipse(layer, pt(0, 34), ax(16, 3), tilt, 0, 360, (80, 80, 170), -1)
    cv2.ellipse(mask, pt(0, 5), ax(60, 75), tilt, 0, 360, 255, -1)
    cv2.rectangle(mask, pt(-18, 50), pt(18, 90), 255, -1)
    cv2.ellipse(mask, pt(0, 120), ax(95, 45), tilt, 180, 360, 255, -1)
    layer = cv2.GaussianBlur(layer, (0, 0), max(0.6, 0.8 * s))
    m = (cv2.GaussianBlur(mask, (0, 0), 1.0).astype(np.float32) / 255.0)[..., None]
    img[:] = (img * (1 - m) + layer * m).astype(np.uint8)


FACES = [(520, 520, 260, 0, -6), (1080, 470, 220, 1, 4), (1500, 600, 170, 2, 0)]


def photo(w=1920, h=1200):
    img = background(w, h, 1)
    for cx, cy, size, skin, tilt in FACES:
        draw_face(img, cx, cy, size, skin, tilt)
    return img


def exif_bytes():
    """EXIF with GPS location, camera make / model, serial, owner and dates (all fake)."""
    from PIL import Image

    exif = Image.Exif()
    exif[0x010F] = "FakeCam"
    exif[0x0110] = "Model T-1000"
    exif[0x0132] = "2026:01:02 03:04:05"
    exif[0x013B] = "Test Artist"
    gps = {1: "N", 2: (52.0, 22.0, 11.0), 3: "E", 4: (4.0, 53.0, 7.0)}
    exif[0x8825] = gps
    ifd = exif.get_ifd(0x8769)
    ifd[0x9003] = "2026:01:02 03:04:05"
    ifd[0xA431] = "SN-0000-FAKE"
    return exif.tobytes()


def _s15(value: float) -> bytes:
    """A signed 15.16 fixed-point number (ICC)."""
    return struct.pack(">i", round(value * 65536))


def _xyz_tag(x: float, y: float, z: float) -> bytes:
    return b"XYZ " + b"\0" * 4 + _s15(x) + _s15(y) + _s15(z)


def _curve_tag(gamma: float) -> bytes:
    return b"curv" + b"\0" * 4 + struct.pack(">I", 1) + struct.pack(">H", round(gamma * 256))


def _desc_tag(text: str) -> bytes:
    utf = text.encode("utf-16-be")
    return b"mluc" + b"\0" * 4 + struct.pack(">II", 1, 12) + b"enUS" + struct.pack(">II", len(utf), 28) + utf


def p3_profile() -> bytes:
    """A real Display P3 ICC profile: a matrix / TRC profile with the Display P3 colourants (D50-adapted, ICC PCS)
    and gamma 2.2. Built by hand here (Pillow only makes sRGB), so a picture tagged with it really is wide gamut and
    converting it to sRGB really moves its saturated colours. Always returns the profile bytes."""
    tags = [
        (b"desc", _desc_tag("Display P3 (test profile)")),
        (b"wtpt", _xyz_tag(0.9642, 1.0, 0.8249)),
        (b"rXYZ", _xyz_tag(0.515121, 0.241196, -0.001053)),
        (b"gXYZ", _xyz_tag(0.291977, 0.692245, 0.041793)),
        (b"bXYZ", _xyz_tag(0.157150, 0.066561, 0.784037)),
    ]
    tags += [(sig, _curve_tag(2.2)) for sig in (b"rTRC", b"gTRC", b"bTRC")]
    header = (
        b"\0" * 4  # size (filled in below)
        + b"\0" * 4  # preferred CMM
        + b"\x02\x10\x00\x00"  # version 2.1
        + b"mntr"  # display device
        + b"RGB "  # colour space
        + b"XYZ "  # connection space
        + struct.pack(">6H", 2026, 1, 1, 0, 0, 0)  # date
        + b"acsp"
        + b"\0" * (4 + 4 + 4 + 4 + 8 + 4)  # platform, flags, manufacturer, model, attributes, intent
        + _s15(0.9642)
        + _s15(1.0)
        + _s15(0.8249)  # D50 illuminant
        + b"\0" * (4 + 16 + 28)  # creator, id, reserved
    )
    assert len(header) == 128
    table = struct.pack(">I", len(tags))
    offset = 128 + 4 + 12 * len(tags)
    body = b""
    for sig, data in tags:
        table += sig + struct.pack(">II", offset + len(body), len(data))
        body += data + b"\0" * (-len(data) % 4)
    icc = header + table + body
    return struct.pack(">I", len(icc)) + icc[4:]


def make(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    from PIL import Image

    img = photo()
    rgb = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    rgb.save(out / "faces.jpg", quality=95, exif=exif_bytes())
    rgb.save(out / "faces.png", exif=exif_bytes())
    rgb.save(out / "faces_p3.jpg", quality=95, icc_profile=p3_profile(), exif=exif_bytes())
    make_video(out / "walk.mp4")
    return out


def make_video(path, w=1920, h=1080, fps=30, seconds=8):
    temp = path.with_name("walk_raw.avi")
    writer = cv2.VideoWriter(str(temp), cv2.VideoWriter.fourcc(*"MJPG"), fps, (w, h))
    base = background(w, h, 2)
    n = fps * seconds
    for i in range(n):
        frame = base.copy()
        t = i / n
        draw_face(frame, int(300 + 1100 * t), 520, 240, 0, 6 * np.sin(t * 6))
        if i > fps:  # a second face comes in after 1 s
            draw_face(frame, int(1650 - 500 * t), int(450 + 60 * np.sin(t * 4)), 180, 1, 0)
        cv2.putText(frame, f"{i:04d}", (40, h - 40), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (240, 240, 240), 2)
        writer.write(frame)
    writer.release()
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        temp.replace(path.with_suffix(".avi"))
        return
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(temp),
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={seconds}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "20",
            "-c:a",
            "aac",
            "-shortest",
            "-metadata",
            "location=+52.3676+004.9041/",
            "-metadata",
            "creation_time=2026-01-02T03:04:05Z",
            "-metadata",
            "make=FakeCam",
            "-metadata",
            "model=Model T-1000",
            "-metadata",
            "com.apple.quicktime.location.ISO6709=+52.3676+004.9041/",
            "-movflags",
            "use_metadata_tags",
            str(path),
        ],
        check=True,
    )
    temp.unlink()


# ---------- HEIC (test photos only): the app reads HEIC but never writes it, and no encoder is bundled ----------


def _box(kind, payload):
    import struct

    return struct.pack(">I", 8 + len(payload)) + kind + payload


def _full(kind, version, flags, payload):
    return _box(kind, bytes([version]) + flags.to_bytes(3, "big") + payload)


def _nals(stream):
    """The NAL units of an Annex B HEVC stream."""
    out, i, n = [], 0, len(stream)
    starts = []
    while i < n - 3:
        if stream[i : i + 3] == b"\x00\x00\x01":
            starts.append(i + 3)
            i += 3
        else:
            i += 1
    for k, s in enumerate(starts):
        e = starts[k + 1] - 3 if k + 1 < len(starts) else n
        nal = stream[s:e].rstrip(b"\x00") if k + 1 < len(starts) else stream[s:e]
        out.append(nal)
    return out


def make_heic(path, img, exif=None, rotate=0, nclx=None):
    """A HEIC photo of `img` (BGR): one HEVC still (the bundled FFmpeg's x265, run as a separate program) in a HEIF
    container written here, with an Exif item (fake GPS etc.) and `rotate` (0 / 90 / 180 / 270 degrees counter-
    clockwise, the HEIF irot property). Synthetic test media only."""
    import struct
    import tempfile

    ffmpeg = shutil.which("ffmpeg") or str(Path(__file__).resolve().parent.parent / "ffmpeg.exe")
    h, w = img.shape[:2]
    with tempfile.TemporaryDirectory() as tmp:
        png, raw = Path(tmp) / "in.png", Path(tmp) / "out.hevc"
        cv2.imwrite(str(png), img)
        subprocess.run([ffmpeg, "-hide_banner", "-v", "error", "-y", "-i", str(png), "-frames:v", "1", "-pix_fmt",
                        "yuv420p", "-c:v", "libx265", "-x265-params", "log-level=error:keyint=1:repeat-headers=1",
                        "-f", "hevc", str(raw)], check=True)  # fmt: skip
        nals = _nals(raw.read_bytes())
    params = {32: [], 33: [], 34: []}
    picture = b""
    for nal in nals:
        kind = (nal[0] >> 1) & 0x3F
        if kind in params:
            if nal not in params[kind]:
                params[kind].append(nal)
        elif kind < 32:
            picture += struct.pack(">I", len(nal)) + nal
    sps = params[33][0]
    ptl = sps[3:15]  # profile_tier_level (12 bytes) after the NAL header and the first SPS byte
    hvcc = bytes([1]) + ptl[:1] + ptl[1:5] + ptl[5:11] + ptl[11:12]
    hvcc += b"\xf0\x00" + b"\xfc" + b"\xfd" + b"\xf8" + b"\xf8" + b"\x00\x00" + b"\x0f"  # 4:2:0, 8 bit, 4-byte lengths
    arrays = b""
    for kind in (32, 33, 34):
        arrays += bytes([0x80 | kind]) + struct.pack(">H", len(params[kind]))
        for nal in params[kind]:
            arrays += struct.pack(">H", len(nal)) + nal
    hvcc += bytes([3]) + arrays
    props = [_box(b"hvcC", hvcc), _full(b"ispe", 0, 0, struct.pack(">II", w, h))]
    if rotate:
        props.append(_box(b"irot", bytes([(rotate // 90) % 4])))
    if nclx:  # (colour primaries, transfer, matrix: ITU-T H.273 numbers; limited range, as FFmpeg encodes it)
        props.append(_box(b"colr", b"nclx" + struct.pack(">HHHB", nclx[0], nclx[1], nclx[2], 0x00)))
    ipco = _box(b"ipco", b"".join(props))
    assoc = [1 | 0x80, 2] + list(range(3, len(props) + 1))
    assoc = [a | 0x80 if props[(a & 0x7F) - 1][4:8] in (b"hvcC", b"irot") else a for a in assoc]
    ipma = _full(b"ipma", 0, 0, struct.pack(">IHB", 1, 1, len(assoc)) + bytes(assoc))
    exif_data = None
    if exif:
        tiff = exif[6:] if exif.startswith(b"Exif\x00\x00") else exif
        exif_data = struct.pack(">I", 0) + tiff
    items = [_full(b"infe", 2, 0, struct.pack(">HH", 1, 0) + b"hvc1" + b"\x00")]
    if exif_data:
        items.append(_full(b"infe", 2, 0, struct.pack(">HH", 2, 0) + b"Exif" + b"\x00"))
    iinf = _full(b"iinf", 0, 0, struct.pack(">H", len(items)) + b"".join(items))
    iref = _full(b"iref", 0, 0, _box(b"cdsc", struct.pack(">HHH", 2, 1, 1))) if exif_data else b""
    hdlr = _full(b"hdlr", 0, 0, b"\x00" * 4 + b"pict" + b"\x00" * 12 + b"\x00")
    pitm = _full(b"pitm", 0, 0, struct.pack(">H", 1))
    datas = [picture] + ([exif_data] if exif_data else [])

    def build(base):
        entries, at = b"", base
        for n, d in enumerate(datas, 1):
            entries += struct.pack(">HHHII", n, 0, 1, at, len(d))  # item, data ref, one extent (offset, length)
            at += len(d)
        iloc = _full(b"iloc", 0, 0, bytes([0x44, 0x00]) + struct.pack(">H", len(datas)) + entries)
        meta = _full(b"meta", 0, 0, hdlr + pitm + iloc + iinf + iref + _box(b"iprp", ipco + ipma))
        ftyp = _box(b"ftyp", b"heic" + b"\x00\x00\x00\x00" + b"mif1heic")
        return ftyp + meta

    head = build(0)
    head = build(len(head) + 8)  # (the data's place, once the header's length is known)
    Path(path).write_bytes(head + _box(b"mdat", b"".join(datas)))
    return Path(path)


if __name__ == "__main__":
    print(make(sys.argv[1] if len(sys.argv) > 1 else "test_media"))
