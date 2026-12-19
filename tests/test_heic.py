"""HEIC / HEIF photos (1.3 Part B, item 3): opened directly (pi-heif: libheif + libde265, decode only), upright, in
sRGB; their EXIF (GPS...) is listed by the inspector and removed from what is saved; saved results are JPG; nothing
GPL is bundled for it. Synthetic HEIC files (tools/make_test_media.make_heic).

Run:  .venv\\Scripts\\python tests/test_heic.py [words in test names]
"""

import os
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from hard_exit import hard_exit  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("REDACTSTUDIO_DEV", None)
os.environ["REDACTSTUDIO_ANIMATIONS"] = "0"
os.environ.setdefault("REDACTSTUDIO_SOUND", "null")
os.environ["REDACTSTUDIO_DATA"] = tempfile.mkdtemp(prefix="rs_test_heic_")  # never the user's real folders

import make_test_media  # noqa: E402
import numpy as np  # noqa: E402

import core  # noqa: E402
from engine import photo_io  # noqa: E402

tests = []
MEDIA = Path(tempfile.mkdtemp(prefix="rs_heic_media_"))
PHOTO = make_test_media.photo()


def test(fn):
    tests.append(fn)
    return fn


def heic(name="faces.heic", rotate=0):
    path = MEDIA / name
    if not path.exists():
        make_test_media.make_heic(path, PHOTO, exif=make_test_media.exif_bytes(), rotate=rotate)
    return path


@test
def a_heic_photo_opens_upright_with_its_picture():
    img, _note = core.load_photo(heic())
    assert img is not None
    assert img is not None and img.shape == PHOTO.shape
    assert np.abs(img.astype(int) - PHOTO).mean() < 2.0
    turned, _ = core.load_photo(heic("turned.heic", rotate=90))
    assert turned is not None
    assert turned.shape == (PHOTO.shape[1], PHOTO.shape[0], 3)  # the file's own rotation is applied
    assert np.abs(turned.astype(int) - np.rot90(PHOTO, 1)).mean() < 2.0


@test
def colours_given_as_display_p3_numbers_are_converted_to_srgb():
    """Some phones describe a HEIC photo's colours with nclx numbers (Display P3), not an ICC profile: converted to
    sRGB like a profile would be (grey stays grey; a P3 colour gets the more vivid sRGB values it really is)."""
    img = np.zeros((64, 128, 3), np.uint8)
    img[:, :64] = (128, 128, 128)
    img[:, 64:] = (50, 100, 200)  # (BGR) an orange
    path = MEDIA / "p3.heic"
    make_test_media.make_heic(path, img, nclx=(12, 13, 6))
    out, note = core.load_photo(path)
    assert out is not None
    assert note == "colors converted from Display P3 to sRGB", note
    grey, orange = out[32, 32].astype(int), out[32, 96].astype(int)
    assert np.abs(grey - 128).max() <= 3, grey
    b, g, r = orange
    assert r > 200 + 2 and b < 50 - 2, orange  # more saturated in sRGB
    plain = MEDIA / "srgb.heic"
    make_test_media.make_heic(plain, img, nclx=(1, 13, 6))  # BT.709 / sRGB primaries: nothing to convert
    out2, note2 = core.load_photo(plain)
    assert out2 is not None
    assert note2 is None and np.abs(out2[32, 96].astype(int) - (50, 100, 200)).max() <= 3


@test
def its_hidden_data_is_listed_and_inspected():
    found = core.metadata_found(heic())
    assert "GPS location" in found, found
    items = core.inspect_metadata(heic())
    names = " ".join(f"{i['name']} {i['value']}" for i in items)
    assert "FakeCam" in names and "SN-0000-FAKE" in names, names
    assert any("GPS" in i["name"] or "GPS" in i["group"] for i in items), items


@test
def saved_results_are_clean_jpgs_with_the_faces_redacted():
    out = Path(tempfile.mkdtemp(prefix="rs_heic_out_"))
    s = core.Settings()
    report = {}
    faces = core.process_image(heic(), out, core.make_detector(s), s, report=report)
    saved = Path(report["path"])
    assert faces and faces >= 2, faces
    assert saved.suffix == ".jpg" and saved.exists()
    assert core.metadata_found(saved) == [], core.metadata_found(saved)
    ok, findings = core.check_saved(saved)
    assert ok, findings
    # "Remove hidden data only": also a clean JPG
    clean = core.saved_path(out, s, False, ".heic")
    assert clean.suffix == ".jpg"
    core.clean_photo(heic(), clean)
    assert core.metadata_found(clean) == [] and cast(np.ndarray, core.load_photo(clean)[0]).shape == PHOTO.shape


@test
def the_bundled_heif_reader_decodes_only_and_has_no_gpl_encoder():
    import pi_heif

    info = pi_heif.libheif_info()
    assert set(info["decoders"]) == {"libde265"}, info
    assert not [e for e in info["encoders"] if e != "mask"], info  # ("mask" is libheif's own, not HEVC)
    folder = Path(pi_heif.__file__).resolve().parent.parent
    dlls = [p.name.lower() for p in folder.glob("*.dll")] + [p.name.lower() for p in folder.glob("pi_heif*/*.dll")]
    assert not [d for d in dlls if "x265" in d or "aom" in d or "kvazaar" in d], dlls


@test
def a_heic_photo_is_not_turned_away_when_the_reader_is_there():
    from studio import messages

    path = heic()
    for name in ("IMG_1.heic", "IMG_1.HEIF", "IMG_1.hif"):
        same = path.with_name(name)
        same.write_bytes(path.read_bytes())
        assert messages.why_not(same) is None, (name, messages.why_not(same))
    old = messages.heif_ready
    try:
        messages.heif_ready = lambda: False  # a copy without the reader says so, calmly
        assert "iPhone photo" in str(messages.why_not(path)), messages.why_not(path)
    finally:
        messages.heif_ready = old


@test
def the_app_opens_a_heic_photo_and_exports_it():
    from PySide6.QtCore import QCoreApplication

    from studio.app import App

    a: Any = App(["test"])
    a.studio.setPref("tutorial_seen", True)
    a.studio.setPref("advanced", True)
    w = a.workspace
    w.openFiles([str(heic())])
    end = time.time() + 60
    while time.time() < end and not (w.loaded and not w.busy and w.hiddenCount >= 2):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    assert w.loaded and w.hiddenCount >= 2, (w.loaded, w.hiddenCount)
    w.exportCurrent()
    end = time.time() + 120
    while time.time() < end and not (a.queue._model.rows and a.queue._model.rows[-1]["status"] in ("done", "failed")):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    row = a.queue._model.rows[-1]
    assert row["status"] == "done", row
    assert row["receipt"]["outPath"].endswith(".jpg")


@test
def a_heif_photo_with_a_colour_profile_is_opened_once():
    """The picture and its ICC profile come from ONE read of the file (it used to be opened a second time for the
    profile). A stand-in file object gives an sRGB profile, so nothing is converted."""
    from PIL import Image as PILImage
    from PIL import ImageCms

    srgb_icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    opened: list[object] = []
    real_open = photo_io.Image.open

    class Stand:
        info = {"icc_profile": srgb_icc}

        def __enter__(self) -> "Stand":
            return self

        def __exit__(self, *exc: object) -> bool:
            return False

        def convert(self, mode: str) -> PILImage.Image:
            return PILImage.fromarray(np.ascontiguousarray(PHOTO[..., ::-1]))  # RGB, as libheif gives it

    def fake_open(*a: Any, **k: Any) -> Stand:
        opened.append(a)
        return Stand()

    path = heic()
    photo_io.Image.open = fake_open  # type: ignore[assignment]
    try:
        img, note = core.load_photo(path)
    finally:
        photo_io.Image.open = real_open  # type: ignore[assignment]
    assert len(opened) == 1, opened
    assert note is None and img is not None and img.shape == PHOTO.shape
    assert np.abs(img.astype(int) - PHOTO).max() <= 1


if __name__ == "__main__":
    if not photo_io.heif_ready():
        print("SKIP: pi-heif is not installed")
        hard_exit(0)
    failed = 0
    only = sys.argv[1:]
    chosen = [fn for fn in tests if not only or any(o in fn.__name__ for o in only)]
    for fn in chosen:
        try:
            fn()
            print("PASS", fn.__name__, flush=True)
        except Exception:
            failed += 1
            print("FAIL", fn.__name__, flush=True)
            traceback.print_exc()
    print()
    print(f"{len(chosen) - failed} of {len(chosen)} passed")
    hard_exit(1 if failed else 0)
