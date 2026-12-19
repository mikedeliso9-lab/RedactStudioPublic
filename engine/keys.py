"""Keyframes: a value that changes over the frames of a video. No UI, no Qt.

A track is a plain dict, so it copies into History and saves in a project:
  {frame: key}   frame: int, or its str (a project read back from JSON has str frames)
  key            a value (a number, or a list / tuple of numbers), meaning ease "hold";
                 or {"v": value, "ease": EASE}
The ease of a key says how the value travels from THIS key to the NEXT one:
  "hold"         stays at this key's value until the next key (a step: today's area corrections)
  "linear"       a straight line
  "ease_in"      starts slowly (t * t)
  "ease_out"     ends slowly (1 - (1 - t) ** 2)
  "ease_in_out"  both (smoothstep: t * t * (3 - 2 * t))
Before the first key the value is `default` (None: the first key's value); after the last key it is the last key's.
Every value in one track has the same shape (all numbers, or all lists of the same length).
"""

from __future__ import annotations

from typing import Any, Sequence, Union

EASES = ("hold", "linear", "ease_in", "ease_out", "ease_in_out")

Value = Union[float, Sequence[float]]
Track = dict[Any, Any]

_MISSING: Any = object()


def _valid_ease(ease: Any) -> str:
    """The ease itself when it is known, else "hold"."""
    if isinstance(ease, str) and ease in EASES:
        return ease
    return "hold"


def _plain(value: Any) -> Any:
    """A value as plain Python: a float, or a list of floats."""
    if isinstance(value, (list, tuple)):
        return [float(x) for x in value]
    return float(value)


def _slot(track: Track, frame: Any) -> Any:
    """The dict key that holds this frame (the int or the str form), or _MISSING."""
    f = int(frame)
    if f in track:
        return f
    s = str(f)
    if s in track:
        return s
    return _MISSING


def key(value: Value, ease: str = "hold") -> dict[str, Any]:
    """One key as stored: {"v": value as float or list of floats, "ease": ease}. An unknown ease is "hold"."""
    return {"v": _plain(value), "ease": _valid_ease(ease)}


def value_of(k: Any) -> Value:
    """The value of a stored key (a plain value, or the "v" of a dict)."""
    if isinstance(k, dict):
        stored: Any = k.get("v")
        return stored
    value: Any = k
    return value


def ease_of(k: Any) -> str:
    """The ease of a stored key: "hold" for a plain value or an unknown ease."""
    if isinstance(k, dict):
        return _valid_ease(k.get("ease"))
    return "hold"


def frames(track: Track | None) -> list[int]:
    """The track's frames as ints, sorted. None or {} -> []."""
    if not track:
        return []
    return sorted({int(f) for f in track})


def get(track: Track | None, frame: int) -> Any:
    """The stored key exactly at this frame (int or str key), or None."""
    if not track:
        return None
    slot = _slot(track, frame)
    if slot is _MISSING:
        return None
    return track[slot]


def shape(t: float, ease: str) -> float:
    """How far along (0..1) at time t (0..1) for this ease. "hold" -> 0.0 for t < 1, 1.0 at t >= 1.
    t is clamped to 0..1 first."""
    x = min(1.0, max(0.0, float(t)))
    if ease == "linear":
        return x
    if ease == "ease_in":
        return x * x
    if ease == "ease_out":
        return 1.0 - (1.0 - x) ** 2
    if ease == "ease_in_out":
        return x * x * (3.0 - 2.0 * x)
    # "hold", and any unknown ease
    return 1.0 if x >= 1.0 else 0.0


def _mix_one(a: float, b: float, s: float, angle: bool) -> float:
    """One number moved from a to b by s. An angle takes the shorter way round."""
    if s == 0:
        return float(a)
    if s == 1:
        return float(b)
    if angle:
        d = (b - a + 180.0) % 360.0 - 180.0
        v = a + d * s
        return (v + 180.0) % 360.0 - 180.0
    return float(a + (b - a) * s)


def mix(a: Value, b: Value, s: float, angles: Sequence[int] = ()) -> Value:
    """a + (b - a) * s, for a number or element by element for lists (returns a list of floats then).
    Indexes in `angles` are degrees and take the shorter way round (170 -> -170 passes 180, not 0); the result is
    kept in -180..180. s == 0 returns a's values exactly, s == 1 b's (as floats)."""
    angle_set = set(angles)
    av: Any = a
    bv: Any = b
    if isinstance(av, (list, tuple)):
        b_items: list[Any] = list(bv) if isinstance(bv, (list, tuple)) else [bv]
        out: list[float] = [
            _mix_one(float(x), float(y), s, i in angle_set) for i, (x, y) in enumerate(zip(av, b_items))
        ]
        return out
    b_num: Any = bv[0] if isinstance(bv, (list, tuple)) else bv
    return _mix_one(float(av), float(b_num), s, 0 in angle_set)


def value_at(track: Track | None, frame: int, default: Value | None = None, angles: Sequence[int] = ()) -> Value | None:
    """The track's value at this frame, as described at the top. Exactly at a key: that key's value (as floats).
    An empty track returns `default`."""
    fs = frames(track)
    if not track or not fs:
        return default
    first, last = fs[0], fs[-1]
    if frame < first:
        if default is not None:
            return default
        return _plain(value_of(get(track, first)))
    if frame >= last:
        return _plain(value_of(get(track, last)))
    if frame in fs:
        return _plain(value_of(get(track, frame)))
    # frame lies strictly between two keys
    before = max(f for f in fs if f < frame)
    after = min(f for f in fs if f > frame)
    key_a = get(track, before)
    key_b = get(track, after)
    t = (frame - before) / (after - before)
    s = shape(t, ease_of(key_a))
    return mix(value_of(key_a), value_of(key_b), s, angles)


def put(track: Track, frame: int, value: Value, ease: str | None = None) -> Track:
    """Set (or replace) the key at this frame, in place, and return the track. ease None keeps the ease of a key
    already there (else "hold"). Removes a str-frame duplicate of the same frame. Frames are stored as int."""
    f = int(frame)
    existing = get(track, f)
    if ease is None:
        ease_final = ease_of(existing) if existing is not None else "hold"
    else:
        ease_final = _valid_ease(ease)
    track.pop(str(f), None)
    track[f] = key(value, ease_final)
    return track


def remove(track: Track, frame: int) -> Track:
    """Remove the key at this frame (int or str), in place; no error if there is none. Returns the track."""
    f = int(frame)
    track.pop(f, None)
    track.pop(str(f), None)
    return track


def move(track: Track, old: int, new: int) -> Track:
    """Move the key at `old` to `new` (replacing a key there), in place, keeping value and ease. No key at old:
    unchanged. Returns the track."""
    if _slot(track, old) is _MISSING:
        return track
    stored = track[_slot(track, old)]
    remove(track, old)
    remove(track, new)
    track[int(new)] = stored
    return track


def set_ease(track: Track, frame: int, ease: str) -> Track:
    """Change the ease of the key at this frame, in place (no key there: unchanged). An unknown ease is "hold".
    Returns the track."""
    slot = _slot(track, frame)
    if slot is _MISSING:
        return track
    stored = track[slot]
    track[slot] = {"v": _plain(value_of(stored)), "ease": _valid_ease(ease)}
    return track


def normalized(track: Track | None) -> dict[int, dict[str, Any]]:
    """A copy with int frames and every key as {"v", "ease"} (how a project stores it)."""
    out: dict[int, dict[str, Any]] = {}
    if not track:
        return out
    # str frames first, so an int frame (the one put() keeps) wins over a stray str duplicate
    for raw, stored in sorted(track.items(), key=lambda kv: isinstance(kv[0], int)):
        out[int(raw)] = {"v": _plain(value_of(stored)), "ease": ease_of(stored)}
    return out
