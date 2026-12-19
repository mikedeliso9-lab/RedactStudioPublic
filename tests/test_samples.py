"""Real sample media: the detected face counts must match tests/samples/manifest.json.

Each entry in the manifest is one test. A file that is not in tests/samples/ yet is skipped (the maintainer adds the
media later). The manifest itself is always checked, and a synthetic photo (drawn faces, made by
tools/make_test_media.py) runs through the same counting code so the harness is tested without real media.

Photos: count = faces the app would blur in the photo (core.faces_to_blur with default settings).
Videos: count = the most faces in one frame among the faces the app would redact (the followed tracks).

Run:  .venv\\Scripts\\python -m pytest tests/test_samples.py -q -rs
"""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "tests" / "samples"
MANIFEST = SAMPLES / "manifest.json"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import make_test_media  # noqa: E402

import core  # noqa: E402
from engine.common import imwrite  # noqa: E402


def load_manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def manifest_samples() -> list[dict]:
    """The manifest entries (keys starting with "_" are comments and are not entries)."""
    return list(load_manifest()["samples"])


def default_tolerance() -> int:
    return int(load_manifest().get("default_tolerance", 0))


def count_photo_faces(path: Path, settings=None) -> tuple[int, list[tuple[float, int, int]]]:
    """How many faces the app would blur in this photo. Returns (count, [(score, w, h), ...]) for messages."""
    img, note = core.load_photo(path)
    if img is None:
        raise AssertionError(f"could not load photo {path.name}: {note}")
    s = settings or core.Settings()
    det = core.make_detector(s)
    cands = core.detect_faces(img, det, s)
    faces = core.faces_to_blur(cands, s)
    found = [(float(c[4]), int(c[2]), int(c[3])) for c in cands]
    return len(faces), found


def count_video_faces(path: Path, settings=None) -> int:
    """The most faces in one frame among the faces the app would redact in this video."""
    s = settings or core.Settings()
    analysis = core.analyze_video(path, s, lambda f: None, threading.Event())
    if analysis is None:
        raise AssertionError(f"could not analyze video {path.name} (cannot open it)")
    redacted = set(analysis.listed(s.follow_score))
    best = 0
    for boxes in analysis.frames.values():
        best = max(best, sum(1 for p in boxes if p.id in redacted))
    return best


@pytest.fixture(scope="module")
def settings():
    return core.Settings()


# ---------- the manifest (always runs) ----------


def test_manifest_is_valid():
    assert MANIFEST.exists(), f"missing {MANIFEST}"
    data = load_manifest()  # raises if not valid JSON
    assert isinstance(data, dict)
    tol = data.get("default_tolerance", 0)
    assert isinstance(tol, int) and not isinstance(tol, bool) and tol >= 0, f"default_tolerance: {tol!r}"
    samples = data.get("samples")
    assert isinstance(samples, list), "samples must be a list"
    seen = set()
    for entry in samples:
        assert isinstance(entry, dict), f"entry is not an object: {entry!r}"
        for key in ("file", "type", "faces"):
            assert key in entry, f"entry {entry!r} has no {key!r}"
        name = entry["file"]
        assert isinstance(name, str) and name, f"bad file name: {name!r}"
        assert entry["type"] in ("photo", "video"), f"{name}: type must be photo or video, got {entry['type']!r}"
        faces = entry["faces"]
        assert isinstance(faces, int) and not isinstance(faces, bool) and faces >= 0, f"{name}: faces {faces!r}"
        if "tolerance" in entry:
            tol = entry["tolerance"]
            assert isinstance(tol, int) and not isinstance(tol, bool) and tol >= 0, f"{name}: tolerance {tol!r}"
        for flag in ("baseline", "slow"):
            if flag in entry:
                assert isinstance(entry[flag], bool), f"{name}: {flag} must be true or false, got {entry[flag]!r}"
        assert name not in seen, f"duplicate file in manifest: {name}"
        seen.add(name)


# ---------- one test per sample (skipped until the file is added) ----------


def _sample_params() -> list:
    """One test per entry; entries with "slow": true carry the slow mark (pytest -m slow)."""
    params = []
    for entry in manifest_samples():
        marks = [pytest.mark.slow] if entry.get("slow") else []
        params.append(pytest.param(entry, id=entry["file"], marks=marks))
    return params


@pytest.mark.parametrize("entry", _sample_params())
def test_sample_face_count(entry, settings):
    name = entry["file"]
    path = SAMPLES / name
    if not path.exists():
        pytest.skip(f"sample not added yet: {name}")
    expected = int(entry["faces"])
    tolerance = int(entry.get("tolerance", default_tolerance()))
    if entry["type"] == "photo":
        got, found = count_photo_faces(path, settings)
        detail = ", ".join(f"score {score:.2f} size {w}x{h}" for score, w, h in found) or "none"
    else:
        got = count_video_faces(path, settings)
        detail = "max faces in one frame"
    assert abs(got - expected) <= tolerance, (
        f"{name}: expected {expected}, got {got}, tolerance {tolerance}. Found: {detail}"
    )


# ---------- harness self-check on synthetic media (always runs) ----------


def test_harness_counts_drawn_faces(tmp_path):
    """make_test_media.photo() draws 3 faces. The counting helper must find them."""
    path = tmp_path / "drawn_faces.png"
    assert imwrite(path, make_test_media.photo()), "could not save the synthetic photo"
    got, found = count_photo_faces(path)
    # The detector's answer on the drawn faces is what the harness is checked against (3 expected).
    assert got == 3, f"expected 3 drawn faces, got {got}; detections (score, w, h): {found}"
