"""Type gate: pyright may not get MORE errors in any file than its baseline (tools/pyright_baseline.json).

The project has about a thousand old type errors. They are fixed over time; the gate only stops new ones. Each file
has a number of old errors in the baseline. A file that goes UP fails the check. A file that goes DOWN is reported
with a hint to lower the baseline (--update).

Run:
  .venv\\Scripts\\python tools\\pyright_gate.py             check (exit 1 when a file got worse)
  .venv\\Scripts\\python tools\\pyright_gate.py --update    write the baseline from the current counts
                                                         (refused when a file went up; --force overrides)

Only "error" severity counts. Settings come from pyrightconfig.json (basic mode). Takes about a minute and a half.
"""

from __future__ import annotations

import json
import os
import posixpath
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "tools" / "pyright_baseline.json"
TYPED = ["core.py", "version.py", "engine", "studio", "tools", "tests"]
MAX_LINES = 40
NOTE = (
    "Old pyright errors per file (basic mode). The gate fails only when a file gets MORE errors than listed here. "
    "Fix errors, then run tools\\pyright_gate.py --update to lower the numbers. Never raise a number "
    "without --force and a reason."
)

# One finding: (repo-relative posix path, 1-based line, message)
Finding = tuple[str, int, str]


def normal_path(file: str) -> str:
    """Repo-relative posix path ("engine/areas.py") for a path pyright prints (absolute, backslashes, any drive
    letter case). A path outside the repo is returned as a posix path, unchanged apart from the slashes."""
    text = file.replace("\\", "/")
    if os.path.isabs(file):
        try:
            rel = os.path.relpath(file, ROOT)  # Windows compares drive and folder names without case
        except ValueError:  # another drive
            return text
        if rel == ".." or rel.startswith(".." + os.sep):
            return text
        return posixpath.normpath(rel.replace("\\", "/"))
    return posixpath.normpath(text)


def counts_of(findings: list[Finding]) -> dict[str, int]:
    """Error count per file (files with no errors are left out)."""
    counts: dict[str, int] = {}
    for path, _line, _message in findings:
        counts[path] = counts.get(path, 0) + 1
    return counts


def pyright_program() -> list[str]:
    """The command that starts pyright: the one in .venv first, then a pyright on PATH (npm or another install),
    then the pyright Python package of this Python (python -m pyright)."""
    scripts = ROOT / ".venv" / ("Scripts" if os.name == "nt" else "bin")
    for name in ("pyright.exe", "pyright"):
        candidate = scripts / name
        if candidate.is_file():
            return [str(candidate)]
    found = shutil.which("pyright")
    if found:
        return [found]
    return [sys.executable, "-m", "pyright"]


def pyright_errors(paths: list[str]) -> list[Finding]:
    """Run pyright --outputjson on paths (repo root as cwd) and return the errors."""
    cmd = [*pyright_program(), "--outputjson", "--pythonpath", sys.executable, *paths]
    proc = subprocess.run(
        cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
    )
    try:
        data: dict[str, Any] = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"pyright gave no JSON (exit {proc.returncode}): {proc.stderr[-500:]}") from exc
    findings: list[Finding] = []
    for diag in data.get("generalDiagnostics", []):
        if diag.get("severity") != "error":
            continue
        line = int(diag.get("range", {}).get("start", {}).get("line", 0)) + 1
        findings.append((normal_path(str(diag["file"])), line, str(diag.get("message", "")).splitlines()[0]))
    return findings


def run_pyright(paths: list[str]) -> dict[str, int]:
    """Run pyright --outputjson on paths (repo root as cwd, .venv's pyright: `sys.executable -m pyright`); return
    {repo-relative posix path: number of errors} (severity "error" only; files with 0 errors left out)."""
    return counts_of(pyright_errors(paths))


def compare(now: dict[str, int], baseline: dict[str, int]) -> list[str]:
    """One line per file whose count went UP (or a new file with errors): 'path: 5 errors (baseline 3)'."""
    lines: list[str] = []
    for path in sorted(now):
        before = baseline.get(path, 0)
        if now[path] > before:
            lines.append(f"{path}: {now[path]} errors (baseline {before})")
    return lines


def went_down(now: dict[str, int], baseline: dict[str, int]) -> list[str]:
    """One line per baseline file whose count went DOWN (including to 0): 'path: 5 -> 3 errors'."""
    lines: list[str] = []
    for path in sorted(baseline):
        after = now.get(path, 0)
        if after < baseline[path]:
            lines.append(f"{path}: {baseline[path]} -> {after} errors")
    return lines


def load_baseline() -> dict[str, int]:
    """The per-file counts in tools/pyright_baseline.json (empty when the file does not exist yet)."""
    if not BASELINE.exists():
        return {}
    data: dict[str, Any] = json.loads(BASELINE.read_text(encoding="utf-8"))
    return {str(path): int(count) for path, count in data.get("files", {}).items()}


def write_baseline(now: dict[str, int]) -> None:
    """Write the baseline JSON (sorted keys, 2-space indent, trailing newline)."""
    data = {"_note": NOTE, "total": sum(now.values()), "files": dict(sorted(now.items()))}
    BASELINE.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    """Check (no arguments) or --update [--force]. Returns the exit code."""
    unknown = [arg for arg in argv if arg not in ("--update", "--force")]
    if unknown or ("--force" in argv and "--update" not in argv):
        print("usage: pyright_gate.py  |  pyright_gate.py --update [--force]")
        return 2
    update = "--update" in argv
    force = "--force" in argv
    findings = pyright_errors(TYPED)
    now = counts_of(findings)
    baseline = load_baseline()
    worse = compare(now, baseline)
    if update:
        # the first baseline (no file yet) is written as it is; afterwards a file may not go up
        if worse and not force and BASELINE.exists():
            print("pyright baseline NOT written: these files got MORE errors than the baseline:")
            print("\n".join(f"  {line}" for line in worse))
            print("Fix them, or run with --force and a reason.")
            return 1
        write_baseline(now)
        print(f"pyright baseline written: {sum(now.values())} errors in {len(now)} files")
        return 0
    if worse:
        worse_files = {path for path in now if now[path] > baseline.get(path, 0)}
        print(f"pyright: {len(worse_files)} file(s) got MORE errors than the baseline:")
        print("\n".join(f"  {line}" for line in worse))
        shown = 0
        for path, line_no, message in sorted(f for f in findings if f[0] in worse_files):
            if shown == MAX_LINES:
                print("  ...")
                break
            print(f"  {path}:{line_no}: {message}")
            shown += 1
        print("Fix the new errors. (Only when an error is really not a bug: a reason in the code and --force.)")
        return 1
    print(f"pyright: {sum(now.values())} errors, none new (baseline {sum(baseline.values())})")
    down = went_down(now, baseline)
    if down:
        print("Fewer errors than the baseline in these files (lower the numbers with --update):")
        print("\n".join(f"  {line}" for line in down))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
