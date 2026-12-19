"""Finished preview pictures, kept in memory so scrubbing over parts already seen is instant (never on disk).

A picture is kept under (file, frame, size on screen, state): `state` is a fingerprint of EVERYTHING the picture
depends on (engine/render.py's Scene: the settings, face choices, merges and areas, the analysis, the captions and their
styles, the render back end). Any change gives a new state, so an old picture can never be shown for a new choice;
pictures of a file's older states are dropped as soon as its state changes. Least recently used pictures go first when
the limit (Settings, MB) is reached. Hold to reveal (the original) is never kept."""

from __future__ import annotations

import hashlib
import pickle
import threading
from collections import OrderedDict

import numpy as np

DEFAULT_MB = 512
CHOICES_MB = (0, 256, 512, 1024, 2048)  # 0 = off


def state_of(*parts) -> str:
    """A fingerprint of the things a picture depends on (plain data and dataclasses: pickled, then hashed)."""
    data = pickle.dumps(parts, protocol=5)
    return hashlib.blake2b(data, digest_size=16).hexdigest()


def _arrays(value) -> list[np.ndarray]:
    """Every picture (NumPy array) inside a value: an array, or tuples / lists / dicts of them."""
    if isinstance(value, np.ndarray):
        return [value]
    if isinstance(value, (tuple, list)):
        return [a for v in value for a in _arrays(v)]
    if isinstance(value, dict):
        return [a for v in value.values() for a in _arrays(v)]
    return []


def size_of(picture: np.ndarray, extra: object) -> int:
    """The real memory an entry holds: EVERY array in it (the picture and what rides along, e.g. the redacted picture
    kept for the eyedropper), each counted once (the picture is often the same array as the redacted one)."""
    seen: dict[int, int] = {}
    for array in [picture, *_arrays(extra)]:
        seen.setdefault(id(array), int(array.nbytes))
    return sum(seen.values())


class RenderCache:
    def __init__(self, limit_mb=DEFAULT_MB):
        self.lock = threading.Lock()
        self.items = OrderedDict()  # key -> (picture, extra)
        self.sizes = {}  # key -> the bytes the entry counts (all its arrays)
        self.bytes = 0
        self.limit = int(limit_mb) * 1024 * 1024
        self.states = {}  # file id -> its current state
        self.hits = self.misses = 0

    def set_limit(self, mb):
        with self.lock:
            self.limit = max(0, int(mb)) * 1024 * 1024
            self._trim()

    def _drop_key(self, key):
        """Forget one entry and the bytes it counted (the lock is held by the caller)."""
        self.items.pop(key, None)
        self.bytes -= self.sizes.pop(key, 0)

    def _trim(self):
        while self.items and self.bytes > self.limit:
            self._drop_key(next(iter(self.items)))

    def note_state(self, doc_id, state):
        """The file's state now: pictures of its other states are dropped (they can never be shown again)."""
        with self.lock:
            if self.states.get(doc_id) == state:
                return
            self.states[doc_id] = state
            for key in [k for k in self.items if k[0] == doc_id and k[3] != state]:
                self._drop_key(key)

    def get(self, key):
        with self.lock:
            item = self.items.get(key)
            if item is None:
                self.misses += 1
                return None
            self.items.move_to_end(key)
            self.hits += 1
            return item

    def put(self, key, picture, extra=None):
        size = size_of(picture, extra)  # (outside the lock: cheap, and it only reads the arrays' sizes)
        with self.lock:
            if self.limit <= 0 or size > self.limit or self.states.get(key[0]) != key[3]:
                return  # (off, too big, or the state changed while it was drawn)
            self._drop_key(key)  # (an older picture under the same key is replaced)
            self.items[key] = (picture, extra)
            self.sizes[key] = size
            self.bytes += size
            self._trim()

    def drop(self, doc_id):
        with self.lock:
            for key in [k for k in self.items if k[0] == doc_id]:
                self._drop_key(key)
            self.states.pop(doc_id, None)

    def clear(self):
        with self.lock:
            self.items.clear()
            self.sizes.clear()
            self.bytes = 0
            self.states.clear()
