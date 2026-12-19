"""pytest support for the test files that are plain scripts.

Most files in tests/ are scripts: they have a list ``tests = []``, a ``def test(fn)`` decorator and run from
``if __name__ == "__main__"`` (tools/check.py runs each one as ``python -u tests/test_x.py`` from the repo root).
pytest must not import those files (it would mis-collect the ``test`` helper), so each script becomes ONE pytest item
that runs the file in a subprocess exactly as tools/check.py does. The item passes when the script exits with 0.

Files that are pytest-style (test_* functions) are collected normally.

Marker: ``slow`` on the script items of tests/test_files.py and tests/test_studio.py. Run without them with
``python -m pytest -q -m "not slow"``.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from _pytest._code.code import TerminalRepr, TracebackStyle

ROOT = Path(__file__).resolve().parent.parent
TESTS_DIR = Path(__file__).resolve().parent
SCRIPT_TIMEOUT_S = 1800  # one script may take a few minutes (test_files.py); a hang fails after 30 minutes
SLOW_SCRIPTS = {"test_files.py", "test_studio.py"}
TAIL_LINES = 60

# A script that check.py runs but that is not written with the tests = [] helper (it has its own main()).
_MAIN_GUARD = re.compile(r'^if __name__ == "__main__":', re.MULTILINE)
_PYTEST_FUNCTION = re.compile(r"^def test_", re.MULTILINE)


def is_script(path: Path) -> bool:
    """True for a tests/test_*.py file that is run as a script (not collected by pytest as functions)."""
    if path.suffix != ".py" or not path.name.startswith("test_") or path.parent.resolve() != TESTS_DIR:
        return False
    source = path.read_text(encoding="utf-8", errors="replace")
    if "tests = []" in source and "def test(fn)" in source:
        return True
    return bool(_MAIN_GUARD.search(source)) and not _PYTEST_FUNCTION.search(source)


class ScriptFailed(Exception):
    """A script exited with a non-zero code. The message holds the last lines of its output."""


class ScriptFile(pytest.File):
    """One test script. It has exactly one item: running the script."""

    def collect(self) -> list[pytest.Item]:
        item = ScriptItem.from_parent(self, name="script")
        if self.path.name in SLOW_SCRIPTS:
            item.add_marker(pytest.mark.slow)
        return [item]


class ScriptItem(pytest.Item):
    """Runs the script in a subprocess, from the repo root, as tools/check.py does."""

    def runtest(self) -> None:
        env = dict(os.environ)
        # tools/check.py sets these for every script; keep the same settings here
        env.setdefault("REDACTSTUDIO_SOUND", "null")
        env.setdefault("PYTHONIOENCODING", "utf-8")
        try:
            proc = subprocess.run(
                [sys.executable, "-u", str(self.path)],
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=SCRIPT_TIMEOUT_S,
                check=False,
            )
        except subprocess.TimeoutExpired as err:
            output = (err.stdout or b"").decode("utf-8", errors="replace")
            tail = "\n".join(output.splitlines()[-TAIL_LINES:])
            raise ScriptFailed(f"{self.path.name} did not finish within {SCRIPT_TIMEOUT_S} s\n{tail}") from None
        if proc.returncode != 0:
            output = proc.stdout.decode("utf-8", errors="replace")
            tail = "\n".join(output.splitlines()[-TAIL_LINES:])
            raise ScriptFailed(f"{self.path.name} exited with code {proc.returncode}\n{tail}")

    def repr_failure(
        self,
        excinfo: pytest.ExceptionInfo[BaseException],
        style: TracebackStyle | None = None,
    ) -> str | TerminalRepr:
        if isinstance(excinfo.value, ScriptFailed):
            return str(excinfo.value)
        return super().repr_failure(excinfo, style)

    def reportinfo(self) -> tuple[Path, int | None, str]:
        return self.path, None, f"script {self.path.name}"


def pytest_pycollect_makemodule(module_path: Path, parent: pytest.Collector) -> pytest.Collector | None:
    """Replace the module collector for script files, so pytest never imports them."""
    if is_script(module_path):
        return ScriptFile.from_parent(parent, path=module_path)
    return None
