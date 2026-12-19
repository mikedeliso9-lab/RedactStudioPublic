"""The project model: everything about ONE edit, never the media itself. Non-destructive: the original file is only
ever read. A project file (.redact, engine/vault.py) holds this model, encrypted.

The model (a plain dict, JSON-safe once packed):
  schema    the format's version (SCHEMA); older ones are brought up to date by MIGRATIONS
  app       the RedactStudio version that wrote it
  source    the media: path, name, SHA-256 fingerprint, size in bytes, kind ("photos" / "videos"), width, height,
            fps, frames. Never a copy of the media, never a frame or a thumbnail.
  edit      what History works on: "s" (style settings), "choices" (face choices: photos on / off / manual boxes;
            videos {face number: [(first, last, redacted)]}, "same" merges; areas in both), "cap" (captions and their
            styles, the text box, export options), and "trim" / "crop" (empty until part B)
  faces     photos: the faces found ([x, y, w, h, score])
  analysis  videos: where every face is in every frame (tracking.Analysis), WITHOUT the small scrub pictures, the
            SFace "looks" and the five face points (they describe a real face; they stay in memory only)
  names     videos: face number -> "Person n"

Numbers in the analysis keep their exact type (Python float, NumPy float32 / float64): NumPy mixes them by type, so a
reopened project draws exactly the same pixels as before it was saved (tests/test_project.py checks it)."""

from __future__ import annotations

import copy
import hashlib
from dataclasses import asdict, fields
from pathlib import Path
from typing import Any

import numpy as np

SCHEMA = 6
NEWER = "newer"  # load(): made by a newer RedactStudio


class ProjectError(ValueError):
    """A project that can't be used. kind: "newer" (a newer app made it) or "damaged"."""

    def __init__(self, kind):
        super().__init__(kind)
        self.kind = kind


def fingerprint(path, chunk=1 << 20, stop=None) -> str:
    """The SHA-256 of a file's bytes (hex): how a moved video is found again. Reads, never writes."""
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(chunk):
            if stop is not None and stop.is_set():
                raise InterruptedError
            digest.update(block)
    return digest.hexdigest()


def source_info(path, kind, width, height, fps=0.0, frames=0, sha256=None) -> dict:
    p = Path(path)
    return {
        "path": str(p),
        "name": p.name,
        "sha256": sha256 if sha256 is not None else fingerprint(p),
        "bytes": p.stat().st_size,
        "kind": kind,
        "width": int(width),
        "height": int(height),
        "fps": float(fps),
        "frames": int(frames),
    }


# ---------- numbers with their type ----------


def _num(v):
    """A number, JSON-safe, keeping its type: Python float / int as is, NumPy float32 / float64 tagged."""
    if isinstance(v, np.floating):
        return ["f4" if v.dtype == np.float32 else "f8", float(v)]
    if isinstance(v, np.integer):
        return int(v)
    return v


def _unnum(v) -> Any:
    if isinstance(v, list) and len(v) == 2 and v[0] in ("f4", "f8"):
        return np.float32(v[1]) if v[0] == "f4" else np.float64(v[1])
    return v


def _tuples(v):
    """Lists (from JSON) back into tuples, all the way down (the analysis signature is a tuple of tuples)."""
    return tuple(_tuples(x) for x in v) if isinstance(v, list) else v


# ---------- the analysis ----------

BOX_FIELDS = ("id", "x", "y", "w", "h", "kind", "score", "vx", "vy", "oval", "angle", "strength_width")


def pack_analysis(a) -> dict | None:
    if a is None:
        return None
    frames = {}
    for index, boxes in a.frames.items():
        frames[str(index)] = [
            [_num(p.id), _num(p.x), _num(p.y), _num(p.w), _num(p.h), p.kind, _num(p.score), _num(p.vx), _num(p.vy),
             None if p.oval is None else [_num(v) for v in p.oval], _num(p.angle), _num(p.strength_width)]
            for p in boxes
        ]  # fmt: skip
    return {
        "fps": a.fps,
        "start": a.start,
        "stop": a.stop,
        "signature": list(a.signature),
        "size": list(a.size),
        "seconds": a.seconds,
        "frames": frames,
        "detected": [int(i) for i, v in a.detected.items() if v],
        "tracks": {str(k): {kk: _num(vv) for kk, vv in v.items()} for k, v in a.tracks.items()},
        "scene_cuts": [int(c) for c in getattr(a, "scene_cuts", None) or []],  # reframe smooths scene by scene
        "complete": bool(getattr(a, "complete", False)),  # from frame 0 to the end (only such a one is exported)
    }


def unpack_analysis(data):
    if data is None:
        return None
    from engine.tracking import Analysis, Placed

    a = Analysis(data["fps"], data["start"], _tuples(data["signature"]))
    a.stop = data["stop"]
    a.size = tuple(data["size"])
    a.seconds = data["seconds"]
    detected = set(data["detected"])
    for index, boxes in data["frames"].items():
        i = int(index)
        placed = []
        for b in boxes:
            pid, x, y, w, h, kind, score, vx, vy, oval, angle, sw = b
            placed.append(
                Placed(
                    _unnum(pid),
                    _unnum(x),
                    _unnum(y),
                    _unnum(w),
                    _unnum(h),
                    kind,
                    _unnum(score),
                    _unnum(vx),
                    _unnum(vy),
                    None,
                    None if oval is None else tuple(_unnum(v) for v in oval),
                    _unnum(angle),
                    _unnum(sw),
                )  # fmt: skip
            )
        a.frames[i] = placed
        a.detected[i] = i in detected
    a.tracks = {int(k): {kk: _unnum(vv) for kk, vv in v.items()} for k, v in data["tracks"].items()}
    a.scene_cuts = [int(c) for c in data.get("scene_cuts") or []]
    a.complete = bool(data.get("complete", False))
    return a


# ---------- face choices ----------


def pack_choices(choices: dict, video: bool) -> dict:
    """Video face numbers are int keys (JSON keys are strings): written as "t<number>"."""
    choices = copy.deepcopy(choices or {})
    if not video:
        return choices
    out = {}
    for k, v in choices.items():
        if isinstance(k, int):
            out[f"t{k}"] = [list(x) for x in v]
        elif k == "same":
            out[k] = {"to": {str(a): b for a, b in v.get("to", {}).items()}, "not": v.get("not", [])}
        else:
            out[k] = v
    return out


def unpack_choices(data: dict, video: bool) -> dict:
    data = copy.deepcopy(data or {})
    if not video:
        return data
    out = {}
    for k, v in data.items():
        if k.startswith("t") and k[1:].isdigit():
            out[int(k[1:])] = [tuple(x) for x in v]
        elif k == "same":
            out[k] = {"to": {int(a): b for a, b in v.get("to", {}).items()}, "not": v.get("not", [])}
        else:
            out[k] = v
    return out


# ---------- captions ----------


def _style(data):
    from engine.caption_style import CaptionStyle

    known = {f.name for f in fields(CaptionStyle)}
    return CaptionStyle(**{k: v for k, v in (data or {}).items() if k in known})


def pack_captions(c) -> dict | None:
    """A CapDoc (studio/captions_ctl.py) as plain data. Caption words are stored as places in the word list, so the
    words stay shared (redacting a word changes the caption too), as in memory."""
    if c is None:
        return None
    where = {id(w): i for i, w in enumerate(c.words)}
    caps = []
    for k in c.captions:
        caps.append(
            {
                "words": [where[id(w)] if id(w) in where else asdict(w) for w in k.words],
                "start": k.start,
                "end": k.end,
                "style": k.style,
                "lines": list(k.lines),
            }
        )
    return {
        "words": [asdict(w) for w in c.words],
        "language": c.language,
        "captions": caps,
        "style": asdict(c.style),
        "overrides": {str(i): asdict(s) for i, s in c.overrides.items()},
        "options": copy.deepcopy(c.options),
        "findings": [asdict(f) for f in c.findings],
        "shown": c.shown,
    }


def unpack_captions(data) -> dict | None:
    """The fields of a CapDoc (the studio makes the CapDoc: CapDoc(**fields))."""
    if data is None:
        return None
    from engine.captions import Caption, Word
    from engine.sensitive import Finding

    words = [Word(**w) for w in data["words"]]
    caps = [
        Caption(
            [words[w] if isinstance(w, int) else Word(**w) for w in k["words"]],
            k["start"],
            k["end"],
            k["style"],
            list(k["lines"]),
        )  # fmt: skip
        for k in data["captions"]
    ]
    return {
        "words": words,
        "language": data["language"],
        "captions": caps,
        "style": _style(data["style"]),
        "overrides": {int(i): _style(s) for i, s in data["overrides"].items()},
        "options": data["options"],
        "findings": [Finding(**f) for f in data["findings"]],
        "shown": data["shown"],
    }


# ---------- the whole model ----------


def make(source: dict, s: dict, choices: dict, cap, *, faces=None, analysis=None, names=None, app="") -> dict:
    """The model of one edit (the module's docstring lists its parts), packed: ready for the vault."""
    video = source["kind"] == "videos"
    return {
        "schema": SCHEMA,
        "app": app,
        "source": dict(source),
        "edit": {
            "s": dict(s),
            "choices": pack_choices(choices, video),
            "cap": pack_captions(cap),
            "trim": None,  # in / out points (part B)
            "crop": None,  # (part B)
        },
        "faces": None
        if faces is None
        else {  # (their own number type: the redaction is worked out from them)
            "dtype": str(np.asarray(faces).dtype),
            "rows": [[float(v) for v in f] for f in np.asarray(faces).reshape(-1, 5)],
        },
        "analysis": pack_analysis(analysis) if video else None,
        "names": {str(k): v for k, v in (names or {}).items()},
    }


def unpack(model: dict) -> dict:
    """The model with its parts as the app uses them: choices with int keys, the CapDoc fields, an Analysis, the
    faces as an array. Any part with the wrong shape or type raises ProjectError("damaged") (never another error)."""
    try:
        return _unpack(migrate(model))  # (an older model's upgrade steps read its parts too)
    except ProjectError:
        raise
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, OverflowError, RecursionError) as e:
        raise ProjectError("damaged") from e


FACE_DTYPES = ("float32", "float64")  # the only number types the faces are ever saved with


def _unpack(model: dict) -> dict:
    if model["source"].get("kind") not in ("photos", "videos"):
        raise ProjectError("damaged")
    video = model["source"]["kind"] == "videos"
    edit = model["edit"]
    faces = model.get("faces")
    if faces is not None and faces.get("dtype") not in FACE_DTYPES:
        raise ProjectError("damaged")
    return {
        "source": model["source"],
        "app": model.get("app", ""),
        "s": dict(edit["s"]),
        "choices": unpack_choices(edit["choices"], video),
        "cap": unpack_captions(edit.get("cap")),
        # (a transcript made before schema 6: its times are on the sound's own clock; the studio moves them)
        "cap_on_sound_clock": isinstance(edit.get("cap"), dict) and edit["cap"].get("sound_clock") is True,
        "trim": edit.get("trim"),
        "crop": edit.get("crop"),
        "faces": None if faces is None else np.asarray(faces["rows"], dtype=np.dtype(faces["dtype"])).reshape(-1, 5),
        "analysis": unpack_analysis(model.get("analysis")),
        "names": {int(k): v for k, v in model.get("names", {}).items()},
    }


# ---------- versions ----------


def _from_0(m):
    """Schema 0 (never released; the shape the tests use to prove migrations work): the edit's parts were at the top
    and there was no trim / crop."""
    m = dict(m)
    m["edit"] = {"s": m.pop("s"), "choices": m.pop("choices"), "cap": m.pop("cap", None), "trim": None, "crop": None}
    m["schema"] = 1
    return m


def _from_1(m):
    """Schema 1 (1.3.0 development builds): the analysis had no scene cuts. They can't be found again without the
    video, so such a project's reframe smooths across cuts, as it did before."""
    m = dict(m)
    if isinstance(m.get("analysis"), dict):
        m["analysis"] = {**m["analysis"], "scene_cuts": []}
    m["schema"] = 2
    return m


def _from_2(m):
    """Schema 2: no "complete". Only whole-video analyses (from the ANALYZE screen) were ever saved, so one that
    starts at frame 0 is taken as complete; an export still never writes a frame it does not cover."""
    m = dict(m)
    if isinstance(m.get("analysis"), dict):
        m["analysis"] = {**m["analysis"], "complete": m["analysis"].get("start") == 0}
    m["schema"] = 3
    return m


def _from_3(m):
    """Schema 3 (1.3.0): no settings that change over time (video choices "keys", engine/render.py settings_at).
    Nothing to change: such a project redacts exactly as before. Schema 4 exists so an older RedactStudio refuses a
    project whose blur changes over time instead of exporting it with one blur."""
    m = dict(m)
    m["schema"] = 4
    return m


def _from_4(m):
    """Schema 4 (1.3.x): no Sticker style. Nothing to change: such a project redacts exactly as before. Schema 5 exists
    so an older RedactStudio refuses a project with stickers instead of exporting it with another style."""
    m = dict(m)
    m["schema"] = 5
    return m


def _from_5(m):
    """Schema 5: a transcript's word times were counted from the sound's first sample. Since schema 6 they are counted
    from the first frame (sound that starts later has silence in front, engine/common.py SOUND_ON_PICTURE_CLOCK), so
    the mutes land on the words. The transcript is marked; on opening, the studio moves it by the gap
    (engine/speech.py sound_start), which needs the video. Unmarked, the mutes would come early by that gap."""
    m = dict(m)
    edit = m.get("edit")
    if isinstance(edit, dict) and isinstance(edit.get("cap"), dict):
        m["edit"] = {**edit, "cap": {**edit["cap"], "sound_clock": True}}
    m["schema"] = 6
    return m


MIGRATIONS = {
    0: _from_0,
    1: _from_1,
    2: _from_2,
    3: _from_3,
    4: _from_4,
    5: _from_5,
}  # schema n -> a function that makes it schema n + 1


def migrate(model: dict) -> dict:
    """Bring a model of any older schema up to SCHEMA, one step at a time. A newer one raises ProjectError("newer")."""
    if not isinstance(model, dict) or not isinstance(model.get("schema"), int):
        raise ProjectError("damaged")
    version = model["schema"]
    if version > SCHEMA:
        raise ProjectError(NEWER)
    while version < SCHEMA:
        step = MIGRATIONS.get(version)
        if step is None:
            raise ProjectError("damaged")
        model = step(model)
        version = model["schema"]
    for key in ("source", "edit"):
        if not isinstance(model.get(key), dict):
            raise ProjectError("damaged")
    return model
