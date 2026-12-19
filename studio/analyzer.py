"""Video analysis before anything else: one video at a time, in the order asked, on a background thread, going on
while the user is on Home or in another file. Both the ANALYZE screen (studio/workspace.py) and the export queue
(several videos opened at once) hand their videos to the one Analyzer, so two analyses never fight for the CPU.

Each job keeps what the screens show: progress, time left, faces found so far and a filmstrip of recent frames.
The filmstrip follows the redacted preview rule: EVERY box the search sees is hidden in it (whatever its score), so
it never shows a face, and the outlines are drawn on top by QML."""

import time

import cv2
import numpy as np
from PySide6.QtCore import QObject, Signal

import core

from .jobs import PauseStop, Throttle, background, on_ui, seconds_left

STRIP_FRAMES = 6  # recent frames in the filmstrip
STRIP_EVERY = 0.6  # seconds between filmstrip frames
STRIP_HEIGHT = 96  # pixels
ETA_FROM = 0.03  # time left is shown once this much is done


class Job:
    """One video to analyze. key: "doc<n>" (workspace) or "row<n>" (export queue)."""

    def __init__(self, key, path, settings, width, on_done=None):
        self.key = key
        self.path = path
        self.s = settings  # core.Settings, fixed when the job is made
        self.width = width  # the video's width (boxes come in video pixels)
        self.on_done = on_done  # called on the interface thread with (job, analysis or None)
        self.status = "waiting"  # waiting, running, done, failed, cancelled
        self.progress = 0.0
        self.faces = 0
        self.started = None
        self.finished_at = None
        self.stop = PauseStop()
        self.strip = []  # newest last: {"key", "version", "ovals": [{cx, cy, rx, ry, angle} in 0-1 of the frame]}
        self.strip_at = 0.0
        self.strip_n = 0
        self.analysis = None
        self.restart = None  # (path, settings, width, on_done) asked while this cancelled job was still ending

    @property
    def seconds_left(self):
        if self.status != "running":
            return -1.0
        return seconds_left(self.started, self.progress, time.monotonic(), ETA_FROM)  # (one estimator: studio/jobs)

    def as_dict(self):
        return {
            "status": self.status,
            "progress": float(self.progress),
            "faces": int(self.faces),
            "secondsLeft": float(self.seconds_left),
            "strip": [
                {"url": f"image://thumbs/{f['key']}?v={f['version']}", "ovals": f["ovals"], "aspect": f["aspect"]}
                for f in self.strip
            ],
        }


def strip_frame(picture, boxes, video_width, s):
    """A filmstrip frame: the small picture the search used, with EVERY box seen hidden, and the outlines (0-1)."""
    k = picture.shape[1] / max(1, video_width)
    hide = core.Settings(
        score=0.0, follow_score=0.0, blur=s.blur, feather=s.feather, coverage=max(s.coverage, 1.0), style=s.style
    )
    covers = [core.as_cover([x * k, y * k, w * k, h * k, max(score, 0.99)]) for x, y, w, h, score in boxes]
    out = core.blur_faces(picture, covers, hide) if covers else picture.copy()
    scale = STRIP_HEIGHT / max(1, out.shape[0])
    small = cv2.resize(out, (max(1, round(out.shape[1] * scale)), STRIP_HEIGHT), interpolation=cv2.INTER_AREA)
    w, h = out.shape[1], out.shape[0]
    ovals = [
        {
            "cx": float((c.x + c.w / 2) / w),
            "cy": float((c.y + c.h / 2) / h),
            "rx": float(c.w * 0.65 * hide.coverage / w),
            "ry": float(c.h * 0.75 * hide.coverage / h),
            "angle": float(c.angle),
        }
        for c in covers
    ]
    return small, ovals


class Analyzer(QObject):
    """The jobs, in order; one runs at a time."""

    changed = Signal(str)  # a job's progress, faces, filmstrip or status changed (its key)
    finished = Signal(str, bool)  # a job ended: its key, and whether it has an analysis

    def __init__(self, thumbs):
        super().__init__()
        self.thumbs = thumbs
        self.jobs = {}  # key -> Job, in the order asked
        self.running = None

    # ----- asking -----
    def start(self, key, path, settings, width, on_done=None):
        """Analyze this video (after the ones asked before). A job already waiting or running is kept."""
        job = self.jobs.get(key)
        if job is not None and job.status in ("waiting", "running"):
            if job.stop.cancelled():
                # Cancelled, but its thread has not ended yet: this request runs as soon as it ends (the newest wins)
                job.restart = (path, settings, width, on_done)
            return job
        job = Job(key, path, settings, width, on_done)
        self.jobs.pop(key, None)  # (a new job goes to the end of the order asked)
        self.jobs[key] = job
        self.changed.emit(key)
        self._next()
        return job

    def cancel(self, key):
        """Stop (or never start) this job. Nothing it made is kept."""
        job = self.jobs.get(key)
        if job is None or job.status not in ("waiting", "running"):
            return
        job.restart = None  # a request made before this cancel does not start again
        job.stop.cancel()
        if job.status == "waiting":
            self._end(job, None, "cancelled")

    def forget(self, key):
        """Its file was closed: stop the job, and keep nothing of it (its analysis holds the faces' looks, and its
        filmstrip shows the video). A running job lets go when it stops (_end)."""
        self.cancel(key)
        job = self.jobs.get(key)
        if job is None:
            return
        job.restart = None
        if job.status == "running":
            return
        for f in job.strip:
            self.thumbs.drop(f["key"])
        job.strip, job.analysis = [], None
        self.jobs.pop(key, None)
        self.changed.emit(key)

    def job(self, key):
        return self.jobs.get(key)

    def state(self, key):
        job = self.jobs.get(key)
        return job.as_dict() if job is not None else {"status": "none"}

    def busy(self):
        return self.running is not None

    def progress(self):
        """(working?, fraction) over the jobs still to do, for the taskbar."""
        live = [j for j in self.jobs.values() if j.status in ("waiting", "running")]
        if not live:
            return False, 0.0
        return True, sum(j.progress for j in live) / len(live)

    def shutdown(self):
        for job in self.jobs.values():
            job.restart = None
            job.stop.cancel()

    # ----- running -----
    def _next(self):
        if self.running is not None:
            return
        job = next((j for j in self.jobs.values() if j.status == "waiting"), None)
        if job is None:
            return
        self.running = job
        job.status = "running"
        job.started = time.monotonic()
        self.changed.emit(job.key)
        progress = Throttle(lambda f: on_ui(lambda: self._progress(job, f)), per_second=10)

        def seen(index, picture, boxes, faces):  # on the analysis thread
            job.faces = faces
            if job.width <= 0:  # no filmstrip (export queue rows)
                return
            now = time.monotonic()
            if now - job.strip_at < STRIP_EVERY:
                return
            job.strip_at = now
            try:
                small, ovals = strip_frame(picture, boxes, job.width, job.s)
            except Exception:
                return
            slot = job.strip_n % STRIP_FRAMES
            job.strip_n += 1
            key = f"strip_{job.key}_{slot}"
            self.thumbs.put(key, small)
            entry = {"key": key, "version": job.strip_n, "ovals": ovals, "aspect": small.shape[1] / small.shape[0]}
            on_ui(lambda: self._strip(job, entry))

        def work():
            analysis = None
            try:
                analysis = core.analyze_video(job.path, job.s, progress, job.stop, seen=seen)
            except Exception:
                analysis = None
            failed = analysis is None and not job.stop.cancelled()
            on_ui(
                lambda: self._end(
                    job, analysis, "done" if analysis is not None else "failed" if failed else "cancelled"
                )
            )

        background(work, name="analysis")

    def _progress(self, job, f):
        if job.status == "running":
            job.progress = float(min(max(f, 0.0), 1.0))
            self.changed.emit(job.key)

    def _strip(self, job, entry):
        if job.status != "running":
            return
        job.strip = [f for f in job.strip if f["key"] != entry["key"]][-(STRIP_FRAMES - 1) :] + [entry]
        self.changed.emit(job.key)

    def _end(self, job, analysis, status):
        job.status = status
        job.analysis = analysis
        job.finished_at = time.monotonic()
        if status == "done":
            job.progress = 1.0
        if self.running is job:
            self.running = None
        for f in job.strip:
            if status != "done":
                self.thumbs.drop(f["key"])
        if status != "done":
            job.strip = []
        self.changed.emit(job.key)
        if job.on_done is not None:
            job.on_done(job, analysis)
        self.finished.emit(job.key, analysis is not None)
        if status in ("cancelled", "failed") and self.jobs.get(job.key) is job:
            self.jobs.pop(job.key, None)  # nothing left of it: the screen is back as before
        restart, job.restart = job.restart, None
        if restart is not None:  # asked while it was being cancelled: it runs now, once (its own _next)
            self.start(job.key, *restart)
        self._next()


def boxes_faces(boxes):
    """(Tests) the boxes a seen() call reports, as an array."""
    return np.asarray(boxes, dtype=np.float32).reshape(-1, 5)
