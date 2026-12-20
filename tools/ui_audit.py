"""Developer tool: the UI layout audit. Starts the app (offscreen, synthetic media only, its own data folder) on
simulated screens, visits every screen, panel, tab, dialog, menu and pop-up, walks the whole QML item tree and flags:

  text-cut-off          text elided, or running past its own box / its panel / the window where it is clipped
  label-too-wide        a control's label wider than the control
  off-screen            a control partly or fully outside the window, or cut off by its panel (not a scroll area)
  covered               another item gets the click at the control's centre
  too-small             a click area under 24 x 24 px
  no-size               a visible control of zero or negative size
  overlap               two sibling controls / texts overlapping
  squashed              a control clearly smaller than its own size (implicit width / height)
  icon-stretched        an icon not square
  main-button-shape     a main button that is not rounded (corner = the smaller of Theme.radiusPrimary and half its height)
  popup-off-screen      a menu, dialog, tooltip or pop-up partly outside the window

Elided text is allowed only where chosen on purpose AND the full text shows on hover: tools/ui_audit_allow.json
(one entry per place, with the reason).

The matrix (simulated with Qt's offscreen platform: a screen of the logical size, its device pixel ratio = Windows
scaling): screens 1280x720, 1366x768, 1536x864, 1920x1080, 2560x1440, 3840x2160 at 100/125/150/175/200% where Windows
offers that scaling (logical size at least 1024 x 600), the app's minimum window, text size 1.0 / 1.25 / 1.5 (Windows
"Make text bigger": REDACTSTUDIO_TEXT_SCALE), the dark theme and a contrast theme (REDACTSTUDIO_HIGH_CONTRAST + REDACTSTUDIO_SYS_COLORS), the window
maximised (screen minus the taskbar) and snapped to half the screen (never smaller than the app's minimum).

Run:  .venv\\Scripts\\python tools/ui_audit.py             fast mode (check.py): minimum size, 1366x768 and 1920x1080
                                                          at 100% and 150%; exits 1 on any problem not allowed
      .venv\\Scripts\\python tools/ui_audit.py --full      the whole matrix, report in reports/ui-audit/index.html
      ... --states "Home,Settings"   only these states     ... --jobs 4   processes at once
      ... --only "911x512|text 1.5x"  only the windows whose label holds one of these (development)
      ... --baseline <old results.json>   also before / after pictures of every fixed problem (reports/ui-audit/fixed)
"""

from __future__ import annotations

import atexit
import html
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import weakref
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "reports" / "ui-audit"
ALLOW = ROOT / "tools" / "ui_audit_allow.json"
TASKBAR = 48  # Windows' taskbar, in logical pixels (it scales with the screen)
PRIMARY_RADIUS = 18  # Theme.radiusPrimary: main buttons are pills up to this corner
MIN_W, MIN_H = 1120, 720  # Main.qml: minimumWidth / minimumHeight (when the screen is big enough)

SCREENS = [(1280, 720), (1366, 768), (1536, 864), (1920, 1080), (2560, 1440), (3840, 2160)]
SCALES = [1.0, 1.25, 1.5, 1.75, 2.0]
TEXT_SCALES = [1.0, 1.25, 1.5]


def offered(w, h, scale):
    """Windows offers a scaling only while the screen stays at least about 1024 x 600 logical pixels."""
    return w / scale >= 1024 and h / scale >= 600


def windows_for(lw, lh, full):
    """The window sizes on a screen of lw x lh logical pixels: maximised, snapped to half, the app's minimum."""
    aw, ah = lw, lh - TASKBAR
    mw, mh = min(MIN_W, aw), min(MIN_H, ah)
    sizes = [("maximised", aw, ah)]
    if full:
        sizes.append(("snapped half", max(aw // 2, mw), ah))
        sizes.append(("minimum", mw, mh))
    seen, out = set(), []
    for label, w, h in sizes:
        if (w, h) not in seen:
            seen.add((w, h))
            out.append((label, int(w), int(h)))
    return out


def configs(full):
    """Each config = one app process: a screen (logical size, scaling), a text scale, a theme, its window sizes."""
    out = []
    if not full:
        for (w, h), scale in [((1920, 1080), 1.0), ((1366, 768), 1.0), ((1366, 768), 1.5), ((1920, 1080), 1.5)]:
            lw, lh = round(w / scale), round(h / scale)
            out.append(dict(screen=[w, h], scale=scale, logical=[lw, lh], text=1.0, contrast=False,
                            windows=windows_for(lw, lh, False), hover=False))  # fmt: skip
        out[0]["windows"] = [("minimum", MIN_W, MIN_H)] + out[0]["windows"]
        return out
    # Qt lays the interface out in logical pixels: the same logical window, text size and theme gives the same layout
    # at any scaling. Each such window runs once, at the first scaling that has it (every scaling still runs).
    seen = set()
    for text in TEXT_SCALES:
        for contrast in (False, True):
            for w, h in SCREENS:
                for scale in SCALES:
                    if not offered(w, h, scale) and not (w, h, scale) == (1366, 768, 1.5):
                        continue
                    lw, lh = round(w / scale), round(h / scale)
                    windows = []
                    for win in windows_for(lw, lh, True):
                        k = (win[1], win[2], text, contrast)
                        if k not in seen:
                            seen.add(k)
                            windows.append(win)
                    if windows:
                        out.append(dict(screen=[w, h], scale=scale, logical=[lw, lh], text=text, contrast=contrast,
                                        windows=windows, hover=text == 1.0 and not contrast))  # fmt: skip
    return out


def label_of(cfg, window=None):
    w, h = cfg["screen"]
    s = f"{w}x{h} @{round(cfg['scale'] * 100)}%, text {cfg['text']:g}x, {'contrast' if cfg['contrast'] else 'dark'}"
    if window:
        s += f", {window[0]} {window[1]}x{window[2]}"
    return s


# Dialogs already switched to Qt's own (weak, so a dialog Qt deletes is forgotten; a missed one is only set again).
_QT_DIALOGS_DONE: Any = weakref.WeakSet()


def qt_dialogs_only(win: Any) -> None:
    """Qt's own file dialogs, never the system's: the system's dialog waits for an answer and would hang the audit.

    Called at start-up AND before every step that can open a dialog or show a new screen or state, because a dialog
    made later (a Loader, a screen loaded after start) is not in the window yet at start-up. Cheap: a dialog already
    switched is skipped.
    """
    from PySide6.QtCore import QObject
    from PySide6.QtQml import QQmlEngine, QQmlExpression

    for o in win.findChildren(QObject):
        name = o.metaObject().className()
        if ("FileDialog" in name or "FolderDialog" in name) and o not in _QT_DIALOGS_DONE:
            QQmlExpression(QQmlEngine.contextForObject(o), o, "options = options | 8").evaluate()
            _QT_DIALOGS_DONE.add(o)


# =====================================================================================================================
# The worker: one app process, one screen. Everything below runs only with --worker.
# =====================================================================================================================


def worker(spec_path):
    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "tools"))

    from PySide6.QtCore import QCoreApplication, QEvent, QMetaObject, QObject, QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QKeyEvent, QPainter, QPen
    from PySide6.QtTest import QTest

    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, True)
    import make_test_media as media

    import core
    from studio import remember
    from studio.app import App
    from studio.platform import current as os_layer

    outside = []
    os_layer.open_path = lambda p: outside.append(p)
    os_layer.show_in_folder = lambda p: outside.append(p)

    a = App(["ui-audit"])
    a.studio.setPref("tutorial_seen", True)
    a.studio.setPref("advanced", True)
    a.studio.markWhatsNewSeen()
    try:
        a.engine.quit.disconnect()
    except (RuntimeError, TypeError):
        pass
    win = a.window
    win.setX(0)
    win.setY(0)
    out_dir = Path(spec["out"])
    shots = out_dir / "shots"
    shots.mkdir(parents=True, exist_ok=True)

    # ---------- synthetic media with worst-case names ----------
    work = Path(spec["media"])
    long_photo = work / "IMG_20261104_183512_the_very_long_name_a_phone_gives_a_burst_photo_of_the_school_trip_0047.png"
    long_video = work / "VID_20261104_191201_a_very_long_video_file_name_from_a_phone_camera_at_the_lake_0002.mp4"
    unanalyzed = work / "fresh" / "VID_20261104_200015_another_long_video_file_name_never_analyzed_yet_0003.mp4"

    def pump(sec=0.25):
        end = time.time() + sec
        while time.time() < end:
            QCoreApplication.processEvents()
            time.sleep(0.005)

    def wait(cond, sec=60):
        end = time.time() + sec
        while time.time() < end and not cond():
            QCoreApplication.processEvents()
            time.sleep(0.01)
        return cond()

    def find(name: str) -> Any:  # (QML objects: their own properties are checked at run time, not by pyright)
        return win.findChild(QObject, name)

    def cls(o):
        return o.metaObject().className().split("_QML")[0]

    for kind in ("photos", "videos", "any", "projects"):
        remember.save_folder(kind, work)
    from PySide6.QtQml import QQmlEngine, QQmlExpression

    qt_dialogs_only(win)  # at load (and again before each state, below)

    # ---------- walking the item tree ----------
    def root():
        return win.contentItem().parentItem() or win.contentItem()

    def walk():
        out = []

        def go(it, path, op, depth):
            if not it.isVisible() or it.opacity() <= 0.01:
                return
            op *= it.opacity()
            out.append((it, path, op))
            kids = list(enumerate(it.childItems()))
            kids.sort(key=lambda k: (k[1].z(), k[0]))
            for i, ch in kids:
                name = ch.objectName()
                go(ch, f"{path}/{cls(ch)}{':' + name if name else ''}#{i}", op, depth + 1)

        go(root(), "root", 1.0, 0)
        return out

    def scene_rect(it):
        r = it.mapRectToScene(
            QRectF(0, 0, it.width(), it.height())
        )  # (its box: a text input's bounding rect is its text)
        return [r.x(), r.y(), r.width(), r.height()]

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

    def own_words(it):
        for name in ("text", "tip", "label", "menuName", "title", "name", "iconName"):
            if it.metaObject().indexOfProperty(name) >= 0:
                v = it.property(name)
                if isinstance(v, str) and v.strip():
                    return v.strip().replace("\n", " ")[:80]
        try:
            from PySide6.QtQml import QQmlProperty

            acc = QQmlProperty(it, "Accessible.name", QQmlEngine.contextForObject(it)).read()
            if isinstance(acc, str) and acc.strip():
                return acc.strip()[:80]
        except Exception:
            pass
        return ""

    def describe(it):
        """A readable name: its own words, else its parent's, else its text; with what kind of thing it is."""
        words = own_words(it)
        if not words and it.parentItem() is not None:
            words = own_words(it.parentItem())
        if not words:
            for scope in (it, it.parentItem()):
                if scope is not None:
                    t = first_text(scope)
                    if t:
                        words = t.strip().replace("\n", " ")[:80]
                        break
        kind = cls(it)
        if kind.startswith("QQuick") and it.parentItem() is not None:
            kind = f"{kind[6:]} in {cls(it.parentItem())}"
        name = it.objectName()
        return f'{kind}{" " + name if name else ""} "{words}"' if words else f"{kind}{' ' + name if name else ''}"

    # The items with a TapHandler. Collected again each time the scene is checked (a dialog, a menu or a delegate
    # made later has its own handler). The item itself is kept in the dict, so its id cannot be reused meanwhile.
    taps: dict[int, Any] = {}

    def collect_taps() -> None:
        taps.clear()
        for h in cast(list[Any], win.findChildren(QObject)):
            if cls(h) == "QQuickTapHandler" and h.parentItem() is not None:
                owner = h.parentItem()
                taps[id(owner)] = owner

    def takes_clicks(it):
        return bool(it.acceptedMouseButtons() & Qt.MouseButton.LeftButton) or id(it) in taps

    # (TimeGestures: the timeline's wheel and pinch layers. Pointer handlers make Qt mark an item as taking mouse
    # buttons, but a WheelHandler never accepts a click: clicks go through to the ruler and the lanes.)
    NOT_CONTROLS = ("QQuickOverlay", "QQuickDropArea", "ResizeEdges", "Edge", "QQuickFlickable", "QQuickListView",
                    "QQuickGridView", "QQuickPopupItem", "TitleBar", "DropOverlay", "PanelHandle", "Edges",
                    "TimeGestures")  # fmt: skip
    CONTROLS = ("PrimaryButton", "QuietButton", "IconButton", "Segmented", "AppSwitch", "AppCheck", "AppCombo",
                "AppSlider", "ScrubField", "MenuButton", "Kbd")  # fmt: skip

    def is_control(it, c):
        if c.startswith(NOT_CONTROLS) or it.inherits("QQuickText"):
            return False
        return takes_clicks(it) or it.inherits("QQuickTextInput") or it.inherits("QQuickTextEdit")

    def clip_chain(it):
        """The clipping ancestors (nearest first)."""
        out, q = [], it.parentItem()
        while q is not None:
            if q.clip():
                out.append(q)
            q = q.parentItem()
        return out

    def scrolls(it):
        """(across, down): whether a scroll area around this item can bring it into view that way."""
        sx = sy = False
        q = it.parentItem()
        while q is not None:
            if q.inherits("QQuickFlickable"):
                sx = sx or q.property("contentWidth") > q.width() + 1
                sy = sy or q.property("contentHeight") > q.height() + 1
            q = q.parentItem()
        return sx, sy

    def flick_of(q):
        if q.inherits("QQuickFlickable"):
            return q
        p = q.parentItem()
        return p if p is not None and p.inherits("QQuickFlickable") else None

    def cut_by(rect, it, tol=1.5):
        """What cuts this rectangle off: ("window", side) / ("panel", ancestor) / None. A scroll area's viewport only
        counts across the way it cannot scroll."""
        x, y, w, h = rect
        W, H = win.width(), win.height()
        out_x = x < -tol or x + w > W + tol
        out_y = y < -tol or y + h > H + tol
        if out_x or out_y:
            sx, sy = scrolls(it)
            if (out_x and not sx) or (out_y and not sy):
                return ("window", None)  # (beyond the window where no scroll area brings it back)
        for q in clip_chain(it):
            qx, qy, qw, qh = scene_rect(q)
            out_x = x < qx - tol or x + w > qx + qw + tol
            out_y = y < qy - tol or y + h > qy + qh + tol
            if not (out_x or out_y):
                continue
            f = flick_of(q)
            if f is not None:
                scrolls_x = f.property("contentWidth") > f.width() + 1
                scrolls_y = f.property("contentHeight") > f.height() + 1 or f.property("contentHeight") <= 0
                if (out_x and not scrolls_x) or (out_y and not scrolls_y and f.property("contentHeight") > 0):
                    return ("panel", q)
                continue
            return ("panel", q)
        return None

    def topmost(nodes, pt, modal_scope):
        for it, _, _op in reversed(nodes):
            if not it.isEnabled() or it.inherits("QQuickText") or not takes_clicks(it):
                continue
            c = cls(it)
            if c == "QQuickOverlay" and not modal_scope:
                continue
            if c in ("Tip",) or it.inherits("QQuickToolTip") or any(cls(q) == "Toast" for q in [it, *chain(it)]):
                continue  # tooltips and the message at the bottom come and go: they never block for long
            local = it.mapFromScene(pt)
            if 0 <= local.x() <= it.width() and 0 <= local.y() <= it.height():
                if any(not (0 <= q.mapFromScene(pt).x() <= q.width() and 0 <= q.mapFromScene(pt).y() <= q.height())
                       for q in clip_chain(it)):  # fmt: skip
                    continue
                return it
        return None

    def related(a_, b):
        if a_ is b:
            return True
        q = a_.parentItem()
        while q is not None:
            if q is b:
                return True
            q = q.parentItem()
        q = b.parentItem()
        while q is not None:
            if q is a_:
                return True
            q = q.parentItem()
        return False

    def chain(it):
        out, q = [], it.parentItem()
        while q is not None:
            out.append(q)
            q = q.parentItem()
        return out

    def top_path(it, depth=4):
        """The last few ancestors of an item, for the report."""
        parts, q = [], it
        while q is not None and len(parts) < depth:
            name = q.objectName()
            parts.append(cls(q) + (":" + name if name else ""))
            q = q.parentItem()
        return " < ".join(parts)

    def popup_items(nodes):
        return [it for it, _, _ in nodes if it.inherits("QQuickPopupItem")]

    def text_paint_rect(t):
        """Where a Text item's letters really are (scene), from its content size and alignment."""
        x, y, w, h = scene_rect(t)
        cw, ch = t.property("contentWidth") or 0, t.property("contentHeight") or 0
        # (the alignment enums can't be read from Python: QML hands them over as numbers)
        ctx = QQmlEngine.contextForObject(t) or a.engine.rootContext()
        ha = int(QQmlExpression(ctx, t, "effectiveHorizontalAlignment").evaluate()[0] or 1)
        va = int(QQmlExpression(ctx, t, "verticalAlignment").evaluate()[0] or 32)
        px = x if ha & 1 or ha & 8 else (x + w - cw if ha & 2 else x + (w - cw) / 2)
        py = y if va & 32 else (y + h - ch if va & 64 else y + (h - ch) / 2)
        return [px, py, cw, ch]

    allow = json.loads(ALLOW.read_text(encoding="utf-8")) if ALLOW.exists() else []

    def allowed(kind, path, text):
        for e in allow:
            if e.get("kind") not in (None, kind):
                continue
            if e.get("path") and e["path"] not in path:
                continue
            if e.get("text") and e["text"] not in (text or ""):
                continue
            if e.get("regex") and not re.search(e["regex"], (text or "").strip(), re.IGNORECASE):
                continue
            return True
        return False

    def texts_in(it, depth=4):
        out = []
        if it.inherits("QQuickText"):
            t = it.property("text")
            if isinstance(t, str):
                out.append(t)
        if depth:
            for c in it.childItems():
                out += texts_in(c, depth - 1)
        return out

    hover_seen: dict[tuple[Any, str], bool] = {}  # (item, text) -> the answer: each one is hovered once per run
    # (the item itself is the key, not its id: the key keeps it alive, so no other item can take its place)

    def shows_on_hover(it, text):
        """Allowed shortening must show the whole text on hover: the mouse goes there; a tooltip with it must open."""
        key = (it, text)
        if key in hover_seen:
            return hover_seen[key]
        hover_seen[key] = answer = _shows_on_hover(it, text)
        return answer

    def _shows_on_hover(it, text):
        pt = it.mapToScene(QPointF(it.width() / 2, it.height() / 2))
        if not (0 <= pt.x() < win.width() and 0 <= pt.y() < win.height()) or any(
            not (0 <= q.mapFromScene(pt).x() <= q.width() and 0 <= q.mapFromScene(pt).y() <= q.height())
            for q in clip_chain(it)
        ):
            return True  # (out of view now, or scrolled out of its list: checked when it is in view)
        QTest.mouseMove(win, pt.toPoint())
        want = text.strip()[:24]
        ok = False
        end = time.time() + 1.2
        while time.time() < end and not ok:
            QCoreApplication.processEvents()
            time.sleep(0.02)
            for p in popup_items(walk()):
                if any(want in t for t in texts_in(p)):
                    ok = True
                    break
        QTest.mouseMove(win, win.contentItem().mapToScene(QPointF(1, win.height() - 2)).toPoint())
        pump(0.05)
        return ok

    def check(state):
        """Every problem on screen now: [(kind, what, rect, path)]."""
        collect_taps()
        nodes = walk()
        found = []
        W, H = win.width(), win.height()
        popups = popup_items(nodes)
        # An open dialog, menu or palette is what can be clicked now: what is behind it is checked without it
        # (tooltips and the message at the bottom are not counted: they come and go)
        open_ = [p for p in popups if p.parent() is not None and cls(p.parent()) not in ("Tip", "Toast")
                 and not p.parent().inherits("QQuickToolTip")]  # fmt: skip
        modal_scope = open_[-1] if open_ else None
        by_parent = {}
        hover_checks = []  # allowed shortened texts: their whole text must show on hover (checked at the end)
        for it, path, op in nodes:
            c = cls(it)
            if op < 0.05 or c in ("Tip",) or "Skeleton" in c:
                continue
            r = scene_rect(it)
            # --- text ---
            if it.inherits("QQuickText"):
                text = it.property("text") or ""
                if not isinstance(text, str) or not text.strip():
                    continue
                if it.property("truncated"):
                    if not allowed("text-cut-off", path, text):
                        found.append(("text-cut-off", f'"{text[:70]}" is shortened with "..."', r, path))
                    elif len(hover_checks) < 6:
                        hover_checks.append((it, path, text, r))
                    continue
                pr = text_paint_rect(it)
                cut = cut_by(pr, it)
                if cut is not None:
                    where = "the window" if cut[0] == "window" else f"its {cls(cut[1])}"
                    if not allowed("text-cut-off", path, text):
                        found.append(("text-cut-off", f'"{text[:70]}" runs past {where}', pr, path))
                    continue
                parent = it.parentItem()
                if parent is not None and pr[2] > 0:
                    host = parent
                    while host is not None and not is_control(host, cls(host)) and cls(host) not in CONTROLS:
                        host = (
                            host.parentItem()
                            if host.parentItem() is not None
                            and cls(host).startswith(("QQuickItem", "QQuickRow", "Caps", "Txt"))
                            else None
                        )
                    if host is not None and cls(host) in CONTROLS:
                        hx, hy, hw, hh = scene_rect(host)
                        if pr[0] < hx - 2 or pr[0] + pr[2] > hx + hw + 2:
                            if not allowed("label-too-wide", path, text):
                                found.append(
                                    (
                                        "label-too-wide",
                                        f'"{text[:50]}" is wider than its {cls(host)}',
                                        [hx, hy, hw, hh],
                                        path,
                                    )
                                )
                by_parent.setdefault(parent, []).append((it, pr, path, text))
                continue
            # --- icons, the main button ---
            if c == "Icon" and abs(it.width() - it.height()) > 0.5:
                found.append(
                    ("icon-stretched", f"icon {it.property('name')} is {it.width():.0f} x {it.height():.0f}", r, path)
                )
            if c == "PrimaryButton":
                bg = it.property("background")
                want = min(PRIMARY_RADIUS, it.height() / 2)
                if bg is not None and abs(float(bg.property("radius") or 0) - want) > 0.01:
                    found.append(
                        ("main-button-shape", f"main button {describe(it)}: corner {bg.property('radius')}", r, path)
                    )
            # --- controls ---
            if not is_control(it, c) or not it.isEnabled():
                continue
            if any(cls(q) == "Toast" for q in chain(it)):
                continue  # the message at the bottom: it goes away by itself (a click only closes it early)
            if c not in CONTROLS and any(cls(q) in CONTROLS for q in chain(it)):
                continue  # a part of one of our controls (a switch's track...): the control itself is checked
            if it.inherits("QQuickTextInput") and not it.inherits("QQuickTextField") and it.parentItem() is not None:
                it = it.parentItem()  # a bare text input sits in its field: the field is what is clicked
                r = scene_rect(it)
            name = describe(it)
            if r[2] <= 0 or r[3] <= 0:
                found.append(("no-size", f"{name} has no size", r, path))
                continue
            cut = cut_by(r, it, tol=2)
            if cut is not None:
                where = "the window" if cut[0] == "window" else f"its {cls(cut[1])}"
                if not allowed("off-screen", path, name):
                    found.append(("off-screen", f"{name} is cut off by {where}", r, path))
                continue
            if it.inherits("QQuickMouseArea") and it.parentItem() is not None and cls(it.parentItem()) == "TitleBar":
                continue  # the empty title bar: drag to move the window (not a button)
            pt = it.mapToScene(QPointF(it.width() / 2, it.height() / 2))
            if any(not (0 <= q.mapFromScene(pt).x() <= q.width() and 0 <= q.mapFromScene(pt).y() <= q.height())
                   for q in clip_chain(it)):  # fmt: skip
                continue  # scrolled out of its panel's view: it is checked when it is scrolled into view
            if (r[2] < 23.5 or r[3] < 23.5) and not allowed("too-small", path, name):
                found.append(("too-small", f"{name}: click area {r[2]:.0f} x {r[3]:.0f}", r, path))
            if c in CONTROLS and c not in ("AppSwitch", "AppCheck"):  # (a switch's words wrap: narrower is fine)
                iw, ih = it.implicitWidth(), it.implicitHeight()
                if c in ("QuietButton", "PrimaryButton"):
                    iw = 0  # (narrower than its one-line label is fine: the words wrap and it grows taller)
                if (iw > 0 and it.width() < iw - 2) or (ih > 0 and it.height() < ih - 2):
                    if not allowed("squashed", path, name):
                        found.append(
                            (
                                "squashed",
                                f"{name} is {it.width():.0f} x {it.height():.0f}, needs {iw:.0f} x {ih:.0f}",
                                r,
                                path,
                            )
                        )
            if modal_scope is not None and not related(it, modal_scope):
                continue  # under a dialog: not clickable now, on purpose
            top = topmost(nodes, pt, modal_scope)
            if top is not None and not related(top, it):
                # Partly scrolled out of its panel, or under the window's 6 px resize strip (off when maximised): fine
                # when the part of it that shows (inside its panels, away from the strip) can still be clicked
                vx, vy, vw, vh = r[0], r[1], r[0] + r[2], r[1] + r[3]
                for q in clip_chain(it):
                    qx, qy, qw, qh = scene_rect(q)
                    vx, vy, vw, vh = max(vx, qx), max(vy, qy), min(vw, qx + qw), min(vh, qy + qh)
                partly = vw - vx < r[2] - 2 or vh - vy < r[3] - 2
                if cls(top) == "Edge" or partly:
                    vx, vy, vw, vh = max(vx, 8), max(vy, 8), min(vw, win.width() - 8), min(vh, win.height() - 8)
                    if vw - vx < 8 or vh - vy < 8:
                        top = None  # (only a sliver shows at the window's edge: scroll it into view to click it)
                    for fx in (0.5, 0.2, 0.8) if top is not None else ():
                        for fy in (0.5, 0.2, 0.8):
                            if vw - vx < 8 or vh - vy < 8:
                                continue
                            alt = topmost(nodes, QPointF(vx + fx * (vw - vx), vy + fy * (vh - vy)), modal_scope)
                            if alt is None or related(alt, it):
                                top = None
                                break
                        if top is None:
                            break
            if top is not None and not related(top, it) and not allowed("covered", path, name):
                found.append(("covered", f"{name} is covered by {describe(top)} ({top_path(top)})", r, path))
            if c in CONTROLS or it.inherits("QQuickTextInput"):  # (invisible click areas over a row are normal)
                by_parent.setdefault(it.parentItem(), []).append((it, r, path, name))
        # --- siblings overlapping ---
        for group in by_parent.values():
            for i in range(len(group)):
                for j in range(i + 1, len(group)):
                    (ia, ra, pa, na), (ib, rb, _pb, nb) = group[i], group[j]
                    if related(ia, ib):
                        continue
                    ox = min(ra[0] + ra[2], rb[0] + rb[2]) - max(ra[0], rb[0])
                    oy = min(ra[1] + ra[3], rb[1] + rb[3]) - max(ra[1], rb[1])
                    if ox > 2 and oy > 2 and not allowed("overlap", pa, na):
                        found.append(("overlap", f'"{na[:40]}" overlaps "{nb[:40]}"',
                                      [min(ra[0], rb[0]), min(ra[1], rb[1]), max(ra[0] + ra[2], rb[0] + rb[2]) - min(ra[0], rb[0]),
                                       max(ra[1] + ra[3], rb[1] + rb[3]) - min(ra[1], rb[1])], pa))  # fmt: skip
        # --- allowed shortening: the whole text on hover (not while a dialog or menu is open over it) ---
        if modal_scope is None:
            for it, path, text, r in hover_checks:
                if not shows_on_hover(it, text):
                    found.append(
                        (
                            "text-cut-off",
                            f'"{text[:60]}" is shortened and its whole text does not show on hover',
                            r,
                            path,
                        )
                    )
        # --- pop-ups ---
        for p in popups:
            r = scene_rect(p)
            if r[0] < -1 or r[1] < -1 or r[0] + r[2] > W + 1 or r[1] + r[3] > H + 1:
                popup = p.parent()
                found.append(
                    (
                        "popup-off-screen",
                        f"{cls(popup) if popup else 'pop-up'} {describe(p)} opens partly outside the window",
                        r,
                        "popup:" + (cls(popup) if popup else ""),
                    )
                )
        return found

    # ---------- hovering: tooltips and hover previews must open inside the window ----------
    def hover_pass():
        found = []
        tips = [o for o in win.findChildren(QObject) if cls(o) == "Tip"]
        for t in tips:
            t.setProperty("delay", 0)
        nodes = walk()
        hoverables = [it for it, _, op in nodes if op > 0.05 and it.isEnabled()
                      and (cls(it) in CONTROLS or (it.inherits("QQuickMouseArea") and it.property("hoverEnabled")))]  # fmt: skip
        for it in hoverables[:160]:
            r = scene_rect(it)
            if (
                r[2] <= 0
                or r[3] <= 0
                or r[0] < 0
                or r[1] < 0
                or r[0] + r[2] > win.width()
                or r[1] + r[3] > win.height()
            ):
                continue
            pt = it.mapToScene(QPointF(it.width() / 2, it.height() / 2)).toPoint()
            QTest.mouseMove(win, pt)
            pump(0.03)
            for p in popup_items(walk()):
                pr = scene_rect(p)
                if pr[0] < -1 or pr[1] < -1 or pr[0] + pr[2] > win.width() + 1 or pr[1] + pr[3] > win.height() + 1:
                    found.append(
                        (
                            "popup-off-screen",
                            f"hovering {describe(it)}: {cls(p.parent()) if p.parent() else ''} {describe(p)} opens partly outside the window",
                            pr,
                            "hover:" + describe(it),
                        )
                    )
        QTest.mouseMove(win, win.contentItem().mapToScene(QPointF(2, 2)).toPoint())
        pump(0.05)
        return found

    # ---------- the states ----------
    from engine import caption_style
    from engine import captions as cap
    from studio.captions_ctl import CapDoc

    def close_popups():
        for _ in range(4):
            items = popup_items(walk())
            if not items:
                return
            for it in items:
                if it.parent() is not None:
                    QMetaObject.invokeMethod(it.parent(), "close")
            pump(0.08)

    def key(k, mods=Qt.KeyboardModifier.NoModifier):
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QCoreApplication.sendEvent(win, QKeyEvent(kind, k, mods))

    ws: Any = a.workspace  # (its properties are QML-driven: pyright sees them as Property objects)

    def open_doc(path, analyze=True):
        d = next((x for x in ws.docs_list if x.path == path), None)
        if d is None:
            ws.openFiles([str(path)])
            wait(lambda: ws.doc is not None and ws.doc.path == path and ws.doc.loaded, 60)
        else:
            ws.select(d.id)
            wait(lambda: ws.doc is d and ws.doc.loaded, 30)
        d = ws.doc
        if analyze and d.video and d.analysis is None:
            ws.start_analysis(d)
            wait(lambda: d.analysis is not None, 300)
        ws.route()
        pump(0.4)
        return d

    long_words = ("The northern gate committee announced that every volunteer must register before the"
                  " extraordinarily long weekend festival begins at the international exhibition centre").split()  # fmt: skip

    def with_captions(d):
        if getattr(d, "cap", None) is None or not d.cap.captions:
            words, t = [], 0.1
            while t < d.total / max(d.fps, 1) - 0.3:
                for w in long_words:
                    words.append(cap.Word(" " + w, t, t + 0.12))
                    t += 0.13
            words[3].redacted = True
            style = caption_style.preset("A very long style name for checking the gallery tiles", outline=4.0,
                                         shadow=8.0, glow=10.0, box="rounded")  # fmt: skip
            d.cap = CapDoc(words=words, language="en", captions=cap.build_captions(words, cap.BreakRules(max_chars=60)),
                           style=style)  # fmt: skip
            a.captions._doc_changed()
            ws._push("captions")
        return d

    def workspace_state(path, tab=0, area=False, zoom=None, timeline=None, select_box=False, scroll=None, big=False):
        def go():
            close_popups()
            d = open_doc(path)
            if d.video:
                with_captions(d)
            screen = find("workspaceScreen")
            screen.setProperty("tool", "select")
            panel = find("rightPanel")
            if panel is not None:
                panel.setProperty("tab", tab)
            if timeline is not None:
                screen.setProperty("timelineSize", timeline)
            if area:
                if not ws.areaList:
                    w, h = ws.pictureWidth, ws.pictureHeight
                    ws.addArea(w * 0.62, h * 0.18, w * 0.82, h * 0.42)
                ws.selectedArea = ws.areaList[0]["id"]
            else:
                ws.selectedArea = -1
            if zoom:
                QMetaObject.invokeMethod(screen, "fit")
                pump(0.1)
                for _ in range(zoom):
                    QMetaObject.invokeMethod(
                        screen, "zoomBy", __import__("PySide6.QtCore", fromlist=["Q_ARG"]).Q_ARG("QVariant", 1.5)
                    )
            else:
                QMetaObject.invokeMethod(screen, "fit")
            if select_box:
                QMetaObject.invokeMethod(screen, "selectCaptionBox")
            if big:  # worst-case numbers: 99,999 faces, 10:00:00
                from studio.qtutil import setp

                setp(ws, "hiddenCount", 99999, ws.overlayChanged)
            pump(0.4)
            if scroll is not None:
                scroll_panel(scroll)

        return go

    def scroll_panel(where):
        """Scroll the visible PROPERTIES / TEXT STYLE panel to a section (by objectName or a fraction)."""
        for name in ("textStylePanel", "propertiesScroll", "transcriptPanel"):
            p = find(name)
            if p is None or not p.isVisible():
                continue
            f = (
                p
                if p.inherits("QQuickFlickable")
                else next((c for c in p.childItems() if c.inherits("QQuickFlickable")), None)
            )
            if f is None:
                continue
            ch = f.property("contentHeight")
            f.setProperty("contentY", max(0.0, min(ch - f.height(), ch * where)))
            pump(0.2)
            return

    def screen_state(name, scroll=None):
        def go():
            close_popups()
            a.studio.go(name)
            pump(0.3)
            if scroll is not None:
                for it, _, _ in walk():
                    if it.inherits("QQuickFlickable") and it.isVisible() and it.width() > 400:
                        ch = it.property("contentHeight")
                        it.setProperty("contentY", max(0.0, min(ch - it.height(), ch * scroll)))
                        break
                pump(0.2)

        return go

    def analyze_state(more=False):
        def go():
            close_popups()
            a.studio.setPref("analyze_auto", False)
            open_doc(unanalyzed, analyze=False)
            if ws.analyzing:
                ws.cancelAnalysis()
                wait(lambda: not ws.analyzing, 30)
            ws.route()
            s = find("analyzeScreen")
            if s is not None:
                s.setProperty("moreOptions", more)
            pump(0.3)

        return go

    def queue_state(kind):
        def go():
            close_popups()
            q = a.queue
            if kind == "empty":
                for i in reversed(range(len(q._model.rows))):
                    q.remove(i)
            elif not q._model.rows:
                from studio.workspace import default_settings, to_core

                s = to_core(default_settings(a.studio.prefs), a.studio.prefs)
                for i in range(30):
                    p = work / "queue" / f"IMG_20261104_{i:04d}_a_long_file_name_in_the_export_queue_to_check_rows.png"
                    q.addJob({"path": str(p), "kind": "photos", "settings": s, "override": None, "edits": None,
                              "analysis": None, "clean": i % 7 == 3, "faces": 3, "captions": None})  # fmt: skip
                rows = q._model.rows
                rows[0].update(status="done", progress=1.0, receipt={
                    "faces": 99999, "removed": ["Location (GPS)", "Camera make and model and serial number", "Date and time"],
                    "metadataChecked": True, "originalUnchanged": True, "outName": "IMG_4821_with_a_long_saved_name_0001.jpg",
                    "outPath": str(work / "out.jpg"), "size": "12.3 MB", "checkPassed": True, "findings": [],
                    "clean": False, "notes": [], "leakCheck": "Leak check: no visible faces in 36,000 frames (10:00:00)",
                    "leakOk": True})  # fmt: skip
                rows[1].update(status="failed", progress=1.0, receipt={
                    "error": "Something went wrong while saving this file, so it was not saved. Your original is unchanged.",
                    "checkPassed": False, "findings": ["Something went wrong while saving this file, so it was not saved."]})  # fmt: skip
                rows[2].update(status="exporting", progress=0.42, stage="Leak check: frame 12,345 of 99,999")
                for r in rows[:3]:
                    q._touch(r, "status", "progress", "receipt", "stage")
            a.studio.go("queue")
            if kind == "receipt":
                q.select(0)
            elif kind == "error":
                q.select(1)
            pump(0.4)

        return go

    def popup_state(base, opener):
        def go():
            base()
            opener()
            pump(0.4)

        return go

    def open_menu(menu_name):
        def go():
            for it, _, _ in walk():
                if cls(it) == "MenuButton" and it.property("menuName") == menu_name:
                    p = it.mapToScene(QPointF(it.width() / 2, it.height() / 2)).toPoint()
                    QTest.mouseClick(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
                    return

        return go

    def call(name, method, *args):
        def go():
            from PySide6.QtCore import Q_ARG

            QMetaObject.invokeMethod(find(name), method, *[Q_ARG("QVariant", x) for x in args])

        return go

    def qml(name, code):
        def go():
            o = find(name)
            QQmlExpression(QQmlEngine.contextForObject(o) or a.engine.rootContext(), o, code).evaluate()

        return go

    def tutorial(slide):
        def go():
            t = find("tutorial")
            QMetaObject.invokeMethod(t, "start")
            pump(0.2)
            for _ in range(slide):
                QMetaObject.invokeMethod(t, "next")
                pump(0.1)

        return go

    def password(mode, message=""):
        def go():
            a.projects.passwordWanted.emit(mode, "A project with a long name for the password dialog", message)

        return go

    def toast():
        a.studio.say(
            "This is a long message: the project could not be saved in that folder because the folder is read-only. Choose another folder and try again."
        )

    def say_sizes():
        pass

    home = screen_state("home")
    photo, video = long_photo, long_video
    STATES = [
        ("Home", home),
        ("ANALYZE screen", analyze_state()),
        ("ANALYZE screen, MORE OPTIONS", analyze_state(True)),
        ("Photo editor", workspace_state(photo)),
        ("Photo editor, area selected", workspace_state(photo, area=True)),
        ("Photo editor, zoomed in", workspace_state(photo, zoom=4)),
        ("Video workspace, PROPERTIES", workspace_state(video)),
        ("Video workspace, PROPERTIES scrolled", workspace_state(video, scroll=1.0)),
        ("Video workspace, area selected", workspace_state(video, area=True)),
        ("Video workspace, zoomed, timeline expanded", workspace_state(video, zoom=4, timeline=420)),
        ("Video workspace, worst-case numbers", workspace_state(video, big=True)),
        ("TRANSCRIPT", workspace_state(video, tab=1)),
        ("TRANSCRIPT scrolled", workspace_state(video, tab=1, scroll=1.0)),
        ("TEXT STYLE: styles", workspace_state(video, tab=2)),
        ("TEXT STYLE: font", workspace_state(video, tab=2, scroll=0.25)),
        ("TEXT STYLE: colour", workspace_state(video, tab=2, scroll=0.45)),
        ("TEXT STYLE: effects", workspace_state(video, tab=2, scroll=0.6)),
        ("TEXT STYLE: animation", workspace_state(video, tab=2, scroll=0.8)),
        ("TEXT STYLE: position", workspace_state(video, tab=2, scroll=1.0)),
        ("TEXT STYLE: text box selected", workspace_state(video, tab=2, select_box=True, scroll=1.0)),
        ("Export queue: empty", queue_state("empty")),
        ("Export queue: many items", queue_state("many")),
        ("Export queue: error", queue_state("error")),
        ("Export queue: receipt", queue_state("receipt")),
        ("Settings", screen_state("settings")),
        ("Settings, middle", screen_state("settings", 0.5)),
        ("Settings, end", screen_state("settings", 1.0)),
        ("Guide", screen_state("guide")),
        ("Guide, end", screen_state("guide", 1.0)),
        ("Privacy", screen_state("privacy")),
        ("Privacy, end", screen_state("privacy", 1.0)),
        ("About", screen_state("about")),
        ("Licences", screen_state("licences")),
        ("Menu: File", popup_state(workspace_state(video), open_menu("File"))),
        ("Menu: Edit", popup_state(workspace_state(video), open_menu("Edit"))),
        ("Menu: View", popup_state(workspace_state(video), open_menu("View"))),
        ("Menu: Help", popup_state(workspace_state(video), open_menu("Help"))),
        (
            "Command palette",
            popup_state(workspace_state(video), lambda: key(Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)),
        ),
        (
            "Keyboard shortcuts",
            popup_state(workspace_state(video), lambda: key(Qt.Key.Key_Slash, Qt.KeyboardModifier.ControlModifier)),
        ),
        ("Inspect hidden data", popup_state(home, call("inspector", "show", str(photo)))),
        (
            "Analyze again?",
            popup_state(workspace_state(video), lambda: QMetaObject.invokeMethod(find("analyzeAgain"), "open")),
        ),
        ("Recover your work", popup_state(home, lambda: QMetaObject.invokeMethod(find("recoveryDialog"), "open"))),
        (
            "Find the video",
            popup_state(
                home, lambda: a.projects.relinkWanted.emit("VID_20261104_191201_a_very_long_video_file_name.mp4")
            ),
        ),
        ("Password: new project", popup_state(workspace_state(video), password("new", "Use at least 8 characters."))),
        ("Password: open project", popup_state(home, password("open", "That password is not right. Try again."))),
        ("What's new", popup_state(home, lambda: QMetaObject.invokeMethod(find("whatsNew"), "open"))),
        ("Message (toast)", popup_state(workspace_state(video), toast)),
        (
            "TEXT STYLE: font list",
            popup_state(workspace_state(video, tab=2, scroll=0.25), call("fontPicker", "openPopup")),
        ),
        (
            "TEXT STYLE: colour picker",
            popup_state(workspace_state(video, tab=2, scroll=0.45), call("fillColor", "openPopup")),
        ),
        ("TEXT STYLE: name a style", popup_state(workspace_state(video, tab=2), call("styleNameDialog", "open"))),
        ("TRANSCRIPT: language list", popup_state(workspace_state(video, tab=1), qml("languageCombo", "popup.open()"))),
        (
            "Caption text editor",
            popup_state(
                workspace_state(video),
                qml(
                    "captionEditor",
                    "text = 'The northern gate committee announced that every volunteer must register before the festival'; open()",
                ),
            ),
        ),
        ("Words not checked", popup_state(workspace_state(video), call("speechWarning", "open"))),
    ] + [(f"Tutorial, slide {i + 1}", popup_state(home, tutorial(i))) for i in range(5)]

    def simple(setup, then=None):
        """A Simple mode state (Show advanced tools off, what a new user sees). Last in the list: every state before
        them is Advanced (the audit sets "advanced" at start)."""

        def go():
            a.studio.setAdvanced(False)
            setup()
            if then is not None:
                then()

        return go

    STATES += [
        ("Simple: photo", simple(workspace_state(photo))),
        ("Simple: video", simple(workspace_state(video))),
        ("Simple: sticker picker", simple(workspace_state(photo), lambda: a.workspace.setStyle("sticker", False))),
        ("Simple: check before saving", simple(workspace_state(photo), qml("saveCheck", "begin()"))),
    ]
    wanted = spec.get("states")
    if wanted:
        STATES = [s for s in STATES if any(w.lower() in s[0].lower() for w in wanted)]

    # ---------- media ----------
    media_ready = work / "ready.flag"
    if not media_ready.exists():
        work.mkdir(parents=True, exist_ok=True)
        core.imwrite(long_photo, media.photo())
        media.make_video(long_video, 1280, 720, fps=30, seconds=3)  # (big enough for faces: lanes on the timeline)
        unanalyzed.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(long_video, unanalyzed)
        (work / "queue").mkdir(exist_ok=True)
        small = media.photo(320, 200)
        for i in range(30):
            core.imwrite(
                work / "queue" / f"IMG_20261104_{i:04d}_a_long_file_name_in_the_export_queue_to_check_rows.png", small
            )
        media_ready.write_text("ok")
    a.studio.setPref(
        "recent_projects",
        [str(work / f"Interview with the regional council about the new bridge {i}.redact") for i in range(6)],
    )
    a.projects._publish_recent()
    # Recent: saved copies with long names in the library
    lib = Path(os.environ["REDACTSTUDIO_DATA"]) / "RedactStudio" / "Photos" / "Output"
    lib.mkdir(parents=True, exist_ok=True)
    for i in range(8):
        core.imwrite(
            lib / f"IMG_4821_{i}_a_saved_copy_with_a_very_long_file_name_for_the_recent_list.png", media.photo(320, 200)
        )
    a.studio.refreshRecents()

    results = []
    outline_for = spec.get("outline") or {}
    for wlabel, ww, wh in spec["windows"]:
        win.showNormal()
        win.resize(max(ww, win.minimumWidth()), max(wh, win.minimumHeight()))
        win.setX(0)
        win.setY(0)
        pump(0.3)
        actual = (win.width(), win.height())
        for state_name, setup in STATES:
            try:
                qt_dialogs_only(win)  # before the state: a dialog made earlier is set first
                setup()
                pump(0.3)
                qt_dialogs_only(win)  # after it: a dialog this state made is set before anything is checked
                problems = check(state_name)
                if spec.get("hover"):
                    problems += hover_pass()
            except Exception as e:  # a state that could not be set up is a problem too
                problems = [("other", f"the state could not be shown: {type(e).__name__}: {e}", [0, 0, 0, 0], "state")]
            want_outline = outline_for.get(f"{wlabel}|{state_name}")
            shot_name = None
            if problems or want_outline:
                img = win.grabWindow()
                shot_name = f"{len(results):04d}.png"
                img.save(str(shots / ("plain_" + shot_name)))
                for k, (_kind, _what, rect, _path) in enumerate(problems):
                    marked = img.copy()
                    p = QPainter(marked)
                    pen = QPen(QColor("#ff2020"))
                    pen.setWidthF(3.0 * img.devicePixelRatio())
                    p.setPen(pen)
                    d = img.devicePixelRatio()
                    p.drawRect(QRectF((rect[0] - 3) * d, (rect[1] - 3) * d, (rect[2] + 6) * d, (rect[3] + 6) * d))
                    p.end()
                    marked.save(str(shots / f"{len(results):04d}_{k}.png"))
                if want_outline:
                    for rect in want_outline:
                        marked = img.copy()
                        p = QPainter(marked)
                        pen = QPen(QColor("#20c040"))
                        d = img.devicePixelRatio()
                        pen.setWidthF(3.0 * d)
                        p.setPen(pen)
                        p.drawRect(QRectF((rect[0] - 3) * d, (rect[1] - 3) * d, (rect[2] + 6) * d, (rect[3] + 6) * d))
                        p.end()
                        marked.save(str(shots / f"after_{len(results):04d}_{abs(hash(tuple(rect))) % 100000}.png"))
            results.append({"window": [wlabel, *actual], "state": state_name, "shot": shot_name,
                            "problems": [{"kind": k, "what": w, "rect": [round(v, 1) for v in r], "path": p}
                                         for k, w, r, p in problems]})  # fmt: skip
        close_popups()
    (out_dir / "results.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    # (no a.shutdown(): the results are saved; it once waited for ever after a dialog state, and main() exits at once)


# =====================================================================================================================
# The parent: runs the workers, merges, writes the report.
# =====================================================================================================================


def run_config(cfg, i, base, media_dir, states, outline):
    out = base / f"cfg{i:03d}"
    out.mkdir(parents=True, exist_ok=True)
    lw, lh = cfg["logical"]
    screen = {"screens": [{"name": "S", "x": 0, "y": 0, "width": lw, "height": lh, "logicalDpi": 96,
                           "dpr": cfg["scale"]}]}  # fmt: skip
    (out / "screen.json").write_text(json.dumps(screen), encoding="utf-8")
    spec = {"windows": cfg["windows"], "out": str(out), "media": str(media_dir), "states": states,
            "hover": cfg["hover"], "outline": outline.get(i, {})}  # fmt: skip
    (out / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
    data = Path(tempfile.mkdtemp(prefix="rs_ui_audit_data_"))
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen:configfile=screen.json", "REDACTSTUDIO_DEV": "1", "REDACTSTUDIO_SOUND": "null",
           "REDACTSTUDIO_ANIMATIONS": "0", "REDACTSTUDIO_DATA": str(data), "REDACTSTUDIO_TEXT_SCALE": str(cfg["text"]),
           "REDACTSTUDIO_HIGH_CONTRAST": "1" if cfg["contrast"] else "0"}  # fmt: skip
    if cfg["contrast"]:  # Windows' "Night sky" contrast theme (motion.system_colors, developer stand-in)
        env["REDACTSTUDIO_SYS_COLORS"] = json.dumps({"window": "#000000", "text": "#ffffff", "highlight": "#d6b4fd",
                                                     "highlightText": "#2b2b2b", "grayText": "#a6a6a6",
                                                     "buttonFace": "#000000", "buttonText": "#ffffff",
                                                     "hotlight": "#8080ff"})  # fmt: skip
    env.pop("QT_SCALE_FACTOR", None)
    started = time.time()
    try:
        r = subprocess.run([sys.executable, "-u", str(Path(__file__).resolve()), "--worker", "spec.json"], cwd=out,
                           env=env, capture_output=True, text=True, timeout=7200)  # fmt: skip
        said = r.stdout[-3000:] + r.stderr[-3000:]
    except subprocess.TimeoutExpired:  # (a worker that never ended: its saved results still count, the run goes on)
        said = "the worker did not end within 2 hours"
    finally:
        shutil.rmtree(data, ignore_errors=True)  # this configuration's own app data folder (the worker has ended)
    results = out / "results.json"
    if not results.exists():
        return cfg, i, None, said
    print(f"   {label_of(cfg)}: {time.time() - started:.0f} s", flush=True)
    return cfg, i, json.loads(results.read_text(encoding="utf-8")), ""


def merge(runs):
    """One card per problem (state, kind, place): every config where it shows, the first screenshot."""
    cards = {}
    for cfg, i, results, _ in runs:
        for res in results or []:
            for k, p in enumerate(res["problems"]):
                # One card per place and problem, whatever screen state it showed in (a panel that is always there
                # shows the same problem in every state)
                key = (p["kind"], p["path"], p["what"].split(" is ")[0].split(" runs ")[0][:60])
                card = cards.setdefault(key, {"state": res["state"], "kind": p["kind"], "what": p["what"],
                                              "path": p["path"], "configs": [], "states": [], "shot": None,
                                              "rect": p["rect"], "cfg": i, "window": res["window"]})  # fmt: skip
                where = label_of(cfg, res["window"])
                if where not in card["configs"]:
                    card["configs"].append(where)
                if res["state"] not in card["states"]:
                    card["states"].append(res["state"])
                if card["shot"] is None and res["shot"]:
                    card["shot"] = (i, res["shot"].replace(".png", f"_{k}.png"))
    return list(cards.values())


SCREEN_OF = [("Home", "Home"), ("ANALYZE", "Analyze screen"), ("Photo", "Photo editor"), ("Video", "Video workspace"),
             ("TRANSCRIPT", "Video workspace"), ("TEXT STYLE", "Text Style Studio"), ("Export queue", "Export queue"),
             ("Settings", "Settings"), ("Guide", "Guide"), ("Privacy", "Privacy"), ("About", "About"),
             ("Licences", "About"), ("Menu", "Menus"), ("Tutorial", "Tutorial")]  # fmt: skip


def screen_of(state):
    return next((s for k, s in SCREEN_OF if state.startswith(k)), "Dialogs and pop-ups")


def write_report(cards, base, configs_run, failures, title):
    REPORT.mkdir(parents=True, exist_ok=True)
    shots = REPORT / "shots"
    if shots.exists():
        shutil.rmtree(shots)  # (the report's own pictures, made again every run)
    shots.mkdir()
    for n, c in enumerate(cards):
        if c["shot"]:
            i, name = c["shot"]
            src = base / f"cfg{i:03d}" / "shots" / name
            if src.exists():
                dst = shots / f"{n:04d}.png"
                shutil.copy2(src, dst)
                c["png"] = f"shots/{dst.name}"
    by = {}
    for c in cards:
        by.setdefault(screen_of(c["state"]), {}).setdefault(c["kind"], 0)
        by[screen_of(c["state"])][c["kind"]] += 1
    kinds = sorted({c["kind"] for c in cards})
    rows = "".join(
        f"<tr><td>{html.escape(s)}</td>" + "".join(f"<td>{by[s].get(k, '')}</td>" for k in kinds)
        + f"<td><b>{sum(by[s].values())}</b></td></tr>" for s in sorted(by)
    )  # fmt: skip
    card_html = []
    for n, c in enumerate(cards):
        img = f'<a href="{c["png"]}"><img src="{c["png"]}" loading="lazy"></a>' if c.get("png") else ""
        more = len(c["configs"]) - 1
        card_html.append(
            f'<div class="card"><h3>#{n + 1} {html.escape(c["kind"])} &middot; {html.escape(c["state"])}</h3>'
            f'<p class="what">{html.escape(c["what"])}</p>'
            f'<p class="where">{html.escape(c["configs"][0])}' + (f" and {more} more" if more else "") + f' &middot; seen in: {html.escape(", ".join(c["states"][:8]))}' + (f" and {len(c['states']) - 8} more" if len(c['states']) > 8 else "") + "</p>"
            f'<details><summary>All {len(c["configs"])} configurations, item path</summary><p>'
            + "<br>".join(html.escape(x) for x in c["configs"][:60]) + f'</p><code>{html.escape(c["path"])}</code></details>'
            f"{img}</div>"
        )  # fmt: skip
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>UI layout audit</title>
<style>
:root{{--bg:#f4f6f7;--fg:#14212a;--mute:#4a5664;--red:#0b7268;--card:#ffffff;--line:#dfe3e8}}
body{{background:var(--bg);color:var(--fg);font:14px/1.45 Segoe UI,Arial,sans-serif;margin:24px}}
h1{{letter-spacing:2px;text-transform:uppercase}} table{{border-collapse:collapse;margin:12px 0 24px}}
td,th{{border:1px solid var(--line);padding:4px 10px;text-align:left}} th{{color:var(--mute);font-weight:600}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px 16px;margin:0 0 16px}}
.card h3{{margin:0 0 6px;font-size:14px;text-transform:uppercase;letter-spacing:1px}} .what{{margin:4px 0}}
.where{{color:var(--mute);margin:4px 0}} img{{max-width:100%;border:1px solid var(--line);margin-top:8px}}
code{{color:var(--mute);word-break:break-all}} .ok{{color:#7fd17f}} .bad{{color:#ff6a5f}}
</style></head><body>
<h1>{html.escape(title)}</h1>
<p>{len(configs_run)} configurations (screen, scaling, text size, theme; each with its window sizes), every screen and
pop-up. Synthetic media only. <b class="{"ok" if not cards else "bad"}">{len(cards)} problems</b>
{f"({len(failures)} configurations failed to run)" if failures else ""}.</p>
<table><tr><th>Screen</th>{"".join(f"<th>{html.escape(k)}</th>" for k in kinds)}<th>All</th></tr>{rows}</table>
{"".join(card_html)}
</body></html>"""
    (REPORT / "index.html").write_text(page, encoding="utf-8")
    (REPORT / "results.json").write_text(json.dumps(cards, indent=1, default=str), encoding="utf-8")


def write_fixed(baseline, cards, base):
    """Before / after pictures of every problem in the baseline that is gone now."""
    old = json.loads(Path(baseline).read_text(encoding="utf-8"))
    old_dir = Path(baseline).parent
    now = {(c["state"], c["kind"], c["path"]) for c in cards}
    fixed = REPORT / "fixed"
    fixed.mkdir(parents=True, exist_ok=True)
    rows = []
    for n, c in enumerate(old):
        if (c["state"], c["kind"], c["path"]) in now:
            continue
        before = old_dir / c["png"] if c.get("png") else None
        after_src = None
        cfg_dir = base / f"cfg{c['cfg']:03d}"
        results = cfg_dir / "results.json"
        if results.exists():
            for res in json.loads(results.read_text(encoding="utf-8")):
                if res["state"] == c["state"] and res["window"][0] == c["window"][0] and res["shot"]:
                    cand = list((cfg_dir / "shots").glob("after_" + res["shot"].replace(".png", "") + "_*.png"))
                    after_src = cand[0] if cand else cfg_dir / "shots" / ("plain_" + res["shot"])
                    break
        if before is not None and before.exists():
            shutil.copy2(before, fixed / f"{n:04d}_before.png")
        if after_src is not None and after_src.exists():
            shutil.copy2(after_src, fixed / f"{n:04d}_after.png")
        rows.append(f"<div class='card'><h3>{html.escape(c['kind'])} &middot; {html.escape(c['state'])}</h3>"
                    f"<p>{html.escape(c['what'])}</p><p class='where'>{html.escape(c['configs'][0])}</p>"
                    f"<img src='{n:04d}_before.png'><img src='{n:04d}_after.png'></div>")  # fmt: skip
    (fixed / "index.html").write_text(
        "<!doctype html><meta charset=utf-8><title>Fixed</title><style>body{background:#f4f6f7;color:#14212a;"
        "font:14px Segoe UI,Arial}img{max-width:49%;margin:4px;border:1px solid #333}.card{margin:16px 0}</style>"
        f"<h1>FIXED: {len(rows)} problems, before (red) and after (green)</h1>" + "".join(rows),
        encoding="utf-8",
    )
    return len(rows)


def main():
    argv = sys.argv[1:]
    if "--worker" in argv:
        worker(argv[argv.index("--worker") + 1])
        from hard_exit import hard_exit  # (os._exit once hung after the results were saved: the run waited 2 hours)

        hard_exit(0)
    full = "--full" in argv
    jobs = int(argv[argv.index("--jobs") + 1]) if "--jobs" in argv else (4 if full else 3)
    states = argv[argv.index("--states") + 1].split(",") if "--states" in argv else None
    baseline = argv[argv.index("--baseline") + 1] if "--baseline" in argv else None
    cfgs = configs(full)
    if "--only" in argv:  # development: only the windows whose label holds one of these words ("911x512|1280x720")
        wanted = argv[argv.index("--only") + 1].split("|")
        for c in cfgs:
            c["windows"] = [w for w in c["windows"] if any(x in label_of(c, w) for x in wanted)]
        cfgs = [c for c in cfgs if c["windows"]]
    base = Path(tempfile.mkdtemp(prefix="rs_ui_audit_"))
    # This run's folder (media, every configuration's pictures): removed when the script ends. The report and the
    # "fixed" pictures are COPIED out of it before that, so nothing the user keeps is inside.
    atexit.register(shutil.rmtree, base, ignore_errors=True)
    media_dir = base / "media"
    outline = {}
    if baseline:
        for c in json.loads(Path(baseline).read_text(encoding="utf-8")):
            outline.setdefault(c["cfg"], {}).setdefault(f"{c['window'][0]}|{c['state']}", []).append(c["rect"])
    print(f"UI audit: {len(cfgs)} configurations ({'full' if full else 'fast'}), {jobs} at once", flush=True)
    started = time.time()
    # The first config makes the synthetic media; the others reuse it
    runs = [run_config(cfgs[0], 0, base, media_dir, states, outline)]
    with ThreadPoolExecutor(jobs) as pool:
        runs += list(pool.map(lambda ic: run_config(ic[1], ic[0], base, media_dir, states, outline),
                              list(enumerate(cfgs))[1:]))  # fmt: skip
    failures = [(label_of(c), err) for c, _, res, err in runs if res is None]
    for name, err in failures:
        print(f"FAILED TO RUN: {name}\n{err}", flush=True)
    cards = merge(runs)
    title = "UI layout audit" + (" (full matrix)" if full else " (fast)")
    if full or "--report" in argv:
        write_report(cards, base, cfgs, failures, title)
        print(f"Report: {REPORT / 'index.html'}")
    if baseline:
        print(f"Fixed since the baseline: {write_fixed(baseline, cards, base)} (reports/ui-audit/fixed)")
    for c in cards:
        print(
            f"PROBLEM  {c['kind']:<18} {c['state']:<44} {c['what'][:110]}  [{c['configs'][0]}; {len(c['configs'])} configs, {len(c['states'])} states]"
        )
    print(
        f"\n{len(cards)} problems in {time.time() - started:.0f} s"
        + (f"; {len(failures)} configurations failed" if failures else "")
    )
    return 1 if cards or failures else 0


if __name__ == "__main__":
    # A Windows console's code page can't show every character of the long test names: replace those, never crash
    # after hours of work (a full run once ended in UnicodeEncodeError after writing its report)
    cast(io.TextIOWrapper, sys.stdout).reconfigure(errors="replace")
    sys.exit(main())
