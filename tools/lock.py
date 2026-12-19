"""Lock the exact package versions of the tested build, and check that the installed packages still match.

Run:  .venv\\Scripts\\python tools\\lock.py write   (after testing, and after any package change)
      .venv\\Scripts\\python tools\\lock.py check   (exits 1 if the installed packages differ from the lock)

build/release.py calls check() and stops the release if anything differs. The lock holds every package the
interpreter can see (name==version, sorted), so it must be written from the tested Windows .venv.
"""

import re
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK = ROOT / "requirements-lock.txt"
IGNORED = {"pip", "setuptools", "wheel"}
HEADER = (
    "# Exact package versions of the tested Windows build (made from the tested .venv).\n"
    f"# Python {sys.version_info.major}.{sys.version_info.minor}.\n"
    "# Install exactly these versions, or regenerate this file after testing:\n"
    "#   .venv\\Scripts\\python tools\\lock.py write\n"
)


def normalise(name: str) -> str:
    """PEP 503 name: lowercase, runs of - _ . become a single -."""
    return re.sub(r"[-_.]+", "-", name).lower()


def installed() -> dict[str, str]:
    """Every installed distribution of this interpreter: normalised name -> version."""
    found: dict[str, str] = {}
    for dist in metadata.distributions():
        name = dist.metadata["Name"] if dist.metadata else None
        if not name or not dist.version:
            continue
        key = normalise(name)
        if key in IGNORED or key in found:
            continue
        found[key] = dist.version
    return found


def read_lock(path: str | Path) -> dict[str, str]:
    """The lock file: normalised name -> version. Comments and blank lines are skipped."""
    locked: dict[str, str] = {}
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, version = line.partition("==")
        if not sep:
            continue
        key = normalise(name)
        if key in IGNORED or key in locked:
            continue
        locked[key] = version.strip()
    return locked


def write(path: str | Path = LOCK) -> None:
    """Write name==version for every installed package, sorted case-insensitively."""
    packages = installed()
    lines = [f"{name}=={packages[name]}" for name in sorted(packages, key=str.lower)]
    Path(path).write_text(HEADER + "\n".join(lines) + "\n", encoding="utf-8")


def check(path: str | Path = LOCK) -> list[str]:
    """Plain sentences for every difference between the lock and the installed packages. [] = they match."""
    locked = read_lock(path)
    now = installed()
    problems: list[str] = []
    for name in sorted(set(locked) | set(now)):
        if name in IGNORED:
            continue
        if name not in now:
            problems.append(f"{name}: locked but not installed")
        elif name not in locked:
            problems.append(f"{name}: installed but not in the lock")
        elif locked[name] != now[name]:
            problems.append(f"{name}: locked {locked[name]}, installed {now[name]}")
    return problems


def main(argv: list[str]) -> int:
    command = argv[1] if len(argv) > 1 else ""
    lock_path = str(LOCK)
    if command == "write":
        write(lock_path)
        print(f"Wrote {len(installed())} packages to requirements-lock.txt.")
        return 0
    if command == "check":
        problems = check(lock_path)
        if problems:
            for problem in problems:
                print(problem)
            return 1
        print("The installed packages match requirements-lock.txt.")
        return 0
    print("Usage: python tools/lock.py write | check")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
