"""Layout tests: main actions are never cut off or pushed out of their panel, at every panel and window size.
(tools/ui_audit.py checks the whole interface; these are the problems found and fixed, kept fixed.) Synthetic media.

Run:  .venv\\Scripts\\python tests/test_layout.py [words in test names]
"""

import os
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from hard_exit import hard_exit  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("REDACTSTUDIO_DEV", None)
os.environ["REDACTSTUDIO_ANIMATIONS"] = "0"
DATA = tempfile.mkdtemp(prefix="rs_test_layout_")
os.environ["REDACTSTUDIO_DATA"] = DATA

import make_test_media  # noqa: E402

tests = []
APP: dict[str, Any] = {}


def test(fn):
    tests.append(fn)
    return fn


def app() -> Any:
    if "app" not in APP:
        from PySide6.QtCore import QMetaObject, QObject

        from studio.app import App

        a = App(["test"])
        a.studio.setPref("tutorial_seen", True)
        a.studio.setPref("advanced", True)
        a.studio.markWhatsNewSeen()
        QMetaObject.invokeMethod(cast(QObject, a.window.findChild(QObject, "whatsNew")), "close")
        APP["app"] = a
    return APP["app"]


def wait(cond, sec: float = 120):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + sec
    while time.time() < end and not cond():
        QCoreApplication.processEvents()
        time.sleep(0.01)
    return cond()


def pump(sec=0.3):
    wait(lambda: False, sec)


def find(a, name) -> Any:
    from PySide6.QtCore import QObject

    return a.window.findChild(QObject, name)


def scene(it):
    r = it.mapRectToScene(it.boundingRect())
    return r.x(), r.y(), r.width(), r.height()


def video_open(a):
    ws = a.workspace
    if ws.doc is None or not ws.doc.video:
        path = Path(tempfile.mkdtemp(dir=DATA)) / "walk.mp4"
        make_test_media.make_video(path, 640, 360, fps=30, seconds=1)
        ws.openFiles([str(path)])
        assert wait(lambda: ws.doc is not None and ws.doc.loaded)
        ws.start_analysis(ws.doc)
        assert wait(lambda: ws.doc.analysis is not None, 300)
        assert wait(lambda: a.studio.screen == "workspace")
    return ws.doc


@test
def export_on_the_text_style_page_is_always_whole_and_clickable():
    """A reported bug: EXPORT (Save as my style / Import / Export) was cut off by the panel's edge."""

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return
    a = app()
    video_open(a)
    find(a, "rightPanel").setProperty("tab", 2)
    screen = find(a, "workspaceScreen")
    for window_w, panel_w in ((1120, 260), (1440, 300), (1024, 300), (1920, 480), (1280, 240)):
        a.window.setMinimumWidth(min(a.window.minimumWidth(), window_w))
        a.window.resize(window_w, 760)
        screen.setProperty("rightWidth", panel_w)
        pump(0.4)
        button = find(a, "styleExport")
        panel = find(a, "textStylePanel")
        assert button is not None and button.isVisible()
        bx, by, bw, bh = scene(button)
        px, py, pw, ph = scene(panel)
        assert px <= bx and bx + bw <= px + pw - 8, (window_w, panel_w, (bx, bw), (px, pw))  # inside, with room
        assert bw >= button.implicitWidth() - 0.5, "the button is not squashed"


if __name__ == "__main__":
    failed = 0
    only = sys.argv[1:]
    chosen = [fn for fn in tests if not only or any(o in fn.__name__ for o in only)]
    for fn in chosen:
        try:
            fn()
            print("PASS", fn.__name__, flush=True)
        except Exception:
            failed += 1
            print("FAIL", fn.__name__, flush=True)
            traceback.print_exc()
    print()
    print(f"{len(chosen) - failed} of {len(chosen)} passed")
    sys.stdout.flush()
    hard_exit(1 if failed else 0)
