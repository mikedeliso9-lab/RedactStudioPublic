"""Write tests/samples/manifest.json from the detector's own counts (a BASELINE: nobody has checked these by eye).

Every photo (.png .jpg .jpeg .heic .webp) and video (.mp4 .mov) in tests/samples/ gets one entry, sorted by name:
{file, type, faces, baseline: true, slow, notes}. A file over 10 MB is "slow" and only runs with `pytest -m slow`.
The counts come from tests/test_samples.py (count_photo_faces / count_video_faces), so they are what the app does.

Options:
  --only-fast     skip the slow files (their old entries, if any, are kept as they were)
  --keep-checked  entries with "baseline": false (counts checked by a person) keep their faces

Run:  .venv\\Scripts\\python tools\\sample_baseline.py [--only-fast] [--keep-checked]
Media and the manifest are git-ignored. Never view the media: this only reads it for the counts.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "tests" / "samples"
MANIFEST = SAMPLES / "manifest.json"
SLOW_BYTES = 10 * 1024 * 1024
PHOTO_EXT = {".png", ".jpg", ".jpeg", ".heic", ".webp"}
VIDEO_EXT = {".mp4", ".mov"}
DEFAULT_NOTE = (
    "One entry per sample file. faces = how many real faces are in it. For videos, faces = max faces visible in "
    "any single frame. tolerance = how many the detector may be off by."
)

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import test_samples as ts  # noqa: E402


def media_files() -> list[tuple[str, str, Path]]:
    """(file name, "photo" or "video", path) for every media file, sorted by name."""
    out = []
    for path in sorted(SAMPLES.iterdir(), key=lambda p: p.name):
        if not path.is_file():
            continue
        ext = path.suffix.lower()
        if ext in PHOTO_EXT:
            out.append((path.name, "photo", path))
        elif ext in VIDEO_EXT:
            out.append((path.name, "video", path))
    return out


def read_old() -> dict:
    if not MANIFEST.exists():
        return {}
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    assert __doc__ is not None
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only-fast", action="store_true", help="skip files over 10 MB")
    parser.add_argument("--keep-checked", action="store_true", help='keep entries with "baseline": false')
    args = parser.parse_args(argv)

    old = read_old()
    old_entries = {e["file"]: e for e in old.get("samples", []) if isinstance(e, dict) and "file" in e}
    today = date.today().isoformat()
    entries: list[dict] = []
    failed: list[str] = []
    started = time.perf_counter()

    for name, kind, path in media_files():
        slow = path.stat().st_size > SLOW_BYTES
        prev = old_entries.get(name)
        if args.only_fast and slow:
            print(f"{name:<28} {kind:<6} skipped (over 10 MB, --only-fast)")
            if prev is not None:
                entries.append(prev)
            continue
        if args.keep_checked and prev is not None and prev.get("baseline") is False:
            kept = dict(prev, slow=slow)
            entries.append(kept)
            print(f"{name:<28} {kind:<6} {kept['faces']:>3} kept (checked by a person)")
            continue
        began = time.perf_counter()
        try:
            if kind == "photo":
                faces = ts.count_photo_faces(path)[0]
            else:
                faces = ts.count_video_faces(path)
        except Exception as exc:  # one bad file must not stop the others
            failed.append(name)
            print(f"{name:<28} {kind:<6} FAILED: {exc}")
            if prev is not None:
                entries.append(prev)
            continue
        seconds = time.perf_counter() - began
        entries.append(
            {
                "file": name,
                "type": kind,
                "faces": int(faces),
                "baseline": True,
                "slow": slow,
                "notes": f"detector baseline {today}, not checked by a person",
            }
        )
        print(f"{name:<28} {kind:<6} {faces:>3} faces  {seconds:7.1f} s")

    manifest = {
        "_note": old.get("_note", DEFAULT_NOTE),
        "default_tolerance": old.get("default_tolerance", 0),
        "samples": entries,
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    total = time.perf_counter() - started
    print(f"{len(entries)} entries written to {MANIFEST} in {total:.0f} s")
    if failed:
        print(f"FAILED files (old entries kept): {', '.join(failed)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
