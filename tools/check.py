"""Every check, in one command: format, lint, types, all test suites, the zero-network test and the UI layout audit
(fast: nothing cut off or misshapen; tools/ui_audit.py). Run it before every
release (build/release.py runs it first and stops if anything fails).

Run:  .venv\\Scripts\\python tools\\check.py            (--quick: format, lint and types only)

Types: tools/pyright_gate.py (pyright, pyrightconfig.json): no file may get more errors than its baseline. Skipped
with a message when pyright is not installed (it is not one of the project's pinned tools).
"""

import importlib.util
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable
SCRIPTS = Path(PY).parent
TESTS = [
    "tests/test_core.py",
    "tests/test_engine.py",
    "tests/test_files.py",
    "tests/test_studio.py",
    "tests/test_captions.py",
    "tests/test_analyze.py",
    "tests/test_areas.py",
    "tests/test_people.py",
    "tests/test_project.py",
    "tests/test_render.py",
    "tests/test_layout.py",
    "tests/test_navigation.py",
    "tests/test_playback.py",
    "tests/test_engine_threads.py",
    "tests/test_studio_threads.py",
    "tests/test_proxy.py",
    "tests/test_hdr.py",
    "tests/test_heic.py",
    "tests/test_trim.py",
    "tests/test_crop.py",
    "tests/test_reframe.py",
    "tests/test_timeline_media.py",
    "tests/test_platform.py",
    "tests/test_no_network.py",
]
# pytest-style files (test_* functions; tests/conftest.py runs the scripts above for pytest): run with pytest,
# all of them, the slow sample-media checks too
PYTEST_FILES = [
    "tests/test_metadata.py",
    "tests/test_export_safety.py",
    "tests/test_queue_thumb.py",
    "tests/test_export_queue.py",
    "tests/test_keys.py",
    "tests/test_speech_check.py",
    "tests/test_samples.py",
    "tests/test_pyright_gate.py",
    "tests/test_build_preflight.py",
    "tests/test_no_pyav.py",
    "tests/test_qml_errors.py",
    "tests/test_sbom.py",
]


def tool(name):
    for folder in (SCRIPTS, None):
        found = shutil.which(name, path=str(folder)) if folder else shutil.which(name)
        if found:
            return found
    return None


def run(label, cmd):
    start = time.time()
    print(f"\n== {label}", flush=True)
    code = subprocess.run([str(c) for c in cmd], cwd=ROOT).returncode
    print(f"   {'ok' if code == 0 else 'FAILED'} ({time.time() - start:.0f} s)", flush=True)
    return code == 0


# Videos played by the tests make no sound (studio/playback.py: a silent device keeps the samples)
os.environ.setdefault("REDACTSTUDIO_SOUND", "null")


def main():
    quick = "--quick" in sys.argv
    results = []
    ruff = tool("ruff")
    if ruff is None:
        print("ruff is missing: .venv\\Scripts\\python -m pip install -r requirements-dev.txt")
        return 1
    results.append(("format", run("Format (ruff format --check)", [ruff, "format", "--check", "."])))
    results.append(("lint", run("Lint (ruff check)", [ruff, "check", "."])))
    results.append(("design", run("Design system (tools/design_audit.py)", [PY, "tools/design_audit.py"])))
    results.append(
        ("guide", run("Guide in Simplified Technical English (tools/ste_check.py)", [PY, "tools/ste_check.py"]))
    )
    # No file may get MORE pyright errors than tools/pyright_baseline.json (tools/pyright_gate.py)
    if importlib.util.find_spec("pyright") is not None or tool("pyright"):
        results.append(("types", run("Types (pyright, no new errors)", [PY, "tools/pyright_gate.py"])))
    else:
        print("\n== Types: SKIPPED (pyright is not installed here)", flush=True)
    if not quick:
        for test in TESTS:
            results.append((test, run(f"Test: {test}", [PY, "-u", test])))
        cmd = [PY, "-m", "pytest", "-q", "-p", "no:cacheprovider", *PYTEST_FILES]
        results.append(("pytest files", run("Tests (pytest): " + ", ".join(PYTEST_FILES), cmd)))
        # Nothing cut off or misshapen at the minimum size, 1366x768 and 1920x1080 at 100% and 150% (the whole
        # matrix: tools/ui_audit.py --full)
        results.append(("ui audit", run("UI layout audit, fast (tools/ui_audit.py)", [PY, "-u", "tools/ui_audit.py"])))
    print("\n" + "\n".join(f"  {'PASS' if ok else 'FAIL'}  {name}" for name, ok in results))
    failed = [name for name, ok in results if not ok]
    print(f"\n{'ALL CHECKS PASSED' if not failed else 'FAILED: ' + ', '.join(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
