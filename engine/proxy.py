"""Proxies: a small, quick copy of a large video's frames, for editing only (1.3 Part B, item 1).

Each frame is made 720 pixels on its short side and stored as a JPEG, CHUNK frames to a file, and every file is
ENCRYPTED (AES-256-GCM, the cryptography package, as engine/vault.py) with a key that lives in memory only (one per
run of the app: studio/proxies.py). No plain picture or video file is ever written: without the key the files are
random bytes, and once the app has closed nobody has the key any more. The associated data of each chunk names its
proxy and its place, so chunks cannot be swapped or replayed into another proxy.

    chunk file:  nonce (12) | AES-GCM(count (4) | offsets (4 per frame + 1) | the JPEGs one after another) with tag

The associated data of a chunk holds its proxy's id, its number and a flag for the LAST chunk. A chunk that is cut
short or damaged reads as missing (None), and a proxy whose last chunk is missing or damaged is refused as a whole,
so the app shows the original instead. The export NEVER reads a proxy: it always reads the original
(studio/export_queue.py, engine/export.py)."""

from __future__ import annotations

import os
import secrets
import shutil
import struct
import threading
import zlib
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np

from engine.common import PathLike
from engine.hdr import open_video
from engine.names import finish, temp_name

SHORT_SIDE = 720  # "720p": the short side, so a portrait video is 720 wide
CHUNK = 24  # frames per file (about 1 MB)
QUALITY = 85  # JPEG quality of a proxy frame
NONCE_BYTES = 12
LARGER_THAN = 1920 * 1080  # videos with more pixels than 1080p get a proxy by themselves


def wanted(width: int, height: int) -> bool:
    """A proxy is made by itself for videos larger than 1080p (either way round)."""
    return width * height > LARGER_THAN


def new_key() -> bytes:
    """A random 256-bit key, memory only."""
    return secrets.token_bytes(32)


def size_for(width: int, height: int) -> tuple[int, int]:
    """The proxy's frame size: SHORT_SIDE on the short side (never larger than the original), even numbers."""
    k = min(1.0, SHORT_SIDE / max(1, min(width, height)))
    return max(2, int(round(width * k / 2)) * 2), max(2, int(round(height * k / 2)) * 2)


class Proxy:
    """One proxy on disk (a folder of encrypted chunks) and its reader. frame(i) gives frame i at the proxy's size
    (or None while it is not made yet). Thread-safe; a few decrypted chunks are kept in memory."""

    KEEP = 6  # decrypted chunks kept in memory

    def __init__(self, folder: PathLike, key: bytes, total: int, width: int, height: int):
        self.folder = Path(folder)
        self.key = key
        self.id = self.folder.name.encode()
        self.total = total
        self.width, self.height = width, height  # the ORIGINAL's size
        self.size = size_for(width, height)
        self.made = 0  # frames ready (0..total)
        self.last: int | None = None  # number of the LAST chunk, set when the proxy is complete (None while made)
        self.verified = False  # the last chunk was read and checked
        self.refused = False  # the last chunk is missing or damaged: the whole proxy is refused
        self.lock = threading.Lock()
        self.chunks = OrderedDict()
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        self._aes: AESGCM | None = AESGCM(key)  # made once per key; None once removed (then nothing is read or kept)

    def _aad(self, n: int, last: bool = False) -> bytes:
        return b"RSPROXY2" + self.id + struct.pack(">IB", n, 1 if last else 0)

    def _path(self, n: int) -> Path:
        return self.folder / f"{n:06d}.bin"

    def _set_made(self, n: int) -> None:
        """Frames ready, set by the builder under the lock. A removed proxy never becomes ready again."""
        with self.lock:
            if self._aes is not None:
                self.made = n

    def write_chunk(self, n: int, jpegs: list[bytes], last: bool = False) -> None:
        offsets, at = [], 0
        for j in jpegs:
            offsets.append(at)
            at += len(j)
        offsets.append(at)
        payload = struct.pack(f">I{len(offsets)}I", len(jpegs), *offsets) + b"".join(jpegs)
        nonce = secrets.token_bytes(NONCE_BYTES)
        with self.lock:
            aes = self._aes
        if aes is None:
            raise RuntimeError("the proxy was removed")
        sealed = nonce + aes.encrypt(nonce, payload, self._aad(n, last))
        final = self._path(n)
        temp = temp_name(final)
        try:
            temp.write_bytes(sealed)
            finish(temp, final)
        except BaseException:
            temp.unlink(missing_ok=True)
            raise

    def _chunk(self, n: int) -> list[bytes] | None:
        """The frames of chunk n, or None when the chunk is missing, cut short or damaged (it reads as not made)."""
        with self.lock:
            if self._aes is None:  # removed: nothing is read again
                return None
            if n in self.chunks:
                self.chunks.move_to_end(n)
                return self.chunks[n]
            aes = self._aes
        from cryptography.exceptions import InvalidTag

        try:
            sealed = self._path(n).read_bytes()
            payload = aes.decrypt(sealed[:NONCE_BYTES], sealed[NONCE_BYTES:], self._aad(n, n == self.last))
            (count,) = struct.unpack_from(">I", payload, 0)
            if count > CHUNK:
                raise ValueError("too many frames in a chunk")
            offsets = struct.unpack_from(f">{count + 1}I", payload, 4)
            start = 4 + 4 * (count + 1)
            if offsets[-1] != len(payload) - start:
                raise ValueError("a chunk's frame table does not match its size")
            frames = [payload[start + offsets[i] : start + offsets[i + 1]] for i in range(count)]
        except (OSError, ValueError, InvalidTag, struct.error, zlib.error):
            return None
        with self.lock:
            if self._aes is None:  # removed while this chunk was read: the plain frames are not kept
                return None
            self.chunks[n] = frames
            while len(self.chunks) > self.KEEP:
                self.chunks.popitem(last=False)
        return frames

    def _sound(self) -> bool:
        """False once the proxy is known to be cut short: its last chunk is missing or damaged. Then the whole proxy
        is refused (made = 0), so the app shows the original. Checked once, then remembered."""
        if self.refused:
            return False
        if self.last is None or self.verified:
            return True
        if self._chunk(self.last) is None:
            with self.lock:
                self.refused = True
                self.chunks.clear()
                self.made = 0
            return False
        self.verified = True
        return True

    def ready(self, index: int) -> bool:
        with self.lock:
            return 0 <= index < self.made

    def frame(self, index: int) -> np.ndarray | None:
        """Frame `index` at the proxy's size (BGR), or None when it is not made (yet), damaged, or refused."""
        if not self.ready(index) or not self._sound():
            return None
        frames = self._chunk(index // CHUNK)
        if frames is None or index % CHUNK >= len(frames):
            return None
        return cv2.imdecode(np.frombuffer(frames[index % CHUNK], np.uint8), cv2.IMREAD_COLOR)

    def remove(self) -> None:
        """Delete every file of this proxy (its key goes with this object)."""
        with self.lock:
            self._aes = None  # the key goes with it: nothing is read, cached or written again
            self.key = b""
            self.chunks.clear()
            self.made = 0
        shutil.rmtree(self.folder, ignore_errors=True)


def build(
    path: PathLike,
    folder: PathLike,
    key: bytes,
    progress: Callable[[float], None] | None = None,
    stop=None,
    proxy: Proxy | None = None,
) -> Proxy | None:
    """Make the proxy of a video into `folder` (a new, empty folder). Frames are numbered as the app's own decoder
    numbers them (OpenCV, read one after another). Usable while it is made: proxy.made says how far it is. Returns
    the proxy, or None if stopped (its files are then removed) or the video can't be read."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    cap = open_video(path)  # (HDR: tone-mapped, as the original is shown: engine/hdr.py)
    if not cap.isOpened():
        shutil.rmtree(folder, ignore_errors=True)
        return None
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        width, height = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        if proxy is None:
            proxy = Proxy(folder, key, total, width, height)
        w, h = proxy.size
        jpegs, n, i = [], 0, 0
        while True:
            if stop is not None and stop.is_set():
                proxy.remove()
                return None
            ok, frame = cap.read()
            if not ok:
                break
            assert frame is not None  # (read() gives a picture when ok)
            if len(jpegs) == CHUNK:
                # More frames follow, so this full chunk is not the last one (only the final chunk is flagged).
                proxy.write_chunk(n, jpegs)
                n, jpegs = n + 1, []
                proxy._set_made(i)
                if progress is not None:
                    progress(min(1.0, i / max(1, total)))
            if frame.shape[1] != w or frame.shape[0] != h:
                frame = cv2.resize(frame, (w, h), interpolation=cv2.INTER_AREA)
            ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, QUALITY])
            if not ok:
                raise RuntimeError("a proxy frame could not be encoded")
            jpegs.append(buf.tobytes())
            i += 1
        if jpegs:
            proxy.write_chunk(n, jpegs, last=True)
            proxy.last = n  # (set before made, so a reader never sees a complete proxy without its last flag)
        proxy._set_made(i)
        proxy.total = i  # (the frame count in a file's header can be a little off)
        if progress is not None:
            progress(1.0)
        return proxy
    except BaseException:
        if proxy is not None:
            proxy._set_made(0)  # (not ready: the folder below goes too, so no part-made proxy is left on disk)
        shutil.rmtree(folder, ignore_errors=True)
        raise
    finally:
        cap.release()


def remove_all(root: PathLike) -> None:
    """Delete every proxy left in this folder (a run that did not close normally): their keys are gone with it."""
    root = Path(root)
    if root.is_dir():
        for child in root.iterdir():
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink(missing_ok=True)


def new_folder(root: PathLike) -> Path:
    """A new folder for one proxy, with a random name (never the video's name)."""
    folder = Path(root) / secrets.token_hex(8)
    os.makedirs(folder, exist_ok=False)
    return folder
