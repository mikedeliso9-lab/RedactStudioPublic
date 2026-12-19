"""Check that every pinned package has a ready-made wheel for a Mac with Apple silicon (arm64), without a Mac and
without installing anything: pip resolves each requirements file for macOS arm64 and Python 3.12 (--dry-run,
--only-binary). The platform markers in our files are applied the way a Mac sees them (pip on Windows would apply
them for Windows). pip still reads the markers INSIDE packages for Windows, so the list shows pefile and
pywin32-ctypes (PyInstaller, Windows only) and would miss macholib (PyInstaller, macOS only): MAC_ONLY adds those
that a Mac needs. Developer tool: it asks PyPI (the network), like pip-audit. The app itself never does.

Run:  .venv\\Scripts\\python tools\\mac_wheels.py [--macos 14.0] [--report out.md]
Exit code 0 when every package resolves.
"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parent.parent
FILES = ["requirements.txt", "requirements-captions.txt", "requirements-dev.txt", "requirements-build.txt"]
MAC = {
    "sys_platform": "darwin",
    "platform_system": "Darwin",
    "os_name": "posix",
    "platform_machine": "arm64",
    "python_version": "3.12",
    "python_full_version": "3.12.10",
    "implementation_name": "cpython",
    "platform_python_implementation": "CPython",
}
# What packages need only on macOS (their own markers), which pip on Windows can't see: checked with the file
MAC_ONLY = {"requirements-build.txt": ["macholib>=1.8"]}  # PyInstaller: "macholib>=1.8; sys_platform == 'darwin'"
# A comment starts at a "#" at the start of a line or after a space; a "#" inside a web address (#sha256=...) is kept
COMMENT = re.compile(r"(?:^|\s)#.*$")


def for_the_mac(path):
    """The lines of a requirements file that a Mac installs (its markers say yes), and the ones it leaves out.
    A package given as a web address must carry its #sha256= (pip checks the download against it)."""
    keep, skipped = [], []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        text = COMMENT.sub("", line).strip()
        if not text:
            continue
        req = Requirement(text)
        if req.url is not None and "#sha256=" not in text:
            raise SystemExit(f"{Path(path).name}: {req.name} is a web address without its #sha256= (not checked)")
        if req.marker is None or req.marker.evaluate(MAC):
            keep.append(text)
        else:
            skipped.append(req.name)
    return keep, skipped


def resolve(lines, macos):
    """pip's answer for a Mac: [(name, version, wheel file)] or the error text."""
    with tempfile.TemporaryDirectory() as tmp:
        req = Path(tmp) / "req.txt"
        req.write_text("\n".join(lines) + "\n", encoding="utf-8")
        report = Path(tmp) / "report.json"
        cmd = [sys.executable, "-m", "pip", "install", "--dry-run", "--ignore-installed", "--quiet",
               "--disable-pip-version-check", "--report", str(report), "--target", str(Path(tmp) / "t"),
               "--platform", f"macosx_{macos.replace('.', '_')}_arm64", "--python-version", "3.12",
               "--implementation", "cp", "--abi", "cp312", "--only-binary=:all:", "-r", str(req)]  # fmt: skip
        run = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if run.returncode != 0:
            return None, (run.stderr or run.stdout).strip().splitlines()[-1]
        data = json.loads(report.read_text(encoding="utf-8"))
        return [
            (i["metadata"]["name"], i["metadata"]["version"], i["download_info"]["url"].rsplit("/", 1)[-1])
            for i in data["install"]
        ], ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--macos", default="14.0", help="the oldest macOS to support (default 14.0)")
    ap.add_argument("--report", help="also write the result as a Markdown table")
    args = ap.parse_args()
    ok = True
    rows = []
    for name in FILES:
        keep, skipped = for_the_mac(ROOT / name)
        found, error = resolve(keep + MAC_ONLY.get(name, []), args.macos)
        print(f"== {name}: " + ("ok" if found is not None else "FAILED: " + error))
        if skipped:
            print("   not on macOS (marker): " + ", ".join(skipped))
        if found is None:
            ok = False
            continue
        for pkg, ver, wheel in sorted(found, key=lambda r: r[0].lower()):
            kind = (
                "any"
                if wheel.endswith("-none-any.whl")
                else ("arm64" if "arm64" in wheel or "universal2" in wheel else "?")
            )
            if kind == "?":
                ok = False
            rows.append((name, pkg, ver, kind, wheel))
        print(f"   {len(found)} packages, every one a wheel for macOS {args.macos} arm64 or any system")
    if args.report:
        lines = ["| File | Package | Version | Wheel |", "|---|---|---|---|"]
        lines += [f"| {f} | {p} | {v} | {w} |" for f, p, v, _k, w in rows]
        Path(args.report).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n" + ("ALL PACKAGES HAVE macOS arm64 WHEELS" if ok else "SOME PACKAGES ARE MISSING"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
