"""Checks for tools/build_preflight.py: stray files in the folders the builds copy whole."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build_preflight  # noqa: E402


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, stdin=subprocess.DEVNULL)


def _make_repo(root: Path) -> None:
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "test@example.invalid")
    _git(root, "config", "user.name", "Test")
    for folder, name in (("assets", "logo.txt"), ("fonts", "font.txt"), ("studio/qml", "Main.qml")):
        (root / folder).mkdir(parents=True, exist_ok=True)
        (root / folder / name).write_text("x", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")


def test_clean_tree_has_no_unexpected_files(tmp_path: Path) -> None:
    _make_repo(tmp_path)
    assert build_preflight.unexpected_files(tmp_path) == []
    assert build_preflight.tracked_files(tmp_path) == {"assets/logo.txt", "fonts/font.txt", "studio/qml/Main.qml"}


def test_stray_files_are_reported_and_caches_are_not(tmp_path: Path) -> None:
    _make_repo(tmp_path)
    (tmp_path / "assets" / "notes.pdf").write_text("x", encoding="utf-8")
    (tmp_path / "fonts" / "old.ttf").write_text("x", encoding="utf-8")
    cache = tmp_path / "studio" / "qml" / "__pycache__"
    cache.mkdir()
    (cache / "x.pyc").write_text("x", encoding="utf-8")
    (tmp_path / "studio" / "qml" / "a.pyc").write_text("x", encoding="utf-8")

    assert build_preflight.unexpected_files(tmp_path) == ["assets/notes.pdf", "fonts/old.ttf"]


def test_sample_files_are_allowed_and_missing_ones_listed(tmp_path: Path) -> None:
    _make_repo(tmp_path)
    samples = tmp_path / "assets" / "samples"
    samples.mkdir()
    (samples / "sample_photo.jpg").write_bytes(b"x")
    (samples / "SOURCES.txt").write_text("x", encoding="utf-8")

    assert build_preflight.unexpected_files(tmp_path) == []
    missing = build_preflight.missing_samples(tmp_path)
    assert "assets/samples/sample_photo.jpg" not in missing
    assert "assets/samples/SOURCES.txt" not in missing
    assert "assets/samples/sample_video.mp4" in missing
    assert "assets/samples/sample_photo.json" in missing
    assert missing == sorted(missing)


def test_tracked_files_raises_outside_a_git_repo(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError):
        build_preflight.tracked_files(tmp_path)
