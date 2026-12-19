"""The export queue: files wait, export one after another (the core.py paths and checks), can be paused
(even in the middle of a video), resumed or cancelled. Each finished file gets a receipt: what was really removed,
the original unchanged, and the result of the check made on the saved file."""

import os
import threading
import time
from pathlib import Path
from typing import Any, cast

import cv2
import numpy as np
from PySide6.QtCore import Property, QAbstractListModel, QByteArray, QModelIndex, QObject, Qt, QUrl, Signal, Slot

import core
from engine.hdr import open_video

from . import paths
from .app import make_thumb
from .i18n import tr
from .jobs import PauseStop, Throttle, background, on_ui
from .qtutil import qprop, setp
from .workspace import default_settings, to_core

ROLES = ["jobId", "name", "kind", "status", "progress", "thumb", "settingsLine", "receipt", "clean", "stage", "faces"]
LOCATION = {"GPS location"}
CAMERA = {"camera make", "camera model", "camera serial number", "device make", "device model", "device serial number"}
DATES = {"date", "date taken"}


def settings_line(s, clean):
    if clean:
        return "Remove hidden data only  ·  no face redacted"
    if s.style == "solid":
        look = "Solid"
    elif s.style == "sticker":
        look = "Sticker"
    elif s.style == "pixelate":
        look = f"Pixelate  ·  block {s.blur:.2f}"
    else:
        look = f"Blur  ·  strength {s.blur:.2f}"
    hard = "  ·  hardened" if s.hardened and s.style not in core.OPAQUE_STYLES else ""
    return f"{look}  ·  coverage {s.coverage:.2f}  ·  edge {s.feather:.2f}{hard}"


def redacted_thumb(
    path: str | Path,
    kind: str,
    s,
    override: dict | None = None,
    *,
    crop: dict | None = None,
    analysis=None,
    edits: dict | None = None,
    trim: dict | list | None = None,
    detector=None,
) -> np.ndarray | None:
    """A 160 x 100 picture of how the file WILL be saved, made by the ONE render path (engine/render.py): the same
    faces, areas, crop and trim as the export. Never the original. A video needs its analysis (None until there is
    one: an unredacted frame is never shown); its picture is one third into the EDITED video. No captions overlay
    (the thumbnail shows the redaction only)."""
    from engine import crop as crops
    from engine import edit as cuts
    from engine import render

    tw, th = 160, 100
    if kind == "photos":
        img, _ = core.load_photo(path)
        if img is None:
            return None
        h, w = img.shape[:2]
        k = min(1.0, 960 / max(h, w))
        if detector is None:
            detector = core.make_detector(s)  # (the same search as the export, at full size)
        candidates = core.detect_faces(img, detector, s)
        scene = render.Scene(
            s,
            boxes=core.faces_to_blur(candidates, s, override),
            areas=(override or {}).get("areas"),
            size=(w, h),
            crop=crop if crops.is_set(crop) else None,
        )
        picture = render.render(img, scene, scale=k).picture
    else:
        if analysis is None:
            return None
        cap = open_video(path)  # (HDR: tone-mapped)
        try:
            total = int(getattr(analysis, "stop", 0) or cap.get(cv2.CAP_PROP_FRAME_COUNT))
            # the queue row's trim is the list of kept segments (as the export gets it); the model's is a dict
            segs = cuts.segments({"keep": trim} if isinstance(trim, list) else trim, total)
            src = int(cuts.source_of(cuts.length(segs) / 3, segs))  # one third into the edited video
            if not analysis.covers(src):
                return None  # (a frame the analysis has not seen: nothing to show it redacted with)
            cap.set(cv2.CAP_PROP_POS_FRAMES, src)
            ok, img = cap.read()
        finally:
            cap.release()
        if not ok or img is None:
            return None
        h, w = img.shape[:2]
        k = min(1.0, 960 / max(h, w))
        scene = render.Scene(s, analysis=analysis, edits=edits, crop=crop if crops.is_set(crop) else None)
        picture = render.render(img, scene, index=src, scale=k).picture
    h, w = picture.shape[:2]
    f = max(tw / w, th / h)
    small = cv2.resize(picture, (max(tw, round(w * f)), max(th, round(h * f))), interpolation=cv2.INTER_AREA)
    h, w = small.shape[:2]
    return np.ascontiguousarray(small[(h - th) // 2 : (h - th) // 2 + th, (w - tw) // 2 : (w - tw) // 2 + tw])


def removed_summary(found):
    """What the receipt lists: location / camera / date (or "No ... data"), and anything else."""
    found = set(found or [])
    return {
        "location": bool(found & LOCATION),
        "camera": bool(found & CAMERA),
        "date": bool(found & DATES),
        "other": sorted(found - LOCATION - CAMERA - DATES),
    }


def human_size(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024


def run_leak_check(row, report, s, progress, stop):
    """Search the saved file for faces still visible (core.leak_check), knowing where faces were hidden and which
    ones the user chose to show."""
    from engine import crop as crops

    crop = row.get("crop") if crops.is_set(row.get("crop")) else None
    if row["kind"] == "photos":
        off = (row.get("override") or {}).get("off", [])
        photo_shown = [core.as_cover(b) for b in off]
        photo_hidden = report.get("hidden", [])
        if crop:  # (the saved photo is the cropped picture)
            w, h = report.get("size", (0, 0))
            photo_hidden = [crops.cover_in_crop(c, crop, None, w, h) for c in photo_hidden]
            photo_shown = [crops.cover_in_crop(c, crop, None, w, h) for c in photo_shown]
        return core.leak_check(report["path"], photo_hidden, photo_shown, s.coverage, progress, stop)
    analysis = report.get("analysis")
    edits = row.get("edits") or {}
    if analysis is None:
        return core.leak_check(report["path"], None, None, s.coverage, progress, stop)

    keep = row.get("trim")
    if keep:  # (trimmed: saved frame i is a kept source frame)
        from engine.edit import source_of

        def src(i: int) -> int:
            return int(source_of(i, keep))
    else:

        def src(i: int) -> int:
            return i

    def into_crop(covers, i):
        if not crop:
            return covers
        w, h = analysis.size
        return [crops.cover_in_crop(c, crop, i, w, h) for c in covers]

    def hidden(i):
        # faces and the areas drawn by hand: both count as hidden places
        i = src(i)
        w, h = analysis.size
        return into_crop(
            [core.cover_box(p) for p in core.hidden_boxes(analysis, i, s, edits)]
            + core.area_covers(edits.get("areas"), w, h, i),
            i,
        )

    peaks = core.group_peaks(analysis, edits)

    def shown(i):
        # Only faces the user switched off by hand count as shown on purpose
        i = src(i)
        out = []
        for p in analysis.boxes_at(i):
            chosen = any(first <= i <= last and not value for first, last, value in edits.get(p.id, []))
            if chosen and not core.track_blurred(p.id, i, peaks[p.id], s, edits):
                out.append(core.cover_box(p))
        return into_crop(out, i)

    return core.leak_check(report["path"], hidden, shown, s.coverage, progress, stop)


def remove_saved(saved) -> None:
    """Removes the file this export saved but never finished checking, and its caption files (.srt / .vtt, written
    next to it before the speech check): nothing named like a normal result stays behind a "not saved" receipt.
    Only these exact names (saved_path gave the video a name no other result has)."""
    if saved is None:
        return
    for path in (Path(saved), Path(saved).with_suffix(".srt"), Path(saved).with_suffix(".vtt")):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


class QueueModel(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.rows = []

    def rowCount(self, parent=QModelIndex()):  # noqa: B008  (Qt's usual "no parent" index, never changed)
        return 0 if parent.isValid() else len(self.rows)

    def roleNames(self):
        return {Qt.ItemDataRole.UserRole + i: QByteArray(name.encode()) for i, name in enumerate(ROLES)}

    def data(self, index, role):
        if not index.isValid() or not 0 <= index.row() < len(self.rows):
            return None
        name = ROLES[role - Qt.ItemDataRole.UserRole] if role >= Qt.ItemDataRole.UserRole else None
        return self.rows[index.row()].get(name) if name else None

    def add(self, row):
        self.beginInsertRows(QModelIndex(), len(self.rows), len(self.rows))
        self.rows.append(row)
        self.endInsertRows()

    def remove(self, i):
        self.beginRemoveRows(QModelIndex(), i, i)
        del self.rows[i]
        self.endRemoveRows()

    def changed(self, row, *names):
        i = self.rows.index(row) if row in self.rows else -1
        if i < 0:
            return
        roles = [Qt.ItemDataRole.UserRole + ROLES.index(n) for n in names] if names else []
        self.dataChanged.emit(self.index(i), self.index(i), roles)


class ExportQueue(QObject):
    stateChanged = Signal()
    selectedChanged = Signal()
    finished = Signal(int, int, float)  # files saved, files that failed, seconds the run took

    running = qprop(bool, "running", "stateChanged", False, readonly=True)
    paused = qprop(bool, "paused", "stateChanged", False, readonly=True)
    selectedIndex = qprop(int, "selectedIndex", "selectedChanged", -1, readonly=True)

    def __init__(self, studio, thumbs):
        super().__init__()
        self.studio = studio
        self.thumbs = thumbs
        self._model = QueueModel()
        self._running = False
        self._paused = False
        self._selectedIndex = -1
        self.current: tuple[dict[str, Any], PauseStop] | None = None  # (row, PauseStop) while exporting
        self.next_id = 1
        self.wake = threading.Event()
        self.alive = True
        self.detector = None
        self.analyzer = None  # studio/analyzer.py (set by the App): videos are analyzed as soon as they are added
        threading.Thread(target=self._worker, daemon=True, name="export").start()

    # ----- for QML -----
    @Property(QObject, constant=True)
    def model(self):
        return self._model

    @Property(int, notify=stateChanged)
    def total(self):
        return sum(1 for r in self._model.rows if r["status"] != "cancelled")

    @Property(int, notify=stateChanged)
    def doneCount(self):
        return sum(1 for r in self._model.rows if r["status"] == "done")

    @Property(int, notify=stateChanged)
    def pending(self):
        return sum(1 for r in self._model.rows if r["status"] in ("waiting", "exporting", "paused"))

    @Property("QVariant", notify=selectedChanged)  # pyright: ignore[reportArgumentType]  (PySide6 takes the type name)
    def selected(self):
        i = self._selectedIndex
        if not 0 <= i < len(self._model.rows):
            return None
        r = self._model.rows[i]
        return {k: r.get(k) for k in ROLES}

    def _touch(self, row, *names):
        self._model.changed(row, *names)
        self.stateChanged.emit()
        if (
            self._selectedIndex >= 0
            and self._selectedIndex < len(self._model.rows)
            and self._model.rows[self._selectedIndex] is row
        ):
            self.selectedChanged.emit()

    # ----- adding -----
    @Slot(list)
    def addFiles(self, files, clean=False):
        s_dict = default_settings(self.studio.prefs)
        added = 0
        from .messages import why_not

        for f in files:
            path = Path(QUrl(f).toLocalFile()) if isinstance(f, str) and f.startswith("file:") else Path(f)
            if path.is_dir():
                self.addFiles([str(p) for p in sorted(path.iterdir()) if paths.kind_of(p)], clean)
                continue
            kind = paths.kind_of(path)
            problem = why_not(path)
            if kind is None or problem:
                if problem:
                    self.studio.say(problem)
                continue
            self.addJob(
                {
                    "path": str(path),
                    "kind": kind,
                    "settings": to_core(s_dict, self.studio.prefs),
                    "override": None,
                    "edits": None,
                    "analysis": None,
                    "clean": clean,
                },
                select=added == 0,
            )
            added += 1
        if added:
            self.studio.go("queue")

    @Slot(list, bool)
    def addFilesWith(self, files, clean):
        self.addFiles(files, clean)

    def addJob(self, job, select=False):
        row = dict(job)
        row.update(
            jobId=self.next_id,
            name=Path(job["path"]).name,
            status="waiting",
            progress=0.0,
            thumb="",
            settingsLine=settings_line(job["settings"], job["clean"]),
            receipt=None,
            stage="",
            faces=0,
        )
        self.next_id += 1
        self._model.add(row)
        self._analyze(row)
        if select:
            self.select(len(self._model.rows) - 1)
        self.stateChanged.emit()
        background(self._thumb_for, row, name="thumb")
        self.wake.set()

    # ----- videos: analyzed first, in order, while waiting (the same Analyzer as the ANALYZE screen) -----
    def _analyze(self, row):
        if row["kind"] != "videos" or row["clean"] or row.get("analysis") is not None or self.analyzer is None:
            return
        row["stage"] = "analyzing"
        row["analysis_done"] = threading.Event()
        self.analyzer.start(
            f"row{row['jobId']}", row["path"], row["settings"], 0, lambda job, a: self._analyzed(row, a)
        )

    def on_job(self, key):
        if not key.startswith("row"):
            return
        row = next((r for r in self._model.rows if f"row{r['jobId']}" == key), None)
        job = self.analyzer.job(key) if self.analyzer is not None else None
        if row is None or job is None or row["status"] != "waiting":
            return
        row["progress"], row["faces"] = float(job.progress), int(job.faces)
        self._touch(row, "progress", "faces")

    def _analyzed(self, row, analysis):
        row["analysis"] = analysis  # None: stopped or failed; the export then analyzes it itself
        row["stage"] = "analyzed" if analysis is not None else ""
        if row["status"] == "waiting":
            row["progress"] = 0.0
        if analysis is not None:
            row["faces"] = len(analysis.listed(row["settings"].follow_score))
        if row.get("analysis_done") is not None:
            row["analysis_done"].set()
        self._touch(row, "stage", "progress", "faces")
        if analysis is not None and not row["clean"]:
            background(self._thumb_for, row, name="thumb")  # the picture now shows the analysed faces, areas and cuts

    def _thumb_for(self, row):
        try:
            if row["clean"]:
                thumb = None  # nothing is hidden: no picture (it would show the original)
            else:
                thumb = redacted_thumb(
                    row["path"],
                    row["kind"],
                    row["settings"],
                    row.get("override"),
                    crop=row.get("crop"),
                    analysis=row.get("analysis"),
                    edits=row.get("edits"),
                    trim=row.get("trim"),
                )  # (its own detector: the export's is used on another thread)
        except Exception:
            thumb = None  # (no picture; the export makes one of the saved result)
        if thumb is not None:
            key = f"queue{row['jobId']}"
            self.thumbs.put(key, thumb)

            def show() -> None:
                # a new URL each time, so QML loads the new picture (the thumbnail can be made more than once)
                row["thumb_n"] = int(row.get("thumb_n", 0)) + 1
                row["thumb"] = f"image://thumbs/{key}?v=t{row['thumb_n']}"
                self._touch(row, "thumb")

            on_ui(show)

    # ----- control -----
    def taskbar(self):
        """(state, fraction) for the taskbar button: none / normal / paused / error, and how far the run is."""
        rows = [r for r in self._model.rows if r["status"] != "cancelled"]
        if not rows or (not self._running and not any(r["status"] in ("exporting", "paused") for r in rows)):
            return "none", 0.0
        fraction = sum(
            1.0 if r["status"] in ("done", "failed") else float(r.get("progress") or 0.0) for r in rows
        ) / len(rows)
        if self._paused:
            return "paused", fraction
        if any(r["status"] == "failed" for r in rows):
            return "error", fraction
        return "normal", fraction

    @Slot()
    def start(self):
        import time as _time

        if not self._running:
            self.started_at = _time.monotonic()
        setp(self, "running", True, self.stateChanged)
        if self._paused:
            self.resume()
        self.wake.set()

    @Slot()
    def pause(self):
        setp(self, "paused", True, self.stateChanged)
        if self.current is not None:
            row, stop = self.current
            stop.pause()
            row["status"] = "paused"
            self._touch(row, "status")

    @Slot()
    def resume(self):
        setp(self, "paused", False, self.stateChanged)
        if self.current is not None:
            row, stop = self.current
            stop.resume()
            row["status"] = "exporting"
            self._touch(row, "status")
        self.wake.set()

    @Slot()
    def toggleRunning(self):
        if not self._running or self._paused:
            self.start()
        else:
            self.pause()

    @Slot(int)
    def cancel(self, i):
        if not 0 <= i < len(self._model.rows):
            return
        row = self._model.rows[i]
        if self.analyzer is not None:
            self.analyzer.cancel(f"row{row['jobId']}")
        if self.current is not None and self.current[0] is row:
            self.current[1].cancel()
        elif row["status"] in ("waiting", "paused"):
            row["status"] = "cancelled"
            self._touch(row, "status")

    @Slot(int)
    def remove(self, i):
        if not 0 <= i < len(self._model.rows):
            return
        row = self._model.rows[i]
        if row["status"] in ("exporting", "paused") and self.current is not None and self.current[0] is row:
            return
        if self.analyzer is not None:
            self.analyzer.cancel(f"row{row['jobId']}")
        self.thumbs.drop(f"queue{row['jobId']}")
        self._model.remove(i)
        if self._selectedIndex >= len(self._model.rows):
            self.select(len(self._model.rows) - 1)
        else:
            self.selectedChanged.emit()
        self.stateChanged.emit()

    @Slot()
    def clearFinished(self):
        for i in reversed(range(len(self._model.rows))):
            if self._model.rows[i]["status"] in ("done", "cancelled", "failed"):
                self.remove(i)

    @Slot(int)
    def select(self, i):
        setp(self, "selectedIndex", i, self.selectedChanged)
        self.selectedChanged.emit()

    @Slot(int)
    def showInFolder(self, i):
        r = self._row(i)
        if r and r.get("receipt") and r["receipt"].get("outPath"):
            self.studio.showInFolder(r["receipt"]["outPath"])

    @Slot(int)
    def openResult(self, i):
        r = self._row(i)
        if r and r.get("receipt") and r["receipt"].get("outPath"):
            self.studio.openFile(r["receipt"]["outPath"])

    def _row(self, i):
        return self._model.rows[i] if 0 <= i < len(self._model.rows) else None

    def shutdown(self):
        self.alive = False
        if self.current is not None:
            self.current[1].cancel()
        self.wake.set()

    # ----- the worker -----
    def _next(self):
        if not self._running or self._paused:
            return None
        return next((r for r in self._model.rows if r["status"] == "waiting"), None)

    def _worker(self):
        while self.alive:
            self.wake.wait(0.5)
            self.wake.clear()
            while self.alive:
                box = {}
                done = threading.Event()

                def pick(box=box, done=done):  # runs on the interface thread; this loop waits for it
                    box["row"] = self._next()
                    if box["row"] is not None:
                        box["row"]["status"] = "exporting"
                        stop = PauseStop()
                        self.current = (box["row"], stop)
                        box["stop"] = stop
                        self._touch(box["row"], "status")
                    done.set()

                on_ui(pick)
                while not done.wait(0.5):  # (a timeout, so the worker still ends when the app closes)
                    if not self.alive:
                        break
                row = box.get("row")
                if row is None:
                    on_ui(self._maybe_finished)
                    break
                self._export(row, box["stop"])

    def _maybe_finished(self):
        if self._running and not self._paused and self.pending == 0 and not self._model.rows:
            setp(self, "running", False, self.stateChanged)  # every row was removed: nothing is left running
        elif self._running and not self._paused and self.pending == 0:
            import time as _time

            setp(self, "running", False, self.stateChanged)
            done = self.doneCount
            failed = sum(1 for r in self._model.rows if r["status"] == "failed")
            self.finished.emit(done, failed, _time.monotonic() - getattr(self, "started_at", _time.monotonic()))
            self.studio.say(
                tr("Export queue finished: 1 file saved.")
                if done == 1
                else tr("Export queue finished: {count} files saved.", count=done)
            )

    def _export(self, row, stop):
        path = Path(row["path"])
        s = row["settings"]
        kind = row["kind"]
        out_dir = paths.FOLDERS[kind][1]
        out_dir.mkdir(parents=True, exist_ok=True)
        log_lines = []
        log = log_lines.append
        progress = Throttle(lambda f: on_ui(lambda: self._progress(row, f)))
        report = {}
        result = None
        error = None
        captions_job = None
        leak_on = bool(self.studio.prefs.get("leak_check", True))
        started = time.time() - 1
        try:
            before = os.stat(path)
            found = core.metadata_found(path) if kind == "photos" else core.video_metadata_found(path)
            progress(0.02)
            if row["clean"]:
                out_path = core.saved_path(out_dir, s, kind == "videos", path.suffix)
                if kind == "photos":
                    core.clean_photo(path, out_path)
                    report = {"path": out_path, "faces": 0}
                elif core.clean_video(path, out_path, log):
                    report = {"path": out_path, "faces": 0}
                elif core.find_ffmpeg() is None:
                    error = tr(
                        "Videos need ffmpeg.exe to be cleaned, and it is missing. Put ffmpeg.exe in the same "
                        "folder as RedactStudio.exe (or install RedactStudio again), then try again."
                    )
                else:
                    error = tr("This video could not be cleaned. It may be damaged. Your original is unchanged.")
            elif kind == "photos":
                if self.detector is None:
                    self.detector = core.make_detector(s)
                self.detector.setScoreThreshold(min(s.score, s.follow_score))
                count = core.process_image(path, out_dir, self.detector, s, row.get("override"), log, report,
                                           crop=row.get("crop"))  # fmt: skip
                if count is None:
                    error = "This photo couldn't be read: it may be damaged. Your original is unchanged."
            else:
                done = row.get("analysis_done")
                while done is not None and not done.wait(0.2):  # still being analyzed: that analysis is used
                    if stop.is_set():
                        break
                if stop.cancelled():  # cancelled while it waited for its analysis: no sound, captions or encode
                    result = "cancelled"
                else:
                    share = 0.8 if leak_on else 1.0
                    captions_job = None
                    extras = None
                    if row.get("captions"):  # captions, speech redaction: see studio/captions_export.py
                        from .captions_export import CaptionExport

                        captions_job = CaptionExport(row["captions"], path, row.get("trim"), row.get("fps") or 30.0)
                        extras = captions_job.extras(row["captions"]["options"].get("container", ".mp4"))
                    if stop.cancelled():  # cancelled while the captions were made: no encode
                        result = "cancelled"
                    else:
                        if row.get("trim") or row.get("crop"):  # trim / split, crop (engine/edit.py, engine/crop.py)
                            from engine.video_io import ExportExtras

                            extras = extras or ExportExtras()
                            extras.keep = row.get("trim")
                            extras.crop = row.get("crop")
                        finished = core.process_video(
                            path,
                            out_dir,
                            s,
                            log,
                            lambda f: progress(f * share),
                            stop,
                            row.get("analysis"),
                            row.get("edits"),
                            report,
                            extras,
                        )
                        if not finished:
                            result = "cancelled"
                        elif "path" not in report:
                            error = (
                                "This video couldn't be played or saved: it may be damaged, or the Output folder "
                                "can't be written to. Your original is unchanged."
                            )
            if result is None and error is None:
                progress(0.98)
                after = os.stat(path)
                passed, findings = core.check_saved(report["path"])
                leak = None
                if leak_on and not row["clean"]:
                    leak = run_leak_check(row, report, s, lambda f: progress(0.8 + f * 0.18), stop)
                    if leak is None:
                        result = "cancelled"
                    elif core.serious_leaks(leak) or leak["error"]:
                        passed = False
                        findings = findings + [core.describe_leaks(leak)]
                out = Path(report["path"])
                receipt = {
                    "faces": int(report.get("faces", 0)),
                    "removed": removed_summary(found),
                    "metadataChecked": found is not None,
                    "originalUnchanged": (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns),
                    "outName": out.name,
                    "outPath": str(out),
                    "size": human_size(out.stat().st_size),
                    "checkPassed": passed,
                    "findings": findings,
                    "clean": row["clean"],
                    "notes": [line.strip() for line in log_lines if "without" in line or "couldn't" in line.lower()],
                    "leakCheck": core.describe_leaks(leak) if leak is not None else "",
                    "leakOk": leak is not None and not core.serious_leaks(leak) and not leak["error"],
                }
                if report.get("left_out"):  # (engine/video_io.py: frames the analysis did not reach are not saved)
                    receipt["notes"].append(
                        tr("The end of this video was not analyzed, so it was left out of the saved copy.")
                    )
                if result != "cancelled" and kind == "videos" and not row["clean"] and captions_job is not None:
                    captions_job.finish(out, receipt)
                    passed = receipt["checkPassed"]
                if result != "cancelled":
                    result = ("done", receipt)
        except Exception:
            error = (
                "Something went wrong while saving this file, so it was not saved. Your original is unchanged. "
                "Try again; if it happens again, try a copy of the file saved by another app."
            )
            # Nothing half-written stays behind: the temporary video of this export, if any
            for leftover in out_dir.glob(core.TEMP_PREFIX + "*"):
                try:
                    if leftover.stat().st_mtime >= started:
                        leftover.unlink()
                except OSError:
                    pass
            # The file this export saved (report["path"]: set only once it has its final name) was never checked:
            # it is removed too (as on a cancel), so the receipt's "not saved" is true. Only that exact file: the
            # Output folder can hold other new results (the workspace saves there too)
            remove_saved(report.get("path"))
        finally:
            # The caption export's temporary folder (sound.wav, subtitles): already removed by finish() on success;
            # otherwise (cancelled, failed) removed here. Safe to call twice.
            if captions_job is not None:
                captions_job.discard()

        def finish():
            if self.current is not None and self.current[0] is row:
                self.current = None
            # A result that is done (saved AND checked) stays done: a cancel that arrives after that is too late
            is_done = isinstance(result, tuple)
            if not is_done and (result == "cancelled" or stop.cancelled()):
                row["status"] = "cancelled"
                row["progress"] = 0.0
                remove_saved(report.get("path"))  # a file saved before the cancel (its check not finished) is not kept
            elif error:
                row["status"] = "failed"
                row["receipt"] = {"error": error, "checkPassed": False, "findings": [error]}
            else:
                row["status"], row["receipt"] = cast(tuple[str, dict[str, Any]], result)
                row["progress"] = 1.0
                receipt = row["receipt"]
                if not receipt["checkPassed"]:
                    row["status"] = "failed"
                if not row["clean"]:
                    background(self._done_thumb, row, receipt["outPath"], kind, name="thumb")
            self._touch(row, "status", "progress", "receipt")
            self.wake.set()

        on_ui(finish)

    def _done_thumb(self, row, out_path, kind):
        """After saving, the thumbnail is the SAVED (hidden) result itself."""
        try:
            thumb = make_thumb(out_path, kind, (160, 100))
        except Exception:
            thumb = None
        if thumb is not None:
            key = f"queue{row['jobId']}"
            self.thumbs.put(key, thumb)
            on_ui(lambda: (row.update(thumb=f"image://thumbs/{key}?v=2"), self._touch(row, "thumb")))

    def _progress(self, row, f):
        if row["status"] in ("exporting", "paused"):
            row["progress"] = float(min(max(f, 0.0), 1.0))
            self._touch(row, "progress")
