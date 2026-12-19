"""The real app starts without a single QML error: a ReferenceError (an id renamed but still used somewhere) or a
TypeError leaves part of the window wrong without failing anything else.

Run:  .venv\\Scripts\\python -m pytest tests/test_qml_errors.py
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import make_test_media  # noqa: E402  # type: ignore[import-not-found]

# QML's own error lines (file:line:column: ...Error...). Qt's other warnings (fonts, OpenCV) are not QML errors.
QML_ERROR = re.compile(r"\.qml:\d+(?::\d+)?: .*(ReferenceError|TypeError|SyntaxError|Cannot assign|is not a type)")


def run_app(*files: str) -> str:
    """Start main.py offscreen in a scratch data folder, let it settle, save a picture and close. Its output."""
    work = Path(tempfile.mkdtemp(prefix="rs_qml_"))
    env = dict(os.environ, REDACTSTUDIO_DEV="1", REDACTSTUDIO_DATA=str(work / "data"),
               REDACTSTUDIO_SHOT=str(work / "shot.png"), REDACTSTUDIO_SHOT_MS="6000", QT_QPA_PLATFORM="offscreen",
               REDACTSTUDIO_ANIMATIONS="0")  # fmt: skip
    r = subprocess.run([sys.executable, str(ROOT / "main.py"), *files], env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=240)  # fmt: skip
    assert (work / "shot.png").exists(), "the app did not start: " + (r.stdout + r.stderr)[-2000:]
    return r.stdout + r.stderr


def test_the_app_starts_with_no_qml_error():
    out = run_app()
    errors = sorted({m.group(0) for m in QML_ERROR.finditer(out)})
    assert not errors, errors


def test_a_photo_opens_in_the_workspace_with_no_qml_error():
    photo = Path(tempfile.mkdtemp(prefix="rs_qml_photo_")) / "photo.jpg"
    cv2.imwrite(str(photo), make_test_media.photo())
    out = run_app(str(photo))
    errors = sorted({m.group(0) for m in QML_ERROR.finditer(out)})
    assert not errors, errors
