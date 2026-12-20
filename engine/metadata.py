"""Hidden data: finding it, removing it, checking saved files, and the metadata inspector."""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np

from engine.common import HEIF_EXTENSIONS, VIDEO_EXTENSIONS, PathLike, ffmpeg_input, find_ffmpeg, imread, os_path
from engine.names import finish, temp_name
from engine.photo_io import BytesIO, Image, ImageCms, color_profile, is_srgb, load_photo, save_photo

# ---------- metadata (location, camera, dates...) ----------
#
# Blurred files never carry metadata: OpenCV writes only the picture, and FFmpeg
# is told to drop everything. These helpers report what an original contained,
# and make metadata-free copies without blurring (and, unless the colors need
# converting to sRGB, without re-compressing).

EXIF_TAG_LABELS = {
    0x8825: "GPS location",
    0x010F: "camera make",
    0x0110: "camera model",
    0x0132: "date",
    0x9003: "date taken",
    0x013B: "artist",
    0x8298: "copyright",
    0xA430: "owner name",
    0xA431: "camera serial number",
    0x0131: "editing software",
}


def _exif_labels(data):
    """Read the tag numbers from an EXIF (TIFF) block and name the ones that matter."""
    found = set()
    try:
        if data[:6] == b"Exif\x00\x00":
            data = data[6:]
        order = "<" if data[:2] == b"II" else ">"

        def u16(o):
            return int.from_bytes(data[o : o + 2], "little" if order == "<" else "big")

        def u32(o):
            return int.from_bytes(data[o : o + 4], "little" if order == "<" else "big")

        seen = set()
        todo = [u32(4)]
        while todo:
            offset = todo.pop()
            if offset in seen or offset <= 0 or offset + 2 > len(data):
                continue
            seen.add(offset)
            for i in range(min(u16(offset), 500)):
                entry = offset + 2 + i * 12
                if entry + 12 > len(data):
                    break
                tag = u16(entry)
                if tag in EXIF_TAG_LABELS:
                    found.add(EXIF_TAG_LABELS[tag])
                if tag in (0x8769, 0xA005):  # more EXIF tags stored elsewhere
                    todo.append(u32(entry + 8))
        if not found:
            found.add("camera settings")
    except Exception:
        found.add("camera settings")
    return found


AFTER_END = "a second picture or a video stored with the photo"
THUMBNAIL = "a small copy of the photo (thumbnail)"


def _jpeg_labels(data: bytes) -> set:
    found, i, n = set(), 2, len(data)
    while i + 4 <= n:
        if data[i] != 0xFF:
            break
        marker = data[i + 1]
        if marker == 0xFF:  # (fill byte)
            i += 1
            continue
        if 0xD0 <= marker <= 0xD7 or marker == 0x01:  # (no length)
            i += 2
            continue
        if marker == 0xD9:  # the end of the picture: anything after it is hidden data too
            if data[i + 2 :].strip(b"\x00"):
                found.add(AFTER_END)
            break
        size = int.from_bytes(data[i + 2 : i + 4], "big")
        if size < 2 or i + 2 + size > n:  # a broken length: stop here, never read past the end
            break
        body = data[i + 4 : i + 2 + size]
        if marker == 0xE1 and body.startswith(b"Exif"):
            found |= _exif_labels(body)
        elif marker == 0xE1:
            found.add("XMP data (editing history, sometimes location)")
        elif marker == 0xED:
            found.add("IPTC data (captions, names, place)")
        elif marker == 0xFE:
            found.add("comments")
        elif marker == 0xE2 and body.startswith(b"MPF"):
            found.add(AFTER_END)
        elif marker == 0xE0 and (body.startswith(b"JFXX") or (body.startswith(b"JFIF") and body[12:14].strip(b"\x00"))):
            found.add(THUMBNAIL)  # a small copy of the picture, never redacted
        elif marker == 0xE2 and not body.startswith(b"ICC_PROFILE"):
            found.add("other application data")
        elif 0xE3 <= marker <= 0xEF and not (marker == 0xEE and body.startswith(b"Adobe")):
            found.add("other application data")
        i += 2 + size
        if marker == 0xDA:  # a scan: skip its picture data to the next block
            i = _scan_end(data, i)
    return found


def _png_labels(data: bytes) -> set:
    found, i = set(), 8
    while i + 8 <= len(data):
        size, kind = int.from_bytes(data[i : i + 4], "big"), data[i + 4 : i + 8]
        if kind == b"eXIf":
            found |= _exif_labels(data[i + 8 : i + 8 + size])
        elif kind in (b"tEXt", b"zTXt", b"iTXt"):
            found.add("text notes (software, dates, sometimes descriptions)")
        elif kind == b"tIME":
            found.add("date")
        i += 12 + size
        if kind == b"IEND":
            break
    return found


def _webp_labels(data: bytes) -> set:
    found, i = set(), 12
    while i + 8 <= len(data):
        kind, size = data[i : i + 4], int.from_bytes(data[i + 4 : i + 8], "little")
        if kind == b"EXIF":
            found |= _exif_labels(data[i + 8 : i + 8 + size])
        elif kind == b"XMP ":
            found.add("XMP data (editing history, sometimes location)")
        i += 8 + size + size % 2
    return found


def metadata_found(path: PathLike) -> list[str]:
    """A list of the kinds of metadata in a photo, in plain words. Empty if none. Goes by what the file IS (its
    first bytes, as clean_photo), reads every block of it (also after a JPEG's first scan, and anything after its
    end), and never reads past a block's end. (Also the check after saving: check_saved.)"""
    path = Path(path)
    found = set()
    try:
        if path.suffix.lower() in HEIF_EXTENSIONS:
            found |= _heif_labels(path)
        else:
            data = Path(os_path(path)).read_bytes()
            kind = photo_kind(data)
            if kind == "jpeg":
                found |= _jpeg_labels(data)
            elif kind == "png":
                found |= _png_labels(data)
            elif kind == "webp":
                found |= _webp_labels(data)
    except OSError:
        return []
    _, profile = color_profile(path)
    if profile:
        found.add(f"color profile ({profile})")
    order = ["GPS location"]
    return sorted(found, key=lambda x: (x not in order, x))


# The JPEG blocks a picture needs (kept by name, never "anything but metadata"): the frame headers SOF0-15 with the
# Huffman tables (C4) and arithmetic conditioning (CC) but not the reserved C8, quantization tables (DB), number of
# lines (DC), restart interval (DD), hierarchical progression (DE) and expand reference (DF). Scans (DA) are handled
# on their own.
JPEG_DECODING = frozenset([*range(0xC0, 0xC8), *range(0xC9, 0xD0), 0xDB, 0xDC, 0xDD, 0xDE, 0xDF])


def _scan_end(data, i):
    """Where the compressed picture data that starts at i ends: at the next marker (0xFF followed by anything but
    0x00, a stuffed 0xFF, or a restart marker 0xD0-0xD7, which belong to the data)."""
    n = len(data)
    while True:
        i = data.find(b"\xff", i)
        if i < 0 or i + 1 >= n:
            return n
        nxt = data[i + 1]
        if nxt == 0x00 or 0xD0 <= nxt <= 0xD7:
            i += 2
        elif nxt == 0xFF:  # (fill byte before a marker)
            i += 1
        else:
            return i


def _clean_jpeg(data):
    """Keep only the picture: the blocks needed to decode it, the JFIF header (without its thumbnail) and the Adobe
    block (needed for some colors). Every other extra block goes, also between the scans of a progressive JPEG, and
    NOTHING after the picture's end (Motion Photo videos, MPF / Ultra HDR second pictures, any appended data).
    No re-compression: the picture data is copied as it is."""
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    out = bytearray(data[:2])
    i, n = 2, len(data)
    scans = 0
    while i + 2 <= n:
        if data[i] != 0xFF:
            raise ValueError("unexpected JPEG layout")
        marker = data[i + 1]
        if marker == 0xFF:  # fill byte
            i += 1
            continue
        if marker in (0xD9, 0xD8):  # the end of the picture (or a second picture starting): nothing after it is kept
            break
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:  # (markers without a length)
            out += data[i : i + 2]
            i += 2
            continue
        if i + 4 > n:
            raise ValueError("unexpected JPEG layout")
        size = int.from_bytes(data[i + 2 : i + 4], "big")
        if size < 2 or i + 2 + size > n:
            raise ValueError("unexpected JPEG layout")
        block = data[i : i + 2 + size]
        if marker == 0xDA:  # start of a scan: its header, then the compressed data up to the next marker
            end = _scan_end(data, i + 2 + size)
            out += data[i:end]
            i = end
            scans += 1
            continue
        if marker == 0xE0 and block[4:9] == b"JFIF\x00" and size >= 16:
            # "JFIF\0", version, units, density, then a thumbnail size of 0 x 0 (its thumbnail, if any, is dropped)
            out += b"\xff\xe0" + (16).to_bytes(2, "big") + block[4:16] + b"\x00\x00"
        elif marker == 0xEE and block[4:9] == b"Adobe" and size >= 14:  # needed to show some colors correctly
            # only its 12 bytes ("Adobe", version, flags, colour transform): anything appended to it is dropped
            out += b"\xff\xee" + (14).to_bytes(2, "big") + block[4:16]
        elif marker in JPEG_DECODING:  # only the blocks needed to decode the picture; every other kind is dropped
            out += block
        i += 2 + size
    if not scans:  # (no picture data at all: a cut-off or broken file)
        raise ValueError("unexpected JPEG layout")
    out += b"\xff\xd9"
    return bytes(out)


PNG_KEEP = {
    b"IHDR",
    b"PLTE",
    b"IDAT",
    b"IEND",
    b"tRNS",
    b"gAMA",
    b"cHRM",
    b"sRGB",
    b"sBIT",
    b"pHYs",
    b"acTL",
    b"fcTL",
    b"fdAT",
    b"bKGD",
}


def _clean_png(data):
    out = bytearray(data[:8])
    i = 8
    while i + 8 <= len(data):
        size = int.from_bytes(data[i : i + 4], "big")
        kind = data[i + 4 : i + 8]
        if kind in PNG_KEEP:
            out += data[i : i + 12 + size]
        i += 12 + size
        if kind == b"IEND":
            break
    return bytes(out)


WEBP_KEEP = frozenset([b"VP8 ", b"VP8L", b"VP8X", b"ALPH", b"ANIM", b"ANMF"])  # the picture; nothing else is kept


def _clean_webp(data):
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("not a WebP file")
    out = bytearray()
    end = min(len(data), 8 + int.from_bytes(data[4:8], "little"))  # bytes after the RIFF's end are never kept
    i = 12
    while i + 8 <= end:
        kind = data[i : i + 4]
        size = int.from_bytes(data[i + 4 : i + 8], "little")
        if i + 8 + size > end:
            raise ValueError("a damaged WebP block")
        chunk = bytearray(data[i : i + 8 + size + size % 2])
        if kind == b"VP8X":
            chunk[8] &= ~(0x20 | 0x08 | 0x04) & 0xFF  # no longer has a profile, EXIF or XMP
        if kind in WEBP_KEEP:
            out += chunk
        i += 8 + size + size % 2
    return b"RIFF" + (len(out) + 4).to_bytes(4, "little") + b"WEBP" + bytes(out)


def is_sideways(path: PathLike) -> bool:
    """True if the photo is stored turned or mirrored, with a "rotate this"
    instruction in its metadata (phones do this a lot)."""
    try:
        with Image.open(os_path(path)) as im:
            return im.getexif().get(0x0112) in range(2, 9)
    except Exception:  # Pillow not installed or could not tell: compare the pixels instead
        stored = imread(path, cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
        upright = imread(path)
        return stored is not None and upright is not None and not np.array_equal(stored, upright)


def _heif_blocks(path):
    """A HEIC / HEIF photo's EXIF and XMP blocks and colour profile (bytes or None each)."""
    from engine.photo_io import heif_ready

    if not heif_ready():
        return None, None, None
    try:
        from PIL import Image

        with Image.open(os_path(path)) as im:
            return im.info.get("exif"), im.info.get("xmp"), im.info.get("icc_profile")
    except Exception:
        return None, None, None


def _heif_labels(path):
    exif, xmp, _icc = _heif_blocks(path)
    found = set()
    if exif:
        found |= _exif_labels(exif)
    if xmp:
        found.add("XMP data (editing history, sometimes location)")
    return found


SAVED_KIND = {".jpg": "jpeg", ".jpeg": "jpeg", ".png": "png", ".webp": "webp"}  # names whose bytes are cleaned in place


def photo_kind(data: bytes) -> str:
    """ "jpeg", "png" or "webp" from a file's first bytes, else "" (BMP, anything else, or not a picture)."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return ""


def clean_photo(path: PathLike, out_path: PathLike) -> str | None:
    """Save a copy with all metadata removed, color profile included.
    If the photo is stored sideways, it is turned upright first, because the
    "rotate this" instruction is metadata and gets removed. If it uses a wider
    color space than sRGB, its colors are converted. In both cases it is saved
    again at high quality. Otherwise the picture is untouched.
    Returns a note about what was done, or None."""
    icc, name = color_profile(path)
    sideways = is_sideways(path)
    heif = Path(path).suffix.lower() in HEIF_EXTENSIONS  # (always written again: the app saves HEIF as JPG)
    if heif or sideways or (icc is not None and not is_srgb(name)):
        img, note = load_photo(path)
        if img is None:
            raise ValueError("could not read the file")
        save_photo(out_path, img)
        if sideways:
            note = "turned upright" + (f", {note}" if note else "")
        return note
    data = Path(os_path(path)).read_bytes()
    kind = photo_kind(data)  # what the file IS (its first bytes), never what its name says
    if kind == "" or kind != SAVED_KIND.get(Path(out_path).suffix.lower()):
        # BMP (its header can carry a colour profile), a name that doesn't match the content, or a kind with no
        # cleaner here: the pixels only, saved again in the saved name's format (nothing else is carried over; a
        # misnamed transparent or animated file keeps its colours and first picture only)
        img, note = load_photo(path)
        if img is None:
            raise ValueError("could not read the file")
        save_photo(out_path, img)
        return note
    data = {"jpeg": _clean_jpeg, "png": _clean_png, "webp": _clean_webp}[kind](data)
    temp = temp_name(out_path)
    try:
        Path(os_path(temp)).write_bytes(data)
        finish(temp, out_path)
    finally:
        temp.unlink(missing_ok=True)
    return None


def clean_video(path: PathLike, final: PathLike, log: Callable[[str], None]) -> bool:
    """Copy a video without its metadata (location, dates, device), keeping quality. Needs FFmpeg."""
    ffmpeg = find_ffmpeg()
    if ffmpeg is None:
        log("  Skipped: videos need ffmpeg.exe to be cleaned. Put it in the same folder as RedactStudio.exe.")
        return False
    temp = temp_name(final)
    result = subprocess.run(
        [
            ffmpeg,
            "-nostdin",
            "-y",
            "-loglevel",
            "error",
            *ffmpeg_input(path),
            "-map",
            "0:V",  # capital V: the video, never an attached picture (cover art, a thumbnail: a photo of its own)
            "-map",
            "0:a?",
            "-c",
            "copy",
            "-map_metadata",
            "-1",
            "-map_chapters",
            "-1",
            "-fflags",
            "+bitexact",
            "-flags:v",
            "+bitexact",
            "-flags:a",
            "+bitexact",
            str(temp),
        ],
        capture_output=True,
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        temp.unlink(missing_ok=True)
        log("  This video couldn't be cleaned (it may be damaged). It was skipped; your original is unchanged.")
        return False
    finish(temp, final)
    return True


VIDEO_TAG_LABELS = (  # (part of a tag name, what the user sees); the first match wins
    ("location", "GPS location"),
    ("iso6709", "GPS location"),
    ("gps", "GPS location"),
    ("make", "device make"),
    ("model", "device model"),
    ("serial", "device serial number"),
    ("software", "editing software"),
    ("encoder", "editing software"),
    ("creation_time", "date"),
    ("date", "date"),
    ("artist", "artist"),
    ("author", "artist"),
    ("copyright", "copyright"),
    ("comment", "comments"),
    ("title", "title"),
    ("description", "comments"),
)
VIDEO_TAG_IGNORE = {
    "major_brand",
    "minor_version",
    "compatible_brands",
    "handler_name",
    "vendor_id",
    "language",
    "duration",
    "timecode",
}


def video_metadata_found(path: PathLike) -> list[str] | None:
    """A list of the kinds of hidden data in a video, in plain words (empty if none). Read with FFmpeg;
    None if FFmpeg is missing or the file can't be read."""
    ffmpeg = find_ffmpeg()
    if ffmpeg is None:
        return None
    try:
        # With no output file FFmpeg only describes the input, every tag included (and exits with 1)
        result = subprocess.run(
            [ffmpeg, "-hide_banner", "-nostdin", *ffmpeg_input(path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if "Input #0" not in result.stderr:
        return None
    found = set()
    in_tags = False
    for line in result.stderr.splitlines():
        stripped = line.strip()
        if stripped.startswith("Metadata:"):
            in_tags, depth = True, len(line) - len(line.lstrip())
            continue
        if in_tags and len(line) - len(line.lstrip()) <= depth:
            in_tags = False
        if not in_tags:
            continue
        if ":" not in stripped or stripped.startswith(":"):
            continue  # the next line of a value written over several lines: its tag is already counted
        key, value = (part.strip() for part in stripped.split(":", 1))
        key = key.lower()
        if key in VIDEO_TAG_IGNORE:
            continue
        # FFmpeg's own name for itself (Lavf..., Lavc...) is not hidden data about the person or device
        if key in ("encoder", "software") and value.lower().startswith(("lavf", "lavc")):
            continue
        found.add(next((name for part, name in VIDEO_TAG_LABELS if part in key), "other tags"))
    order = ["GPS location"]
    return sorted(found, key=lambda x: (x not in order, x))


def check_saved(path: PathLike) -> tuple[bool, list[str]]:
    """The check after saving: the SAVED file is read again. A photo must open and carry no hidden data
    and no colour profile; a video must open, have frames, and carry no location, device or date tags.
    Returns (passed, findings): plain words for what was wrong (empty when it passed)."""
    path = Path(path)
    findings = []
    if not path.is_file():
        return False, ["the saved file isn't there (it may have been moved or deleted right after saving)"]
    if path.suffix.lower() in VIDEO_EXTENSIONS:
        cap = cv2.VideoCapture(str(path))
        ok = cap.isOpened() and cap.read()[0]
        cap.release()
        if not ok:
            findings.append("the saved video can't be played back")
        found = video_metadata_found(path)
        if found is None:
            if find_ffmpeg() is not None:
                findings.append("the saved video couldn't be checked for hidden data")
        else:
            findings += [f"still contains: {f}" for f in found]
    else:
        if imread(path) is None:
            findings.append("the saved photo can't be opened again")
        findings += [f"still contains: {f}" for f in metadata_found(path)]
    return not findings, findings


def describe_removed(path: PathLike) -> str:
    found = metadata_found(path)
    if found:
        return "  Hidden data removed: " + ", ".join(found) + "."
    return "  There was no hidden data to remove."


# ---------- metadata inspector: every hidden item in a photo or video, in plain names ----------

IPTC_NAMES = {
    (2, 5): "title",
    (2, 15): "category",
    (2, 25): "keywords",
    (2, 40): "special instructions",
    (2, 55): "date created",
    (2, 60): "time created",
    (2, 62): "digital creation date",
    (2, 80): "byline (author)",
    (2, 85): "author's title",
    (2, 90): "city",
    (2, 92): "sub-location",
    (2, 95): "state / province",
    (2, 100): "country code",
    (2, 101): "country",
    (2, 103): "job reference",
    (2, 105): "headline",
    (2, 110): "credit",
    (2, 115): "source",
    (2, 116): "copyright notice",
    (2, 118): "contact",
    (2, 120): "caption",
    (2, 122): "caption writer",
}
MP4_CONTAINERS = {b"moov", b"trak", b"mdia", b"minf", b"udta", b"edts", b"dinf", b"stbl"}
MP4_NAMES = {
    "\xa9xyz": "location",
    "loci": "location",
    "\xa9mak": "device make",
    "\xa9mod": "device model",
    "\xa9day": "date",
    "\xa9too": "encoder / software",
    "\xa9swr": "software",
    "\xa9ART": "artist",
    "\xa9cmt": "comment",
    "\xa9nam": "title",
    "cprt": "copyright",
    "\xa9enc": "encoded by",
}
MP4_EPOCH = 2082844800  # seconds from 1904-01-01 (QuickTime's start) to 1970-01-01
MP4_DEPTH = 16  # boxes nested deeper than this are not walked (a damaged or crafted file can't recurse for ever)
XMP_UUID = bytes.fromhex("BE7ACFCB97A942E89C71999491E3AFAC")  # the uuid box that holds XMP in MP4 / MOV
# Other uuid boxes are a maker's own data (camera settings, serial numbers, 360-degree video): listed by the inspector
UUID_NAMES = {
    bytes.fromhex("50524F4621D24FCEBB88695CFAC9C740"): "Sony camera profile (PROF)",
    bytes.fromhex("55534D5421D24FCEBB88695CFAC9C740"): "Sony camera data (USMT)",
    bytes.fromhex("85C0B687820F11E08111F4CE462B6A48"): "Canon camera data",
    bytes.fromhex("FFCC8263F8554A938814587A02521FDD"): "360-degree video data",
}


def _item(group, name, value, where):
    return {"group": group, "name": name, "value": value, "where": where}


def _short(value, limit=80):
    text = value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "..."


def _exif_items(data, where):
    """Every tag in an EXIF block, with its plain name (Pillow's tag tables) and value."""
    from PIL import ExifTags

    items = []
    try:
        if data[:6] == b"Exif\x00\x00":
            data = data[6:]
        exif = Image.Exif()
        exif.load(data)
        groups = [("EXIF", dict(exif), ExifTags.TAGS)]
        for ifd, label, names in (
            (0x8769, "EXIF", ExifTags.TAGS),
            (0x8825, "GPS", ExifTags.GPSTAGS),
            (0xA005, "EXIF", ExifTags.TAGS),
        ):
            try:
                sub = exif.get_ifd(ifd)
            except Exception:
                sub = {}
            if sub:
                groups.append((label, sub, names))
        for label, tags, names in groups:
            for tag, value in tags.items():
                if label == "EXIF" and tag in (0x8769, 0x8825, 0xA005):
                    continue
                items.append(_item(label, names.get(tag, f"tag 0x{tag:04X}"), _short(value), where))
    except Exception:
        items.append(_item("EXIF", "EXIF block (could not be read in full)", "", where))
    return items


def _xmp_items(data, where):
    """The fields in an XMP packet (names like exif:GPSLatitude, xmp:CreateDate)."""
    import re

    text = data.decode("utf-8", "replace") if isinstance(data, bytes) else data
    items, seen = [], set()
    pairs = re.findall(r'([A-Za-z][\w.-]*:[A-Za-z][\w.-]*)="([^"]*)"', text)
    pairs += re.findall(r"<([A-Za-z][\w.-]*:[A-Za-z][\w.-]*)>([^<]+)</\1>", text)
    for name, value in pairs:
        if name.startswith(("xmlns:", "rdf:", "x:", "xml:")) or name in seen:
            continue
        seen.add(name)
        items.append(_item("XMP", name, _short(value), where))
    return items or [_item("XMP", "XMP packet", f"{len(text)} characters", where)]


def _iptc_items(data, where):
    """IPTC records (captions, names, places) inside a Photoshop 8BIM block."""
    items = []
    i = data.find(b"8BIM")
    while 0 <= i < len(data) - 12:
        rid = int.from_bytes(data[i + 4 : i + 6], "big")
        n = data[i + 6]
        j = i + 7 + n + ((n + 1) % 2)
        size = int.from_bytes(data[j : j + 4], "big")
        body = data[j + 4 : j + 4 + size]
        if rid == 0x0404:
            k = 0
            while k + 5 <= len(body) and body[k] == 0x1C:
                rec, ds = body[k + 1], body[k + 2]
                ln = int.from_bytes(body[k + 3 : k + 5], "big")
                if (rec, ds) not in ((1, 90), (2, 0)):
                    items.append(
                        _item(
                            "IPTC",
                            IPTC_NAMES.get((rec, ds), f"IPTC {rec}:{ds}"),
                            _short(body[k + 5 : k + 5 + ln]),
                            where,
                        )
                    )
                k += 5 + ln
        else:
            items.append(_item("Photoshop", f"resource 0x{rid:04X}", f"{size} bytes", where))
        i = data.find(b"8BIM", j + 4 + size + (size % 2))
    return items or [_item("IPTC", "Photoshop block", f"{len(data)} bytes", where)]


def _icc_items(icc, where):
    try:
        name = ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(BytesIO(icc))).strip() if ImageCms else ""
    except Exception:
        name = ""
    return [_item("Colour profile", "ICC profile", name or f"{len(icc)} bytes", where)]


def _jpeg_items(data):
    items, icc, i = [], b"", 2
    while i + 4 <= len(data) and data[i] == 0xFF:
        marker = data[i + 1]
        if marker in (0xDA, 0xD9):
            break
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        size = int.from_bytes(data[i + 2 : i + 4], "big")
        body = data[i + 4 : i + 2 + size]
        where = f"JPEG APP{marker - 0xE0}" if 0xE0 <= marker <= 0xEF else f"JPEG 0x{marker:02X}"
        if marker == 0xE1 and body.startswith(b"Exif"):
            items += _exif_items(body, where)
        elif marker == 0xE1 and body.startswith(b"http://ns.adobe.com/xap/1.0/"):
            items += _xmp_items(body.split(b"\x00", 1)[-1], where)
        elif marker == 0xE1:
            items.append(_item("XMP", "extended XMP / other APP1 block", f"{size} bytes", where))
        elif marker == 0xED:
            items += _iptc_items(body, where)
        elif marker == 0xE2 and body.startswith(b"ICC_PROFILE"):
            icc += body[14:]
        elif marker == 0xFE:
            items.append(_item("Comment", "comment", _short(body), where))
        elif (marker == 0xE0 and body.startswith(b"JFIF")) or (marker == 0xEE and body.startswith(b"Adobe")):
            pass  # the standard header / colour flag: needed to show the picture, not hidden data
        elif 0xE0 <= marker <= 0xEF:
            items.append(_item("Other", f"application block APP{marker - 0xE0}", _short(body[:24]), where))
        i += 2 + size
    if icc:
        items += _icc_items(icc, "JPEG APP2")
    return items


PNG_TEXT_MAX = 16 << 20  # bytes: the most one compressed PNG text or profile is unpacked to


def _png_items(data):
    import zlib

    def inflate(raw):
        # At most PNG_TEXT_MAX: a few bytes can unpack to gigabytes (a crafted file must not fill the memory)
        try:
            z = zlib.decompressobj()
            out = z.decompress(raw, PNG_TEXT_MAX)
            return b"(compressed)" if z.unconsumed_tail or not z.eof else out
        except Exception:
            return b"(compressed)"

    items, i = [], 8
    while i + 8 <= len(data):
        size = int.from_bytes(data[i : i + 4], "big")
        kind = data[i + 4 : i + 8]
        body = data[i + 8 : i + 8 + size]
        where = "PNG " + kind.decode("latin-1")
        if kind == b"tEXt":
            key, _, value = body.partition(b"\x00")
            items.append(_item("PNG text", _short(key), _short(value), where))
        elif kind == b"zTXt":
            key, _, rest = body.partition(b"\x00")
            items.append(_item("PNG text", _short(key), _short(inflate(rest[1:])), where))
        elif kind == b"iTXt":
            key, _, rest = body.partition(b"\x00")
            parts = rest[2:].split(b"\x00", 2)
            value = parts[2] if len(parts) == 3 else b""
            if rest[:1] == b"\x01":
                value = inflate(value)
            if key == b"XML:com.adobe.xmp":
                items += _xmp_items(value, where)
            else:
                items.append(_item("PNG text", _short(key), _short(value), where))
        elif kind == b"eXIf":
            items += _exif_items(body, where)
        elif kind == b"tIME" and len(body) >= 7:
            y = int.from_bytes(body[:2], "big")
            items.append(
                _item("Date", "last changed", f"{y}-{body[2]:02d}-{body[3]:02d} {body[4]:02d}:{body[5]:02d}", where)
            )
        elif kind == b"iCCP":
            name, _, rest = body.partition(b"\x00")
            icc = inflate(rest[1:])
            items += (
                _icc_items(icc, where)
                if icc != b"(compressed)"
                else [_item("Colour profile", "ICC profile", _short(name), where)]
            )
        i += 12 + size
        if kind == b"IEND":
            break
    return items


def _webp_items(data):
    items, i = [], 12
    while i + 8 <= len(data):
        kind = data[i : i + 4]
        size = int.from_bytes(data[i + 4 : i + 8], "little")
        body = data[i + 8 : i + 8 + size]
        where = "WebP " + kind.decode("latin-1").strip()
        if kind == b"EXIF":
            items += _exif_items(body, where)
        elif kind == b"XMP ":
            items += _xmp_items(body, where)
        elif kind == b"ICCP":
            items += _icc_items(body, where)
        i += 8 + size + size % 2
    return items


def _mp4_items(path):
    """Walk the boxes of an MP4 / MOV: user data and location boxes, and the dates stored in the headers."""
    import datetime

    items = []

    def date(seconds, label, name, where):
        """A header date, if it is a real one (a damaged value never stops the walk)."""
        if seconds <= MP4_EPOCH // 2:
            return
        try:
            when = datetime.datetime.fromtimestamp(seconds - MP4_EPOCH, datetime.timezone.utc)
        except (OverflowError, OSError, ValueError):
            items.append(_item("Date", f"{label} ({name} header)", "an impossible value", where))
            return
        items.append(_item("Date", f"{label} ({name} header)", when.strftime("%Y-%m-%d %H:%M:%S UTC"), where))

    def walk(f, start, end, trail):
        if len(trail) > MP4_DEPTH:
            return
        pos = start
        while pos + 8 <= end:
            f.seek(pos)
            head = f.read(8)
            size, kind = int.from_bytes(head[:4], "big"), head[4:8]
            header = 8
            if size == 1:
                size, header = int.from_bytes(f.read(8), "big"), 16
            elif size == 0:
                size = end - pos
            if size < header or pos + size > end:
                return
            name = kind.decode("latin-1")
            where = "MP4 " + "/".join(trail + [name])
            if kind in (b"mvhd", b"tkhd", b"mdhd"):
                body = f.read(min(size - header, 32))
                if body[:1] == b"\x01" and len(body) >= 20:  # version 1: 64-bit dates
                    date(int.from_bytes(body[4:12], "big"), "creation date", name, where)
                    date(int.from_bytes(body[12:20], "big"), "modification date", name, where)
                elif len(body) >= 12:
                    date(int.from_bytes(body[4:8], "big"), "creation date", name, where)
                    date(int.from_bytes(body[8:12], "big"), "modification date", name, where)
            elif kind == b"uuid" and size - header >= 16:
                f.seek(pos + header)
                uid = f.read(16)
                if uid == XMP_UUID:  # XMP (Adobe's place for it in MP4 / MOV): read like a photo's
                    items.extend(_xmp_items(f.read(min(size - header - 16, 4 << 20)), where))
                else:  # a maker's own box: named when known, with the readable text it holds
                    body = f.read(min(size - header - 16, 400))
                    text = re.sub(rb"[^\x20-\x7e]+", b" ", body).strip()
                    name = UUID_NAMES.get(uid, "a maker's own data box (uuid " + uid.hex() + ")")
                    items.append(_item("MP4 box", name, _short(text) or f"{size - header - 16} bytes", where))
            elif kind == b"meta":
                f.seek(pos + header)
                skip = 4 if f.read(4) == b"\x00\x00\x00\x00" else 0  # sometimes version + flags come first
                walk(f, pos + header + skip, pos + size, trail + [name])
            elif kind in MP4_CONTAINERS or kind == b"ilst":
                walk(f, pos + header, pos + size, trail + [name])
            elif trail and trail[-1] in ("udta", "ilst", "meta") and kind not in (b"hdlr", b"free", b"keys"):
                body = f.read(min(size - header, 200))
                items.append(_item("MP4 box", MP4_NAMES.get(name, name), _short(body.strip(b"\x00")[-60:]), where))
            pos += size

    try:
        with open(os_path(path), "rb") as f:
            walk(f, 0, f.seek(0, 2), [])
    except Exception:
        items.append(_item("MP4 box", "could not walk the file's boxes", "", "MP4"))
    return items


def _video_tag_items(path):
    """Every tag FFmpeg reports (the file's and each stream's)."""
    ffmpeg = find_ffmpeg()
    if ffmpeg is None:
        return [_item("Note", "ffmpeg.exe is missing", "video tags can't be listed", "")]
    try:
        result = subprocess.run(
            [ffmpeg, "-hide_banner", "-nostdin", *ffmpeg_input(path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return []
    items, where, in_tags, depth = [], "file", False, 0
    for line in result.stderr.splitlines():
        stripped = line.strip()
        if stripped.startswith("Stream #"):
            where = "stream " + stripped.split()[1].rstrip(":").split("(")[0].split("[")[0].lstrip("#")
        if stripped.startswith("Metadata:"):
            in_tags, depth = True, len(line) - len(line.lstrip())
            continue
        if in_tags and (len(line) - len(line.lstrip()) <= depth or ":" not in stripped):
            in_tags = False
        if in_tags:
            key, value = (p.strip() for p in stripped.split(":", 1))
            items.append(_item("Video tag", key, _short(value), "FFmpeg " + where))
    return items


def inspect_metadata(path: PathLike) -> list[dict]:
    """Every hidden item in a photo or video: a list of {"group", "name", "value", "where"} in plain names."""
    path = Path(path)
    if path.suffix.lower() in VIDEO_EXTENSIONS:
        items = _video_tag_items(path)
        if path.suffix.lower() in (".mp4", ".mov", ".m4v"):
            items += _mp4_items(path)
        return items
    if path.suffix.lower() in HEIF_EXTENSIONS:
        exif, xmp, icc = _heif_blocks(path)
        items = _exif_items(exif, "HEIF Exif item") if exif else []
        items += _xmp_items(xmp, "HEIF XMP item") if xmp else []
        items += _icc_items(icc, "HEIF colour property") if icc else []
        return items
    data = path.read_bytes()
    if data[:2] == b"\xff\xd8":
        return _jpeg_items(data)
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return _png_items(data)
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return _webp_items(data)
    return []


def metadata_diff(before: PathLike, after: PathLike) -> dict[str, list[dict]]:
    """Before / after cleaning: {"removed", "kept", "added"}, items matched by group and name."""

    def key(item):
        return item["group"], item["name"]

    a = {key(i): i for i in inspect_metadata(before)}
    b = {key(i): i for i in inspect_metadata(after)}
    return {
        "removed": [a[k] for k in a if k not in b],
        "kept": [b[k] for k in b if k in a],
        "added": [b[k] for k in b if k not in a],
    }
