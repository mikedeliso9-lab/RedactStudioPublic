"""Metadata and colour of saved images: no EXIF, GPS, XMP, IPTC, ICC profile, comments or extra chunks, and colours
converted to sRGB (with no profile attached). Synthetic media only: drawn faces from tools/make_test_media.py and flat
colour patches, written to pytest's tmp_path. Nothing from the user's real folders is opened.

Run:  .venv/Scripts/python -m pytest tests/test_metadata.py -q

The Display P3 test profile comes from tools/make_test_media.p3_profile() (real wide-gamut bytes, never None).
"""

import sys
import zlib
from io import BytesIO
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageCms, ImageOps, PngImagePlugin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import make_test_media as media  # noqa: E402

import core  # noqa: E402

FORMATS = ["jpg", "png", "webp"]
XMP_PACKET = (
    '<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>'
    '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
    '<rdf:Description xmlns:exif="http://ns.adobe.com/exif/1.0/" exif:GPSLatitude="52,22.1N" '
    'xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/" photoshop:City="FakeCity"/>'
    "</rdf:RDF></x:xmpmeta>"
    '<?xpacket end="w"?>'
)
# Pillow keys that are picture facts, not hidden data (what Pillow reports for our own clean output)
HARMLESS_INFO = {"jfif", "jfif_density", "jfif_unit", "jfif_version", "background", "loop"}
# Allow-lists: the only chunks a saved file may contain (anything else is hidden data or an unknown extra)
PNG_ALLOWED = {"IHDR", "PLTE", "tRNS", "IDAT", "IEND"}
WEBP_ALLOWED = {"VP8 ", "VP8L", "VP8X", "ALPH"}
VP8X_METADATA_BITS = 0x20 | 0x08 | 0x04  # ICC, EXIF, XMP flags in the VP8X header


# The real Display P3 profile (built in tools/make_test_media.py, the one builder for all test media)
P3 = media.p3_profile()
SRGB = ImageCms.createProfile("sRGB")

# Colours inside sRGB that Display P3 moves (the saturated primaries clip to the same values, so they are not used)
PATCH_COLOURS = [(200, 60, 60), (60, 180, 80), (40, 60, 200), (180, 120, 90), (128, 128, 128)]


def patches(w: int = 500, h: int = 320) -> np.ndarray:
    """Flat vertical stripes of PATCH_COLOURS (RGB). No faces in them, so nothing is redacted."""
    img = np.zeros((h, w, 3), np.uint8)
    step = w // len(PATCH_COLOURS)
    for i, colour in enumerate(PATCH_COLOURS):
        img[:, i * step : (i + 1) * step] = colour
    return img


# ---------- building inputs that carry hidden data ----------


def _jpeg_insert_xmp_and_iptc(data: bytes) -> bytes:
    """Put an XMP packet (APP1) and an IPTC byline (APP13 Photoshop block) right after the JPEG start marker."""
    xmp_body = b"http://ns.adobe.com/xap/1.0/\x00" + XMP_PACKET.encode()
    dataset = b"\x1c\x02\x50" + (17).to_bytes(2, "big") + b"Test Photographer"
    resource = b"8BIM" + b"\x04\x04" + b"\x00\x00" + len(dataset).to_bytes(4, "big") + dataset
    if len(dataset) % 2:
        resource += b"\0"
    photoshop = b"Photoshop 3.0\x00" + resource
    app1 = b"\xff\xe1" + (len(xmp_body) + 2).to_bytes(2, "big") + xmp_body
    app13 = b"\xff\xed" + (len(photoshop) + 2).to_bytes(2, "big") + photoshop
    return data[:2] + app1 + app13 + data[2:]


def make_input(folder: Path, fmt: str, rgb: np.ndarray, icc: bool, orientation: int | None = None) -> Path:
    """A picture with hidden data: EXIF (GPS, camera, dates), XMP and IPTC; with a Display P3 profile if icc.
    orientation: an EXIF orientation tag (JPEG only)."""
    path = folder / f"in.{fmt}"
    im = Image.fromarray(rgb)
    exif = media.exif_bytes()
    if orientation is not None:
        tags = Image.Exif()
        tags[0x0112] = orientation
        exif = tags.tobytes()
    kwargs: dict = {"exif": exif}
    if icc:
        kwargs["icc_profile"] = P3
    if fmt == "jpg":
        im.save(path, quality=95, **kwargs)
        path.write_bytes(_jpeg_insert_xmp_and_iptc(path.read_bytes()))
    elif fmt == "png":
        info = PngImagePlugin.PngInfo()
        info.add_text("Comment", "taken near 52.0 N 4.0 E")
        info.add_text("Software", "FakeCam 3000")
        info.add_itxt("XML:com.adobe.xmp", XMP_PACKET)
        im.save(path, pnginfo=info, **kwargs)
    elif fmt == "webp":
        im.save(path, quality=95, xmp=XMP_PACKET.encode(), **kwargs)
    else:
        raise ValueError(fmt)
    return path


# ---------- reading the containers (not Pillow) ----------


def jpeg_walk(data: bytes) -> tuple[list[tuple[int, bytes]], int, bool]:
    """The header segments (marker, body), where the picture data starts, and whether an end marker was seen."""
    segments, i = [], 2
    while i + 4 <= len(data) and data[i] == 0xFF:
        marker = data[i + 1]
        if marker == 0xD9:  # end of image with no picture data
            return segments, i, True
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:  # standalone markers
            i += 2
            continue
        size = int.from_bytes(data[i + 2 : i + 4], "big")
        segments.append((marker, data[i + 4 : i + 2 + size]))
        i += 2 + size
        if marker == 0xDA:  # start of scan: the picture data follows its header
            return segments, i, False
    return segments, i, False


def _jpeg_scan_problems(data: bytes, start: int) -> list[str]:
    """Inside the picture data a marker is only FF 00 or FF D0-D7, and the file ends with FF D9 and nothing after."""
    k = start
    while k < len(data) - 1:
        if data[k] == 0xFF:
            nxt = data[k + 1]
            if nxt == 0x00 or 0xD0 <= nxt <= 0xD7:
                k += 2
                continue
            if nxt == 0xD9 and k == len(data) - 2:
                return []
            return [f"marker FF{nxt:02X} inside the picture data (byte {k})"]
        k += 1
    return ["no end-of-image marker (FF D9) at the end of the file"]


def png_walk(data: bytes) -> tuple[list[tuple[str, bytes]], int]:
    chunks, i = [], 8
    while i + 8 <= len(data):
        size = int.from_bytes(data[i : i + 4], "big")
        kind = data[i + 4 : i + 8].decode("latin-1")
        chunks.append((kind, data[i + 8 : i + 8 + size]))
        i += 12 + size
        if kind == "IEND":
            break
    return chunks, i


def webp_walk(data: bytes) -> tuple[list[tuple[str, bytes]], int, int]:
    """The chunks, the end of the last chunk, and the size the RIFF header claims (plus 8)."""
    chunks, i = [], 12
    while i + 8 <= len(data):
        size = int.from_bytes(data[i + 4 : i + 8], "little")
        chunks.append((data[i : i + 4].decode("latin-1"), data[i + 8 : i + 8 + size]))
        i += 8 + size + size % 2
    return chunks, i, int.from_bytes(data[4:8], "little") + 8


def raw_hidden_data(path: Path) -> list[str]:
    """Everything in the file's bytes that is not picture data or the allowed containers (empty if clean).
    JPEG: only APP0 JFIF and APP14 Adobe headers, no COM, nothing after the end marker or inside the picture data.
    PNG: only IHDR, PLTE, tRNS, IDAT, IEND, and nothing after IEND.
    WebP: only VP8, VP8L, VP8X (no metadata flags) and ALPH, and no bytes outside the RIFF container."""
    data = path.read_bytes()
    found: list[str] = []
    if data[:2] == b"\xff\xd8":
        segments, start, _ = jpeg_walk(data)
        for marker, body in segments:
            if marker == 0xE0 and body.startswith(b"JFIF\0"):
                continue
            if marker == 0xEE and body.startswith(b"Adobe"):
                continue
            if marker == 0xFE:
                found.append("JPEG comment (COM)")
            elif 0xE0 <= marker <= 0xEF:
                found.append(f"JPEG APP{marker - 0xE0} segment starting {body[:6]!r}")
        found += _jpeg_scan_problems(data, start)
    elif data[:8] == b"\x89PNG\r\n\x1a\n":
        chunks, end = png_walk(data)
        found += [f"PNG {kind} chunk" for kind, _ in chunks if kind not in PNG_ALLOWED]
        if not chunks or chunks[-1][0] != "IEND":
            found.append("PNG has no IEND")
        if end != len(data):
            found.append(f"{len(data) - end} bytes after the PNG end (IEND)")
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        chunks, end, riff = webp_walk(data)
        found += [f"WebP {kind.strip()} chunk" for kind, _ in chunks if kind not in WEBP_ALLOWED]
        for kind, body in chunks:
            if kind == "VP8X" and body and body[0] & VP8X_METADATA_BITS:
                found.append("WebP VP8X header sets a metadata flag (ICC, EXIF or XMP)")
        if riff != len(data) or end != len(data):
            found.append("bytes outside the WebP (RIFF) container")
    else:
        raise AssertionError(f"not a JPEG, PNG or WebP file: {path.name}")
    return found


def pillow_hidden_data(path: Path) -> list[str]:
    """What hidden data Pillow sees (empty if none)."""
    found: list[str] = []
    with Image.open(path) as im:
        for key in im.info:
            if key not in HARMLESS_INFO:
                found.append(f"info[{key!r}]")
        if len(im.getexif()):
            found.append("getexif() not empty")
    return found


def inspect_groups(path: Path) -> set[str]:
    return {item["group"] for item in core.inspect_metadata(path)}


def assert_no_hidden_data(path: Path) -> None:
    raw = raw_hidden_data(path)
    assert raw == [], f"{path.name}: bytes still hold {raw}"
    pillow = pillow_hidden_data(path)
    assert pillow == [], f"{path.name}: Pillow still sees {pillow}"
    items = core.inspect_metadata(path)
    # No "basic file facts" exemption: a saved picture should carry nothing the inspector lists
    assert items == [], f"{path.name}: inspect_metadata still lists {[(i['group'], i['name']) for i in items]}"


def assert_input_has_hidden_data(path: Path, fmt: str, icc: bool) -> None:
    """The test input really carries the hidden data, so an empty result in the output means something."""
    groups = inspect_groups(path)
    expected = {"EXIF", "GPS"} | ({"Colour profile"} if icc else set())
    if fmt == "jpg":
        expected |= {"XMP", "IPTC"}
    elif fmt == "png":
        expected |= {"XMP", "PNG text"}
    elif fmt == "webp":
        expected |= {"XMP"}
    missing = expected - groups
    assert not missing, f"test input lacks {missing}; it has {sorted(groups)}"


# ---------- colour ----------


def srgb_reference(path: Path) -> np.ndarray:
    """The picture as it should be after conversion: Pillow's own transform from the embedded Display P3 to sRGB."""
    src = Image.open(path).convert("RGB")
    out = ImageCms.profileToProfile(
        src,
        ImageCms.ImageCmsProfile(BytesIO(P3)),
        SRGB,
        renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
        flags=ImageCms.Flags.BLACKPOINTCOMPENSATION,
        outputMode="RGB",
    )
    return np.asarray(out).astype(np.int16)


def pixels(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        return np.asarray(im.convert("RGB")).astype(np.int16)


def mean_abs_per_channel(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    assert a.shape == b.shape, f"sizes differ: {a.shape} vs {b.shape}"
    return np.abs(a - b).reshape(-1, 3).mean(axis=0)


# ---------- fixtures ----------


@pytest.fixture(scope="module")
def det():
    return core.make_detector(core.Settings())


# ---------- 1. saved photos carry no hidden data ----------


@pytest.mark.parametrize("fmt", FORMATS)
def test_saved_photo_has_no_hidden_data(tmp_path, det, fmt):
    src = make_input(tmp_path, fmt, media.photo(), icc=True)
    assert_input_has_hidden_data(src, fmt, icc=True)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    s = core.Settings()
    report: dict = {}
    count = core.process_image(src, out_dir, det, s, None, None, report)
    assert count is not None, "the test photo could not be read"
    saved = Path(report["path"])
    assert saved.parent == out_dir and saved.suffix == f".{fmt}"
    assert_no_hidden_data(saved)


# ---------- 2. cleaned copies (no redaction) carry no hidden data ----------


@pytest.mark.parametrize("icc", [True, False], ids=["with-P3", "no-profile"])
@pytest.mark.parametrize("fmt", FORMATS)
def test_clean_photo_has_no_hidden_data(tmp_path, fmt, icc):
    src = make_input(tmp_path, fmt, media.photo(), icc=icc)
    assert_input_has_hidden_data(src, fmt, icc)
    out = tmp_path / f"clean.{fmt}"
    core.clean_photo(src, out)
    assert out.exists()
    assert_no_hidden_data(out)


# ---------- 3. colours become sRGB, with no profile ----------


@pytest.mark.parametrize("how", ["export", "clean"])
@pytest.mark.parametrize("fmt", ["jpg", "png"])
def test_display_p3_photo_is_saved_as_srgb(tmp_path, det, fmt, how):
    src = make_input(tmp_path, fmt, patches(), icc=True)
    raw = pixels(src)
    reference = srgb_reference(src)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    if how == "export":
        report: dict = {}
        assert core.process_image(src, out_dir, det, core.Settings(), None, None, report) == 0
        out = Path(report["path"])
    else:
        out = out_dir / f"clean.{fmt}"
        note = core.clean_photo(src, out)
        assert note and "sRGB" in note, f"no colour note from clean_photo: {note!r}"
    assert_no_hidden_data(out)
    got = pixels(out)
    tol = 3.0 if fmt == "jpg" else 1.0
    # each stripe on its own, a few pixels in from its edges (a stripe left unconverted must fail)
    step = got.shape[1] // len(PATCH_COLOURS)
    proved = 0
    for i, colour in enumerate(PATCH_COLOURS):
        inside = (slice(10, -10), slice(i * step + 10, (i + 1) * step - 10))
        diff = mean_abs_per_channel(got[inside], reference[inside])
        assert diff.max() <= tol, (
            f"stripe {colour}: not the sRGB conversion, mean abs diff per channel {diff}, limit {tol}"
        )
        # where the conversion moves this colour, the saved value is not the raw one (grey barely moves: skipped)
        shift = mean_abs_per_channel(reference[inside], raw[inside])
        if shift.max() > 5:
            moved = mean_abs_per_channel(got[inside], raw[inside])
            assert moved.max() > 5, f"stripe {colour}: colours look unconverted, diff from raw {moved}"
            proved += 1
    assert proved >= 4, f"only {proved} stripes showed the conversion; the test would be too weak"


@pytest.mark.parametrize("how", ["export", "clean"])
def test_untagged_photo_keeps_its_pixels(tmp_path, det, how):
    src = make_input(tmp_path, "png", patches(), icc=False)
    raw = pixels(src)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    if how == "export":
        report: dict = {}
        assert core.process_image(src, out_dir, det, core.Settings(), None, None, report) == 0, "faces were found"
        out = Path(report["path"])
    else:
        out = out_dir / "clean.png"
        assert core.clean_photo(src, out) is None
    assert_no_hidden_data(out)
    diff = np.abs(pixels(out) - raw).max()
    assert diff <= 1, f"an untagged photo changed colour: max difference {diff}"


# ---------- 4. EXIF orientation: turned upright, tag removed ----------


@pytest.mark.parametrize("how", ["export", "clean"])
def test_orientation_6_photo_is_saved_upright_without_the_tag(tmp_path, det, how):
    rgb = patches(w=600, h=400)  # stored 600 wide, 400 tall
    src = make_input(tmp_path, "jpg", rgb, icc=False, orientation=6)
    assert Image.open(src).size == (600, 400)
    # the upright picture, made by Pillow's own orientation handling (the reference)
    upright = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
    assert upright.size == (400, 600)
    reference = np.asarray(upright).astype(np.int16)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    if how == "export":
        report: dict = {}
        assert core.process_image(src, out_dir, det, core.Settings(), None, None, report) == 0, "faces were found"
        out = Path(report["path"])
    else:
        out = out_dir / "clean.jpg"
        note = core.clean_photo(src, out)
        assert note and "upright" in note, f"no upright note from clean_photo: {note!r}"
    assert_no_hidden_data(out)
    with Image.open(out) as im:
        assert im.size == (400, 600), f"stored {im.size}; upright should be (400, 600)"
        assert 0x0112 not in im.getexif(), "the orientation tag is still there"
    diff = mean_abs_per_channel(pixels(out), reference)
    assert diff.max() <= 3, f"not stored upright: mean abs diff per channel {diff}"


# ---------- 5. the scan itself catches each kind of hidden data (negative controls) ----------


def _jpeg_insert(data: bytes, marker: int, body: bytes) -> bytes:
    return data[:2] + b"\xff" + bytes([marker]) + (len(body) + 2).to_bytes(2, "big") + body + data[2:]


def _png_insert_before_end(data: bytes, kind: bytes, body: bytes) -> bytes:
    chunk = len(body).to_bytes(4, "big") + kind + body + zlib.crc32(kind + body).to_bytes(4, "big")
    return data[:-12] + chunk + data[-12:]


def _webp_append(data: bytes, kind: bytes, body: bytes) -> bytes:
    chunk = kind + len(body).to_bytes(4, "little") + body + (b"\0" if len(body) % 2 else b"")
    grown = data + chunk
    return grown[:4] + (len(grown) - 8).to_bytes(4, "little") + grown[8:]


NEGATIVE_CASES = [
    ("jpg", "bytes after the end of image", lambda d: d + b"\x00\x01\x02\x03"),
    ("jpg", "second image appended", lambda d: d + d),
    ("jpg", "COM comment", lambda d: _jpeg_insert(d, 0xFE, b"hello")),
    ("jpg", "APP2 MPF block", lambda d: _jpeg_insert(d, 0xE2, b"MPF\x00" + b"\0" * 8)),
    ("jpg", "APP1 Exif block", lambda d: _jpeg_insert(d, 0xE1, b"Exif\x00\x00" + b"\0" * 8)),
    ("jpg", "APP13 Photoshop block", lambda d: _jpeg_insert(d, 0xED, b"Photoshop 3.0\x00")),
    ("png", "tIME chunk", lambda d: _png_insert_before_end(d, b"tIME", bytes(7))),
    ("png", "tEXt chunk", lambda d: _png_insert_before_end(d, b"tEXt", b"a\x00b")),
    ("png", "bytes after IEND", lambda d: d + b"\x00\x00\x00\x00"),
    ("webp", "EXIF chunk", lambda d: _webp_append(d, b"EXIF", b"\0" * 8)),
    ("webp", "XMP chunk", lambda d: _webp_append(d, b"XMP ", b"<x/>")),
    ("webp", "bytes after the RIFF container", lambda d: d + b"\x00\x00"),
]


@pytest.mark.parametrize("fmt", FORMATS)
def test_plain_file_passes_the_scan(tmp_path, fmt):
    base = tmp_path / f"plain.{fmt}"
    im = Image.fromarray(patches())
    if fmt == "png":
        im.save(base)
    else:
        im.save(base, quality=95)
    assert raw_hidden_data(base) == [], "the scan flags a plain file (the control is wrong)"


@pytest.mark.parametrize("fmt,name,mutate", NEGATIVE_CASES, ids=[f"{f}-{n}" for f, n, _ in NEGATIVE_CASES])
def test_scan_flags_each_kind_of_hidden_data(tmp_path, fmt, name, mutate):
    base = tmp_path / f"plain.{fmt}"
    im = Image.fromarray(patches())
    if fmt == "png":
        im.save(base)
    else:
        im.save(base, quality=95)
    bad = tmp_path / f"bad.{fmt}"
    bad.write_bytes(mutate(base.read_bytes()))
    assert raw_hidden_data(bad), f"the scan missed: {name}"


def _box(kind: bytes, body: bytes) -> bytes:
    return (8 + len(body)).to_bytes(4, "big") + kind + body


def test_the_mp4_inspector_reads_past_a_broken_date_and_finds_xmp_and_both_header_dates(tmp_path):
    """A header date too big for a calendar must not stop the walk; the modification date and XMP in a uuid box
    (Adobe's place for it in MP4 / MOV) are listed too."""
    from engine import metadata

    epoch = metadata.MP4_EPOCH
    good = (epoch + 1_700_000_000).to_bytes(4, "big")
    mvhd = _box(b"mvhd", b"\x00\x00\x00\x00" + good + good + b"\x00" * 20)
    broken = _box(b"tkhd", b"\x01\x00\x00\x00" + (2**63).to_bytes(8, "big") + (2**63).to_bytes(8, "big") + b"\x00" * 8)
    xmp = b'<x:xmpmeta><rdf:Description exif:GPSLatitude="51,30.0N"/></x:xmpmeta>'
    uuid = _box(b"uuid", metadata.XMP_UUID + xmp)
    udta = _box(b"udta", _box(b"\xa9xyz", b"+51.5000-000.1200/"))
    path = tmp_path / "t.mp4"
    path.write_bytes(_box(b"ftyp", b"isom\x00\x00\x02\x00") + _box(b"moov", mvhd + _box(b"trak", broken) + udta) + uuid)
    items = metadata._mp4_items(path)
    names = [(i["group"], i["name"]) for i in items]
    assert ("Date", "creation date (mvhd header)") in names, names
    assert ("Date", "modification date (mvhd header)") in names, names
    assert any(i["name"] == "exif:GPSLatitude" for i in items), names
    assert any(i["where"].endswith("udta/\xa9xyz") for i in items), names  # after the broken date: still read
    assert not any("could not walk" in i["name"] for i in items), names


def test_the_mp4_inspector_lists_a_makers_own_uuid_boxes(tmp_path):
    """uuid boxes that are not XMP hold a maker's own data (camera settings, serial numbers): listed, named when known,
    with the readable text inside."""
    from engine import metadata

    sony = _box(b"uuid", bytes.fromhex("55534D5421D24FCEBB88695CFAC9C740") + b"\x00\x01serial 1234567\x00\x00")
    other = _box(b"uuid", bytes(range(16)) + b"\x00\x00\x00\x00")
    path = tmp_path / "t.mp4"
    path.write_bytes(_box(b"ftyp", b"isom\x00\x00\x02\x00") + _box(b"moov", sony) + other)
    items = [i for i in metadata._mp4_items(path) if i["group"] == "MP4 box"]
    assert any(i["name"] == "Sony camera data (USMT)" and "serial 1234567" in i["value"] for i in items), items
    assert any(i["name"].startswith("a maker's own data box (uuid 000102") and i["value"] == "4 bytes" for i in items)


def test_a_tag_value_over_several_lines_does_not_hide_the_tags_after_it(monkeypatch):
    from engine import metadata

    stderr = (
        "Input #0, mov,mp4, from 'x.mp4':\n"
        "  Metadata:\n"
        "    comment         : first line\n"
        "    second line without a colon\n"
        "                    : third line\n"
        "    location        : +51.5000-000.1200/\n"
        "  Duration: 00:00:01.00\n"
    )

    class Done:
        returncode = 1
        stderr = ""

    Done.stderr = stderr
    monkeypatch.setattr(metadata, "find_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(metadata.subprocess, "run", lambda *a, **k: Done())
    found = metadata.video_metadata_found("x.mp4")
    assert found is not None and "GPS location" in found, found
