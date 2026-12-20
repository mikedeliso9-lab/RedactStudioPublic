"""Tests for the platform layer (studio/platform): both systems provide the whole interface, the macOS module can be
loaded and its pure parts checked on Windows, and the Windows layer behaves as before.

Run:  .venv\\Scripts\\python tests/test_platform.py
"""

import os
import shutil
import sys
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from hard_exit import hard_exit  # noqa: E402

tests = []


def test(fn):
    tests.append(fn)
    return fn


@test
def both_systems_provide_the_whole_interface():
    from studio.platform import base, mac, windows

    for module in (windows, mac):
        missing = [name for name in base.INTERFACE if not hasattr(module, name)]
        assert not missing, (module.NAME, missing)
    assert windows.NAME == "windows" and mac.NAME == "mac"


@test
def the_right_module_is_chosen_and_the_mac_one_loads_nothing_on_import():
    from studio import platform
    from studio.platform import mac

    assert platform.current.NAME == ("mac" if sys.platform == "darwin" else "windows")
    if sys.platform != "darwin":
        assert mac._OBJC == {}  # no system library touched just by importing it


@test
def mac_folders_follow_apple_s_places():
    from studio.platform import mac

    home = Path("/Users/someone")
    assert mac.known_folder("pictures", home) == home / "Pictures"
    assert mac.known_folder("videos", home) == home / "Movies"
    assert mac.known_folder("documents", home) == home / "Documents"
    assert mac.settings_dir("RedactStudio", home) == home / "Library" / "Application Support" / "RedactStudio"


@test
def shortcuts_are_shown_the_way_each_system_shows_them():
    from studio.commands import COMMANDS
    from studio.platform import mac, windows

    cases = {
        "Ctrl+O": ("Ctrl O", "⌘ O"),
        "Ctrl+Shift+Z": ("Ctrl Shift Z", "⇧ ⌘ Z"),
        "Ctrl+=": ("Ctrl +", "⌘ +"),
        "Ctrl+-": ("Ctrl −", "⌘ −"),
        "Ctrl+,": ("Ctrl ,", "⌘ ,"),
        "Shift+F8": ("Shift F8", "⇧ F8"),
        "Left": ("←", "←"),
        "Space": ("Space", "Space"),
        "\\\\": ("\\\\", "\\\\"),
    }
    for seq, (win, mac_text) in cases.items():
        assert windows.shortcut_text(seq) == win, (seq, windows.shortcut_text(seq))
        assert mac.shortcut_text(seq) == mac_text, (seq, mac.shortcut_text(seq))
    for c in COMMANDS:  # every shortcut in the app has a Mac form without "Ctrl" in it
        if c[2]:
            assert "Ctrl" not in mac.shortcut_text(c[2]), c


@test
def the_windows_layer_still_finds_the_folders_and_settings():
    if sys.platform != "win32":
        return
    from studio.platform import windows

    for name in ("pictures", "videos", "documents"):
        assert windows.known_folder(name).is_dir(), name
    assert windows.settings_dir("RedactStudio").name == "RedactStudio"
    assert windows.user_paths() and isinstance(windows.animations_on(), bool)
    assert isinstance(windows.high_contrast_on(), bool) and isinstance(windows.system_colors(), dict)


@test
def crash_details_hide_mac_paths_and_the_mac_user_name():
    from studio.crash import scrub

    samples = [
        'File "/Users/jane/Movies/RedactStudio/holiday.mov", line 3',
        "could not open /Volumes/Backup/clips/a.mp4",
        "temp at /private/var/folders/x1/abc/T/rs_123/frame.png",
        "see ~/Pictures/RedactStudio/Output/IMG_4821.jpg",
    ]
    for line in samples:
        out = scrub(line)
        for secret in ("jane", "Backup", "holiday", "folders/x1", "IMG_4821", "Pictures/RedactStudio"):
            assert secret not in out, (line, out)
        assert "<path>" in out, out


@test
def sentences_name_the_mac_keys_on_a_mac_and_stay_the_same_on_windows():
    from studio.platform import mac, windows

    cases = {
        "Press Ctrl Shift Z to redo it.": "Press ⇧ ⌘ Z to redo it.",
        "Press Ctrl / to see all shortcuts. Press Ctrl K to find a command.": "Press ⌘ / to see all shortcuts. "
        "Press ⌘ K to find a command.",
        "press Ctrl + and Ctrl −.": "press ⌘ + and ⌘ −.",
        "F8 / Shift F8: next or previous": "F8 / ⇧ F8: next or previous",
        "hold Alt to make the text grow. Hold Ctrl to move it": "hold Option to make the text grow. Hold Command to move it",
        "Ctrl + drag": "⌘ + drag",
        "Search commands, Control K": "Search commands, Command K",
        "Shift-click a second word": "Shift-click a second word",
        "⌘ O": "⌘ O",  # already in the Mac form: unchanged
    }
    for before, after in cases.items():
        assert mac.key_words(before) == after, (before, mac.key_words(before))
        assert windows.key_words(before) == before


@test
def the_mac_menu_bar_has_the_same_actions_and_the_app_menu_roles():
    from studio import commands

    bar = commands.menu_bar()
    assert [m["name"] for m in bar] == commands.MENUS
    items = {i["id"]: i for m in bar for i in m["items"]}
    in_menus = [c[0] for c in commands.COMMANDS if c[3] in commands.MENUS]
    assert sorted(items) == sorted(in_menus)
    assert {i["id"]: i["role"] for i in items.values() if i["role"]} == {
        "about": "about",
        "settings": "settings",
        "quit": "quit",
    }
    assert items["quit"]["shortcut"] == "Ctrl+Q" and items["settings"]["shortcut"] == "Ctrl+,"
    for i in items.values():  # only ⌘ shortcuts in the menu bar: single letters stay out of text fields
        assert not i["shortcut"] or "Ctrl+" in i["shortcut"], i
    listed = {c["id"]: c for c in commands.as_list()}
    assert listed["undo"]["menuBar"] and not listed["styleBlur"]["menuBar"] and listed["queue"]["menuBar"]  # (Go menu)


@test
def mac_open_and_reveal_pass_a_full_path():
    """A name that starts with "-" is never read by `open` as an option: the path is absolute (it starts with "/")."""
    from unittest import mock

    from studio.platform import mac

    calls: list[list[str]] = []
    with mock.patch.object(mac.subprocess, "Popen", lambda args, **kw: calls.append(list(args))):
        mac.open_path("-rf.jpg")
        mac.show_in_folder("-rf.jpg")
    want = str(Path("-rf.jpg").resolve())
    assert os.path.isabs(want)
    assert calls == [["open", want], ["open", "-R", want]], calls


@test
def the_dock_badge_is_clamped_and_busy_shows_no_number():
    from studio.platform import mac

    cases = {
        ("normal", 0.25): "25%",
        ("normal", 1.7): "100%",
        ("normal", -0.3): "0%",
        ("normal", float("nan")): "0%",
        ("paused", 0.5): "50%",
        ("busy", 0.5): "",  # unknown length: no number (never "0%")
        ("none", 0.0): "",
        ("error", 0.2): "!",
    }
    for (state, fraction), want in cases.items():
        assert mac._badge(state, fraction) == want, (state, fraction, mac._badge(state, fraction))


@test
def the_windows_known_folders_are_the_ones_windows_reports():
    """The same folders the registry's User Shell Folders list names (moved or OneDrive folders included)."""
    if sys.platform != "win32":
        return
    import winreg

    from studio.platform import windows

    names = {"pictures": "My Pictures", "videos": "My Video", "documents": "Personal"}
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
    ) as k:
        for name, value in names.items():
            raw, _ = winreg.QueryValueEx(k, value)
            want = Path(os.path.expandvars(raw))
            got = windows.known_folder(name)
            assert os.path.normcase(str(got)) == os.path.normcase(str(want)), (name, got, want)


@test
def the_recovery_key_round_trips_and_a_blob_from_the_old_code_still_opens():
    """DPAPI blobs keep their format: a blob made the way the earlier version made it (the same call, no shared
    state) opens with the new code. Windows only (the test makes the old-style blob itself)."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    from studio.platform import windows

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    key = os.urandom(32)
    blob = windows.protect_key(key)
    assert blob and blob != key
    assert windows.unprotect_key(blob) == key
    # the old code: CryptProtectData with no description, no entropy and no prompt
    source_buf = ctypes.create_string_buffer(key, len(key))
    source = Blob(len(key), ctypes.cast(source_buf, ctypes.POINTER(ctypes.c_char)))
    out = Blob()
    crypt32 = ctypes.WinDLL("crypt32")
    assert crypt32.CryptProtectData(ctypes.byref(source), None, None, None, None, 0x01, ctypes.byref(out))
    old_blob = ctypes.string_at(out.pbData, out.cbData)
    ctypes.WinDLL("kernel32").LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))
    assert old_blob != key and windows.unprotect_key(old_blob) == key
    assert windows.unprotect_key(b"not a blob") is None


@test
def two_different_single_instance_names_are_both_held():
    """Claiming a second name never drops the first one's lock (checked from another process, Windows)."""
    if sys.platform != "win32":
        return
    import subprocess

    from studio.platform import windows

    a, b = f"RedactStudio-test-a-{os.getpid()}", f"RedactStudio-test-b-{os.getpid()}"
    assert windows.claim_single_instance(a) and windows.claim_single_instance(b)
    assert windows.claim_single_instance(a)  # the same name again, in this process: still ours
    code = (
        "import sys; from studio.platform import windows as w; "
        "print(w.claim_single_instance(sys.argv[1]), w.claim_single_instance(sys.argv[2]))"
    )
    out = subprocess.run([sys.executable, "-c", code, a, b], cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    assert out.stdout.strip() == "False False", (out.stdout, out.stderr)


def qt_app() -> Any:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication

    from studio.instance import Application

    return QGuiApplication.instance() or Application(["test"])


@test
def files_opened_from_finder_are_one_batch_like_hand_overs():
    import tempfile
    import time

    from PySide6.QtCore import QCoreApplication
    from PySide6.QtGui import QFileOpenEvent

    from studio.instance import Burst

    qt: Any = qt_app()
    d = Path(tempfile.mkdtemp())  # (this test's own folder: removed at the end, pass or fail)
    try:
        files = [d / "a.jpg", d / "b.mp4", d / "c.png"]
        for f in files:
            f.write_bytes(b"x")
        burst, got = Burst(300, 900), []
        burst.ready.connect(lambda fs: got.append(list(fs)))
        qt.filesOpened.connect(burst.add)
        try:
            for f in files + [d / "gone.jpg"]:  # Finder sends one event per file; a file that is not there is left out
                QCoreApplication.sendEvent(qt, QFileOpenEvent(str(f)))
            start = time.time()
            while time.time() - start < 1.0:
                QCoreApplication.processEvents()
                time.sleep(0.01)
        finally:
            qt.filesOpened.disconnect(burst.add)
        assert got == [[str(f.resolve()) for f in files]], got
    finally:
        shutil.rmtree(d, ignore_errors=True)


@test
def only_macos_loads_qt_labs_platform():
    """Qt.labs.platform's plugin needs Qt6Widgets, which the Windows build leaves out: a QML file that names it (or
    names MacMenuBar as a type) stops the packaged Windows app from starting. Only MacMenuBar.qml may import it,
    and Main.qml loads that file by name, on macOS only."""
    qml = ROOT / "studio" / "qml"
    for f in qml.rglob("*.qml"):
        text = f.read_text(encoding="utf-8")
        if f.name != "MacMenuBar.qml":
            assert "Qt.labs.platform" not in text, f
        assert "MacMenuBar {" not in text and "MacMenuBar{" not in text, f
    main = (qml / "Main.qml").read_text(encoding="utf-8")
    assert 'setSource("components/MacMenuBar.qml"' in main and "if (win.nativeMenus)" in main


@test
def the_mac_menu_bar_loads_and_runs_commands_through_the_window():
    from PySide6.QtCore import Q_RETURN_ARG, QMetaObject, QObject, QUrl, Slot
    from PySide6.QtQml import QQmlComponent, QQmlEngine

    from studio import commands

    qt_app()

    class Stub(QObject):
        @Slot(result="QVariantList")
        def menuBar(self):
            return commands.menu_bar()

    engine = QQmlEngine()
    stub = Stub()
    engine.rootContext().setContextProperty("studio", stub)
    qml = (  # loaded the way Main.qml loads it: by file name, with the window as host
        "import QtQuick\n"
        "Item {\n"
        "  property var ran: []\n"
        "  QtObject { id: host; property bool menusFree: true\n"
        "    function commandAvailable(id) { return id !== 'undo' }\n"
        "    function runCommand(id) { ran.push(id) } }\n"
        "  Loader { id: loader; Component.onCompleted: setSource('components/MacMenuBar.qml', { host: host }) }\n"
        "  function probe() {\n"
        "    const bar = loader.item\n"
        "    const out = { menus: [], roles: {}, undoEnabled: true }\n"
        "    for (let i = 0; i < bar.menus.length; i++) {\n"
        "      const m = bar.menus[i]; out.menus.push(m.title)\n"
        "      for (let j = 0; j < m.items.length; j++) {\n"
        "        const it = m.items[j]\n"
        "        if (it.role !== 0) out.roles[it.text] = it.role\n"
        "        if (it.text === 'Undo') out.undoEnabled = it.enabled\n"
        "        if (it.text === 'Open files') it.triggered()\n"
        "      } }\n"
        "    out.ran = ran\n"
        "    return out } }\n"
    )
    comp = QQmlComponent(engine)
    # its base is studio/qml (the file itself is never written), so the relative name resolves as in Main.qml
    comp.setData(qml.encode(), QUrl.fromLocalFile(str(ROOT / "studio" / "qml" / "menu_probe.qml")))
    obj = comp.create()
    assert obj is not None, [e.toString() for e in comp.errors()]
    out: Any = QMetaObject.invokeMethod(obj, "probe", Q_RETURN_ARG("QVariant"))
    out = out.toVariant() if hasattr(out, "toVariant") else out
    assert out["menus"] == commands.MENUS, out
    assert set(out["roles"]) == {"Quit RedactStudio", "Settings", "About RedactStudio"}, out
    assert out["undoEnabled"] is False and out["ran"] == ["open"], out
    obj.deleteLater()


if __name__ == "__main__":
    failed = 0
    only = sys.argv[1:]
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
    hard_exit(1 if failed else 0)
