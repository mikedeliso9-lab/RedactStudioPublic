"""Captions in the workspace (QML: `captionsCtl`): make them (transcription in the background, with the busy card),
show them on the picture (the ONE caption renderer), edit them (split, merge, move, text), the transcript with its
sensitive words, speech redaction choices, the text style, and what goes into the export. Each file keeps its own
captions (Doc.cap); every change is a History step (the workspace's snapshot includes Doc.cap).

Transcripts live in memory only: nothing is written unless captions are exported."""

from __future__ import annotations

import copy
import difflib
import json
import time
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from engine import caption_box, sensitive, transcribe
from engine import captions as cap
from engine.caption_style import PRESETS, CaptionStyle, blend, from_dict, load_style_file, save_style_file

from . import motion, paths
from .i18n import tr
from .jobs import Throttle, background, on_ui
from .jobs import seconds_left as estimate_left

DEFAULT_OPTIONS = {
    "burn": True,  # captions drawn into the picture
    "track": False,  # a selectable caption track in the video file
    "files": False,  # .srt and .vtt next to the saved video
    "container": ".mp4",
    "redact_as": "bar",  # how a redacted word shows: "bar" (■■■) or "word" ([redacted])
    "audio_mode": "mute",  # mute or bleep
    "disguise": False,
    "pitch": 4.0,
    "formant": 3.0,
    "disguise_ranges": None,  # None = the whole video
    "silence": False,
    "silence_ranges": None,
}
STYLE_FILE = "caption_styles.json"  # the user's own styles (style fields only), next to settings.json
STRETCH_KEYS = {"disguise": "disguise_ranges", "silence": "silence_ranges"}  # the kinds with their own stretches
STRETCH_MIN = 0.5  # seconds: no stretch is shorter (the engine would skip it)
STRETCH_LONG = 5.0  # seconds: a new stretch made from the playhead


def normalized_stretches(ranges, duration: float | None) -> list[list[float]]:
    """Stretches of one kind as the export uses them: [start, end] in seconds, plain floats, sorted by start, each
    kept inside 0 and the video's length (None = not known yet), at least STRETCH_MIN long (the end moves first,
    the start only at the video's end), and overlapping or touching ones merged into one."""
    limit = duration if duration is not None and duration > 0 else None
    fixed: list[list[float]] = []
    for a, b in ranges:
        start, end = max(0.0, float(a)), max(0.0, float(b))
        if limit is not None:
            start, end = min(start, limit), min(end, limit)
        if end - start < STRETCH_MIN:
            end = start + STRETCH_MIN
            if limit is not None and end > limit:
                end = limit
                start = max(0.0, end - STRETCH_MIN)
        fixed.append([start, end])
    out: list[list[float]] = []
    for start, end in sorted(fixed):
        if out and start <= out[-1][1]:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return out


def _length(d) -> float | None:
    """The video's length in seconds (None while it is not known)."""
    return float(d.total) / float(d.fps) if d.total > 0 and d.fps > 0 else None


def _playhead(d) -> float:
    """The frame on screen, in seconds (what the TRANSCRIPT shows as its playhead)."""
    return float(d.index) / float(d.fps) if d.fps > 0 else 0.0


def _kind_name(kind: str) -> str:
    return tr("Voice disguise") if kind == "disguise" else tr("Silence")


@dataclass
class CapDoc:
    words: list = field(default_factory=list)
    language: str = ""
    captions: list = field(default_factory=list)
    style: CaptionStyle = field(default_factory=CaptionStyle)
    overrides: dict = field(default_factory=dict)  # caption index -> CaptionStyle (per-line styles)
    options: dict = field(default_factory=lambda: dict(DEFAULT_OPTIONS))
    findings: list = field(default_factory=list)  # sensitive.Finding
    shown: bool = True


CAPTION_ETA_FROM = 0.03  # time left is shown once this much is done (as for the analysis)
CAPTION_ETA_AFTER = 3.0  # ... and once this many seconds have gone by


@dataclass(eq=False)
class CaptionJob:
    """Captions being made for one video (on a background thread)."""

    d: object
    stop: object
    progress: float = 0.0
    words: list | None = None  # heard so far
    result: object = None  # (words, language), None = stopped, "error"
    done: bool = False
    attached: bool = False  # the busy card follows it
    with_analysis: bool = False  # started with the analysis: its result waits for it (scene cuts)
    before: tuple = ()
    started: float = field(default_factory=time.monotonic)
    took: float = 0.0

    def seconds_left(self, now: float | None = None) -> float:
        """Time left at the pace so far (the same estimate as the analysis), -1.0 until there is one: shown on the busy
        card once the captions have been going for a few seconds. now: time.monotonic() (tests pass fake times)."""
        at = time.monotonic() if now is None else now
        return estimate_left(self.started, self.progress, at, CAPTION_ETA_FROM, CAPTION_ETA_AFTER)


def overlap_threads() -> int:
    """The speech model's threads while a face analysis runs at the same time (benchmarks/overlap_bench.py)."""
    from .platform import current

    return max(2, current.physical_cores() // 2)


def doc_cap(d) -> CapDoc:
    if not hasattr(d, "cap") or d.cap is None:
        d.cap = CapDoc()
    return d.cap


def _words_exist(c: CapDoc, first: int, last: int) -> bool:
    """Whether first..last are transcript words (the interface sends indexes: out of range changes nothing)."""
    return 0 <= first <= last < len(c.words)


def _norm(text: str) -> str:
    """A word to compare: no case, no punctuation ("John," and "john" are the same name)."""
    return "".join(ch for ch in text.casefold() if ch.isalnum())


def _match_caption_words(c: CapDoc, spans: list[tuple[int, int]], on: bool) -> None:
    """A caption word typed by the user (editText) is its own Word, not the transcript's: when transcript words are
    redacted (or shown again), the caption words said at the same time follow, so the captions never show what the
    sound hides."""
    transcript = {id(w) for w in c.words}
    times = [(c.words[a].start, c.words[b].end) for a, b in spans]
    still = [w for w in c.words if w.redacted]  # (after the change)
    names = {_norm(w.clean) for w in still} - {""}
    for k in c.captions:
        for w in k.words:
            if id(w) in transcript or not any(w.start < e and w.end > s for s, e in times):
                continue
            if on:
                w.redacted, w.keep = True, False
            # Shown again only when nothing it covers is still redacted and it is not a redacted name: a typed word
            # often spans several spoken words, and one of them shown again must not show the others
            elif not any(w.start < x.end and w.end > x.start for x in still) and _norm(w.clean) not in names:
                w.redacted = False


BOX_FIELDS = ("position", "x", "y", "max_width", "box_h", "rotation", "valign", "align", "fit", "text_scale")


class Captions(QObject):
    changed = Signal()  # words, captions, findings
    styleChanged = Signal()
    optionsChanged = Signal()
    stylesChanged = Signal()  # the user's own styles
    boxChanged = Signal()  # the text box moved (CaptionBox.qml follows it)
    finished = Signal(float)  # captions were made: how many seconds it took (the app may notify)
    jobChanged = Signal()  # captions being made: started, further, finished

    def __init__(self, workspace, studio):
        super().__init__()
        self.ws = workspace
        self.studio = studio
        self.mine = self._load_mine()
        self._change_timer = None
        self._change = None
        self._changing = None  # the style on screen during a preset change (preview only)
        self._box_version = 0
        self.styleChanged.connect(self._box_moved)
        self.changed.connect(self._box_moved)
        workspace.docChanged.connect(self._doc_changed)

    # ---------- the file on screen ----------
    @property
    def d(self):
        d = self.ws.doc
        return d if d is not None and d.video else None

    def _doc_changed(self):
        # A style change still on screen belongs to the file it started on: it ends here, never on the new file.
        if self._change is not None and self._change[3] is not self.ws.doc:
            self._end_style_change()
        self.jobChanged.emit()
        self.changed.emit()
        self.styleChanged.emit()
        self.optionsChanged.emit()

    @Property(bool, constant=True)
    def available(self):
        """The captions pack is installed (the Whisper model)."""
        return transcribe.available()

    def backend(self):
        """Settings > Captions: the NVIDIA graphics card when it is there and allowed (on by default). On the processor
        one thread per physical core: as fast as one per logical processor, with the same words, and the machine
        stays usable (measured with benchmarks/captions_bench.py, 2026-11-06)."""
        backend = transcribe.choose(prefer_gpu=self.studio.prefs.get("captions_gpu") is not False)
        if backend.device == "cpu":
            from .platform import current

            backend = transcribe.Backend(**{**backend.__dict__, "threads": current.physical_cores()})
        return backend

    @Slot(result=str)
    def backendWords(self):
        """What makes the captions on this computer, as one whole sentence (Settings > Captions)."""
        if self.backend().device == "cuda":
            return tr("Captions are made on the NVIDIA graphics card.")
        return tr("Captions are made on the processor.")

    @Property(bool, notify=changed)
    def hasCaptions(self):
        return bool(self.d is not None and doc_cap(self.d).captions)

    @Property(bool, notify=changed)
    def shown(self):
        return bool(self.d is not None and doc_cap(self.d).shown)

    @Property(str, notify=changed)
    def language(self):
        return transcribe.LANGUAGES.get(doc_cap(self.d).language, doc_cap(self.d).language) if self.d else ""

    @Property("QVariantList", constant=True)  # pyright: ignore[reportArgumentType] PySide6 takes the Qt type name
    def languages(self):
        return [{"code": k, "name": tr(v)} for k, v in transcribe.LANGUAGES.items()]

    @Property("QVariantList", notify=changed)  # pyright: ignore[reportArgumentType] PySide6 takes the Qt type name
    def words(self):
        """The transcript for the TRANSCRIPT panel: each word with its time, state and (if flagged) the reason."""
        if self.d is None:
            return []
        c = doc_cap(self.d)
        reason = {}
        for f in c.findings:
            for i in range(f.first, f.last + 1):
                reason[i] = f.reason
        return [
            {"i": i, "text": w.clean, "start": w.start, "end": w.end, "redacted": w.redacted, "keep": w.keep,
             "reason": reason.get(i, "")}
            for i, w in enumerate(c.words)
        ]  # fmt: skip

    @Property("QVariantList", notify=changed)  # pyright: ignore[reportArgumentType] PySide6 takes the Qt type name
    def blocks(self):
        """The captions lane: each block with its times, text and whether it has its own style."""
        if self.d is None:
            return []
        c = doc_cap(self.d)
        marker = self._redact_as(c)
        return [
            {"i": i, "start": k.start, "end": k.end, "text": k.text(marker), "own": i in c.overrides}
            for i, k in enumerate(c.captions)
        ]

    @Property(int, notify=changed)
    def unresolved(self):
        """Flagged words that are neither redacted nor marked OK to keep (checked before export)."""
        if self.d is None:
            return 0
        c = doc_cap(self.d)
        n = len(c.words)
        return sum(
            1
            for f in c.findings
            if f.last < n and not all(c.words[i].redacted or c.words[i].keep for i in range(f.first, f.last + 1))
        )

    @Property("QVariantMap", notify=styleChanged)  # pyright: ignore[reportArgumentType] PySide6 takes the Qt type name
    def style(self):
        return asdict(doc_cap(self.d).style) if self.d else asdict(CaptionStyle())

    @Property("QVariantMap", notify=optionsChanged)  # pyright: ignore[reportArgumentType] PySide6 takes the Qt type name
    def options(self):
        return dict(doc_cap(self.d).options) if self.d else dict(DEFAULT_OPTIONS)

    @Property("QVariantList", notify=stylesChanged)  # pyright: ignore[reportArgumentType] PySide6 takes the Qt type name
    def presets(self):
        return [{"name": p.name, "mine": False} for p in PRESETS] + [{"name": p.name, "mine": True} for p in self.mine]

    # ---------- making captions ----------
    # One CaptionJob per video at a time. The workspace's own (the TRANSCRIPT's MAKE) shows the busy card at once; the
    # one started with the analysis ("Also make captions") runs beside it and shows the busy card once the video is
    # in the workspace, if it is still running then. Its result waits for the analysis (scene cuts break the lines).
    @Slot(str)
    def generate(self, language):
        """Transcribe the video on screen (in the background, with the busy card and STOP)."""
        d = self.d
        if d is None:
            return
        job = getattr(d, "caption_job", None)
        if job is not None and not job.done:
            if not self.ws._busy:
                self._attach(job)  # (already started with the analysis)
            return
        if self.ws._busy:
            return
        if not transcribe.available():
            self.studio.say(tr("Captions need the captions pack. Install it with the RedactStudio installer."))
            return
        self._attach(self._start(d, language, self.backend()))

    def start_with_analysis(self, d, language: str = ""):
        """ "Also make captions": the transcription starts now, beside the face analysis. On the processor it gets
        fewer threads (overlap_threads), so neither starves; a graphics card hardly uses the processor.
        language: the one chosen for "Also make captions" ("" = find it automatically)."""
        if not transcribe.available() or getattr(d, "caption_job", None) is not None:
            return
        backend = self.backend()
        if backend.device == "cpu":
            backend = transcribe.Backend(**{**backend.__dict__, "threads": overlap_threads()})
        self._start(d, language, backend).with_analysis = True
        self.jobChanged.emit()

    def stop_with_analysis(self, d):
        """The analysis it was started with was stopped: so is the transcription (nothing was changed yet)."""
        job = getattr(d, "caption_job", None)
        if job is not None and not job.done and not job.attached:
            job.stop.cancel()

    def _start(self, d, language, backend):
        from .jobs import PauseStop

        job = CaptionJob(d, PauseStop())
        d.caption_job = job
        c = doc_cap(d)
        job.before = (list(c.words), list(c.captions), list(c.findings), c.shown)
        last = [0.0]

        def moved(f):
            job.progress = f
            on_ui(lambda: self._job_progress(job))

        progress = Throttle(moved)

        def partial(words):  # on the transcription thread: at most once a second
            now = time.monotonic()
            if now - last[0] >= 1.0:
                last[0] = now
                job.words = words
                on_ui(lambda: self._partial(d, job.stop, words))

        def work():
            try:
                result = transcribe.transcribe(d.path, language, progress, job.stop, partial=partial, backend=backend)
            except Exception:
                result = "error"
            job.result, job.done, job.took = result, True, time.monotonic() - job.started
            on_ui(lambda: self._job_done(job))

        background(work, name="transcribe")
        return job

    def _attach(self, job):
        """The busy card (with STOP) follows this job: what was heard so far shows at once."""
        if job.attached or job.d is not self.ws.doc:
            return
        self.ws._stop_player()
        job.attached = True
        self.ws.job_stop = job.stop
        self.ws._set_busy(True, tr("Making captions: listening to the whole video"), job.progress, cancel=True)
        self.ws._set_progress(job.progress, job.seconds_left())
        if job.words:
            self._partial(job.d, job.stop, job.words)
        self.jobChanged.emit()

    def _job_progress(self, job):
        if job.attached and self.ws.job_stop is job.stop:
            self.ws._set_progress(job.progress, job.seconds_left())
        self.jobChanged.emit()

    @Property(float, notify=jobChanged)
    def jobProgress(self):
        """The video on screen: how far its captions are (0-1), or -1 when none are being made."""
        job = getattr(self.ws.doc, "caption_job", None) if self.ws.doc is not None else None
        return float(job.progress) if job is not None and not job.done else -1.0

    def progress_parts(self):
        """Captions being made beside an analysis (not on the busy card): their progress, for the taskbar."""
        out = []
        for d in self.ws.docs_list:
            job = getattr(d, "caption_job", None)
            if job is not None and not job.done and not job.attached:
                out.append(float(job.progress))
        return out

    def _release_card(self, job):
        """This job's busy card ends (done, stopped, or its file closed meanwhile). Only the card this job put up is
        cleared: while job_stop is another job's stop, the card is that job's and is left alone."""
        if not job.attached:
            return
        job.attached = False
        if self.ws.job_stop is job.stop:
            self.ws.job_stop = None
            self.ws._set_busy(False)

    def _job_done(self, job):
        d = job.d
        was_attached = job.attached  # (_release_card clears it)
        self._release_card(job)
        self.jobChanged.emit()
        if job.result is None:
            d.caption_job = None
            c = doc_cap(d)  # what filled in while it was heard is taken away again: nothing changed
            c.words, c.captions, c.findings = list(job.before[0]), list(job.before[1]), list(job.before[2])
            c.shown = job.before[3]
            if d is self.ws.doc:
                self.changed.emit()
                self.ws.render()
            if was_attached:
                self.studio.say(tr("Captions stopped. Nothing was changed."))
            return
        self.apply_when_ready(d)

    def apply_when_ready(self, d):
        """A finished transcription goes into the video's captions once the video has its analysis (its scene cuts
        break the lines); with a History step when it is on screen."""
        job = getattr(d, "caption_job", None)
        if job is None or not job.done or (job.with_analysis and d.analysis is None):
            return
        d.caption_job = None
        d.captions_pending = False  # (asked for with the analysis: these are they)
        if job.result == "error":
            self.studio.say(
                tr("The captions could not be made. Try again; if it happens again, convert the video to MP4.")
            )
            return
        words, lang = job.result
        self.finished.emit(job.took)
        c = doc_cap(d)
        c.words, c.language = words, lang
        c.findings = sensitive.find_sensitive(words, lang)
        c.captions = cap.build_captions(words, cuts=self._cuts(d), redact_as=self._redact_as(c))
        c.overrides = {}
        c.shown = True
        if d is self.ws.doc:
            self._commit(tr("Captions made"))
            flagged = len(c.findings)
            self.studio.say(
                tr("Captions made: {count} lines.", count=len(c.captions))
                + (" " + tr("{count} sensitive words found: check the TRANSCRIPT.", count=flagged) if flagged else "")
            )  # fmt: skip

    def _partial(self, d, stop, words):
        """While captions are being made: the CAPTIONS lane fills in with what is heard so far (no History step;
        the finished captions make one)."""
        if stop.cancelled() or self.ws.job_stop is not stop:
            return
        c = doc_cap(d)
        c.words = words
        c.findings = []  # the words to check come with the finished captions (old ones point at other words)
        c.captions = cap.build_captions(words, cuts=self._cuts(d), redact_as=self._redact_as(c))
        c.shown = True
        if d is self.ws.doc:
            self.changed.emit()
            self.ws.render()

    def _cuts(self, d) -> list[float]:
        """The video's scene cuts in seconds (the analysis keeps them as frame numbers in scene_cuts)."""
        analysis = getattr(d, "analysis", None)
        cuts = getattr(analysis, "scene_cuts", None) or []
        fps = d.fps or 30.0
        return [float(c) / float(fps) for c in cuts]

    @staticmethod
    def _redact_as(c: CapDoc) -> str:
        return cap.REDACT_WORD if c.options.get("redact_as") == "word" else cap.REDACT_BAR

    def _commit(self, label):
        """After a change: lines broken again, the lanes and the picture updated, one History step."""
        d = self.d
        if d is None:
            return
        c = doc_cap(d)
        cap.refresh_lines(c.captions, redact_as=self._redact_as(c))
        self.changed.emit()
        self.ws._push(label)
        self.ws.render()

    # ---------- showing ----------
    @Slot(bool)
    def setShown(self, on):
        if self.d is not None:
            doc_cap(self.d).shown = bool(on)
            self.changed.emit()
            self.ws.render()

    def overlay(self, d):
        """For the preview: a function (frame, index, covers) -> frame with the caption drawn by the ONE renderer
        (the same call as the export). None if there are no captions or they are hidden."""
        if d is None or not d.video:
            return None
        c = doc_cap(d)
        if not c.shown or not c.captions:
            return None
        from . import caption_render as cr

        caps = copy.deepcopy(c.captions)
        style, overrides = copy.deepcopy(self._changing or c.style), copy.deepcopy(c.overrides)
        marker = self._redact_as(c)
        fps = d.fps or 30.0
        animate = motion.animations_on()  # the preview follows the Windows setting; exports always animate
        from engine import edit

        if edit.is_cut(d.trim, d.total):  # trimmed: never a word said in a removed part (as the export: keep_words)
            caps = edit.keep_words(caps, edit.segments(d.trim, d.total), fps, marker)

        def draw(frame, index, covers):
            t = index / fps
            k = cap.caption_at(caps, t)
            if k is None:
                return frame
            h, w = frame.shape[:2]
            # render() gives the covers at this picture's scale and inside the crop already (as the export uses them)
            faces = [(cv.x, cv.y, cv.w, cv.h) for cv in (covers or [])]
            img = cr.render(k, overrides.get(caps.index(k), style), t, w, h, animate, faces, marker)
            return cr.composite(frame, img)

        from .render_cache import state_of

        draw.state = state_of(caps, style, overrides, marker, animate, fps)  # (studio/render_cache.py)
        return draw

    # ---------- the transcript: redact / keep ----------
    @Slot(int, int, bool)
    def redact(self, first, last, on):
        d = self.d
        if d is None:
            return
        c = doc_cap(d)
        if not _words_exist(c, first, last):
            return  # (indexes from the interface that are not transcript words: nothing changes)
        for i in range(first, last + 1):
            c.words[i].redacted = bool(on)
            c.words[i].keep = False if on else c.words[i].keep
        _match_caption_words(c, [(first, last)], bool(on))
        text = " ".join(c.words[i].clean for i in range(first, last + 1))
        self._commit(tr("Redacted: {words}", words=text) if on else tr("Shown again: {words}", words=text))

    @Slot(int, int)
    def redactAllOf(self, first, last):
        """Redact every place the same words are said ("Redact all of this name")."""
        d = self.d
        if d is None:
            return
        c = doc_cap(d)
        if not _words_exist(c, first, last):
            return
        f = sensitive.Finding(first, last, "", "")
        hits = sensitive.same_name_everywhere(c.words, f)
        for a, b in hits:
            for i in range(a, b + 1):
                c.words[i].redacted, c.words[i].keep = True, False
        _match_caption_words(c, hits, True)
        text = " ".join(c.words[i].clean for i in range(first, last + 1))
        self._commit(tr("Redacted everywhere ({count}x): {words}", count=len(hits), words=text))

    @Slot(int, int, bool)
    def keep(self, first, last, on):
        d = self.d
        if d is None:
            return
        c = doc_cap(d)
        if not _words_exist(c, first, last):
            return
        for i in range(first, last + 1):
            c.words[i].keep = bool(on)
        self._commit(tr("OK to keep: {words}", words=" ".join(c.words[i].clean for i in range(first, last + 1))))

    @Slot(float, int, result=float)
    def nextSensitive(self, t, direction):
        """The time of the next (direction 1) or previous (-1) flagged word that is not handled yet; -1 if none."""
        if self.d is None:
            return -1.0
        c = doc_cap(self.d)
        n = len(c.words)
        open_ = [
            f
            for f in c.findings
            if f.last < n and not all(c.words[i].redacted or c.words[i].keep for i in range(f.first, f.last + 1))
        ]
        times = sorted(c.words[f.first].start for f in open_)
        if direction > 0:
            later = [x for x in times if x > t + 0.001]
            return float(later[0]) if later else -1.0
        earlier = [x for x in times if x < t - 0.001]
        return float(earlier[-1]) if earlier else -1.0

    # ---------- the captions lane ----------
    @Slot(int, float)
    def split(self, index, t):
        d = self.d
        if d is None:
            return
        c = doc_cap(d)
        if 0 <= index < len(c.captions):
            new = cap.split_caption(c.captions, index, t, self._redact_as(c))
            if len(new) != len(c.captions):
                c.captions = new
                c.overrides = {(i + 1 if i > index else i): s for i, s in c.overrides.items()}
                self._commit(tr("Caption split"))

    @Slot(float)
    def splitAt(self, t):
        """S: split the caption under the playhead."""
        d = self.d
        if d is None:
            return
        c = doc_cap(d)
        for i, k in enumerate(c.captions):
            if k.start < t < k.end:
                self.split(i, t)
                return

    @Slot(int)
    def merge(self, index):
        d = self.d
        if d is None:
            return
        c = doc_cap(d)
        if 0 <= index < len(c.captions) - 1:
            c.captions = cap.merge_captions(c.captions, index, self._redact_as(c))
            c.overrides = {(i - 1 if i > index else i): s for i, s in c.overrides.items() if i != index + 1}
            self._commit(tr("Captions merged"))

    @Slot(int, float, float)
    def retime(self, index, start, end):
        """A block moved or trimmed on the lane (one History step when let go)."""
        d = self.d
        if d is None:
            return
        c = doc_cap(d)
        if 0 <= index < len(c.captions):
            c.captions = cap.retime(c.captions, index, start, end)
            self._commit(tr("Caption moved"))

    @Slot(int, str)
    def editText(self, index, text):
        """New text for a caption (double-click on the lane). A word whose text is kept keeps its own Word (its time,
        its redacted and OK-to-keep flags). A new word shares the time between the kept words around it, evenly, and
        is redacted when the word it replaces was: an edit next to a redaction never shows the word again."""
        d = self.d
        if d is None:
            return
        c = doc_cap(d)
        if not (0 <= index < len(c.captions)) or not text.strip():
            return
        k = c.captions[index]
        tokens = text.split()
        old = list(k.words)
        marker = self._redact_as(c)
        slots: list[cap.Word | None] = [None] * len(tokens)
        replaces_redacted: set[int] = set()
        # The editor shows a redacted word as its marker (k.text(marker)): compared as shown, a marker left in place
        # keeps its own redacted Word (still the transcript's word)
        for op, a1, a2, b1, b2 in difflib.SequenceMatcher(
            None, [cap.shown(w, marker) for w in old], tokens, autojunk=False
        ).get_opcodes():
            if op == "equal":
                for n in range(a2 - a1):
                    slots[b1 + n] = old[a1 + n]
            elif op == "replace" and any(w.redacted for w in old[a1:a2]):
                replaces_redacted.update(range(b1, b2))
        redacted_names = {_norm(w.clean) for w in [*old, *c.words] if w.redacted} - {""}
        j = 0
        while j < len(tokens):
            if slots[j] is not None:
                j += 1
                continue
            run_end = j
            while run_end < len(tokens) and slots[run_end] is None:
                run_end += 1
            before = slots[j - 1] if j > 0 else None
            after = slots[run_end] if run_end < len(tokens) else None
            lo = before.end if before is not None else k.start
            hi = max(lo, after.start if after is not None else k.end)
            span = (hi - lo) / (run_end - j)
            for n in range(j, run_end):
                start = lo + (n - j) * span
                # Redacted when it takes a redacted word's place, or is a word redacted anywhere (typed elsewhere in
                # the caption, or retyped: a redacted name never shows again by being typed)
                hidden = n in replaces_redacted or _norm(tokens[n]) in redacted_names
                slots[n] = cap.Word(" " + tokens[n], start, start + span, redacted=hidden)
            j = run_end
        c.captions = list(c.captions)  # (the lanes' old list, as History keeps it, is not changed)
        c.captions[index] = replace(k, words=[w for w in slots if w is not None], lines=[])
        self._commit(tr("Caption text changed"))

    # ---------- options (export, speech redaction) ----------
    @Slot(str, "QVariant")
    def setOption(self, name, value):
        d = self.d
        if d is None or name not in DEFAULT_OPTIONS:
            return
        c = doc_cap(d)
        if c.options.get(name) == value:
            return
        c.options[name] = value
        self.optionsChanged.emit()
        if name == "redact_as":
            self._commit(tr("Redacted words show as {how}", how="■■■" if value == "bar" else "[redacted]"))
        else:
            self.ws._push(tr("Captions option: {name}", name=name))

    # ---------- where voice disguise and silence apply (each kind has its own stretches) ----------
    def _stretch_step(self, kind: str, ranges: list[list[float]] | None, label: str) -> None:
        """Store one kind's stretches (None = the whole video) as setOption does: one History step, none if unchanged."""
        d = self.d
        key = STRETCH_KEYS.get(kind)
        if d is None or key is None:
            return
        c = doc_cap(d)
        if c.options.get(key) == ranges:
            return
        c.options[key] = ranges
        self.optionsChanged.emit()
        self.ws._push(label)

    @Slot(str, str)
    def setReach(self, kind: str, how: str) -> None:
        """ "all": the whole video. "parts": from the playhead, 5 s (kept when the kind already has stretches)."""
        d = self.d
        key = STRETCH_KEYS.get(kind)
        if d is None or key is None or how not in ("all", "parts"):
            return
        current = doc_cap(d).options.get(key)
        if how == "all":
            self._stretch_step(kind, None, tr("{what} applies to the whole video", what=_kind_name(kind)))
            return
        now = _playhead(d)
        ranges = current if current is not None else normalized_stretches([[now, now + STRETCH_LONG]], _length(d))
        self._stretch_step(kind, ranges, tr("{what} applies to some stretches", what=_kind_name(kind)))

    @Slot(str, float, float)
    def addStretch(self, kind: str, start: float, end: float) -> None:
        d = self.d
        key = STRETCH_KEYS.get(kind)
        if d is None or key is None:
            return
        current = doc_cap(d).options.get(key) or []
        ranges = normalized_stretches([*current, [start, end]], _length(d))
        self._stretch_step(kind, ranges, tr("{what}: stretch added", what=_kind_name(kind)))

    @Slot(str, int, float, float)
    def setStretch(self, kind: str, i: int, start: float, end: float) -> None:
        d = self.d
        key = STRETCH_KEYS.get(kind)
        if d is None or key is None:
            return
        current = doc_cap(d).options.get(key)
        if not current or not 0 <= i < len(current):
            return
        ranges = [list(r) for r in current]
        ranges[i] = [start, end]
        self._stretch_step(
            kind, normalized_stretches(ranges, _length(d)), tr("{what}: stretch changed", what=_kind_name(kind))
        )

    @Slot(str, int)
    def removeStretch(self, kind: str, i: int) -> None:
        """The last stretch cannot be removed (an empty list would mean nothing, and the panel disables the button)."""
        d = self.d
        key = STRETCH_KEYS.get(kind)
        if d is None or key is None:
            return
        current = doc_cap(d).options.get(key)
        if not current or len(current) < 2 or not 0 <= i < len(current):
            return
        ranges = [list(r) for k, r in enumerate(current) if k != i]
        self._stretch_step(
            kind, normalized_stretches(ranges, _length(d)), tr("{what}: stretch removed", what=_kind_name(kind))
        )

    # ---------- text style ----------
    @Slot(str, "QVariant")
    def setStyle(self, name, value):
        """One style field (live while a control moves); commitStyle() makes the History step."""
        d = self.d
        if d is None:
            return
        c = doc_cap(d)
        merged, _ = from_dict({**asdict(c.style), name: value})
        c.style = merged
        self.styleChanged.emit()
        self.ws.render()

    @Slot(str)
    def commitStyle(self, name):
        if self.d is not None:
            self.ws._push(tr("Text style: {name}", name=name))

    @Slot(str)
    def applyPreset(self, name):
        d = self.d
        if d is None:
            return
        found = next((p for p in PRESETS + self.mine if p.name == name), None)
        if found is None:
            return
        c = doc_cap(d)
        before = c.style
        c.style = copy.deepcopy(found)
        self.styleChanged.emit()
        self.ws._push(tr("Text style: {name}", name=name))
        if motion.animations_on():
            self._move_style(before, c.style)  # a short change on screen; History already has the new style
        self.ws.render()

    CHANGE_MS = 250

    def _move_style(self, before, after):
        """The preview goes from the old style to the new one in CHANGE_MS (engine.caption_style.blend)."""
        from PySide6.QtCore import QElapsedTimer, QTimer

        if self._change_timer is None:
            self._change_timer = QTimer(self)
            self._change_timer.setInterval(33)
            self._change_timer.timeout.connect(self._style_step)
        self._change = (before, after, QElapsedTimer(), self.ws.doc)  # (the file it is for)
        self._change[2].start()
        self._style_step()
        self._change_timer.start()

    def _end_style_change(self) -> None:
        """Stop the style change on screen (its file was left): the preview shows the file's own style again."""
        if self._change_timer is not None:
            self._change_timer.stop()
        self._change = None
        self._changing = None

    def _style_step(self):
        if self._change is None or self._change_timer is None:
            return  # ended (the file was left): a late step does nothing
        before, after, clock, _doc = self._change
        k = clock.elapsed() / self.CHANGE_MS
        if k >= 1.0 or self.d is None:
            self._end_style_change()
        else:
            k = 1 - (1 - k) ** 3  # ease out
            self._changing = blend(before, after, k)
        self.ws.render()

    @Slot(int)
    def styleThisCaption(self, index):
        """The current style for this caption only (a per-line override, marked on the lane)."""
        d = self.d
        if d is None:
            return
        c = doc_cap(d)
        if 0 <= index < len(c.captions):
            c.overrides[index] = copy.deepcopy(c.style)
            self._commit(tr("Own style for one caption"))

    @Slot(int)
    def resetCaptionStyle(self, index):
        d = self.d
        if d is None:
            return
        c = doc_cap(d)
        if c.overrides.pop(index, None) is not None:
            self._commit(tr("Caption uses the shared style again"))

    # ---------- the caption text box (engine/caption_box.py; drawn on the canvas by CaptionBox.qml) ----------
    @Property(int, notify=boxChanged)
    def boxVersion(self):
        return self._box_version

    def _box_moved(self):
        self._box_version += 1
        self.boxChanged.emit()

    def _box_style(self, c, index, own):
        """The style a box change goes to: the caption's own (made from the shared one, and never moved off a face
        automatically) or the shared one."""
        if own and 0 <= index < len(c.captions):
            if index not in c.overrides:
                c.overrides[index] = copy.deepcopy(c.style)
                c.overrides[index].avoid_faces = False
            return c.overrides[index]
        return c.style

    @Slot(float, int, result="QVariantMap")
    def boxAt(self, t, _version=0):
        """The text box of the caption at time t (the shared box when no caption is on screen), as parts of the frame:
        x, y (centre), w, h (the real height, also when it follows the text), rotation; and which caption, whether
        it has its own box, the alignment, and a sentence for screen readers."""
        d = self.d
        if d is None or not d.width or not d.height:
            return {}
        from . import caption_render as cr

        c = doc_cap(d)
        k = cap.caption_at(c.captions, t)
        index = c.captions.index(k) if k is not None else -1
        style = c.overrides.get(index, c.style)
        sample = k if k is not None else cap.Caption([cap.Word(" " + x, 0.0, 0.1) for x in SAMPLE.split()], 0.0, 1.0)
        if k is None:
            cap.refresh_lines([sample])
        _, block, _ = cr.layout(sample, style, d.width, d.height, self._redact_as(c))
        if style.position == "custom":
            r = cr.text_box(style, d.width, d.height, block.height())
        else:  # the box around the text where it is now (bottom / top)
            pad = style.box_padding * cr.short_side(d.width, d.height) / 1080
            r = block.adjusted(-pad, -pad, pad, pad)
        box = caption_box.Box(r.center().x() / d.width, r.center().y() / d.height, r.width() / d.width,
                              r.height() / d.height, style.rotation if style.position == "custom" else 0.0)  # fmt: skip
        return {
            "x": float(box.x), "y": float(box.y), "w": float(box.w), "h": float(box.h), "rotation": float(box.rotation),
            "fixedHeight": style.position == "custom" and style.box_h > 0,
            "custom": style.position == "custom", "index": index, "own": index in c.overrides,
            "align": style.align, "valign": style.valign, "textScale": style.text_scale,
            "label": caption_box.describe(box), "frameW": int(d.width), "frameH": int(d.height),
        }  # fmt: skip

    @Slot("QVariantMap", int, bool)
    def setBox(self, changes, index, own):
        """Live while the box is dragged or a field changes (commitBox makes the History step). Keys: x, y, w, h,
        rotation, align, valign, fit, textScale. Any change makes the position custom."""
        d = self.d
        if d is None:
            return
        c = doc_cap(d)
        style = self._box_style(c, index, own)
        if style.position != "custom":  # first change: the box starts where the text is now
            now = self.boxAt(c.captions[index].start if 0 <= index < len(c.captions) else 0.0)
            style.x, style.y, style.max_width = now.get("x", 0.5), now.get("y", 0.85), now.get("w", 0.8)
            style.box_h, style.position = 0.0, "custom"
        names = {"x": "x", "y": "y", "w": "max_width", "h": "box_h", "rotation": "rotation", "align": "align",
                 "valign": "valign", "fit": "fit", "textScale": "text_scale"}  # fmt: skip
        values = {names[k]: v for k, v in changes.items() if k in names}
        merged, _ = from_dict({**asdict(style), **values})
        for name in names.values():
            setattr(style, name, getattr(merged, name))
        self.styleChanged.emit()
        self._box_moved()
        self.ws.render()

    @Slot(str)
    def commitBox(self, what):
        if self.d is not None:
            self.changed.emit()  # the lane shows a caption's own box
            self.ws._push(tr("Caption box: {what}", what=what))

    @Slot(int)
    def boxThisCaption(self, index):
        """ "Apply to this caption only": the caption gets its own box (marked on the lane)."""
        d = self.d
        if d is None or not 0 <= index < len(doc_cap(d).captions):
            return
        self._box_style(doc_cap(d), index, True)
        self._box_moved()
        self._commit(tr("Own box for one caption"))

    @Slot(int)
    def resetBox(self, index):
        """A caption with its own box: back to the shared box. Otherwise: the shared box back to the bottom."""
        d = self.d
        if d is None:
            return
        c = doc_cap(d)
        default = CaptionStyle()
        if index in c.overrides:
            own = c.overrides[index]
            for name in BOX_FIELDS:
                setattr(own, name, getattr(c.style, name))
            own.avoid_faces = c.style.avoid_faces
            if asdict(own) == asdict(c.style):
                del c.overrides[index]
            label = tr("Caption uses the shared box again")
        else:
            for name in BOX_FIELDS:
                setattr(c.style, name, getattr(default, name))
            label = tr("Caption box reset")
        self.styleChanged.emit()
        self._box_moved()
        self._commit(label)

    @Slot(float, float, float, float, float, bool, result="QVariantMap")
    def snapBox(self, x, y, w, h, zoom, free):
        """A moving box snapped to the centre lines, the safe areas and the edges (Ctrl: free). zoom: screen pixels
        per video pixel. Returns x, y and the guides touched (for the Red guide lines)."""
        d = self.d
        if d is None or not d.width:
            return {"x": x, "y": y, "guides": []}
        box, touched = caption_box.snap(caption_box.Box(x, y, w, h), h, d.width, d.height, zoom, free)
        return {
            "x": float(box.x),
            "y": float(box.y),
            "guides": [{"axis": g.axis, "at": float(g.at), "kind": g.kind} for g in touched],
        }

    # ---------- the user's own styles ----------
    def _load_mine(self):
        try:
            styles, _ = load_style_file((paths.SETTINGS_DIR / STYLE_FILE).read_text(encoding="utf-8"))
            return styles
        except (OSError, ValueError):
            return []

    def _save_mine(self):
        from engine.names import finish, temp_name

        target = paths.SETTINGS_DIR / STYLE_FILE
        temp = temp_name(target)
        temp.write_text(save_style_file(self.mine), encoding="utf-8")
        finish(temp, target)
        self.stylesChanged.emit()

    @Slot(str)
    def saveMyStyle(self, name):
        d = self.d
        if d is None or not name.strip():
            return
        s = copy.deepcopy(doc_cap(d).style)
        s.name = name.strip()[:40]
        self.mine = [m for m in self.mine if m.name != s.name] + [s]
        self._save_mine()

    @Slot(str, str)
    def renameMyStyle(self, old, new):
        for m in self.mine:
            if m.name == old and new.strip():
                m.name = new.strip()[:40]
        self._save_mine()

    @Slot(str)
    def deleteMyStyle(self, name):
        self.mine = [m for m in self.mine if m.name != name]
        self._save_mine()

    @Slot(str, result=str)
    def exportStyles(self, file_url):
        from PySide6.QtCore import QUrl

        path = QUrl(file_url).toLocalFile()
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(save_style_file(self.mine or [doc_cap(self.d).style if self.d else CaptionStyle()]))
            return ""
        except OSError:
            return tr("The style file could not be saved there. Choose another folder.")

    @Slot(str, result=str)
    def importStyles(self, file_url):
        from PySide6.QtCore import QUrl

        try:
            with open(QUrl(file_url).toLocalFile(), encoding="utf-8") as f:
                styles, notes = load_style_file(f.read())
        except (OSError, ValueError, json.JSONDecodeError):
            return tr("This is not a RedactStudio style file.")
        names = {m.name for m in self.mine}
        for s in styles:
            if s.name in names:
                s.name += " (2)"
            self.mine.append(s)
        self._save_mine()
        return tr("{count} styles added.", count=len(styles)) + (
            " " + tr("Some values were changed or left out.") if notes else ""
        )

    # ---------- the export ----------
    def job(self, d):
        """The captions part of an export job (a snapshot), or None if the video has no captions and no speech
        changes."""
        if d is None or not d.video or not hasattr(d, "cap") or d.cap is None:
            return None
        c = d.cap
        from .captions_export import snapshot

        if not c.captions and not c.options.get("disguise") and not c.options.get("silence"):
            return None
        options = dict(c.options)
        if not c.shown:
            options["burn"] = False
        return snapshot(c.words, c.captions, c.style, c.overrides, options, c.language)


FONT_CATEGORIES = {  # the bundled caption fonts
    "Nunito": "Rounded",
    "Montserrat": "Sans",
    "Oswald": "Sans",
    "Archivo Black": "Display",
    "Anton": "Display",
    "Bebas Neue": "Display",
    "Bangers": "Display",
    "Lobster": "Display",
    "Playfair Display": "Serif",
    "Merriweather": "Serif",
    "Roboto Slab": "Serif",
    "Space Mono": "Mono",
    "JetBrains Mono": "Mono",
    "Permanent Marker": "Handwritten",
    "Caveat": "Handwritten",
}
SAMPLE = "Your caption looks like this"


def gallery_tile(picture, caption):
    """A gallery tile is 16:9. A taller frame (portrait phone video, square) shows the 16:9 part around the caption,
    so every tile shows its style and not only the middle of the picture."""
    import numpy as np

    h, w = picture.shape[:2]
    tile_h = int(round(w * 9 / 16))
    if h <= tile_h:
        return picture
    rows = np.nonzero(caption_alpha(caption))[0] if caption is not None else np.zeros(0, dtype=np.intp)
    middle = int(rows.mean()) if len(rows) else int(h * 0.85)
    top = min(max(0, middle - tile_h // 2), h - tile_h)
    return np.ascontiguousarray(picture[top : top + tile_h])


def caption_alpha(img):
    """Where a rendered caption (a QImage) has any ink, as a (h, w) array of booleans."""
    import numpy as np

    from . import caption_render as cr

    return cr.composite(np.zeros((img.height(), img.width(), 3), np.uint8), img).max(axis=2) > 0


class StudioExtras(QObject):
    """The Text Style Studio's helpers (QML: `styleStudio`): the live gallery, fonts, the eyedropper."""

    galleryChanged = Signal()

    def __init__(self, captions: Captions, thumbs):
        super().__init__()
        self.cap = captions
        self.thumbs = thumbs
        self.version = 0
        self.busy = False
        self.dirty = False  # (a refresh asked while one was drawing)

    @Property(int, notify=galleryChanged)
    def galleryVersion(self):
        return self.version

    @Slot()
    def refreshGallery(self):
        """Every preset (and the user's own styles) drawn LIVE on the current video frame, in the background."""
        d = self.cap.d
        shown = getattr(d, "redacted_frame", None) if d is not None else None
        if shown is None:
            return  # drawn on the frame as shown (faces redacted), never on the original
        if self.busy:
            self.dirty = True  # (asked again while drawing: drawn again when this one ends, with the new state)
            return
        import cv2

        from engine.caption_style import PRESETS

        index, frame = shown
        c = doc_cap(d)
        t = index / (d.fps or 30.0)  # pyright: ignore[reportOptionalMemberAccess] shown is set only when d is set
        # Everything the worker needs is copied here, on the interface thread: the worker touches no shared state.
        current = copy.deepcopy(cap.caption_at(c.captions, t))
        styles = copy.deepcopy(list(PRESETS) + list(self.cap.mine))
        marker = self.cap._redact_as(c)
        self.busy = True
        self.dirty = False
        pictures: list[tuple[str, Any]] = []  # (thumbs key, picture): filled by the worker, put on screen by done()

        def work() -> None:
            from . import caption_render as cr

            try:
                small = cv2.resize(
                    frame, (480, int(480 * frame.shape[0] / frame.shape[1])), interpolation=cv2.INTER_AREA
                )
                h, w = small.shape[:2]
                if current is not None:
                    sample, at = current, t
                else:
                    words = [cap.Word(" " + x, 0.2 * n, 0.2 * n + 0.18) for n, x in enumerate(SAMPLE.split())]
                    sample, at = cap.Caption(words, 0.0, 2.0), 0.5
                cap.refresh_lines([sample], redact_as=marker)
                for n, st in enumerate(styles):
                    img = cr.render(sample, st, at, w, h, False, None, marker)
                    pictures.append((f"style{n}", gallery_tile(cr.composite(small, img), img)))
            finally:

                def done() -> None:
                    self.busy = False
                    if self.cap.d is d:  # (a file left meanwhile: its pictures are dropped)
                        for key, picture in pictures:
                            self.thumbs.put(key, picture)
                        self.version += 1
                        self.galleryChanged.emit()
                        if self.dirty:
                            self.refreshGallery()
                    elif self.cap.d is not None:
                        self.refreshGallery()  # (the file on screen now gets its own gallery)

                on_ui(done)

        background(work, name="gallery")

    @Slot(float, float, result=str)
    def pickColor(self, fx, fy):
        """The eyedropper: the colour of the current video frame at (fx, fy) (parts of the width / height)."""
        d = self.cap.d
        shown = getattr(d, "redacted_frame", None) if d is not None else None
        if shown is None:
            return ""
        frame = shown[1]
        h, w = frame.shape[:2]
        b, g, r = (int(v) for v in frame[min(h - 1, max(0, int(fy * h))), min(w - 1, max(0, int(fx * w)))])
        return f"#{r:02x}{g:02x}{b:02x}"

    @Slot(bool, result="QVariantList")
    def fonts(self, installed):
        """The fonts for the picker: the bundled ones (with a category), and optionally the fonts installed on this
        computer (listed here, on this computer only)."""
        from PySide6.QtGui import QFontDatabase

        out = [{"family": f, "category": cat, "bundled": True} for f, cat in FONT_CATEGORIES.items()]
        if installed:
            seen = set(FONT_CATEGORIES)
            for f in QFontDatabase.families():
                if f not in seen and not f.startswith("@") and not QFontDatabase.isPrivateFamily(f):
                    out.append({"family": f, "category": "Installed", "bundled": False})
                    seen.add(f)
        return out

    @Slot(str, result="QVariantMap")
    def fontFaces(self, family):
        """The weights and whether italic exists for a family (what the picker offers)."""
        from PySide6.QtGui import QFontDatabase

        weights, italic = set(), False
        for style in QFontDatabase.styles(family):
            weights.add(int(QFontDatabase.weight(family, style)))
            italic = italic or QFontDatabase.italic(family, style)
        if len(weights) <= 1 and family in FONT_CATEGORIES:
            # a variable font: every weight of its range is there (Qt lists one named style)
            weights = {400, 700} if not weights else weights | {300, 400, 500, 600, 700, 800}
        return {"weights": sorted(weights) or [400], "italic": italic}


class Eyedropper(QObject):
    """A colour from the video frame: while `waiting`, the next click on the picture calls pick(fx, fy)."""

    waitingChanged = Signal()
    picked = Signal(float, float)

    def __init__(self):
        super().__init__()
        self._waiting = False

    def _get(self):
        return self._waiting

    def _set(self, value):
        if self._waiting != bool(value):
            self._waiting = bool(value)
            self.waitingChanged.emit()

    waiting = Property(bool, _get, _set, notify=waitingChanged)

    @Slot(float, float)
    def pick(self, fx, fy):
        self.picked.emit(fx, fy)
        self._set(False)
