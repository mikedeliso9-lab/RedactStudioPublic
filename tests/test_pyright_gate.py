"""Unit tests for tools/pyright_gate.py: the comparison with the baseline and the path normalising.

Pure functions only: pyright is not run here (tools/check.py runs the gate itself).
"""

from __future__ import annotations

import os
from pathlib import Path

from tools.pyright_gate import ROOT, compare, counts_of, normal_path, went_down


def test_compare_reports_a_file_that_went_up() -> None:
    assert compare({"engine/a.py": 5}, {"engine/a.py": 3}) == ["engine/a.py: 5 errors (baseline 3)"]


def test_compare_ignores_a_file_that_went_down() -> None:
    assert compare({"engine/a.py": 1}, {"engine/a.py": 3}) == []
    assert went_down({"engine/a.py": 1}, {"engine/a.py": 3}) == ["engine/a.py: 3 -> 1 errors"]


def test_compare_reports_a_new_file_with_errors() -> None:
    assert compare({"studio/new.py": 2}, {}) == ["studio/new.py: 2 errors (baseline 0)"]


def test_compare_is_quiet_when_the_counts_are_the_same() -> None:
    now = {"engine/a.py": 3, "studio/b.py": 1}
    assert compare(now, dict(now)) == []
    assert went_down(now, dict(now)) == []


def test_a_file_that_is_now_clean_counts_as_gone_down() -> None:
    assert compare({}, {"engine/a.py": 2}) == []
    assert went_down({}, {"engine/a.py": 2}) == ["engine/a.py: 2 -> 0 errors"]


def test_compare_lists_files_in_sorted_order() -> None:
    lines = compare({"tools/z.py": 1, "engine/a.py": 1}, {})
    assert lines == ["engine/a.py: 1 errors (baseline 0)", "tools/z.py: 1 errors (baseline 0)"]


def test_counts_of_counts_each_file() -> None:
    findings = [("engine/a.py", 1, "x"), ("engine/a.py", 9, "y"), ("tools/b.py", 2, "z")]
    assert counts_of(findings) == {"engine/a.py": 2, "tools/b.py": 1}


def test_normal_path_turns_backslashes_into_slashes() -> None:
    assert normal_path("engine\\areas.py") == "engine/areas.py"
    assert normal_path("engine/areas.py") == "engine/areas.py"


def test_normal_path_makes_an_absolute_repo_path_relative() -> None:
    absolute = str(ROOT / "studio" / "workspace.py")
    assert normal_path(absolute) == "studio/workspace.py"


def test_normal_path_ignores_the_case_of_the_drive_letter() -> None:
    absolute = str(ROOT / "engine" / "areas.py")
    if os.name == "nt":
        flipped = absolute[0].swapcase() + absolute[1:]
        assert normal_path(flipped) == "engine/areas.py"
        # pyright prints the drive in lower case and the folders as they are on disk
        assert normal_path(absolute[0].lower() + absolute[1:]) == "engine/areas.py"
    assert normal_path(absolute) == "engine/areas.py"


def test_normal_path_keeps_a_path_outside_the_repo_as_a_posix_path() -> None:
    outside = Path(ROOT).parent.parent / "elsewhere" / "x.py"
    assert "\\" not in normal_path(str(outside))
    assert normal_path(str(outside)).endswith("elsewhere/x.py")
