"""Before every build: the folders the builds copy WHOLE (assets/, fonts/, studio/qml/) may hold only the files git
tracks, plus the "Try a sample" media (git-ignored on purpose, shipped on purpose). Anything else on disk
(notes, leftovers, drafts, half-made files) would end up inside every installer, so the build stops instead.

Run:  .venv\\Scripts\\python tools\\build_preflight.py      (RedactStudio.spec, build/mac/RedactStudio-mac.spec,
      build/nuitka_build.py and build/release.py run it first)
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The folders the builds bundle whole (RedactStudio.spec datas, the mac spec, nuitka --include-data-dir)
FOLDERS: tuple[str, ...] = ("assets", "fonts", "studio/qml")

# Shipped although git ignores them (assets/samples is licensed media: assets/samples/SOURCES.txt)
EXTRA: frozenset[str] = frozenset(
    {
        "assets/samples/sample_photo.jpg",
        "assets/samples/sample_photo.json",
        "assets/samples/sample_video.mp4",
        "assets/samples/SOURCES.txt",
    }
)

# Never counted: Python's own caches
IGNORED_PARTS: frozenset[str] = frozenset({"__pycache__"})


def tracked_files(root: Path = ROOT) -> set[str]:
    """Every file git tracks under FOLDERS, as forward-slash paths relative to root.
    Raises RuntimeError if git is missing or root is not a git checkout (a build is always made from one)."""
    try:
        result = subprocess.run(
            ["git", "ls-files", "-z", "--", *FOLDERS],
            cwd=root,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError) as error:
        raise RuntimeError("git is needed to check the build's files") from error
    names = result.stdout.decode("utf-8", errors="replace").split("\0")
    return {name for name in names if name}


def files_on_disk(root: Path = ROOT) -> set[str]:
    """Every file under FOLDERS on disk (forward-slash, relative to root), leaving out IGNORED_PARTS and *.pyc."""
    found: set[str] = set()
    for folder in FOLDERS:
        base = root / folder
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if not path.is_file():
                continue
            relative = path.relative_to(root)
            if IGNORED_PARTS.intersection(relative.parts) or path.suffix == ".pyc":
                continue
            found.add(relative.as_posix())
    return found


def unexpected_files(root: Path = ROOT) -> list[str]:
    """Files on disk under FOLDERS that are neither tracked by git nor in EXTRA, sorted."""
    return sorted(files_on_disk(root) - tracked_files(root) - EXTRA)


def missing_samples(root: Path = ROOT) -> list[str]:
    """EXTRA files that are not on disk (the build still works, but "Try a sample" would not), sorted."""
    return sorted(p for p in EXTRA if not (root / p).is_file())


def main() -> int:
    """Print what was found in plain words. Returns 1 (stop the build) if there are unexpected files or git is
    unavailable, else 0. Missing samples are only a warning."""
    try:
        extra_files = unexpected_files(ROOT)
    except RuntimeError as error:
        print(str(error))
        return 1
    if extra_files:
        print(
            "These files are in a folder the build copies whole, but are not part of the app. "
            "Move them out of the folder (or add them to git), then build again:"
        )
        for path in extra_files:
            print(f"  not part of the app: {path}")
        return 1
    for path in missing_samples(ROOT):
        print(f'Warning: the "Try a sample" file is missing: {path}. The build works, but the sample will not.')
    print("Build files: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
