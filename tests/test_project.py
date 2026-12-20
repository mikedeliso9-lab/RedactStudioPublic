"""Tests for projects: the model (engine/project.py), encrypted project files (engine/vault.py), opening, relinking,
autosave and crash recovery (studio/projects.py). Synthetic media only; wide and vertical videos.

Run:  .venv\\Scripts\\python tests/test_project.py [words in test names]
"""

import hashlib
import json
import os
import sys
import tempfile
import threading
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
DATA = tempfile.mkdtemp(prefix="rs_test_project_")
os.environ["REDACTSTUDIO_DATA"] = DATA  # never the user's real folders

import cv2  # noqa: E402
import make_test_media  # noqa: E402
import numpy as np  # noqa: E402

import core  # noqa: E402
from engine import areas, project  # noqa: E402
from engine import captions as cap  # noqa: E402

tests = []
MEDIA = {}


def test(fn):
    tests.append(fn)
    return fn


def tmp():
    return Path(tempfile.mkdtemp(prefix="rs_proj_", dir=DATA))


def video(kind="wide"):
    """A synthetic 2 s video with drawn faces: wide (1280 x 720) or vertical (720 x 1280)."""
    if kind not in MEDIA:
        path = tmp() / f"{kind}.mp4"
        w, h = (1280, 720) if kind == "wide" else (720, 1280)
        make_test_media.make_video(path, w, h, fps=30, seconds=2)
        MEDIA[kind] = path
    return MEDIA[kind]


def analysis_of(path) -> Any:
    return core.analyze_video(path, core.Settings(), lambda f: None, threading.Event())


def every_frame(path, a, s, edits):
    """Every frame of the video, redacted (fixed noise)."""
    from engine import redaction

    redaction.NOISE_PATTERNS.clear()
    core.HARDEN_RNG = np.random.default_rng(4)
    a.__dict__["noise_id"] = "same"  # (a reopened analysis gets a new random pattern; the test compares pixels)
    capv, out = cv2.VideoCapture(str(path)), []
    for i in range(a.start, a.stop):
        ok, frame = capv.read()
        if not ok:
            break
        out.append(core.blur_faces(frame, core.cover_faces(a, i, s, edits, frame), s))
    capv.release()
    core.HARDEN_RNG = None
    return out


# ---------- the model ----------


@test
def a_saved_and_reopened_analysis_draws_exactly_the_same_pixels():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    for kind in ("wide", "vertical"):
        path = video(kind)
        a = analysis_of(path)
        assert a.tracks, kind
        first = min(a.tracks)
        edits = {first: [(10, 30, False)], "areas": [areas.new_area(1, 0.3, 0.4, 0.2, 0.2, "rect", 30, 5, 40)]}
        source = project.source_info(path, "videos", *cast(tuple[int, int], a.size), a.fps, a.stop)
        model = project.make(source, {"style": "blur"}, edits, None, analysis=a, app="test")
        text = json.dumps(model)  # JSON-safe
        back = project.unpack(json.loads(text))
        b = back["analysis"]
        assert b.signature == a.signature and b.size == a.size and b.tracks == a.tracks, kind
        assert b.scene_cuts == a.scene_cuts and b.complete == a.complete is True, kind  # (reframe; export)
        assert back["choices"] == edits, kind
        for s in (core.Settings(style="blur"), core.Settings(style="pixelate"), core.Settings(style="solid")):
            before, after = every_frame(path, a, s, edits), every_frame(path, b, s, back["choices"])
            assert len(before) == len(after) > 50
            assert all(np.array_equal(x, y) for x, y in zip(before, after, strict=True)), (kind, s.style)


@test
def the_model_holds_no_pictures_no_looks_and_no_face_points():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    path = video()
    a = analysis_of(path)
    a.looks = {1: [(0, np.ones(128, np.float32))]}  # as an analysis with Same person? has them
    assert a.scrub, "the analysis keeps small pictures for scrubbing"
    model = project.make(
        project.source_info(path, "videos", *cast(tuple[int, int], a.size), a.fps, a.stop), {}, {}, None, analysis=a
    )
    text = json.dumps(model)
    for word in ("scrub", "looks", "marks", "jpeg", "JFIF"):
        assert word not in text, word
    assert set(model["analysis"]) == {"fps", "start", "stop", "signature", "size", "seconds", "frames", "detected",
                                      "tracks", "scene_cuts", "complete"}  # fmt: skip
    assert model["source"]["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert model["source"]["name"] == path.name and model["source"]["kind"] == "videos"
    assert model["edit"]["trim"] is None and model["edit"]["crop"] is None
    assert len(text) < 2_000_000


@test
def merges_photo_choices_and_captions_survive_the_round_trip():
    edits = {3: [(0, 9, False), (5, 6, True)], "same": {"to": {7: 3}, "not": [[3, 9]]}, "areas": []}
    assert project.unpack_choices(json.loads(json.dumps(project.pack_choices(edits, True))), True) == edits
    override = {"on": [[1.0, 2.0, 3.0, 4.0]], "off": [], "manual": [[5.0, 6.0, 7.0, 8.0]], "areas": []}
    assert project.unpack_choices(json.loads(json.dumps(project.pack_choices(override, False))), False) == override

    from studio.captions_ctl import CapDoc

    words = [cap.Word(" Meet", 0.1, 0.4), cap.Word(" Anna", 0.5, 0.9, redacted=True), cap.Word(" there.", 1.0, 1.3)]
    from engine import caption_style
    from engine.sensitive import Finding

    style = caption_style.preset("fx", outline=4.0, box="rounded", gradient=["#ff5f6d", "#ffc371"])
    c = CapDoc(words=words, language="en", captions=cap.build_captions(words), style=style,
               overrides={0: caption_style.PRESETS[2]}, findings=[Finding(1, 1, "a name", "Anna")], shown=False)  # fmt: skip
    c.options["burn"] = False
    back = CapDoc(**cast(dict[str, Any], project.unpack_captions(json.loads(json.dumps(project.pack_captions(c))))))
    assert back.style == c.style and back.overrides == c.overrides and back.options == c.options
    assert back.findings == c.findings and back.shown is False and back.language == "en"
    assert [k.text() for k in back.captions] == [k.text() for k in c.captions]
    assert back.captions[0].words[1] is back.words[1]  # shared: redacting a word changes the caption too
    back.words[0].redacted = True
    assert cap.REDACT_BAR in back.captions[0].text()


@test
def older_projects_are_migrated_and_newer_or_damaged_ones_say_so():
    old: dict[str, Any] = {"schema": 0, "app": "1.3.0-dev", "source": {"kind": "photos", "path": "x.png", "name": "x.png"},
           "s": {"style": "solid"}, "choices": {"on": [], "off": [], "manual": []}}  # fmt: skip
    m = project.unpack(old)
    assert m["s"] == {"style": "solid"} and m["trim"] is None and m["cap"] is None
    one = {"schema": 1, "source": {"kind": "videos"}, "edit": {}, "analysis": {"fps": 30.0, "start": 0}}  # no cuts
    up = project.migrate(one)
    assert up["analysis"]["scene_cuts"] == [] and up["analysis"]["complete"] and up["schema"] == project.SCHEMA
    for bad, kind in cast(list[tuple[Any, str]], (({"schema": 99, "source": {}, "edit": {}}, "newer"), ({"schema": "1"}, "damaged"),
                      ([], "damaged"), ({"schema": 1, "source": {}}, "damaged"), ({"schema": 0, "source": {}}, "damaged"))):  # fmt: skip
        try:
            project.unpack(bad)
        except project.ProjectError as e:
            assert e.kind == kind, (bad, e.kind)
        else:
            raise AssertionError(bad)
    # Parts with the wrong shape or type: "damaged", never another error
    good = project.make({"kind": "photos", "path": "x.png"}, {"style": "blur"}, {"on": [], "off": [], "manual": []},
                        None, faces=np.zeros((1, 5), np.float32))  # fmt: skip
    assert project.unpack(json.loads(json.dumps(good)))["faces"].dtype == np.float32
    shapes = [
        ("source", {"kind": "music"}),
        ("faces", {"dtype": "O", "rows": [[1, 2, 3, 4, 5]]}),
        ("faces", {"dtype": "float32", "rows": [[1, 2]]}),
        ("faces", "rows"),
        ("edit", {"s": 5}),
        ("names", {"x": "y"}),
        ("analysis", {"fps": 30}),
    ]
    for key, value in shapes:
        bad = json.loads(json.dumps(good))
        bad[key] = value
        if key == "analysis":
            bad["source"]["kind"] = "videos"
        try:
            project.unpack(bad)
        except project.ProjectError as e:
            assert e.kind == "damaged", (key, value, e.kind)
        else:
            raise AssertionError((key, value))


# ---------- encrypted files ----------


@test
def a_transcript_saved_before_schema_6_is_moved_onto_the_pictures_clock_when_opened():
    """Since schema 6 sound that starts after the picture is read with silence in front (engine/common.py
    SOUND_ON_PICTURE_CLOCK), so word times count from the first frame. An older transcript counted from the sound's
    first sample: opened unmoved, every mute would come early by the gap and the end of a name could be heard."""
    import subprocess

    from engine import speech
    from engine.common import find_ffmpeg
    from studio.captions_ctl import CapDoc
    from studio.workspace import default_settings

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    path = tmp() / "late_sound.mp4"
    beep = "aevalsrc='between(t,1,1.5)*0.5*sin(2*PI*1000*t)':s=48000:d=2.5"
    subprocess.run([cast(str, find_ffmpeg()), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x240:r=30:d=3",
                    "-itsoffset", "0.5", "-f", "lavfi", "-i", beep, "-map", "0:v", "-map", "1:a", "-c:v", "libx264",
                    "-c:a", "aac", str(path)], check=True)  # fmt: skip
    gap = speech.sound_start(path)
    assert gap is not None and 0.4 < gap < 0.55, gap
    words = [cap.Word(" Meet", 0.1, 0.4), cap.Word(" Anna", 1.0, 1.4, redacted=True)]
    c = CapDoc(words=words, language="en", captions=cap.build_captions(words))
    a = app()
    close_all(a)
    for schema, moved in ((5, gap), (6, 0.0)):
        model = project.make(project.source_info(path, "videos", 320, 240, 30.0, 90), default_settings(a.studio.prefs),
                             {}, c)  # fmt: skip
        model["schema"] = schema
        a.projects._show(project.unpack(json.loads(json.dumps(model))), path, None, None, "late")
        d = a.workspace.doc
        assert abs(d.cap.words[1].start - (1.0 + moved)) < 1e-9, (schema, d.cap.words[1].start)
        assert abs(d.cap.captions[0].start - (c.captions[0].start + moved)) < 1e-9
        assert d.cap.captions[0].words[1] is d.cap.words[1]  # (moved once, not twice)
        again = project.unpack(json.loads(json.dumps(project.make(project.source_info(path, "videos", 320, 240), d.s,
                                                                                {}, d.cap))))  # fmt: skip
        assert again["cap_on_sound_clock"] is False, "saved again, it must not be moved a second time"
        close_all(a)


@test
def project_files_are_encrypted_and_a_wrong_or_changed_file_is_refused():
    from engine import vault

    model = {"schema": 1, "source": {"name": "Holiday-with-Anna.mp4", "path": "C:/Users/someone/x.mp4"}, "edit": {}}
    key = vault.password_key("correct horse battery")
    data = vault.seal(model, key)
    for secret in (b"Holiday", b"Anna", b"someone", b"schema", b"correct"):
        assert secret not in data, secret
    assert data.startswith(vault.MAGIC) and data[7] == vault.PASSWORD and data[8:11] == bytes([17, 8, 1])
    assert len(data) < 200  # the header holds only the format, the key settings and the salt
    back, k = vault.unseal(data, "correct horse battery")
    assert back == model and k.raw == key.raw
    assert vault.seal(model, key) != data  # a new nonce every time
    assert vault.password_key("correct horse battery").raw != key.raw  # a new salt for every new key
    for wrong in ("Correct horse battery", "", "correct horse batter"):
        try:
            vault.unseal(data, wrong)
        except vault.VaultError as e:
            assert e.kind == "password"
        else:
            raise AssertionError(wrong)
    for at in (8, 12, len(data) // 2, len(data) - 1):  # the header and the body are both protected
        bad = bytearray(data)
        bad[at] ^= 1
        try:
            vault.unseal(bytes(bad), "correct horse battery")
        except vault.VaultError as e:
            assert e.kind in ("password", "damaged"), e.kind
        else:
            raise AssertionError(at)
    for junk, kind in ((b"", "notproject"), (b"PK\x03\x04 a zip", "notproject"), (data[:30], "damaged")):
        try:
            vault.unseal(junk, "x")
        except vault.VaultError as e:
            assert e.kind == kind, (junk[:8], e.kind)
        else:
            raise AssertionError(junk[:8])
    greedy = bytearray(data)
    greedy[8] = 30  # a crafted file asking for 2^30 x 8 x 128 bytes of memory is refused before any work
    try:
        vault.unseal(bytes(greedy), "correct horse battery")
    except vault.VaultError as e:
        assert e.kind == "damaged"
    else:
        raise AssertionError("greedy")
    greedy[8:11] = bytes([18, 16, 2])  # each within its own limit, but 2^18 x 16 x 2 together is too much work
    try:
        vault.unseal(bytes(greedy), "correct horse battery")
    except vault.VaultError as e:
        assert e.kind == "damaged"
    else:
        raise AssertionError("greedy together")
    import zlib

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    # A correctly sealed file whose model unpacks to 1 GiB of zeros: refused as damaged, never unpacked in memory
    packer, block = zlib.compressobj(9), b"0" * (1 << 24)  # built 16 MiB at a time (never 1 GiB in memory)
    bomb = b"".join(packer.compress(block) for _ in range(64)) + packer.flush()
    head = data[: len(vault.MAGIC) + 1 + 4 + vault.SALT_BYTES]
    nonce = b"\x01" * vault.NONCE_BYTES
    sealed = head + nonce + AESGCM(key.raw).encrypt(nonce, bomb, head)
    try:
        vault.unseal(sealed, key=key)
    except vault.VaultError as e:
        assert e.kind == "damaged"
    else:
        raise AssertionError("zip bomb")
    assert "raw" not in repr(key) and key.raw.hex() not in repr(key)  # the key never shows in a printout
    started = time.time()
    vault.password_key("timing")
    print(f"   one password key: {time.time() - started:.2f} s")


@test
def recovery_keys_are_protected_by_windows_for_this_user_only():
    from engine import vault
    from studio.platform import current

    if current.NAME != "windows":
        print("   SKIPPED: DPAPI is Windows only (macOS uses the Keychain: docs/BUILDING-MAC.md)")
        return
    key = vault.os_key(current.protect_key)
    data = vault.seal({"x": 1}, key)
    assert key.raw not in data
    assert vault.unseal(data, unprotect=current.unprotect_key)[0] == {"x": 1}
    try:
        vault.unseal(data)  # without the system's help: no key
    except vault.VaultError as e:
        assert e.kind == "locked"
    else:
        raise AssertionError("opened without the key")
    blob = bytearray(data)
    blob[40] ^= 0xFF  # inside the protected key
    try:
        vault.unseal(bytes(blob), unprotect=current.unprotect_key)
    except vault.VaultError as e:
        assert e.kind in ("locked", "damaged")
    else:
        raise AssertionError("a damaged key opened the file")


@test
def a_printed_key_shows_no_key_bytes():
    from engine import vault

    key = vault.password_key("pw", params=(10, 1, 1))  # (cheap parameters: this test is about printing only)
    os_key = vault.os_key(lambda raw: bytes(b ^ 0x5A for b in raw))
    for k in (key, os_key):
        text = repr(k) + str(k)
        assert k.raw.hex() not in text and repr(k.raw) not in text, text


@test
def a_file_written_by_the_earlier_code_still_opens():
    from engine import vault

    # Written by engine/vault.py before the hardening (format 1, scrypt 2^17 x 8 x 1, password "old password",
    # salt 00..0f). Every project saved before must still open. Never regenerate this blob.
    blob = bytes.fromhex(
        "525350524f4a0101110801000102030405060708090a0b0c0d0e0f29542fab60d7f30401b9d3aaaf784cdc69845d82452852cf85c1"
        "129d8cafed130ba18444695c4a68505ebee803c4ace1d4c6e09e790e1770a00ae09d1c0fe05169c622cd572f215776d3d7da2e78af16"
    )
    model, _ = vault.unseal(blob, "old password")
    assert model == {"schema": 1, "name": "x", "edit": {"s": [1, 2, 3]}}, model
    assert vault.kind_of(blob) == vault.PASSWORD
    path = tmp() / "old.redact"
    path.write_bytes(blob)
    again, _ = vault.read(path, "old password")
    assert again == model


@test
def a_crafted_header_is_refused_fast_and_before_any_key_work():
    import time
    from unittest import mock

    from engine import vault

    data = vault.seal({"schema": 1}, vault.password_key("pw", params=(10, 1, 1)))
    crafted = {
        "log_n 40": bytes(data[:8]) + bytes([40]) + data[9:],
        "log_n 9": bytes(data[:8]) + bytes([9]) + data[9:],
        "r 255": bytes(data[:9]) + bytes([255]) + data[10:],
        "p 255": bytes(data[:10]) + bytes([255]) + data[11:],
        "salt cut short": data[:20],
        "os length past the end": vault.MAGIC + bytes([vault.FORMAT, vault.OS]) + b"\xff\xff" + b"x" * 10,
    }
    for name, bad in crafted.items():
        started = time.time()
        with mock.patch.object(vault, "_scrypt", side_effect=AssertionError("scrypt ran")):
            try:
                vault.unseal(bad, "pw")
            except vault.VaultError as e:
                assert e.kind == "damaged", (name, e.kind)
            else:
                raise AssertionError(name)
        assert time.time() - started < 1.0, name


@test
def a_file_bigger_than_the_size_cap_is_refused_and_never_read_whole():
    from engine import vault

    data = vault.seal({"schema": 1, "pad": "x" * 5000}, vault.password_key("pw", params=(10, 1, 1)))
    path = tmp() / "big.redact"
    path.write_bytes(data)
    real = vault.MAX_FILE
    try:
        vault.MAX_FILE = 100  # (the real cap is 257 MiB: the same check, made small)
        assert len(vault.read_sealed(path)) == 101, "read_sealed must read one byte past the cap at most"
        try:
            vault.read(path, "pw")
        except vault.VaultError as e:
            assert e.kind == "damaged", e.kind
        else:
            raise AssertionError("a file over the size cap was opened")
    finally:
        vault.MAX_FILE = real
    back, _ = vault.read(path, "pw")  # and at the real cap the same file opens
    assert back["schema"] == 1


@test
def a_model_too_big_to_open_again_is_never_written():
    """unseal refuses a model over MAX_PLAIN: seal must refuse it too, so no file is written that can't be opened."""
    from engine import vault

    key = vault.password_key("pw", params=(10, 1, 1))
    path = tmp() / "toobig.redact"
    real = vault.MAX_PLAIN
    try:
        vault.MAX_PLAIN = 1000  # (the real cap is 256 MiB: the same check, made small)
        try:
            vault.write(path, {"schema": 1, "pad": "x" * 5000}, key)
        except vault.VaultError as e:
            assert e.kind == "toobig", e.kind
        else:
            raise AssertionError("a model over the cap was sealed")
        assert not path.exists() and not list(path.parent.glob("*toobig*")), "a file was left behind"
        vault.write(path, {"schema": 1}, key)  # a small one is still written
    finally:
        vault.MAX_PLAIN = real
    assert vault.read(path, "pw")[0]["schema"] == 1


@test
def a_saved_file_is_readable_by_this_user_only_where_the_system_has_modes():
    from engine import vault

    path = tmp() / "mode.redact"
    vault.write(path, {"schema": 1}, vault.password_key("pw", params=(10, 1, 1)))
    if os.name != "nt":  # (Windows has no such modes: this part is only checked on macOS and Linux)
        assert os.stat(path).st_mode & 0o777 == 0o600, oct(os.stat(path).st_mode)


# ---------- in the app ----------
APP = {}


def app() -> Any:  # PySide6 objects are found by name; their properties are not visible to pyright
    if "app" not in APP:
        from PySide6.QtCore import QMetaObject, QObject

        from studio.app import App

        a = App(["test"])
        a.studio.setPref("tutorial_seen", True)
        a.studio.setPref("advanced", True)
        a.studio.markWhatsNewSeen()
        QMetaObject.invokeMethod(cast(QObject, a.window.findChild(QObject, "whatsNew")), "close")
        APP["app"] = a
    return APP["app"]


def wait(cond, sec: float = 120):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + sec
    while time.time() < end and not cond():
        QCoreApplication.processEvents()
        time.sleep(0.02)
    return cond()


def close_all(a):
    while a.workspace.docs_list:
        a.workspace.closeCurrent()


def open_analyzed(a, path) -> Any:
    ws = a.workspace
    ws.openFiles([str(path)])
    wait(lambda: ws.doc is not None and ws.doc.loaded)
    d = ws.doc
    if d.video:
        ws.start_analysis(d)
        assert wait(lambda: d.analysis is not None, 300)
        wait(lambda: a.studio.screen == "workspace")
    return d


def settle(a):
    """Until no new picture has come for half a second (renders already asked for are done)."""
    ws = a.workspace
    while True:
        serial = ws.view.serial
        wait(lambda: False, 0.5)
        if ws.view.serial == serial:
            return


def screen_picture(a):
    from engine import redaction

    ws = a.workspace
    settle(a)
    redaction.NOISE_PATTERNS.clear()
    core.HARDEN_RNG = np.random.default_rng(1)
    if ws.doc.analysis is not None:
        ws.doc.analysis.__dict__["noise_id"] = "same"
    before = ws.view.serial
    ws.render()
    assert wait(lambda: ws.view.serial > before)
    settle(a)
    core.HARDEN_RNG = None
    with ws.view.lock:
        img = ws.view.image
    return img.copy()


def save_as(a, target, password):
    p = a.projects
    p.chooseTarget(str(target))
    p.passwordGiven(password)
    assert wait(lambda: Path(target).exists() and not p.busy), "not saved"
    wait(lambda: a.workspace.doc.project is not None, 10)


def frame_at(a, index):
    d = a.workspace.doc
    a.workspace._request_frame(index)
    assert wait(lambda: d.raw is not None and d.raw[0] == index)


MAIN_THREAD = threading.get_ident()


class HashSpy:
    """Stands in for engine.project.fingerprint: records the thread of every call, and waits for `gate` first when
    one is given (a background save or autosave can then be held while the test changes the open file)."""

    def __init__(self, gate: threading.Event | None = None) -> None:
        self.gate = gate
        self.threads: list[int] = []
        self.real = project.fingerprint

    def __call__(self, path) -> str:
        self.threads.append(threading.get_ident())
        if self.gate is not None:
            self.gate.wait(20)
        return self.real(path)


def normal_exit(p) -> None:
    """A normal exit (the app closes). The tests go on in the same process, so the exit flag is cleared again: a real
    exit never comes back."""
    p.shutdown()
    p._shutting_down = False


def open_photo_file(a, name: str) -> Any:
    photo = tmp() / name
    core.imwrite(photo, make_test_media.photo(640, 480))
    return open_analyzed(a, photo)  # (a photo: loaded, nothing to analyse)


@test
def a_project_saves_and_opens_with_its_password_and_looks_the_same():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    a = app()
    ws, p = a.workspace, a.projects
    close_all(a)
    asked = []
    p.passwordWanted.connect(lambda m, n, msg: asked.append((m, n, msg)))
    for kind in ("wide", "vertical"):
        path = video(kind)
        d = open_analyzed(a, path)
        first = min(d.analysis.tracks)
        ws.setStyle("pixelate")
        d.edits[first] = [(0, 59, False)]
        ws._push("show a face")
        w, h = d.size
        ws.addArea(0.2 * w, 0.2 * h, 0.4 * w, 0.5 * h)
        d.edits["areas"][-1]["rotation"] = 30.0
        ws._push("turn")
        frame_at(a, 25)
        before = screen_picture(a)
        edit_before = ws._snapshot(d)
        target = tmp() / f"edit {kind}.redact"
        save_as(a, target, "a long password")
        assert d.project is not None
        raw = target.read_bytes()
        assert path.name.encode() not in raw and b"pixelate" not in raw
        close_all(a)

        p.askOpen(str(target))
        assert asked[-1][:2] == ("open", f"edit {kind}")
        p.passwordGiven("not the password")
        assert wait(lambda: asked[-1][2] != ""), "a wrong password is asked again"
        assert asked[-1][0] == "open" and "not right" in asked[-1][2]
        p.passwordGiven("a long password")
        assert wait(lambda: ws.doc is not None and ws.doc.loaded and ws.doc.analysis is not None and ws.history)
        d2 = ws.doc
        assert ws._snapshot(d2) == edit_before
        assert wait(lambda: a.studio.screen == "workspace")  # no new analysis: the project has it
        assert ws.history[-1]["label"] == "Opened project" and not ws.canUndo
        frame_at(a, 25)
        assert screen_picture(a) == before, kind
        # Undo and redo work on the reopened model
        ws.setStyle("solid")
        assert ws.canUndo
        ws.undo()
        assert d2.s["style"] == "pixelate"
        ws.redo()
        assert d2.s["style"] == "solid"
        close_all(a)
    names = [r["name"] for r in p.recent]
    assert names[:2] == ["edit vertical", "edit wide"], names
    assert all(set(r) == {"name", "index"} for r in p.recent)  # names only on screen


@test
def a_project_keeps_its_cuts_crop_and_reframe():
    """1.3 Part B: the trim (kept parts), the crop box and Reframe automatically with a correction come back exactly,
    in the encrypted file (no names of the parts or numbers readable in it)."""

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return
    a = app()
    ws, p = a.workspace, a.projects
    close_all(a)
    d = open_analyzed(a, video("wide"))
    ws.seek(10, False)
    ws.setMarkIn()
    ws.seek(19, False)
    ws.setMarkOut()
    ws.deleteSection()
    ws.seek(40, False)
    ws.splitVideo()
    ws.setCropAspect("9:16")
    ws.setReframe(True)
    ws.seek(45, False)
    ws.setCrop({"x": ws.crop["x"] - 0.03})
    ws.commitCrop("move")
    keep, crop = ws.keepRanges, ws.crop
    assert len(keep) == 3 and crop["auto"] and crop["corrections"] == 1, (keep, crop)
    edit_before = ws._snapshot(d)
    target = tmp() / "cut and crop.redact"
    save_as(a, target, "a long password")
    assert b"keep" not in target.read_bytes() and b"path" not in target.read_bytes()
    close_all(a)
    p.askOpen(str(target))
    p.passwordGiven("a long password")
    assert wait(lambda: ws.doc is not None and ws.doc.loaded and ws.doc.analysis is not None and ws.history)
    assert ws._snapshot(ws.doc) == edit_before
    assert ws.keepRanges == keep
    ws.seek(45, False)
    assert wait(lambda: ws.frameIndex == 45)
    after = ws.crop
    assert after["auto"] and after["corrections"] == 1 and abs(after["x"] - crop["x"]) < 1e-6, (after, crop)
    close_all(a)


@test
def a_photo_project_keeps_its_faces_and_choices():
    a = app()
    ws = a.workspace
    close_all(a)
    photo = tmp() / "people.png"
    core.imwrite(photo, make_test_media.photo())
    d = open_analyzed(a, photo)
    ws.setValue("hardened", False)  # (Hardened noise is new in every photo render)
    ws.render()
    wait(lambda: ws.overlay)
    ws.toggleFace(ws.overlay[0]["id"])
    w, h = d.size
    ws.addArea(0.6 * w, 0.6 * h, 0.8 * w, 0.9 * h)
    before, snap, faces = screen_picture(a), ws._snapshot(d), d.faces.copy()
    target = tmp() / "photo.redact"
    save_as(a, target, "another password")
    close_all(a)
    a.projects.open(str(target), "another password")
    assert wait(lambda: ws.doc is not None and ws.doc.loaded and ws.history)
    assert np.array_equal(ws.doc.faces, faces) and ws._snapshot(ws.doc) == snap
    assert screen_picture(a) == before
    close_all(a)


@test
def a_moved_video_is_found_again_only_by_its_fingerprint():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    import shutil

    a = app()
    ws, p = a.workspace, a.projects
    close_all(a)
    folder = tmp()
    media = folder / "walk.mp4"
    shutil.copy(video(), media)
    open_analyzed(a, media)
    ws.setStyle("solid")
    target = tmp() / "moved.redact"
    save_as(a, target, "password 123")
    close_all(a)
    moved = tmp() / "somewhere else.mp4"
    media.replace(moved)
    wanted = []
    p.relinkWanted.connect(lambda name: wanted.append(name))
    p.open(str(target), "password 123")
    assert wait(lambda: wanted), "Find the video"
    assert wanted[-1] == "walk.mp4" and ws.doc is None
    other = tmp() / "other.mp4"
    make_test_media.make_video(other, 640, 360, fps=30, seconds=1)
    p.relink(str(other))
    assert wait(lambda: len(wanted) >= 2), "a different video is refused and asked again"
    assert ws.doc is None
    p.relink(str(moved))
    assert wait(lambda: ws.doc is not None and ws.doc.loaded)
    doc = cast(Any, ws).doc  # a fresh read: pyright keeps the 'ws.doc is None' narrowing from above
    assert doc.path == moved and doc.s["style"] == "solid" and doc.analysis is not None
    close_all(a)


def recovery_files():
    from studio import projects

    return sorted(projects.recovery_dir().glob("*" + projects.RECOVERY_SUFFIX))


@test
def unsaved_work_is_autosaved_encrypted_and_restored_after_a_crash():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from engine import vault

    a = app()
    ws, p = a.workspace, a.projects
    close_all(a)
    normal_exit(p)
    assert not recovery_files()
    d = open_analyzed(a, video("vertical"))
    ws.setStyle("pixelate")
    assert p.timer.isActive() and p.timer.interval() == 30_000  # 30 s after a change
    p.autosave_now()
    assert wait(lambda: p.writing == 0 and len(recovery_files()) == 1)
    f = recovery_files()[0]
    raw = f.read_bytes()
    assert vault.kind_of(raw) == vault.OS and b"pixelate" not in raw and b"vertical" not in raw
    snap = ws._snapshot(d)
    # "A crash": the next start finds the file. (Closing a file deletes its recovery file: the copy goes back.)
    p.mine.clear()
    close_all(a)
    assert not f.exists()
    f.write_bytes(raw)
    found = []
    p.recoveryFound.connect(lambda n: found.append(n))
    assert p.scan() == 1 and found == [1]
    p.restoreRecovery()
    assert wait(lambda: ws.doc is not None and ws.doc.loaded and ws.history)
    got = ws._snapshot(ws.doc)
    assert got == snap, [(k, snap[k], got[k]) for k in snap if snap[k] != got[k]]
    assert ws.history[-1]["label"] == "Restored after a crash", ws.history
    assert wait(lambda: not f.exists())  # restored: the old file goes; the restored work gets a new one
    assert wait(lambda: len(recovery_files()) == 1)
    normal_exit(p)  # a normal exit deletes this run's recovery files
    assert not recovery_files()
    close_all(a)


@test
def a_saved_projects_autosave_needs_its_password_and_discard_and_old_files_are_deleted():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from engine import vault

    a = app()
    ws, p = a.workspace, a.projects
    close_all(a)
    normal_exit(p)
    open_analyzed(a, video())
    target = tmp() / "saved.redact"
    save_as(a, target, "project password")
    wait(lambda: len(recovery_files()) == 1)
    ws.setStyle("solid")
    p.autosave_now()
    assert wait(lambda: p.writing == 0 and len(recovery_files()) == 1)
    f = recovery_files()[0]
    raw = f.read_bytes()
    assert vault.kind_of(raw) == vault.PASSWORD and raw[8:27] == target.read_bytes()[8:27]  # the project's key
    p.mine.clear()
    close_all(a)
    f.write_bytes(raw)
    asked = []
    p.passwordWanted.connect(lambda m, n, msg: asked.append(m))
    assert p.scan() == 1
    p.restoreRecovery()
    assert asked[-1] == "restore"
    p.passwordGiven("project password")
    assert wait(lambda: ws.doc is not None and ws.doc.loaded)
    assert ws.doc.s["style"] == "solid" and ws.doc.project["path"] == target
    normal_exit(p)
    close_all(a)
    # Discard deletes; files older than 7 days are deleted at start without asking
    f.write_bytes(raw)
    assert p.scan() == 1
    p.discardRecovery()
    assert not f.exists()
    f.write_bytes(raw)
    old = time.time() - 8 * 86400
    os.utime(f, (old, old))
    assert p.scan() == 0 and not f.exists()
    # Crash recovery off: what is there is deleted, and nothing is written
    f.write_bytes(raw)
    p.setRecovery(False)
    assert not f.exists()
    open_analyzed(a, video())
    ws.setStyle("pixelate")
    p.autosave_now()
    time.sleep(0.5)
    assert not recovery_files() and not p.timer.isActive()
    p.setRecovery(True)
    close_all(a)


CRASHER = """
import os, sys, time
sys.path.insert(0, {root!r})
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtCore import QCoreApplication
from studio.app import App

a = App(["crash"])
ws, p = a.workspace, a.projects
ws.openFiles([{video!r}])
def pump(cond, sec=300):
    end = time.time() + sec
    while time.time() < end and not cond():
        QCoreApplication.processEvents()
        time.sleep(0.02)
pump(lambda: ws.doc is not None and ws.doc.loaded)
ws.start_analysis(ws.doc)
pump(lambda: ws.doc.analysis is not None)
ws.setStyle("solid")
w, h = ws.doc.size
ws.addArea(0.1 * w, 0.1 * h, 0.3 * w, 0.4 * h)
pump(lambda: p.writing == 0 and any(p.mine))
p.autosave_now()
pump(lambda: p.writing == 0)
print("READY", flush=True)
while True:
    QCoreApplication.processEvents()
    time.sleep(0.05)
"""


@test
def after_the_process_is_killed_the_next_start_restores_the_work():
    """A real crash: another RedactStudio process (same data folder) is killed while it runs. The recovery file it
    left is offered at the next start and restores the work."""

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return
    import subprocess

    a = app()
    ws, p = a.workspace, a.projects
    close_all(a)
    normal_exit(p)
    assert not recovery_files()
    script = tmp() / "crasher.py"
    script.write_text(CRASHER.format(root=str(ROOT), video=str(video("vertical"))), encoding="utf-8")
    proc = subprocess.Popen([sys.executable, "-u", str(script)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            text=True, env={**os.environ, "REDACTSTUDIO_DATA": DATA})  # fmt: skip
    try:
        assert proc.stdout is not None
        line = ""
        end = time.time() + 300
        while "READY" not in line and time.time() < end and proc.poll() is None:
            line = proc.stdout.readline()
        assert "READY" in line, "the other process did not get ready"
        assert len(recovery_files()) == 1
    finally:
        proc.kill()  # the crash: nothing is cleaned up
        proc.wait(30)
    assert len(recovery_files()) == 1, "the recovery file stays after a crash"
    found = []
    p.recoveryFound.connect(lambda n: found.append(n))
    assert p.scan() == 1 and found[-1] == 1
    p.restoreRecovery()
    assert wait(lambda: ws.doc is not None and ws.doc.loaded and ws.history)
    d = ws.doc
    assert d.s["style"] == "solid" and len(d.areas) == 1 and d.analysis is not None
    assert ws.history[-1]["label"] == "Restored after a crash"
    normal_exit(p)
    close_all(a)
    assert not recovery_files()


@test
def a_recovery_key_is_bound_to_this_user_not_to_the_computer():
    """DPAPI user scope (no CRYPTPROTECT_LOCAL_MACHINE: a key any account on this computer could open). The blob's
    own flags say so (offset 40, DPAPI blob layout). A file whose protected key is not this user's opens nothing.
    (A second Windows account was not available to try it from there.)"""
    import struct

    from engine import vault
    from studio.platform import current

    if current.NAME != "windows":
        print("   SKIPPED: DPAPI is Windows only")
        return
    blob = current.protect_key(b"k" * 32)
    assert blob is not None
    flags = struct.unpack("<I", blob[40:44])[0]
    assert not flags & 0x4, hex(flags)  # CRYPTPROTECT_LOCAL_MACHINE
    key = vault.os_key(current.protect_key)
    data = vault.seal({"x": 1}, key)
    foreign = vault.os_key(lambda raw: b"\x01\x00\x00\x00" + os.urandom(200))  # what another user's blob looks like
    other = vault.seal({"x": 1}, foreign)
    try:
        vault.unseal(other, unprotect=current.unprotect_key)
    except vault.VaultError as e:
        assert e.kind == "locked"
    else:
        raise AssertionError("opened")
    assert vault.unseal(data, unprotect=current.unprotect_key)[0] == {"x": 1}


@test
def the_interface_thread_never_works_out_the_media_fingerprint():
    """The model is copied on the interface thread; the SHA-256 is worked out on the background thread only, and
    the saved project still carries the right fingerprint."""
    from engine import vault

    a = app()
    close_all(a)
    normal_exit(a.projects)
    d = open_photo_file(a, "fingerprint.png")
    if hasattr(d, "sha256"):
        del d.sha256  # (not worked out yet)
    spy = HashSpy()
    real = project.fingerprint
    project.fingerprint = spy
    target = tmp() / "fingerprint.redact"
    try:
        save_as(a, target, "project password")
    finally:
        project.fingerprint = real
    assert spy.threads, "the fingerprint was never worked out"
    assert MAIN_THREAD not in spy.threads, "the interface thread hashed the media"
    data, _ = vault.read(target, "project password")
    assert data["source"]["sha256"] == real(d.path)
    close_all(a)


@test
def a_reanalysis_during_a_save_does_not_change_what_is_saved():
    """The save copies the analysis with the face choices at the moment it starts; a new analysis made while the
    background thread waits is not in this file."""

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return
    from engine import vault

    a = app()
    p = a.projects
    close_all(a)
    normal_exit(p)
    d = open_analyzed(a, video())
    if hasattr(d, "sha256"):
        del d.sha256  # (the save waits for the fingerprint, on its background thread)
    old = d.analysis
    expected = json.loads(json.dumps(project.pack_analysis(old)))  # (the file holds the JSON form: tuples are lists)
    gate = threading.Event()
    spy = HashSpy(gate)
    real = project.fingerprint
    project.fingerprint = spy
    target = tmp() / "again.redact"
    try:
        p.chooseTarget(str(target))
        p.passwordGiven("project password")
        assert wait(lambda: spy.threads, 60), "the save did not start"
        d.analysis = None  # analysed again while the save waits
        gate.set()
        assert wait(lambda: Path(target).exists() and not p.busy), "not saved"
    finally:
        project.fingerprint = real
        d.analysis = old
    data, _ = vault.read(target, "project password")
    assert data["analysis"] is not None and data["analysis"] == expected
    close_all(a)


@test
def a_long_analysis_is_packed_on_the_background_thread_never_the_interface():
    """Packing an hour of analysis takes seconds: the window must not freeze while a project is saved."""

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return
    a = app()
    p = a.projects
    close_all(a)
    normal_exit(p)
    d = open_analyzed(a, video())
    d.__dict__.pop("packed_analysis", None)  # (not packed yet)
    threads = []
    real = project.pack_analysis

    def spy(analysis):
        if analysis is not None:  # (project.make's own call with None packs nothing)
            threads.append(threading.get_ident())
        return real(analysis)

    project.pack_analysis = spy
    target = tmp() / "packed.redact"
    try:
        p.chooseTarget(str(target))
        p.passwordGiven("project password")
        assert wait(lambda: Path(target).exists() and not p.busy), "not saved"
    finally:
        project.pack_analysis = real
    assert threads and MAIN_THREAD not in threads, threads
    close_all(a)


@test
def no_recovery_file_is_written_once_recovery_is_switched_off_during_an_autosave():
    a = app()
    ws, p = a.workspace, a.projects
    close_all(a)
    normal_exit(p)
    d = open_photo_file(a, "switched-off.png")
    ws.setStyle("blur" if d.s["style"] != "blur" else "solid")  # (a change, so History asks for an autosave)
    if hasattr(d, "sha256"):
        del d.sha256
    gate = threading.Event()
    spy = HashSpy(gate)
    real = project.fingerprint
    project.fingerprint = spy
    try:
        p.autosave_now()
        assert wait(lambda: spy.threads), "the autosave did not start"
        p.setRecovery(False)  # switched off while the autosave waits
        gate.set()
        assert wait(lambda: p.writing == 0)
    finally:
        project.fingerprint = real
        p.setRecovery(True)  # (back on, whatever happened: the next tests need it)
    assert not recovery_files(), "a recovery file was written after recovery was switched off"
    close_all(a)


@test
def an_edit_too_big_for_a_recovery_copy_says_so_once_and_drops_the_old_copy():
    """The autosave of an edit over vault.MAX_PLAIN never reaches the crash window: one calm message per file, and
    the older recovery copy goes (restoring it would bring back an older state without a word)."""
    from engine import vault

    a = app()
    ws, p = a.workspace, a.projects
    close_all(a)
    normal_exit(p)
    d = open_photo_file(a, "too-big.png")
    ws.setStyle("blur" if d.s["style"] != "blur" else "solid")
    p.autosave_now()
    assert wait(lambda: p.writing == 0 and len(recovery_files()) == 1)
    said, crashed = [], []
    real_say, real_hook, real_cap = p.studio.say, threading.excepthook, vault.MAX_PLAIN
    p.studio.say = lambda text, *rest: said.append(text)
    threading.excepthook = lambda args: crashed.append(args.exc_value)
    try:
        vault.MAX_PLAIN = 100  # (the real cap is 256 MiB: the same check, made small)
        for style in ("pixelate", "solid"):
            ws.setStyle(style)
            p.autosave_now()
            assert wait(lambda: p.writing == 0)
        assert wait(lambda: len(said) == 1), said
    finally:
        vault.MAX_PLAIN = real_cap
        threading.excepthook = real_hook
        p.studio.say = real_say
    assert not crashed, crashed
    assert "too big" in said[0], said
    assert not recovery_files(), "the older recovery copy was kept"
    close_all(a)


@test
def no_recovery_file_is_written_once_the_app_starts_to_close():
    a = app()
    ws, p = a.workspace, a.projects
    close_all(a)
    normal_exit(p)
    d = open_photo_file(a, "closing.png")
    ws.setStyle("blur" if d.s["style"] != "blur" else "solid")  # (a change, so History asks for an autosave)
    if hasattr(d, "sha256"):
        del d.sha256
    gate = threading.Event()
    spy = HashSpy(gate)
    real = project.fingerprint
    project.fingerprint = spy
    try:
        p.autosave_now()
        assert wait(lambda: spy.threads), "the autosave did not start"
        p.shutdown()  # the app starts to close while the autosave waits
        gate.set()
        assert wait(lambda: p.writing == 0)
    finally:
        project.fingerprint = real
    assert not recovery_files(), "a recovery file was written while the app was closing"
    p._shutting_down = False  # (the tests go on in this process)
    close_all(a)


@test
def the_session_key_is_forgotten_only_when_no_file_and_no_open_work_uses_it():
    """macOS: the session key is in the Keychain. Forgetting it while another recovery file still needs it would
    lock that file for good, so the key is forgotten at the last use only."""
    from studio import projects as proj

    a = app()
    ws, p = a.workspace, a.projects
    close_all(a)
    normal_exit(p)
    forgotten: list[bytes] = []
    real = proj.os_layer.forget_key
    proj.os_layer.forget_key = forgotten.append
    try:
        open_photo_file(a, "key-one.png")
        ws.setStyle("blur" if ws.doc.s["style"] != "blur" else "solid")  # (a change: History asks for an autosave)
        d2 = open_photo_file(a, "key-two.png")
        ws.setStyle("blur" if ws.doc.s["style"] != "blur" else "solid")
        p.autosave_now()
        assert wait(lambda: p.writing == 0 and len(recovery_files()) == 2)
        blob = p.os_key.head[3:]
        assert ws.doc is d2
        ws.closeCurrent()  # one file's recovery copy goes; the other file still needs the key
        assert forgotten == [], "the key was forgotten while another file uses it"
        close_all(a)  # the last file goes: now the key is forgotten, once
        assert forgotten == [blob], forgotten
        assert p.os_key is None and not recovery_files()
    finally:
        proj.os_layer.forget_key = real


@test
def an_autosave_in_flight_keeps_the_session_key_when_the_file_is_saved_meanwhile():
    """An autosave still working out the fingerprint when the file's hold on the session key is dropped (a project
    save finishing) must keep the key until it ends: its recovery copy would otherwise need a forgotten key."""
    import threading

    from studio import projects as proj

    a = app()
    ws, p = a.workspace, a.projects
    close_all(a)
    normal_exit(p)
    forgotten: list[bytes] = []
    real_forget, real_fp = proj.os_layer.forget_key, p._fingerprint
    proj.os_layer.forget_key = forgotten.append
    gate = threading.Event()
    p._fingerprint = lambda d: (gate.wait(10), real_fp(d))[1]
    try:
        d = open_photo_file(a, "key-race.png")
        ws.setStyle("blur" if ws.doc.s["style"] != "blur" else "solid")
        p.autosave_now()
        assert wait(lambda: p.writing == 1)
        blob = p.os_key.head[3:]
        p._drop_doc_hold(d)  # (what a project save does when it finishes)
        assert forgotten == [], "the key was forgotten while an autosave still writes with it"
        gate.set()
        assert wait(lambda: p.writing == 0 and len(recovery_files()) == 1)
        assert forgotten == [] and p.key_refs.get(blob) == 1, p.key_refs  # (the recovery file's own use)
        close_all(a)
        assert forgotten == [blob], forgotten
        # A normal exit while an autosave is still finding the fingerprint forgets the key at once (the thread may
        # never finish: it is a daemon), and that autosave writes nothing
        forgotten.clear()
        gate.clear()
        open_photo_file(a, "key-race-exit.png")
        ws.setStyle("blur" if ws.doc.s["style"] != "blur" else "solid")
        p.autosave_now()
        assert wait(lambda: p.writing == 1)
        blob = p.os_key.head[3:]
        p.shutdown()
        assert forgotten == [blob], forgotten
        gate.set()
        assert wait(lambda: p.writing == 0)
        assert forgotten == [blob] and not recovery_files(), (forgotten, recovery_files())
    finally:
        gate.set()
        p._fingerprint = real_fp
        proj.os_layer.forget_key = real_forget
        p._shutting_down = False  # (the other tests go on with this app)


@test
def escape_on_the_recovery_question_deletes_nothing_only_discard_does():
    """Esc or a click outside "Recover your work" is not an answer: the copies stay for the next start."""
    from PySide6.QtCore import QCoreApplication, QMetaObject, QObject

    a = app()
    p = a.projects
    dialog = cast(QObject, a.window.findChild(QObject, "recoveryDialog"))
    discarded = []
    real = p.discardRecovery
    p.discardRecovery = lambda: discarded.append(True)
    try:
        for how in ("dismiss", "discard"):
            QMetaObject.invokeMethod(dialog, "open")
            QCoreApplication.processEvents()
            if how == "dismiss":
                QMetaObject.invokeMethod(dialog, "close")  # as Esc or a click outside
            else:
                dialog.cancelled.emit()  # pyright: ignore[reportAttributeAccessIssue]  (the Discard button's signal)
            QCoreApplication.processEvents()
            assert discarded == ([] if how == "dismiss" else [True]), (how, discarded)
    finally:
        p.discardRecovery = real
        QMetaObject.invokeMethod(dialog, "close")


@test
def cancelling_a_missing_video_moves_on_to_the_next_recovery_file():
    a = app()
    ws, p = a.workspace, a.projects
    close_all(a)
    normal_exit(p)
    first = open_photo_file(a, "relink-a.png")
    ws.setStyle("blur" if ws.doc.s["style"] != "blur" else "solid")
    second = open_photo_file(a, "relink-b.png")
    ws.setStyle("blur" if ws.doc.s["style"] != "blur" else "solid")
    p.autosave_now()
    assert wait(lambda: p.writing == 0 and len(recovery_files()) == 2)
    kept = [(f, f.read_bytes()) for f in recovery_files()]
    paths = [Path(first.path), Path(second.path)]
    close_all(a)
    for f, raw in kept:  # "a crash": the copies are back, and the photos are gone
        f.write_bytes(raw)
    for path in paths:
        path.unlink()
    asked: list[str] = []
    p.relinkWanted.connect(asked.append)
    assert p.scan() == 2
    p.restoreRecovery()
    assert wait(lambda: len(asked) == 1), asked
    p.relinkCancelled()  # this file's photo is not found: the NEXT copy is looked for
    assert wait(lambda: len(asked) == 2), asked
    assert asked[0] != asked[1], asked
    p.relinkCancelled()
    for f in recovery_files():  # (the copies stay for 7 days; the test removes them)
        p._delete(f)
    assert not recovery_files()
    p.found = []


@test
def a_recovery_copy_of_a_file_that_is_already_open_is_kept():
    """Restoring a copy whose file is already open shows nothing: the copy stays (it holds work nobody has seen)."""
    a = app()
    ws, p = a.workspace, a.projects
    close_all(a)
    normal_exit(p)
    d = open_photo_file(a, "already-open.png")
    ws.setStyle("blur" if ws.doc.s["style"] != "blur" else "solid")
    p.autosave_now()
    assert wait(lambda: p.writing == 0 and len(recovery_files()) == 1)
    f = recovery_files()[0]
    p.mine.clear()  # as if the app had crashed: the copy is not this run's to delete at exit
    assert p.scan() == 1
    p.restoreRecovery()
    assert wait(lambda: not p.busy and not p.found)  # (the restore has finished: the copy is taken from the list)
    assert f.exists(), "the recovery copy of an open file was deleted without being shown"
    assert p.found == []
    assert d in ws.docs_list  # (still open, as it was)
    close_all(a)


@test
def a_save_rewrites_the_recovery_copy_with_the_projects_key():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from engine import vault

    a = app()
    ws, p = a.workspace, a.projects
    close_all(a)
    normal_exit(p)
    d = open_analyzed(a, video("wide"))
    ws.setStyle("pixelate")
    p.autosave_now()
    assert wait(lambda: p.writing == 0 and len(recovery_files()) == 1)
    f = recovery_files()[0]
    assert vault.kind_of(f.read_bytes()) == vault.OS  # unsaved work: the operating system's key
    save_as(a, tmp() / ("rekey" + vault.SUFFIX), "a long password")
    # the recovery copy now uses the project's own key (the old copy, with the session key, is replaced)
    assert wait(lambda: vault.kind_of(f.read_bytes()) == vault.PASSWORD, 30), "the recovery copy kept the old key"
    assert d.project is not None and not p.busy
    normal_exit(p)
    assert not recovery_files()
    close_all(a)


@test
def a_project_save_that_fails_unexpectedly_ends_and_says_so():
    from engine import vault

    a = app()
    ws, p = a.workspace, a.projects
    close_all(a)
    open_photo_file(a, "fail_save.jpg")
    target = tmp() / ("failed" + vault.SUFFIX)
    real_write = vault.write

    def broken_write(path, model, key) -> None:
        raise RuntimeError("not an OS error")

    vault.write = broken_write
    try:
        p.chooseTarget(str(target))
        p.passwordGiven("a long password")
        assert wait(lambda: not p.busy, 30), "busy stayed on after a failed save"
    finally:
        vault.write = real_write
    assert not target.exists()
    assert a.studio.notice == "The project couldn't be saved. Try again.", a.studio.notice
    assert ws.doc.project is None  # nothing was saved, so the file is not a project
    p.saveAs(str(target), "a long password")  # and a later save works
    assert wait(lambda: target.exists() and not p.busy, 60)
    close_all(a)


if __name__ == "__main__":
    failed = 0
    only = sys.argv[1:]
    chosen = [fn for fn in tests if not only or any(o in fn.__name__ for o in only)]
    for fn in chosen:
        try:
            started = time.time()
            fn()
            print(f"PASS {fn.__name__} ({time.time() - started:.1f} s)", flush=True)
        except Exception:
            failed += 1
            print("FAIL", fn.__name__, flush=True)
            traceback.print_exc()
    print()
    print(f"{len(chosen) - failed} of {len(chosen)} passed")
    sys.stdout.flush()
    hard_exit(1 if failed else 0)
