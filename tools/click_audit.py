"""Developer tool: click EVERY clickable control of the running app, one by one, and report what each click did.

For every screen and pop-up it finds each visible, enabled control that takes clicks, puts the app back into a known
state, checks the control really is on top at its centre (nothing covering it), clicks it with a real mouse event,
and compares the whole interface and the app's state before and after. Every control ends up as one of:
  works       something changed (the screen, a setting, a panel, a pop-up, a message, History, a file...)
  covered     another item would get the click (the control can't be clicked where it shows)
  no effect   nothing visible changed: a broken control, or one that is already in the state it sets (review)
  outside     it asked to leave the app (Explorer, open a file, quit): caught here, never done

Runs offscreen in developer mode with its own data folder and synthetic media only (tools/make_test_media.py,
tools/make_speech.py). Explorer, opening files and quitting are replaced by recorders, so nothing leaves the app.

Run:  .venv\\Scripts\\python tools/click_audit.py <media folder> <report.md> [state names...]
The media folder needs faces.jpg, walk.mp4 and speech.mp4 (speech: for captions; without it TRANSCRIPT is skipped).
"""

import atexit
import copy
import io
import json
import os
import shutil
import sys
import tempfile
import time
import weakref
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("REDACTSTUDIO_SOUND", "null")  # tools play videos silently (studio/playback.py)
os.environ["REDACTSTUDIO_DEV"] = "1"  # no capture protection, no "What's new"
os.environ["REDACTSTUDIO_ANIMATIONS"] = "0"  # every change is immediate: before / after are comparable
TEMP_FOLDERS: list[str] = [tempfile.mkdtemp(prefix="rs_clicks_")]  # this run's own folders (see remove_temp_folders)
os.environ["REDACTSTUDIO_DATA"] = TEMP_FOLDERS[0]

from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QKeyEvent  # noqa: E402
from PySide6.QtQml import QQmlEngine, QQmlExpression, QQmlProperty  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from studio.app import App  # noqa: E402
from studio.platform import current as os_layer  # noqa: E402

MEDIA = Path(sys.argv[1])
UNANALYZED = Path(tempfile.mkdtemp(prefix="rs_clicks_unanalyzed_"))  # a copy of walk.mp4 for the ANALYZE screen
TEMP_FOLDERS.append(str(UNANALYZED))


def remove_temp_folders() -> None:
    """Removes the folders this run made (its app data and its copy of the video). main() calls it before the hard
    exit too, because atexit does not run on a hard exit."""
    for folder in TEMP_FOLDERS:
        shutil.rmtree(folder, ignore_errors=True)


atexit.register(remove_temp_folders)
REPORT = Path(sys.argv[2])
ONLY = sys.argv[3:]
PER_GROUP = 2  # identical controls (same kind, same label): click this many
SETTLE = 0.35

# ---------- nothing leaves the app ----------
OUTSIDE = []
os_layer.open_path = lambda p: OUTSIDE.append(("open", str(p)))
os_layer.show_in_folder = lambda p: OUTSIDE.append(("show in folder", str(p)))

# The system's own file dialogs wait for an answer (an offscreen run hangs there): Qt's own dialogs open inside the
# window instead, where they are seen as an effect and closed again
QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, True)
a = App(["click-audit"])
shutil.copy2(MEDIA / "walk.mp4", UNANALYZED / "walk.mp4")
a.studio.setPref("tutorial_seen", True)
a.studio.setPref("advanced", True)
a.studio.markWhatsNewSeen()
a.engine.quit.disconnect()
a.engine.quit.connect(lambda: OUTSIDE.append(("quit", "")))
a.window.resize(1440, 900)
# File pickers start in the synthetic media folder, never the user's real Pictures / Videos, and open as Qt's own
# dialog inside the window (DontUseNativeDialog = 0x8): the system's dialog would wait for an answer
from studio import remember  # noqa: E402

for kind in ("photos", "videos", "any"):
    remember.save_folder(kind, MEDIA)

MEDIA_URL = MEDIA.resolve().as_uri()
# Qt's own file dialogs, never the system's (they wait for an answer). Called at load, before every click, and after
# every set-up (a dialog or pop-up made later, e.g. by a Loader, is found then). A dialog already switched is skipped.
_QT_DIALOGS_DONE: Any = weakref.WeakSet()


def qt_dialogs_only(win: Any) -> None:
    for o in win.findChildren(QObject):
        name = o.metaObject().className()
        if ("FileDialog" in name or "FolderDialog" in name) and o not in _QT_DIALOGS_DONE:
            ctx = QQmlEngine.contextForObject(o)
            QQmlExpression(ctx, o, "options = options | 8").evaluate()
            QQmlExpression(ctx, o, f"currentFolder = '{MEDIA_URL}'").evaluate()
            _QT_DIALOGS_DONE.add(o)


qt_dialogs_only(a.window)
# Controls that open a file picker are NOT clicked: an offscreen picker never returns (it waits for an answer), so
# the run would stop there. Their wiring (each calls its dialog's open()) is checked in the QML instead.
PICKERS = {
    "Open photo",
    "Open video",
    "Pick photos",  # the Home cards (Simple and Full)
    "Pick a video",
    "Drop files here",
    "Open files",
    "Add files",
    "Add folder",
    "Import",
    "Export",
    "Open project...",
    "Save project",
    "Save project as...",
}  # (a project not saved yet asks where)
PICKER_STATES = {"Export": "TEXT STYLE"}  # "Export" opens a picker only in TEXT STYLE (elsewhere it is EXPORT)
NOTICES = []
a.studio.noticeChanged.connect(lambda: a.studio.notice and NOTICES.append(a.studio.notice))
WATCHED = {"studio": a.studio, "workspace": a.workspace, "queue": a.queue, "captions": a.captions,
           "styleStudio": a.style_studio}  # fmt: skip


def pump(sec=SETTLE):
    end = time.time() + sec
    while time.time() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def wait(cond, sec):
    end = time.time() + sec
    while time.time() < end and not cond():
        QCoreApplication.processEvents()
        time.sleep(0.02)
    return cond()


def root():
    return a.window.contentItem().parentItem() or a.window.contentItem()


def find(name: str) -> Any:  # (QML objects: their own properties are checked at run time, not by pyright)
    return a.window.findChild(QObject, name)


# ---------- the interface as data ----------
SKIP_CLASSES = ("Tip", "FocusRing", "QQuickToolTip", "Toast")  # hover tips, focus rings, the message: not effects
TEXTY = ("text", "checked", "value", "currentIndex", "opened", "tab", "tool", "source", "progress", "count")
_texty = {}


def cls(o):
    return o.metaObject().className().split("_QML")[0]


class Node:
    __slots__ = ("item", "path", "cls", "skip", "inside", "opacity")

    def __init__(self, item, path, c, skip, inside, opacity):
        self.item, self.path, self.cls, self.skip, self.inside, self.opacity = item, path, c, skip, inside, opacity


def walk(scope=None):
    """Every visible item, bottom first (a parent under its children; siblings by z, then order), with a path
    that stays the same between walks, whether it is a hover tip / focus ring (skip) and inside scope."""
    out = []

    def go(it, path, skip, inside, op):
        if not it.isVisible() or it.opacity() <= 0.01:
            return
        c = cls(it)
        skip = skip or c.startswith(SKIP_CLASSES)
        inside = inside or it is scope
        op *= it.opacity()
        out.append(Node(it, path, c, skip, inside, op))
        kids = list(enumerate(it.childItems()))
        kids.sort(key=lambda k: (k[1].z(), k[0]))
        for i, ch in kids:
            name = ch.objectName()
            go(ch, f"{path}/{cls(ch)}{':' + name if name else ''}#{i}", skip, inside, op)

    go(root(), "root", False, scope is None, 1.0)
    return out


def item_values(n):
    it = n.item
    r = it.mapRectToScene(it.boundingRect())
    val = [round(r.x()), round(r.y()), round(r.width()), round(r.height())]
    names = _texty.get(n.cls)
    if names is None:
        mo = it.metaObject()
        names = _texty[n.cls] = [x for x in TEXTY if mo.indexOfProperty(x) >= 0]
    for name in names:
        v = it.property(name)
        val.append(v if isinstance(v, (str, int, float, bool)) or v is None else type(v).__name__)
    return tuple(val)


def snapshot(nodes=None):
    nodes = walk() if nodes is None else nodes
    items = {n.path: item_values(n) for n in nodes if not n.skip}
    state: dict[str, Any] = {"window": f"{a.window.isVisible()} {a.window.visibility()}"}
    for label, obj in WATCHED.items():
        mo = obj.metaObject()
        # (not propertyOffset(): PySide puts a dynamic meta-object on top whose offset is past every property)
        for i in range(QObject.staticMetaObject.propertyCount(), mo.propertyCount()):  # pyright: ignore[reportAttributeAccessIssue]  (PySide6 stubs leave staticMetaObject out)
            name = mo.property(i).name()
            try:
                v = obj.property(name)
            except Exception:
                continue
            if isinstance(v, (list, tuple)):
                v = f"{len(v)} items:" + json.dumps(v, default=str, sort_keys=True)[:300]
            elif not isinstance(v, (str, int, float, bool)) and v is not None:
                v = type(v).__name__
            state[f"{label}.{name}"] = v
    state["prefs"] = json.dumps(a.studio.prefs, default=str, sort_keys=True)
    return items, state


def ancestors(it):
    out = []
    p = it.parentItem()
    while p is not None:
        out.append(p)
        p = p.parentItem()
    return out


def first_text(it, depth=3):
    for c in it.childItems():
        if not c.isVisible():
            continue
        if c.inherits("QQuickText"):
            t = c.property("text")
            if isinstance(t, str) and t.strip():
                return t
        if depth > 1:
            t = first_text(c, depth - 1)
            if t:
                return t
    return ""


def describe(it):
    """A readable name: the control's own words, or its tooltip / icon / screen-reader name, or its first text."""
    for name in ("text", "tip", "label", "menuName", "title", "name", "iconName", "placeholderText"):
        if it.metaObject().indexOfProperty(name) >= 0:
            v = it.property(name)
            if isinstance(v, str) and v.strip():
                return v.strip().replace("\n", " ")[:60]
    try:
        acc = QQmlProperty(it, "Accessible.name", QQmlEngine.contextForObject(it)).read()
        if isinstance(acc, str) and acc.strip():
            return acc.strip()[:60]
    except Exception:
        pass
    for scope in (it, it.parentItem()):
        if scope is not None:
            t = first_text(scope)
            if t:
                return t.strip().replace("\n", " ")[:60]
    return ""


TAPS = set()


def find_taps():
    TAPS.clear()
    for h in cast(list[Any], a.window.findChildren(QObject)):
        if cls(h) == "QQuickTapHandler" and h.parentItem() is not None:
            TAPS.add(id(h.parentItem()))


def takes_clicks(it):
    if id(it) in TAPS:
        return True
    return bool(it.acceptedMouseButtons() & Qt.MouseButton.LeftButton) and not wheel_only(it)


def wheel_only(it):
    """An item whose only pointer handlers are WheelHandlers (the timeline's scroll and zoom gestures): it takes the
    wheel, not clicks (a click goes on to what is under it)."""
    if it.inherits("QQuickMouseArea"):
        return False
    handlers = [c for c in it.children() if c.inherits("QQuickPointerHandler")]
    return bool(handlers) and all(h.metaObject().className().startswith("QQuickWheelHandler") for h in handlers)


def clickables(nodes, anywhere=False):
    """Visible, enabled controls that take left clicks (or carry a TapHandler) inside the scope."""
    out = []
    for n in nodes:
        it = n.item
        if not n.inside or n.skip or n.opacity < 0.05 or not it.isEnabled() or not takes_clicks(it):
            continue
        if it.inherits("QQuickText") or it.inherits("QQuickFlickable") or it.inherits("QQuickPopupItem"):
            continue  # text passes clicks on; scroll areas and pop-up backgrounds are not controls
        if n.cls in ("QQuickOverlay", "QQuickDropArea", "ResizeEdges", "Edge") or n.cls.startswith("PanelHandle"):
            continue
        if it.parentItem() is not None and cls(it.parentItem()) == "TitleBar" and n.cls == "QQuickMouseArea":
            continue  # the empty title bar: drag to move the window, double-click to maximize (not a button)
        r = it.mapRectToScene(it.boundingRect())
        if r.width() < 3 or r.height() < 3:
            continue
        cx, cy = r.center().x(), r.center().y()
        if not anywhere and not (0 <= cx < a.window.width() and 0 <= cy < a.window.height()):
            continue
        out.append(n)
    return out


def topmost(nodes, pt):
    """Who gets a press at pt: the last painted item there that takes clicks (text lets clicks through)."""
    modal = any(bool(p.parent().property("modal")) for p in overlay_popups() if p.parent() is not None)
    for n in reversed(nodes):
        it = n.item
        if not it.isEnabled() or it.inherits("QQuickText") or not takes_clicks(it):
            continue
        if n.cls == "QQuickOverlay" and not modal:
            continue  # without a modal pop-up the overlay lets a press through (a tooltip closes, the click goes on)
        local = it.mapFromScene(pt)
        if 0 <= local.x() <= it.width() and 0 <= local.y() <= it.height() and not clipped_at(it, pt):
            return it
    return None


def clipped_at(it, pt):
    """True if a clipping parent (a scroll area) cuts this item off at pt: it is not there for the mouse."""
    q = it.parentItem()
    while q is not None:
        if q.clip():
            local = q.mapFromScene(pt)
            if not (0 <= local.x() <= q.width() and 0 <= local.y() <= q.height()):
                return True
        q = q.parentItem()
    return False


def bring_into_view(it):
    """Scroll the nearest scroll area so the control's centre shows. Returns False if it is still cut off."""
    p = it.parentItem()
    while p is not None and not p.inherits("QQuickFlickable"):
        p = p.parentItem()
    if p is not None:
        content = p.property("contentItem")
        c = it.mapToItem(content, it.boundingRect().center())
        h, w = p.height(), p.width()
        y, x = p.property("contentY"), p.property("contentX")
        if not (y + 16 <= c.y() <= y + h - 16):  # clear of the edges (a panel's resize handle overlaps them)
            p.setProperty("contentY", max(0.0, min(c.y() - h / 2, p.property("contentHeight") - h)))
        if not (x <= c.x() <= x + w) and p.property("contentWidth") > w:
            p.setProperty("contentX", max(0.0, min(c.x() - w / 2, p.property("contentWidth") - w)))
        pump(0.15)
    pt = it.mapRectToScene(it.boundingRect()).center()
    q = it.parentItem()
    while q is not None:
        if q.clip():
            local = q.mapFromScene(pt)
            if not (0 <= local.x() <= q.width() and 0 <= local.y() <= q.height()):
                return False
        q = q.parentItem()
    return True


def escape():
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QCoreApplication.sendEvent(a.window, QKeyEvent(kind, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))


def overlay_popups():
    """The open pop-ups' items (menus, dialogs, the palette...), lowest first; hover tips are not counted."""
    found = []
    for n in walk():
        if n.item.inherits("QQuickPopupItem"):
            popup = n.item.parent()
            if popup is not None and (popup.inherits("QQuickToolTip") or cls(popup).startswith("Tip")):
                continue
            found.append(n.item)
    return found


def close_popups():
    for _ in range(3):
        items = overlay_popups()
        if not items:
            return
        for it in items:
            popup = it.parent()
            if popup is not None:
                QMetaObject.invokeMethod(popup, "close")
        pump(0.1)


# ---------- the states ----------
DOCS = {}


BASE = {}  # each open file as it was first set up (History): put back before every click


def open_doc(name, analyze=True):
    path = (UNANALYZED / name) if not analyze else MEDIA / name
    doc = next((d for d in a.workspace.docs_list if d.path == path), None)
    if doc is None:
        a.workspace.openFiles([str(path)])
        wait(lambda: a.workspace.loaded and a.workspace.docName == path.name, 30)
    else:
        a.workspace.select(doc.id)
        a.workspace.route()
        wait(lambda: a.workspace.loaded, 15)
    if analyze and a.workspace.needsAnalysis:  # every video is analyzed before the workspace (ANALYZE screen)
        a.workspace.startAnalysis()
        wait(lambda: not a.workspace.needsAnalysis, 300)
    a.workspace.route()
    pump(0.6)


def put_back():
    """The file on screen exactly as it was first set up: settings, face choices, captions, History."""
    d = a.workspace.doc
    if d is None:
        return
    if d.path not in BASE:
        BASE[d.path] = (copy.deepcopy(d.history), d.pos)
        return
    history, pos = BASE[d.path]
    d.history = copy.deepcopy(history)
    a.workspace._restore(pos)


def reset_workspace(name, tab=None):
    def go():
        ws: Any = a.workspace  # (its properties are QML-driven: pyright sees them as Property objects)
        ws.shuttle(0)
        ws.endReveal()
        ws.previewOn = False
        a.studio.setPref("analyze_auto", False)
        open_doc(name)
        put_back()
        ws = find("workspaceScreen")
        if ws is not None:
            ws.setProperty("tool", "select")
        if tab is not None:
            panel = find("rightPanel")
            if panel is not None:
                panel.setProperty("tab", tab)
        pump(0.3)

    return go


def reset_analyze():
    """The ANALYZE screen of a video never analyzed (its own copy, so the other states' analysis is not used)."""
    a.studio.setPref("analyze_auto", False)
    a.workspace.previewStop()
    open_doc("walk.mp4", analyze=False)
    if a.workspace.analyzing:
        a.workspace.cancelAnalysis()
        wait(lambda: not a.workspace.analyzing, 30)
    a.workspace.route()
    pump(0.3)


def reset_analyze_options():
    reset_analyze()
    screen = find("analyzeScreen")
    if screen is not None:
        screen.setProperty("moreOptions", True)
        pump(0.2)


def reset_analyzing():
    """The ANALYZE screen while it runs, started automatically (so "Change settings" shows)."""
    reset_analyze()
    ws: Any = a.workspace  # (its properties are QML-driven: pyright sees them as Property objects)
    ws.start_analysis(ws.doc, auto=True)
    wait(lambda: ws.analysisJob.get("status") == "running", 30)
    pump(0.6)


def reset_area(name):
    """A file with one area, selected (its handles and PROPERTIES > AREA)."""

    def go():
        reset_workspace(name, 0)()
        ws: Any = a.workspace  # (its properties are QML-driven: pyright sees them as Property objects)
        if not ws.areaList:
            w, h = ws.pictureWidth, ws.pictureHeight
            ws.addArea(w * 0.62, h * 0.18, w * 0.82, h * 0.42)
        ws.selectedArea = ws.areaList[0]["id"]
        pump(0.3)

    return go


def reset_screen(screen):
    def go():
        a.studio.go(screen)
        pump(0.3)

    return go


def with_popup(base, opener):
    """A state with a pop-up open: base state, then open it; only the pop-up's controls are clicked."""

    def go():
        base()
        opener()
        pump(0.4)

    return go


def open_menu(menu_name):
    def go():
        for n in walk():  # (Repeater delegates are not found by findChildren)
            o = n.item
            if n.cls == "MenuButton" and o.property("menuName") == menu_name:
                p = o.mapToScene(QPointF(o.width() / 2, o.height() / 2)).toPoint()
                qt_dialogs_only(a.window)  # before every click
                QTest.mouseClick(a.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
                return

    return go


def call_qml(name, method, *args):
    def go():
        QMetaObject.invokeMethod(find(name), method, *args)

    return go


def popup_scope():
    """The newest open pop-up's item (Menu, palette, sheet...)."""
    items = overlay_popups()
    return items[-1] if items else None


def palette_open():
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QCoreApplication.sendEvent(a.window, QKeyEvent(kind, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier))


def sheet_open():
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QCoreApplication.sendEvent(a.window, QKeyEvent(kind, Qt.Key.Key_Slash, Qt.KeyboardModifier.ControlModifier))


def inspector_open():
    from PySide6.QtCore import Q_ARG

    QMetaObject.invokeMethod(find("inspector"), "show", Q_ARG("QVariant", str(MEDIA / "faces.jpg")))


def prepare_queue():
    if a.queue._model.rows:
        return
    a.queue.addFiles([str(MEDIA / "faces.jpg"), str(MEDIA / "walk.mp4")])
    pump(0.5)


def queue_state():
    prepare_queue()
    a.studio.go("queue")
    pump(0.3)


def make_captions():
    if not (MEDIA / "speech.mp4").exists() or not a.captions.available:
        return False
    reset_workspace("speech.mp4")()
    if not a.captions.hasCaptions:
        a.captions.generate("")
        wait(lambda: a.captions.hasCaptions and not a.workspace.busy, 300)  # (they fill in while being made)
        BASE.pop(cast(Any, a.workspace).doc.path, None)
        put_back()  # the starting point of this file now has its captions
    return a.captions.hasCaptions


STATES = [
    ("Home", reset_screen("home"), None),
    ("ANALYZE screen", reset_analyze, None),
    ("ANALYZE screen, MORE OPTIONS", reset_analyze_options, None),
    ("ANALYZE screen, analyzing", reset_analyzing, None),
    ("Export queue", queue_state, None),
    ("Settings", reset_screen("settings"), None),
    ("Guide", reset_screen("guide"), None),
    ("About", reset_screen("about"), None),
    ("Privacy", reset_screen("privacy"), None),
    ("Licences", reset_screen("licences"), None),
    ("Workspace: photo", reset_workspace("faces.jpg", 0), None),
    ("Workspace: video, PROPERTIES", reset_workspace("walk.mp4", 0), None),
    ("Workspace: photo, an AREA selected", reset_area("faces.jpg"), None),
    ("Workspace: video, an AREA selected", reset_area("walk.mp4"), None),
    ("Workspace: video, TRANSCRIPT", reset_workspace("speech.mp4", 1), "captions"),
    ("Workspace: video, TEXT STYLE", reset_workspace("speech.mp4", 2), "captions"),
    ("Menu: File", with_popup(reset_workspace("walk.mp4", 0), open_menu("File")), "popup"),
    ("Menu: Edit", with_popup(reset_workspace("walk.mp4", 0), open_menu("Edit")), "popup"),
    ("Menu: View", with_popup(reset_workspace("walk.mp4", 0), open_menu("View")), "popup"),
    ("Menu: Help", with_popup(reset_workspace("walk.mp4", 0), open_menu("Help")), "popup"),
    ("Command search (Ctrl K)", with_popup(reset_workspace("walk.mp4", 0), palette_open), "popup"),
    ("Keyboard shortcuts (Ctrl /)", with_popup(reset_workspace("walk.mp4", 0), sheet_open), "popup"),
    ("Inspect hidden data", with_popup(reset_screen("home"), inspector_open), "popup"),
]


# ---------- the audit ----------
def diff(before, after, noisy):
    (bi, bs), (ai, as_) = before, after
    changed_state = [k for k in set(bs) | set(as_) if bs.get(k) != as_.get(k) and k not in noisy]
    changed_items = [k for k in set(bi) | set(ai) if bi.get(k) != ai.get(k) and k not in noisy]
    return changed_state, changed_items, bs, as_, bi, ai


def summarize(changed_state, changed_items, bs, as_, bi, ai):
    words = []
    for k in sorted(changed_state):
        if k == "prefs":
            b, n = json.loads(bs.get(k) or "{}"), json.loads(as_.get(k) or "{}")
            keys = [x for x in set(b) | set(n) if b.get(x) != n.get(x)]
            words.append("setting " + ", ".join(f"{x}={n.get(x)}" for x in sorted(keys))[:120])
        elif not k.endswith(("mainFrame", "revealFrame", "model")):
            bv, av = str(bs.get(k))[:40], str(as_.get(k))[:40]
            words.append(f"{k}: {bv} → {av}")
    new = [k for k in changed_items if k not in bi]
    gone = [k for k in changed_items if k not in ai]
    popups = sorted({k.split("/")[-1].split("#")[0] for k in new if "Popup" in k or "Menu" in k or "Dialog" in k})
    if popups:
        words.append("opened " + ", ".join(p for p in popups[:3]))
    if not words:
        words.append(
            f"interface changed ({len(new)} shown, {len(gone)} hidden, {len(changed_items) - len(new) - len(gone)} changed)"
        )
    return "; ".join(words)[:220]


def scope_nodes(kind):
    """The walk, with the controls of this state marked: a pop-up's own controls, or the window without pop-ups."""
    scope = popup_scope() if kind == "popup" else None
    if kind == "popup" and scope is None:
        return None
    nodes = walk(scope)
    if kind != "popup":  # pop-ups have their own states
        for n in nodes:
            if "/QQuickOverlay" in n.path or "PopupItem" in n.path:
                n.inside = False
    return nodes


def restore(setup):
    QTest.mouseMove(a.window, QPoint(a.window.width() - 3, a.window.height() - 3))  # no hover tip left open
    close_popups()
    escape()
    if not a.window.isVisible():  # the window's own Close button was clicked
        a.window.show()
        pump(0.2)
    qt_dialogs_only(a.window)
    setup()
    qt_dialogs_only(a.window)


LAST_CLICK = [None, 0.0]
DOUBLE_CLICK = QGuiApplication.styleHints().mouseDoubleClickInterval() / 1000 + 0.05


def run_state(name, setup, kind, rows):
    if kind == "captions" and not make_captions():
        rows.append((name, "(skipped)", "", "no speech video or no captions pack"))
        return
    restore(setup)
    find_taps()
    nodes = scope_nodes(kind)
    if nodes is None:
        rows.append((name, "(skipped)", "", "the pop-up did not open"))
        return
    groups = {}
    seen = {}
    for n in clickables(nodes):
        label = describe(n.item)
        parent_kind = n.path.rsplit("/", 2)[0].rsplit("#", 1)[0]
        k = seen[(n.cls, label)] = seen.get((n.cls, label), -1) + 1
        groups.setdefault((n.cls, label, parent_kind), []).append((n.path, k))
    targets = [(key, path, len(paths)) for key, paths in groups.items() for path in paths[:PER_GROUP]]
    found = sum(len(v) for v in groups.values())
    print(f"\n== {name}: {len(targets)} controls to click ({found} found)", flush=True)
    for (c, label, _), (target_path, nth), count in targets:
        restore(setup)
        nodes = scope_nodes(kind) or []
        now = clickables(nodes, anywhere=True)
        n = next((x for x in now if x.path == target_path), None)
        if n is None:
            same = [x for x in now if x.cls == c and describe(x.item) == label]
            n = same[nth] if nth < len(same) else None
        shown = f"{c} “{label}”" + (f" (1 of {count} alike)" if count > PER_GROUP else "")
        if label in PICKERS and PICKER_STATES.get(label, name) in name:
            rows.append((name, shown, "not clicked", "opens a file picker (it would wait for an answer)"))
            print(f"  skipped   {shown}  (file picker)", flush=True)
            continue
        if n is None:
            rows.append((name, shown, "gone", "not there after setting the screen up again"))
            print(f"  gone      {shown}", flush=True)
            continue
        it = n.item
        if not bring_into_view(it):
            rows.append((name, shown, "out of view", "cut off by its panel even after scrolling"))
            print(f"  out of view {shown}", flush=True)
            continue
        nodes = walk(popup_scope() if kind == "popup" else None)
        pt = it.mapRectToScene(it.boundingRect()).center()
        top = topmost(nodes, pt)
        if top is not None and top is not it and it not in ancestors(top) and top not in ancestors(it):
            rows.append((name, shown, "COVERED", f"a {cls(top)} “{describe(top)}” gets the click"))
            print(f"  COVERED   {shown}  {rows[-1][3]}", flush=True)
            continue
        first = snapshot(nodes)
        pump(0.2)
        before = snapshot()
        noise = diff(first, before, set())
        noisy = set(noise[0]) | set(noise[1])
        OUTSIDE.clear()
        NOTICES.clear()
        focus_before = a.window.activeFocusItem()
        # Two clicks on the same spot within the double-click time make a DOUBLE click (a MouseArea then sends no
        # "clicked"): wait it out when this control's centre is where the last one was clicked.
        last_pt, last_t = LAST_CLICK
        if last_pt is not None and (last_pt - pt).manhattanLength() < 8:
            pump(max(0.0, DOUBLE_CLICK - (time.time() - last_t)))
        qt_dialogs_only(a.window)  # before every click: whatever the last one made is Qt's own dialog
        QTest.mouseClick(a.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pt.toPoint())
        LAST_CLICK[:] = [pt, time.time()]
        pump()
        after = snapshot()
        cs, ci, *rest = diff(before, after, noisy)
        if OUTSIDE:
            rows.append((name, shown, "outside", "; ".join(f"{k} {Path(v).name if v else ''}" for k, v in OUTSIDE)))
        elif NOTICES:
            rows.append((name, shown, "works", "message: " + NOTICES[-1][:120]))
        elif cs or ci:
            rows.append((name, shown, "works", summarize(cs, ci, *rest)))
        elif a.window.activeFocusItem() is not focus_before and (
            it.inherits("QQuickTextInput") or it.inherits("QQuickTextEdit")
        ):
            rows.append((name, shown, "works", "text field takes the typing"))
        else:
            rows.append((name, shown, "NO EFFECT", ""))
        print(f"  {rows[-1][2]:9} {shown}  {rows[-1][3][:100]}", flush=True)


def main():
    # labels hold arrows; the Windows console is cp1252
    cast(io.TextIOWrapper, sys.stdout).reconfigure(encoding="utf-8", errors="replace")
    rows = []
    for name, setup, kind in STATES:
        if ONLY and not any(o.lower() in name.lower() for o in ONLY):
            continue
        try:
            run_state(name, setup, kind, rows)
        except Exception as e:  # report and go on with the next screen
            import traceback

            traceback.print_exc()
            rows.append((name, "(state failed)", "ERROR", repr(e)[:200]))
    counts = {}
    for r in rows:
        counts[r[2]] = counts.get(r[2], 0) + 1
    lines = [
        "# Click audit: every clickable control",
        "",
        f"Made by `tools/click_audit.py` on {time.strftime('%Y-%m-%d %H:%M')} (offscreen, developer mode, synthetic "
        "media). Each control was clicked once with a real mouse event after the screen was set up again.",
        "",
        "Totals: " + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())),
        "",
        "| Screen | Control | Result | What happened |",
        "|---|---|---|---|",
    ]
    lines += [f"| {s} | {c} | {r} | {w} |".replace("\n", " ") for s, c, r, w in rows]
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n" + lines[4])
    print("report:", REPORT)
    from hard_exit import hard_exit  # (os._exit still ran Qt / OpenCV DLL shutdown code: exit 139)

    remove_temp_folders()  # (the hard exit skips atexit)
    hard_exit(0)


main()
