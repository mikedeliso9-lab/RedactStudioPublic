"""PyAV is left out of every build (its wheel carries a second FFmpeg with GPL encoders). faster-whisper must still
import and transcribe from samples without it: engine/transcribe.without_pyav stands in, and refuses any use.

Run:  .venv\\Scripts\\python -m pytest tests/test_no_pyav.py
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# A child process where `import av` fails, as in a build without PyAV
CHILD = textwrap.dedent(
    """
    import sys
    sys.path.insert(0, {root!r})

    class NoPyAV:
        def find_spec(self, name, path=None, target=None):
            if name == "av" or name.startswith("av."):
                raise ImportError("PyAV is not in this build")
            return None

    sys.meta_path.insert(0, NoPyAV())
    import importlib.util
    importlib.util.find_spec = (lambda real: lambda name, *a, **k: None if name == "av" else real(name, *a, **k))(
        importlib.util.find_spec)
    from engine import transcribe
    transcribe.without_pyav()
    import faster_whisper, faster_whisper.audio, faster_whisper.transcribe  # noqa: F401
    from faster_whisper import BatchedInferencePipeline, WhisperModel  # noqa: F401
    try:
        faster_whisper.audio.decode_audio("x.wav")
    except RuntimeError as e:
        assert "PyAV is not part of RedactStudio" in str(e), e
    else:
        raise AssertionError("the stand-in let a sound file be decoded")
    print("OK")
    """
)


def test_faster_whisper_imports_without_pyav_and_the_stand_in_refuses_any_use():
    if importlib.util.find_spec("faster_whisper") is None:
        pytest.skip("the captions pack is not installed")
    r = subprocess.run([sys.executable, "-c", CHILD.format(root=str(ROOT))], capture_output=True, text=True,
                       timeout=300)  # fmt: skip
    assert r.returncode == 0 and r.stdout.strip().endswith("OK"), r.stdout + r.stderr


def test_with_pyav_installed_nothing_is_replaced():
    from engine import transcribe

    before = sys.modules.get("av")
    transcribe.without_pyav()
    if importlib.util.find_spec("av") is not None:
        assert sys.modules.get("av") is before  # (the real one is never replaced by the stand-in)


def test_the_builds_leave_pyav_out():
    spec = (ROOT / "RedactStudio.spec").read_text(encoding="utf-8")
    assert "'av',  # PyAV" in spec
    nuitka = (ROOT / "build" / "nuitka_build.py").read_text(encoding="utf-8")
    assert "IPython,av" in nuitka
