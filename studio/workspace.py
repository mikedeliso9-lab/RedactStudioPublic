"""The workspace: open files, face choices, History (undo / redo), live rendering, Hold to reveal, video analysis,
playback and scrubbing. Heavy work runs on background threads; QML only receives finished (hidden) pictures and
the outlines that belong to exactly that picture."""

import copy
import json
import math
import secrets
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import cv2
import numpy as np
from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

import core
from engine import crop as crops
from engine import edit, identity, keys, reframe, render, stickers, transcribe

from . import motion, paths
from .frames import FrameSource
from .i18n import tr
from .jobs import PauseStop, Throttle, background, on_ui
from .playback import Player, Sound
from .qtutil import qprop, setp
from .video import Decoder, display_scale

if TYPE_CHECKING:  # for the type checker only (never imported when the app runs)
    from types import TracebackType

    from engine.tracking import Analysis

    from .captions_ctl import Captions

EDIT_MIN_SCORE = 0.25  # photo faces below this get no outline
PHOTO_SIDE = 2560  # photos are shown at most this many pixels on the long side (the GPU zooms them)
VIDEO_SIDE = 1920  # video frames: at most 1080p on screen
WAVE_RATE = 50  # the Sound lane: loudness values a second
REVEAL_MAX_MS = 3000  # Hold to reveal: at most this long per press
PLAY_AHEAD_SECONDS = 6  # Play before an analysis: the faces are found this far ahead first
HISTORY_STEPS = 200  # History keeps the newest steps of a file; the oldest are dropped (memory stays bounded)
SCALES = (1.0, 0.5)
SCALES_THOROUGH = (1.0, 0.5, 1.5)
SPEEDS = ("Best", "Faster", "Fastest")
STYLE_NAMES = {"blur": "Blur", "pixelate": "Pixelate", "solid": "Solid", "sticker": "Sticker"}
# Simple mode's Strength (Blur and Pixelate): Light / Strong / Maximum are these strengths, Hardened on. Every value is
# inside the style's own limits (core.strength_range): even Light still makes a face unrecognizable.
STRENGTH_PRESETS = {
    "blur": {"light": 0.2, "strong": 0.3, "maximum": 0.5},
    "pixelate": {"light": 0.25, "strong": 0.35, "maximum": 0.5},
}
STRENGTH_NAMES = {"light": "Light", "strong": "Strong", "maximum": "Maximum"}
LIMITS = {  # name: (low, high, step, label)
    "score": (0.2, 0.95, 0.05, "How sure"),
    "follow": (0.2, 0.9, 0.05, "Keep following"),
    "feather": (0.02, 0.4, 0.01, "Edge softness"),
    "coverage": (0.7, 1.6, 0.05, "Coverage"),
}
COVERAGE_STEP = 0.05


def default_settings(prefs):
    style = str(prefs.get("style", "Blur")).lower()
    style = style if style in core.STYLES else "blur"
    speed = prefs.get("video_speed", "Best")
    return {
        "style": style,
        "blur": float(prefs.get("blur", 0.3)),
        "feather": float(prefs.get("feather", 0.15)),
        "coverage": float(prefs.get("coverage", 1.0)),
        "score": float(prefs.get("score", 0.6)),
        "follow": float(prefs.get("follow", 0.4)),
        "thorough": bool(prefs.get("thorough", False)),
        "speed": speed if speed in SPEEDS else "Best",
        "hardened": prefs.get("hardened", True) is not False,
        "sticker": stickers.known(str(prefs.get("sticker", stickers.DEFAULT))),
    }


def to_core(s, prefs=None):
    prefs = prefs or {}
    return core.Settings(
        score=s["score"],
        follow_score=s["follow"],
        blur=s["blur"],
        feather=s["feather"],
        coverage=s["coverage"],
        scales=SCALES_THOROUGH if s["thorough"] else SCALES,
        style=s["style"],
        name_style=prefs.get("name_style", "phone") if prefs.get("name_style") in core.NAME_STYLES else "phone",
        custom_start=core.clean_custom_start(prefs.get("custom_start", "")),
        video_step=SPEEDS.index(s["speed"]) + 1,
        hardened=s.get("hardened", True),
        sticker=s.get("sticker", "smile"),
    )


def oval_of(cover, coverage) -> dict[str, Any]:
    """The oval really covered, in picture pixels: centre, radii and tilt (what the outline on the canvas shows)."""
    cov = 1.0 if cover.exact else coverage
    # Plain Python numbers: QML can't read NumPy's
    return {
        "cx": float(cover.x + cover.w / 2),
        "cy": float(cover.y + cover.h / 2),
        "rx": float(cover.w * 0.65 * cov),
        "ry": float(cover.h * 0.75 * cov),
        "angle": float(cover.angle),
    }


def inside_oval(o, x, y, slack=1.1):
    r = math.radians(-o["angle"])
    dx, dy = x - o["cx"], y - o["cy"]
    px, py = dx * math.cos(r) - dy * math.sin(r), dx * math.sin(r) + dy * math.cos(r)
    return (px / max(o["rx"], 1)) ** 2 + (py / max(o["ry"], 1)) ** 2 <= slack * slack


SAMPLES = core.RESOURCE_DIR / "assets" / "samples"


def add_sample_faces(path, faces):
    """The bundled sample photo ("Try a sample"): any face the detector missed is added where the sample is known to
    have it (assets/samples/<name>.json), so the sample always works. The list is used only when its "sha256" is the
    photo's own (a list left over from another photo is ignored). Other files: unchanged."""
    import hashlib
    import json

    try:
        if Path(path).resolve().parent != SAMPLES.resolve():
            return faces
        data = json.loads((SAMPLES / (Path(path).stem + ".json")).read_text(encoding="utf-8"))
        if data.get("sha256") != hashlib.sha256(Path(path).read_bytes()).hexdigest():
            return faces
        known = data["faces"]
    except (OSError, ValueError, KeyError, AttributeError):
        return faces
    missed = [[*box, 0.99] for box in known if not any(core.iou(box, f[:4]) > 0.3 for f in faces)]
    if not missed:
        return faces
    return np.vstack([np.asarray(faces, dtype=np.float32).reshape(-1, 5), np.asarray(missed, dtype=np.float32)])


def timecode(frames, fps):
    fps = fps or 30.0
    seconds = int(frames / fps)
    return f"{seconds // 60}:{seconds % 60:02d}"


def _not_face_choices(edits) -> dict[int | str, Any]:
    """What of a video's choices is not about its faces, so it stays when the faces start over: the areas drawn by
    hand and the settings keyed over time."""
    return {k: v for k, v in (edits or {}).items() if k in (core.AREAS, render.KEYS) and v}


class Doc:
    _next = 1

    def __init__(self, path, settings):
        self.id = Doc._next
        Doc._next += 1
        self.path = Path(path)
        self.key = core.path_key(path)
        self.kind = paths.kind_of(path)
        self.video = self.kind == "videos"
        self.s: dict[str, Any] = dict(settings)
        self.loaded = False
        self.error: str | None = None
        self.metadata: list[str] = []
        self.note: str | None = None
        # photos
        self.full: np.ndarray | None = None  # the photo, full size, sRGB
        self.display: np.ndarray | None = None  # ...shrunk for the screen
        self.factor = 1.0  # display pixels per photo pixel
        self.faces = np.empty((0, 5))
        self.override = {"on": [], "off": [], "manual": []}
        # videos
        self.fps = 30.0
        self.total = 0
        self.width = self.height = 0
        self.index = 0  # the frame on screen
        self.raw: Any = None  # (index, frame BGR full size, faces or None): tests read it directly
        # Any: the tests and the captions read these directly (engine/tracking.py Analysis, or None)
        self.analysis: Any = None
        self.play_analysis: Any = None
        self.edits: dict[int | str, Any] = {}  # face numbers (int) and the areas ("areas")
        self.persons: dict[int, str] = {}  # face number -> "Person n"
        self.trim: dict[str, Any] | None = None  # in / out points (the project model has them; part B)
        self.crop: Any = None  # a dict (engine/crop.py), or None when no crop is set (crops.is_set)
        self.history: list[tuple[str, dict[str, Any]]] = []
        self.pos = -1
        self.thumb_version = 0
        # Set by studio/projects.py and the captions (read with getattr(..., default) where they may be missing)
        self.cap: Any = None  # the captions (studio/captions_ctl.py CapDoc), or None
        self.sha256: str | None = None
        self.load_seq = 0  # the newest load of this file (Workspace._load)
        self.preset_faces: Any = None  # a project's faces (photos): a list or an array
        self.first_label: str | None = None
        self.project: dict[str, Any] | None = None  # {"path", "key"} of the saved project, or None
        self.autosave_due = False
        self.analyze_when_loaded = False  # a video to analyze as soon as it has loaded (start_analysis)
        self.redacted_frame: Any = None  # (frame, its shown picture) for the captions' gallery, or None
        self.hdr: str = ""  # "PQ" / "HLG" for an HDR video (engine/hdr.is_hdr), "" otherwise

    @property
    def size(self):
        if self.video:
            return self.width, self.height
        return (self.full.shape[1], self.full.shape[0]) if self.full is not None else (0, 0)

    def choices(self):
        return copy.deepcopy(self.edits if self.video else self.override)

    def set_choices(self, value):
        if self.video:
            self.edits = copy.deepcopy(value)
        else:
            self.override = copy.deepcopy(value)

    def edited(self):
        if self.video:
            return any(self.edits.values())
        return any(self.override.values())

    @property
    def areas(self):
        """The areas drawn by hand (engine/areas.py), kept with the face choices, so History has them too. Reading
        changes nothing (no empty list is added); area_list() is the list to change."""
        holder = self.edits if self.video else self.override
        return holder.get("areas") or []

    def area_list(self):
        holder = self.edits if self.video else self.override
        return holder.setdefault("areas", [])

    def area(self, area_id):
        return next((a for a in self.areas if a["id"] == int(area_id)), None)


class LatestOnly:
    """One background thread that runs only the newest job given to it (older ones waiting are dropped)."""

    def __init__(self, name):
        self.cond = threading.Condition()
        self.job = None
        self.alive = True
        threading.Thread(target=self.run, daemon=True, name=name).start()

    def submit(self, fn):
        with self.cond:
            self.job = fn
            self.cond.notify()

    def stop(self):
        self.alive = False
        with self.cond:
            self.cond.notify()

    def run(self):
        while self.alive:
            with self.cond:
                while self.job is None and self.alive:
                    self.cond.wait(0.5)
                fn, self.job = self.job, None
            if fn is not None:
                try:
                    fn()
                except Exception:
                    import sys

                    sys.excepthook(
                        *cast("tuple[type[BaseException], BaseException, TracebackType]", sys.exc_info())
                    )  # the "Something went wrong" window (studio/crash.py)
            fn = None  # (never kept while waiting: a finished job holds its file, and the file its analysis)


BRIEF_SECONDS = 1.0  # videos: a person on screen for less than this in all is listed under "Brief faces"


class Workspace(QObject):
    docsChanged = Signal()
    docChanged = Signal()
    settingsChanged = Signal()
    viewChanged = Signal()
    historyChanged = Signal()
    overlayChanged = Signal()
    facesChanged = Signal()
    busyChanged = Signal()
    videoChanged = Signal()
    soundChanged = Signal()
    lanesChanged = Signal()
    scopeChanged = Signal()
    popRequested = Signal(float, float, float, float, float)  # cx, cy, rx, ry, angle (picture pixels)
    frameArrived = Signal()
    jobChanged = Signal()  # the analysis of the file on screen: progress, faces, filmstrip, status
    areasChanged = Signal()  # the areas drawn by hand (their place at this frame), or which one is selected
    trimChanged = Signal()  # trim / split (engine/edit.py): the kept segments, the selected one
    cropChanged = Signal()  # crop / aspect (engine/crop.py)
    timelineThumbsChanged = Signal()  # the Video lane's small pictures (redacted)
    waveformChanged = Signal()  # the Sound lane

    docs = qprop("QVariantList", "docs", "docsChanged", [], readonly=True)
    overlay = qprop("QVariantList", "overlay", "overlayChanged", [], readonly=True)
    hiddenCount = qprop(int, "hiddenCount", "overlayChanged", 0, readonly=True)  # faces only (areas: areaShown)
    faces = qprop("QVariantList", "faces", "facesChanged", [], readonly=True)
    # videos: groups of people who may be one person (engine/identity.py), the biggest first: {id, label, thumb,
    # first, others: [{id, label, thumb, first, alike}]}
    samePeople = qprop("QVariantList", "samePeople", "lanesChanged", [], readonly=True)
    history = qprop("QVariantList", "history", "historyChanged", [], readonly=True)
    busy = qprop(bool, "busy", "busyChanged", False, readonly=True)
    busyText = qprop(str, "busyText", "busyChanged", "", readonly=True)
    busyProgress = qprop(float, "busyProgress", "busyChanged", -1.0, readonly=True)
    busySeconds = qprop(float, "busySeconds", "busyChanged", -1.0, readonly=True)  # time left, -1 = no estimate yet
    canCancel = qprop(bool, "canCancel", "busyChanged", False, readonly=True)
    revealing = qprop(bool, "revealing", "viewChanged", False, readonly=True)
    revealLocked = qprop(bool, "revealLocked", "viewChanged", False, readonly=True)
    frameIndex = qprop(int, "frameIndex", "videoChanged", 0, readonly=True)
    playing = qprop(bool, "playing", "videoChanged", False, readonly=True)
    rate = qprop(float, "rate", "videoChanged", 0.0, readonly=True)
    playFps = qprop(float, "playFps", "videoChanged", 0.0, readonly=True)
    # Sound while playing (studio/playback.py): volume 0..1 and mute, kept for this session only
    volume = qprop(float, "volume", "soundChanged", 1.0, readonly=True)
    muted = qprop(bool, "muted", "soundChanged", False, readonly=True)
    hasSound = qprop(bool, "hasSound", "soundChanged", False, readonly=True)  # the video playing has sound
    # The picture size while playing: 1 = full, 0.5 half, 0.25 quarter (Settings > Playback quality)
    playQuality = qprop(float, "playQuality", "videoChanged", 1.0, readonly=True)
    avOffsetMs = qprop(float, "avOffsetMs", "videoChanged", 0.0, readonly=True)  # sound / picture, the last play
    # Marks (I / O) and looping between them; the speed Space plays at (the speed menu)
    markIn = qprop(int, "markIn", "videoChanged", -1, readonly=True)
    markOut = qprop(int, "markOut", "videoChanged", -1, readonly=True)
    looping = qprop(bool, "looping", "videoChanged", False, readonly=True)
    playSpeed = qprop(float, "playSpeed", "videoChanged", 1.0, readonly=True)
    lanes = qprop("QVariantList", "lanes", "lanesChanged", [], readonly=True)
    checks = qprop("QVariantList", "checks", "lanesChanged", [], readonly=True)
    status = qprop(str, "status", "docChanged", "", readonly=True)

    def __init__(self, studio, thumbs):
        super().__init__()
        self.studio = studio
        self.thumbs = thumbs
        self._volume, self._muted = 1.0, False  # the sound (this session only)
        self._markIn = self._markOut = -1
        self._looping, self._playSpeed = False, 1.0
        self._scrub_at = 0.0  # when the last short scrub sound started
        self.queue = None
        # the captions controller (studio/captions_ctl.py), set by the App before any use
        self.captions: Captions = cast("Captions", None)
        self.analyzer = None  # studio/analyzer.py, set by the App: every video is analyzed before the workspace
        self.projects = None  # studio/projects.py (autosave), set by the App
        self._preview = None  # the ANALYZE screen's preview playback: (started at, first frame)
        self._selectedArea = -1  # the area selected on the picture (its id), -1: none
        self._selectedSegment = -1  # the kept part of the video selected on the timeline (trim / split)
        self.docs_list = []
        self.doc: Doc | None = None  # the file on screen (set in open and close)
        self.token = 0
        self.view = FrameSource("main")  # the hidden picture
        self.reveal_view = FrameSource("reveal")  # the original, only while Hold to reveal is held
        self._docs = []
        self._overlay = []
        self._hiddenCount = 0
        self._faces = []
        self._history = []
        self._busy = False
        self._busyText = ""
        self._busyProgress = -1.0
        self._busySeconds = -1.0
        self._canCancel = False
        self._revealing = False
        self._revealLocked = False
        self._reveal_doc = None  # the file a reveal started on (studio: stop_reveal_if_other_file)
        self._frameIndex = 0
        self._playing = False
        self._rate = 0.0
        self._playFps = 0.0
        self._lanes = []
        self._checks = []
        self._status = ""
        self._previewOn = False
        self._scope = "all"
        self._sliding = False
        self._pending_pop = None
        self.renderer = LatestOnly("renderer")
        from .render_cache import DEFAULT_MB, RenderCache

        # Finished preview pictures (memory only), so scrubbing over parts already seen is instant
        self.cache = RenderCache(studio.prefs.get("render_cache_mb", DEFAULT_MB))
        self.decoder = Decoder(self._decoded)
        self.thumb_maker = LatestOnly("timeline thumbs")  # the Video lane's pictures: the newest request wins
        self._tl_thumbs = []
        self._wave = []
        from .proxies import Proxies

        # Large videos: a small encrypted copy of the frames for quick editing (View > Use proxies; never exported)
        self.proxies = Proxies(self._proxy_moved)
        self.detector = None
        self.detect_lock = threading.Lock()
        self.load_lock = threading.Lock()  # (a load's number checked and its faces written in one step)
        self.persons_lock = threading.Lock()  # (names are also given on the render thread: one step)
        self.slot_lock = threading.Lock()  # (the player thread and the interface thread share play_slot)
        self.lanes_gen = 0  # the newest timeline lanes request: an older one never publishes its lanes
        self.job_stop = None
        self.player = None
        self.play_slot: tuple[Any, ...] | None = None  # (token, index, picture, revealed, hidden) while playing
        self.play_frames = []
        self.reveal_timer = QTimer(self)
        self.reveal_timer.setSingleShot(True)
        self.reveal_timer.timeout.connect(self._reveal_timeout)
        self.lane_timer = QTimer(self)
        self.lane_timer.setSingleShot(True)
        self.lane_timer.setInterval(60)
        self.lane_timer.timeout.connect(self._update_lanes)
        self.crop_path_timer = QTimer(self)  # (a reframed crop's full path, once a drag pauses: see setCrop)
        self.crop_path_timer.setSingleShot(True)
        self.crop_path_timer.setInterval(120)
        self.crop_path_timer.timeout.connect(self._crop_path_now)
        self._reverse_gen = 0  # (only the newest J chain keeps stepping)

    # ---------- set-up ----------
    def attach(self, window):
        pass

    @Property(QObject, constant=True)
    def mainFrame(self):
        return self.view

    @Property(QObject, constant=True)
    def revealFrame(self):
        return self.reveal_view

    def shutdown(self):
        self._stop_player()
        if self.job_stop is not None:
            self.job_stop.cancel()
        self.proxies.shutdown()
        self.thumb_maker.stop()
        self.renderer.stop()
        self.decoder.stop()

    # ---------- simple properties ----------
    @Property(bool, notify=docChanged)
    def hasDoc(self):
        return self.doc is not None

    @Property(bool, notify=docChanged)
    def isVideo(self):
        return self.doc is not None and self.doc.video

    @Property(bool, notify=docChanged)
    def loaded(self):
        return self.doc is not None and self.doc.loaded

    @Property(str, notify=docChanged)
    def docName(self):
        return self.doc.path.name if self.doc else ""

    @Property(str, notify=docChanged)
    def docPath(self):
        return str(self.doc.path) if self.doc else ""

    @Property(str, notify=docChanged)
    def docInfo(self):
        d = self.doc
        if d is None or not d.loaded:
            return ""
        w, h = d.size
        kind = d.path.suffix.upper().lstrip(".")
        if d.video:
            return f"{w} × {h}   ·   {kind}   ·   {d.fps:.2f} fps   ·   {timecode(d.total, d.fps)}"
        return f"{w} × {h}   ·   {kind}"

    @Property(str, notify=docChanged)
    def metadataNote(self):
        d = self.doc
        if d is None or not d.metadata:
            return ""
        return "Contains " + ", ".join(d.metadata) + ". Removed from everything the app saves."

    @Property(int, notify=docChanged)
    def pictureWidth(self):
        return self.doc.size[0] if self.doc else 0

    @Property(int, notify=docChanged)
    def pictureHeight(self):
        return self.doc.size[1] if self.doc else 0

    @Property(int, notify=docChanged)
    def frameCount(self):
        return self.doc.total if self.doc and self.doc.video else 0

    @Property(float, notify=docChanged)
    def fps(self):
        return self.doc.fps if self.doc and self.doc.video else 30.0

    @Property(bool, notify=docChanged)
    def analyzed(self):
        return self._analysis_current() is not None

    # ---------- areas: what QML shows and edits ----------
    def _area_frame(self, d):
        return d.index if d.video else None

    def _area_item(self, d, a):
        from engine import areas as area_model

        frame = self._area_frame(d)
        x, y, w, h, r = area_model.geometry(a, frame)
        on = area_model.active(a, frame)
        own = a.get("own") or None
        return {
            "id": int(a["id"]),
            "label": tr("Area {n}", n=a["id"]),
            "x": float(x),
            "y": float(y),
            "w": float(w),
            "h": float(h),
            "rotation": float(r),
            "shape": a.get("shape", "oval"),
            "corner": float(a.get("corner", 0.0)),
            "active": bool(on),
            "own": own is not None,
            "ownStyle": (own or {}).get("style", d.s["style"]),
            "ownHardened": bool((own or {}).get("hardened", d.s.get("hardened", True))),
            "ownSticker": stickers.known((own or {}).get("sticker", d.s.get("sticker", stickers.DEFAULT))),
            "ownBlur": float((own or {}).get("blur", d.s["blur"])),
            "ownFeather": float((own or {}).get("feather", d.s["feather"])),
            "start": int(a.get("start", 0)),
            "end": int(min(a.get("end", core.FOREVER), max(d.total - 1, 0))) if d.video else 0,
            "follow": bool(a.get("follow", False)),
            "unsure": [int(f) for f in a.get("unsure", [])] if d.video else [],
            "description": tr(area_model.describe(a, frame)) if on else tr("Area {n}, not in this frame", n=a["id"]),
        }

    @Property(int, notify=areasChanged)
    def areaShown(self):
        """How many areas are redacted on screen (in this frame)."""
        d = self.doc
        if d is None or not d.loaded:
            return 0
        from engine import areas as area_model

        return sum(1 for a in d.areas if area_model.active(a, self._area_frame(d)))

    @Property("QVariantList", notify=areasChanged)  # pyright: ignore[reportArgumentType] PySide6: Qt type name as a string
    def areaList(self):
        """Every area of the file on screen, at this frame: place and size as parts of the picture, shape, style."""
        d = self.doc
        if d is None or not d.loaded:
            return []
        return [self._area_item(d, a) for a in d.areas]

    def _get_selected_area(self):
        return self._selectedArea

    def _set_selected_area(self, value):
        value = int(value)
        d = self.doc
        if value != -1 and (d is None or d.area(value) is None):
            value = -1
        if value != self._selectedArea:
            self._selectedArea = value
            self.areasChanged.emit()

    selectedArea = Property(int, _get_selected_area, _set_selected_area, notify=areasChanged)

    @Property("QVariantMap", notify=areasChanged)  # pyright: ignore[reportArgumentType] PySide6: Qt type name as a string
    def areaInfo(self):
        """The selected area, for the AREA section of PROPERTIES ({} when none)."""
        d = self.doc
        a = d.area(self._selectedArea) if d is not None and self._selectedArea >= 0 else None
        if d is None or a is None:
            return {}
        item = self._area_item(d, a)
        w, h = d.size
        item.update(pictureW=int(w), pictureH=int(h), count=len(d.areas), index=d.areas.index(a))
        return item

    @Property(bool, notify=docChanged)
    def needsAnalysis(self):
        """A video that was never analyzed: it shows the ANALYZE screen, never the workspace."""
        d = self.doc
        return bool(d and d.video and d.analysis is None)

    @Property("QVariantMap", notify=jobChanged)  # pyright: ignore[reportArgumentType] PySide6: Qt type name as a string
    def analysisJob(self):
        """The analysis of the file on screen, for the ANALYZE screen: status (none, waiting, running, done),
        progress, secondsLeft, faces, strip, and whether it was started automatically."""
        d = self.doc
        if d is None or self.analyzer is None:
            return {"status": "none"}
        state = self.analyzer.state(self._key(d))
        state["auto"] = bool(getattr(d, "auto_started", False))
        state["waitingFor"] = ""
        running = self.analyzer.running
        if state["status"] == "waiting" and running is not None:
            state["waitingFor"] = Path(running.path).name
        return state

    @Property(bool, notify=jobChanged)
    def analyzing(self):
        d = self.doc
        return bool(d and self.analyzer and self.analyzer.state(self._key(d))["status"] in ("waiting", "running"))

    @Property(bool, notify=videoChanged)
    def previewPlaying(self):
        return self._preview is not None

    @Property(bool, notify=docChanged)
    def analysisStale(self):
        d = self.doc
        return bool(d and d.video and d.analysis is not None and self._analysis_current() is None)

    @Property(str, notify=settingsChanged)
    def style(self):
        return self.doc.s["style"] if self.doc else "blur"

    def _value(self, name, fallback):
        return self.doc.s[name] if self.doc else fallback

    @Property(float, notify=settingsChanged)
    def blur(self):
        return self._value("blur", 0.3)

    @Property(float, notify=settingsChanged)
    def feather(self):
        return self._value("feather", 0.15)

    @Property(float, notify=settingsChanged)
    def coverage(self):
        return self._value("coverage", 1.0)

    @Property(float, notify=settingsChanged)
    def score(self):
        return self._value("score", 0.6)

    @Property(float, notify=settingsChanged)
    def follow(self):
        return self._value("follow", 0.4)

    @Property(bool, notify=settingsChanged)
    def thorough(self):
        return bool(self._value("thorough", False))

    @Property(str, notify=settingsChanged)
    def sticker(self):
        return stickers.known(self._value("sticker", stickers.DEFAULT))

    @Property("QVariantList", constant=True)  # pyright: ignore[reportArgumentType] PySide6: Qt type name as a string
    def stickers(self):
        """The stickers to pick from: id, name (in the app's language) and the picture's file: URL ("" if missing)."""
        return [
            {"id": x["id"], "name": tr(x["name"]), "url": Path(x["path"]).as_uri() if x["path"] else ""}
            for x in stickers.listing()
        ]

    @Property(bool, notify=settingsChanged)
    def hardened(self):
        return self._value("hardened", True) is not False

    @Property(str, notify=settingsChanged)
    def speed(self):
        return self._value("speed", "Best")

    @Property(float, notify=settingsChanged)
    def strengthMin(self):
        return core.strength_range(cast(str, self.style))[0]

    @Property(float, notify=settingsChanged)
    def strengthMax(self):
        return core.strength_range(cast(str, self.style))[1]

    @Property(str, notify=settingsChanged)
    def strengthLabel(self):
        return "Block size" if self.style == "pixelate" else "Blur strength"

    @Property(bool, notify=historyChanged)
    def canUndo(self):
        return self.doc is not None and self.doc.pos > 0

    @Property(bool, notify=historyChanged)
    def canRedo(self):
        return self.doc is not None and self.doc.pos < len(self.doc.history) - 1

    def _get_preview(self):
        return self._previewOn

    def _set_preview(self, on):
        if on != self._previewOn:
            self._previewOn = on
            self.viewChanged.emit()
            d = self.doc
            if d is not None and crops.is_set(d.crop):
                self._refresh_live()
                self.render()  # (Preview shows the cropped picture, as saved)

    previewOn = Property(bool, _get_preview, _set_preview, notify=viewChanged)

    def _get_scope(self):
        return self._scope

    def _set_scope(self, value):
        if value in ("frame", "fromHere", "all") and value != self._scope:
            self._scope = value
            self.scopeChanged.emit()

    scope = Property(str, _get_scope, _set_scope, notify=scopeChanged)

    # ---------- opening files ----------
    @Slot(list)
    def openFiles(self, files):
        first = None
        for f in files:
            path = Path(f)
            existing = next((d for d in self.docs_list if d.key == core.path_key(path)), None)
            if existing:
                first = first or existing
                continue
            doc = Doc(path, default_settings(self.studio.prefs))
            self.docs_list.append(doc)
            first = first or doc
        if first is not None:
            self._show_doc(first)
            self.route()

    @Slot(int)
    def select(self, doc_id):
        doc = next((d for d in self.docs_list if d.id == doc_id), None)
        if doc is not None and doc is not self.doc:
            self._show_doc(doc)
            if self.studio.screen in ("workspace", "analyze"):
                self.route()

    # ---------- the ANALYZE screen ----------
    @staticmethod
    def _key(d):
        return f"doc{d.id}"

    def wants_analyze_screen(self, d=None):
        """A video never analyzed, or one being analyzed (again) right now, shows the ANALYZE screen."""
        d = self.doc if d is None else d
        if d is None or not d.video:
            return False
        if d.analysis is None:
            return True
        state = self.analyzer.state(self._key(d))["status"] if self.analyzer is not None else "none"
        return state in ("waiting", "running")

    @Slot()
    def route(self):
        """Show the screen this file belongs on: ANALYZE for a video without an analysis, else the workspace."""
        if self.doc is None:
            return
        self.studio.go("analyze" if self.wants_analyze_screen() else "workspace")

    def guard_screen(self):
        """No dead ends: the workspace never shows a video that was never analyzed (whatever opened it: the
        Workspace button, a hand-over, a sample), and the ANALYZE screen never shows a photo. A reveal never
        outlives the screen it started on (the old page fades out, the reveal layer is above every page)."""
        self.stop_reveal()
        screen = self.studio.screen
        if screen == "workspace" and self.wants_analyze_screen():
            self.studio.go("analyze")
        elif screen == "analyze" and not self.wants_analyze_screen():
            self.studio.go("workspace" if self.doc is not None else "home")

    @Slot()
    def startAnalysis(self):
        d = self.doc
        if d is not None and d.video:
            self.start_analysis(d)

    def start_analysis(self, d, auto=False):
        """Analyze this video (after any other video already being analyzed). Before it is loaded, as soon as it is."""
        if self.analyzer is None:
            return
        d.auto_started = auto
        d.make_captions = bool(
            self.studio.prefs.get("analyze_captions") is True and self.captions is not None and self.captions.available
        )
        if not d.loaded:
            d.analyze_when_loaded = True
            self.jobChanged.emit()
            return
        if d is self.doc:
            self._stop_player()
            self.previewStop()
        self.analyzer.start(
            self._key(d),
            d.path,
            to_core(d.s, self.studio.prefs),
            d.width or 1,
            lambda job, a: self._analyzed(d, job, a),
        )
        if d.make_captions:  # "Also make captions": heard at the same time as the faces are followed
            self.captions.start_with_analysis(d, self._caption_language())
        if d is self.doc:
            self.route()
        self.jobChanged.emit()
        self._publish_docs()

    @Slot()
    def cancelAnalysis(self):
        """Stop the analysis of the file on screen: nothing is changed, the ANALYZE screen shows its options again."""
        d = self.doc
        if d is None or self.analyzer is None:
            return
        d.analyze_when_loaded = False
        self.analyzer.cancel(self._key(d))
        if self.captions is not None:
            self.captions.stop_with_analysis(d)
        self.jobChanged.emit()

    def on_job(self, key):
        """The Analyzer moved on: the screen and MEDIA follow (MEDIA at most a few times a second)."""
        if self.doc is not None and key == self._key(self.doc):
            self.jobChanged.emit()
        now = time.monotonic()
        if now - getattr(self, "_docs_at", 0.0) > 0.25:
            self._docs_at = now
            self._publish_docs()

    def _analyzed(self, d, job, analysis):
        """An analysis ended (on the interface thread)."""
        self._publish_docs()
        if analysis is None:
            if self.captions is not None:
                self.captions.stop_with_analysis(d)  # (started with it: nothing was changed yet)
            if job.status == "failed":
                self.studio.say(
                    tr("This video couldn't be analyzed: it may be damaged. Try converting it to MP4, then open that.")
                )
            return
        if d not in self.docs_list:
            return  # closed during its analysis: it is not revived, nor autosaved
        again = d.analysis is not None
        d.analysis = analysis
        d.play_analysis = None
        if again:
            # The faces of the old analysis are gone: choices made for them could show or hide the wrong face, so
            # they start fresh (the confirmation said so), and History starts here. The areas drawn by hand and the
            # settings keyed over time (edits["keys"]) are not face choices: they stay (as with Reset faces)
            d.edits = _not_face_choices(d.edits)
            with self.persons_lock:
                d.persons = {}
            d.history = [(tr("Analyzed again"), self._snapshot(d))]
            d.pos = 0
        s = to_core(d.s)
        tracks = len(analysis.listed(s.follow_score))
        self.studio.say(
            tr("Analysis finished: 1 face followed. Click a face to redact or show it.")
            if tracks == 1
            else tr("Analysis finished: {count} faces followed. Click a face to redact or show it.", count=tracks)
        )
        if d is self.doc:
            self.docChanged.emit()
            self.areasChanged.emit()
            self._publish_history()
            self._update_lanes()
            self._request_frame(d.index)
            if self.studio.screen == "analyze":
                self.studio.go("workspace")  # the transition into the workspace
        if d is self.doc:
            self._edited(now=True)  # an analysis is worth keeping at once
        elif self.projects is not None:
            d.autosave_due = True  # a file in the background: autosaved at once, as the current one is (_edited)
            self.projects.autosave_now()
        if getattr(d, "make_captions", False):
            d.make_captions = False
            d.captions_pending = True
            if d is self.doc:
                self._captions_when_ready(d)
        self.jobChanged.emit()

    def _caption_language(self) -> str:
        """The language chosen for "Also make captions" (ANALYZE screen or Settings). "" = find it automatically."""
        lang = self.studio.prefs.get("analyze_captions_language")
        return lang if isinstance(lang, str) and lang in transcribe.LANGUAGES else ""

    def _captions_when_ready(self, d):
        """Also make captions (chosen on the ANALYZE screen): once the video is on screen in the workspace. They were
        started with the analysis: finished, they go in at once; still running, the busy card follows them."""
        job = getattr(d, "caption_job", None)
        if job is not None and job.done and d.analysis is not None:
            self.captions.apply_when_ready(d)
            return
        if getattr(d, "captions_pending", False) and d is self.doc and d.analysis is not None and not self._busy:
            d.captions_pending = False
            language = self._caption_language()
            if getattr(d, "caption_job", None) is not None:
                self.captions.generate(language)  # (attaches to the one already running)
                return
            QTimer.singleShot(300, lambda: self.captions.generate(language) if d is self.doc else None)

    # ---------- the ANALYZE screen's preview: plays with every face hidden (found frame by frame) ----------
    @Slot()
    def previewPlay(self):
        d = self.doc
        if d is None or not d.video or not d.loaded or self.analyzing:
            return
        start = d.index if d.index < d.total - 1 else 0
        self._preview = (time.monotonic(), start)
        self.videoChanged.emit()
        self._request_frame(start)

    @Slot()
    def previewStop(self):
        if self._preview is not None:
            self._preview = None
            self.videoChanged.emit()

    def _preview_next(self, d, index):
        """After a preview frame is on screen: the frame that belongs to this moment (frames are skipped when
        finding the faces takes longer than a frame lasts)."""
        if self._preview is None or d is not self.doc:
            return
        started, first = self._preview
        nxt = max(index + 1, first + int((time.monotonic() - started) * (d.fps or 30.0)))
        if nxt >= d.total:
            self.previewStop()
            return
        QTimer.singleShot(0, lambda: self._request_frame(nxt) if self._preview is not None else None)

    def _show_doc(self, doc):
        self._settle_crop()  # (the file being left keeps its exact reframe path)
        self._stop_player()
        self.previewStop()
        self.endReveal()
        self.clearMarks()  # (the marks and loop of one file never apply to the next)
        self._selectedArea = -1
        self.doc = doc
        self.token += 1
        if self.view is not None:
            self.view.clear()
        setp(self, "overlay", [], self.overlayChanged)
        setp(self, "hiddenCount", 0, self.overlayChanged)
        setp(self, "frameIndex", doc.index, self.videoChanged)
        self._publish_docs()
        self.docChanged.emit()
        self.areasChanged.emit()  # (the areas on screen are this file's: never the last file's)
        self._selectedSegment = -1
        self.trimChanged.emit()
        self.cropChanged.emit()
        self.settingsChanged.emit()
        self._publish_history()
        setp(self, "samePeople", [], self.lanesChanged)
        self._publish_lanes([], [])
        if not doc.loaded:
            self._load(doc)
        else:
            self._after_load(doc)
        if (
            doc.video
            and doc.analysis is None
            and self.analyzer is not None
            and self.analyzer.job(self._key(doc)) is None
            and not getattr(doc, "auto_tried", False)
            # (simple mode, Advanced off: always; the parent only waits for the faces)
            and (self.studio.prefs.get("analyze_auto") is True or not self.studio.prefs.get("advanced", False))
        ):
            doc.auto_tried = True  # once: after CANCEL or "Change settings" it waits for ANALYZE VIDEO
            self.start_analysis(doc, auto=True)
        self.jobChanged.emit()

    @Slot()
    def closeCurrent(self):
        if self.doc is None:
            return
        self._settle_crop()
        self._stop_player()
        self.previewStop()
        self.endReveal()
        self.clearMarks()
        if self.job_stop is not None:
            self.job_stop.cancel()
        i = self.docs_list.index(self.doc)
        self._forget_doc(self.doc)
        self.doc = None
        if self.docs_list:
            self._show_doc(self.docs_list[min(i, len(self.docs_list) - 1)])
        else:
            if self.view is not None:
                self.view.clear()
            self._publish_docs()
            self.docChanged.emit()
            self.areasChanged.emit()
            setp(self, "samePeople", [], self.lanesChanged)
            self._publish_history()
            setp(self, "overlay", [], self.overlayChanged)
            self.studio.go("home")

    def _forget_doc(self, d: Doc) -> None:
        """Let go of a file: its analysis, captions, proxy, pictures and its place in the list (closeCurrent, and
        a background file that cannot be read)."""
        if self.analyzer is not None:
            self.analyzer.forget(self._key(d))  # a closed file is not analyzed any more, nor kept
        job = getattr(d, "caption_job", None)
        if job is not None:
            job.stop.cancel()  # nor transcribed
        self.proxies.remove(d)  # its proxy is deleted at once
        if self.projects is not None:
            self.projects.closed(d)
        self.decoder.close(d.path)
        self.cache.drop(d.id)
        self.thumbs.drop(f"media{d.id}")
        # its people's pictures and timeline pictures go too, and with them the last reference to its analysis
        for prefix in (f"person{d.id}_", f"tl{d.id}_"):
            self.thumbs.drop_prefix(prefix)
        made = self.__dict__.get("_thumbs_made", {})
        for key in [k for k in made if k.startswith(f"person{d.id}_")]:
            del made[key]
        self.docs_list.remove(d)

    def _set_gallery(self, token: int, d: Doc, index: int, redacted: Any) -> None:
        """The picture the Text Style gallery and the eyedropper use (Doc.redacted_frame): only while it is still the
        frame on screen; a slower, older render never overwrites it."""
        if token == self.token and d is self.doc and d.raw is not None and d.raw[0] == index:
            d.redacted_frame = (index, redacted)

    def _load(self, doc):
        self._set_busy(True, f"Opening {doc.path.name}…", -1)
        token = self.token
        # Each load of this file has a number: only the newest may write its faces (Find more faces switched twice
        # quickly: an older search finishing last would show faces the setting no longer says)
        with self.load_lock:
            seq = doc.load_seq = doc.load_seq + 1
            doc.error = None  # (an older load's failure never closes the file this load opens)
            doc.loaded = False  # (one step with the number: an older load can no longer mark it loaded)

        def work():
            try:
                if doc.video:
                    from engine.hdr import open_video

                    cap = open_video(doc.path)  # every original through hdr.open_video (HDR: the tone-mapped pipe)
                    try:
                        if not cap.isOpened() or not cap.read()[0]:
                            raise ValueError("could not open")
                        doc.fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
                        doc.total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
                        doc.width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
                        doc.height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                    finally:
                        cap.release()  # (also when the file cannot be read: it is let go of)
                    from engine.hdr import is_hdr

                    doc.hdr = is_hdr(doc.path)  # "PQ" / "HLG": shown and saved tone-mapped to standard video
                    found = core.video_metadata_found(doc.path)
                    doc.metadata = found or []
                else:
                    img, note = core.load_photo(doc.path)  # sRGB, like the saved file
                    if img is None:
                        raise ValueError("could not read")
                    s = core.Settings(
                        score=0.2, follow_score=0.2, scales=SCALES_THOROUGH if doc.s["thorough"] else SCALES
                    )
                    if getattr(doc, "preset_faces", None) is not None:
                        faces = doc.preset_faces  # a project: the faces it was made with
                    else:
                        with self.detect_lock:
                            if self.detector is None:
                                self.detector = core.make_detector(s)
                            faces = add_sample_faces(doc.path, core.detect_faces(img, self.detector, s))
                    order = np.argsort(faces[:, 0]) if len(faces) else []
                    factor = display_scale(img.shape[1], img.shape[0], PHOTO_SIDE)
                    display = (
                        img
                        if factor == 1.0
                        else cv2.resize(
                            img,
                            (round(img.shape[1] * factor), round(img.shape[0] * factor)),
                            interpolation=cv2.INTER_AREA,
                        )
                    )
                    metadata = core.metadata_found(doc.path)
                    with self.load_lock:  # everything in one step, by the newest load of this file only
                        if seq != doc.load_seq:
                            return  # a newer load of this file writes it (and ends the busy card)
                        doc.faces = faces[order] if len(faces) else faces
                        doc.full, doc.factor, doc.display = img, factor, display
                        doc.note, doc.metadata = note, metadata
                        doc.loaded = True
                if doc.video:
                    doc.loaded = True
            except Exception:
                from .messages import damaged, why_not

                error = why_not(doc.path) or damaged(doc.path)
                with self.load_lock:
                    if seq != doc.load_seq:
                        return  # (an older load: only the newest one may report the file as unreadable)
                    doc.error = error

            def done():
                if seq != doc.load_seq:
                    return  # (an older load: the newest one reports, or closes the file if it fails)
                if doc.error:
                    self._set_busy(False)
                    self.studio.say(doc.error)
                    if doc is self.doc:
                        self.closeCurrent()
                    elif doc in self.docs_list:
                        self._forget_doc(doc)  # a file in the background that cannot be read: removed, as closing it
                        self._publish_docs()
                    return
                if not doc.history:
                    doc.history = [
                        (getattr(doc, "first_label", None) or "Opened " + doc.path.name, self._snapshot(doc))
                    ]
                    doc.pos = 0
                if doc is self.doc and token == self.token:
                    self._set_busy(False)
                    self._after_load(doc)
                elif (self.doc is None or self.doc.loaded) and str(getattr(self, "_busyText", "")).startswith(
                    "Opening"
                ):
                    self._set_busy(False)  # (another file, already open, or none, meanwhile: this card ends too)
                if getattr(doc, "hdr", "") and not getattr(doc, "hdr_said", False):
                    doc.hdr_said = True
                    self.studio.say(
                        tr(
                            "This is an HDR video. RedactStudio shows and saves it as standard video, with its colours adjusted."
                        )
                    )

            on_ui(done)

        background(work, name="load")

    def _after_load(self, doc):
        self.docChanged.emit()
        self._publish_history()
        if doc.video and self.use_proxies() and self.proxies.wanted(doc):
            self.proxies.start(doc)  # (once: a proxy being made or done is kept)
        self._tl_thumbs = []
        self.timelineThumbsChanged.emit()
        self._wave = []
        self.waveformChanged.emit()
        if doc.video:
            self._make_waveform(doc)
        if doc.video and getattr(doc, "analyze_when_loaded", False):
            doc.analyze_when_loaded = False
            self.start_analysis(doc, auto=getattr(doc, "auto_started", False))
        if doc.video:
            self._captions_when_ready(doc)
        if doc.video:
            self._update_lanes()
            self._request_frame(doc.index)
        else:
            self.render()

    # ---------- settings and History ----------
    def _snapshot(self, doc):
        """The edit part of the project model (engine/project.py): what History keeps and restores."""
        self._settle_crop(doc)  # (History, autosave and projects never keep a reframe path made during a drag)
        return {
            "s": dict(doc.s),
            "choices": doc.choices(),
            "cap": copy.deepcopy(getattr(doc, "cap", None)),
            "trim": copy.deepcopy(doc.trim),
            "crop": copy.deepcopy(doc.crop),
        }

    def _push(self, label, d=None):
        """A History step for the file shown, or for `d` (work that ends after another file was chosen)."""
        d = d or self.doc
        if d is None:
            return
        d.history = d.history[: d.pos + 1]
        d.history.append((label, self._snapshot(d)))
        if len(d.history) > HISTORY_STEPS:
            del d.history[: len(d.history) - HISTORY_STEPS]  # (the oldest steps go first)
        d.pos = len(d.history) - 1
        if d is self.doc:
            self._publish_history()
        self._edited()

    def _edited(self, now=False):
        """Autosave (studio/projects.py): after a change, or at once after an important action."""
        if self.projects is not None:
            self.projects.edited(now)

    def _publish_history(self):
        d = self.doc
        items = []
        if d is not None:
            items = [
                {"label": label, "index": i, "current": i == d.pos, "undone": i > d.pos}
                for i, (label, _) in enumerate(d.history)
            ]
        setp(self, "history", items[::-1], self.historyChanged)
        self.historyChanged.emit()

    def _restore(self, pos):
        d = self.doc
        if d is None or not 0 <= pos < len(d.history):
            return
        self.crop_path_timer.stop()  # (the restored crop keeps its stored path)
        d.pos = pos
        snap = d.history[pos][1]
        thorough_before = d.s.get("thorough")
        d.s = dict(snap["s"])
        d.set_choices(snap["choices"])
        d.cap = copy.deepcopy(snap.get("cap"))  # captions, transcript and text style (studio/captions_ctl.py)
        d.trim, d.crop = copy.deepcopy(snap.get("trim")), copy.deepcopy(snap.get("crop"))
        self._selectedSegment = -1
        self.trimChanged.emit()
        self.cropChanged.emit()
        if self.captions is not None:
            self.captions._doc_changed()
        self.settingsChanged.emit()
        self.docChanged.emit()
        self._publish_history()
        self._changed_choices()
        self._edited()
        if not d.video and d.s.get("thorough") != thorough_before:
            self._detect_again(d)  # (the faces shown always come from the search the setting says)

    @Slot()
    def undo(self):
        if self.canUndo:
            assert self.doc is not None  # (canUndo: a file is open)
            self._restore(self.doc.pos - 1)

    @Slot()
    def redo(self):
        if self.canRedo:
            assert self.doc is not None  # (canRedo: a file is open)
            self._restore(self.doc.pos + 1)

    @Slot(int)
    def jumpHistory(self, pos):
        self._restore(pos)

    def _remember_defaults(self):
        assert self.doc is not None
        s = self.doc.s
        self.studio.prefs.update(
            {
                "style": STYLE_NAMES[s["style"]],
                "blur": s["blur"],
                "feather": s["feather"],
                "coverage": s["coverage"],
                "score": s["score"],
                "follow": s["follow"],
                "thorough": s["thorough"],
                "video_speed": s["speed"],
                "hardened": s.get("hardened", True) is not False,
                "sticker": s.get("sticker", stickers.DEFAULT),
            }
        )
        paths.save_prefs(
            {
                k: self.studio.prefs[k]
                for k in (
                    "style",
                    "blur",
                    "feather",
                    "coverage",
                    "score",
                    "follow",
                    "thorough",
                    "video_speed",
                    "hardened",
                    "sticker",
                )
            }
        )

    @Slot(str, bool)
    def setStyle(self, style, commit=True):
        d = self.doc
        if d is None or style not in core.STYLES or d.s["style"] == style:
            return
        preset = self._preset_of(d)  # (Strong on Blur stays Strong on Pixelate)
        d.s["style"] = style
        low, high = core.strength_range(style)
        if preset and preset in STRENGTH_PRESETS.get(style, {}):
            d.s["blur"] = STRENGTH_PRESETS[style][preset]
        d.s["blur"] = min(max(d.s["blur"], low), high)
        self.settingsChanged.emit()
        if commit:  # (commit=False: a live preview, no History step and no new default yet)
            self._push(f"Style: {STYLE_NAMES[style]}")
            self._remember_defaults()
        self.render()

    @Property(str, notify=settingsChanged)
    def strengthPreset(self):
        """The strength's name ("light", "strong", "maximum") when it is one of them (Hardened on); "" when set by hand."""
        return self._preset_of(self.doc)

    @staticmethod
    def _preset_of(d) -> str:
        if d is None or not d.s.get("hardened", True):
            return ""
        for name, value in STRENGTH_PRESETS.get(d.s["style"], {}).items():
            if abs(float(d.s["blur"]) - value) < 1e-6:
                return name
        return ""

    @Slot(str)
    def setStrengthPreset(self, name):
        """Simple mode's Strength: one History step (and the new default), as a style change."""
        d = self.doc
        presets = STRENGTH_PRESETS.get(d.s["style"], {}) if d is not None else {}
        if d is None or name not in presets or self._preset_of(d) == name:
            return
        low, high = core.strength_range(d.s["style"])
        d.s["blur"] = min(max(presets[name], low), high)
        d.s["hardened"] = True
        self.settingsChanged.emit()
        self._push(tr("Strength: {name}", name=tr(STRENGTH_NAMES[name])))
        self._remember_defaults()
        self.render()

    @Slot(str, bool)
    def setSticker(self, sticker_id, commit=True):
        """The sticker the Sticker style draws (an id from `stickers`). commit=False: a live preview only."""
        d = self.doc
        sid = stickers.known(sticker_id)
        if d is None or d.s.get("sticker", stickers.DEFAULT) == sid:
            return
        d.s["sticker"] = sid
        self.settingsChanged.emit()
        if commit:
            self._push(tr("Sticker: {name}", name=stickers.STICKERS[sid][1]))
            self._remember_defaults()
        self.render()

    @Slot(str, "QVariant")
    def setValue(self, name, value):
        """A slider or number moved: the canvas updates live. One History step comes with commit()."""
        d = self.doc
        if d is None:
            return
        if name == "blur":
            low, high = core.strength_range(d.s["style"])
            value = min(max(float(value), low), high)
        elif name in LIMITS:
            low, high, _, _ = LIMITS[name]
            value = min(max(float(value), low), high)
        elif name in ("thorough", "hardened"):
            value = bool(value)
        elif name == "speed":
            value = value if value in SPEEDS else "Best"
        if d.s.get(name) == value:
            return
        d.s[name] = value
        self._sliding = name in ("blur", "feather", "coverage", "score")
        self.settingsChanged.emit()
        if name in ("thorough", "speed", "follow"):
            self.docChanged.emit()  # the analysis may now be out of date
        if name in ("thorough", "speed", "hardened"):
            self.commit(name)  # (it renders: no second render here)
            if name == "thorough" and not d.video:
                self._detect_again(d)
            return
        self.render()

    def _detect_again(self, d):
        """A photo's faces are searched for again (Find more faces changed). Face choices are boxes, matched by
        overlap, so they stay with their faces. A project's stored faces give way to the new search."""
        d.preset_faces = None
        self._load(d)  # (it marks the file not loaded, in the same step as its number)

    @Slot(str)
    def commit(self, name):
        d = self.doc
        if d is None:
            return
        self._sliding = False
        if name == "blur":
            label = f"{self.strengthLabel} {d.s['blur']:.2f}"
        elif name in LIMITS:
            label = f"{LIMITS[name][3]} {d.s[name]:.2f}"
        elif name == "thorough":
            label = "Find more faces " + ("on" if d.s["thorough"] else "off")
        elif name == "speed":
            label = f"Analysis speed: {d.s['speed']}"
        elif name == "hardened":
            label = "Hardened " + ("on" if d.s["hardened"] else "off")
        else:
            label = name
        last = d.history[d.pos][1]["s"] if d.history else None
        if last is not None and last.get(name) == d.s.get(name):
            self.render()  # nothing really changed (the picture still shows the value as it is)
            return
        self._push(label)
        self._remember_defaults()
        if name in ("score", "follow"):
            self._schedule_lanes()
        self.render()

    @Slot(int)
    def nudgeCoverage(self, direction):
        d = self.doc
        if d is None:
            return
        low, high, step, _ = LIMITS["coverage"]
        value = round(min(max(d.s["coverage"] + direction * step, low), high), 2)
        if value != d.s["coverage"]:
            d.s["coverage"] = value
            self.settingsChanged.emit()
            self.commit("coverage")

    # ---------- faces ----------
    def _photo_ovals(self, d, s, override):
        out = []
        n = 0
        for f in d.faces:
            if f[4] < EDIT_MIN_SCORE:
                continue
            n += 1
            o = oval_of(core.as_cover(f[:4]), s.coverage)
            o.update(
                id=f"f{n}",
                label=f"Face {n}",
                hidden=bool(self._photo_checked(f, s, override)),
                kind="face",
                score=float(f[4]),
            )
            out.append(o)
        return out

    @staticmethod
    def _photo_checked(face, s, override):
        if override and any(core.iou(face, b) > 0.3 for b in override.get("on", [])):
            return True
        if face[4] >= s.score:
            return not (override and any(core.iou(face, b) > 0.3 for b in override["off"]))
        return False

    def _person(self, d, tid):
        with self.persons_lock:  # (also called on the render thread: the check and the name in one step)
            if tid not in d.persons:
                d.persons[tid] = f"Person {len(d.persons) + 1}"
            return d.persons[tid]

    def _people(self, d, analysis, s, edits=None):
        """The people of a video to list, in the order they first appear: {first face: [its faces]} (faces merged
        into one person count once; engine/identity.py)."""
        edits = d.edits if edits is None else edits
        people = {}
        for tid in analysis.listed(s.follow_score):
            people.setdefault(identity.root(edits, tid), []).append(tid)
        return dict(sorted(people.items(), key=lambda kv: min(analysis.tracks[t]["first"] for t in kv[1])))

    def _person_thumb(self, d, analysis, faces):
        """A small picture of one person's face (from the analysis's small frames, memory only): its URL, or "".
        Made once per person and analysis."""
        key = f"person{d.id}_{faces[0]}"
        made = self.__dict__.setdefault("_thumbs_made", {})
        if made.get(key, (None,))[0] is analysis:
            return made[key][1]
        looked = [f for t in faces for f, _ in analysis.looks.get(t, [])]
        frames = sorted(  # the frames this person is seen in, those nearest a look first
            (f for t in faces for f in range(analysis.tracks[t]["first"], analysis.tracks[t]["last"] + 1)),
            key=lambda f: (f not in analysis.scrub, min((abs(f - g) for g in looked), default=0)),
        )
        for f in frames[:400]:
            box = next((p for p in analysis.boxes_at(f) if p.id in faces and p.seen), None)
            near = analysis.scrub_near(f) if box is not None else None
            if near is None or abs(near[0] - f) > 2:  # (a very short piece: the small frame next to it is fine)
                continue
            img = near[1]
            scale = img.shape[1] / max(analysis.size[0], 1)
            assert box is not None  # (near is set only for a box)
            m = 0.25 * box.w
            x0, y0 = int(max(0, (box.x - m) * scale)), int(max(0, (box.y - m) * scale))
            x1 = int(min(img.shape[1], (box.x + box.w + m) * scale))
            y1 = int(min(img.shape[0], (box.y + box.h + m) * scale))
            if x1 - x0 < 8 or y1 - y0 < 8:
                continue
            self.thumbs.put(key, cv2.resize(img[y0:y1, x0:x1], (96, 96), interpolation=cv2.INTER_AREA))
            made[key] = (analysis, f"image://thumbs/{key}?v={time.monotonic_ns()}")
            return made[key][1]
        made[key] = (analysis, "")
        return ""

    def _two_people(self, a_id, b_id):
        """(doc, analysis, first person, second person) for two FACES ids, the one seen first first; or None."""
        d = self.doc
        analysis = self._analysis_current()
        if d is None or analysis is None or not (a_id.startswith("t") and b_id.startswith("t")):
            return None
        a, b = int(a_id[1:]), int(b_id[1:])
        if a not in analysis.tracks or b not in analysis.tracks:
            return None
        if analysis.tracks[b]["first"] < analysis.tracks[a]["first"]:
            a, b = b, a
        return d, analysis, identity.root(d.edits, a), identity.root(d.edits, b)

    @Slot(str, str)
    def mergePeople(self, a_id, b_id):
        """Make two people one (one switch, one lane): the later one is merged into the earlier one."""
        two = self._two_people(a_id, b_id)
        if two is None:
            return
        d, analysis, a, b = two
        if identity.together(analysis, d.edits, a, b):
            self.studio.say(
                tr(
                    "{a} and {b} are on screen at the same time, so they are two people.",
                    a=self._person(d, a),
                    b=self._person(d, b),
                )
            )
            return
        if identity.merge(d.edits, a, b):
            self._push(tr("{b} merged into {a}", a=self._person(d, a), b=self._person(d, b)))
            self._changed_choices()

    @Slot(str, "QVariantList", "QVariantList")
    def mergeGroup(self, a_id, merge_ids, apart_ids):
        """A "Same person?" group answered: the people of merge_ids are merged into a_id, those of apart_ids are
        kept apart from it (never suggested again). One History step."""
        d = self.doc
        analysis = self._analysis_current()
        if d is None or analysis is None or not a_id.startswith("t"):
            return
        a = identity.root(d.edits, int(a_id[1:]))
        merged = 0
        for b_id in merge_ids:
            b = identity.root(d.edits, int(str(b_id)[1:]))
            if b in analysis.tracks and not identity.together(analysis, d.edits, a, b):
                merged += identity.merge(d.edits, a, b)
        for b_id in apart_ids:
            identity.keep_apart(d.edits, a, int(str(b_id)[1:]))
        if not merged and not apart_ids:
            return
        label = self._person(d, a)
        if merged:
            self._push(
                tr("{n} merged into {a}", n=tr("1 person") if merged == 1 else tr("{k} people", k=merged), a=label)
            )
        else:
            self._push(tr("Kept apart from {a}", a=label))
        self._changed_choices()

    @Slot(str, str)
    def keepPeopleApart(self, a_id, b_id):
        """Not the same person: never suggest these two again."""
        two = self._two_people(a_id, b_id)
        if two is None:
            return
        d, _, a, b = two
        identity.keep_apart(d.edits, a, b)
        self._push(tr("{a} and {b} kept apart", a=self._person(d, a), b=self._person(d, b)))
        self._changed_choices()

    @Slot(str)
    def separatePerson(self, face_id):
        """Undo a merge later: every face of this person is its own person again."""
        d = self.doc
        analysis = self._analysis_current()
        if d is None or analysis is None or not face_id.startswith("t"):
            return
        tid = int(face_id[1:])
        if len(identity.members(d.edits, tid, analysis.tracks)) < 2:
            return
        label = self._person(d, identity.root(d.edits, tid))
        identity.separate(d.edits, tid, analysis.tracks)
        self._push(tr("{a} separated", a=label))
        self._changed_choices()

    @Slot(str, result="QVariantList")
    def mergeChoices(self, face_id):
        """The people this person can be merged with (never one on screen at the same time): [{id, label}]."""
        d = self.doc
        analysis = self._analysis_current()
        if d is None or analysis is None or not face_id.startswith("t"):
            return []
        tid = identity.root(d.edits, int(face_id[1:]))
        frames = identity.frames_of(analysis)
        return [
            {"id": f"t{r}", "label": self._person(d, r)}
            for r in self._people(d, analysis, to_core(d.s))
            if r != tid and not identity.together(analysis, d.edits, tid, r, frames)
        ]

    def _video_ovals(self, d, s, edits, analysis, index, faces):
        out = []
        if analysis is not None:
            peaks = core.group_peaks(analysis, edits)
            for p in analysis.boxes_at(index):
                o = oval_of(core.cover_box(p), s.coverage)
                peak = peaks[p.id]
                info = analysis.tracks[p.id]
                o.update(
                    id=f"t{p.id}",
                    label=self._person(d, identity.root(edits, p.id)),
                    hidden=bool(core.track_blurred(p.id, index, peak, s, edits)),
                    kind="track",
                    score=float(peak),
                    range=f"{timecode(info['first'], d.fps)} to {timecode(info['last'], d.fps)}",
                )
                out.append(o)
        elif faces is not None:
            n = 0
            for f in faces:
                if f[4] < EDIT_MIN_SCORE:
                    continue
                n += 1
                o = oval_of(core.as_cover(f[:4]), s.coverage)
                o.update(
                    id=f"d{n}", label=f"Face {n}", hidden=bool(f[4] >= s.score), kind="detected", score=float(f[4])
                )
                out.append(o)
        return out

    @Slot(float, float, result="QVariant")
    def clickAt(self, x, y):
        """A click on the picture (picture pixels). Switches the face under it. Returns what happened, so QML can
        play the sweep: {"hidden": bool, oval...} or None."""
        d = self.doc
        if d is None or not d.loaded or self._playing or self._revealing or self._revealLocked:
            return None
        hits = [o for o in self._overlay if inside_oval(o, x, y)]
        if not hits:
            return None
        return self._switch_oval(min(hits, key=lambda q: q["rx"] * q["ry"]))

    @Slot(str, result="QVariant")
    def toggleFace(self, face_id):
        """Space / Enter on a face chosen with the keyboard on the picture: the same as clicking it."""
        d = self.doc
        if d is None or not d.loaded or self._playing or self._revealing or self._revealLocked:
            return None
        found = [o for o in self._overlay if o["id"] == face_id]
        return self._switch_oval(found[0]) if found else None

    def _switch_oval(self, o):
        d = self.doc
        assert d is not None  # (clickAt and toggleFace check the file first)
        s = to_core(d.s)
        if d.video:
            if o["kind"] == "detected":
                self.studio.say(tr("Analyze the video first, then click a face to redact or show it."))
                return None
            tid = int(o["id"][1:])
            analysis = self._analysis_current()
            if analysis is None:
                return None
            hidden = self._toggle_track(tid, analysis, s)
        elif o["kind"] == "area":
            del d.override["manual"][int(o["id"][1:])]
            self._push(f"{o['label']} removed")
            self._changed_choices()
            return {"hidden": False}
        else:
            face = [f for f in d.faces if f[4] >= EDIT_MIN_SCORE][int(o["id"][1:]) - 1]
            hidden = self._toggle_face(face, s, o["label"])
        result = dict(o)
        result["hidden"] = hidden
        if hidden and motion.animations_on():
            # The sweep plays first; the redaction pops in when it ends (it never fades back in)
            self._pending_pop = result
            QTimer.singleShot(400, lambda t=self.token: self._changed_choices() if t == self.token else None)
        else:
            self._changed_choices()
        return result

    # ---------- the check before saving (SimplePanel's Save; components/ShareCheck.qml) ----------
    CHECK_SMALL = 0.06  # a face narrower than this part of the picture's short side gets "Check this one"
    CHECK_UNSURE = 0.15  # ...and one the app was less sure of than How sure + this

    @Slot(result="QVariantList")
    def checkItems(self):
        """Every redacted face, in order, for the check before saving: {id, label, x, y, w, h (picture pixels, the
        face's box), frame (videos: where the face is biggest; photos: -1), check (small or less sure: "Check this
        one"), why}. Shown faces are left out (they are the person's choice). Kept for checkGo."""
        d = self.doc
        items: list[dict[str, Any]] = []
        if d is None or not d.loaded:
            self._check_items = items
            return items
        s = to_core(d.s)
        short = float(min(d.size)) if d.size else 1.0
        if d.video:
            analysis = self._analysis_current()
            if analysis is not None:
                peaks = core.group_peaks(analysis, d.edits)
                segs = edit.segments(d.trim, d.total)  # (only frames that are saved: a cut part is never checked)
                for r, faces in self._people(d, analysis, s).items():
                    best = None  # (area, frame, box): the frame where this person's face is biggest
                    for t in faces:
                        info = analysis.tracks[t]
                        for f in range(info["first"], info["last"] + 1):
                            if not edit.kept(f, segs):
                                continue
                            for p in analysis.boxes_at(f):
                                if p.id == t and (best is None or p.w * p.h > best[0]):
                                    best = (p.w * p.h, f, p)
                    if best is None:
                        continue
                    _, frame, p = best
                    if not core.track_blurred(p.id, frame, peaks[p.id], s, d.edits):
                        continue
                    peak = max(analysis.tracks[t]["peak"] for t in faces)
                    items.append(self._check_item(f"t{r}", self._person(d, r), (p.x, p.y, p.w, p.h), frame, peak,
                                                  s.score, short))  # fmt: skip
        else:
            n = 0
            for f in d.faces:
                if f[4] < EDIT_MIN_SCORE:
                    continue
                n += 1
                if self._photo_checked(f, s, d.override):
                    items.append(self._check_item(f"f{n}", f"Face {n}", f[:4], -1, f[4], s.score, short))
        self._check_items = items
        return items

    def _check_item(self, face_id, label, box, frame, score, how_sure, short):
        x, y, w, h = (float(v) for v in box)
        small = w < self.CHECK_SMALL * short
        unsure = float(score) < how_sure + self.CHECK_UNSURE
        why = tr("A small face") if small else tr("The app was less sure of this face") if unsure else ""
        return {"id": face_id, "label": label, "x": x, "y": y, "w": w, "h": h, "frame": int(frame),
                "check": bool(small or unsure), "why": why}  # fmt: skip

    @Slot(int)
    def checkGo(self, step):
        """The check's step `step`: a video moves to that face's frame (photos stay)."""
        items = getattr(self, "_check_items", [])
        d = self.doc
        if d is None or not d.video or not 0 <= step < len(items):
            return
        self.seek(items[step]["frame"], False)

    @Slot(result=int)
    def redactEveryone(self):
        """ "Redact everyone again": every face in the FACES list is redacted (in every frame of a video), in ONE
        History step; faces kept visible by a tap are redacted again. Areas drawn by hand stay as they are. Returns how
        many faces changed (0: no step)."""
        d = self.doc
        if d is None or not d.loaded or self._playing:
            return 0
        s = to_core(d.s)
        changed = 0
        if d.video:
            analysis = self._analysis_current()
            if analysis is None:
                return 0
            peaks = core.group_peaks(analysis, d.edits)
            for faces in self._people(d, analysis, s).values():
                members = [m for t in faces for m in identity.members(d.edits, t, analysis.tracks)]
                # Already redacted in every frame: redacted by default and never shown by a choice
                if all(peaks[m] >= s.score for m in members) and all(
                    on for m in members for _, _, on in d.edits.get(m, [])
                ):
                    continue
                for m in members:
                    d.edits[m] = [(0, core.FOREVER, True)]
                changed += 1
        else:
            for face in [f for f in d.faces if f[4] >= EDIT_MIN_SCORE]:
                if not self._photo_checked(face, s, d.override):
                    self._toggle_face(face, s, "", push=False)
                    changed += 1
        if changed:
            self._push(tr("Everyone redacted"))
            self._changed_choices()
        return changed

    def _toggle_face(self, face, s, label, push=True):
        d = self.doc
        assert d is not None  # (callers have an open file)
        override = d.override
        was = self._photo_checked(face, s, override)
        override["on"] = [b for b in override.get("on", []) if core.iou(face, b) <= 0.3]
        override["off"] = [b for b in override["off"] if core.iou(face, b) <= 0.3]
        automatic = face[4] >= s.score
        box = [float(v) for v in face[:4]]
        if not was and not automatic:
            override["on"].append(box)
        elif was and automatic:
            override["off"].append(box)
        if push:
            self._push(f"{label} {'shown' if was else 'redacted'}")
        return not was

    def _toggle_track(self, tid, analysis, s, scope=None, value=None):
        d = self.doc
        assert d is not None  # (callers have an open file)
        frame = d.index
        peak = core.group_peaks(analysis, d.edits)[tid]
        if value is None:
            value = not core.track_blurred(tid, frame, peak, s, d.edits)
        scope = scope or self._scope
        if scope == "frame":
            interval = (frame, frame, value)
        elif scope == "fromHere":
            interval = (frame, core.FOREVER, value)
        else:
            interval = (0, core.FOREVER, value)
        for m in identity.members(d.edits, tid, analysis.tracks):  # a merged person: every face of it
            if scope not in ("frame", "fromHere"):
                d.edits[m] = []
            d.edits.setdefault(m, []).append(interval)
        where = {"frame": " in this frame", "fromHere": " from here on"}.get(scope, "")
        self._push(f"{self._person(d, identity.root(d.edits, tid))} {'redacted' if value else 'shown'}{where}")
        return value

    @Slot(bool)
    def setBriefHidden(self, hidden):
        """The switch of "Brief faces" (videos): every person on screen for less than a second, at once. One
        History step."""
        d = self.doc
        analysis = self._analysis_current()
        if d is None or analysis is None:
            return
        brief = [int(f["id"][1:]) for f in cast("list[dict[str, Any]]", self.faces) if f.get("brief")]
        if not brief:
            return
        for r in brief:
            for m in identity.members(d.edits, r, analysis.tracks):
                d.edits[m] = [(0, core.FOREVER, bool(hidden))]
        what = tr("1 brief face") if len(brief) == 1 else tr("{n} brief faces", n=len(brief))
        self._push(tr("{what} redacted", what=what) if hidden else tr("{what} shown", what=what))
        self._changed_choices()

    @Slot(str, bool)
    def setFaceHidden(self, face_id, hidden):
        """The switch in the FACES list: a whole person (videos) or one face (photos)."""
        d = self.doc
        if d is None:
            return
        s = to_core(d.s)
        if d.video:
            analysis = self._analysis_current()
            if analysis is None:
                return
            self._toggle_track(int(face_id[1:]), analysis, s, scope="all", value=hidden)
        elif face_id.startswith("a"):
            if not hidden:
                del d.override["manual"][int(face_id[1:])]
                self._push(f"Area {int(face_id[1:]) + 1} removed")
        else:
            if not d.loaded:
                return  # (searching again: the list numbers may be the new search's, the screen still the old)
            n = int(face_id[1:])
            faces = [f for f in d.faces if f[4] >= EDIT_MIN_SCORE]
            if not 0 < n <= len(faces):
                return
            face = faces[n - 1]
            if self._photo_checked(face, s, d.override) != hidden:
                self._toggle_face(face, s, f"Face {n}")
        self._changed_choices()

    @Slot(float, float, float, float)
    def addArea(self, x0, y0, x1, y1):
        """An area dragged out by hand (picture pixels), on a photo or a video. It is an oval, redacted, selected
        at once (so it can be adjusted); on a video it starts at the playhead and lasts to the end (drag its lane's ends)."""
        from engine import areas as area_model

        d = self.doc
        if d is None or not d.loaded:
            return
        w, h = float(d.size[0]), float(d.size[1])
        x0, x1 = sorted((float(x0), float(x1)))
        y0, y1 = sorted((float(y0), float(y1)))
        if x1 - x0 < 4 or y1 - y0 < 4:
            return
        area_id = max((a["id"] for a in d.areas), default=0) + 1
        end = max(d.total - 1, 0) if d.video else core.FOREVER
        start = min(max(int(d.index), 0), end) if d.video else 0
        a = area_model.new_area(
            area_id, (x0 + x1) / 2 / w, (y0 + y1) / 2 / h, (x1 - x0) / w, (y1 - y0) / h, "oval", 0.0, start, end
        )
        area_model.clamp(a)  # (the same limits as every other change to an area)
        d.area_list().append(a)
        self._push(tr("Area {n} added", n=area_id))
        self._selectedArea = area_id
        self._changed_choices()

    def _area_or_none(self, area_id):
        d = self.doc
        return (d, d.area(area_id)) if d is not None else (None, None)

    @Slot(int, "QVariantMap")
    def setArea(self, area_id, changes):
        """Change an area while it is dragged or typed (no History step: commitArea makes one). changes: x, y, w,
        h, rotation, shape, corner. On a video, an area that follows what is under it gets a correction at this
        frame instead, and is followed again from there when the change is committed."""
        from engine import areas as area_model

        d, a = self._area_or_none(area_id)
        if d is None or a is None:
            return
        geo = {k: float(changes[k]) for k in ("x", "y", "w", "h", "rotation") if k in changes}
        if "shape" in changes and changes["shape"] in area_model.SHAPES:
            a["shape"] = changes["shape"]
        if "corner" in changes:
            a["corner"] = float(changes["corner"])
        if geo and d.video and a.get("follow"):
            x, y, w, h, r = area_model.geometry(a, d.index)
            cur = {"x": x, "y": y, "w": w, "h": h, "rotation": r}
            cur.update(geo)
            keys.put(a.setdefault("keys", {}), d.index, [cur["x"], cur["y"], cur["w"], cur["h"], cur["rotation"]])
            a["track"] = {f: v for f, v in a.get("track", {}).items() if int(f) < d.index}
            a["refollow_from"] = d.index
        else:
            a.update(geo)
        area_model.clamp(a)
        self.areasChanged.emit()
        self.render()

    @Slot(int, str)
    def commitArea(self, area_id, what):
        """One History step for a change to an area ("move", "size", "rotation", "shape"...)."""
        d, a = self._area_or_none(area_id)
        if d is None or a is None:
            return
        start = a.pop("refollow_from", None)  # (taken out first: the History step must not hold this transient key)
        last = d.history[d.pos][1]["choices"] if d.history else None
        if last is not None and last.get("areas") == d.areas:
            return  # nothing really changed (a click without a drag)
        self._push(tr("Area {n}: {what}", n=area_id, what=what))
        self._changed_choices()
        if start is not None and a.get("follow"):
            self._follow(d, a, start)

    @Slot(int, float, float, float, float, bool, result="QVariantMap")
    def snapArea(self, area_id, x, y, w, h, free):
        """Snap a moving area to the picture's centre and edges and the other areas (Ctrl held: free).
        Returns {x, y, guides: [{axis, at}]} (parts of the picture)."""
        from engine import areas as area_model

        d = self.doc
        if d is None:
            return {"x": x, "y": y, "guides": []}
        pw, ph = d.size
        zoom = float(getattr(self, "_zoom", 1.0))
        sx, sy, touched = area_model.snap(x, y, w, h, d.areas, int(area_id), pw, ph, zoom, free)
        return {"x": sx, "y": sy, "guides": [{"axis": ax, "at": float(at)} for ax, at in touched]}

    @Slot(float)
    def setZoom(self, zoom):
        """Screen pixels per picture pixel (CanvasView): snapping feels the same at every zoom."""
        self._zoom = float(zoom)

    @Slot(int)
    def duplicateArea(self, area_id):
        d, a = self._area_or_none(area_id)
        if d is None or a is None:
            return
        twin = copy.deepcopy(a)
        twin["id"] = max(x["id"] for x in d.areas) + 1
        twin["x"] += 0.03
        twin["y"] += 0.03
        moved = {}
        for f, k in (twin.get("keys") or {}).items():
            v = list(keys.value_of(k))  # type: ignore[arg-type]  # area keys are lists
            keys.put(moved, int(f), [v[0] + 0.03, v[1] + 0.03, *v[2:]], keys.ease_of(k))
        twin["keys"] = moved
        twin["track"] = {f: [v[0] + 0.03, v[1] + 0.03, *v[2:]] for f, v in twin.get("track", {}).items()}
        from engine import areas as area_model

        area_model.clamp(twin)  # (the same limits as every other change to an area)
        d.area_list().insert(d.areas.index(a) + 1, twin)
        self._selectedArea = twin["id"]
        self._push(tr("Area {n} added (a copy of Area {m})", n=twin["id"], m=a["id"]))
        self._changed_choices()

    @Slot(int)
    def deleteArea(self, area_id):
        d, a = self._area_or_none(area_id)
        if d is None or a is None:
            return
        d.area_list().remove(a)
        if self._selectedArea == a["id"]:
            self._selectedArea = -1
        self._push(tr("Area {n} removed", n=a["id"]))
        self._changed_choices()

    @Slot(int, bool)
    def setAreaOwn(self, area_id, on):
        """Use its own style (a copy of the shared one to start from), or the shared style again."""
        d, a = self._area_or_none(area_id)
        if d is None or a is None or bool(a.get("own")) == on:
            return
        a["own"] = (
            {
                "style": d.s["style"],
                "hardened": d.s.get("hardened", True),
                "blur": d.s["blur"],
                "feather": d.s["feather"],
                "sticker": d.s.get("sticker", stickers.DEFAULT),
            }
            if on
            else None
        )
        self._push(tr("Area {n}: its own style", n=a["id"]) if on else tr("Area {n}: the shared style", n=a["id"]))
        self._changed_choices()

    @Slot(int, str, "QVariant")
    def setAreaStyle(self, area_id, name, value):
        """A value of the area's own style (style, hardened, blur, feather, sticker). Sliders: commitArea makes the
        step."""
        d, a = self._area_or_none(area_id)
        if (
            d is None
            or a is None
            or not a.get("own")
            or name not in ("style", "hardened", "blur", "feather", "sticker")
        ):
            return
        if name == "style":
            value = value if value in core.STYLES else "blur"
        elif name == "sticker":
            value = stickers.known(value)
        elif name == "hardened":
            value = bool(value)
        else:
            value = float(value)
            if name == "feather":
                low, high, _, _ = LIMITS["feather"]
                value = min(max(value, low), high)
        a["own"][name] = value
        low, high = core.strength_range(a["own"]["style"])  # (blur within its style's range, also after a style change)
        a["own"]["blur"] = min(max(float(a["own"]["blur"]), low), high)
        self.areasChanged.emit()
        self.render()
        if name in ("style", "hardened", "sticker"):
            self.commitArea(area_id, tr("style"))

    @Slot(int, int, int)
    def setAreaTime(self, area_id, start, end):
        """A video area's first and last frame (its lane's ends). commitArea makes the History step."""
        d, a = self._area_or_none(area_id)
        if d is None or a is None or not d.video:
            return
        last = max(d.total - 1, 0)
        start, end = max(0, min(int(start), last)), max(0, min(int(end), last))
        a["start"], a["end"] = min(start, end), max(start, end)
        self.areasChanged.emit()
        self._schedule_lanes()
        self.render()

    @Slot(int, bool)
    def followArea(self, area_id, on):
        """ "Follow this area": it moves with what is under it (engine/areas.py follow_area, on this computer), from
        its start; off: it stays in place again."""
        d, a = self._area_or_none(area_id)
        if d is None or a is None or not d.video or bool(a.get("follow")) == on:
            return
        if not on:
            a["follow"] = False
            self._push(tr("Area {n}: stays in place", n=a["id"]))
            self._changed_choices()
            return
        a["follow"] = True
        self.areasChanged.emit()
        self._follow(d, a, a.get("start", 0), tr("Area {n}: follows what is under it", n=a["id"]))

    def _follow(self, d, a, start, label=None):
        """Follow the area from `start` (in the background, with the progress card and STOP). label: a new History
        step when it is done; None: the step just made (a correction) gets the new path too."""
        from engine import areas as area_model

        if self._busy:
            self.studio.say(tr("Wait until the work in progress ends, then turn on Follow this area again."))
            if label is not None:
                a["follow"] = False
                self.areasChanged.emit()
            return
        stop = PauseStop()
        self.job_stop = stop
        self._set_busy(True, tr("Following Area {n} through the video", n=a["id"]), 0.0, cancel=True)
        # (the card is this job's only while job_stop is its stop: never another job's)
        progress = Throttle(lambda f: on_ui(lambda: self._set_progress(f) if self.job_stop is stop else None))
        snapshot = copy.deepcopy(a)
        end = min(int(a.get("end", d.total - 1)), max(d.total - 1, 0))

        def work():
            try:
                result = area_model.follow_area(d.path, snapshot, int(start), end, progress, stop)
            except Exception:
                result = None

            def done():
                if self.job_stop is stop:
                    self.job_stop = None
                    self._set_busy(False)
                if d not in self.docs_list:
                    return  # (the file was closed meanwhile)
                live = d.area(snapshot["id"])
                if live is None:
                    return
                if result is None:
                    if label is not None:
                        live["follow"] = False  # nothing changed
                    if not stop.cancelled():
                        self.studio.say(tr("This area could not be followed: the video could not be read there."))
                    self.areasChanged.emit()
                    return
                track, unsure = result
                live["track"] = {f: v for f, v in live.get("track", {}).items() if int(f) < start}
                live["track"].update(track)
                live["unsure"] = sorted({u for u in live.get("unsure", []) if u < start} | set(unsure))
                if label is not None:
                    self._push(label, d)  # (its own file's History, whichever file is shown now)
                elif d.history:
                    d.history[d.pos] = (d.history[d.pos][0], self._snapshot(d))  # the correction's step has the path
                if d is self.doc:
                    self._changed_choices()
                if unsure:
                    self.studio.say(
                        tr(
                            "Area {n}: following was unsure at {count} moments. They are marked on its lane.",
                            n=live["id"],
                            count=len(unsure),
                        )  # fmt: skip
                    )

            on_ui(done)

        background(work, name="follow")

    @Slot(int)
    def splitArea(self, area_id):
        """Split a video area at the playhead (S): two areas, before and from here."""
        d, a = self._area_or_none(area_id)
        if d is None or a is None or not d.video:
            return
        if not (a["start"] < d.index <= a["end"]):
            self.studio.say(tr("Move the playhead inside the area's time (its lane), then split it there."))
            return
        twin = copy.deepcopy(a)
        twin["id"] = max(x["id"] for x in d.areas) + 1
        a["end"] = d.index - 1
        twin["start"] = d.index
        d.area_list().insert(d.areas.index(a) + 1, twin)
        self._selectedArea = twin["id"]
        self._push(tr("Area {n} split", n=a["id"]))
        self._changed_choices()

    @Slot()
    def resetFaces(self):
        d = self.doc
        if d is None or not d.edited():
            return
        if d.video:
            d.edits = _not_face_choices(d.edits)
        else:
            d.override = {"on": [], "off": [], "manual": []}
        self._push("Faces reset")
        self._changed_choices()

    def _changed_choices(self):
        d = self.doc
        if d is not None and self._selectedArea >= 0 and d.area(self._selectedArea) is None:
            self._selectedArea = -1  # (undone)
        self.areasChanged.emit()
        self.docChanged.emit()
        self._schedule_lanes()
        self.render()

    # ---------- rendering ----------
    def _render_state(self, d, s, edits, analysis, burn):
        """Everything a video picture depends on (studio/render_cache.py): any change gives a new state."""
        from .render_cache import state_of

        return state_of(
            s,
            edits,
            id(analysis),
            analysis.signature,
            getattr(analysis, "noise_id", None),
            getattr(burn, "state", None) if burn is not None else None,
            render.backend(),
            json.dumps(self._shown_crop(d), sort_keys=True),  # (Preview with a crop: the cut picture)
        )

    def _shown_crop(self, d):
        """The crop the picture on screen shows: only in Preview (and in the export). While editing, the whole
        picture shows with the crop box over it (CropLayer.qml)."""
        return copy.deepcopy(d.crop) if (d is not None and self._previewOn and crops.is_set(d.crop)) else None

    def _cached(self, d, index, state, proxy=False):
        """The finished picture of this frame in this state, or None. A proxy's picture is its own key: "proxy" at
        the END (the state stays 4th; the same key shape as render() puts it under)."""
        key = (d.id, index, VIDEO_SIDE, state)
        return self.cache.get(key + ("proxy",) if proxy else key)

    def _proxy_ready(self, d, index):
        """True when the picture of this frame comes from the proxy (the decoder's own rule: _request_frame)."""
        proxy = self.proxies.get(d) if self.use_proxies() else None
        return proxy is not None and proxy.ready(index)

    @Slot(int)
    def setCacheLimit(self, mb):
        self.studio.setPref("render_cache_mb", int(mb))
        self.cache.set_limit(mb)

    def _analysis_current(self, index: int | None = None) -> "Analysis | None":
        d = self.doc
        if d is None or not d.video:
            return None
        signature = core.analysis_signature(to_core(d.s))
        at = d.index if index is None else index
        for a in (d.analysis, d.play_analysis):
            if a is not None and a.signature == signature and a.covers(at):
                return a
        return None

    @Slot()
    def render(self):
        """Redraw the picture on screen with the choices of this moment (on the render thread)."""
        d = self.doc
        if self._playing:
            self._refresh_live()  # the next played frame uses the new choices
            return
        if d is None or not d.loaded:
            return
        token = self.token
        s = to_core(d.s)
        fast = self._sliding
        if d.video:
            if d.raw is None:
                return
            index, frame, faces = d.raw
            analysis = self._analysis_current(index)
            edits = copy.deepcopy(d.edits)
            burn = self.captions.overlay(d) if self.captions is not None else None  # the ONE caption renderer
            key = None
            if analysis is not None:
                analysis.__dict__.setdefault("noise_id", secrets.token_hex(8))
                state = self._render_state(d, s, edits, analysis, burn)
                self.cache.note_state(d.id, state)
                key = (d.id, index, VIDEO_SIDE, state)  # (the same key as playback and scrubbing: shared)
                if d.width and frame.shape[1] < d.width:
                    key += ("proxy",)  # (a proxy's picture is its own; the state stays 4th: render_cache)
                hit = self.cache.get(key)
                if hit is not None:
                    picture, (redacted, hidden) = hit
                    d.redacted_frame = (index, redacted)
                    self._show(token, d, picture, self._video_ovals(d, s, edits, analysis, index, faces), hidden, index)
                    return

            shown_crop = self._shown_crop(d)

            def job():
                k = display_scale(frame.shape[1], frame.shape[0], VIDEO_SIDE)
                src = frame.shape[1] / d.width if d.width and frame.shape[1] < d.width else 1.0  # (a proxy frame)
                # The ONE render path (engine/render.py), as in playback and the export
                scene = render.Scene(s, analysis=analysis, edits=edits, overlay=burn,
                                     faces=None if analysis is not None else faces, crop=shown_crop)  # fmt: skip
                done = render.render(frame, scene, index, k, src)
                hidden = sum(1 for c in done.covers if c.shape == "face")  # faces only: areas are counted apart
                # The Text Style gallery and the eyedropper use this, never the original
                on_ui(lambda: self._set_gallery(token, d, index, done.redacted))
                out = done.picture
                if key is not None:
                    self.cache.put(key, out, (done.redacted, hidden))
                ovals = self._video_ovals(d, s, edits, analysis, index, faces)
                on_ui(lambda: self._show(token, d, out, ovals, hidden, index))
        else:
            override = copy.deepcopy(d.override)
            shown_crop = self._shown_crop(d)

            def job():
                base = d.display  # the photo at the screen's size (d.factor of full size)
                assert base is not None and d.full is not None  # (a photo on screen has both pictures)
                boxes = core.faces_to_blur(d.faces, s, override)
                # The ONE render path (engine/render.py), as in the export: faces and areas at full size
                scene = render.Scene(s, boxes=boxes, areas=override.get("areas"),
                                     size=(d.full.shape[1], d.full.shape[0]), crop=shown_crop)  # fmt: skip
                covers = render.covers_at(scene, base, None, d.factor)
                if covers and fast and max(base.shape[:2]) > 1400:
                    # While a slider is dragged: half size (quick); full quality when it is let go
                    half = render.render(base, scene, None, 0.5, d.factor, covers).picture
                    out = cv2.resize(half, (base.shape[1], base.shape[0]), interpolation=cv2.INTER_LINEAR)
                else:
                    out = render.render(base, scene, None, 1.0, d.factor, covers).picture
                ovals = self._photo_ovals(d, s, override)
                on_ui(lambda: self._show(token, d, out, ovals, len(boxes), None))

        self.renderer.submit(job)

    def _show(self, token, d, picture, ovals, hidden, index):
        if token != self.token or d is not self.doc or self._playing:
            return
        if self.view is not None:
            self.view.show(picture)
        setp(self, "overlay", ovals, self.overlayChanged)
        setp(self, "hiddenCount", hidden, self.overlayChanged)
        self.overlayChanged.emit()
        if index is not None:
            setp(self, "frameIndex", index, self.videoChanged)
            if d.areas:
                self.areasChanged.emit()
            if (d.crop or {}).get("auto"):
                self.cropChanged.emit()  # (reframed: the box at this frame)
        self._publish_faces()
        self._make_media_thumb(d, picture)
        if self._pending_pop is not None:
            o, self._pending_pop = self._pending_pop, None
            if o.get("hidden", True):
                self.popRequested.emit(o["cx"], o["cy"], o["rx"], o["ry"], o.get("angle", 0.0))
        self.frameArrived.emit()

    def _make_media_thumb(self, d, picture):
        """MEDIA shows each open file as it will be saved (hidden), never the original. For a video, at most twice a
        second: remaking it for every frame shown while scrubbing made the interface miss frames."""
        now = time.monotonic()
        if d.video and now - getattr(d, "thumb_at", 0.0) < 0.5 and d.thumb_version:
            return
        d.thumb_at = now
        h, w = picture.shape[:2]
        k = 96 / max(h, 1)
        small = cv2.resize(picture, (max(1, int(w * k)), 96), interpolation=cv2.INTER_AREA)
        self.thumbs.put(f"media{d.id}", small)
        d.thumb_version += 1
        self._publish_docs()

    def _doc_job(self, d):
        """MEDIA: a ring on a video being analyzed (or waiting for it), its progress; a proxy being made."""
        if not d.video or self.analyzer is None:
            return {"analyzing": False, "analysisProgress": 0.0, "needsAnalysis": False, "proxyProgress": -1.0}
        state = self.analyzer.state(self._key(d))
        return {
            "analyzing": state["status"] in ("waiting", "running"),
            "analysisProgress": float(state.get("progress", 0.0)),
            "needsAnalysis": d.analysis is None,
            "proxyProgress": float(self.proxies.progress(d)),
        }

    # ---------- proxies (studio/proxies.py) ----------
    def use_proxies(self):
        return self.studio is None or self.studio.prefs.get("use_proxies") is not False

    def _proxy_moved(self, d):
        """A proxy moved on (interface thread): MEDIA shows how far it is, a few times a second at most."""
        now = time.monotonic()
        if now - getattr(self, "_proxy_at", 0.0) > 0.25 or self.proxies.progress(d) >= 1.0:
            self._proxy_at = now
            self._publish_docs()

    @Slot()
    def toggleProxies(self):
        """View > Use proxies: the pictures while editing come from the small copy (on) or the original (off)."""
        on = not self.use_proxies()
        self.studio.setPref("use_proxies", on)
        d = self.doc
        if on and d is not None and self.proxies.wanted(d):
            self.proxies.start(d)
        self.studio.say(
            tr("Proxies on: large videos use a small copy while you edit. The export always uses the original.")
            if on
            else tr("Proxies off: every picture comes from the original video.")
        )
        if d is not None and d.video and d.loaded:
            self.cache.drop(d.id)  # (this file's pictures only; the others' keys already say which kind they are)
            self._request_frame(d.index)

    @Slot()
    def makeProxy(self):
        """View > Make a proxy of this video (any size): for quick editing of a video that is slow to show."""
        d = self.doc
        if d is None or not d.video or self.proxies.get(d) is not None:
            return
        if not self.use_proxies():
            self.studio.setPref("use_proxies", True)
        self.proxies.start(d)
        self.studio.say(tr("Making a proxy of this video. MEDIA shows how far it is."))

    def _publish_docs(self):
        items = [
            {
                "id": d.id,
                "name": d.path.name,
                "kind": d.kind,
                "current": d is self.doc,
                "thumb": f"image://thumbs/media{d.id}?v={d.thumb_version}" if d.thumb_version else "",
                **self._doc_job(d),
            }
            for d in self.docs_list
        ]
        setp(self, "docs", items, self.docsChanged)

    def _publish_faces(self):
        d = self.doc
        items = []
        if d is None:
            pass
        elif d.video:
            analysis = self._analysis_current()
            if analysis is not None:
                s = to_core(d.s)
                peaks = core.group_peaks(analysis, d.edits)
                on_screen = {p.id for p in analysis.boxes_at(d.index)}
                for r, faces in self._people(d, analysis, s).items():
                    first = min(analysis.tracks[t]["first"] for t in faces)
                    last = max(analysis.tracks[t]["last"] for t in faces)
                    here = [t for t in faces if t in on_screen]
                    decides = here[0] if here else r
                    items.append(
                        {
                            "id": f"t{r}",
                            "label": self._person(d, r),
                            "range": f"{timecode(first, d.fps)} – {timecode(last, d.fps)}"
                            + (tr("  ·  merged") if len(faces) > 1 else ""),
                            "first": int(first),
                            "hidden": bool(core.track_blurred(decides, d.index, peaks[decides], s, d.edits)),
                            "here": bool(here),
                            "parts": len(faces),
                            # on screen for less than BRIEF_SECONDS in all: listed together as "Brief faces"
                            "brief": sum(analysis.tracks[t]["frames"] for t in faces) < BRIEF_SECONDS * d.fps,
                        }
                    )
        else:
            for o in self._overlay:
                items.append(
                    {
                        "id": o["id"],
                        "label": o["label"],
                        "range": "added by hand" if o["kind"] == "area" else f"{round(o['score'] * 100)}% sure",
                        "first": 0,
                        "hidden": o["hidden"],
                        "here": True,
                    }
                )
        setp(self, "faces", items, self.facesChanged)

    # ---------- videos: frames, scrubbing, analysis, playback ----------
    def _request_frame(self, index, exact=True):
        d = self.doc
        if d is None or not d.video:
            return
        self.token += 1
        index = max(0, min(index, max(d.total - 1, 0)))
        d.index = index
        setp(self, "frameIndex", index, self.videoChanged)
        detect = self._analysis_current(index) is None
        proxy = self.proxies.get(d) if (not detect and self.use_proxies()) else None
        self.decoder.ask(
            {
                "path": d.path,
                "index": index,
                "detect": detect,
                "doc": d,
                "token": self.token,
                "scales": SCALES_THOROUGH if d.s["thorough"] else SCALES,
                "proxy": proxy if proxy is not None and proxy.ready(index) else None,
            }
        )

    def _decoded(self, req, index, frame, faces, error):
        # On the decoder thread
        d = req["doc"]
        if error or frame is None:
            on_ui(
                lambda: self.studio.say(
                    tr(
                        "This moment of the video couldn't be shown (it may be damaged there). "
                        "Try a moment a little earlier or later."
                    )
                )
            )
            return

        def done():
            if req["token"] != self.token or d is not self.doc:
                return
            d.raw = (index, frame, faces)
            d.index = index
            self.render()
            self._preview_next(d, index)

        on_ui(done)

    @Slot(int, bool)
    def seek(self, index, dragging):
        """The playhead moved. While dragging, the analysis's small frames show at once; the exact frame comes
        when let go (or straight away without an analysis)."""
        d = self.doc
        if d is None or not d.video:
            return
        self._stop_player()
        index = max(0, min(int(index), d.total - 1))
        index = edit.snap(index, self._segs(d))  # (never in a removed part)
        if dragging:
            self._scrub_sound(d, index)
        analysis = self._analysis_current(index)
        if dragging and analysis is not None and self._show_cached(d, index, analysis):
            return
        small = analysis.scrub_near(index) if (dragging and analysis is not None) else None
        if small is None:
            self._request_frame(index)
            return
        assert analysis is not None  # (a small picture comes from the analysis)
        self.token += 1
        token = self.token
        d.index = index
        setp(self, "frameIndex", index, self.videoChanged)
        k, img = small
        s = to_core(d.s)
        edits = copy.deepcopy(d.edits)

        burn = self.captions.overlay(d) if self.captions is not None else None
        crop = self._shown_crop(d)  # (read here, on the interface thread: the job runs on the render thread)

        def job():
            # The ONE render path (engine/render.py) on the analysis's small picture of this moment, captions too
            scale = img.shape[1] / analysis.size[0]
            scene = render.Scene(s, analysis=analysis, edits=edits, overlay=burn, crop=crop)
            done = render.render(img, scene, k, 1.0, scale)
            ovals = self._video_ovals(d, s, edits, analysis, k, None)
            on_ui(lambda: self._show(token, d, done.picture, ovals, len(done.covers), index))

        self.renderer.submit(job)

    def _speech_plan(self, d):
        """The export's own speech plan for this video (muted / bleeped words, disguise, silence), or None."""
        if self.captions is None:
            return None
        from .captions_export import plan_of

        snap = self.captions.job(d)
        return plan_of(snap) if snap is not None else None

    def _scrub_sound(self, d, index):
        """Dragging the playhead: a short bit of the sound there (as exported), at most one every 90 ms.
        Settings > Playback quality can turn it off."""
        if (
            self._muted
            or self._volume == 0
            or (self.studio is not None and self.studio.prefs.get("scrub_sound") is False)
        ):
            return
        now = time.perf_counter()
        if now - self._scrub_at < 0.09:
            return
        self._scrub_at = now
        t = index / (d.fps or 30.0)
        plan = self._speech_plan(d)
        volume = lambda: 0.0 if self._muted else self._volume  # noqa: E731

        def play():
            s = Sound(d.path, t, 1.0, plan, volume=volume, length=0.08)
            if s.has_sound and s.begin():
                end = time.perf_counter() + 1.0
                while not s.drained() and time.perf_counter() < end:
                    time.sleep(0.01)
                time.sleep(0.1)  # the device's own buffer plays out
            s.close()

        threading.Thread(target=play, daemon=True, name="scrub-sound").start()

    def _show_cached(self, d, index, analysis):
        """While scrubbing: the finished picture of this exact frame, if it was made before in this state."""
        s = to_core(d.s)
        burn = self.captions.overlay(d) if self.captions is not None else None
        analysis.__dict__.setdefault("noise_id", secrets.token_hex(8))
        state = self._render_state(d, s, d.edits, analysis, burn)
        self.cache.note_state(d.id, state)
        hit = self._cached(d, index, state, self._proxy_ready(d, index))
        if hit is None:
            return False
        self.token += 1
        d.index = index
        setp(self, "frameIndex", index, self.videoChanged)
        picture, (redacted, hidden) = hit
        d.redacted_frame = (index, redacted)
        self._show(self.token, d, picture, self._video_ovals(d, s, d.edits, analysis, index, None), hidden, index)
        return True

    @Slot()
    def endSeek(self):
        if self.doc is not None and self.doc.video:
            self._request_frame(self.doc.index)

    @Slot(int)
    def step(self, delta):
        """Frames forward / back on the EDITED video (a removed part is stepped over)."""
        d = self.doc
        if d is None or not d.video:
            return
        self._stop_player()
        segs = self._segs(d)
        e = max(0, min(edit.length(segs) - 1, int(round(edit.edit_of(d.index, segs))) + delta))
        self._request_frame(int(edit.source_of(e, segs)))

    # ---------- the timeline's pictures and sound (1.3 Part B, item 7) ----------
    @Property(float, notify=docChanged)
    def frameAspect(self):
        d = self.doc
        return float((d.width or 16) / (d.height or 9)) if d is not None and d.video else 16 / 9

    @Property("QVariantList", notify=timelineThumbsChanged)  # pyright: ignore[reportArgumentType] PySide6: Qt type name as a string
    def timelineThumbs(self):
        """[{frame, url}]: small pictures along the Video lane, REDACTED as saved (the ONE render path), from the
        proxy (or the analysis's small frames); memory only."""
        return self._tl_thumbs

    @Slot("QVariantList", int)
    def requestTimelineThumbs(self, frames, height):
        d = self.doc
        analysis = self._analysis_current()
        if d is None or not d.video or analysis is None or not frames:
            return
        frames = [int(f) for f in frames][:80]
        height = max(16, min(120, int(height)))
        s, edits = to_core(d.s), copy.deepcopy(d.edits)
        proxy = self.proxies.get(d) if self.use_proxies() else None
        token = self.token

        def job():
            from .render_cache import state_of

            version = state_of(s, edits, id(analysis), analysis.signature, frames, height)[:8]
            out = []
            for n, f in enumerate(frames):
                if proxy is not None and proxy.ready(f):
                    k, img = f, proxy.frame(f)
                else:
                    near = analysis.scrub_near(f)
                    if near is None:
                        continue
                    k, img = near
                if img is None:
                    continue
                src = img.shape[1] / max(1, analysis.size[0])
                scene = render.Scene(s, analysis=analysis, edits=edits)  # (redacted; no captions on the lane)
                pic = render.render(img, scene, k, height / img.shape[0], src).picture
                self.thumbs.put(f"tl{d.id}_{n}", pic)
                out.append({"frame": int(f), "url": f"image://thumbs/tl{d.id}_{n}?v={version}"})
            on_ui(lambda: self._publish_tl_thumbs(d, token, out))

        self.thumb_maker.submit(job)

    def _publish_tl_thumbs(self, d, token, out):
        if d is self.doc:
            self._tl_thumbs = out
            self.timelineThumbsChanged.emit()

    @Property("QVariantList", notify=waveformChanged)  # pyright: ignore[reportArgumentType] PySide6: Qt type name as a string
    def waveform(self):
        """The Sound lane: the loudness of the sound, WAVE_RATE values a second (0-1); [] for a video without sound."""
        return self._wave

    @Property(int, constant=True)
    def waveRate(self):
        return WAVE_RATE

    def _make_waveform(self, d):
        if getattr(d, "wave", None) is not None:
            self._wave = d.wave
            self.waveformChanged.emit()
            return

        def work():
            import numpy as np

            from engine.speech import read_audio

            wave = []
            try:
                samples = read_audio(d.path, rate=8000, channels=1)
                if samples is not None and len(samples):
                    per = 8000 // WAVE_RATE
                    n = len(samples) // per
                    peaks = np.abs(samples[: n * per, 0]).reshape(n, per).max(axis=1)
                    top = float(np.percentile(peaks, 99)) or 1.0
                    wave = [round(float(v), 3) for v in np.clip(peaks / top, 0, 1)]
            except Exception:
                wave = []
            d.wave = wave

            def done():
                if d is self.doc:
                    self._wave = wave
                    self.waveformChanged.emit()

            on_ui(done)

        background(work, name="waveform")

    # ---------- crop and aspect (engine/crop.py; the model's "crop") ----------
    def _size(self, d):
        if d.video:
            return d.width or 1, d.height or 1
        return (d.full.shape[1], d.full.shape[0]) if getattr(d, "full", None) is not None else (1, 1)

    @Property("QVariantMap", notify=cropChanged)  # pyright: ignore[reportArgumentType] PySide6: Qt type name as a string
    def crop(self):
        """The crop box of the file on screen (parts of the picture), with set = False when there is none."""
        d = self.doc
        if d is None or not d.loaded:
            return {"set": False}
        c = d.crop if crops.is_set(d.crop) else crops.default("free", *self._size(d))
        w, h = self._size(d)
        ow, oh = crops.out_size(c, w, h, even=d.video)
        if d.video and c.get("auto"):
            cx, cy, *_ = crops.box_at(c, d.index)
            c = {**c, "x": cx, "y": cy}
        return {**{k: (float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
                   for k, v in c.items() if k in ("x", "y", "w", "h", "rotation", "aspect", "auto")},
                "set": bool(crops.is_set(d.crop)), "outW": int(ow), "outH": int(oh),
                "canReframe": bool(d.video and reframe.available(c, w, h) and self._analysis_current() is not None),
                "corrections": len(c.get("keys") or {})}  # fmt: skip

    @Slot("QVariantMap")
    def setCrop(self, changes):
        """Live while the crop box is dragged (no History step; commitCrop when let go). Kept inside the picture;
        a fixed aspect keeps its shape."""
        d = self.doc
        if d is None or not d.loaded:
            return
        w, h = self._size(d)
        c = dict(d.crop) if crops.is_set(d.crop) else crops.default("free", w, h)
        for k in ("x", "y", "w", "h", "rotation"):
            if k in changes:
                c[k] = float(changes[k])
        r = crops.ASPECTS.get(c.get("aspect", "free"))
        if r is not None and ("w" in changes or "h" in changes):
            if "w" in changes and "h" not in changes:
                c["h"] = c["w"] * w / r / h
            else:
                c["w"] = c["h"] * h * r / w
        c["w"], c["h"] = max(16 / w, c["w"]), max(16 / h, c["h"])
        if d.video and c.get("auto"):
            keys = dict(c.get("keys") or {})
            if "x" in changes or "y" in changes:
                keys[str(int(d.index))] = [float(changes.get("x", c["x"])), float(changes.get("y", c["y"]))]
            c["keys"] = keys
            c["rotation"] = 0.0  # (a reframed box is never turned)
            # The full path is a pass over every frame: while dragging, only this frame's point moves at once (a
            # new list: History holds the old one), and the whole path follows when the drag pauses or ends.
            path = list(c.get("path") or [])
            if ("x" in changes or "y" in changes) and 0 <= int(d.index) < len(path):
                path[int(d.index)] = [round(float(c["x"]), 5), round(float(c["y"]), 5)]
            c["path"] = path
            d.crop = c
            self.crop_path_timer.start()
        else:
            d.crop = crops.contain(c, w, h)
        self.cropChanged.emit()

    def _crop_path_now(self):
        """A reframed crop's whole path, made again from its corrections (after a drag pauses, and before a step)."""
        self.crop_path_timer.stop()
        d = self.doc
        if d is None or not d.video or not crops.is_set(d.crop) or not d.crop.get("auto"):
            return
        if self._analysis_current() is None:
            return  # (no analysis to aim with: keep the path, never an empty one)
        c = dict(d.crop)
        self._make_path(d, c)
        d.crop = c
        self.cropChanged.emit()

    def _settle_crop(self, d=None):
        """Before anything keeps or leaves the file on screen: a pending reframe path is made now."""
        if self.crop_path_timer.isActive() and (d is None or d is self.doc):
            self._crop_path_now()

    @Slot(str)
    def commitCrop(self, what):
        d = self.doc
        if d is None:
            return
        self._settle_crop()  # (the step keeps the exact path, never the quick one)
        if not crops.is_set(d.crop):
            d.crop = None
        self._push(tr("Crop: {what}", what=what))
        self.cropChanged.emit()
        self._refresh_live()
        self.render()

    @Slot()
    def cancelCrop(self):
        """The system took the mouse during a crop drag: the box goes back to its last History step (no new step)."""
        d = self.doc
        if d is None or not d.loaded:
            return
        self.crop_path_timer.stop()
        d.crop = copy.deepcopy(d.history[d.pos][1].get("crop")) if d.history and 0 <= d.pos < len(d.history) else None
        self.cropChanged.emit()
        self._refresh_live()
        self.render()

    @Slot(str)
    def setCropAspect(self, aspect):
        """16:9, 9:16, 1:1, 4:5 (the largest box of that shape, in the middle) or free (the box as it is)."""
        d = self.doc
        if d is None or not d.loaded:
            return
        w, h = self._size(d)
        if aspect == "free":
            c = dict(d.crop) if crops.is_set(d.crop) else crops.default("free", w, h)
            c["aspect"] = "free"
        else:
            c = crops.default(aspect, w, h)
            old = d.crop if crops.is_set(d.crop) else None
            if old is not None:  # (around the box's centre as it was)
                c["x"], c["y"] = old["x"], old["y"]
            c = crops.contain(c, w, h)
        d.crop = c if crops.is_set(c) or aspect != "free" else None
        if d.crop is not None:
            d.crop["aspect"] = aspect
        self.commitCrop(tr("aspect"))

    def _make_path(self, d, c):
        analysis = self._analysis_current()
        c["path"] = (
            reframe.make_path(analysis, c, d.width or 1, d.height or 1, d.total, c.get("keys")) if analysis else []
        )
        c["path_start"] = 0

    @Slot(bool)
    def setReframe(self, on):
        """PROPERTIES > CROP > Reframe automatically (videos): the box follows the main people (engine/reframe.py)."""
        d = self.doc
        if d is None or not d.video or not crops.is_set(d.crop):
            return
        c = dict(d.crop)
        if on:
            if self._analysis_current() is None or not reframe.available(c, d.width or 1, d.height or 1):
                return
            c.update(auto=True, keys={}, rotation=0.0)
            self._make_path(d, c)
        else:
            cx, cy, *_ = crops.box_at(c, d.index)  # (stays where it is now)
            c.update(x=cx, y=cy, auto=False)
            for k in ("path", "path_start", "keys"):
                c.pop(k, None)
        d.crop = c
        self.commitCrop(tr("reframe automatically") if on else tr("reframe off"))

    @Slot()
    def clearReframeCorrections(self):
        d = self.doc
        if d is None or not d.video or not (d.crop or {}).get("auto"):
            return
        c = dict(d.crop)
        c["keys"] = {}
        self._make_path(d, c)
        d.crop = c
        self.commitCrop(tr("corrections removed"))

    @Slot()
    def resetCrop(self):
        d = self.doc
        if d is None or d.crop is None:
            return
        d.crop = None
        self.commitCrop(tr("the whole picture"))

    # ---------- trim and split (engine/edit.py; the model's "trim") ----------
    def _segs(self, d=None):
        d = self.doc if d is None else d
        return edit.segments(d.trim, d.total) if d is not None and d.video else [[0, 1]]

    @Property("QVariantList", notify=trimChanged)  # pyright: ignore[reportArgumentType] PySide6: Qt type name as a string
    def keepRanges(self):
        """The kept segments of the video on screen, [[first, end], ...] in source frames ([] = not cut or split)."""
        d = self.doc
        if d is None or not d.video or not edit.is_cut(d.trim, d.total):
            return []
        return [[int(a), int(b)] for a, b in self._segs(d)]

    @Property(int, notify=trimChanged)
    def editTotal(self):
        """Frames in the edited video."""
        d = self.doc
        return int(edit.length(self._segs(d))) if d is not None and d.video else 0

    @Property(int, notify=trimChanged)
    def selectedSegment(self):
        return int(self._selectedSegment) if self._selectedSegment < len(self._segs()) else -1

    @Slot(int)
    def selectSegment(self, i):
        self._selectedSegment = int(i)
        self.trimChanged.emit()

    def _set_segments(self, segs, label, push=True):
        d = self.doc
        if d is None or not d.video:
            return
        d.trim = edit.as_trim(segs, d.total)
        if push:
            self._push(label)
        self.trimChanged.emit()
        self.cache.drop(d.id)  # (this file's pictures only)
        if not edit.kept(d.index, segs):
            self._request_frame(edit.snap(d.index, segs))

    @Slot()
    def splitVideo(self):
        """S: split at the playhead (the selected area if one is selected, else the video)."""
        d = self.doc
        if d is None or not d.video:
            return
        if self._selectedArea >= 0:
            self.splitArea(self._selectedArea)
            return
        segs = self._segs(d)
        after = edit.split(segs, d.index)
        if after == segs:
            self.studio.say(tr("This is already the start of a part. Move the playhead to split there."))
            return
        self._selectedSegment = edit.segment_at(d.index, after)
        self._set_segments(after, tr("Split the video"))

    @Slot()
    def deleteSection(self):
        """Shift + Delete: remove the part between the marks (I and O), or the selected part, and close the gap."""
        d = self.doc
        if d is None or not d.video:
            return
        segs = self._segs(d)
        loop = self._loop_range()
        if loop is not None:
            start, end = loop[0], loop[1] + 1
            self.clearMarks()
        elif 0 <= self._selectedSegment < len(segs) and len(segs) > 1:
            start, end = segs[self._selectedSegment]
        else:
            self.studio.say(tr("Set the marks with I and O, or split the video with S and select a part, first."))
            return
        after = edit.remove(segs, start, end)
        if after == segs:
            self.studio.say(tr("The whole video can't be removed."))
            return
        self._selectedSegment = -1
        self._set_segments(after, tr("Removed a part of the video"))

    @Slot()
    def trimToMarks(self):
        """Keep only the part between the marks (I and O)."""
        d = self.doc
        loop = self._loop_range()
        if d is None or not d.video or loop is None:
            self.studio.say(tr("Set the marks with I and O first."))
            return
        self.clearMarks()
        self._selectedSegment = -1
        self._set_segments(edit.keep_only(self._segs(d), loop[0], loop[1] + 1), tr("Trimmed to the marks"))

    @Slot()
    def resetTrim(self):
        d = self.doc
        if d is None or not d.video or not edit.is_cut(d.trim, d.total):
            return
        self._selectedSegment = -1
        self._set_segments([[0, d.total]], tr("Put the whole video back"))

    @Slot(int, str, int, bool)
    def setSegmentEdge(self, i, side, frame, final):
        """Drag a part's start or end on the timeline (live while dragging; one History step when let go). A part
        never runs into its neighbours' frames and keeps at least one frame."""
        d = self.doc
        if d is None or not d.video:
            return
        segs = [list(x) for x in self._segs(d)]
        if not 0 <= i < len(segs):
            return
        a, b = segs[i]
        if side == "start":
            low = segs[i - 1][1] if i > 0 else 0
            segs[i][0] = max(low, min(b - 1, int(frame)))
        else:
            high = segs[i + 1][0] if i + 1 < len(segs) else d.total
            segs[i][1] = min(high, max(a + 1, int(frame) + 1))
        self._set_segments(segs, tr("Trimmed a part"), push=final)

    @Slot()
    def analyze(self):
        """ANALYZE VIDEO / Analyze again: on the ANALYZE screen, with its progress (QML confirms first when face
        choices would be reset)."""
        d = self.doc
        if d is None or not d.video:
            return
        self._stop_player()
        self.start_analysis(d)

    def _run_analysis(self, d, start, count, then_play):
        s = to_core(d.s)
        stop = PauseStop()
        self.job_stop = stop
        text = (
            "Getting ready to play: finding the faces in the next few seconds"
            if then_play
            else "Analyzing the whole video"
        )
        self._set_busy(True, text, 0.0, cancel=True)
        # (the card is this job's only while job_stop is its stop: another job may have its own card by then)
        progress = Throttle(lambda f: on_ui(lambda: self._set_progress(f) if self.job_stop is stop else None))

        def work():
            analysis, error = None, None
            try:
                if start is None:
                    analysis = core.analyze_video(d.path, s, progress, stop)
                else:
                    analysis = core.analyze_video(d.path, s, progress, stop, start=start, count=count)
                if analysis is None and not stop.cancelled():
                    error = True
            except Exception:
                error = True

            def done():
                if self.job_stop is stop:  # (another job's card is left alone)
                    self._set_busy(False)
                    self.job_stop = None
                if error:
                    self.studio.say(
                        tr(
                            "This video couldn't be analyzed: it may be damaged. Try converting it to MP4, then open that."
                        )
                    )
                    return
                if analysis is None:
                    self.studio.say(tr("Analysis stopped. Nothing was changed; Analyze video starts it again."))
                    return
                if then_play:
                    d.play_analysis = analysis
                else:
                    d.analysis = analysis
                    tracks = len(analysis.listed(s.follow_score))
                    self.studio.say(
                        (
                            tr("Analysis finished: 1 face followed. Click a face to redact or show it.")
                            if tracks == 1
                            else tr(
                                "Analysis finished: {count} faces followed. Click a face to redact or show it.",
                                count=tracks,
                            )
                        )
                    )
                self.docChanged.emit()
                self._update_lanes()
                if d is self.doc:
                    if then_play:
                        self._start_player(start, 1.0)
                    else:
                        self._request_frame(d.index)

            on_ui(done)

        background(work, name="analysis")

    @Slot()
    def cancelJob(self):
        if self.job_stop is not None:
            self.job_stop.cancel()

    def _set_busy(self, on, text="", progress=-1.0, cancel=False):
        setp(self, "busy", on, self.busyChanged)
        setp(self, "busyText", text if on else "", self.busyChanged)
        setp(self, "busyProgress", progress if on else -1.0, self.busyChanged)
        setp(self, "busySeconds", -1.0, self.busyChanged)
        setp(self, "canCancel", cancel and on, self.busyChanged)

    def _set_progress(self, f, seconds=-1.0):
        if self._busy:
            setp(self, "busyProgress", float(f), self.busyChanged)
            setp(self, "busySeconds", float(seconds), self.busyChanged)

    @Slot(float)
    def setVolume(self, v):
        setp(self, "volume", float(max(0.0, min(1.0, v))), self.soundChanged)
        if self._volume > 0 and self._muted:
            setp(self, "muted", False, self.soundChanged)

    @Slot()
    def toggleMute(self):
        setp(self, "muted", not self._muted, self.soundChanged)

    @Slot()
    def togglePlay(self):
        if self._playing:
            self._stop_player(show=True)
            return
        self._play(self._playSpeed)

    @Slot(float)
    def setSpeed(self, rate):
        """The speed menu: 0.25x to 2x (the pitch stays natural). Playing goes on at the new speed."""
        rate = float(min(2.0, max(0.25, rate)))
        setp(self, "playSpeed", rate, self.videoChanged)
        if self._playing and self.doc is not None:
            self._stop_player()
            self._play(rate)

    @Slot(int)
    def stepSeconds(self, sign):
        """Shift + Left / Right: one second back or forward."""
        d = self.doc
        if d is not None and d.video:
            self.step(int(round(d.fps or 30)) * (1 if sign > 0 else -1))

    # ---------- marks and loops ----------
    def _loop_range(self):
        d = self.doc
        if d is None or self._markIn < 0 or self._markOut <= self._markIn:
            return None
        return self._markIn, min(self._markOut, d.total - 1)

    @Slot()
    def setMarkIn(self):
        d = self.doc
        if d is not None and d.video:
            setp(self, "markIn", int(d.index), self.videoChanged)
            if self._markOut >= 0 and self._markOut <= d.index:
                setp(self, "markOut", -1, self.videoChanged)

    @Slot()
    def setMarkOut(self):
        d = self.doc
        if d is not None and d.video:
            setp(self, "markOut", int(d.index), self.videoChanged)
            if self._markIn >= d.index:
                setp(self, "markIn", -1, self.videoChanged)

    @Slot()
    def clearMarks(self):
        setp(self, "markIn", -1, self.videoChanged)
        setp(self, "markOut", -1, self.videoChanged)
        setp(self, "looping", False, self.videoChanged)

    @Slot()
    def toggleLoop(self):
        """Play the part between the marks over and over (without marks: nothing to loop)."""
        on = not self._looping and self._loop_range() is not None
        setp(self, "looping", on, self.videoChanged)
        if on:
            self._stop_player()
            self._play(self._playSpeed)

    @Slot(float, float)
    def loopSeconds(self, start, end):
        """Loop a stretch given in seconds (a caption line, to check it) and play it."""
        d = self.doc
        if d is None or not d.video:
            return
        fps = d.fps or 30.0
        setp(self, "markIn", int(max(0, round(start * fps))), self.videoChanged)
        setp(self, "markOut", int(min(d.total - 1, round(end * fps))), self.videoChanged)
        setp(self, "looping", True, self.videoChanged)
        self._stop_player()
        self.seek(self._markIn, False)
        self._play(self._playSpeed)

    @Slot(float)
    def playFromSeconds(self, t):
        """A click on a caption: go there and play."""
        d = self.doc
        if d is None or not d.video:
            return
        self.seek(int(round(t * (d.fps or 30.0))), False)
        self._play(self._playSpeed)

    @Slot(int)
    def shuttle(self, direction):
        """J / K / L: back, stop, forward; pressing again goes faster (1x, 2x, 4x)."""
        if direction == 0:
            self._stop_player(show=True)
            return
        if direction < 0:
            # Backwards: step back through frames (each one exact and hidden)
            rate = min(max(-self._rate, 0) * 2 or 1, 4)  # (read before _stop_player, which sets the rate to 0)
            self._stop_player()
            setp(self, "rate", -rate, self.videoChanged)
            self._reverse_gen += 1  # (pressing J again: the chain already running stops at its next tick)
            self._reverse_tick(self._reverse_gen)
            return
        rate = min(self._rate * 2, 4) if self._playing and self._rate > 0 else 1.0
        self._stop_player()
        self._play(rate)

    def _reverse_tick(self, gen):
        d = self.doc
        if d is None or gen != self._reverse_gen or self._rate >= 0 or self._playing:
            return
        segs = self._segs(d)
        if d.index <= segs[0][0]:
            setp(self, "rate", 0.0, self.videoChanged)
            return
        target = d.index - max(1, int(-self._rate))
        back = next((min(target, b - 1) for a, b in reversed(segs) if a <= target), segs[0][0])  # (cuts skipped)
        self._request_frame(back)
        QTimer.singleShot(int(1000 / (d.fps or 30)), lambda: self._reverse_tick(gen))

    def _play(self, rate):
        d = self.doc
        if d is None or not d.video or self._busy or d.total <= 0:
            return
        self.endReveal()
        segs = self._segs(d)
        start = d.index if d.index < segs[-1][1] - 1 else segs[0][0]
        start = edit.snap(start, segs)
        loop = self._loop_range() if self._looping else None
        if loop is not None and not loop[0] <= start < loop[1]:
            start = loop[0]
        if self._analysis_current(start) is None:
            count = int(PLAY_AHEAD_SECONDS * (d.fps or 30.0))
            self._run_analysis(d, start, count, then_play=True)
            return
        self._start_player(start, rate)

    def _start_player(self, start, rate):
        d = self.doc
        analysis = self._analysis_current(start)
        if d is None or analysis is None:
            return
        self._stop_player()
        setp(self, "playing", True, self.videoChanged)
        setp(self, "rate", rate, self.videoChanged)
        setp(self, "overlay", [], self.overlayChanged)  # no outlines while playing
        self.token += 1
        token = self.token
        self.play_frames = []

        self._refresh_live()
        mine = {"live": self._live}

        def live():
            # This player's file only: after another file is chosen, its frames keep the last choices of their own
            # file (never the other file's choices, nor its cache key: a picture stored under the wrong file)
            now = self._live
            if now.get("doc") == d.id:
                mine["live"] = now
            return mine["live"]

        def show(index, picture, revealed, hidden):
            # On the player thread: only the newest frame waits; older ones are dropped
            with self.slot_lock:  # (checked and set in one step: the interface thread takes the slot meanwhile)
                first = self.play_slot is None
                self.play_slot = (token, index, picture, revealed, hidden)
            if first:
                on_ui(self._show_played)

        def ended(player, last, shown, seconds):
            def done():
                if player is self.player:
                    self.player = None
                    setp(self, "playing", False, self.videoChanged)
                    setp(self, "rate", 0.0, self.videoChanged)
                    if seconds > 0:
                        setp(self, "playFps", shown / seconds, self.videoChanged)
                    if player.offsets:
                        mean = sum(abs(o) for o in player.offsets) / len(player.offsets)
                        setp(self, "avOffsetMs", mean * 1000, self.videoChanged)
                    setp(self, "playQuality", 1.0, self.videoChanged)  # paused: full quality again
                    loop = self._loop_range() if self._looping else None
                    if loop is not None and d is self.doc and last >= loop[1] - 1:
                        self._start_player(loop[0], rate)  # the loop goes round again
                        return
                    segs = self._segs(d)
                    i = edit.segment_at(last, segs)
                    if d is self.doc and 0 <= i < len(segs) - 1 and last >= segs[i][1] - 1:
                        self._start_player(segs[i + 1][0], rate)  # the next kept part (a removed one is skipped)
                        return
                    if d is self.doc:
                        self._request_frame(last)

            on_ui(done)

        # The sound: the export's own speech plan (muted / bleeped words, disguise, silence), so you hear what you export
        plan = self._speech_plan(d)

        def sound_for(t):
            s = Sound(d.path, t, rate, plan, volume=lambda: 0.0 if self._muted else self._volume)
            on_ui(lambda: setp(self, "hasSound", s.has_sound, self.soundChanged))
            return s if s.has_sound else None

        quality = self.studio.prefs.get("playback_quality", "auto") if self.studio is not None else "auto"
        loop = self._loop_range() if self._looping else None
        until = loop[1] + 1 if loop else None
        segs = self._segs(d)
        part = edit.segment_at(start, segs)
        if part >= 0 and (until is None or segs[part][1] < until) and edit.is_cut(d.trim, d.total):
            until = segs[part][1]  # (to the end of this kept part: the next one starts after it)
        # A finished proxy (large or HDR videos): the frames come from it, quickly (the export reads the original)
        proxy = self.proxies.get(d) if self.use_proxies() else None
        if proxy is not None and not (proxy.total > 0 and proxy.made >= proxy.total):
            proxy = None
        self.player = Player(d.path, analysis, start, rate, VIDEO_SIDE, live, show, ended, sound=sound_for,
                             quality=quality, until=until, proxy=proxy)  # fmt: skip

    def _refresh_live(self):
        d = self.doc
        if d is None:
            return
        s, edits = to_core(d.s), copy.deepcopy(d.edits)
        burn = self.captions.overlay(d) if self.captions is not None else None
        self._live = {"s": s, "edits": edits, "reveal": self._revealing, "captions": burn, "cache": None,
                      "crop": self._shown_crop(d), "doc": d.id}  # fmt: skip
        analysis = self._analysis_current()
        if analysis is not None:
            analysis.__dict__.setdefault("noise_id", secrets.token_hex(8))
            state = self._render_state(d, s, edits, analysis, burn)
            self.cache.note_state(d.id, state)
            self._live["cache"] = (self.cache, d.id, VIDEO_SIDE, state)

    def _show_played(self):
        with self.slot_lock:
            slot, self.play_slot = self.play_slot, None
        if slot is None or not self._playing or slot[0] != self.token:
            return
        _, index, picture, revealed, hidden = slot
        if revealed:
            if self._revealing and self.reveal_view is not None:
                self.reveal_view.show(picture)  # the original never goes into the main view
        elif self.view is not None:
            self.view.show(picture)
        assert self.doc is not None  # (a slot exists only while a file plays)
        self.doc.index = index
        setp(self, "frameIndex", index, self.videoChanged)
        setp(self, "hiddenCount", hidden, self.overlayChanged)
        if self.player is not None:
            setp(self, "playQuality", float(self.player.scale), self.videoChanged)
        now = time.perf_counter()
        self.play_frames.append(now)
        self.play_frames = [t for t in self.play_frames if now - t <= 1.0]
        setp(self, "playFps", float(len(self.play_frames)), self.videoChanged)

    def _stop_player(self, show=False):
        if self.player is not None:
            self.player.stop()
            self.player = None
        was = self._playing
        setp(self, "playing", False, self.videoChanged)
        if self._rate != 0:
            setp(self, "rate", 0.0, self.videoChanged)
        with self.slot_lock:
            self.play_slot = None
        if was and show and self.doc is not None:
            self._request_frame(self.doc.index)

    # ---------- timeline lanes ----------
    def _schedule_lanes(self):
        if self.doc is not None and self.doc.video:
            self.lane_timer.start()

    def _update_lanes(self):
        d = self.doc
        if d is None or not d.video:
            return
        self.lanes_gen += 1
        gen = self.lanes_gen  # (only the newest request may publish its lanes: work() runs on a thread)
        analysis = (
            d.analysis
            if d.analysis is not None and d.analysis.signature == core.analysis_signature(to_core(d.s))
            else None
        )
        if analysis is None:
            setp(self, "samePeople", [], self.lanesChanged)
            self._publish_lanes([], [])
            self._publish_faces()
            return
        s = to_core(d.s)
        edits = copy.deepcopy(d.edits)

        def work():
            people = self._people(d, analysis, s, edits)
            peaks = core.group_peaks(analysis, edits)
            lanes = []
            for tid, faces in people.items():
                segs = []
                run = None
                first = min(analysis.tracks[t]["first"] for t in faces)
                last = max(analysis.tracks[t]["last"] for t in faces)
                for f in range(first, last + 1):
                    here = next((p.id for p in analysis.boxes_at(f) if p.id in faces), None)
                    state = None if here is None else bool(core.track_blurred(here, f, peaks[here], s, edits))
                    if run is not None and run[2] == state and run[1] == f - 1:
                        run[1] = f
                    else:
                        if run is not None and run[2] is not None:
                            segs.append({"a": run[0], "b": run[1], "hidden": run[2]})
                        run = [f, f, state]
                if run is not None and run[2] is not None:
                    segs.append({"a": run[0], "b": run[1], "hidden": run[2]})
                lanes.append({"id": f"t{tid}", "tid": tid, "segments": segs})
            # people on screen for less than a second share one lane, at the end (as in FACES)
            brief = {
                f"t{r}"
                for r, faces in people.items()
                if sum(analysis.tracks[t]["frames"] for t in faces) < BRIEF_SECONDS * d.fps
            }
            if brief:
                shared = [seg for lane in lanes if lane["id"] in brief for seg in lane["segments"]]
                lanes = [lane for lane in lanes if lane["id"] not in brief]
                lanes.append(
                    {
                        "id": "brief",
                        "tid": -1,
                        "segments": sorted(shared, key=lambda seg: seg["hidden"]),  # Red drawn on top
                    }
                )
            checks = [
                {"frame": int(f), "id": f"t{identity.root(edits, t)}", "reason": r}
                for f, t, r in core.check_moments(analysis, s, edits)
            ]
            for c in checks:
                if c["id"] in brief:
                    c["person"], c["id"] = c["id"], "brief"

            def person(r, **more):
                return {
                    "id": f"t{r}",
                    "thumb": self._person_thumb(d, analysis, people[r]),
                    "first": int(min(analysis.tracks[t]["first"] for t in people[r])),
                    **more,
                }

            every_face = [t for faces in people.values() for t in faces]
            same = [
                {**person(a), "others": [person(b, alike=round(alike * 100)) for b, alike in others]}
                for a, others in identity.suggestions(analysis, edits, every_face)
            ]

            def done():
                if d is self.doc and gen == self.lanes_gen:
                    for lane in lanes:
                        lane["label"] = tr("Brief faces") if lane["tid"] < 0 else self._person(d, lane["tid"])
                    for c in checks:
                        c["label"] = self._person(d, int(c.get("person", c["id"])[1:]))
                    for x in same:
                        for y in [x, *x["others"]]:
                            y["label"] = self._person(d, int(y["id"][1:]))
                    setp(self, "samePeople", same, self.lanesChanged)
                    self._publish_lanes(lanes, checks)
                    self._publish_faces()

            on_ui(done)

        background(work, name="lanes")

    def _publish_lanes(self, lanes, checks):
        setp(self, "lanes", lanes, self.lanesChanged)
        setp(self, "checks", checks, self.lanesChanged)
        self.lanesChanged.emit()

    # ---------- Hold to reveal ----------
    @Slot()
    def revealStart(self):
        """Show the original while held, for at most 3 seconds. Never used by saving."""
        d = self.doc
        if d is None or not d.loaded or self._revealLocked or self._revealing:
            return
        setp(self, "revealing", True, self.viewChanged)
        self._reveal_doc = d
        self._refresh_live()
        self.reveal_timer.start(REVEAL_MAX_MS)
        if self._playing:
            return  # the player sends originals to the reveal view while held
        if d.video:
            if d.raw is None:
                return
            frame = d.raw[1]
            k = display_scale(frame.shape[1], frame.shape[0], VIDEO_SIDE)
            picture = frame if k == 1.0 else cv2.resize(frame, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        else:
            picture = d.display
        if self.reveal_view is not None:
            self.reveal_view.show(picture)

    @Slot()
    def revealEnd(self):
        """Let go: the redaction is back at once."""
        self.endReveal()

    @Slot(int)
    def revealFor(self, ms):
        self.revealStart()
        QTimer.singleShot(min(ms, REVEAL_MAX_MS), self.endReveal)

    @Slot()
    def stop_reveal(self):
        """End a reveal that is on (a screen change, a settings change such as Simple / Advanced): never left on."""
        if self._revealing or self._revealLocked:
            self.endReveal()

    @Slot()
    def stop_reveal_if_other_file(self):
        """The open file changed while revealing: the original of the file it started on must not stay up."""
        if self._revealing and self.doc is not self._reveal_doc:
            self.endReveal()

    @Slot()
    def endReveal(self):
        self._reveal_doc = None  # (never keeps a closed file's pictures in memory)
        self.reveal_timer.stop()
        if self.reveal_view is not None:
            self.reveal_view.clear()
        setp(self, "revealing", False, self.viewChanged)
        setp(self, "revealLocked", False, self.viewChanged)
        self._refresh_live()

    def _reveal_timeout(self):
        if self._revealing:
            if self.reveal_view is not None:
                self.reveal_view.clear()
            setp(self, "revealing", False, self.viewChanged)
            setp(self, "revealLocked", True, self.viewChanged)  # let go first
            self._refresh_live()
            self.studio.say(tr("Redacted again after 3 seconds. Let go, then hold again to look once more."))

    # ---------- export ----------
    def _job_for(self, d):
        self._settle_crop(d)  # (an export never takes a reframe path made during a drag)
        s = to_core(d.s, self.studio.prefs)
        analysis = (
            d.analysis
            if d.video and d.analysis is not None and d.analysis.signature == core.analysis_signature(s)
            else None
        )
        return {
            "path": str(d.path),
            "kind": d.kind,
            "settings": s,
            "override": copy.deepcopy(d.override) if not d.video else None,
            "edits": copy.deepcopy(d.edits) if d.video else None,
            "analysis": analysis,
            "clean": False,
            "faces": len([o for o in self._overlay if o["hidden"]]) if not d.video else None,
            "captions": self.captions.job(d) if self.captions is not None and d.video else None,
            # trim / split (engine/edit.py): the kept source frames, or None for the whole video
            "trim": edit.segments(d.trim, d.total) if d.video and edit.is_cut(d.trim, d.total) else None,
            "fps": d.fps if d.video else None,
            # crop / reframe (engine/crop.py): the saved picture is the box
            "crop": copy.deepcopy(d.crop) if crops.is_set(d.crop) else None,
        }

    @Slot()
    def exportCurrent(self):
        d = self.doc
        if d is None or not d.loaded or self.queue is None:
            return
        self._stop_player()
        self.endReveal()
        self._edited(now=True)
        self.queue.addJob(self._job_for(d), select=True)
        self.queue.start()
        self.studio.go("queue")

    @Slot()
    def cleanCurrent(self):
        d = self.doc
        if d is None or not d.loaded or self.queue is None:
            return
        self._stop_player()  # (as exportCurrent: the picture is not moving and no reveal is on while it is queued)
        self.endReveal()
        job = self._job_for(d)
        job["clean"] = True
        self.queue.addJob(job, select=True)
        self.queue.start()
        self.studio.go("queue")
