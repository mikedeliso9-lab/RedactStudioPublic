"""Tests for moving around a zoomed picture (studio/qml/workspace/CanvasView.qml): drag to pan with the Select tool,
the Hand tool, Space and the middle button; trackpad swipes pan and the mouse wheel zooms; the edges; zoom and pan
survive playback. Real mouse, key and wheel events on the app (offscreen). Synthetic media only.

Run:  .venv\\Scripts\\python tests/test_navigation.py [words in test names]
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
os.environ.setdefault("REDACTSTUDIO_SOUND", "null")  # playing makes no sound during the tests
os.environ.pop("REDACTSTUDIO_DEV", None)
os.environ["REDACTSTUDIO_ANIMATIONS"] = "0"
DATA = tempfile.mkdtemp(prefix="rs_test_navigation_")
os.environ["REDACTSTUDIO_DATA"] = DATA  # never the user's real folders

import cv2  # noqa: E402
import make_test_media  # noqa: E402

tests = []


def test(fn):
    tests.append(fn)
    return fn


APP = {}
MEDIA = Path(tempfile.mkdtemp(prefix="rs_nav_media_"))


def app() -> Any:  # PySide6 objects are found by name; their properties are not visible to pyright
    if "app" not in APP:
        from PySide6.QtCore import QMetaObject, QObject

        from studio.app import App

        a = App(["test"])
        a.studio.setPref("tutorial_seen", True)
        a.studio.setPref("advanced", True)
        a.studio.markWhatsNewSeen()
        QMetaObject.invokeMethod(cast(QObject, a.window.findChild(QObject, "whatsNew")), "close")
        a.window.resize(1440, 900)
        APP["app"] = a
    return APP["app"]


def pump(sec):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def wait(cond, sec=60):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + sec
    while time.time() < end and not cond():
        QCoreApplication.processEvents()
        time.sleep(0.02)
    return cond()


def walk(it):
    yield it
    for c in it.childItems():
        yield from walk(c)


def canvas() -> Any:
    a = app()
    for c in walk(a.window.contentItem()):
        if c.metaObject().className().startswith("CanvasView") and c.isVisible():
            return c
    raise AssertionError("no picture on screen")


def open_photo() -> Any:
    a = app()
    w = a.workspace
    path = MEDIA / "faces.jpg"
    if not path.exists():
        cv2.imwrite(str(path), make_test_media.photo())
    w.openFiles([str(path)])
    assert wait(lambda: w.loaded and Path(str(w.doc.path)).name == path.name, 30)
    pump(0.5)
    return a


def open_video() -> Any:
    a = app()
    w = a.workspace
    path = MEDIA / "walk.mp4"
    if not path.exists():
        make_test_media.make_video(path, w=1280, h=720, seconds=4)
    w.openFiles([str(path)])
    assert wait(lambda: w.loaded and Path(str(w.doc.path)).name == path.name, 30)
    if w.needsAnalysis:
        w.startAnalysis()
    assert wait(lambda: a.studio.screen == "workspace" and not w.needsAnalysis, 180)
    pump(0.5)
    return a


def zoom_in(k=2.0) -> Any:
    """Zoom around the middle of the canvas (as the zoom buttons do) to k x the zoom where the picture just covers
    the whole canvas, so it can move both ways."""
    cv = canvas()
    cv.setProperty("userZoomed", True)
    z = max(cv.width() / cv.property("pw"), cv.height() / cv.property("ph")) * k
    cv.setProperty("zoom", z)
    cv.setProperty("panX", (cv.width() - cv.property("pw") * z) / 2)
    cv.setProperty("panY", (cv.height() - cv.property("ph") * z) / 2)
    pump(0.2)
    return cv


def view():
    cv = canvas()
    return float(cv.property("zoom")), float(cv.property("panX")), float(cv.property("panY"))


def empty_point(cv):
    """A point of the canvas (scene coordinates) on the picture but on no face, area or caption box."""
    from PySide6.QtCore import QPointF

    zoom, px, py = view()
    for fx in (
        0.3,
        0.7,
        0.5,
        0.2,
        0.8,
    ):  # well inside: the window's resize edges and the corner pills are not the picture
        for fy in (0.7, 0.3, 0.5, 0.2, 0.8):
            vx, vy = cv.width() * fx, cv.height() * fy
            picx, picy = (vx - px) / zoom, (vy - py) / zoom
            on_picture = 0 <= picx <= cv.property("pw") and 0 <= picy <= cv.property("ph")
            if on_picture and not on_face(picx, picy):
                return cv.mapToScene(QPointF(vx, vy)).toPoint()
    raise AssertionError("no empty place on the picture")


def on_face(px, py):
    for o in app().workspace.overlay:
        if ((px - o["cx"]) / o["rx"]) ** 2 + ((py - o["cy"]) / o["ry"]) ** 2 <= 1.5:
            return True
    return False


def drag(start, dx, dy, button=None, mods=None, steps=10):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    a = app()
    button = button or Qt.MouseButton.LeftButton
    mods = mods or Qt.KeyboardModifier.NoModifier
    QTest.mousePress(a.window, button, mods, start)
    for i in range(1, steps + 1):
        QTest.mouseMove(a.window, QPoint(start.x() + dx * i // steps, start.y() + dy * i // steps))
        pump(0.01)
    QTest.mouseRelease(a.window, button, mods, QPoint(start.x() + dx, start.y() + dy))
    pump(0.2)


def touchpad():
    from PySide6.QtGui import QInputDevice, QPointingDevice

    if "touchpad" not in APP:
        APP["touchpad"] = QPointingDevice(
            "test touchpad", 4242, QInputDevice.DeviceType.TouchPad, QPointingDevice.PointerType.Finger,
            QInputDevice.Capability.Position | QInputDevice.Capability.Scroll, 5, 0,
        )  # fmt: skip
    return APP["touchpad"]


def wheel(at, angle=(0, 0), pixel=(0, 0), mods=None, device=None, phase=None):
    """One wheel event at a scene point: a notched mouse wheel (angle 120 per notch, no pixels) or a trackpad."""
    from PySide6.QtCore import QCoreApplication, QPoint, QPointF, Qt
    from PySide6.QtGui import QPointingDevice, QWheelEvent

    a = app()
    device = device or QPointingDevice.primaryPointingDevice()  # the mouse (a missing device crashes Qt)
    p = QPointF(at)
    ev = QWheelEvent(
        p, QPointF(a.window.mapToGlobal(at)), QPoint(*pixel), QPoint(*angle), Qt.MouseButton.NoButton,
        mods or Qt.KeyboardModifier.NoModifier, phase or Qt.ScrollPhase.NoScrollPhase, False,
        Qt.MouseEventSource.MouseEventNotSynthesized, device,
    )  # fmt: skip
    QCoreApplication.sendEvent(a.window, ev)
    pump(0.05)


# ---------- the bug: a zoomed video could not be moved by dragging it ----------


@test
def a_left_drag_on_an_empty_part_of_a_zoomed_video_pans_it():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    open_video()
    cv = zoom_in()
    assert canvas().property("tool") == "select"
    z0, x0, y0 = view()
    faces_before = [o["hidden"] for o in app().workspace.overlay]
    drag(empty_point(cv), -150, -90)
    z1, x1, y1 = view()
    assert abs(z1 - z0) < 1e-6
    assert abs((x1 - x0) - -150) < 2 and abs((y1 - y0) - -90) < 2, (x1 - x0, y1 - y0)  # 1:1 with the mouse
    assert [o["hidden"] for o in app().workspace.overlay] == faces_before  # a pan is not a click on a face


@test
def a_left_drag_pans_a_zoomed_photo_too():
    open_photo()
    cv = zoom_in()
    z0, x0, y0 = view()
    drag(empty_point(cv), 120, 80)
    z1, x1, y1 = view()
    assert abs((x1 - x0) - 120) < 2 and abs((y1 - y0) - 80) < 2, (x1 - x0, y1 - y0)


@test
def a_windows_trackpad_swipe_pans_and_does_not_zoom():
    """Windows sends a precision trackpad's two-finger swipe as wheel steps of a TouchPad device, without pixels."""

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return
    open_video()
    cv = zoom_in()
    at = empty_point(cv)
    z0, x0, y0 = view()
    for _ in range(5):
        wheel(at, angle=(-24, -12), device=touchpad())
    z1, x1, y1 = view()
    assert abs(z1 - z0) < 1e-6, (z0, z1)
    assert x1 < x0 and y1 < y0, (x0, x1, y0, y1)


@test
def a_notched_mouse_wheel_zooms_around_the_cursor_and_never_pans():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    open_video()
    cv = zoom_in(2)
    at = empty_point(cv)
    local = cv.mapFromScene(at)
    z0, x0, y0 = view()
    before = ((local.x() - x0) / z0, (local.y() - y0) / z0)  # the picture point under the cursor
    wheel(at, angle=(0, 120))
    z1, x1, y1 = view()
    assert z1 > z0
    after = ((local.x() - x1) / z1, (local.y() - y1) / z1)
    assert abs(after[0] - before[0]) < 0.5 and abs(after[1] - before[1]) < 0.5, (before, after)


@test
def the_hand_tool_and_the_middle_button_pan():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from PySide6.QtCore import Qt

    open_video()
    cv = zoom_in()
    cv.setProperty("tool", "hand")
    try:
        _, x0, y0 = view()
        drag(empty_point(cv), 100, 60)
        _, x1, y1 = view()
        assert abs((x1 - x0) - 100) < 2 and abs((y1 - y0) - 60) < 2, (x1 - x0, y1 - y0)
    finally:
        cv.setProperty("tool", "select")
    _, x0, y0 = view()
    drag(empty_point(cv), -80, 40, button=Qt.MouseButton.MiddleButton)
    _, x1, y1 = view()
    assert abs((x1 - x0) - -80) < 2 and abs((y1 - y0) - 40) < 2, (x1 - x0, y1 - y0)


@test
def holding_space_pans_and_a_tap_on_space_still_plays():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    a = open_video()
    w = a.workspace
    cv = zoom_in()
    at = empty_point(cv)
    QTest.mouseMove(a.window, at)
    cv.forceActiveFocus()
    pump(0.1)
    # held: the picture follows the mouse, even when the press lands on a face, and nothing plays
    QTest.keyPress(a.window, Qt.Key.Key_Space)
    pump(0.1)
    assert cv.property("spaceHeld") is True
    _, x0, y0 = view()
    drag(at, 70, -50)
    QTest.keyRelease(a.window, Qt.Key.Key_Space)
    pump(0.2)
    _, x1, y1 = view()
    assert abs((x1 - x0) - 70) < 2 and abs((y1 - y0) - -50) < 2, (x1 - x0, y1 - y0)
    assert not w.playing
    # a tap: Play, as always
    QTest.mouseMove(a.window, at)
    QTest.keyClick(a.window, Qt.Key.Key_Space)
    assert wait(lambda: w.playing, 5)
    w.togglePlay()
    assert wait(lambda: not w.playing, 5)


@test
def the_picture_stops_at_its_edges_and_at_fit_does_not_move():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    open_video()
    cv = zoom_in()
    room_w, room_h = cv.width(), cv.height()
    drag(empty_point(cv), 3000, 3000)  # far past the top-left edge
    zoom, x, y = view()
    edge = float(cv.property("edgeRoom"))
    assert abs(x - edge) < 1 and abs(y - edge) < 1, (x, y)  # back at the edge after letting go
    drag(empty_point(cv), -6000, -6000)
    zoom, x, y = view()
    assert abs(x - (room_w - cv.property("pw") * zoom - edge)) < 1, x
    assert abs(y - (room_h - cv.property("ph") * zoom - edge)) < 1, y
    # at Fit: nothing to move
    cv.setProperty("userZoomed", False)
    cv.metaObject()  # (fit() is a QML function: call it through the property it sets)
    from PySide6.QtCore import QMetaObject

    QMetaObject.invokeMethod(cv, "fit")
    pump(0.2)
    _, x0, y0 = view()
    drag(empty_point(cv), 200, 150)
    _, x1, y1 = view()
    assert (x1, y1) == (x0, y0), ((x0, y0), (x1, y1))


@test
def a_double_click_on_an_empty_part_of_the_picture_fits_it():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    a = open_video()
    cv = zoom_in()
    QTest.mouseDClick(a.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, empty_point(cv))
    pump(0.3)
    assert abs(view()[0] - float(cv.property("fitZoom"))) < 1e-6
    assert cv.property("userZoomed") is False


@test
def a_click_on_a_face_still_switches_it_when_zoomed():
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    a = open_photo()
    w = a.workspace
    cv = zoom_in(1.5)
    zoom, px, py = view()
    face = next(
        o for o in w.overlay if 0 <= o["cx"] * zoom + px <= cv.width() and 0 <= o["cy"] * zoom + py <= cv.height()
    )
    at = cv.mapToScene(QPointF(face["cx"] * zoom + px, face["cy"] * zoom + py)).toPoint()
    was = face["hidden"]
    QTest.mouseClick(a.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
    pump(0.3)
    now = next(o for o in w.overlay if o["id"] == face["id"])
    assert now["hidden"] is (not was)
    before = view()
    drag(at, 60, 40)  # a drag that starts on a face does not move the picture
    assert view() == before
    w.undo()
    pump(0.2)
    if next(o for o in w.overlay if o["id"] == face["id"])["hidden"] is not was:
        w.undo()


@test
def zoom_and_pan_survive_playback_and_a_drag_pans_while_playing():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    a = open_video()
    w = a.workspace
    cv = zoom_in()
    drag(empty_point(cv), -60, -30)
    before = view()
    w.togglePlay()
    assert wait(lambda: w.playing, 5)
    start_frame = w.frameIndex
    assert wait(lambda: w.frameIndex > start_frame + 5, 10)
    assert view() == before  # new frames never reset the view
    drag(empty_point(cv), 50, 25)
    after = view()
    assert abs((after[1] - before[1]) - 50) < 2 and abs((after[2] - before[2]) - 25) < 2, (before, after)
    w.togglePlay()
    assert wait(lambda: not w.playing, 5)


@test
def shift_and_the_mouse_wheel_pans_sideways():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from PySide6.QtCore import Qt

    open_video()
    cv = zoom_in()
    z0, x0, y0 = view()
    wheel(empty_point(cv), angle=(0, -120), mods=Qt.KeyboardModifier.ShiftModifier)
    z1, x1, y1 = view()
    assert z1 == z0 and y1 == y0 and x1 < x0, ((z0, x0, y0), (z1, x1, y1))


@test
def the_glide_after_a_swipe_follows_the_animation_setting():
    """A momentum phase (the system's glide after a fast swipe) moves the picture only with animations on."""

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return
    from PySide6.QtCore import Qt

    open_video()
    cv = zoom_in()
    at = empty_point(cv)
    assert cv.property("momentum") is False  # the tests run with animations off
    _, x0, y0 = view()
    # a swipe as a trackpad sends it: begin, moves, end, then the glide
    wheel(at, pixel=(0, 0), phase=Qt.ScrollPhase.ScrollBegin)
    wheel(at, pixel=(-30, -20), phase=Qt.ScrollPhase.ScrollUpdate)  # the swipe itself always moves it
    wheel(at, pixel=(0, 0), phase=Qt.ScrollPhase.ScrollEnd)
    _, x1, y1 = view()
    assert (x1 - x0, y1 - y0) == (-30, -20), (x1 - x0, y1 - y0)
    wheel(at, pixel=(-30, -20), phase=Qt.ScrollPhase.ScrollMomentum)
    assert view()[1:] == (x1, y1)


@test
def a_pinch_zooms_around_the_fingers_and_two_fingers_pan():
    """Touchscreen: the picture point between the fingers stays under them while they spread; moving both pans."""

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest

    a = open_video()
    cv = zoom_in(1.2)
    at = empty_point(cv)
    local = cv.mapFromScene(at)
    dev = APP.setdefault("touchscreen", QTest.createTouchDevice())
    z0, x0, y0 = view()
    before = ((local.x() - x0) / z0, (local.y() - y0) / z0)
    c = QPoint(at.x(), at.y())
    QTest.touchEvent(a.window, dev).press(0, QPoint(c.x() - 40, c.y())).press(1, QPoint(c.x() + 40, c.y())).commit()
    pump(0.05)
    for i in range(1, 11):
        QTest.touchEvent(a.window, dev).move(0, QPoint(c.x() - 40 - 8 * i, c.y())).move(
            1, QPoint(c.x() + 40 + 8 * i, c.y())
        ).commit()
        pump(0.03)
    z1, x1, y1 = view()
    after = ((local.x() - x1) / z1, (local.y() - y1) / z1)
    assert z1 > z0 * 1.5, (z0, z1)
    assert abs(after[0] - before[0]) < 0.5 and abs(after[1] - before[1]) < 0.5, (before, after)
    # both fingers move together: the picture follows them
    for i in range(1, 6):
        QTest.touchEvent(a.window, dev).move(0, QPoint(c.x() - 120, c.y() - 10 * i)).move(
            1, QPoint(c.x() + 120, c.y() - 10 * i)
        ).commit()
        pump(0.03)
    z2, x2, y2 = view()
    assert abs(z2 - z1) / z1 < 0.02 and y2 < y1 - 40, ((z1, y1), (z2, y2))
    QTest.touchEvent(a.window, dev).release(0, QPoint(c.x() - 120, c.y() - 50)).release(
        1, QPoint(c.x() + 120, c.y() - 50)
    ).commit()
    pump(0.2)


def navigator():
    from PySide6.QtCore import QObject

    return app().window.findChild(QObject, "navigator"), app().window.findChild(QObject, "navigatorFrame")


@test
def the_navigator_shows_when_zoomed_and_moves_the_view():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from PySide6.QtCore import QMetaObject, QPointF

    open_video()
    cv = canvas()
    cv.setProperty("userZoomed", False)
    QMetaObject.invokeMethod(cv, "fit")
    pump(0.3)
    nav, frame = navigator()
    assert not nav.isVisible()  # at Fit: hidden
    cv = zoom_in()
    assert nav.isVisible()
    k = nav.property("k")
    zoom, px, py = view()
    # the frame is the part on screen
    assert abs(frame.x() - (-px / zoom) * k) < 1 and abs(frame.width() - cv.width() / zoom * k) < 1
    # drag the frame: the view follows
    start = frame.mapToScene(QPointF(frame.width() / 2, frame.height() / 2)).toPoint()
    drag(start, 20, 10)
    zoom1, px1, py1 = view()
    assert abs(px1 - (px - 20 / k * zoom)) < 2 and abs(py1 - (py - 10 / k * zoom)) < 2, ((px, py), (px1, py1))
    # click in a corner of the navigator: that part comes on screen (centred, then kept inside the edges)
    QTest_click(nav.mapToScene(QPointF(nav.width() - 3, nav.height() - 3)).toPoint())
    _, px2, py2 = view()
    edge = float(cv.property("edgeRoom"))
    assert abs(px2 - (cv.width() - cv.property("pw") * zoom - edge)) < 1, px2
    assert abs(py2 - (cv.height() - cv.property("ph") * zoom - edge)) < 1, py2


def QTest_click(at):  # noqa: N802
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    QTest.mouseClick(app().window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
    pump(0.2)


@test
def the_navigator_shows_the_redacted_picture_only():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    open_video()
    zoom_in()
    nav, _ = navigator()
    copies = [c for c in walk(nav) if c.metaObject().className() == "QQuickShaderEffectSource"]
    items = [c.property("sourceItem") for c in copies]
    pictures = [i for i in items if i is not None and i.metaObject().className() == "QQuickImage"]
    assert len(pictures) == 1
    source = pictures[0].property("source").toString()
    assert source == app().workspace.mainFrame.property("url"), source  # the picture on screen: redacted
    assert "reveal" not in source


def timeline_at(fx=0.5):
    """The timeline and a scene point over its ruler, fx of the way along the track."""
    from PySide6.QtCore import QObject, QPointF

    tl = app().window.findChild(QObject, "timeline")
    x = tl.property("trackX") + tl.property("trackW") * fx
    return tl, tl.mapToScene(QPointF(x, 52 + 13)).toPoint()  # under the transport (52 px), over the ruler


def frame_under(tl, at):
    return tl.property("tStart") + (tl.mapFromScene(at).x() - tl.property("trackX")) / tl.property(
        "trackW"
    ) * tl.property("span")


@test
def a_pinch_on_the_timeline_zooms_it_around_the_pointer_and_a_sideways_swipe_moves_it():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from PySide6.QtCore import Qt

    open_video()
    tl, at = timeline_at(0.6)
    tl.setProperty("tZoom", 1)
    tl.setProperty("tStart", 0)
    f0 = frame_under(tl, at)
    # Windows: a trackpad pinch comes as Ctrl + wheel
    for _ in range(6):
        wheel(at, angle=(0, 120), mods=Qt.KeyboardModifier.ControlModifier, device=touchpad())
    assert tl.property("tZoom") > 2, tl.property("tZoom")
    assert abs(frame_under(tl, at) - f0) < 0.5, (f0, frame_under(tl, at))  # the frame under the fingers stays
    # a sideways swipe: the lanes follow the fingers (to the left: later frames come on)
    s0 = tl.property("tStart")
    wheel(at, angle=(-60, 0), device=touchpad())
    assert tl.property("tStart") > s0, (s0, tl.property("tStart"))
    # a plain mouse wheel over the lanes never moves or zooms the time
    z1, s1 = tl.property("tZoom"), tl.property("tStart")
    wheel(at, angle=(0, -120))
    assert (tl.property("tZoom"), tl.property("tStart")) == (z1, s1)
    # Shift + wheel moves it
    wheel(at, angle=(0, -120), mods=Qt.KeyboardModifier.ShiftModifier)
    assert tl.property("tStart") != s1
    tl.setProperty("tZoom", 1)
    tl.setProperty("tStart", 0)


@test
def a_click_on_the_ruler_still_moves_the_playhead_under_the_gesture_layers():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    a = open_video()
    tl, at = timeline_at(0.75)
    tl.setProperty("tZoom", 1)
    tl.setProperty("tStart", 0)
    pump(0.2)
    QTest.mouseClick(a.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
    pump(0.3)
    want = round(frame_under(tl, at))
    assert abs(a.workspace.frameIndex - want) <= 1, (a.workspace.frameIndex, want)


@test
def at_full_length_the_timeline_does_not_move_and_its_ruler_is_unchanged():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    open_video()
    tl, at = timeline_at(0.5)
    tl.setProperty("tZoom", 1)
    tl.setProperty("tStart", 0)
    wheel(at, angle=(-240, 0), device=touchpad())
    assert tl.property("tStart") == 0
    total = tl.property("total")
    assert abs(tl.property("span") - (total - 1)) < 1e-9


@test
def the_navigation_settings_change_what_the_wheel_and_the_trackpad_do():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    a = open_video()
    s = a.studio
    try:
        # Mouse wheel: Scroll -> the picture moves up / down, no zoom
        s.setPref("wheel_mouse", "scroll")
        cv = zoom_in()
        at = empty_point(cv)
        z0, x0, y0 = view()
        wheel(at, angle=(0, -120))
        z1, x1, y1 = view()
        assert z1 == z0 and x1 == x0 and y1 < y0, ((z0, x0, y0), (z1, x1, y1))
        # Trackpad swipe: Zoom
        s.setPref("wheel_trackpad", "zoom")
        wheel(at, angle=(0, 40), device=touchpad())
        assert view()[0] > z1
        # Reverse the swipe direction
        s.setPref("wheel_trackpad", "pan")
        s.setPref("pan_invert", True)
        cv = zoom_in()
        _, x2, y2 = view()
        wheel(at, angle=(-24, -12), device=touchpad())
        _, x3, y3 = view()
        assert x3 > x2 and y3 > y2, ((x2, y2), (x3, y3))
    finally:
        for key in ("wheel_mouse", "wheel_trackpad", "pan_invert"):
            s.setPref(key, None)
    pump(0.1)
    cv = zoom_in()
    z0 = view()[0]
    wheel(empty_point(cv), angle=(0, 120))
    assert view()[0] > z0  # back to the defaults: the wheel zooms


@test
def face_outlines_are_cut_off_at_the_edge_of_the_picture_area():
    """Panned so a face is wholly left of the canvas: its outline (curve renderer) was drawn over the tool strip and
    MEDIA (an outline crossing the edge was cut off; one wholly outside was not, and not even where the face is)."""

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return
    from PySide6.QtCore import QPointF

    a = open_video()
    w = a.workspace
    cv = zoom_in(1.5)
    w.seek(60, False)
    pump(0.5)
    zoom = view()[0]
    face = max(w.overlay, key=lambda o: o["rx"])
    left = cv.mapToScene(QPointF(0, 0))

    def reds_left_of_the_canvas():
        """Outline-red pixels in the whole window left of the canvas (tool strip, MEDIA, HISTORY)."""
        pump(0.5)
        image = a.window.grabWindow()
        dpr = image.devicePixelRatio()
        n = 0
        for x in range(0, int((left.x() - 1) * dpr), 2):
            for y in range(0, image.height(), 2):
                c = image.pixelColor(x, y)
                n += c.red() > 150 and c.green() < 60 and c.blue() < 60
        return n

    # The stray outline shows only in some frames (seen in tools/shoot.py navigation, picture 61), so the pixels are
    # checked where they can be, and the cause is checked always: every outline is inside a layer that has the
    # canvas's size and position (a layer cuts what the curve renderer draws; a clip alone does not)
    ovals = [c for c in walk(cv) if c.metaObject().className().startswith("FaceOval")]
    assert ovals, "no face outline on the picture"
    for oval in ovals:
        up, layered = oval.parentItem(), None
        while up is not None and up is not cv:
            if up.property("layered") is True:
                layered = up
            up = up.parentItem()
        assert layered is not None, "a face outline is not inside a layer"
        corner = layered.mapToItem(cv, QPointF(0, 0))
        assert (corner.x(), corner.y(), layered.width(), layered.height()) == (0, 0, cv.width(), cv.height())
    cv.setProperty("animateView", False)
    try:
        # the reference: the face in the middle of the canvas (the red marks of the panels themselves)
        cv.setProperty("panX", cv.width() / 2 - face["cx"] * zoom)
        cv.setProperty("panY", cv.height() / 2 - face["cy"] * zoom)
        reference = reds_left_of_the_canvas()
        # the face wholly left of the canvas
        cv.setProperty("panX", -(face["cx"] + face["rx"]) * zoom - 3)
        outside = reds_left_of_the_canvas()
        assert outside <= reference, f"{outside - reference} red outline pixels over the panels"
    finally:
        cv.setProperty("animateView", True)


@test
def the_keyboard_moves_and_zooms_the_picture():
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    a = open_video()
    cv = zoom_in()
    QTest.mouseClick(a.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, empty_point(cv))
    pump(0.2)
    assert cv.hasActiveFocus()
    frame = a.workspace.frameIndex
    step = float(cv.property("keyStep"))
    z0, x0, y0 = view()
    QTest.keyClick(a.window, Qt.Key.Key_Right, Qt.KeyboardModifier.AltModifier)
    pump(0.1)
    assert view() == (z0, x0 - step, y0), (view(), (z0, x0, y0))  # look right: the picture moves left
    QTest.keyClick(a.window, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier)
    pump(0.1)
    assert view() == (z0, x0 - step, y0 - 4 * step), view()
    assert a.workspace.frameIndex == frame  # Alt + arrows are not the frame steps
    QTest.keyClick(a.window, Qt.Key.Key_Plus)
    pump(0.1)
    assert abs(view()[0] - z0 * 1.25) < 1e-6
    QTest.keyClick(a.window, Qt.Key.Key_Minus)
    pump(0.1)
    assert abs(view()[0] - z0) < 1e-6
    QTest.keyClick(a.window, Qt.Key.Key_1)
    pump(0.1)
    assert abs(view()[0] - 1.0) < 1e-6
    QTest.keyClick(a.window, Qt.Key.Key_0)
    pump(0.1)
    assert abs(view()[0] - float(cv.property("fitZoom"))) < 1e-6 and cv.property("userZoomed") is False


if __name__ == "__main__":
    only = [w.lower() for w in sys.argv[1:]]
    chosen = [t for t in tests if not only or any(w in t.__name__ for w in only)]
    failed = 0
    for fn in chosen:
        started = time.time()
        try:
            fn()
            print(f"PASS {fn.__name__} ({time.time() - started:.1f} s)", flush=True)
        except Exception:
            failed += 1
            print(f"FAIL {fn.__name__}", flush=True)
            traceback.print_exc()
    print()
    print(f"{len(chosen) - failed} of {len(chosen)} passed")
    sys.stdout.flush()
    hard_exit(1 if failed else 0)
