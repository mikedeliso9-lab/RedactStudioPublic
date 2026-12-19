"""Starts the Qt app: privacy first, then fonts, the bridge objects and Main.qml."""

import html
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, cast

import cv2
import numpy as np
from PySide6.QtCore import Property, QObject, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QFontDatabase, QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow

import core
import version

from . import appearance, brand, commands, motion, paths, privacy, remember
from .frames import Frames, Thumbs
from .i18n import tr
from .jobs import background, on_ui, start_poster
from .qtutil import qprop, setp

QML_DIR = (core.RESOURCE_DIR / "studio" / "qml") if core.FROZEN else Path(__file__).parent / "qml"
RECENT_COUNT = 8
NOTIFY_AFTER_SECONDS = 10  # only exports and analyses that took this long notify when they end in the background
THUMB_SIZE = (320, 220)  # recent results, in pixels (shown at half size, sharp on high-DPI screens)


def make_thumb(path: Path, kind: str, size: tuple[int, int] = THUMB_SIZE) -> np.ndarray | None:
    """A small picture of a SAVED result (never an original), filling size, cropped in the middle."""
    from engine.hdr import open_video  # (HDR videos are tone-mapped; every original video is opened this way)

    if kind == "photos":
        img = core.imread(path, cv2.IMREAD_REDUCED_COLOR_4)
        if img is None:
            img = core.imread(path)
    else:
        cap = open_video(path)
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if total > 2:
            cap.set(cv2.CAP_PROP_POS_FRAMES, total // 3)
        ok, img = cap.read()
        cap.release()
        if not ok:
            img = None
    if img is None:
        return None
    tw, th = size
    h, w = img.shape[:2]
    scale = max(tw / w, th / h)
    img = cv2.resize(img, (max(tw, round(w * scale)), max(th, round(h * scale))), interpolation=cv2.INTER_AREA)
    h, w = img.shape[:2]
    x, y = (w - tw) // 2, (h - th) // 2
    return np.ascontiguousarray(img[y : y + th, x : x + tw])


class Studio(QObject):
    """The app as a whole: which screen is on view, Recent, opening files, settings, capture protection."""

    screenChanged = Signal()
    recentsChanged = Signal()
    openDialogRequested = Signal(str)  # "photos" / "videos": the jump list asked for the Open dialog
    captureChanged = Signal()
    noticeChanged = Signal()
    prefsChanged = Signal()
    appearanceChanged = Signal()  # light / dark (Settings > Appearance, or the system's own switch)
    openRequested = Signal(list)  # files to open in the workspace
    inspected = Signal(str, "QVariantList")  # pyright: ignore[reportArgumentType] PySide6 takes the Qt type name
    queueRequested = Signal(list)  # files to put straight into the export queue

    screen = qprop(str, "screen", "screenChanged", "home")
    recents = qprop("QVariantList", "recents", "recentsChanged", [], readonly=True)
    recentsLoading = qprop(bool, "recentsLoading", "recentsChanged", True, readonly=True)
    captureState = qprop(str, "captureState", "captureChanged", "", readonly=True)
    notice = qprop(str, "notice", "noticeChanged", "", readonly=True)

    def __init__(self, thumbs, font_family, start_note):
        super().__init__()
        self.thumbs = thumbs
        self._screen = "home"
        self._recents = []
        self._recent_token = 0
        self._gpu_token = 0  # the newest graphics card choice (apply_gpu applies only that one)
        self._gpu_lock = threading.Lock()
        self._captureState = ""
        self._notice = start_note or ""
        self.last_dialog = ""  # the last Open dialog asked for from outside (for the developer state dump)
        self.openDialogRequested.connect(lambda kind: setattr(self, "last_dialog", kind))
        self._font = font_family
        self.window = None
        self.prefs = paths.load_prefs()
        appearance.on_system_change(self.appearanceChanged.emit)

    # ----- constants for QML -----
    @Slot(result="QVariantList")
    def commandList(self):
        return commands.as_list()

    @Slot(result="QVariantList")
    def menuNames(self):
        return commands.MENUS

    @Slot(result=str)
    def system(self):
        """ "windows" or "mac": for the few sentences that name the system's own parts (taskbar / Dock)."""
        from .platform import current

        return current.NAME

    @Slot(result=bool)
    def nativeMenus(self):
        """macOS: the menus are in the menu bar at the top of the screen, not in the window."""
        from .platform import current

        return current.NAME == "mac"

    @Slot(result="QVariantList")
    def menuBar(self):
        return commands.menu_bar()

    @Slot(str, result=str)
    def keyWords(self, text):
        """Key names in a sentence, the way this system writes them (macOS: ⌘, Option)."""
        from .platform import current

        return current.key_words(text)

    @Slot(result=bool)
    def animations(self):
        return motion.animations_on()

    @Slot(result=float)
    def textScale(self):
        return float(motion.text_scale())

    @Slot(result=bool)
    def highContrast(self):
        return motion.high_contrast_on()

    # ----- light or dark -----
    def _get_dark(self):
        return bool(appearance.is_dark(self.prefs.get("appearance")))

    darkMode = Property(bool, _get_dark, notify=appearanceChanged)

    # ----- Advanced: the pro tools (keyframes, areas, face lanes, captions...); remembered for this user -----
    def _get_advanced(self):
        return self.prefs.get("advanced") is True

    advanced = Property(bool, _get_advanced, notify=prefsChanged)

    @Slot(bool)
    def setAdvanced(self, on):
        self.setPref("advanced", bool(on))

    @Slot(result=str)
    def appearance(self):
        return appearance.choice(self.prefs.get("appearance"))

    @Slot(str)
    def setAppearance(self, value):
        """Settings > Appearance: "system", "light" or "dark"."""
        self.setPref("appearance", appearance.choice(value))
        self.appearanceChanged.emit()

    @Slot(result="QVariantMap")
    def systemColors(self):
        return motion.system_colors()

    @Slot(result=bool)
    def dev(self):
        return privacy.DEV

    @Slot(result=str)
    def fontFamily(self):
        return self._font

    @Slot(str, result=str)
    def folderUrl(self, kind):
        """Where the file picker starts: the folder used last time for this kind, else Pictures or Videos."""
        folder = remember.last_folder(kind) or paths.library_folder("videos" if kind == "videos" else "photos")
        return QUrl.fromLocalFile(str(folder)).toString()

    @Slot(str, "QVariant")
    def rememberFolder(self, kind, url):
        """Remember the FOLDER files were opened from (never the files' names)."""
        try:
            local = QUrl(url).toLocalFile() if isinstance(url, str) else url.toLocalFile()
        except Exception:
            return
        if local:
            remember.save_folder(kind, local)

    @Slot(str, int, result=int)
    def panel(self, name, default):
        return remember.panel(name, default)

    @Slot(str, int)
    def savePanel(self, name, value):
        remember.save_panel(name, value)

    @Slot(int, int, int, int, bool)
    def saveWindow(self, x, y, w, h, maximized):
        if w > 100 and h > 100:
            remember.save_window((x, y, w, h), maximized)

    # ----- navigation -----
    @Slot(str)
    def go(self, screen):
        self.screen = screen
        if screen == "home":
            self.refreshRecents()

    @Slot(str)
    def say(self, text):
        """A short calm message at the bottom of the window."""
        setp(self, "notice", "", self.noticeChanged)
        setp(self, "notice", text, self.noticeChanged)

    # ----- opening files -----
    @Slot(list)
    def openUrls(self, urls):
        """Files chosen or dropped. One file opens in the workspace; several go to the export queue."""
        from .messages import why_not

        files, problems = [], []
        for u in urls:
            local = QUrl(u).toLocalFile() if isinstance(u, str) else u.toLocalFile()
            if not local:  # a web link (dropped from a browser): never Path(""), which is the app's own folder
                problems.append(tr("Only files can be opened, not web links. Save the file first, then open it."))
                continue
            path = Path(local)
            if path.is_dir():
                try:
                    found = sorted(p for p in path.iterdir() if paths.kind_of(p))
                except OSError:
                    found = []
                files += found
                if not found:
                    problems.append(
                        tr("The folder {name} has no photos or videos RedactStudio can open.", name=path.name)
                    )
                continue
            problem = why_not(path)
            if problem:
                problems.append(problem)
            else:
                files.append(path)
        if len(problems) == 1:
            self.say(problems[0])
        elif problems:
            self.say(
                tr(
                    "{count} files were skipped: they are not photos or videos RedactStudio can open "
                    "(JPG, PNG, HEIC, WEBP, BMP, MP4, MOV, MKV, AVI, M4V).",
                    count=len(problems),
                )
            )
        if not files:
            return
        if len(files) == 1 or not self._get_advanced():
            # (simple mode: every file opens in the workspace, to be reviewed one by one before saving)
            self.openRequested.emit([str(p) for p in files])
        else:
            self.queueRequested.emit([str(p) for p in files])

    @Slot(list)
    def openInWorkspace(self, urls):
        """Files from the Open dialog in the workspace: all of them open there (MEDIA lists them)."""
        files = []
        for u in urls:
            local = QUrl(u).toLocalFile()
            if local and paths.kind_of(local):  # (a web link has no local file: never Path("") = the app's folder)
                files.append(str(Path(local)))
        if files:
            self.openRequested.emit(files)

    @Slot(str)
    def showInFolder(self, path):
        """Open Explorer / Finder with the file selected."""
        from .platform import current

        try:
            current.show_in_folder(path)
        except OSError:
            self.say(tr("The folder couldn't be opened. It may have been moved or deleted."))

    @Slot(str)
    def openFile(self, path):
        from .platform import current

        try:
            current.open_path(path)
        except Exception:
            self.say(tr("There is no app to show this file. Use SHOW IN FOLDER and open it from there."))

    @Slot(str)
    def openFolder(self, which):
        folder = {"photos": paths.FOLDERS["photos"][1], "videos": paths.FOLDERS["videos"][1]}.get(which, paths.LIBRARY)
        folder.mkdir(parents=True, exist_ok=True)
        from .platform import current

        current.open_path(folder)

    # ----- Inspect hidden data -----
    @Slot(str)
    def inspect(self, path):
        """List every hidden item in a file (in the background; the answer comes with inspected())."""
        name = Path(path).name

        def work():
            try:
                items = core.inspect_metadata(path)
            except Exception:
                items = [
                    {
                        "group": "Note",
                        "name": tr("This file couldn't be read, so its hidden data can't be listed."),
                        "value": "",
                        "where": "",
                    }
                ]
            on_ui(lambda: self.inspected.emit(name, items))

        background(work, name="inspect")

    # ----- Recent: saved results only, never originals -----
    @Slot()
    def refreshRecents(self):
        self._recent_token += 1
        background(self._find_recents, self._recent_token)

    def _find_recents(self, token: int) -> None:
        files: list[tuple[float, Path, str]] = []
        for kind in ("photos", "videos"):
            folder = paths.FOLDERS[kind][1]
            extensions = core.IMAGE_EXTENSIONS if kind == "photos" else core.VIDEO_EXTENSIONS
            try:
                entries = list(folder.iterdir())
            except OSError:
                entries = []
            for path in entries:
                if path.suffix.lower() in extensions and not path.name.startswith(core.TEMP_PREFIX):
                    try:
                        files.append((path.stat().st_mtime, path, kind))
                    except OSError:  # (deleted or not readable while scanning): this file only is left out
                        continue
        files.sort(reverse=True)
        items: list[dict[str, str]] = []
        for n, (_, path, kind) in enumerate(files[:RECENT_COUNT]):
            key = f"recent{token}_{n}"
            try:
                thumb = make_thumb(path, kind)
            except Exception:
                thumb = None
            if thumb is not None:
                self.thumbs.put(key, thumb)
            items.append(
                {
                    "path": str(path),
                    "name": path.name,
                    "kind": kind,
                    "thumb": f"image://thumbs/{key}" if thumb is not None else "",
                }
            )

        def show() -> None:
            if token != self._recent_token:
                # Superseded while scanning: nothing on screen will ever show these pictures, so they are released
                for item in items:
                    if item["thumb"]:
                        self.thumbs.drop(item["thumb"].rsplit("/", 1)[-1])
                return
            for old in self._recents:
                if old["thumb"]:  # (an entry that leaves the list releases its picture)
                    self.thumbs.drop(old["thumb"].rsplit("/", 1)[-1])
            setp(self, "recents", items, self.recentsChanged)
            setp(self, "recentsLoading", False, self.recentsChanged)

        on_ui(show)

    # ----- screen capture protection -----
    def attach_window(self, window):
        self.window = window
        self.apply_capture()

    def capture_wanted(self):
        return False if privacy.DEV else bool(self.prefs.get("block_captures", False))

    def apply_capture(self):
        if self.window is not None:
            setp(
                self,
                "captureState",
                privacy.block_captures(self.window, self.capture_wanted()) or "",
                self.captureChanged,
            )

    @Slot(result=bool)
    def captureBlock(self):
        return bool(self.prefs.get("block_captures", False))  # off by default: turn it on in Settings > Screenshots

    @Slot(bool)
    def setCaptureBlock(self, on):
        self.setPref("block_captures", bool(on))
        self.apply_capture()

    @Slot(result=str)
    def captureNote(self) -> str:
        if privacy.DEV:
            return tr("Developer run (REDACTSTUDIO_DEV=1): screenshots can show this window until the app is closed.")
        if not self.captureBlock():
            return tr("Off: screenshots and screen recordings can show this window. Turn it on to keep it out of them.")
        if self._captureState == "excluded":
            return tr("Screenshots and screen recordings of this window show what is behind it, never your photos.")
        if self._captureState == "black":
            return tr("Screenshots and screen recordings of this window are black.")
        # (named for every system: this sentence is also shown on macOS)
        return tr("This computer can't keep the window out of screenshots.")

    # ----- settings.json -----
    @Slot(str, result="QVariant")
    def pref(self, key):
        return self.prefs.get(key)

    @Slot(str, "QVariant")
    def setPref(self, key, value):
        self.prefs[key] = value
        paths.save_prefs({key: value})
        self.prefsChanged.emit()

    @Slot(str, str, result=str)
    def exampleName(self, style, start):
        return core.example_file_name(style, core.clean_custom_start(start))

    @Slot(str, result=str)
    def cleanStart(self, text):
        return core.clean_custom_start(text)

    @Slot(result=str)
    def version(self):
        return version.VERSION

    @Slot(result=str)
    def copyright(self):
        return version.COPYRIGHT

    @Slot(result="QVariantList")
    def notices(self):
        """THIRD-PARTY-NOTICES.txt as paragraphs (the Licences page shows them in a list that only draws what is
        on screen: the file is long)."""
        for folder in (core.RESOURCE_DIR, paths.BASE):
            path = folder / "THIRD-PARTY-NOTICES.txt"
            if path.exists():
                text = path.read_text(encoding="utf-8", errors="replace")
                return [p.rstrip() for p in text.split(chr(10) * 2) if p.strip()]
        return [
            tr(
                "The licence texts are missing from this copy of RedactStudio (THIRD-PARTY-NOTICES.txt). "
                "Install or unzip RedactStudio again to get them back."
            )
        ]

    @Slot(result=str)
    def logoUrl(self):
        for root in (core.RESOURCE_DIR, paths.BASE):
            path = brand.logo_path(root)
            if path is not None:
                return QUrl.fromLocalFile(str(path)).toString()
        return ""

    @Slot(str, result=str)
    def brand(self, key):
        """The brand's words for the interface (studio/brand.py): name, tagline, oneLine, copyright, licence,
        projectPage."""
        return str(brand.words().get(key, ""))

    @Slot(result="QVariantMap")
    def whatsNew(self):
        """The notes of this version from CHANGELOG.md, once after the version changed (not in developer runs)."""
        if privacy.DEV or self.prefs.get("seen_version") == version.VERSION:
            return {}
        return {"version": version.VERSION, "notes": changelog_notes(version.VERSION)}

    @Slot(str)
    def openSample(self, kind):
        """Try a sample: the bundled photo or video (illustrated faces, fake hidden data) opens in the workspace."""
        from .workspace import SAMPLES

        path = SAMPLES / ("sample_photo.jpg" if kind == "photos" else "sample_video.mp4")
        if path.exists():
            self.openRequested.emit([str(path)])
        else:
            self.say(
                tr("The sample is missing from this copy of RedactStudio. Install or unzip it again to get it back.")
            )

    @Slot(result=bool)
    def tutorialPending(self):
        """The first-run tutorial, once (not in developer runs, unless REDACTSTUDIO_TUTORIAL=1 to look at it)."""
        if privacy.DEV:
            return os.environ.get("REDACTSTUDIO_TUTORIAL") == "1"
        return not self.prefs.get("tutorial_seen")

    @Slot()
    def markTutorialSeen(self):
        self.setPref("tutorial_seen", True)
        self.setPref("seen_version", version.VERSION)  # a new user doesn't need "What's new" as well

    @Slot()
    def markWhatsNewSeen(self):
        self.setPref("seen_version", version.VERSION)

    # ----- the graphics card (engine/render.py): "auto" (measured at start), "on", "off" -----
    gpuChanged = Signal()

    def apply_gpu(self, token: int | None = None) -> None:
        """Choose the render back end from the setting (Automatic measures both once, in the background). Several
        quick changes run in parallel: only the newest one (its token) is applied, so an older result never wins."""
        from engine import render

        mode = self.prefs.get("gpu", "auto")
        times = render.measure() if mode == "auto" else None
        with self._gpu_lock:
            if token is None:
                token = self._gpu_token
            if token != self._gpu_token:  # a newer choice was made while this one was working: it decides
                return
            if times is not None:
                render.set_backend(times["faster"])
            else:
                render.set_backend("gpu" if mode == "on" else "cpu")
        on_ui(self.gpuChanged.emit)

    @Slot(str)
    def setGpu(self, mode: str) -> None:
        if mode in ("auto", "on", "off"):
            self.setPref("gpu", mode)
            with self._gpu_lock:
                self._gpu_token += 1
                token = self._gpu_token
            background(self.apply_gpu, token, name="gpu")

    @Slot(result=str)
    def gpuNote(self):
        """What the graphics card setting does on this computer (Settings)."""
        from engine import render

        if not render.gpu_available():
            return tr("This computer has no graphics card RedactStudio can use. The processor does all the work.")
        name = render.gpu_name()
        measured = render._STATE.get("measured")
        used = tr("The graphics card ({name}) is in use.", name=name) if render.backend() == "gpu" else tr(
            "The processor is in use.")  # fmt: skip
        if measured and measured.get("gpu") is not None:
            used += " " + tr(
                "Measured on this computer: processor {cpu} ms, graphics card {gpu} ms per frame.",
                cpu=round(measured["cpu"]),
                gpu=round(measured["gpu"]),
            )
        return used

    @Slot(result="QVariantMap")
    def privacyPlaces(self):
        """Where saved copies and settings really are (for the Privacy page)."""
        return {
            "library": library_text(),
            "settings": str(paths.SETTINGS_FILE),
            "recovery": str(paths.SETTINGS_DIR / "Recovery"),
            "proxies": str(paths.PROXY_DIR),
        }

    @Slot(result=str)
    def libraryPath(self):
        return library_text()


def library_text():
    """Where saved copies are: one folder (unzipped copy) or "photos: ... / videos: ..." (installed)."""
    photos, videos = paths.LIBRARIES["photos"], paths.LIBRARIES["videos"]
    if photos.parent == videos.parent:
        return str(photos.parent)
    return tr("Photos: {photos}\nVideos: {videos}", photos=str(photos), videos=str(videos))


def changelog_notes(wanted):
    """The bullet points of one version in CHANGELOG.md, with **bold** kept as <b>."""
    import re

    for folder in (core.RESOURCE_DIR, paths.BASE):
        path = folder / "CHANGELOG.md"
        if not path.exists():
            continue
        notes, inside = [], False
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("## "):
                inside = line[3:].strip() == wanted
                continue
            if inside and line.startswith("- "):
                notes.append(line[2:].strip())
            elif inside and line.startswith("  ") and notes:
                notes[-1] += " " + line.strip()
        # The file's own text is escaped first (it is shown as rich text): only the bold markup below is ours
        return [re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(n, quote=False)) for n in notes]
    return []


def load_fonts():
    """The app's typeface (studio/brand.py), bundled in fonts/ (private to this app). Returns the family name, or a
    fallback."""
    family = None
    for root in (core.RESOURCE_DIR, paths.BASE):
        for path in brand.font_paths(root):
            if not path.exists():
                continue
            font_id = QFontDatabase.addApplicationFont(str(path))
            if font_id >= 0 and family is None:
                family = QFontDatabase.applicationFontFamilies(font_id)[0]
        if family:
            break
    return family or brand.FALLBACK_FONT


class App:
    """Everything that must stay alive while the app runs. qt / font: given by the start-up (boot.py, which already
    shows the splash); made here when the app is created directly (tools, tests)."""

    window: QQuickWindow  # the main window, made in __init__ (shutdown() takes it down)

    def __init__(self, argv=None, qt=None, font=None):
        if qt is None:
            privacy.harden_environment()
            privacy.use_own_taskbar_button()
            QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
            qt = QGuiApplication(argv if argv is not None else sys.argv)
            start_poster()
        self.qt = qt
        self._alive = True  # False from shutdown on: timers and signal slots below then do nothing
        self._timers: list[QTimer] = []
        self.qt.aboutToQuit.connect(self._stop_timers)
        self.qt.setApplicationName("RedactStudio")
        self.qt.setOrganizationName(version.COMPANY)
        self.qt.setApplicationVersion(version.VERSION)
        icon = core.RESOURCE_DIR / "assets" / "RedactStudio.ico"
        if icon.exists():
            self.qt.setWindowIcon(QIcon(str(icon)))
        start_note = paths.prepare_folders()
        from .captions_export import delete_leftover_folders  # (old caption temp folders: a background chore)

        background(delete_leftover_folders, name="leftovers")
        self.font = font or load_fonts()

        self.engine = QQmlApplicationEngine()
        self.locks = privacy.protect_engine(self.engine)
        self.thumbs = Thumbs()
        self.engine.addImageProvider("thumbs", self.thumbs)
        self.studio = Studio(self.thumbs, self.font, start_note)

        from .export_queue import ExportQueue
        from .workspace import Workspace

        self.workspace = Workspace(self.studio, self.thumbs)
        self.queue = ExportQueue(self.studio, self.thumbs)
        self.workspace.queue = self.queue  # pyright: ignore[reportAttributeAccessIssue] workspace.py sets this later
        # Every video is analyzed before anything else, one at a time, in order (studio/analyzer.py)
        from .analyzer import Analyzer

        self.analyzer = Analyzer(self.thumbs)
        self.workspace.analyzer = self.analyzer  # pyright: ignore[reportAttributeAccessIssue] workspace.py sets this later
        self.queue.analyzer = self.analyzer  # pyright: ignore[reportAttributeAccessIssue] queue.py sets this later
        self.analyzer.changed.connect(self.workspace.on_job)
        self.analyzer.changed.connect(self.queue.on_job)
        self.studio.screenChanged.connect(self.workspace.guard_screen)  # (also ends a reveal)
        self.studio.prefsChanged.connect(self.workspace.stop_reveal)  # Simple / Advanced and every other setting
        self.workspace.docChanged.connect(self.workspace.stop_reveal_if_other_file)
        from .caption_render import load_caption_fonts
        from .captions_ctl import Captions, Eyedropper, StudioExtras

        load_caption_fonts(core.RESOURCE_DIR / "fonts")
        self.captions = Captions(self.workspace, self.studio)
        self.workspace.captions = self.captions  # pyright: ignore[reportAttributeAccessIssue] workspace.py sets this later
        self.style_studio = StudioExtras(self.captions, self.thumbs)
        self.eyedropper = Eyedropper()
        from .projects import Projects

        self.projects = Projects(self.studio, self.workspace)
        self.workspace.projects = self.projects  # pyright: ignore[reportAttributeAccessIssue] workspace.py sets this later
        self.studio.openRequested.connect(self.workspace.openFiles)
        self.studio.queueRequested.connect(self.queue.addFiles)
        self.frames = Frames(self.workspace.view, self.workspace.reveal_view)
        self.engine.addImageProvider("frames", self.frames)

        ctx = self.engine.rootContext()
        ctx.setContextProperty("studio", self.studio)
        ctx.setContextProperty("workspace", self.workspace)
        ctx.setContextProperty("exportQueue", self.queue)
        ctx.setContextProperty("captionsCtl", self.captions)
        ctx.setContextProperty("projects", self.projects)
        ctx.setContextProperty("styleStudio", self.style_studio)
        ctx.setContextProperty("captionsEyedropper", self.eyedropper)
        self.engine.load(QUrl.fromLocalFile(str(QML_DIR / "Main.qml")))
        if not self.engine.rootObjects():
            raise RuntimeError("Main.qml could not be loaded")
        self.window = cast(QQuickWindow, self.engine.rootObjects()[0])
        self.restore_window()
        self.studio.attach_window(self.window)
        self.workspace.attach(self.window)
        self.studio.refreshRecents()
        background(self.studio.apply_gpu, name="gpu")  # the render back end (Automatic: measured once)

    def _live(self, fn: Callable[..., Any]) -> Callable[..., None]:
        """A signal slot that does nothing once the app is shutting down (the window and engine may be gone)."""

        def run(*args: Any) -> None:
            if self._alive:
                fn(*args)

        return run

    def _later(self, ms: int, fn: Callable[[], Any]) -> QTimer:
        """A one-shot timer that stops with the app: it never fires after shutdown."""
        timer = QTimer(self.qt)
        timer.setSingleShot(True)
        timer.timeout.connect(self._live(fn))
        self._timers.append(timer)
        timer.start(ms)
        return timer

    def _stop_timers(self) -> None:
        """Stops every timer this class made and makes the slots inert (at quit, and at shutdown)."""
        self._alive = False
        for timer in self._timers:
            timer.stop()
        self._timers.clear()

    def attach_windows_touches(self):
        """Dark window frame (Windows: Mica on Windows 11; macOS: darkAqua), progress outside the window (taskbar
        button / Dock badge), and a notification when a long export finishes in the background. Only on a real
        desktop (never in offscreen test runs). Everything goes through studio.platform."""
        from .platform import current

        self.taskbar = None
        if self.qt.platformName() not in ("windows", "cocoa"):
            return
        current.style_window(self.window, self.studio._get_dark())
        self.studio.appearanceChanged.connect(
            self._live(lambda: current.style_window(self.window, self.studio._get_dark()))
        )
        self.taskbar = current.Progress(self.window)
        self.queue.stateChanged.connect(self._live(lambda: self.taskbar.set(*self.taskbar_state())))  # pyright: ignore[reportOptionalMemberAccess] set above, never None here
        self.analyzer.changed.connect(self._live(lambda _key: self.taskbar.set(*self.taskbar_state())))  # pyright: ignore[reportOptionalMemberAccess] set above, never None here
        self.analyzer.finished.connect(self._live(self.analysis_finished))
        self.workspace.busyChanged.connect(self._live(lambda: self.taskbar.set(*self.taskbar_state())))  # pyright: ignore[reportOptionalMemberAccess] set above, never None here
        self.captions.jobChanged.connect(self._live(lambda: self.taskbar.set(*self.taskbar_state())))  # pyright: ignore[reportOptionalMemberAccess] set above, never None here
        self.captions.finished.connect(self._live(self.captions_finished))
        self.queue.finished.connect(
            self._live(lambda done, failed, seconds: self.notify_finished(None, done, failed, seconds))
        )
        # The Windows jump list (packaged app only: a developer run must not put python.exe in it): Open photo / Open
        # video and the latest SAVED results (never originals), kept up to date with Home's Recent list
        if core.FROZEN and current.NAME == "windows":
            self.studio.recentsChanged.connect(self._live(self.update_jump_list))
            self.update_jump_list()

    def taskbar_state(self):
        """The taskbar button (Dock badge): the export queue while it runs, else the videos being analyzed and the
        captions being made (together: their average)."""
        state = self.queue.taskbar()
        if state[0] != "none":
            return state
        parts = []
        working, fraction = self.analyzer.progress()
        if working:
            parts.append(fraction)
        w = self.workspace
        if w.busy and w.busyProgress >= 0:  # pyright: ignore[reportOperatorIssue] a Qt Property: a number at run time
            parts.append(w.busyProgress)
        parts += self.captions.progress_parts()  # captions made beside an analysis (ANALYZE screen)
        return ("normal", sum(parts) / len(parts)) if parts else ("none", 0.0)

    def captions_finished(self, seconds):
        """Captions were made while RedactStudio was in the background: a notification (never a file name), as for
        analyses and exports (10 s or more; Settings > Notifications)."""
        from .platform import current

        if seconds < NOTIFY_AFTER_SECONDS or self.window.isActive() or self.studio.prefs.get("notify_done") is False:
            return
        icon = core.RESOURCE_DIR / "assets" / "RedactStudio.ico"
        if current.notify(self.window, "RedactStudio", tr("Captions complete."), str(icon)):
            self._later(20000, lambda: current.remove_notification(self.window))
        else:
            current.attention(self.window)

    def analysis_finished(self, key, ok):
        """A video was analyzed while RedactStudio was in the background: a notification (never a file name), as
        for exports: only when it took 10 s or more (Settings > Notifications)."""
        from .platform import current

        job = self.analyzer.jobs.get(key)
        took = (job.finished_at or time.monotonic()) - job.started if job is not None and job.started else 0.0
        if not ok or took < NOTIFY_AFTER_SECONDS:
            return
        if self.window.isActive() or self.studio.prefs.get("notify_done") is False:
            return
        icon = core.RESOURCE_DIR / "assets" / "RedactStudio.ico"
        if current.notify(self.window, "RedactStudio", tr("Analysis complete."), str(icon)):
            self._later(20000, lambda: current.remove_notification(self.window))
        else:
            current.attention(self.window)

    def update_jump_list(self):
        from .platform import current

        exe = sys.executable
        tasks = [(tr("Open photo"), "--open photos"), (tr("Open video"), "--open videos")]
        recent = [(r["name"], r["path"]) for r in self.studio.recents]  # pyright: ignore[reportGeneralTypeIssues] a Qt Property: a list at run time
        current.set_recent_tasks(exe, tasks, recent, exe, tr("Recent results"))

    def notify_finished(self, _window_id, done, failed, seconds):
        """A notification after a long export (10 s or more) that finished while the window was in the background.
        Never a file name. Settings > Notifications turns it off. If the system shows none (an unsigned Mac build:
        never), the taskbar button flashes / the Dock icon bounces instead."""
        from .platform import current

        if seconds < NOTIFY_AFTER_SECONDS or self.window.isActive() or self.studio.prefs.get("notify_done") is False:
            return
        text = tr("Export complete.") if not failed else tr("Export finished. Some files could not be saved.")
        icon = core.RESOURCE_DIR / "assets" / "RedactStudio.ico"
        if current.notify(self.window, "RedactStudio", text, str(icon)):
            self._later(20000, lambda: current.remove_notification(self.window))
        else:
            current.attention(self.window)

    def restore_window(self):
        """Last time's size and place (on a screen that is still there), maximized if it was."""
        rect, maximized = remember.load_window()
        screens = [s.availableGeometry() for s in self.qt.screens()]
        x, y, w, h = remember.safe_geometry(rect, screens)
        self.window.setGeometry(x, y, w, h)
        if maximized:
            self.window.showMaximized()

    def start(self, mark=None, open_arguments=True):
        """After the window exists: open files from the command line, load the face model in the background.
        open_arguments=False: boot.py gives them out itself (with files handed over by other starts)."""
        mark = {} if mark is None else mark
        self.attach_windows_touches()
        # Files given on the command line (Windows "Open with") open at start
        files = [a for a in self.qt.arguments()[1:] if Path(a).is_file() and paths.kind_of(a)] if open_arguments else []
        if files:
            self.studio.openUrls([QUrl.fromLocalFile(str(Path(f).resolve())).toString() for f in files])
        # Developer only (REDACTSTUDIO_DEV=1): REDACTSTUDIO_SHOT=<file.png> saves a picture of the window after a
        # few seconds and closes, to check a packaged build
        shot = os.environ.get("REDACTSTUDIO_SHOT") if privacy.DEV else None
        if shot:

            def take():
                self.window.grabWindow().save(shot)
                state = os.environ.get("REDACTSTUDIO_STATE")
                if state:  # developer only: what is open, for tests
                    import json

                    Path(state).write_text(
                        json.dumps(
                            {
                                "screen": self.studio.screen,
                                "docs": [d["name"] for d in self.workspace.docs],  # pyright: ignore[reportGeneralTypeIssues] a Qt Property: a list at run time
                                "queue": [r["name"] for r in self.queue._model.rows],
                                "dialog": self.studio.last_dialog,
                                "captions": {
                                    "available": self.captions.available,
                                    "words": len(self.captions.words),  # pyright: ignore[reportArgumentType] a Qt Property: a list at run time
                                    "lines": len(self.captions.blocks),  # pyright: ignore[reportArgumentType] a Qt Property: a list at run time
                                    "language": self.captions.language,
                                    "toCheck": self.captions.unresolved,
                                },
                            }
                        )
                    )
                self.qt.quit()

            self._later(int(os.environ.get("REDACTSTUDIO_SHOT_MS", "4000")), take)
            if os.environ.get("REDACTSTUDIO_CAPTIONS") == "1":  # developer only: make captions for the open video
                self._later(3000, lambda: self.captions.generate(""))
        # Work left by a run that did not close normally (studio/projects.py): asked once the window is up
        self._later(1200, self.projects.scan)
        timing_hook(self.window, mark, self.workspace)

    def receive(self, files):
        """Files from another start of RedactStudio: bring the window forward and open them (one file opens in the
        workspace, several go to the export queue)."""
        from PySide6.QtGui import QWindow

        if not self._alive or self.window is None:  # shutting down: the window is going
            return
        if self.window.visibility() == QWindow.Visibility.Minimized:
            self.window.showNormal()
        self.window.show()
        self.window.raise_()
        self.window.requestActivate()
        usable = [f for f in files if Path(f).is_file()]
        if usable:
            self.studio.openUrls([QUrl.fromLocalFile(str(Path(f).resolve())).toString() for f in usable])

    def shutdown(self):
        self._stop_timers()  # nothing fires after this: the window and the engine are about to go
        self.projects.shutdown()  # a normal exit: this run's recovery files go
        self.analyzer.shutdown()
        self.queue.shutdown()
        self.workspace.shutdown()
        # QML goes first, so nothing on screen reads the Python objects while they are taken down
        self.window = None  # pyright: ignore[reportAttributeAccessIssue] taken down with the QML engine
        del self.engine

    def run(self):
        self.start()
        code = self.qt.exec()
        self.shutdown()
        return code


def warm_model(workspace, then=None):
    """Load the face model in the background, so the first photo opens at once."""

    def work():
        s = core.Settings(score=0.2, follow_score=0.2)
        detector = core.make_detector(s)
        with workspace.detect_lock:
            if workspace.detector is None:
                workspace.detector = detector
        core.Detectors().get(720, 405)
        if then:
            on_ui(then)

    background(work, name="warm")


def timing_hook(window, mark, workspace):
    """Loads the face model in the background once the window is drawn. Developer only (REDACTSTUDIO_DEV=1 and
    REDACTSTUDIO_TIMING=<file.json>): also writes when the splash and the window were first drawn and when the app
    was ready (window + face model), as wall-clock times, then closes the app (tools/startup.py). Nothing is ever
    written in normal use."""
    path = os.environ.get("REDACTSTUDIO_TIMING") if privacy.DEV else None
    import json
    import time

    def ready():
        mark["ready"] = time.time()
        if path:
            Path(path).write_text(json.dumps(mark))
            QGuiApplication.quit()

    def first_frame():
        mark["window"] = time.time()
        warm_model(workspace, ready)

    # Once only: the slot is removed by Qt itself after the first picture (no manual disconnect, as boot.py)
    window.frameSwapped.connect(first_frame, Qt.ConnectionType.SingleShotConnection)


def main():
    from .boot import main as boot

    return boot()
