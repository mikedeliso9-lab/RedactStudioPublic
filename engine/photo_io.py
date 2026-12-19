"""Reading and saving photos: colours converted to sRGB, saved with no metadata and no colour profile."""

from __future__ import annotations

import hashlib
import re
import threading
from collections import OrderedDict
from io import BytesIO
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageCms

from engine.common import HEIF_EXTENSIONS, PathLike, imread, imwrite, os_path
from engine.names import finish, temp_name

# ---------- color: convert every photo to standard sRGB ----------
#
# Phones and cameras often save photos in a wider color space (Display P3,
# Adobe RGB) and attach a color profile saying so. Saved files carry no profile
# (it can identify a device or a calibrated workstation), so the colors are
# converted to sRGB first. sRGB is what every screen and app assumes when there
# is no profile, so the photo looks right everywhere with nothing attached.
# Pillow is REQUIRED (never optional): without it colours would be saved unconverted, and hidden data could not be
# read or removed. A copy without it fails at start, not quietly.
_SRGB = ImageCms.createProfile("sRGB")

_TRANSFORMS_MAX = 16  # profiles kept ready (least recently used go first: a few profiles per session at most)
_transforms: OrderedDict[str, ImageCms.ImageCmsTransform] = OrderedDict()  # key: SHA-256 of the profile's bytes
_transforms_lock = threading.Lock()  # photos load on several threads
_HEIF = {}


def heif_ready() -> bool:
    """HEIC / HEIF photos (iPhones and many Android phones): Pillow reads them through pi-heif (libheif + libde265,
    LGPL, DECODE ONLY: no HEVC encoder is bundled). False if pi-heif is not installed."""
    if "ok" not in _HEIF:
        try:
            import pi_heif

            pi_heif.register_heif_opener()
            _HEIF["ok"] = True
        except Exception:
            _HEIF["ok"] = False
    return _HEIF["ok"]


def is_heif(path: PathLike) -> bool:
    return Path(path).suffix.lower() in HEIF_EXTENSIONS


def read_heif(path: PathLike) -> np.ndarray | None:
    """A HEIC / HEIF photo as BGR, upright (libheif applies the file's own rotation and mirroring), or None."""
    got = read_heif_with_colours(path)
    return got[0] if got is not None else None


def read_heif_with_colours(path: PathLike):
    """(BGR picture, nclx colour description or None). A HEIF file describes its colours either with an ICC profile
    (handled like any photo's) or with "nclx" numbers (ITU-T H.273): primaries, transfer, matrix."""
    got = _read_heif(path)
    return (got[0], got[1]) if got is not None else None


def _read_heif(path: PathLike) -> tuple[np.ndarray, Any, bytes | None] | None:
    """(BGR picture, nclx or None, ICC profile bytes or None) from ONE open of the file, or None."""
    if not heif_ready():
        return None
    try:
        with Image.open(os_path(path)) as im:
            icc = im.info.get("icc_profile") or None
            nclx = im.info.get("nclx_profile") if not icc else None
            rgb = np.asarray(im.convert("RGB"))
        return np.ascontiguousarray(rgb[..., ::-1]), nclx, icc
    except Exception:
        return None


# nclx colour primaries (H.273) -> the 3x3 matrix to sRGB / BT.709 primaries (linear light, D65 white)
_TO_SRGB = {
    12: (
        "Display P3",
        np.array([[1.2249401, -0.2249404, 0.0], [-0.0420569, 1.0420571, 0.0], [-0.0196376, -0.0786361, 1.0982735]]),
    ),  # fmt: skip
    9: (
        "BT.2020",
        np.array(
            [
                [1.6604910, -0.5876411, -0.0728499],
                [-0.1245505, 1.1328999, -0.0083494],
                [-0.0181508, -0.1005789, 1.1187297],
            ]
        ),
    ),  # fmt: skip
}
_SDR_TRANSFERS = {
    1,
    6,
    13,
    14,
    15,
}  # BT.709 / BT.601 / sRGB / BT.2020 SDR (HDR stills, PQ 16 / HLG 18: left as they are)


def nclx_to_srgb(img: np.ndarray, nclx) -> tuple[np.ndarray, str | None]:
    """Convert a picture whose colours are given as nclx primaries (Display P3, BT.2020) to sRGB: the transfer curve
    undone, the primaries changed in linear light, out-of-range colours clipped (as relative colorimetric does), the
    sRGB curve again. Returns (picture, the colour space's name) or (the picture unchanged, None)."""
    if not nclx:
        return img, None
    get = nclx.get if isinstance(nclx, dict) else lambda k, d=None: getattr(nclx, k, d)
    primaries, transfer = int(get("color_primaries", 2) or 2), int(get("transfer_characteristics", 13) or 13)
    if primaries not in _TO_SRGB or transfer not in _SDR_TRANSFERS:
        return img, None
    name, m = _TO_SRGB[primaries]
    m32 = m.T.astype(np.float32)
    h, w = img.shape[0], img.shape[1]
    out = np.empty((h, w, 3), np.uint8)
    rows = max(1, _STRIP_VALUES // max(1, w * 3))  # strips of rows: the float copies are a few MB, whatever the size
    for y in range(0, h, rows):
        out[y : y + rows] = _to_srgb_rows(img[y : y + rows], m32)[..., ::-1]
    return out, name


_STRIP_VALUES = 1 << 21  # values per strip of nclx_to_srgb: 2 M float32 = 8 MB per working copy


def _to_srgb_rows(part: np.ndarray, m32: np.ndarray) -> np.ndarray:
    """RGB uint8 of a strip of BGR pixels, converted (the same arithmetic as the whole picture: per pixel, row by row)."""
    v = part[..., ::-1].astype(np.float32) / 255.0
    lin = np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)
    out = np.clip(lin @ m32, 0.0, 1.0)
    enc = np.where(out <= 0.0031308, out * 12.92, 1.055 * np.power(out, 1 / 2.4) - 0.055)
    return (np.clip(enc, 0, 1) * 255 + 0.5).astype(np.uint8)


def color_profile(path: PathLike) -> tuple[bytes | None, str | None]:
    """Returns (profile bytes, name) for a photo's color profile, or (None, None)."""
    if is_heif(path):
        heif_ready()
    try:
        with Image.open(os_path(path)) as im:
            icc = im.info.get("icc_profile")
    except Exception:
        return None, None
    return _named_profile(icc)


def _named_profile(icc: bytes | None) -> tuple[bytes | None, str | None]:
    """(icc, its description) for a profile read from a file, or (None, None) when there is none or it can't be read."""
    if not icc:
        return None, None
    try:
        name = ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(BytesIO(icc))).strip()
        return icc, name or "unnamed profile"
    except Exception:
        return None, None


# A profile counts as sRGB when its description names sRGB (cameras, phones and systems write many variants:
# "sRGB IEC61966-2.1", "sRGB2014", "sRGB v1.31 (Canon)", "Nikon sRGB 4.0.0.3001", "GIMP built-in sRGB"...) and none of
# these words, which mean it is NOT plain sRGB and must be converted ("Linear sRGB", "Not sRGB", scRGB, "sRGB-like
# Display P3", Adobe / ProPhoto / Rec. 2020 names...).
_NOT_SRGB_WORDS = ("linear", "not", "non", "scrgb", "extended", "like", "p", "adobe", "prophoto", "rec", "bt", "dci")


def is_srgb(name: str | None) -> bool:
    """True for a profile whose description names sRGB and no word that makes it something else."""
    if name is None:
        return False
    text = " ".join(name.lower().split())
    if "srgb" not in text:
        return False
    words = re.findall(r"[a-z]+", text)
    return not any(w in words for w in _NOT_SRGB_WORDS) and "scrgb" not in text


def _transform_for(icc: bytes) -> ImageCms.ImageCmsTransform:
    """The transform from this profile to sRGB: built once per profile (keyed by a SHA-256 of its bytes), the most
    recent few kept."""
    key = hashlib.sha256(icc).hexdigest()
    with _transforms_lock:
        transform = _transforms.get(key)
        if transform is not None:
            _transforms.move_to_end(key)
            return transform
    source = ImageCms.ImageCmsProfile(BytesIO(icc))
    transform = ImageCms.buildTransform(
        source,
        _SRGB,
        "RGB",
        "RGB",
        renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
        flags=ImageCms.Flags.BLACKPOINTCOMPENSATION,
    )
    with _transforms_lock:
        _transforms[key] = transform
        _transforms.move_to_end(key)
        while len(_transforms) > _TRANSFORMS_MAX:
            _transforms.popitem(last=False)
    return transform


def to_srgb(img: np.ndarray, icc: bytes) -> np.ndarray:
    """Convert a BGR image from the color space described by icc to sRGB.
    Uses relative colorimetric with black point compensation (the usual
    choice for photos, and Photoshop's default)."""
    transform = _transform_for(icc)
    rgb = Image.fromarray(np.ascontiguousarray(img[..., ::-1]))
    rgb = ImageCms.applyTransform(rgb, transform)
    return np.ascontiguousarray(np.asarray(rgb)[..., ::-1])


def load_photo(path: PathLike) -> tuple[np.ndarray | None, str | None]:
    """Read a photo as a BGR image in sRGB, upright. Returns (image, note).
    note says what was done about color, or None if nothing was needed."""
    if is_heif(path):
        got = _read_heif(path)  # (one open: the picture and its profile come from the same read)
        if got is None:
            return None, None
        img, nclx, heif_icc = got
        if nclx:  # (colours given as numbers, not a profile: some phones' HEIC)
            img, space = nclx_to_srgb(img, nclx)
            return img, (f"colors converted from {space} to sRGB" if space else None)
        icc, name = _named_profile(heif_icc)
    else:
        img = imread(path)
        if img is None:
            return None, None
        icc, name = color_profile(path)
    if icc is None or is_srgb(name):
        return img, None
    try:
        return to_srgb(img, icc), f"colors converted from {name} to sRGB"
    except Exception:
        return img, f"could not convert colors from {name}; saved as they are"


def save_photo(out_path: PathLike, img: np.ndarray) -> None:
    """Save at high quality, with no metadata and no color profile."""
    suffix = Path(out_path).suffix.lower()
    params = []
    if suffix in (".jpg", ".jpeg"):
        params = [cv2.IMWRITE_JPEG_QUALITY, 97]
        if hasattr(cv2, "IMWRITE_JPEG_SAMPLING_FACTOR"):  # full color detail
            params += [cv2.IMWRITE_JPEG_SAMPLING_FACTOR, cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444]
    elif suffix == ".webp":
        params = [cv2.IMWRITE_WEBP_QUALITY, 97]
    elif suffix == ".png":
        params = [cv2.IMWRITE_PNG_COMPRESSION, 6]
    temp = temp_name(out_path)
    try:
        if not imwrite(temp, img, params):
            raise ValueError("could not save the file")
        finish(temp, out_path)
    finally:
        temp.unlink(missing_ok=True)
