"""Developer tool: run the Qt app with a script of actions and save screenshots of its window (only the window,
never the desktop). Runs in developer mode (REDACTSTUDIO_DEV=1, capture protection off for this run) with its own
data folder, so no real results ever appear. Use only synthetic test media (tools/make_test_media.py).

Run:  .venv\\Scripts\\python tools/shoot.py <scenario> <output folder> [<test media folder>]
"""

import os
import sys
import time
from pathlib import Path
from typing import cast

OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("shots")
MEDIA = Path(sys.argv[3]) if len(sys.argv) > 3 else None
os.environ["REDACTSTUDIO_DEV"] = "1"
os.environ.setdefault("REDACTSTUDIO_SOUND", "null")  # tools play videos silently (studio/playback.py)
# With the screen locked or off (overnight runs) Windows stops drawing the window, so animations never finish and
# screenshots show half-done changes: animations are off for screenshots unless asked for (REDACTSTUDIO_ANIMATIONS=1)
os.environ.setdefault("REDACTSTUDIO_ANIMATIONS", "0")
os.environ.setdefault("REDACTSTUDIO_DATA", str(OUT / "_data"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QTimer, qInstallMessageHandler  # noqa: E402

from studio.app import App  # noqa: E402

LOG = []


NOISE = ("depends on non-bindable properties", "    Studio::", "    Workspace::", "    ExportQueue::")


def on_message(kind, context, message):
    if any(n in message for n in NOISE):
        return
    LOG.append(message)
    print("QT:", message, flush=True)


def shot(name):
    def take(app):
        image = app.window.grabWindow()
        path = OUT / f"{name}.png"
        image.save(str(path))
        print("SHOT", path, image.width(), image.height(), flush=True)

    return take


def call(fn):
    return fn


def media_folder() -> Path:
    """The test media folder given on the command line (the scenarios that use it need it)."""
    assert MEDIA is not None, "this scenario needs a test media folder"
    return MEDIA


def media(name):
    return str(MEDIA / name)


def analyze_now(app):
    """Analyze the video on screen and wait for it (every video is analyzed before the workspace shows it)."""
    from PySide6.QtCore import QCoreApplication

    app.workspace.startAnalysis()
    end = time.time() + 300
    while app.workspace.needsAnalysis and time.time() < end:
        QCoreApplication.processEvents()
        time.sleep(0.02)
    print("ANALYZED", not app.workspace.needsAnalysis, app.studio.screen, flush=True)


def auto_start(app, on):
    app.studio.setPref("analyze_auto", on)


def qml(app, path):
    """Find a QML object by objectName path."""
    from PySide6.QtCore import QObject

    return app.window.findChild(QObject, path)


SCENARIOS = {}


def scenario(fn):
    SCENARIOS[fn.__name__] = fn
    return fn


@scenario
def shell(app):
    return [
        (1400, shot("01_home")),
        (100, lambda a: a.window.findChild(type(a.window), "")),
        (100, lambda a: a.window.setProperty("dummy", 0)),
        (50, lambda a: invoke(a, "runCommand", "palette")),
        (700, shot("02_palette")),
        (50, lambda a: invoke(a, "runCommand", "palette")),
        (400, lambda a: a.studio.go("queue")),
        (600, shot("03_queue")),
        (50, lambda a: a.studio.go("settings")),
        (600, shot("04_settings")),
    ]


@scenario
def photo(app):
    return [
        (300, lambda a: a.workspace.openFiles([media("faces.jpg")])),
        (2500, shot("10_photo_open")),
        (50, lambda a: invoke(a, "runCommand", "stylePixelate")),
        (700, shot("11_pixelate")),
        (50, lambda a: a.workspace.setValue("blur", 0.45)),
        (50, lambda a: a.workspace.commit("blur")),
        (50, lambda a: a.workspace.setStyle("blur", True)),
        (50, lambda a: click_face(a, 0)),
        (120, shot("12_sweep")),
        (600, shot("13_after_click")),
        (50, lambda a: click_face(a, 0)),
        (500, shot("14_shown_again")),
        (50, lambda a: a.workspace.revealStart()),
        (300, shot("15_reveal")),
        (50, lambda a: a.workspace.revealEnd()),
        (200, lambda a: setattr(a, "_x", 0)),
        (50, lambda a: a.workspace.setProperty("previewOn", True)),
        (400, shot("16_preview")),
        (50, lambda a: a.workspace.setProperty("previewOn", False)),
        (50, lambda a: a.workspace.undo()),
        (600, shot("17_undo")),
    ]


@scenario
def simple(app):
    """Simple mode (Advanced off, the default): Home, one photo, a face kept visible, Solid, a sticker, the check before saving,
    several photos, a video."""
    return [
        (50, lambda a: a.studio.setAdvanced(False)),
        (600, shot("s01_home")),
        (50, lambda a: a.workspace.openFiles([media("faces.jpg")])),
        (2500, shot("s02_photo")),
        (50, lambda a: click_face(a, 0)),
        (700, shot("s03_photo_one_visible")),
        (50, lambda a: a.workspace.setStyle("solid", True)),
        (700, shot("s04_photo_solid")),
        (50, lambda a: a.workspace.setStyle("sticker", True)),
        (900, shot("s04b_photo_sticker")),
        (50, call_qml("saveCheck", "begin")),
        (900, shot("s04c_check_before_saving")),
        (50, escape),
        (50, lambda a: a.workspace.openFiles([media("faces.png"), media("faces_p3.jpg")])),
        (2500, shot("s05_several_photos")),
        (50, lambda a: a.workspace.openFiles([media("walk.mp4")])),
        (300, analyze_now),
        (1500, shot("s06_video")),
    ]


@scenario
def photo_export(app):
    """Compared pixel for pixel with the old SAVE PHOTO path, so hardened noise (new each time) is off here."""
    return [
        (50, lambda a: a.studio.setPref("hardened", False)),
        (250, lambda a: a.workspace.openFiles([media("faces.jpg")])),
        (2500, lambda a: click_face(a, 0)),
        (900, lambda a: invoke(a, "runCommand", "export")),
        (500, shot("20_queue_exporting")),
        (3500, shot("21_receipt")),
        (100, compare_with_old),
    ]


def compare_with_old(app):
    """The saved photo must be the same as the old interface's SAVE PHOTO (core.run_batch, same choices)."""
    import threading

    import cv2
    import numpy as np

    import core

    row = app.queue._model.rows[-1]
    receipt = row["receipt"]
    print(
        "RECEIPT",
        {
            k: receipt[k]
            for k in ("faces", "removed", "originalUnchanged", "outName", "checkPassed", "findings", "leakCheck")
        },
        flush=True,
    )
    old_dir = OUT / "_old_ui"
    old_dir.mkdir(parents=True, exist_ok=True)
    for f in old_dir.iterdir():
        f.unlink()
    path = Path(row["path"])
    overrides = {core.path_key(path): row["override"]}
    core.run_batch(
        "photos",
        str(path.parent),
        str(old_dir),
        row["settings"],
        print,
        lambda f: None,
        threading.Event(),
        overrides,
        [path],
    )
    old = next(old_dir.iterdir())
    a, b = cv2.imread(receipt["outPath"]), cv2.imread(str(old))
    same = a is not None and b is not None and a.shape == b.shape and np.array_equal(a, b)
    print(
        "SAME PIXELS AS OLD UI:",
        same,
        "| max difference:",
        None if a is None or b is None else int(np.abs(a.astype(int) - b.astype(int)).max()),
        flush=True,
    )
    print(
        "OLD UI metadata:",
        core.metadata_found(old),
        "| NEW UI metadata:",
        core.metadata_found(receipt["outPath"]),
        flush=True,
    )
    print(
        "NEW UI check:",
        core.check_saved(receipt["outPath"]),
        "| original metadata:",
        core.metadata_found(path),
        flush=True,
    )


def key(app, name, times=1):
    from PySide6.QtCore import QCoreApplication, QEvent, Qt
    from PySide6.QtGui import QKeyEvent

    k = getattr(Qt.Key, "Key_" + name)
    for _ in range(times):
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QCoreApplication.sendEvent(app.window, QKeyEvent(kind, k, Qt.KeyboardModifier.NoModifier))
        QCoreApplication.processEvents()


def tab_to_face(app):
    for _ in range(80):
        key(app, "Tab")
        item = app.window.activeFocusItem()
        if item is not None and item.property("keyFocused") is not None:
            return


@scenario
def keys(app):
    """The keyboard on the picture: focus ring and label on a photo, then on an analyzed video (with its times)."""
    return [
        (300, lambda a: a.workspace.openFiles([media("faces.jpg")])),
        (2500, tab_to_face),
        (300, shot("75_keys_photo_first")),
        (50, lambda a: key(a, "Right")),
        (300, shot("76_keys_photo_second")),
        (50, lambda a: key(a, "Space")),
        (900, shot("77_keys_photo_switched")),
        (50, lambda a: a.workspace.openFiles([media("walk.mp4")])),
        (2500, lambda a: a.workspace.analyze()),
        (14000, lambda a: a.workspace.seek(120, False)),
        (1200, tab_to_face),
        (400, shot("78_keys_video")),
    ]


def tutorial_next(app):
    from PySide6.QtCore import QMetaObject, QObject

    QMetaObject.invokeMethod(qml(app, "tutorial") or app.window.findChild(QObject, "tutorial"), "next")


@scenario
def tutorial(app):
    """The first-run tutorial, slide by slide, each after its animation has played (run with
    REDACTSTUDIO_TUTORIAL=1; animations as set)."""
    steps = [(3500, shot("60_tutorial_1"))]
    for n in range(2, 6):
        steps += [(50, tutorial_next), (3000, shot(f"6{n - 1}_tutorial_{n}"))]
    return steps


@scenario
def hardened(app):
    """The HARDENED card under Style: on, off, Solid; then in a video."""
    return [
        (300, lambda a: a.workspace.openFiles([media("faces.jpg")])),
        (2500, shot("70_hardened_on")),
        (50, lambda a: a.workspace.setValue("hardened", False)),
        (600, shot("71_hardened_off")),
        (50, lambda a: a.workspace.setStyle("solid", True)),
        (600, shot("72_hardened_solid")),
        (50, lambda a: a.workspace.setStyle("pixelate", True)),
        (50, lambda a: a.workspace.setValue("hardened", True)),
        (100, lambda a: print("HISTORY", [h["label"] for h in a.workspace.history][-4:], flush=True)),
        (50, lambda a: a.workspace.openFiles([media("walk.mp4")])),
        (1500, analyze_now),
        (1500, shot("73_hardened_video")),
    ]


@scenario
def video(app):
    return [
        (300, lambda a: a.workspace.openFiles([media("walk.mp4")])),
        (2500, shot("30_video_open")),
        (50, lambda a: a.workspace.analyze()),
        (1200, shot("31_analyzing")),
        (12000, lambda a: print("ANALYZED", a.workspace.analyzed, len(a.workspace._lanes), "lanes", flush=True)),
        (100, lambda a: a.workspace.seek(120, False)),
        (1200, shot("32_analyzed")),
        (50, lambda a: click_face(a, 0)),
        (900, shot("33_person_shown")),
        (50, lambda a: count_frames(a, True)),
        (1500, lambda a: report_fps(a, "idle (probe only)")),
        (50, lambda a: count_frames(a, True)),
        (50, lambda a: a.workspace.togglePlay()),
        (2000, shot("34_playing")),
        (50, lambda a: count_frames(a, True)),
        (2000, lambda a: report_fps(a, "playback (1080p, blur)")),
        (50, lambda a: a.workspace.togglePlay()),
        (800, shot("35_paused")),
        (50, lambda a: invoke(a, "runCommand", "palette")),
        (50, lambda a: count_frames(a, True)),
        (1000, lambda a: report_fps(a, "palette")),
        (50, lambda a: invoke(a, "runCommand", "palette")),
        (400, lambda a: invoke(a, "runCommand", "export")),
        (1500, shot("36_video_exporting")),
        (45000, shot("37_video_receipt")),  # export + leak check: about 35 s
        (
            100,
            lambda a: print(
                "VIDEO RECEIPT", a.queue._model.rows[-1]["status"], a.queue._model.rows[-1]["receipt"], flush=True
            ),
        ),
    ]


FRAMES = {"times": [], "hooked": False, "probe": None, "video": []}


def count_frames(app, reset):
    """Measure how often the window is drawn. A tiny animation that never stops (the probe) makes Qt draw
    continuously, so this shows whether the interface keeps 60 frames a second."""
    if not FRAMES["hooked"]:
        app.window.frameSwapped.connect(lambda: FRAMES["times"].append(time.perf_counter()))
        FRAMES["hooked"] = True
    if FRAMES["probe"] is None:
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlComponent
        from PySide6.QtQuick import QQuickItem

        c = QQmlComponent(app.engine)
        c.setData(
            b'import QtQuick; Rectangle { width: 2; height: 2; color: "#000000"; '
            b"NumberAnimation on rotation { from: 0; to: 360; duration: 1000; loops: Animation.Infinite } }",
            QUrl(),
        )
        probe = cast(QQuickItem, c.create())
        FRAMES["probe"] = probe
        probe.setParentItem(app.window.contentItem())
    FRAMES["times"] = []
    FRAMES["video"] = []
    app.workspace.frameShown = getattr(app.workspace, "frameShown", None)


def report_fps(app, what="playback"):
    t = FRAMES["times"]
    if len(t) < 3:
        print("UI FRAMES: too few", flush=True)
        return
    gaps = sorted((b - a) * 1000 for a, b in zip(t, t[1:]))
    seconds = t[-1] - t[0]
    print(
        f"UI during {what}: {(len(t) - 1) / seconds:.1f} frames a second over {seconds:.1f} s; frame time median "
        f"{gaps[len(gaps) // 2]:.1f} ms, 95% under {gaps[int(len(gaps) * 0.95)]:.1f} ms, longest {gaps[-1]:.1f} ms; "
        f"video frames shown (last second): {app.workspace._playFps:.0f}",
        flush=True,
    )


FPS_RESULTS = []


def fps_mark(app, what):
    """Close the measurement of `what` and start the next one. Dropped = frame gaps over 25 ms (a missed 60 Hz frame)."""
    t = FRAMES["times"]
    if len(t) >= 3:
        gaps = [(b - a) * 1000 for a, b in zip(t, t[1:])]
        seconds = t[-1] - t[0]
        dropped = sum(1 for g in gaps if g > 25)
        row = (what, (len(t) - 1) / seconds, dropped, len(gaps), sorted(gaps)[int(len(gaps) * 0.95)], max(gaps))
        FPS_RESULTS.append(row)
        print(f"FPS {what}: {row[1]:.1f} fps, dropped {dropped} of {len(gaps)}, 95% under {row[4]:.1f} ms, "
              f"longest {row[5]:.1f} ms", flush=True)  # fmt: skip
    FRAMES["times"] = []


def repeat(fn, times, every_ms):
    """Run fn(app, n) `times` times, every_ms apart (scheduled on the Qt event loop)."""

    def start(app):
        from PySide6.QtCore import QTimer

        for n in range(times):
            QTimer.singleShot(n * every_ms, lambda n=n: fn(app, n))

    return start


def set_qml(app, name, prop, value):
    from PySide6.QtCore import QObject

    item = app.window.findChild(QObject, name)
    if item is not None:
        item.setProperty(prop, value)


@scenario
def fps(app):
    """Frame-rate audit (needs REDACTSTUDIO_ANIMATIONS=1 and an unlocked screen): each action runs for about 3 s."""
    four_k = media_folder() / "walk_4k.mp4"
    steps = [
        (300, lambda a: count_frames(a, True)),
        (3000, lambda a: fps_mark(a, "idle (probe animation only)")),
        (50, lambda a: a.workspace.openFiles([media("faces.jpg")])),
        (3000, lambda a: fps_mark(a, "opening a photo")),
        (50, repeat(lambda a, n: set_qml(a, "workspaceScreen", "rightWidth", 300 + (n % 10) * 12), 90, 33)),
        (3100, lambda a: fps_mark(a, "panel resize (drag, 30 steps a second)")),
        (50, repeat(lambda a, n: a.workspace.setStyle(["blur", "pixelate", "solid"][n % 3], True), 12, 250)),
        (3100, lambda a: fps_mark(a, "style switch (4 a second)")),
        (50, repeat(lambda a, n: invoke(a, "runCommand", "palette"), 10, 300)),
        (3100, lambda a: fps_mark(a, "command palette open / close")),
        (50, repeat(lambda a, n: invoke(a, "runCommand", "zoomIn" if n % 2 == 0 else "zoomOut"), 24, 125)),
        (3100, lambda a: fps_mark(a, "zoom in / out")),
        (50, repeat(lambda a, n: click_face(a, n % 3), 8, 380)),
        (3200, lambda a: fps_mark(a, "redact sweep (click faces)")),
        (50, lambda a: a.workspace.openFiles([media("walk.mp4")])),
        (2500, lambda a: a.workspace.analyze()),
        (14000, lambda a: count_frames(a, True)),
        (50, repeat(lambda a, n: a.workspace.seek((n * 7) % 230, n % 10 != 9), 60, 50)),
        (3100, lambda a: fps_mark(a, "scrubbing (20 seeks a second)")),
        (50, lambda a: a.workspace.togglePlay()),
        (4000, lambda a: fps_mark(a, "1080p playback")),
        (50, lambda a: a.workspace.togglePlay()),
    ]
    if four_k.exists():
        steps += [
            (50, lambda a: a.workspace.openFiles([str(four_k)])),
            (3000, lambda a: a.workspace.togglePlay()),
            (50, lambda a: count_frames(a, True)),
            (4000, lambda a: fps_mark(a, "4K playback (not analyzed)")),
            (50, lambda a: a.workspace.togglePlay()),
        ]
    return steps


def zoom_canvas(app, k):
    """Zoom the picture to k x the zoom where it covers the whole canvas, around the middle (as the zoom buttons do)."""
    cv = qml(app, "canvasView")
    z = max(cv.width() / cv.property("pw"), cv.height() / cv.property("ph")) * k
    cv.setProperty("userZoomed", True)
    cv.setProperty("zoom", z)
    cv.setProperty("panX", (cv.width() - cv.property("pw") * z) / 2)
    cv.setProperty("panY", (cv.height() - cv.property("ph") * z) / 2)


def scroll_settings_to(app, block):
    flick, item = qml(app, "settingsList"), qml(app, block)
    if flick is not None and item is not None:
        flick.setProperty("contentY", max(0.0, item.mapToItem(flick.property("contentItem"), 0, 0).y() - 24))


@scenario
def navigation(app):
    """The panning run: a zoomed video with the navigator, the zoomed timeline, Settings > Navigation. (A window
    picture never shows the mouse pointer, so the hand cursors are not in these pictures.)"""
    return [
        (300, lambda a: a.workspace.openFiles([media("walk.mp4")])),
        (2500, analyze_now),
        (100, lambda a: a.workspace.seek(90, False)),
        (800, lambda a: zoom_canvas(a, 1.6)),
        (900, shot("60_video_zoomed_navigator")),
        (50, lambda a: qml(a, "canvasView").setProperty("panX", qml(a, "canvasView").property("panX") - 260)),
        (700, shot("61_video_panned")),
        (50, lambda a: (qml(a, "timeline").setProperty("tZoom", 3.0), qml(a, "timeline").setProperty("tStart", 60))),
        (700, shot("62_timeline_zoomed")),
        (50, lambda a: a.workspace.openFiles([media("faces.jpg")])),
        (1500, lambda a: zoom_canvas(a, 2.0)),
        (900, shot("63_photo_zoomed_navigator")),
        (50, lambda a: a.studio.go("settings")),
        (600, lambda a: scroll_settings_to(a, "navigationBlock")),
        (600, shot("64_settings_navigation")),
    ]


@scenario
def partb(app):
    """1.3 Part B: the crop box on a photo (Crop tool, 4:5), Preview of the cut, a video cut into parts (Video lane
    with its pictures, Sound lane), a 9:16 crop with Reframe automatically, and the Privacy page's proxies text."""

    def tool(a, name):
        from PySide6.QtCore import QObject

        ws = a.window.findChild(QObject, "workspaceScreen")
        if ws is not None:
            ws.setProperty("tool", name)

    def cut(a):
        w = a.workspace
        w.seek(40, False)
        w.setMarkIn()
        w.seek(70, False)
        w.setMarkOut()
        w.deleteSection()
        w.seek(150, False)
        w.splitVideo()
        w.selectSegment(1)

    return [
        (300, lambda a: a.workspace.openFiles([media("faces.jpg")])),
        (2000, lambda a: tool(a, "crop")),
        (50, lambda a: a.workspace.setCropAspect("4:5")),
        (900, shot("70_photo_crop_tool")),
        (50, lambda a: setattr_preview(a, True)),
        (900, shot("71_photo_crop_preview")),
        (50, lambda a: setattr_preview(a, False)),
        (50, lambda a: tool(a, "select")),
        (50, lambda a: a.workspace.openFiles([media("walk.mp4")])),
        (2500, analyze_now),
        (100, cut),
        (1500, shot("72_video_cut_into_parts")),
        (50, lambda a: a.workspace.setCropAspect("9:16")),
        (50, lambda a: a.workspace.setReframe(True)),
        (50, lambda a: tool(a, "crop")),
        (50, lambda a: a.workspace.seek(30, False)),
        (1200, shot("73_video_reframe_9_16")),
        (50, lambda a: a.studio.go("privacy")),
        (900, shot("74_privacy_proxies")),
    ]


def setattr_preview(app, on):
    app.workspace.previewOn = on


def invoke_qml(app, name, prop, value):
    item = qml(app, name)
    if item is not None:
        item.setProperty(prop, value)


def people_video(path, w=1280, h=720, fps=30):
    """Synthetic: two drawn faces for a second; nobody; the first comes back (Same person?); a face walking through
    for 12 frames (Brief faces)."""
    import cv2
    import make_test_media

    out = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"MJPG"), fps, (w, h))
    base = make_test_media.background(w, h, 3)
    for i in range(96):
        f = base.copy()
        if i < 30:
            make_test_media.draw_face(f, 380 + i, 260, 200, 0)
            make_test_media.draw_face(f, 930, 470, 180, 2)
        if i >= 60:
            make_test_media.draw_face(f, 700 + (i - 60), 400, 200, 0)
        if 70 <= i < 82:
            make_test_media.draw_face(f, 1100, 250, 150, 1)
        out.write(f)
    out.release()
    return str(path)


def show_in_properties(app, name):
    """Scroll PROPERTIES so the item with this objectName is near the top."""
    from PySide6.QtCore import QObject

    item = app.window.findChild(QObject, name)
    scroll = app.window.findChild(QObject, "propertiesScroll")
    if item is not None and scroll is not None:
        y = item.mapToItem(scroll.property("contentItem"), 0, 0).y()
        scroll.setProperty("contentY", max(0.0, y - 40))


def people_steps(prefix):
    """Same person? (a face that came back), merged, and Brief faces."""

    def merge_all(a):
        g = a.workspace.samePeople[0] if a.workspace.samePeople else None
        if g is not None:
            a.workspace.mergeGroup(g["id"], [o["id"] for o in g["others"]], [])

    return [
        (50, lambda a: a.workspace.openFiles([people_video(media_folder() / "people.avi")])),
        (2000, analyze_now),
        (2500, lambda a: show_in_properties(a, "samePeopleCard")),
        (900, shot(f"{prefix}1_same_person")),
        (50, merge_all),
        (1500, lambda a: show_in_properties(a, "briefFaces")),
        (900, shot(f"{prefix}2_merged_and_brief_faces")),
    ]


@scenario
def people(app):
    return people_steps("61_")


def area_steps(prefix):
    """Areas: one selected with its handles, one turned (a rectangle with rounded corners), the snapping guides,
    and an area's lane on a video's timeline."""

    def turn(a):
        aid = a.workspace.selectedArea
        a.workspace.setArea(aid, {"rotation": 25, "shape": "rect", "corner": 0.15})
        a.workspace.commitArea(aid, "rotation")

    def guides(a):
        layer = qml(a, "areaLayer")
        if layer is not None:
            layer.setProperty("activeGuides", [{"axis": "x", "at": 0.5}, {"axis": "y", "at": 0.5}])

    def centre(a):
        aid = a.workspace.selectedArea
        a.workspace.setArea(aid, {"x": 0.5, "y": 0.5})

    return [
        (50, lambda a: a.workspace.openFiles([media("faces.jpg")])),
        (2500, lambda a: a.workspace.addArea(1180, 260, 1560, 560)),
        (900, shot(f"{prefix}1_area_selected")),
        (50, turn),
        (900, shot(f"{prefix}2_area_turned")),
        (50, centre),
        (50, guides),
        (900, shot(f"{prefix}3_area_snapping")),
        (50, lambda a: invoke_qml(a, "areaLayer", "activeGuides", [])),
        (50, lambda a: a.workspace.openFiles([media("walk.mp4")])),
        (1500, analyze_now),
        (1500, lambda a: a.workspace.addArea(1300, 150, 1700, 450)),
        (1200, shot(f"{prefix}4_area_lane")),
    ]


@scenario
def areas(app):
    return area_steps("60_")


def close_popup(app, name):
    from PySide6.QtCore import QMetaObject, QObject

    item = app.window.findChild(QObject, name)
    if item is not None:
        QMetaObject.invokeMethod(item, "close")


@scenario
def all(app):  # noqa: A001  (the scenario's name on the command line)
    """Every screen and state, for the design review (tools/screenshots.py runs it at 100 / 150 / 200%).
    Run with REDACTSTUDIO_TUTORIAL=1 so the first-run tutorial is there to be pictured."""
    s = []
    s += [(2500, shot("a01_tutorial_1"))]
    for n in (2, 3, 4, 5):
        s += [(50, tutorial_next), (2200, shot(f"a0{n}_tutorial_{n}"))]
    s += [(50, lambda a: close_popup(a, "tutorial")), (600, shot("a10_home_empty"))]
    s += [(50, lambda a: invoke(a, "runCommand", "palette")), (600, shot("a11_palette"))]
    s += [(50, lambda a: invoke(a, "runCommand", "palette")), (50, lambda a: invoke(a, "runCommand", "shortcuts"))]
    s += [(600, shot("a12_shortcuts")), (50, lambda a: invoke(a, "runCommand", "shortcuts"))]
    s += [(300, show_whats_new), (700, shot("a13_whats_new")), (50, lambda a: close_popup(a, "whatsNew"))]
    for n, screen in enumerate(("queue", "settings", "guide", "privacy", "about", "licences")):
        s += [(50, lambda a, sc=screen: a.studio.go(sc)), (700, shot(f"a2{n}_{screen}"))]
    s += [(50, lambda a: a.studio.go("workspace")), (600, shot("a30_workspace_empty"))]
    s += [(50, lambda a: a.workspace.openFiles([media("faces.jpg")])), (2800, shot("a31_photo"))]
    s += [(50, tab_to_face), (300, shot("a32_photo_keyboard_focus"))]
    s += [(50, lambda a: a.workspace.setStyle("pixelate", True)), (700, shot("a33_photo_pixelate"))]
    s += [(50, lambda a: a.workspace.setStyle("solid", True)), (700, shot("a34_photo_solid"))]
    s += [
        (50, lambda a: a.workspace.setStyle("blur", True)),
        (50, lambda a: a.workspace.setProperty("previewOn", True)),
    ]
    s += [(700, shot("a35_photo_preview")), (50, lambda a: a.workspace.setProperty("previewOn", False))]
    s += [(50, lambda a: invoke(a, "runCommand", "inspect")), (1500, shot("a36_inspector"))]
    s += [(50, lambda a: close_popup(a, "inspector"))]
    s += area_steps("a37_")
    s += [(50, lambda a: a.workspace.openFiles([media("walk.mp4")])), (2500, shot("a40_analyze_screen"))]
    s += [(50, lambda a: invoke_qml(a, "analyzeScreen", "moreOptions", True)), (600, shot("a41_analyze_more_options"))]
    s += [(50, lambda a: invoke_qml(a, "analyzeScreen", "moreOptions", False))]
    s += [(50, lambda a: a.workspace.startAnalysis()), (2500, shot("a42_analyzing"))]
    s += [(13000, shot("a43_workspace_after_analysis"))]
    s += [(50, lambda a: a.workspace.seek(120, False)), (1500, shot("a44_video_analyzed"))]
    s += people_steps("a46_")
    s += [(50, lambda a: auto_start(a, True)), (50, lambda a: a.workspace.openFiles([media("speech.mp4")]))]
    s += [(3500, shot("a45_auto_start_progress")), (50, lambda a: auto_start(a, False))]
    s += [(50, lambda a: a.queue.addFiles([media("faces.jpg")])), (50, lambda a: a.queue.start())]
    s += [(50, lambda a: a.studio.go("queue")), (900, shot("a50_queue_exporting"))]
    s += [(8000, lambda a: a.queue.select(len(a.queue._model.rows) - 1)), (900, shot("a51_queue_receipt"))]
    s += [(50, lambda a: a.studio.go("home")), (1500, shot("a52_home_recent"))]
    return s


@scenario
def screens(app):
    return [
        (300, lambda a: a.studio.go("settings")),
        (700, shot("40_settings")),
        (50, lambda a: a.studio.go("guide")),
        (700, shot("41_guide")),
        (50, lambda a: a.studio.go("about")),
        (700, shot("42_about")),
    ]


def status(app, label):
    rows = app.queue._model.rows
    print(label, [(r["name"], r["status"], round(r["progress"], 2)) for r in rows], flush=True)


@scenario
def queue_many(app):
    return [
        (300, lambda a: a.queue.addFiles([media("walk.mp4"), media("faces.png"), media("faces.jpg")])),
        (50, lambda a: a.queue.addFiles([media("faces.jpg")], True)),
        (50, lambda a: a.queue.addFiles([media("walk.mp4")])),
        (1500, shot("50_queue_waiting")),
        (50, lambda a: a.queue.start()),
        (2500, lambda a: status(a, "RUNNING")),
        (50, lambda a: a.queue.pause()),
        (1500, lambda a: status(a, "PAUSED (1.5 s later)")),
        (50, shot("51_queue_paused")),
        (1500, lambda a: status(a, "STILL PAUSED (3 s later)")),
        (50, lambda a: a.queue.cancel(4)),
        (50, lambda a: a.queue.resume()),
        (90000, lambda a: status(a, "FINISHED")),  # two videos, two photos, leak checks
        (50, lambda a: a.queue.select(3)),
        (500, shot("52_queue_clean_receipt")),
        (50, lambda a: a.queue.select(0)),
        (500, shot("53_queue_video_receipt")),
        (
            50,
            lambda a: [
                print(
                    "RECEIPT",
                    r["name"],
                    r["clean"],
                    r["status"],
                    r["receipt"]
                    and {k: r["receipt"].get(k) for k in ("faces", "removed", "checkPassed", "findings", "outName")},
                    flush=True,
                )
                for r in a.queue._model.rows
            ],
        ),
    ]


@scenario
def scale(app):
    tag = os.environ.get("QT_SCALE_FACTOR", "1")
    return [
        (300, lambda a: a.workspace.openFiles([media("faces.jpg")])),
        (2500, shot(f"80_photo_scale_{tag}")),
        (50, lambda a: a.studio.go("home")),
        (700, shot(f"81_home_scale_{tag}")),
    ]


def fake_captions(app):
    """Captions from a known text (no listening): the panels, the lane and the styles can be pictured quickly."""
    from engine import captions as cap
    from engine import sensitive
    from studio.captions_ctl import doc_cap

    text = (
        "Hello, my name is John Smith and I live at 42 Baker Street in London. "
        "Call me on 0 2 0 7 9 4 6 0 0 1 8 tomorrow at ten. Thanks for watching this video."
    )
    words, t = [], 0.2
    for tok in text.split():
        words.append(cap.Word(" " + tok, t, t + 0.3))
        t += 0.38
    d = app.workspace.doc
    c = doc_cap(d)
    c.words, c.language = words, "English"
    c.findings = sensitive.find_sensitive(words, "en")
    c.captions = cap.build_captions(words)
    app.captions._commit("Captions made")


def right_tab(name):
    def go(app):
        from PySide6.QtCore import Q_ARG, QMetaObject, QObject

        QMetaObject.invokeMethod(app.window.findChild(QObject, "rightPanel"), "show", Q_ARG("QVariant", name))

    return go


def escape(app):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent

    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        app.qt.sendEvent(app.window, QKeyEvent(kind, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))


def call_qml(object_name, method):
    def go(app):
        from PySide6.QtCore import QMetaObject, QObject

        QMetaObject.invokeMethod(app.window.findChild(QObject, object_name), method)

    return go


def open_popup(object_name):
    return call_qml(object_name, "openPopup")


@scenario
def captions(app):
    """The caption lane, the TRANSCRIPT and the Text Style Studio (gallery, font picker, colour picker, effects)."""
    return [
        (300, lambda a: a.workspace.openFiles([media("speech.mp4")])),
        (1500, analyze_now),
        (1500, fake_captions),
        (100, lambda a: a.workspace.seek(int(1.5 * (a.workspace.fps or 30)), False)),
        (1200, right_tab("transcript")),
        (900, shot("40_transcript")),
        (50, lambda a: a.captions.redact(4, 5, True)),
        (900, shot("41_caption_lane")),
        (50, right_tab("style")),
        (2500, shot("42_style_gallery")),
        (50, open_popup("fontPicker")),
        (1200, shot("43_font_picker")),
        (50, escape),
        (300, open_popup("fillColor")),
        (1000, shot("44_color_picker")),
        (50, escape),
        (300, lambda a: a.captions.applyPreset("Comic")),
        (600, call_qml("textStylePanel", "showEffects")),
        (900, shot("47_effects")),
    ]


@scenario
def captions_portrait(app):
    """The same on a portrait (phone) video: speech_portrait.mp4 in the media folder (tools/make_speech.py, 540 x 960)."""
    return [
        (300, lambda a: a.workspace.openFiles([media("speech_portrait.mp4")])),
        (1500, analyze_now),
        (1500, fake_captions),
        (100, lambda a: a.workspace.seek(int(1.5 * (a.workspace.fps or 30)), False)),
        (1200, right_tab("transcript")),
        (900, shot("45_portrait_transcript")),
        (50, right_tab("style")),
        (2500, shot("46_portrait_style_gallery")),
    ]


def box_change(changes, what="move"):
    def go(app):
        info = app.captions.boxAt(app.workspace.frameIndex / (app.workspace.fps or 30))
        app.captions.setBox(changes, info["index"], info["own"])
        app.captions.commitBox(what)

    return go


def caption_box_steps(prefix, media_name):
    return [
        (300, lambda a: a.workspace.openFiles([media(media_name)])),
        (1500, analyze_now),
        (1500, fake_captions),
        (100, lambda a: a.workspace.seek(int(1.5 * (a.workspace.fps or 30)), False)),
        (1200, right_tab("style")),
        (600, call_qml("textStylePanel", "showPosition")),
        (300, call_qml("workspaceScreen", "selectCaptionBox")),
        (900, shot(f"{prefix}_box_selected")),
        (50, box_change({"x": 0.5, "y": 0.3, "w": 0.6})),
        (50, box_change({"rotation": -8}, "rotation")),
        (50, lambda a: invoke(a, "runCommand", "safeAreas")),
        (300, call_qml("workspaceScreen", "selectCaptionBox")),
        (900, shot(f"{prefix}_box_moved_turned")),
        (50, lambda a: invoke(a, "runCommand", "safeAreas")),
        (50, lambda a: a.workspace.undo()),
        (50, lambda a: a.workspace.undo()),
        (700, lambda a: print("BOX after 2 undos", a.captions.boxAt(1.5)["label"], flush=True)),
    ]


@scenario
def caption_box(app):
    """The caption text box: selected with its handles, then moved, resized and turned, with the safe areas."""
    return caption_box_steps("50", "speech.mp4")


@scenario
def caption_box_portrait(app):
    return caption_box_steps("51_portrait", "speech_portrait.mp4")


REPORTER = {}


def force(app, where):
    from PySide6.QtCore import QTimer

    from studio.crash import Crash

    if "r" not in REPORTER:
        REPORTER["r"] = Crash(app.qt)
    QTimer.singleShot(0, lambda: REPORTER["r"].force(where))


def crash_shot(name):
    def take(app):
        w = REPORTER["r"].window
        w.grabWindow().save(str(OUT / f"{name}.png"))
        print("DETAILS >>>", REPORTER["r"].getDetails(), "<<<", sep=chr(10), flush=True)

    return take


def show_whats_new(app):
    from PySide6.QtCore import QMetaObject, QObject

    from studio import privacy as priv

    priv.DEV = False  # "What's new" is skipped in developer runs; shown here for the picture
    QMetaObject.invokeMethod(app.window.findChild(QObject, "whatsNew"), "showIfNew")
    priv.DEV = True


@scenario
def help(app):
    return [
        (300, lambda a: invoke(a, "runCommand", "shortcuts")),
        (700, shot("96_shortcuts")),
        (50, lambda a: invoke(a, "runCommand", "shortcuts")),
        (300, show_whats_new),
        (700, shot("97_whats_new")),
    ]


@scenario
def privacy(app):
    return [
        (300, lambda a: a.studio.go("privacy")),
        (100, lambda a: print("SCREEN", a.studio.screen, flush=True)),
        (900, shot("95_privacy")),
        (10, lambda a: print("SCREEN", a.studio.screen, flush=True)),
    ]


@scenario
def crash(app):
    return [
        (500, lambda a: force(a, "ui")),
        (1200, crash_shot("90_crash_ui")),
        (50, lambda a: force(a, "thread")),
        (1200, crash_shot("91_crash_thread")),
    ]


@scenario
def licences(app):
    return [
        (300, lambda a: a.studio.go("about")),
        (700, shot("70_about")),
        (50, lambda a: a.studio.go("licences")),
        (900, shot("71_licences")),
    ]


@scenario
def inspect(app):
    return [
        (300, lambda a: a.workspace.openFiles([media("faces.jpg")])),
        (2500, lambda a: invoke(a, "runCommand", "inspect")),
        (1500, shot("60_inspect")),
    ]


def click_face(app, n):
    """Click the n-th outline (as the mouse would)."""
    o = app.workspace._overlay[n]
    print("CLICK", o["label"], app.workspace.clickAt(o["cx"], o["cy"]), flush=True)


def invoke(app, method, *args):
    from PySide6.QtCore import Q_ARG, QMetaObject

    QMetaObject.invokeMethod(app.window, method, *[Q_ARG("QVariant", x) for x in args])


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "shell"
    OUT.mkdir(parents=True, exist_ok=True)
    qInstallMessageHandler(on_message)
    app = App([sys.argv[0]])
    app.studio.setPref("tutorial_seen", True)
    app.studio.setPref("advanced", True)  # the "simple" scenario turns Advanced off itself
    app.window.setProperty("width", 1600)
    app.window.setProperty("height", 1000)
    steps = SCENARIOS[name](app)
    started = time.perf_counter()
    import faulthandler

    stall = float(os.environ.get("SHOOT_STALL", "0") or 0)

    def run(i=0, wait=0):
        if i >= len(steps):
            print(f"DONE in {time.perf_counter() - started:.1f} s", flush=True)
            app.qt.quit()
            return
        delay, action = steps[i]

        def go():
            if stall:
                faulthandler.dump_traceback_later(stall, repeat=False, exit=False)
            print(f"STEP {i} at {time.perf_counter() - started:.1f} s", flush=True)
            try:
                action(app)
            except Exception as error:  # report and go on
                import traceback

                traceback.print_exc()
                print("STEP FAILED", i, error, flush=True)
            run(i + 1)

        QTimer.singleShot(delay, go)

    run()
    code = app.run()
    sys.exit(code)


if __name__ == "__main__":
    main()
