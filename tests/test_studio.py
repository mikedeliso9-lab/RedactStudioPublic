"""Tests for the Qt interface's privacy rules and the core.py hooks it uses. Synthetic pictures only.

Run:  .venv\\Scripts\\python tests/test_studio.py
"""

import os
import platform
import sys
import tempfile
import threading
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
DATA = tempfile.mkdtemp(prefix="rs_test_")
os.environ["REDACTSTUDIO_DATA"] = DATA  # never the user's real folders

import cv2  # noqa: E402
import numpy as np  # noqa: E402

import core  # noqa: E402

tests = []


def test(fn):
    tests.append(fn)
    return fn


def synthetic_photo(path, with_exif=True):
    from PIL import Image

    img = np.zeros((300, 400, 3), np.uint8)
    cv2.circle(img, (200, 150), 80, (120, 160, 210), -1)
    pil = Image.fromarray(img[..., ::-1])
    if with_exif:
        exif = Image.Exif()
        exif[0x010F] = "FakeCam"
        exif[0x0132] = "2026:01:02 03:04:05"
        exif[0x8825] = {1: "N", 2: (52.0, 22.0, 11.0)}
        pil.save(path, quality=95, exif=exif.tobytes())
    else:
        cv2.imwrite(str(path), img)


# ---------- core.py hooks ----------


@test
def the_check_after_saving_finds_hidden_data():
    d = Path(tempfile.mkdtemp())
    dirty, clean = d / "a.jpg", d / "b.jpg"
    synthetic_photo(dirty)
    synthetic_photo(clean, with_exif=False)
    passed, findings = core.check_saved(dirty)
    assert not passed and any("GPS" in f for f in findings), findings
    assert core.check_saved(clean) == (True, [])
    assert core.check_saved(d / "missing.jpg")[0] is False


@test
def a_saved_photo_passes_the_check_and_reports_its_name():
    d = Path(tempfile.mkdtemp())
    src = d / "in.jpg"
    synthetic_photo(src)
    s = core.Settings()
    report = {}
    core.process_image(
        src, d, core.make_detector(s), s, {"on": [], "off": [], "manual": [[150, 80, 100, 140]]}, None, report
    )
    assert report["faces"] == 1 and Path(report["path"]).exists()
    assert core.check_saved(report["path"]) == (True, [])
    assert core.metadata_found(src)  # the original is untouched


@test
def video_tags_are_read_in_plain_words():
    if core.find_ffmpeg() is None:
        print("   (skipped: no ffmpeg)")
        return
    import subprocess

    d = Path(tempfile.mkdtemp())
    raw, tagged = d / "raw.avi", d / "tagged.mp4"
    w = cv2.VideoWriter(str(raw), cv2.VideoWriter.fourcc(*"MJPG"), 10, (160, 120))
    for i in range(10):
        w.write(np.full((120, 160, 3), i * 20, np.uint8))
    w.release()
    subprocess.run(
        [
            cast(str, core.find_ffmpeg()),
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(raw),
            "-c:v",
            "libx264",
            "-metadata",
            "location=+52.3+004.9/",
            "-metadata",
            "creation_time=2026-01-02T03:04:05Z",
            "-metadata",
            "make=FakeCam",
            "-movflags",
            "use_metadata_tags",
            str(tagged),
        ],
        check=True,
    )
    found = core.video_metadata_found(tagged)
    assert found is not None
    assert "GPS location" in found and "date" in found and "device make" in found, found
    clean = d / "clean.mp4"
    assert core.clean_video(tagged, clean, lambda m: None)
    assert core.video_metadata_found(clean) == [], core.video_metadata_found(clean)
    assert core.check_saved(clean) == (True, [])


@test
def pause_waits_and_cancel_stops():
    from studio.jobs import PauseStop

    stop = PauseStop()
    assert stop.is_set() is False
    stop.pause()
    result = {}
    t = threading.Thread(target=lambda: result.setdefault("v", stop.is_set()))
    t.start()
    time.sleep(0.3)
    assert "v" not in result  # waiting while paused
    stop.resume()
    t.join(2)
    assert result["v"] is False
    stop.pause()
    stop.cancel()
    assert stop.is_set() is True  # a cancel ends a pause at once


# ---------- privacy in the Qt app ----------

APP = {}


def app() -> Any:  # PySide6 objects are found by name; their properties are not visible to pyright
    if "app" not in APP:
        from studio.app import App

        APP["app"] = App(["test"])
        # A returning user: the first-run tutorial is not opened over the tests (its own test is below)
        APP["app"].studio.setPref("tutorial_seen", True)
        APP["app"].studio.setPref("advanced", True)
    return APP["app"]


@test
def screen_capture_protection_is_off_by_default_and_can_be_turned_on():
    from studio import privacy

    a = app()
    assert privacy.DEV is False
    assert a.studio.capture_wanted() is False
    assert a.studio.captureBlock() is False
    a.studio.setCaptureBlock(True)
    assert a.studio.capture_wanted() is True and a.studio.captureBlock() is True
    a.studio.setCaptureBlock(False)
    assert a.studio.capture_wanted() is False


@test
def qml_cannot_load_anything_from_the_internet():
    from PySide6.QtCore import QCoreApplication, QUrl
    from PySide6.QtQml import QQmlComponent

    a = app()
    c = QQmlComponent(a.engine)
    c.setData(b'import QtQuick; Image { source: "https://example.com/picture.png" }', QUrl())
    item = c.create()
    for _ in range(20):
        QCoreApplication.processEvents()
        time.sleep(0.01)
    interceptor, factory = a.locks
    assert any("example.com" in u for u in interceptor.blocked), interceptor.blocked
    assert item.property("progress") == 0  # nothing was loaded


@test
def the_network_manager_refuses_every_request():
    from PySide6.QtCore import QCoreApplication, QUrl
    from PySide6.QtNetwork import QNetworkReply, QNetworkRequest

    from studio.privacy import NoNetwork

    app()
    manager = NoNetwork()
    reply = manager.get(QNetworkRequest(QUrl("https://example.com/")))
    for _ in range(50):
        QCoreApplication.processEvents()
        if reply.isFinished():
            break
        time.sleep(0.01)
    assert reply.isFinished() and reply.error() != QNetworkReply.NetworkError.NoError
    assert manager.refused == 1


@test
def no_disk_caches_and_a_local_data_folder_for_tests():
    from studio import paths

    app()
    assert os.environ["QT_DISABLE_SHADER_DISK_CACHE"] == "1" and os.environ["QML_DISABLE_DISK_CACHE"] == "1"
    assert str(paths.LIBRARY).startswith(DATA)


@test
def no_qml_id_shares_a_name_with_a_built_in_property():
    """Inside a delegate an object's OWN property wins over an id of the same name, silently: the right panel's id
    `right` was the tab's anchor line there, so TRANSCRIPT and TEXT STYLE could not be clicked. No id may be the
    name of a property of Qt's common types."""
    import re

    from PySide6.QtQml import QQmlComponent, QQmlEngine

    app()
    engine = QQmlEngine()
    names = set()
    for t in ("Item", "Rectangle", "Text", "TextInput", "TextEdit", "MouseArea", "Flickable", "ListView", "Image",
              "Row", "Column", "Flow", "Repeater", "Loader", "FocusScope", "Canvas", "Shortcut", "DropArea",
              "C.Popup", "C.Control", "C.Menu", "C.MenuItem", "C.ToolTip", "C.ScrollView", "C.TextField",
              "C.ComboBox", "C.Slider", "C.ItemDelegate", "Window", "C.AbstractButton", "C.Button", "C.CheckBox",
              "C.Switch", "C.GroupBox", "C.Label", "C.Frame", "C.Pane", "C.Dialog", "C.TabButton"):  # fmt: skip
        c = QQmlComponent(engine)
        c.setData(f"import QtQuick\nimport QtQuick.Window\nimport QtQuick.Controls.Basic as C\n{t} {{}}\n".encode(), "")
        o = c.create()
        assert o is not None, (t, [e.toString() for e in c.errors()])
        mo = o.metaObject()
        names |= {cast(str, mo.property(i).name()) for i in range(mo.propertyCount())}
    assert {"right", "left", "palette", "popup", "drag"} <= names
    bad = []
    for f in (ROOT / "studio" / "qml").rglob("*.qml"):
        for m in re.finditer(r"(?:^|[{;])\s*id:\s*(\w+)\s*(?:;|}|$)", f.read_text(encoding="utf-8"), re.M):
            if m.group(1) in names:
                bad.append(f"{f.name}: id {m.group(1)}")
    assert not bad, bad


@test
def the_right_panel_tabs_switch_with_real_clicks():
    from PySide6.QtCore import QCoreApplication, QMetaObject, QObject, QPoint, QPointF, Qt
    from PySide6.QtTest import QTest

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        print("   SKIP: needs ffmpeg")
        return
    a = app()
    video = Path(tempfile.mkdtemp()) / "walk.mp4"
    sys.path.insert(0, str(ROOT / "tools"))
    import make_test_media

    make_test_media.make_video(video, w=640, h=360, seconds=2)
    a.studio.openUrls([video.as_uri()])
    deadline = time.time() + 20
    while time.time() < deadline and not (a.workspace.loaded and a.workspace.isVideo):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    a.workspace.startAnalysis()  # a video opens on ANALYZE; the tabs are in the workspace after it
    deadline = time.time() + 120
    while time.time() < deadline and a.studio.screen != "workspace":
        QCoreApplication.processEvents()
        time.sleep(0.02)
    for _ in range(2):  # the panels take their places; "What's new" (opened on a timer) would catch the clicks
        settle = time.time() + 0.8
        while time.time() < settle:
            QCoreApplication.processEvents()
            time.sleep(0.02)
        QMetaObject.invokeMethod(cast(QObject, a.window.findChild(QObject, "whatsNew")), "close")
    right = a.window.findChild(QObject, "rightPanel")
    assert right is not None and a.workspace.isVideo
    w = right.property("width")
    try:
        for n in (1, 2, 0):  # TRANSCRIPT, TEXT STYLE, PROPERTIES
            p = right.mapToScene(QPointF(w * (n + 0.5) / 3, 18)).toPoint()
            QTest.mouseClick(a.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(p.x(), p.y()))
            for _ in range(10):
                QCoreApplication.processEvents()
            assert right.property("tab") == n and right.property("current") == n, (n, right.property("tab"))

        # the tab names never overlap, even in the narrowest panel
        def walk(it):
            yield it
            for c in it.childItems():
                yield from walk(c)

        names = [  # the tabs' own labels (their parent is the tab: it has "on")
            c
            for c in walk(a.window.contentItem())
            if c.metaObject().className().startswith("Caps")
            and c.property("text") in ("Properties", "Transcript", "Text style")
            and c.parentItem() is not None
            and c.parentItem().property("on") is not None
        ]
        assert len(names) == 3
        for c in names:
            assert c.property("paintedWidth") <= c.width() + 0.5, (c.property("text"), c.property("paintedWidth"))
            assert c.width() <= w / 3, c.width()
    finally:
        a.workspace.closeCurrent()


@test
def the_whole_interface_loads():
    a = app()
    assert a.window is not None
    assert a.studio.screen == "home"
    ids = {c["id"] for c in a.studio.commandList()}
    for needed in ("open", "export", "undo", "redo", "play", "palette", "preview", "reveal", "styleBlur", "coverageUp"):
        assert needed in ids, needed


@test
def the_graphics_card_note_updates_when_the_back_end_changes():
    """Settings > Graphics card: the note counts gpuChanged and shows the new back end (no QML error on the way)."""
    from PySide6.QtCore import QCoreApplication, qInstallMessageHandler

    a = app()

    def walk(it):
        yield it
        for c in it.childItems():
            yield from walk(c)

    def find():
        for c in walk(a.window.contentItem()):
            if c.metaObject().className().startswith("Note") and c.property("changes") is not None:
                return c
        return None

    errors = []
    old = qInstallMessageHandler(lambda mode, ctx, msg: errors.append(msg))
    try:
        a.studio.go("settings")
        note, deadline = None, time.time() + 10
        while note is None and time.time() < deadline:
            QCoreApplication.processEvents()
            note = find()
            time.sleep(0.02)
        assert note is not None, "the Graphics card note is not on the Settings screen"
        before = note.property("changes")
        a.studio.gpuChanged.emit()
        QCoreApplication.processEvents()
        assert note.property("changes") == before + 1
        assert not [e for e in errors if "SettingsScreen" in e], errors
    finally:
        qInstallMessageHandler(old)
        a.studio.go("home")


@test
def a_photo_opens_and_reveal_never_reaches_the_hidden_view():
    from PySide6.QtCore import QCoreApplication

    a = app()
    d = Path(tempfile.mkdtemp())
    src = d / "p.jpg"
    synthetic_photo(src)
    a.workspace.openFiles([str(src)])
    deadline = time.time() + 15
    while time.time() < deadline and not a.workspace.loaded:
        QCoreApplication.processEvents()
        time.sleep(0.02)
    assert a.workspace.loaded
    a.workspace.revealStart()
    assert a.workspace.revealing and a.workspace.reveal_view.url != ""
    a.workspace.revealEnd()
    assert not a.workspace.revealing and a.workspace.reveal_view.url == ""  # gone at once
    assert a.workspace.reveal_view.image is None
    # Never left on: another screen, Simple / Advanced (any setting), held button let go off the button
    advanced = a.studio.advanced
    for change in (lambda: a.studio.go("settings"), lambda: a.studio.setAdvanced(not advanced)):
        a.studio.go("workspace")
        QCoreApplication.processEvents()
        a.workspace.revealStart()
        assert a.workspace.revealing
        change()
        QCoreApplication.processEvents()
        assert not a.workspace.revealing and a.workspace.reveal_view.image is None
    a.studio.setAdvanced(advanced)
    a.studio.go("workspace")
    QCoreApplication.processEvents()


@test
def the_hardened_switch_in_the_editor_is_one_history_step_and_reaches_the_engine():
    from studio.workspace import to_core

    a = app()
    w = a.workspace
    from PySide6.QtCore import QCoreApplication

    assert w.loaded, "needs the photo from the test before"
    deadline = time.time() + 10
    while time.time() < deadline and not w.history:  # "Opened ..." is added on the UI thread after loading
        QCoreApplication.processEvents()
        time.sleep(0.02)
    was = w.hardened
    w.setValue("hardened", not was)
    assert w.hardened is (not was)
    assert w.history[0]["label"] == "Hardened " + ("off" if was else "on")
    assert to_core(w.doc.s, a.studio.prefs).hardened is (not was)
    assert a.studio.prefs["hardened"] is (not was)  # also the default for the next file
    w.undo()
    assert w.hardened is was
    w.setValue("hardened", True)


@test
def a_dropped_web_link_opens_nothing_and_says_why():
    """A web link has no local file: it must never become Path(""), the app's own folder (every file in it opened)."""
    a = app()
    here = Path(tempfile.mkdtemp())
    synthetic_photo(here / "in_the_folder.jpg")
    opened, said = [], []
    a.studio.openRequested.connect(opened.append)
    a.studio.queueRequested.connect(opened.append)
    real_say = a.studio.say
    a.studio.say = said.append
    old = os.getcwd()
    os.chdir(here)
    try:
        a.studio.openUrls(["https://example.invalid/in_the_folder.jpg"])
    finally:
        os.chdir(old)
        a.studio.say = real_say
        a.studio.openRequested.disconnect(opened.append)
        a.studio.queueRequested.disconnect(opened.append)
    assert opened == [], opened
    assert said and "web links" in said[0], said


@test
def find_more_faces_searches_a_photo_again_also_on_undo():
    from PySide6.QtCore import QCoreApplication

    a = app()
    w = a.workspace
    assert w.loaded, "needs the photo from the tests before"
    d = w.doc
    searched = []
    real = w._load
    w._load = lambda doc: (searched.append(doc.preset_faces), real(doc))

    def wait_loaded():
        deadline = time.time() + 20
        while time.time() < deadline and not (d.loaded and not w.busy):
            QCoreApplication.processEvents()
            time.sleep(0.02)
        assert d.loaded

    try:
        d.preset_faces = np.zeros((0, 15), np.float32)  # as a project's stored faces: they give way to the search
        was = bool(d.s["thorough"])
        w.setValue("thorough", not was)
        assert searched == [None], searched  # searched again, without the stored faces
        wait_loaded()
        w.undo()
        assert bool(d.s["thorough"]) is was and len(searched) == 2, searched
        wait_loaded()
    finally:
        w._load = real


@test
def an_older_search_of_a_photo_never_writes_over_a_newer_one():
    from PySide6.QtCore import QCoreApplication

    a = app()
    w = a.workspace
    d = w.doc
    assert d is not None and not d.video and d.loaded, "needs the photo from the tests before"
    mark = object()
    d.faces, d.loaded = mark, False
    w._load(d)  # its search runs on a thread ...
    d.load_seq += 1  # ... and a newer load of the file has started meanwhile
    deadline = time.time() + 5
    while time.time() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.02)
    assert d.faces is mark and not d.loaded  # the older search wrote nothing, not even "loaded"
    w._load(d)  # the newest one writes, and ends the busy card
    deadline = time.time() + 20
    while time.time() < deadline and (d.faces is mark or w.busy):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    assert d.faces is not mark and d.loaded and not w.busy


@test
def an_older_search_that_fails_never_closes_the_photo():
    from PySide6.QtCore import QCoreApplication

    import core

    a = app()
    w = a.workspace
    d = w.doc
    assert d is not None and not d.video and d.loaded, "needs the photo from the tests before"
    real = core.load_photo

    def broken(path):
        time.sleep(0.5)
        raise OSError("could not read")

    core.load_photo = broken
    try:
        w._load(d)  # this load fails, half a second from now ...
        d.load_seq += 1  # ... but a newer load of the file has started meanwhile
        deadline = time.time() + 2
        while time.time() < deadline:
            QCoreApplication.processEvents()
            time.sleep(0.02)
    finally:
        core.load_photo = real
    assert w.doc is d and d.error is None  # still open, and no error left behind for later loads
    w._load(d)
    deadline = time.time() + 20
    while time.time() < deadline and (not d.loaded or w.busy):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    assert w.doc is d and d.loaded and not w.busy


@test
def a_second_start_hands_its_files_to_the_open_window():
    """Two real processes: the first RedactStudio stays open; a second start with one file, then a third with two,
    must hand them over and exit, and the first must open one in the workspace and queue the two."""
    import json
    import subprocess

    d = Path(tempfile.mkdtemp())
    one, two, three = d / "a.jpg", d / "b.jpg", d / "c.png"
    for f in (one, two, three):
        synthetic_photo(f, with_exif=False)
    data = Path(tempfile.mkdtemp())
    (data / "settings.json").write_text(json.dumps({"advanced": True}), encoding="utf-8")  # (several files: the queue)
    state = d / "state.json"
    env = dict(
        os.environ,
        REDACTSTUDIO_DEV="1",
        REDACTSTUDIO_DATA=str(data),
        REDACTSTUDIO_SHOT=str(d / "shot.png"),
        REDACTSTUDIO_SHOT_MS="14000",
        REDACTSTUDIO_STATE=str(state),
    )
    env.pop("QT_QPA_PLATFORM", None)
    first = subprocess.Popen([sys.executable, str(ROOT / "main.py")], env=env, cwd=ROOT)
    time.sleep(6)
    started = time.time()
    second = subprocess.run([sys.executable, str(ROOT / "main.py"), str(one)], env=env, cwd=ROOT, timeout=60)
    assert second.returncode == 0 and time.time() - started < 15, "the second start did not hand over and exit"
    time.sleep(2)
    third = subprocess.run([sys.executable, str(ROOT / "main.py"), str(two), str(three)], env=env, cwd=ROOT, timeout=60)
    assert third.returncode == 0
    first.wait(timeout=60)
    got = json.loads(state.read_text())
    assert got["docs"] == ["a.jpg"], got
    assert sorted(got["queue"]) == ["b.jpg", "c.png"], got


@test
def files_handed_over_close_together_are_one_batch():
    from PySide6.QtCore import QCoreApplication

    from studio.instance import Burst

    app()

    def run(steps, quiet=300, longest=900, wait=1.5):
        b, got = Burst(quiet, longest), []
        b.ready.connect(lambda files: got.append(list(files)))
        start = time.time()
        for at, files in steps:
            while time.time() - start < at:
                QCoreApplication.processEvents()
                time.sleep(0.01)
            b.add(files)
        while time.time() - start < wait:
            QCoreApplication.processEvents()
            time.sleep(0.01)
        return got

    assert run([(0, ["a"])]) == [["a"]]  # one file: on its own
    assert run([(0, ["a"]), (0.1, ["b"]), (0.2, ["c"])]) == [["a", "b", "c"]]  # a burst: together, once
    assert run([(0, ["a"]), (0.6, ["b"])]) == [["a"], ["b"]]  # far apart: separate
    assert run([(0, ["a"]), (0.25, ["b"]), (0.5, ["c"]), (0.75, ["d"]), (1.0, ["e"])], wait=2.0) == [
        ["a", "b", "c", "d"],
        ["e"],
    ]  # never waits past the longest time
    assert run([(0, [])]) == [[]]  # no files: bring forward at once


@test
def a_right_click_on_three_files_queues_all_three_even_when_closed():
    """Explorer starts one RedactStudio per selected file, all at once and with none open yet: one becomes the window,
    the others hand over, and all three files go to the export queue together."""
    import json
    import subprocess

    d = Path(tempfile.mkdtemp())
    files = [d / "a.jpg", d / "b.jpg", d / "c.png"]
    for f in files:
        synthetic_photo(f, with_exif=False)
    data = Path(tempfile.mkdtemp())
    (data / "settings.json").write_text(json.dumps({"advanced": True}), encoding="utf-8")  # (several files: the queue)
    states = [d / f"state{n}.json" for n in range(3)]
    procs = []
    for n, f in enumerate(files):
        env = dict(
            os.environ,
            REDACTSTUDIO_DEV="1",
            REDACTSTUDIO_DATA=str(data),
            REDACTSTUDIO_SHOT=str(d / "shot.png"),
            REDACTSTUDIO_SHOT_MS="12000",
            REDACTSTUDIO_STATE=str(states[n]),
        )
        env.pop("QT_QPA_PLATFORM", None)
        procs.append(subprocess.Popen([sys.executable, str(ROOT / "main.py"), str(f)], env=env, cwd=ROOT))
    for p in procs:
        assert p.wait(timeout=90) == 0
    written = [json.loads(s.read_text()) for s in states if s.exists()]
    assert len(written) == 1, f"{len(written)} windows opened"  # only one RedactStudio stayed open
    got = written[0]
    assert got["docs"] == [] and sorted(got["queue"]) == ["a.jpg", "b.jpg", "c.png"], got


@test
def the_hand_over_channel_is_local_and_per_user():
    from studio import instance

    name = instance.channel_name()
    assert name.startswith("RedactStudio-") and os.environ.get("USERNAME", "@@") not in name
    os.environ["REDACTSTUDIO_DATA"] = DATA + "x"
    assert instance.channel_name() != name  # a test data folder never reaches a real RedactStudio
    os.environ["REDACTSTUDIO_DATA"] = DATA
    from PySide6.QtNetwork import QLocalServer

    listener = instance.Listener("rs-test-channel")
    assert listener.server.socketOptions() & QLocalServer.SocketOption.UserAccessOption
    # Only existing files by their full path come through; anything odd in the message is dropped
    real = Path(tempfile.mkdtemp()) / "photo.jpg"
    real.write_bytes(b"x")
    sent = [str(real), "photo.jpg", str(real.parent), str(real) + ".gone", "a\x00b", 7, None, {"x": 1}]
    assert instance.local_files(sent) == [str(real.resolve())]
    assert instance.local_files("C:\\x.jpg") == [] and instance.local_files({"files": 1}) == []
    assert len(instance.local_files([str(real)] * (instance.MAX_FILES + 5))) == instance.MAX_FILES


@test
def the_window_comes_back_only_where_a_screen_is():
    from PySide6.QtCore import QRect

    from studio.remember import safe_geometry

    screen = [QRect(0, 0, 1920, 1040)]
    assert safe_geometry((100, 80, 1200, 800), screen) == (100, 80, 1200, 800)  # still visible: as it was
    # Saved on a second monitor that is gone: centred on the screen that is left
    assert safe_geometry((2500, 100, 1200, 800), screen) == (360, 120, 1200, 800)
    # Hardly visible (a sliver at the edge): centred too
    assert safe_geometry((1850, 1000, 1200, 800), screen) == (360, 120, 1200, 800)
    # Bigger than the screen now (lower resolution): shrunk to fit
    assert safe_geometry((3000, 0, 2560, 1400), screen) == (0, 0, 1920, 1040)
    assert safe_geometry(None, screen) == (240, 70, 1440, 900)
    two = [QRect(0, 0, 1920, 1040), QRect(1920, 0, 2560, 1400)]
    assert safe_geometry((2500, 100, 1200, 800), two) == (2500, 100, 1200, 800)  # the second monitor is there


@test
def installed_copies_save_to_pictures_and_videos_and_the_unzipped_copy_is_unchanged():
    from studio import paths

    pictures, videos = paths.known_folder("pictures"), paths.known_folder("videos")
    assert pictures.is_dir() and videos.is_dir() and pictures != videos
    lib = paths.installed_libraries(pictures, videos)
    assert lib == {"photos": pictures / "RedactStudio", "videos": videos / "RedactStudio"}
    # A moved Pictures folder (another drive, OneDrive) is used as it is
    moved = paths.installed_libraries(Path("D:/Moved/My Pics"), Path("E:/OneDrive/Vids"))
    assert moved["photos"] == Path("D:/Moved/My Pics/RedactStudio") and moved["videos"] == Path(
        "E:/OneDrive/Vids/RedactStudio"
    )
    old = paths.portable_libraries(Path("C:/App"))
    assert old == {"photos": Path("C:/App/RedactStudio/Photos"), "videos": Path("C:/App/RedactStudio/Videos")}
    # This test run uses the unzipped layout in its own data folder
    assert paths.FOLDERS["photos"] == (
        Path(DATA) / "RedactStudio" / "Photos" / "Input",
        Path(DATA) / "RedactStudio" / "Photos" / "Output",
    )


@test
def only_folders_are_remembered_never_file_names():
    from studio import remember

    d = Path(tempfile.mkdtemp())
    photo = d / "holiday_with_grandma.jpg"
    synthetic_photo(photo, with_exif=False)
    remember.save_folder("photos", photo)
    remember.save_window((10, 20, 1300, 820), True)
    remember.save_panel("left", 300)
    assert remember.last_folder("photos") == d
    assert remember.load_window() == ((10, 20, 1300, 820), True)
    assert remember.panel("left", 240) == 300
    stored = (Path(DATA) / "window.ini").read_text(encoding="utf-8")
    assert "holiday_with_grandma" not in stored and d.name in stored.replace("\\\\", "\\")


@test
def a_missing_file_path_never_stores_its_file_name():
    from studio import remember

    d = Path(tempfile.mkdtemp())
    missing = d / "deleted_holiday_name.jpg"  # not on disk any more
    remember.save_folder("missing_kind_a", missing)
    assert remember.last_folder("missing_kind_a") == d
    remember.save_folder("missing_kind_b", d / "no_such_folder" / "x.mp4")  # nothing is stored for it
    assert remember.last_folder("missing_kind_b") is None
    stored = (Path(DATA) / "window.ini").read_text(encoding="utf-8")
    assert "deleted_holiday_name" not in stored and "no_such_folder" not in stored


class _FakeSocket:
    """Stands in for the QLocalSocket of one connection: feed() is what the other window sends."""

    def __init__(self) -> None:
        self.chunks: list[bytes] = []
        self.written = b""
        self.aborted = False

    def feed(self, data: bytes) -> None:
        self.chunks.append(data)

    def readAll(self) -> bytes:
        data = b"".join(self.chunks)
        self.chunks = []
        return data

    def write(self, data: bytes) -> int:
        self.written += data
        return len(data)

    def flush(self) -> None:
        pass

    def abort(self) -> None:
        self.aborted = True


@test
def hand_over_lines_are_each_handled_once_and_garbage_is_ignored():
    import json

    from studio import instance

    d = Path(tempfile.mkdtemp())
    a, b = d / "a.jpg", d / "b.jpg"
    a.write_bytes(b"x")
    b.write_bytes(b"y")
    listener = instance.Listener(name="rs-test-handover-" + str(os.getpid()))
    got: list[list[str]] = []
    listener.filesReceived.connect(lambda files: got.append(list(files)))
    opened: list[str] = []
    listener.openRequested.connect(lambda kind: opened.append(kind))
    msg_a = json.dumps({"files": [str(a)], "open": None}).encode("utf-8") + b"\n"
    msg_b = json.dumps({"files": [str(b)], "open": "videos"}).encode("utf-8") + b"\n"
    sock = _FakeSocket()
    # (a) two messages in one read: each handled once, each answered once
    sock.feed(msg_a + msg_b)
    listener._read(cast(Any, sock))
    assert got == [[str(a.resolve())], [str(b.resolve())]], got
    assert opened == ["videos"], opened
    assert sock.written == b"ok\nok\n", sock.written
    # (a) a message split across two reads: nothing until its end arrives, then exactly one hand-over
    got.clear()
    opened.clear()
    sock.feed(msg_a[:10])
    listener._read(cast(Any, sock))
    assert got == [] and listener.buffers[cast(Any, sock)] == msg_a[:10]
    sock.feed(msg_a[10:])
    listener._read(cast(Any, sock))
    assert got == [[str(a.resolve())]], got
    assert listener.buffers[cast(Any, sock)] == b"", "the handled line is not kept"
    # garbage and non-object lines are ignored (no answer, no hand-over); a dict with bad "files" hands over nothing
    got.clear()
    sock.written = b""
    sock.feed(b'not json at all\n[1, 2, 3]\n"just a string"\n\xff\xfe\n')
    listener._read(cast(Any, sock))
    assert got == [] and sock.written == b"", (got, sock.written)
    sock.feed(
        json.dumps({"files": 5}).encode("utf-8") + b"\n" + json.dumps({"files": ["relative.jpg", 7]}).encode() + b"\n"
    )
    listener._read(cast(Any, sock))
    assert got == [[], []] and sock.written == b"ok\nok\n", (got, sock.written)
    # a connection that sends more than the limit without a finished message is dropped
    sock = _FakeSocket()
    sock.feed(b"x" * (instance.MAX_MESSAGE + 1))
    listener._read(cast(Any, sock))
    assert sock.aborted and sock not in listener.buffers


@test
def settings_are_saved_whole_in_utf8_and_a_damaged_file_is_not_wiped() -> None:
    import json

    from studio import paths

    scratch = Path(tempfile.mkdtemp())
    real = paths.SETTINGS_FILE
    paths.SETTINGS_FILE = scratch / "settings.json"
    paths._known = None
    try:
        paths.save_prefs({"style": "blur"})
        paths.save_prefs({"name": "Zoë", "style": "solid"})
        text = (scratch / "settings.json").read_bytes().decode("utf-8")  # must be valid UTF-8
        assert json.loads(text) == {"style": "solid", "name": "Zoë"}, text
        assert sorted(p.name for p in scratch.iterdir()) == ["settings.json"], "no temp file left behind"
        # a settings file that is not a JSON object loads as the defaults and is not overwritten by reading it
        (scratch / "settings.json").write_text("[1, 2]", encoding="utf-8")
        paths._known = None
        assert paths.load_prefs() == {}
        assert (scratch / "settings.json").read_text(encoding="utf-8") == "[1, 2]"
        paths.save_prefs({"style": "pixelate"})
        assert json.loads((scratch / "settings.json").read_text(encoding="utf-8")) == {"style": "pixelate"}
        # when the file can't be read right now, the settings this run knows are kept, never an empty file
        paths._known = {"style": "blur", "kept": True}
        original = paths._read_prefs
        paths._read_prefs = lambda: None
        try:
            paths.save_prefs({"style": "solid"})
            assert json.loads((scratch / "settings.json").read_text(encoding="utf-8")) == {
                "style": "solid",
                "kept": True,
            }
            paths._known = None
            before = (scratch / "settings.json").read_bytes()
            paths.save_prefs({"style": "blur"})  # nothing known: nothing is written
            assert (scratch / "settings.json").read_bytes() == before
        finally:
            paths._read_prefs = original
    finally:
        paths.SETTINGS_FILE = real
        paths._known = None


@test
def crash_details_never_show_paths_file_names_or_the_user_name():
    from studio.crash import scrub

    user = os.environ.get("USERNAME") or "someone"
    samples = [
        "could not read C:\\Users\\" + user + "\\Pictures\\holiday with grandma.jpg",
        "opening file:///C:/Users/" + user + "/Pictures/holiday with grandma.jpg (twice)",
        'File "C:\\Users\\' + user + '\\AppData\\Local\\Programs\\Python\\lib\\threading.py", line 10',
        "\\\\fileserver\\family\\2026\\beach day.mp4 is gone",
        "/c/Users/" + user + "/Videos/party night.mov",
        "the file grandma_birthday.webp was skipped",
        "user " + user.upper() + " at " + user.lower(),
        "saved on " + platform.node() + " by grandma.smith@example.org",
        "//fileserver/family/beach day.mp4 and file://fileserver/family/party.png",
        "autosave of holiday.redact failed (grandma.rsrec, holiday.srt)",
    ]
    for text in samples:
        out = scrub(text)
        for word in [w for w in user.split() if len(w) >= 3] + [
            "grandma",
            "holiday",
            "beach",
            "party",
            "fileserver",
            "Pictures",
            "Videos",
            "example.org",
            platform.node(),
        ]:
            assert word.lower() not in out.lower(), (text, out)
    own = 'File "' + str(ROOT / "studio" / "workspace.py") + '", line 3'
    assert scrub(own).startswith('File "<app>') and "workspace.py" in scrub(own), scrub(own)


@test
def unsupported_and_damaged_files_get_specific_calm_messages():
    from studio.messages import damaged, why_not

    d = Path(tempfile.mkdtemp())
    cases = {
        "a.gif": "GIF",
        "b.cr2": "camera RAW",
        "c.webm": "Convert it to MP4",
        "e.xyz": "RedactStudio opens photos",
        "f.jpg": "empty",
    }
    for name, expected in cases.items():
        (d / name).write_bytes(b"" if name == "f.jpg" else b"x")
        assert expected in cast(str, why_not(d / name)), (name, why_not(d / name))
    (d / "g.jpg").write_bytes(b"not a picture")
    assert why_not(d / "g.jpg") is None and "may be damaged" in damaged(d / "g.jpg")
    assert "isn't there any more" in cast(str, why_not(d / "gone.mp4"))
    for text in [why_not(d / n) for n in cases] + [damaged(d / "g.jpg"), damaged(d / "v.mp4")]:
        for technical in ("Error", "Exception", "Traceback", "errno", "None", "cv2", "codec"):
            assert technical not in text, (technical, text)


def tab_walk(window, presses=80):
    """Press Tab many times; returns the controls that got focus, in order (class and text / name)."""
    from PySide6.QtCore import QCoreApplication, QEvent, Qt
    from PySide6.QtGui import QKeyEvent

    seen = []
    for _ in range(presses):
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QCoreApplication.sendEvent(window, QKeyEvent(kind, Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier))
        QCoreApplication.processEvents()
        item = window.activeFocusItem()
        if item is None:
            seen.append("(nothing)")
            continue
        label = ""
        for prop in ("text", "name", "label", "tip", "menuName", "title"):
            value = item.property(prop)
            if isinstance(value, str) and value:
                label = value
                break
        seen.append(f"{item.metaObject().className().split('_QML')[0]}:{label}")
    return seen


def press(window, key, modifiers=None):
    from PySide6.QtCore import QCoreApplication, QEvent, Qt
    from PySide6.QtGui import QKeyEvent

    mods = modifiers if modifiers is not None else Qt.KeyboardModifier.NoModifier
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QCoreApplication.sendEvent(window, QKeyEvent(kind, key, mods))
    for _ in range(5):
        QCoreApplication.processEvents()


def focused_face(window):
    item = window.activeFocusItem()
    if item is None or item.property("keyFocused") is None:
        return None
    oval = item.property("oval")
    return oval.toVariant() if hasattr(oval, "toVariant") else oval


@test
def faces_on_the_picture_can_be_chosen_and_switched_with_the_keyboard():
    from PySide6.QtCore import QCoreApplication, Qt

    a = app()
    w = a.workspace
    sys.path.insert(0, str(ROOT / "tools"))
    import make_test_media

    d = Path(tempfile.mkdtemp())
    src = d / "keys.jpg"
    cv2.imwrite(str(src), make_test_media.photo())  # three drawn faces
    w.openFiles([str(src)])
    deadline = time.time() + 20
    while time.time() < deadline and (not w.loaded or w.busy or not w.history or not w.overlay):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    assert len(w.overlay) >= 2, w.overlay
    # "What's new" (shown once, a moment after start) would take the keyboard: close it first
    from PySide6.QtCore import QMetaObject, QObject

    end = time.time() + 1.5
    while time.time() < end:
        QCoreApplication.processEvents()
        time.sleep(0.02)
    QMetaObject.invokeMethod(cast(QObject, a.window.findChild(QObject, "whatsNew")), "close")
    a.window.requestActivate()
    face = None
    for _ in range(80):  # Tab until the picture's first face has the keyboard
        press(a.window, Qt.Key.Key_Tab)
        face = focused_face(a.window)
        if face:
            break
    assert face and face["id"] == w.overlay[0]["id"], face
    press(a.window, Qt.Key.Key_Right)
    second = focused_face(a.window)
    assert second and second["id"] == w.overlay[1]["id"], second
    press(a.window, Qt.Key.Key_Left)
    left = focused_face(a.window)
    assert left is not None and left["id"] == w.overlay[0]["id"]
    was = w.overlay[0]["hidden"]
    press(a.window, Qt.Key.Key_Space)
    end = time.time() + 2
    while time.time() < end:  # the sweep plays first, then the change shows
        QCoreApplication.processEvents()
        time.sleep(0.02)
    now = [o for o in w.overlay if o["id"] == face["id"]][0]
    assert now["hidden"] is (not was), (was, now)
    assert w.history[0]["label"].startswith(face["label"]), w.history[0]
    again = focused_face(a.window)  # the outlines were made again: the keyboard is still on that face
    afi = a.window.activeFocusItem()
    assert again and again["id"] == face["id"], (again, afi and afi.metaObject().className(), afi and afi.objectName())
    press(a.window, Qt.Key.Key_Tab)  # Tab leaves the picture
    assert focused_face(a.window) is None
    press(a.window, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)  # and Shift Tab comes back to it
    assert focused_face(a.window) is not None
    press(a.window, Qt.Key.Key_Space)  # put it back as it was
    w.closeCurrent()


@test
def on_a_video_space_and_arrows_go_to_the_face_not_to_playback():
    """Space plays a video and Left / Right step a frame, app-wide; on a face chosen with the keyboard they must switch
    the face and move between faces instead."""
    from PySide6.QtCore import QCoreApplication, QMetaObject, QObject, Qt

    a = app()
    w = a.workspace
    sys.path.insert(0, str(ROOT / "tools"))
    import make_test_media

    d = Path(tempfile.mkdtemp())
    video = d / "walk.mp4"
    make_test_media.make_video(video, 960, 540, 30, 3)
    if not video.exists():
        video = video.with_suffix(".avi")
    w.openFiles([str(video)])
    deadline = time.time() + 30
    while time.time() < deadline and (not w.loaded or w.busy or not w.history):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    w.analyze()
    deadline = time.time() + 120
    while time.time() < deadline and (not w.analyzed or w.busy):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    w.seek(45, False)
    deadline = time.time() + 10
    while time.time() < deadline and not [o for o in w.overlay if o.get("kind") == "track"]:
        QCoreApplication.processEvents()
        time.sleep(0.02)
    assert w.overlay, "no face on this frame"
    QMetaObject.invokeMethod(cast(QObject, a.window.findChild(QObject, "whatsNew")), "close")
    a.window.requestActivate()
    face = None
    for _ in range(80):
        press(a.window, Qt.Key.Key_Tab)
        face = focused_face(a.window)
        if face:
            break
    assert face, "Tab did not reach a face on the video"
    frame = w.frameIndex
    press(a.window, Qt.Key.Key_Right)
    assert w.frameIndex == frame, "Right stepped a frame instead of moving to the next face"
    assert focused_face(a.window) is not None  # still on a face (the next one, or the same if alone)
    press(a.window, Qt.Key.Key_Left)
    press(a.window, Qt.Key.Key_Space)
    end = time.time() + 1.5
    while time.time() < end:
        QCoreApplication.processEvents()
        time.sleep(0.02)
    assert not w.playing, "Space started playback instead of switching the face"
    assert w.history[0]["label"].startswith(face["label"]), w.history[0]
    assert "range" in face and " to " in face["range"], face
    w.closeCurrent()


@test
def the_samples_open_with_their_known_faces():
    """Try a sample, on a synthetic stand-in (assets/samples holds licensed media: never opened by tests). The
    face list fills in faces the detector missed, but only for the exact photo it was made for (its SHA-256)."""
    import hashlib
    import json

    import numpy as np
    from PIL import Image
    from PySide6.QtCore import QCoreApplication

    sys.path.insert(0, str(ROOT / "tools"))
    import make_test_media

    from studio import workspace
    from studio.workspace import add_sample_faces

    real = workspace.SAMPLES
    if real.is_dir():  # (the public copy has no samples: they are not free-licensed; official builds ship both)
        for name in ("sample_photo.jpg", "sample_video.mp4"):
            assert (real / name).is_file(), name  # shipped with the app
    folder = Path(tempfile.mkdtemp())
    photo = folder / "sample_photo.jpg"
    Image.fromarray(make_test_media.photo()[..., ::-1]).save(photo, quality=90, exif=make_test_media.exif_bytes())
    boxes = [[100.0, 100.0, 200.0, 240.0], [600.0, 300.0, 180.0, 210.0]]
    listed = {"sha256": hashlib.sha256(photo.read_bytes()).hexdigest(), "faces": boxes}
    (folder / "sample_photo.json").write_text(json.dumps(listed), encoding="utf-8")
    workspace.SAMPLES = folder
    try:
        none = np.zeros((0, 5), np.float32)
        assert len(add_sample_faces(photo, none)) == 2  # the detector missed both: the list fills them in
        other = Path(tempfile.mkdtemp()) / "sample_photo.jpg"
        assert len(add_sample_faces(other, none)) == 0  # not a sample
        (folder / "sample_photo.json").write_text(json.dumps({**listed, "sha256": "0" * 64}), encoding="utf-8")
        assert len(add_sample_faces(photo, none)) == 0  # a list made for another photo is ignored
        (folder / "sample_photo.json").write_text(json.dumps({"faces": boxes}), encoding="utf-8")
        assert len(add_sample_faces(photo, none)) == 0  # an old list without a checksum too
        (folder / "sample_photo.json").write_text(json.dumps(listed), encoding="utf-8")
        a = app()
        a.studio.openSample("photos")
        deadline = time.time() + 20
        while time.time() < deadline and not (a.workspace.loaded and a.workspace.history and a.workspace.overlay):
            QCoreApplication.processEvents()
            time.sleep(0.02)
        assert a.workspace.docName == "sample_photo.jpg" and len(a.workspace.overlay) >= 2, a.workspace.overlay
        a.workspace.closeCurrent()
    finally:
        workspace.SAMPLES = real


@test
def the_taskbar_follows_the_queue_and_notifications_never_name_files():
    from studio.platform import current  # the system's notification / attention calls (Windows and macOS)

    a = app()
    q = a.queue
    saved_rows, saved_running, saved_paused = q._model.rows, q._running, q._paused
    try:
        q._model.rows = []
        q._running = q._paused = False
        assert q.taskbar() == ("none", 0.0)
        q._model.rows = [{"status": "done", "progress": 1.0}, {"status": "exporting", "progress": 0.5},
                         {"status": "waiting", "progress": 0.0}, {"status": "cancelled", "progress": 0.0}]  # fmt: skip
        q._running = True
        state, fraction = q.taskbar()
        assert state == "normal" and abs(fraction - 0.5) < 1e-6, (state, fraction)  # (1 + 0.5 + 0) / 3
        q._paused = True
        assert q.taskbar()[0] == "paused"
        q._paused = False
        q._model.rows[0]["status"] = "failed"
        assert q.taskbar()[0] == "error"
    finally:
        q._model.rows, q._running, q._paused = saved_rows, saved_running, saved_paused
    shown = []
    real_notify, real_attention = current.notify, current.attention
    current.notify = lambda window, title, text, icon=None: shown.append((title, text)) or True
    current.attention = lambda window: shown.append(("flash", ""))
    try:
        a.window.isActive = lambda: False
        a.notify_finished(0, 3, 0, 4.0)  # a short run: no notification
        assert shown == []
        a.notify_finished(0, 3, 0, 30.0)
        assert shown == [("RedactStudio", "Export complete.")], shown
        a.notify_finished(0, 2, 1, 30.0)
        assert shown[-1][1] == "Export finished. Some files could not be saved."
        a.studio.setPref("notify_done", False)  # Settings > Notifications off
        a.notify_finished(0, 3, 0, 30.0)
        assert len(shown) == 2
        a.studio.setPref("notify_done", True)
        a.window.isActive = lambda: True  # the user is looking at RedactStudio: no notification
        a.notify_finished(0, 3, 0, 30.0)
        assert len(shown) == 2
    finally:
        current.notify, current.attention = real_notify, real_attention
        del a.window.isActive


@test
def the_jump_list_open_tasks_reach_the_open_window():
    """The jump list's "Open photo" starts RedactStudio with --open photos: a second start passes that on and exits,
    and the open window shows its Open dialog for photos."""
    import subprocess

    from studio import instance

    assert instance.open_request(["--open", "photos"]) == "photos"
    assert instance.open_request(["--open", "music"]) is None and instance.open_request(["a.jpg"]) is None
    d = Path(tempfile.mkdtemp())
    data = Path(tempfile.mkdtemp())
    state = d / "state.json"
    env = dict(os.environ, REDACTSTUDIO_DEV="1", REDACTSTUDIO_DATA=str(data), REDACTSTUDIO_SHOT=str(d / "shot.png"),
               REDACTSTUDIO_SHOT_MS="9000", REDACTSTUDIO_STATE=str(state), REDACTSTUDIO_STATE_DIALOG="1")  # fmt: skip
    env.pop("QT_QPA_PLATFORM", None)
    first = subprocess.Popen([sys.executable, str(ROOT / "main.py")], env=env, cwd=ROOT)
    time.sleep(5)
    second = subprocess.run([sys.executable, str(ROOT / "main.py"), "--open", "videos"], env=env, cwd=ROOT, timeout=60)
    assert second.returncode == 0
    first.wait(timeout=60)
    import json

    got = json.loads(state.read_text())
    assert got.get("dialog") == "videos", got


@test
def the_tutorial_shows_once_and_can_be_shown_again():
    from studio import commands

    a = app()
    s = a.studio
    s.setPref("tutorial_seen", False)
    s.setPref("seen_version", "")
    assert s.tutorialPending() is True  # a new user: the tutorial (not "What's new")
    s.markTutorialSeen()
    assert s.tutorialPending() is False
    assert s.whatsNew() == {}  # ...and no "What's new" on top of it
    assert any(c[0] == "tutorial" and c[3] == "Help" for c in commands.COMMANDS)  # Help > Tutorial shows it again
    qml_text = (ROOT / "studio" / "qml" / "components" / "Tutorial.qml").read_text(encoding="utf-8")
    for words in (
        "Cover faces before you share",
        "Tap a face to keep it visible",
        "Check, then save or share",
        "The app can miss a face, so look at every face before you save.",
        "Location and hidden data removed",
        "Skip",
        "Let's start",
    ):
        assert words in qml_text, words


@test
def the_whole_app_can_be_used_with_the_keyboard():
    from PySide6.QtCore import QCoreApplication, QMetaObject, QObject

    a = app()

    def settle(seconds=1.0):
        # Let the screen change finish before walking with Tab
        end = time.time() + seconds
        while time.time() < end:
            QCoreApplication.processEvents()
            time.sleep(0.01)

    def wait_until_ready():
        # A file still loading (from an earlier test, or the one opened below) shows the busy card, which holds the
        # keyboard on purpose; "loaded" turns true on the loading thread a moment before the window is ready
        deadline = time.time() + 20
        while time.time() < deadline and (a.workspace.busy or (a.workspace.loaded and not a.workspace.history)):
            QCoreApplication.processEvents()
            time.sleep(0.02)
        settle()

    wait_until_ready()
    a.studio.go("home")
    settle()
    # "What's new" (shown once after an update) keeps the focus inside it while open, as it should: close it first
    QMetaObject.invokeMethod(cast(QObject, a.window.findChild(QObject, "whatsNew")), "close")
    settle()
    a.window.requestActivate()
    home = tab_walk(a.window)
    distinct = set(home)
    assert "(nothing)" not in home, home
    for needed in ("Home", "Export queue", "Settings", "Privacy", "Pick photos", "Pick a video"):
        assert any(needed in x for x in distinct), (needed, a.studio.screen, home[:40])
    assert all(home[i] != home[i + 1] for i in range(len(home) - 1)), "focus got stuck"
    d = Path(tempfile.mkdtemp())
    src = d / "k.jpg"
    synthetic_photo(src)
    a.workspace.openFiles([str(src)])
    deadline = time.time() + 15
    while time.time() < deadline and not a.workspace.loaded:
        QCoreApplication.processEvents()
        time.sleep(0.02)
    wait_until_ready()
    work = set(tab_walk(a.window, 120))
    for needed in ("Style", "Blur strength", "Edge softness", "Coverage", "Export", "File", "Preview"):
        assert any(needed in x for x in work), (needed, a.workspace.busy, sorted(work))
    print(f"   Home: {len(distinct)} controls reached by Tab; workspace: {len(work)}")
    a.workspace.closeCurrent()


@test
def simple_mode_refuses_the_advanced_commands_everywhere():
    # One decision (Main.qml commandAvailable, from commands.py): in Simple mode the shortcut of an advanced command
    # does nothing, its command does nothing, and the list flags it; back in Advanced it works again.
    from PySide6.QtCore import Q_ARG, QCoreApplication, QMetaObject, QObject

    from studio import commands as command_list

    a = app()
    win = a.window
    flags = {c["id"]: c["advanced"] for c in command_list.as_list()}
    assert flags["toolCrop"] and flags["captionsMake"] and flags["inspect"], flags
    assert not flags["open"] and not flags["undo"] and not flags["reveal"] and not flags["settings"], flags

    def settle(seconds=0.3):
        end = time.time() + seconds
        while time.time() < end:
            QCoreApplication.processEvents()
            time.sleep(0.01)

    def shortcut(sequence):
        for obj in win.findChildren(QObject):
            if obj.metaObject().className().startswith("QQuickShortcut") and str(obj.property("sequence")) == sequence:
                return obj
        raise AssertionError(f"no shortcut {sequence}")

    d = Path(tempfile.mkdtemp())
    src = d / "simple.jpg"
    synthetic_photo(src)
    a.studio.setAdvanced(True)
    a.workspace.openFiles([str(src)])
    deadline = time.time() + 15
    while time.time() < deadline and not a.workspace.loaded:
        QCoreApplication.processEvents()
        time.sleep(0.02)
    settle(1.0)
    screen = win.findChild(QObject, "workspaceScreen")

    a.studio.setAdvanced(False)
    settle()
    assert shortcut("X").property("enabled") is False  # Tool: Crop
    assert shortcut("Ctrl+O").property("enabled") is True  # Open files stays in Simple mode
    # (runCommand takes a plain QML value: it must be passed as a QVariant, or Qt refuses the call)
    assert QMetaObject.invokeMethod(win, "runCommand", Q_ARG("QVariant", "toolCrop")), "the call was not delivered"
    settle()
    assert screen.property("tool") == "select", screen.property("tool")

    a.studio.setAdvanced(True)
    settle()
    assert shortcut("X").property("enabled") is True
    assert QMetaObject.invokeMethod(win, "runCommand", Q_ARG("QVariant", "toolCrop")), "the call was not delivered"
    settle()
    assert screen.property("tool") == "crop", screen.property("tool")
    screen.setProperty("tool", "select")
    a.workspace.closeCurrent()
    settle()


# ---------- app.py: Recent, settings, start-up ----------


def _pump_events(seconds: float) -> None:
    from PySide6.QtCore import QCoreApplication

    end = time.time() + seconds
    while time.time() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def _folders_for(photos: Path, videos: Path) -> dict[str, Any]:
    """paths.FOLDERS pointed at test folders; returns the original so the test can put it back."""
    from studio import paths as studio_paths

    original = dict(studio_paths.FOLDERS)
    studio_paths.FOLDERS = {"photos": (original["photos"][0], photos), "videos": (original["videos"][0], videos)}
    return original


@test
def a_recent_file_that_cannot_be_read_is_skipped_and_the_rest_still_show():
    # One file whose stat() fails (deleted or no access while scanning) must not empty the whole folder
    from studio import paths as studio_paths

    a = app()
    d = Path(tempfile.mkdtemp())
    photos, videos = d / "Photos", d / "Videos"
    photos.mkdir()
    videos.mkdir()
    synthetic_photo(photos / "RS_good.jpg")
    synthetic_photo(photos / "RS_unreadable.jpg")
    real_stat = Path.stat

    def flaky_stat(self: Path, *args: Any, **kwargs: Any) -> Any:
        if self.name == "RS_unreadable.jpg":
            raise PermissionError("no access")
        return real_stat(self, *args, **kwargs)

    original = _folders_for(photos, videos)
    Path.stat = flaky_stat  # type: ignore[method-assign]  # (put back in the finally below)
    try:
        a.studio._find_recents(a.studio._recent_token)
        _pump_events(0.5)
    finally:
        Path.stat = real_stat  # type: ignore[method-assign]
        studio_paths.FOLDERS = original
    names = [r["name"] for r in a.studio.recents]
    assert names == ["RS_good.jpg"], names


@test
def pictures_of_a_superseded_recent_scan_are_released():
    # A scan that a newer one overtook: its pictures are never shown, so they must not stay in memory
    from studio import paths as studio_paths

    a = app()
    d = Path(tempfile.mkdtemp())
    photos, videos = d / "Photos", d / "Videos"
    photos.mkdir()
    videos.mkdir()
    synthetic_photo(photos / "RS_only.jpg")
    original = _folders_for(photos, videos)
    stale = 900_000 + int(time.time()) % 100_000  # a token no refresh uses
    try:
        a.studio._find_recents(stale)
        _pump_events(0.5)
    finally:
        studio_paths.FOLDERS = original
    assert not any(k.startswith(f"recent{stale}_") for k in a.thumbs._images), sorted(a.thumbs._images)


@test
def the_picture_of_an_entry_that_leaves_the_recent_list_is_released():
    from studio import paths as studio_paths

    a = app()
    d = Path(tempfile.mkdtemp())
    photos, videos = d / "Photos", d / "Videos"
    photos.mkdir()
    videos.mkdir()
    first = photos / "RS_first.jpg"
    synthetic_photo(first)
    original = _folders_for(photos, videos)
    try:
        token = a.studio._recent_token + 1
        a.studio._recent_token = token
        a.studio._find_recents(token)
        _pump_events(0.5)
        first_key = a.studio.recents[0]["thumb"].rsplit("/", 1)[-1]
        assert first_key in a.thumbs._images, first_key
        first.unlink()
        synthetic_photo(photos / "RS_second.jpg")
        token += 1
        a.studio._recent_token = token
        a.studio._find_recents(token)
        _pump_events(0.5)
    finally:
        studio_paths.FOLDERS = original
    assert [r["name"] for r in a.studio.recents] == ["RS_second.jpg"], a.studio.recents
    assert first_key not in a.thumbs._images, first_key


@test
def a_quick_graphics_card_change_applies_only_the_newest_choice():
    # Two changes in a row finish in any order: the older one must never be the one left in place
    from engine import render

    a = app()
    s = a.studio
    render_module: Any = render
    applied: list[str] = []
    real_set_backend = render_module.set_backend
    real_pref = s.prefs.get("gpu")
    render_module.set_backend = applied.append
    try:
        s.prefs["gpu"] = "off"
        s._gpu_token += 1
        stale = s._gpu_token
        s._gpu_token += 1  # a newer choice was made meanwhile
        s.apply_gpu(stale)
        assert applied == [], applied  # the older result is dropped
        s.apply_gpu(s._gpu_token)
        assert applied == ["cpu"], applied
    finally:
        render_module.set_backend = real_set_backend
        if real_pref is None:
            s.prefs.pop("gpu", None)
        else:
            s.prefs["gpu"] = real_pref


@test
def whats_new_text_is_escaped_before_the_bold_markup_is_added():
    from studio import app as app_module

    d = Path(tempfile.mkdtemp())
    (d / "CHANGELOG.md").write_text(
        '# Log\n\n## 9.9.9\n- Use <b>this</b> & "that" **bold** word\n  second <i>line</i>\n\n## 9.9.8\n- old\n',
        encoding="utf-8",
    )
    real_dir = core.RESOURCE_DIR
    core.RESOURCE_DIR = d
    try:
        notes = app_module.changelog_notes("9.9.9")
    finally:
        core.RESOURCE_DIR = real_dir
    assert notes == ['Use &lt;b&gt;this&lt;/b&gt; &amp; "that" <b>bold</b> word second &lt;i&gt;line&lt;/i&gt;'], notes


@test
def a_web_link_dropped_on_the_workspace_opens_nothing():
    # openInWorkspace (the Open dialog's list) takes the same care as the drop: no local file, nothing opened
    a = app()
    opened: list[Any] = []
    a.studio.openRequested.connect(opened.append)
    try:
        a.studio.openInWorkspace(["https://example.invalid/a.jpg", ""])
    finally:
        a.studio.openRequested.disconnect(opened.append)
    assert opened == [], opened


@test
def timers_and_slots_do_nothing_once_the_app_stops():
    a = app()
    fired: list[str] = []
    a._later(30, lambda: fired.append("timer"))
    _pump_events(0.2)
    assert fired == ["timer"], fired  # while running, a timer fires as before
    late = a._later(60_000, lambda: fired.append("late"))
    a._stop_timers()  # what quitting does: timers stop, slots become inert
    assert not late.isActive()
    a._live(lambda: fired.append("slot"))()
    _pump_events(0.1)
    a._alive = True  # the shared test app goes on (only this test stopped it)
    assert fired == ["timer"], fired


@test
def the_capture_note_names_no_system_when_the_window_cannot_be_kept_out():
    a = app()
    s = a.studio
    s.setPref("block_captures", True)
    s._captureState = "something this system does not say"
    try:
        note = s.captureNote()
    finally:
        s._captureState = ""
        s.setPref("block_captures", False)
    assert note and "Windows" not in note, note


def _open_and_wait(path: Path) -> Any:
    """Open one file in the window and wait until it is loaded (its first History step is there)."""
    from PySide6.QtCore import QCoreApplication

    w = app().workspace
    w.openFiles([str(path)])
    deadline = time.time() + 60
    while time.time() < deadline and (not w.loaded or w.busy or not w.history or w.doc.path.name != path.name):
        QCoreApplication.processEvents()
        time.sleep(0.02)
    assert w.loaded and w.doc.path.name == path.name, "the file should open"
    return w


def _new_photo() -> Path:
    path = Path(tempfile.mkdtemp()) / "step.jpg"
    synthetic_photo(path)
    return path


def _new_video() -> Path:
    sys.path.insert(0, str(ROOT / "tools"))
    import make_test_media

    path = Path(tempfile.mkdtemp()) / "steps.mp4"
    make_test_media.make_video(path, 960, 540, 30, 3)
    return path if path.exists() else path.with_suffix(".avi")


@test
def a_history_step_never_holds_the_transient_refollow_key():
    """commitArea must take the transient "refollow_from" key out BEFORE its History step is made."""
    w = _open_and_wait(_new_photo())
    w.addArea(100, 100, 300, 300)
    area_id = w.doc.areas[-1]["id"]
    w.doc.area(area_id)["refollow_from"] = 0
    w.setArea(area_id, {"x": 0.3})
    w.commitArea(area_id, "move")
    step = w.doc.history[w.doc.pos][1]["choices"]
    assert "refollow_from" not in step["areas"][0], "the History step holds the transient key"
    assert "refollow_from" not in w.doc.area(area_id), "the transient key is taken out"


@test
def a_file_never_starts_with_the_marks_of_the_last_one():
    """The I / O marks and the loop belong to one video: switching or closing the file clears them."""
    w = _open_and_wait(_new_video())
    w.seek(10, False)
    w.setMarkIn()
    w.seek(20, False)
    w.setMarkOut()
    assert w.markIn == 10 and w.markOut == 20, "the marks should be set"
    _open_and_wait(_new_photo())
    assert w.markIn == -1 and w.markOut == -1 and not w.looping, "switching files kept the marks"
    w = _open_and_wait(_new_video())
    w.seek(5, False)
    w.setMarkIn()
    w.closeCurrent()
    assert w.markIn == -1, "closing the file kept its mark"


@test
def history_keeps_only_the_newest_steps():
    from studio.workspace import HISTORY_STEPS

    w = _open_and_wait(_new_photo())
    d = w.doc
    for n in range(HISTORY_STEPS + 25):
        w._push(f"step {n}")
    assert len(d.history) == HISTORY_STEPS and d.pos == HISTORY_STEPS - 1, "History is not capped"
    assert d.history[-1][0] == f"step {HISTORY_STEPS + 24}", "the newest step must be kept"
    w.undo()
    assert d.pos == HISTORY_STEPS - 2, "undo must still work after the cap"


@test
def a_trim_clears_only_its_own_files_pictures():
    import numpy as np

    from studio.workspace import VIDEO_SIDE

    w = _open_and_wait(_new_video())
    d = w.doc
    other = -999
    tiny = np.zeros((4, 4, 3), np.uint8)
    w.cache.note_state(other, "kept")
    w.cache.put((other, 0, VIDEO_SIDE, "kept"), tiny)
    w.cache.note_state(d.id, "mine")
    w.cache.put((d.id, 0, VIDEO_SIDE, "mine"), tiny)
    w._set_segments([[0, d.total]], "Put the whole video back")
    assert w.cache.get((other, 0, VIDEO_SIDE, "kept")) is not None, "another file's pictures were cleared"
    assert w.cache.get((d.id, 0, VIDEO_SIDE, "mine")) is None, "this file's pictures were kept"


@test
def a_proxy_picture_is_found_only_with_the_proxy_key():
    import numpy as np

    from studio.workspace import VIDEO_SIDE

    w = _open_and_wait(_new_video())
    d = w.doc
    w.cache.note_state(d.id, "st")
    w.cache.put((d.id, 3, VIDEO_SIDE, "st", "proxy"), np.zeros((4, 4, 3), np.uint8))
    assert w._cached(d, 3, "st", True) is not None, "the proxy picture was not found"
    assert w._cached(d, 3, "st", False) is None, "a proxy picture was found under the plain key"


@test
def an_area_style_value_is_kept_within_its_limits():
    w = _open_and_wait(_new_photo())
    w.addArea(100, 100, 300, 300)
    area_id = w.doc.areas[-1]["id"]
    w.setAreaOwn(area_id, True)
    low, high = core.strength_range(w.doc.area(area_id)["own"]["style"])
    w.setAreaStyle(area_id, "feather", 9.0)
    assert w.doc.area(area_id)["own"]["feather"] == 0.4, "feather above its limit"
    w.setAreaStyle(area_id, "feather", -1.0)
    assert w.doc.area(area_id)["own"]["feather"] == 0.02, "feather below its limit"
    w.setAreaStyle(area_id, "blur", 1e9)
    assert w.doc.area(area_id)["own"]["blur"] == high, "blur above its limit"


@test
def a_style_change_without_commit_is_a_live_preview_only():
    w = _open_and_wait(_new_photo())
    before = len(w.doc.history)
    style = "solid" if w.doc.s["style"] != "solid" else "blur"
    w.setStyle(style, False)
    assert w.doc.s["style"] == style, "the preview should show the style"
    assert len(w.doc.history) == before, "a preview made a History step"


@test
def a_sticker_is_picked_in_one_history_step_and_undone_and_areas_keep_their_own():
    from engine import stickers
    from studio.export_queue import settings_line
    from studio.workspace import to_core

    w = _open_and_wait(_new_photo())
    listed = w.property("stickers")
    assert [x["id"] for x in listed] == list(stickers.STICKERS), listed
    assert all(x["url"].startswith("file:") for x in listed), "a sticker picture is missing"
    w.setStyle("sticker", True)
    first = w.doc.s["sticker"]
    other = "cat" if first != "cat" else "bear"
    before = len(w.doc.history)
    w.setSticker(other, True)
    assert w.property("sticker") == other and len(w.doc.history) == before + 1
    assert to_core(w.doc.s).sticker == other, "the export would draw another sticker"
    w.setSticker("no-such-sticker", True)
    assert w.doc.s["sticker"] == stickers.DEFAULT, "an unknown sticker should be the default one"
    w.undo()
    assert w.doc.s["sticker"] == other, "undo did not bring the sticker back"
    assert "Sticker" in settings_line(to_core(w.doc.s), False) and "hardened" not in settings_line(
        to_core(w.doc.s), False
    )
    w.addArea(100, 100, 300, 300)
    area_id = w.doc.areas[-1]["id"]
    w.setAreaOwn(area_id, True)
    w.setAreaStyle(area_id, "sticker", "heart")
    assert w.doc.area(area_id)["own"]["sticker"] == "heart"
    w.setAreaStyle(area_id, "sticker", ["not", "text"])
    assert w.doc.area(area_id)["own"]["sticker"] == stickers.DEFAULT


@test
def redact_everyone_redacts_every_face_kept_visible_in_one_history_step():
    sys.path.insert(0, str(ROOT / "tools"))
    import make_test_media

    path = Path(tempfile.mkdtemp()) / "three.png"
    assert core.imwrite(path, make_test_media.photo())
    w = _open_and_wait(path)
    deadline = time.time() + 30
    while time.time() < deadline and len(w.property("faces")) < 2:
        _pump_events(0.05)
    faces = [f for f in w.property("faces") if not f["id"].startswith("a")]
    assert len(faces) >= 2, faces
    w.setFaceHidden(faces[0]["id"], False)
    w.setFaceHidden(faces[1]["id"], False)
    _pump_events(0.5)
    assert sum(not f["hidden"] for f in w.property("faces")) == 2, w.property("faces")
    before = len(w.doc.history)
    assert w.redactEveryone() == 2
    _pump_events(0.5)
    assert all(f["hidden"] for f in w.property("faces")), w.property("faces")
    assert len(w.doc.history) == before + 1
    assert w.redactEveryone() == 0 and len(w.doc.history) == before + 1, "nothing to change made a step"
    w.undo()
    _pump_events(0.5)
    assert sum(not f["hidden"] for f in w.property("faces")) == 2


@test
def light_strong_and_maximum_are_strengths_within_the_limits_and_follow_a_style_change():
    from studio.workspace import STRENGTH_PRESETS

    w = _open_and_wait(_new_photo())
    w.setStyle("blur", True)
    for name, value in STRENGTH_PRESETS["blur"].items():
        before = len(w.doc.history)
        w.setStrengthPreset(name)
        assert w.property("strengthPreset") == name and w.doc.s["blur"] == value and w.doc.s["hardened"]
        assert len(w.doc.history) <= before + 1
    for style, presets in STRENGTH_PRESETS.items():
        low, high = core.strength_range(style)
        assert all(low <= v <= high for v in presets.values()), style
    w.setStrengthPreset("strong")
    w.setStyle("pixelate", True)
    assert w.property("strengthPreset") == "strong" and w.doc.s["blur"] == STRENGTH_PRESETS["pixelate"]["strong"]
    w.setValue("blur", 0.42)
    assert w.property("strengthPreset") == "", "a strength set by hand is no preset"
    w.setStrengthPreset("bogus")
    assert w.doc.s["blur"] == 0.42
    w.setStyle("solid", True)
    w.setStrengthPreset("light")  # (not used by Solid: nothing changes)
    assert w.property("strengthPreset") == ""


@test
def the_check_before_saving_lists_every_redacted_face_and_flags_small_or_unsure_ones():
    sys.path.insert(0, str(ROOT / "tools"))
    import make_test_media

    path = Path(tempfile.mkdtemp()) / "check.png"
    img = make_test_media.photo()
    make_test_media.draw_face(img, 1700, 1000, 60)  # (a small face far off)
    assert core.imwrite(path, img)
    w = _open_and_wait(path)
    deadline = time.time() + 30  # (this photo's own four faces: the list can still be the last file's for a moment)
    while time.time() < deadline and len(w.property("faces")) != 4:
        _pump_events(0.05)
    faces = [f for f in w.property("faces") if f["hidden"]]
    items = w.checkItems()
    assert [i["id"] for i in items] == [f["id"] for f in faces], (items, faces)
    assert all(i["frame"] == -1 and i["w"] > 0 and i["h"] > 0 for i in items)
    small = [i for i in items if i["w"] < 100]
    assert small and all(i["check"] and i["why"] for i in small), items
    assert any(not i["check"] for i in items), "every face flagged: the flag means nothing"
    w.setFaceHidden(items[0]["id"], False)
    _pump_events(0.3)
    assert items[0]["id"] not in [i["id"] for i in w.checkItems()], "a shown face is the person's choice"
    w.checkGo(0)  # (photos: nothing moves, no error)


@test
def simple_mode_is_the_start_opens_several_files_in_the_workspace_and_hides_the_advanced_panels():
    from PySide6.QtCore import QObject, QUrl

    a = app()
    w = a.workspace
    saved = a.studio.prefs.get("advanced")
    try:
        a.studio.prefs.pop("advanced", None)  # (fresh settings.json: no "advanced" written yet)
        assert a.studio.advanced is False, "a new user starts in Simple mode"
        a.studio.setAdvanced(False)
        while w.docs_list:
            w.closeCurrent()
        folder = Path(tempfile.mkdtemp())
        files = [folder / f"p{i}.jpg" for i in range(3)]
        for f in files:
            synthetic_photo(f, with_exif=False)
        queued = []
        a.studio.queueRequested.connect(lambda fs: queued.append(fs))
        a.studio.openUrls([QUrl.fromLocalFile(str(f)).toString() for f in files])
        deadline = time.time() + 30
        while time.time() < deadline and len(w.docs_list) < 3:
            _pump_events(0.05)
        assert len(w.docs_list) == 3 and not queued, "Simple mode: several files open in the workspace, not the queue"
        a.studio.go("workspace")
        _pump_events(0.5)
        save = a.window.findChild(QObject, "simpleSave")
        timeline = a.window.findChild(QObject, "timeline")
        assert save is not None and save.property("visible"), "the Simple panel's Save is shown"
        assert timeline is None or not timeline.property("visible"), "the timeline is an Advanced tool"
        a.studio.setAdvanced(True)
        _pump_events(0.5)
        assert not save.property("visible"), "Advanced mode shows its own panels"
    finally:
        a.studio.setAdvanced(saved is True)
        while w.docs_list:
            w.closeCurrent()


@test
def every_return_key_handler_also_handles_the_keypad_enter():
    # Qt.Key_Enter (the keypad key) and Qt.Key_Return are different keys: a handler for only one does nothing on the other.
    problems = []
    for path in sorted((ROOT / "studio" / "qml").rglob("*.qml")):
        text = path.read_text(encoding="utf-8")
        returns = text.count("Keys.onReturnPressed")
        enters = text.count("Keys.onEnterPressed")
        if returns != enters:
            problems.append(f"{path.name}: {returns} Keys.onReturnPressed, {enters} Keys.onEnterPressed")
        if "Qt.Key_Return" in text and "Qt.Key_Enter" not in text:
            problems.append(f"{path.name}: Qt.Key_Return without Qt.Key_Enter")
    assert not problems, problems


@test
def every_value_qml_reads_is_a_plain_python_value():
    """NumPy numbers reach QML as nothing: every property of the objects QML reads, on a photo and on an
    analyzed video with a face selected, holds only plain Python values (bool, int, float, str, list, dict, None)."""
    import numpy as np
    from PySide6.QtCore import Property, QCoreApplication

    from engine.common import find_ffmpeg

    a = app()
    w = a.workspace
    sys.path.insert(0, str(ROOT / "tools"))
    import make_test_media

    def numpy_in(value, where, out):
        if isinstance(value, (np.generic, np.ndarray)):
            out.append(f"{where}: {type(value).__name__}")
        elif isinstance(value, dict):
            for k, v in value.items():
                numpy_in(v, f"{where}[{k!r}]", out)
        elif isinstance(value, (list, tuple)):
            for i, v in enumerate(value):
                numpy_in(v, f"{where}[{i}]", out)

    def check(label):
        found: list[str] = []
        read = 0
        for obj in (a.studio, w, a.queue, a.captions, a.projects):
            for name, attr in vars(type(obj)).items():
                if isinstance(attr, Property):
                    numpy_in(getattr(obj, name), f"{type(obj).__name__}.{name}", found)
                    read += 1
        assert read > 100, read  # (the check really reads the properties)
        assert not found, f"{label}: " + ", ".join(found[:12])

    def settle(cond, sec):
        end = time.time() + sec
        while time.time() < end and not cond():
            QCoreApplication.processEvents()
            time.sleep(0.02)

    folder = Path(tempfile.mkdtemp())
    photo = folder / "faces.jpg"
    assert core.imwrite(photo, make_test_media.photo())  # three drawn faces
    w.openFiles([str(photo)])
    settle(lambda: w.loaded and not w.busy and bool(w.history), 30)
    check("photo")
    if find_ffmpeg() is None:
        print("   SKIP (video part): needs ffmpeg")
        return
    video = folder / "walk.mp4"
    make_test_media.make_video(video, 960, 540, 30, 3)
    w.openFiles([str(video)])
    settle(lambda: w.loaded and not w.busy and bool(w.history), 30)
    w.analyze()
    settle(lambda: w.analyzed and not w.busy, 120)
    w.seek(45, False)
    settle(lambda: bool([o for o in w.overlay if o.get("kind") == "track"]), 10)
    check("video")


if __name__ == "__main__":
    failed = 0
    only = sys.argv[1:]  # optional: run only tests whose names contain one of these words
    chosen = [fn for fn in tests if not only or any(o in fn.__name__ for o in only)]
    for fn in chosen:
        try:
            fn()
            print("PASS", fn.__name__)
        except Exception:
            failed += 1
            print("FAIL", fn.__name__)
            traceback.print_exc()
    print()
    print(f"{len(chosen) - failed} of {len(chosen)} passed")
    sys.stdout.flush()
    # End at once, without unloading Qt under its own running threads (that can crash on the way out and turn a
    # passing run into a failing exit code). The app itself closes normally through Qt.
    if sys.platform != "win32":  # macOS: os._exit ends at once too, without unloading anything
        hard_exit(1 if failed else 0)
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32
    # Typed: untyped, the pseudo-handle -1 is cut to 32 bits, the call fails and the run ends with 0 (a failure
    # would then look like a pass)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateProcess(kernel32.GetCurrentProcess(), 1 if failed else 0)
