"""Proxies (1.3 Part B, item 1): small encrypted copies of a large video's frames for editing. The files can't be read
without the key (and hold no plain picture), chunks can't be swapped, frames look like the original, a closed file's
proxy is deleted, the app uses it for the pictures while editing, and the export still reads the original.
Synthetic media only.

Run:  .venv\\Scripts\\python tests/test_proxy.py [words in test names]
"""

import os
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any, cast
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from hard_exit import hard_exit  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("REDACTSTUDIO_DEV", None)
os.environ["REDACTSTUDIO_ANIMATIONS"] = "0"
os.environ.setdefault("REDACTSTUDIO_SOUND", "null")
DATA = tempfile.mkdtemp(prefix="rs_test_proxy_")
os.environ["REDACTSTUDIO_DATA"] = DATA  # never the user's real folders

import cv2  # noqa: E402
import make_test_media  # noqa: E402
import numpy as np  # noqa: E402

from engine import proxy  # noqa: E402

tests = []


def test(fn):
    tests.append(fn)
    return fn


MEDIA = Path(tempfile.mkdtemp(prefix="rs_proxy_media_"))
APP: dict[str, Any] = {}


def uhd(seconds=2):
    path = MEDIA / "uhd.mp4"
    if not path.exists():
        make_test_media.make_video(path, w=3840, h=2160, seconds=seconds)
    return path


def psnr(a, b):
    mse = np.mean((a.astype(np.float32) - b.astype(np.float32)) ** 2)
    return 99.0 if mse == 0 else 10 * np.log10(255.0**2 / mse)


# ---------- the engine ----------


@test
def a_proxy_is_720p_encrypted_and_looks_like_the_original():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    key = proxy.new_key()
    folder = proxy.new_folder(MEDIA / "proxies")
    p = proxy.build(uhd(), folder, key)
    assert p is not None and p.made == p.total == 60, p and p.made
    assert p.size == (1280, 720)
    files = sorted(folder.iterdir())
    assert len(files) == (60 + proxy.CHUNK - 1) // proxy.CHUNK
    for f in files:
        data = f.read_bytes()
        # A plain JPEG starts with SOI + a marker (APP0 "JFIF" or DQT). Four bytes each: random ciphertext hits one
        # about once in 4 000 MB (a 3-byte FF D8 FF alone was hit by about 6 % of 1 MB encrypted chunks: flaky).
        for sign in (b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xdb", b"JFIF"):
            assert sign not in data, ("a plain JPEG in a proxy file", sign)
    cap = cv2.VideoCapture(str(uhd()))
    for i in range(60):
        ok, frame = cap.read()
        assert ok
        small = p.frame(i)
        assert small is not None and small.shape == (720, 1280, 3)
        if i % 13 == 0:
            want = cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
            assert psnr(small, want) > 32, (i, psnr(small, want))
    cap.release()
    assert p.frame(60) is None


@test
def without_the_key_or_with_chunks_swapped_nothing_can_be_read():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    key = proxy.new_key()
    folder = proxy.new_folder(MEDIA / "proxies")
    p = proxy.build(uhd(), folder, key)
    assert p is not None
    # Another key: every chunk fails its check, so every frame reads as missing (no error).
    other = proxy.Proxy(folder, proxy.new_key(), p.total, 3840, 2160)
    other.made = p.made
    assert other.frame(0) is None
    a, b = folder / "000000.bin", folder / "000001.bin"
    da, db = a.read_bytes(), b.read_bytes()
    a.write_bytes(db)
    b.write_bytes(da)
    # A chunk moved to another place fails its check too (its number is in the associated data).
    fresh = proxy.Proxy(folder, key, p.total, 3840, 2160)
    fresh.made = p.made
    assert fresh.frame(0) is None, "a chunk moved to another place was accepted"
    p.remove()
    assert not folder.exists()


@test
def a_damaged_or_cut_chunk_reads_as_missing_without_an_error():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    key = proxy.new_key()
    folder = proxy.new_folder(MEDIA / "proxies3")
    p = proxy.build(uhd(), folder, key)
    assert p is not None
    bad = folder / "000001.bin"
    data = bytearray(bad.read_bytes())
    data[len(data) // 2] ^= 0xFF  # one flipped byte inside the encrypted part
    bad.write_bytes(bytes(data))
    flipped = proxy.Proxy(folder, key, p.total, 3840, 2160)
    flipped.made = p.made
    assert flipped.frame(30) is None, "a damaged chunk gave a picture"
    assert flipped.frame(0) is not None, "the other chunks should still read"
    bad.write_bytes(bytes(data)[:100])  # cut short
    cut = proxy.Proxy(folder, key, p.total, 3840, 2160)
    cut.made = p.made
    assert cut.frame(30) is None, "a cut-short chunk gave a picture"
    p.remove()
    assert not folder.exists()


@test
def a_proxy_with_its_last_chunk_removed_is_refused():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    folder = proxy.new_folder(MEDIA / "proxies4")
    p = proxy.build(uhd(), folder, proxy.new_key())
    assert p is not None and p.last == 2  # 60 frames: chunks 0, 1 and 2 (the last one)
    (folder / "000002.bin").unlink()
    assert p.frame(0) is None, "a truncated proxy still gave a picture"
    assert not p.ready(0) and p.made == 0
    p.remove()
    assert not folder.exists()


@test
def a_build_that_fails_part_way_leaves_no_proxy_files():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    folder = proxy.new_folder(MEDIA / "proxies5")
    real = cv2.imencode
    calls = {"n": 0}

    def broken(*args: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 3:  # the third frame cannot be encoded
            return False, None
        return real(*args)

    with mock.patch.object(cv2, "imencode", broken):
        try:
            proxy.build(uhd(), folder, proxy.new_key())
        except RuntimeError:
            pass
        else:
            raise AssertionError("a frame that could not be encoded did not stop the build")
    assert not folder.exists(), "a part-made proxy was left on disk"


@test
def a_failed_chunk_write_leaves_no_temp_file():
    folder = proxy.new_folder(MEDIA / "proxies6")
    p = proxy.Proxy(folder, proxy.new_key(), 2, 3840, 2160)

    def broken(temp: Path, final: Path) -> None:
        raise OSError("disk full")

    with mock.patch.object(proxy, "finish", broken):
        try:
            p.write_chunk(0, [b"abc", b"def"])
        except OSError:
            pass
        else:
            raise AssertionError("the failed write was not reported")
    assert not any(folder.iterdir()), "a temp file was left behind"
    p.remove()


@test
def a_stopped_proxy_leaves_nothing_and_leftovers_are_deleted_at_start():
    import threading

    stop = threading.Event()
    stop.set()
    folder = proxy.new_folder(MEDIA / "proxies2")
    assert proxy.build(uhd(), folder, proxy.new_key(), stop=stop) is None
    assert not folder.exists()
    left = proxy.new_folder(MEDIA / "proxies2")
    (left / "000000.bin").write_bytes(b"x" * 100)
    proxy.remove_all(MEDIA / "proxies2")
    assert not any((MEDIA / "proxies2").iterdir())


@test
def removed_while_a_chunk_is_read_nothing_is_kept_and_the_key_is_gone():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM as RealAESGCM

    key = proxy.new_key()
    folder = proxy.new_folder(MEDIA / "proxies5")
    built = proxy.build(uhd(), folder, key)
    assert built is not None
    victim: dict[str, Any] = {}

    class RemovedMidRead:  # the first decryption removes the proxy, as a close does while a frame is being read
        def __init__(self, k: bytes) -> None:
            self.inner = RealAESGCM(k)

        def encrypt(self, *args: Any) -> bytes:
            return self.inner.encrypt(*args)

        def decrypt(self, *args: Any) -> bytes:
            if "proxy" in victim:
                victim.pop("proxy").remove()
            return self.inner.decrypt(*args)

    with mock.patch("cryptography.hazmat.primitives.ciphers.aead.AESGCM", RemovedMidRead):
        p = proxy.Proxy(folder, key, built.total, 3840, 2160)
        p.made = built.made
        victim["proxy"] = p
        assert p.frame(0) is None, "a frame came back from a proxy that was removed during the read"
    assert not p.chunks, "a decrypted chunk stayed in memory after the proxy was removed"
    assert not p.key, "the key stayed in memory after the proxy was removed"
    assert p.made == 0 and not folder.exists()
    assert p.frame(0) is None
    try:
        p.write_chunk(0, [b"x"])
    except RuntimeError:
        pass
    else:
        raise AssertionError("a removed proxy wrote a chunk")
    assert not folder.exists()


# ---------- the app ----------


def app() -> Any:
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


def wait(cond, sec=60):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + sec
    while time.time() < end and not cond():
        QCoreApplication.processEvents()
        time.sleep(0.02)
    return cond()


@test
def the_app_edits_a_4k_video_on_its_proxy_and_exports_the_original():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from studio import paths

    a = app()
    w = a.workspace
    w.openFiles([str(uhd())])
    assert wait(lambda: w.loaded and not w.busy, 60)
    d = w.doc
    assert wait(lambda: w.proxies.progress(d) >= 1.0, 120), "no proxy was made"
    pr = w.proxies.get(d)
    assert pr is not None
    folder = pr.folder
    assert folder.parent == paths.PROXY_DIR and folder.is_dir()
    assert wait(lambda: any(r["proxyProgress"] == 1.0 for r in w.docs), 10), "MEDIA did not show the proxy done"
    w.analyze()
    assert wait(lambda: w.analyzed and not w.busy, 240)
    w.seek(30, False)
    assert wait(lambda: d.raw is not None and d.raw[0] == 30 and d.raw[1].shape[0] == 720, 30), "not the proxy"
    assert wait(lambda: w.hiddenCount >= 1, 30), "the faces were not redacted on the proxy's picture"
    # Playing: the frames come from the finished proxy (quick for 4K and HDR), still redacted
    w.togglePlay()
    assert wait(lambda: w.player is not None and w.player.proxy is not None, 10), "playback did not use the proxy"
    assert wait(lambda: w.frameIndex > 32, 10)
    w.togglePlay()
    assert wait(lambda: not w.playing, 10)
    # Off: the original again
    w.toggleProxies()
    assert wait(lambda: d.raw is not None and d.raw[1].shape[0] == 2160, 30), "proxies off, still the proxy"
    w.toggleProxies()
    # The export reads the original: full size
    w.exportCurrent()
    assert wait(lambda: a.queue._model.rows and a.queue._model.rows[-1]["status"] in ("done", "failed"), 600)
    row = a.queue._model.rows[-1]
    assert row["status"] == "done", row
    out = cv2.VideoCapture(row["receipt"]["outPath"])
    assert out.isOpened()
    assert int(out.get(cv2.CAP_PROP_FRAME_WIDTH)) == 3840 and int(out.get(cv2.CAP_PROP_FRAME_HEIGHT)) == 2160
    out.release()
    # Closing the file deletes its proxy at once
    w.closeCurrent()
    assert wait(lambda: not folder.exists(), 10), "the proxy stayed after the file was closed"


if __name__ == "__main__":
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
