"""Run every test suite of tools/check.py the way a clean CI machine would see them: NO FFmpeg and NO captions model.

What is simulated (nothing is moved, renamed or deleted):
- FFmpeg: engine.common.find_ffmpeg returns None (the bundled ffmpeg.exe next to the app and the one on the PATH are
  both ignored), and every PATH entry that holds ffmpeg is taken out of the PATH the tests run with.
- The captions model: the default model folder (engine.transcribe.MODEL_DIR) points at an empty temporary folder.
- CUDA: nothing to simulate; the tests look for NVIDIA libraries and skip when they are missing.

How: a sitecustomize.py under a temporary folder is put first on PYTHONPATH, with CI_SIM=1. Python runs it at start-up
in EVERY process, so the test scripts and the subprocesses that pytest starts for them are patched the same way.
The patch is checked in a probe process before the suites run.

Run:  .venv\\Scripts\\python tools\\ci_sim.py            (no FFmpeg, no model; exit 1 on any failure)
      .venv\\Scripts\\python tools\\ci_sim.py --normal   (the same counting with FFmpeg and the model as they are)
      .venv\\Scripts\\python tools\\ci_sim.py tests/test_hdr.py   (only the named suites)

For every suite it prints PASS / SKIP / FAIL and the counts of tests that passed, were skipped and failed. A runner
test is skipped when it prints "SKIP" (before its PASS line, as the existing tests do); a pytest test is skipped when
pytest reports it skipped.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
PY = sys.executable
SUITE_TIMEOUT_S = 1800

sys.path.insert(0, str(TOOLS))
import check  # noqa: E402  (the suite lists: TESTS and PYTEST_FILES)

SITECUSTOMIZE = '''\
"""Written by tools/ci_sim.py: runs in every Python process of a simulated run (CI_SIM=1)."""
import os
import sys
from pathlib import Path

if os.environ.get("CI_SIM") == "1":
    try:
        sys.path.insert(0, os.environ["CI_SIM_ROOT"])
        import engine.common as common

        common.find_ffmpeg = lambda: None  # no FFmpeg, bundled or on the PATH
        import engine.transcribe as transcribe

        empty = os.environ["CI_SIM_EMPTY"]  # an empty folder: no captions model
        original = transcribe.MODEL_DIR
        transcribe.MODEL_DIR = Path(empty)
        for value in list(vars(transcribe).values()):  # default arguments bound at definition time
            defaults = getattr(value, "__defaults__", None)
            if callable(value) and defaults:
                value.__defaults__ = tuple(Path(empty) if d is original else d for d in defaults)
    except Exception as err:  # a broken patch must be seen, not hidden
        sys.stderr.write(f"CI_SIM: could not patch the run: {err!r}\\n")
        raise
'''

PROBE = """
import sys
from engine import common, transcribe
assert common.find_ffmpeg() is None, 'find_ffmpeg still finds FFmpeg'
assert not transcribe.available(), 'the captions model is still found'
print('CI_SIM probe ok: no FFmpeg, no captions model')
"""


def simulated_env(tmp: Path) -> dict[str, str]:
    """The environment of a simulated run: the patch on PYTHONPATH and no ffmpeg folder on the PATH."""
    env = dict(os.environ)
    empty = tmp / "no-model"
    empty.mkdir(exist_ok=True)
    (tmp / "sitecustomize.py").write_text(SITECUSTOMIZE, encoding="utf-8")
    kept = []
    for entry in env.get("PATH", "").split(os.pathsep):
        folder = Path(entry) if entry else None
        if folder and any((folder / name).is_file() for name in ("ffmpeg.exe", "ffmpeg")):
            continue  # the PATH without FFmpeg
        kept.append(entry)
    env["PATH"] = os.pathsep.join(kept)
    env["PYTHONPATH"] = os.pathsep.join(p for p in (str(tmp), env.get("PYTHONPATH", "")) if p)
    env["CI_SIM"] = "1"
    env["CI_SIM_ROOT"] = str(ROOT)
    env["CI_SIM_EMPTY"] = str(empty)
    env.setdefault("REDACTSTUDIO_SOUND", "null")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


def normal_env() -> dict[str, str]:
    env = dict(os.environ)
    env.setdefault("REDACTSTUDIO_SOUND", "null")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


def probe(env: dict[str, str]) -> bool:
    proc = subprocess.run([PY, "-c", PROBE], cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    print(proc.stdout.strip() or proc.stderr.strip())
    return proc.returncode == 0


def count_runner(output: str) -> tuple[int, int, int, bool]:
    """(passed, skipped, failed, any_test_line) for a runner-style script: 'PASS name' / 'FAIL name' lines; a test
    that printed SKIP since the previous result line is counted as skipped."""
    passed = skipped = failed = 0
    seen = False
    block_skip = False
    for line in output.splitlines():
        if "SKIP" in line:
            block_skip = True
        if line.startswith("PASS "):
            seen = True
            if block_skip:
                skipped += 1
            else:
                passed += 1
            block_skip = False
        elif line.startswith("FAIL "):
            seen = True
            failed += 1
            block_skip = False
    return passed, skipped, failed, seen


def run_runner(path: str, env: dict[str, str]) -> tuple[str, int, int, int, int]:
    """Run one runner-style script: (status, passed, skipped, failed, exit code)."""
    proc = subprocess.run(
        [PY, "-u", path], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=SUITE_TIMEOUT_S
    )
    output = proc.stdout.decode("utf-8", errors="replace")
    passed, skipped, failed, seen = count_runner(output)
    if proc.returncode != 0 or failed:
        lines = [line for line in output.splitlines() if not line.startswith("[ WARN")]
        names = [line[5:] for line in lines if line.startswith("FAIL ")]
        print("failed tests: " + ", ".join(names) if names else "no test name printed for the failure")
        print("\n".join(lines[-40:]))  # the end of the output: the failing test and its error
        status = "FAIL"
    elif not seen and "SKIP" in output:
        status = "SKIP"  # the whole script is skipped: it printed SKIP and exited 0
    elif seen and passed == 0 and skipped:
        status = "SKIP"
    else:
        status = "PASS"
    return status, passed, skipped, failed, proc.returncode


def run_pytest(paths: list[str], env: dict[str, str], tmp: Path) -> list[tuple[str, int, int, int, int]]:
    """Run pytest-style files. Returns one result per file (from the JUnit report)."""
    report = tmp / "junit.xml"
    cmd = [PY, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={report}", *paths]
    proc = subprocess.run(
        cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=SUITE_TIMEOUT_S
    )
    output = proc.stdout.decode("utf-8", errors="replace")
    per_file: dict[str, list[int]] = {p: [0, 0, 0] for p in paths}
    if report.exists():
        for case in ET.parse(report).getroot().iter("testcase"):
            file_name = case.get("file") or case.get("classname", "").replace(".", "/") + ".py"
            key = next((p for p in paths if file_name.endswith(Path(p).as_posix())), None)
            if key is None:
                continue
            if case.find("failure") is not None or case.find("error") is not None:
                per_file[key][2] += 1
                print(f"failed: {key} :: {case.get('name')}")
            elif case.find("skipped") is not None:
                per_file[key][1] += 1
            else:
                per_file[key][0] += 1
    if proc.returncode not in (0, 5) or not report.exists():
        print("\n".join(output.splitlines()[-60:]))
    results = []
    for p in paths:
        passed, skipped, failed = per_file[p]
        if failed or (proc.returncode not in (0, 5) and not report.exists()):
            status = "FAIL"
        elif passed == 0 and skipped:
            status = "SKIP"
        else:
            status = "PASS"
        results.append((status, passed, skipped, failed, proc.returncode))
    return results


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    normal = "--normal" in sys.argv
    suites = [("runner", t) for t in check.TESTS] + [("pytest", t) for t in check.PYTEST_FILES]
    if args:
        suites = [s for s in suites if any(s[1].endswith(a) or a in s[1] for a in args)]
    tmp = Path(tempfile.mkdtemp(prefix="rs_ci_sim_"))
    try:
        env = normal_env() if normal else simulated_env(tmp)
        mode = (
            "normal (FFmpeg and the captions model as they are)"
            if normal
            else "SIMULATED (no FFmpeg, no captions model)"
        )
        print(f"CI simulation: {mode}")
        if not normal and not probe(env):
            print("FAILED: the simulation did not take effect")
            return 1
        rows: list[tuple[str, str, int, int, int, int]] = []
        totals = [0, 0, 0]
        for kind, path in suites:
            start = time.time()
            if kind == "runner":
                status, passed, skipped, failed, code = run_runner(path, env)
                rows.append((path, status, passed, skipped, failed, code))
            else:
                # pytest files are run together below
                continue
            totals[0] += passed
            totals[1] += skipped
            totals[2] += failed
            print(
                f"{status:4}  {path:38} passed={passed:<4} skipped={skipped:<3} failed={failed:<3} ({time.time() - start:.0f} s)",
                flush=True,
            )
        pyt = [p for k, p in suites if k == "pytest"]
        if pyt:
            start = time.time()
            for path, (status, passed, skipped, failed, code) in zip(pyt, run_pytest(pyt, env, tmp)):
                rows.append((path, status, passed, skipped, failed, code))
                totals[0] += passed
                totals[1] += skipped
                totals[2] += failed
                print(
                    f"{status:4}  {path:38} passed={passed:<4} skipped={skipped:<3} failed={failed:<3} (pytest)",
                    flush=True,
                )
            print(f"      pytest run: {time.time() - start:.0f} s")
        failed_rows = [r[0] for r in rows if r[1] == "FAIL"]
        skipped_rows = [r[0] for r in rows if r[1] == "SKIP"]
        print()
        print(
            f"Suites: {len(rows)}  PASS {len(rows) - len(failed_rows) - len(skipped_rows)}  "
            f"SKIP {len(skipped_rows)}  FAIL {len(failed_rows)}"
        )
        print(f"Tests: passed {totals[0]}  skipped {totals[1]}  failed {totals[2]}")
        if failed_rows:
            print("FAILED: " + ", ".join(failed_rows))
            return 1
        print("CI SIMULATION PASSED" if not normal else "NORMAL RUN PASSED")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
