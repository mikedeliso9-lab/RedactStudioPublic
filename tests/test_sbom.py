"""Checks for tools/sbom.py: the Mac and Windows component lists. Offline and quick: nothing here runs cyclonedx-py
(which asks the package index for licences) or builds a file."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from packaging.markers import Marker

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import sbom  # noqa: E402

import version  # noqa: E402

FFMPEG_LINE = "ffmpeg version n9.0.2 Copyright (c) 2000-2026 the FFmpeg developers"


def _names(components: list[dict[str, object]]) -> list[str]:
    return [str(c["name"]) for c in components]


def _package_lines(text: str) -> list[tuple[str, str]]:
    """(requirement, marker) for every package line of a requirements text; marker is "" when there is none."""
    out: list[tuple[str, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        body, _, marker = line.partition(";")
        out.append((body.strip(), marker.strip()))
    return out


def test_mac_has_no_visual_cpp_runtime() -> None:
    assert "Microsoft Visual C++ runtime" not in _names(sbom.extra_components("mac"))


def test_windows_still_has_visual_cpp_runtime() -> None:
    assert "Microsoft Visual C++ runtime" in _names(sbom.extra_components("windows"))


def test_default_target_is_this_system() -> None:
    assert sbom.default_target() == ("mac" if sys.platform == "darwin" else "windows")


def test_mac_has_ffmpeg_component_named_from_build_line(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDACTSTUDIO_FFMPEG_BUILD", FFMPEG_LINE)
    ffmpeg = next(c for c in sbom.extra_components("mac") if c["name"] == "FFmpeg")
    assert ffmpeg["version"] == "9.0.2"
    assert ffmpeg["purl"] == "pkg:generic/ffmpeg@9.0.2"
    assert "Apple silicon" in str(ffmpeg["description"])
    assert FFMPEG_LINE in str(ffmpeg["description"])


def test_mac_ffmpeg_falls_back_to_the_pinned_version(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REDACTSTUDIO_FFMPEG_BUILD", raising=False)
    ffmpeg = next(c for c in sbom.extra_components("mac") if c["name"] == "FFmpeg")
    assert ffmpeg["version"] == version.FFMPEG_VERSION


def test_windows_ffmpeg_is_the_gyan_build() -> None:
    ffmpeg = next(c for c in sbom.extra_components("windows") if c["name"] == "FFmpeg")
    assert ffmpeg["version"] == version.FFMPEG_VERSION
    assert "gyan.dev" in str(ffmpeg["description"])


def test_mac_has_no_windows_only_packages() -> None:
    names = {body.split("==")[0].lower() for body, _ in _package_lines(sbom.requirements_text_for("mac"))}
    assert not {n for n in names if n.startswith("nvidia")}
    assert not {"nuitka", "ordered-set", "zstandard"} & names
    assert {"pyside6-essentials", "opencv-python", "onnxruntime", "pyinstaller"} <= names


def test_mac_packages_are_only_those_whose_markers_allow_darwin() -> None:
    env = sbom.mac_environment()
    expected = []
    for body, marker in _package_lines(sbom.requirements_text()):
        if marker and not Marker(marker).evaluate(env):
            continue
        expected.append(body)
    assert [body for body, _ in _package_lines(sbom.requirements_text_for("mac"))] == expected


def test_mac_text_has_no_markers_left() -> None:
    assert all(not marker for _, marker in _package_lines(sbom.requirements_text_for("mac")))


def test_marker_environment_is_mac_arm64() -> None:
    env = sbom.mac_environment()
    assert Marker('sys_platform == "darwin"').evaluate(env)
    assert Marker('platform_machine == "arm64"').evaluate(env)
    assert not Marker('sys_platform == "win32"').evaluate(env)


def test_windows_requirements_text_is_unchanged() -> None:
    assert sbom.requirements_text_for("windows") == sbom.requirements_text()
    assert any(body.startswith("nvidia-cudnn") for body, _ in _package_lines(sbom.requirements_text_for("windows")))


def test_mac_lists_the_spacy_model_once() -> None:
    names = _names(sbom.extra_components("mac"))
    assert names.count("en_core_web_sm") == 1
