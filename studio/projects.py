"""Projects (QML: `projects`): save and open .redact files (engine/project.py is the model, engine/vault.py encrypts
it), find a video that moved by its fingerprint, recent projects, autosave and crash recovery.

Autosave: a change (any History step) asks for an autosave after the interval (Settings, 30 s); important actions
(an analysis finished, an export started) ask for it at once. Each open file with changes gets ONE recovery file in
the Recovery folder (next to settings.json):
  - a saved project's file is encrypted with the project's own key (restoring it asks for its password);
  - unsaved work is encrypted with a random key the operating system protects for this user only (DPAPI on Windows,
    the Keychain on macOS: studio/platform).
Recovery files are deleted when the app closes normally, when a file is closed, after Restore / Discard, and when
older than RECOVERY_DAYS. Turning crash recovery off (Settings) deletes them and writes none. So a recovery file found
at start means the app did not close normally.

Nothing here is ever written unencrypted. A project file holds what History holds, the video's transcript included
(captions, when made); all of it is encrypted with the rest by engine/vault.py. It holds no frames, thumbnails or face
"looks"."""

from __future__ import annotations

import secrets
import threading
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QTimer, QUrl, Signal, Slot

import version
from engine import project, vault

from . import paths
from .i18n import tr
from .jobs import background, on_ui
from .platform import current as os_layer
from .qtutil import qprop, setp

RECENT_MAX = 8
AUTOSAVE_SECONDS = 30
AUTOSAVE_CHOICES = (15, 30, 60, 120, 300)
RECOVERY_DAYS = 7
RECOVERY_SUFFIX = ".rsrec"
MIN_PASSWORD = 8


def recovery_dir() -> Path:
    return paths.SETTINGS_DIR / "Recovery"


def local(url) -> str:
    if isinstance(url, QUrl):
        return url.toLocalFile()
    text = str(url)
    return QUrl(text).toLocalFile() if text.startswith("file:") else text


class _Unpacked:
    """An analysis not packed yet (Projects._model takes it on the interface thread; the worker packs it)."""

    def __init__(self, analysis):
        self.analysis = analysis


class Projects(QObject):
    changed = Signal()
    passwordWanted = Signal(str, str, str)  # mode ("new", "open", "restore"), the name shown, a message (or "")
    relinkWanted = Signal(str)  # the media's file name
    recoveryFound = Signal(int)  # how many files' work can be restored
    busyChanged = Signal()

    recent = qprop("QVariantList", "recent", "changed", [], readonly=True)  # [{name, index}]: names only
    busy = qprop(bool, "busy", "busyChanged", False, readonly=True)

    def __init__(self, studio, workspace):
        super().__init__()
        self.studio = studio
        self.ws = workspace
        self._recent = []
        self._busy = False
        self.os_key = None  # the key of this session's recovery files of unsaved work (memory only)
        self.mine = set()  # recovery files written by this run
        self.found = []  # recovery files from a run that did not close normally
        self.pending_open: tuple[Any, Any] | None = None  # (project path, model, key) waiting for "Find the video"
        self.restoring = None  # the recovery file waiting for its project's password
        self.lock = threading.RLock()  # (re-entrant: the helpers that change the key counts run under it too)
        self.pack_lock = threading.Lock()  # (an analysis is packed once, even with two saves at once)
        self.writing = 0  # autosaves being written right now
        self._shutting_down = False  # set by shutdown(): no recovery file is written after it (read under the lock)
        self._recovery_enabled = self.recovery_on()  # set by setRecovery (read under the lock by the autosave thread)
        self.key_refs: dict[bytes, int] = {}  # session key blob -> its live uses (recovery files, open unsaved files)
        self.file_blobs: dict[Path, bytes | None] = {}  # recovery file -> the key blob it uses (None: a password key)
        self.inflight: dict[object, bytes] = {}  # autosaves being written -> the session key blob each one uses
        self.recovering = False  # a recovery file's media is being looked for ("Find the video")
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.autosave_now)
        self.save_target = None
        self._publish_recent()

    # ---------- settings ----------
    def recovery_on(self):
        return self.studio.prefs.get("recovery", True) is not False

    def interval(self):
        value = self.studio.prefs.get("autosave_seconds", AUTOSAVE_SECONDS)
        return value if value in AUTOSAVE_CHOICES else AUTOSAVE_SECONDS

    @Slot(bool)
    def setRecovery(self, on):
        self.studio.setPref("recovery", bool(on))
        with self.lock:  # (an autosave being written now finishes first; one that has not started writes nothing)
            self._recovery_enabled = bool(on)
            if not on:
                self.timer.stop()
                for path in list(recovery_dir().glob("*" + RECOVERY_SUFFIX)):
                    self._delete(path)
                self._drop_all_holds()
                self.found = []
        self.changed.emit()

    @Slot(int)
    def setInterval(self, seconds):
        if seconds in AUTOSAVE_CHOICES:
            self.studio.setPref("autosave_seconds", int(seconds))
            if self.timer.isActive():
                self.timer.start(seconds * 1000)

    @Slot(result=str)
    def recoveryPlace(self):
        return str(recovery_dir())

    # ---------- the file on screen ----------
    def _doc(self):
        d = self.ws.doc
        return d if d is not None and d.loaded else None

    @Slot(result=bool)
    def hasProject(self):
        d = self._doc()
        return d is not None and getattr(d, "project", None) is not None

    @Slot(result=str)
    def suggestedName(self):
        d = self._doc()
        return (d.path.stem if d else tr("Project")) + vault.SUFFIX

    @Slot(result=str)
    def folderUrl(self):
        from . import remember

        folder = remember.last_folder("projects") or paths.documents_folder()
        return QUrl.fromLocalFile(str(folder)).toString()

    def _set_busy(self, on):
        setp(self, "busy", bool(on), self.busyChanged)

    # ---------- the model of a file ----------
    def _model(self, d, sha256: str):
        """The project model of one open file, copied on the interface thread: the background thread gets this
        model and nothing else from the open file. The media's SHA-256 is not worked out here ("" = filled in on the
        background thread by _fingerprint), so the interface thread never reads the whole file. The model holds what
        History holds, the transcript included (cap); vault.write encrypts all of it, never a plain copy."""
        source = project.source_info(
            d.path,
            d.kind,
            *d.size,
            d.fps if d.video else 0.0,  # pyright: ignore[reportCallIssue] *d.size is a (width, height) pair
            d.total if d.video else 0,  # pyright: ignore[reportCallIssue] *d.size is a (width, height) pair
            sha256=sha256,
        )
        snap = self.ws._snapshot(d)
        model = project.make(
            source,
            snap["s"],
            snap["choices"],
            snap["cap"],
            faces=None if d.video else d.faces,
            analysis=None,
            names=d.persons,
            app=version.VERSION,
        )
        model["edit"]["trim"], model["edit"]["crop"] = snap["trim"], snap["crop"]
        # The analysis of the same moment as the face choices, taken here; packed on the worker (_pack: seconds for
        # a long video). An Analysis is never changed after analyze_video ends, so the worker can read it safely
        model["analysis"] = _Unpacked(d.analysis if d.video else None)
        return model

    def _pack(self, d, model):
        """(Background threads) The model's analysis packed. Kept per analysis: packed once, whoever asks first."""
        part = model.get("analysis")
        if not isinstance(part, _Unpacked):
            return
        a = part.analysis
        if a is None:
            model["analysis"] = None
            return
        with self.pack_lock:
            cached = getattr(d, "packed_analysis", None)
            if cached is None or cached[0] is not a:
                cached = (a, project.pack_analysis(a))
                d.packed_analysis = cached
        model["analysis"] = cached[1]

    def _fingerprint(self, d):
        """The media's SHA-256, worked out once per open file (background threads only)."""
        sha = getattr(d, "sha256", None)
        if sha is None:
            sha = project.fingerprint(d.path)
            d.sha256 = sha
        return sha

    # ---------- Save project / Save project as ----------
    @Slot()
    def save(self):
        """Ctrl S: a saved project is saved again with its own key; QML asks for a name and a password first
        otherwise (saveAs)."""
        d = self._doc()
        if d is None or getattr(d, "project", None) is None:
            return
        self._write_project(d, d.project["path"], d.project["key"], None)

    @Slot("QVariant", str)
    def saveAs(self, url, password):
        d = self._doc()
        target = local(url)
        if d is None or not target:
            return
        if len(password) < MIN_PASSWORD:
            self.passwordWanted.emit("new", Path(target).stem, tr("Use at least 8 characters."))
            self.save_target = target
            return
        if not target.lower().endswith(vault.SUFFIX):
            target += vault.SUFFIX
        from . import remember

        remember.save_folder("projects", target)
        self._write_project(d, Path(target), None, password)

    @Slot("QVariant")
    def chooseTarget(self, url):
        """Save project as: the place is chosen; now the password (QML shows the dialog)."""
        self.save_target = local(url)
        if self.save_target:
            self.passwordWanted.emit("new", Path(self.save_target).stem, "")

    @Slot(str)
    def passwordGiven(self, password):
        """The password dialog's answer, for whatever asked for it."""
        if self.save_target is not None:
            target, self.save_target = self.save_target, None
            self.saveAs(target, password)
        elif self.restoring is not None:
            self._restore_one(self.restoring, password)
        elif getattr(self, "open_target", None) is not None:
            target, self.open_target = self.open_target, None
            self.open(target, password)

    @Slot()
    def passwordCancelled(self):
        self.save_target = None
        self.open_target = None
        if self.restoring is not None:
            if self.found and self.found[0] == self.restoring:
                self.found.pop(0)  # (skipped, not deleted: offered again at the next start; never asked twice now)
            self.restoring = None
            self._restore_next()

    def _write_project(self, d, target, key, password):
        model = self._model(d, getattr(d, "sha256", None) or "")
        self._set_busy(True)

        outcome: dict[str, Any] = {"error": None, "key": None}  # set by work (background), read by done (interface)

        def done() -> None:
            self._set_busy(False)
            if outcome["error"]:
                self.studio.say(outcome["error"])
                return
            d.project = {"path": Path(target), "key": outcome["key"]}
            with self.lock:  # saved with its own key now: the session key is no longer this file's
                self._drop_doc_hold(d)
            self._add_recent(target)
            self.studio.say(tr("Project saved: {name}", name=Path(target).stem))
            self.changed.emit()
            # The recovery copy must use the project's key now, and hold this state: the next autosave writes it
            # (an older write still in flight is skipped by its sequence number)
            d.autosave_due = True
            self.autosave_now()

        def work() -> None:
            try:
                model["source"]["sha256"] = self._fingerprint(d)
                self._pack(d, model)
                k = key or vault.password_key(password)
                vault.write(target, model, k)
                outcome["key"] = k
            except OSError:
                outcome["error"] = tr("The project couldn't be saved there. Choose another folder.")
            except vault.VaultError as e:
                outcome["error"] = (
                    tr("This project is too big to save. Make a project for a shorter part of the video.")
                    if e.kind == "toobig"
                    else tr("The project couldn't be saved. Try again.")
                )
            except Exception:  # any other failure must still end the save (busy is cleared on the interface thread)
                outcome["error"] = tr("The project couldn't be saved. Try again.")
            finally:
                on_ui(done)

        background(work, name="project-save")

    # ---------- Open project ----------
    @Slot("QVariant")
    def askOpen(self, url):
        """A project file was chosen: ask for its password."""
        self.open_target = local(url)
        if self.open_target:
            self.passwordWanted.emit("open", Path(self.open_target).stem, "")

    @Slot("QVariant", str)
    def open(self, url, password):
        path = Path(local(url))
        self._set_busy(True)

        def work():
            try:
                data, key = vault.read(path, password)
                model = project.unpack(data)
                error = None
            except vault.VaultError as e:
                model, key, error = None, None, e.kind
            except project.ProjectError as e:
                model, key, error = None, None, e.kind
            except OSError:
                model, key, error = None, None, "missing"
            on_ui(lambda: self._opened(path, model, key, error, password))

        background(work, name="project-open")

    def _opened(self, path, model, key, error, password):
        self._set_busy(False)
        if error == "password":
            self.open_target = str(path)
            self.passwordWanted.emit("open", path.stem, tr("That password is not right. Try again."))
            return
        if error is not None:
            self.studio.say(
                {
                    "newer": tr("This project was made by a newer RedactStudio. Update RedactStudio, then open it."),
                    "missing": tr("That project file can't be found. It may have been moved or deleted."),
                    "notproject": tr("That file is not a RedactStudio project."),
                }.get(error, tr("That project can't be opened: the file is damaged."))
            )
            return
        self._add_recent(path)
        self._with_media(model, lambda media: self._show(model, media, path, key, tr("Opened project")), path)

    def _with_media(self, model, then, project_path=None):
        """The media of a model: where it was, else a file next to the project with the same fingerprint, else the
        user finds it ("Find the video")."""
        src = model["source"]
        self._set_busy(True)

        def work():
            found = None
            places = [Path(src.get("path", ""))]
            if project_path is not None:
                places.append(Path(project_path).parent / src.get("name", ""))
            for p in places:
                try:
                    if p.is_file() and p.stat().st_size == src.get("bytes") and project.fingerprint(p) == src["sha256"]:
                        found = p
                        break
                except OSError:
                    pass

            def done():
                self._set_busy(False)
                if found is not None:
                    then(found)
                else:
                    self.pending_open = (model, then)
                    self.relinkWanted.emit(src.get("name", ""))

            on_ui(done)

        background(work, name="project-media")

    @Slot("QVariant")
    def relink(self, url):
        """ "Find the video": the chosen file must be the same media (the same fingerprint)."""
        if self.pending_open is None:
            return
        model, then = self.pending_open
        path = Path(local(url))
        self._set_busy(True)

        def work():
            try:
                same = project.fingerprint(path) == model["source"]["sha256"]
            except OSError:
                same = False

            def done():
                self._set_busy(False)
                if same:
                    self.pending_open = None
                    then(path)
                else:
                    self.studio.say(tr("That is not the same file. Choose the original the project was made from."))
                    self.relinkWanted.emit(model["source"].get("name", ""))

            on_ui(done)

        background(work, name="project-relink")

    @Slot()
    def relinkCancelled(self):
        self.pending_open = None
        if self.recovering:  # a recovery file's media was not found: the next file (this one stays, for 7 days)
            self.recovering = False
            self._restore_next()

    def _show(self, model, media, project_path, key, label):
        """Open the media with the model's edit (as a new open file)."""
        from engine.names import path_key

        from .captions_ctl import CapDoc
        from .workspace import Doc

        if any(x.key == path_key(media) for x in self.ws.docs_list):
            self.studio.say(tr("This file is already open. Close it first, then open the project."))
            return
        d = Doc(media, model["s"])
        d.set_choices(model["choices"])
        d.cap = CapDoc(**model["cap"]) if model["cap"] is not None else None
        if d.cap is not None and model.get("cap_on_sound_clock"):
            # A transcript from before schema 6: onto the picture's clock, or every mute would come early by the gap
            from engine import captions as cap_model
            from engine import speech

            gap = speech.sound_start(media)
            if gap is None:
                self.studio.say(
                    tr(
                        "The transcript of this project may be a little early. Make the captions again before you export."
                    )
                )
            else:
                cap_model.shift(d.cap.words, d.cap.captions, gap)
        d.trim, d.crop = model["trim"], model["crop"]
        d.persons = dict(model["names"])
        d.sha256 = model["source"]["sha256"]
        if d.video:
            d.analysis = model["analysis"]
        else:
            d.preset_faces = model["faces"]
        d.first_label = label
        d.project = {"path": Path(project_path), "key": key} if project_path is not None and key is not None else None
        self.ws.docs_list.append(d)
        self.ws._show_doc(d)
        self.ws.route()
        self.changed.emit()
        return d

    # ---------- recent projects: their names on screen; the paths stay in settings.json ----------
    def _add_recent(self, path):
        path = str(Path(path))
        items = [p for p in self.studio.prefs.get("recent_projects", []) if p != path]
        self.studio.setPref("recent_projects", ([path] + items)[:RECENT_MAX])
        self._publish_recent()

    def _publish_recent(self):
        items = [
            {"name": Path(p).stem, "index": i}
            for i, p in enumerate(self.studio.prefs.get("recent_projects", []) or [])
            if isinstance(p, str)
        ]
        setp(self, "recent", items, self.changed)

    @Slot(int)
    def openRecent(self, index):
        items = self.studio.prefs.get("recent_projects", []) or []
        if 0 <= index < len(items):
            if not Path(items[index]).is_file():
                self.studio.say(tr("That project file can't be found. It may have been moved or deleted."))
                self.studio.setPref("recent_projects", [p for p in items if p != items[index]])
                self._publish_recent()
                return
            self.askOpen(items[index])

    # ---------- autosave ----------
    def edited(self, now=False):
        """A change to the file on screen (a History step), or an important action (now)."""
        d = self._doc()
        if d is None or not self.recovery_on():
            return
        d.autosave_due = True
        if now:
            self.autosave_now()
        elif not self.timer.isActive():
            self.timer.start(self.interval() * 1000)

    @Slot()
    def autosave_now(self):
        self.timer.stop()
        if not self.recovery_on():
            return
        for d in list(self.ws.docs_list):
            if getattr(d, "autosave_due", False):
                if not d.loaded:
                    self.timer.start(1000)  # (a file still opening, e.g. just restored: soon)
                    continue
                d.autosave_due = False
                self._autosave(d)

    def _key_for(self, d):
        if getattr(d, "project", None) is not None:
            return d.project["key"]
        if self.os_key is None:
            try:
                self.os_key = vault.os_key(self._protect)
            except ValueError:
                return None  # this system can't protect a key: no recovery file for unsaved work
        return self.os_key

    @staticmethod
    def _protect(raw):
        blob = os_layer.protect_key(raw)
        if not blob:
            raise ValueError("no protection")
        return blob

    def _autosave(self, d):
        if self._shutting_down:  # never a new use of the key after shutdown
            return
        key = self._key_for(d)
        if key is None:
            return
        if getattr(d, "recovery", None) is None:
            d.recovery = recovery_dir() / (secrets.token_hex(8) + RECOVERY_SUFFIX)
        target = d.recovery
        # everything the background thread writes is copied here, on the interface thread
        model = self._model(d, getattr(d, "sha256", None) or "")
        saved_as = str(d.project["path"]) if getattr(d, "project", None) else None
        # Two autosaves of one file can run at once (the first still finding the fingerprint): an older one never
        # overwrites a newer one
        d.autosave_seq = getattr(d, "autosave_seq", 0) + 1
        seq = d.autosave_seq
        blob = self._blob_of(key)
        use = object()  # this write's own use of the key (see inflight)
        with self.lock:
            self._hold_doc(d, key)  # the open file uses the session key until it is saved or closed
            # This write's own use of the key, until it ends: a save or a close in the meantime drops the file's
            # hold, and the key must not be forgotten while this write can still make a file that needs it.
            # shutdown() ends every such use at once (this thread may never finish: it is a daemon).
            if blob is not None:
                self._retain(blob)
                self.inflight[use] = blob
            self.writing += 1

        def work():
            try:
                model["source"]["sha256"] = self._fingerprint(d)
                self._pack(d, model)
                with self.lock:
                    # the flags are read under the lock: no file is written after recovery was switched off, or
                    # after the app began to close
                    if (
                        self._shutting_down
                        or not self._recovery_enabled
                        or getattr(d, "closed", False)
                        or seq < getattr(d, "autosave_written", 0)
                    ):
                        return
                    recovery_dir().mkdir(parents=True, exist_ok=True)
                    vault.write(target, {"model": model, "project": saved_as, "at": int(time.time())}, key)
                    d.autosave_written = seq
                    self._count_file(target, self._blob_of(key))
                    self.mine.add(target)
            except OSError:
                pass  # (a full disk: the next autosave tries again)
            except vault.VaultError as e:  # "toobig": no recovery copy can hold this edit (never the crash window)
                if e.kind != "toobig":
                    raise
                self._delete(target)  # an older, smaller copy would bring back an older state without a word
                if not getattr(d, "too_big_said", False):
                    d.too_big_said = True
                    on_ui(
                        lambda: self.studio.say(
                            tr("This edit is too big for a recovery copy. Export it before you close the app.")
                        )
                    )
            finally:
                with self.lock:
                    self.writing -= 1
                    held = self.inflight.pop(use, None)  # (gone if shutdown() already ended this use)
                    if held is not None:
                        self._release(held)  # (after _count_file: a written file holds its own use by now)

        background(work, name="autosave")

    def closed(self, d):
        """A file was closed: its recovery file goes, and its use of the session key ends."""
        with self.lock:
            d.closed = True
            if getattr(d, "recovery", None) is not None:
                self._delete(d.recovery)
            self._drop_doc_hold(d)

    def shutdown(self):
        """A normal exit: nothing is written from now on, and every recovery file of this run is deleted."""
        self.timer.stop()
        with self.lock:
            self._shutting_down = True  # (an autosave checks it under this lock before writing: none writes now)
            for path in list(self.mine):
                self._delete(path)
            self._drop_all_holds()
            for held in list(self.inflight.values()):  # autosaves still finding a fingerprint never write now
                self._release(held)
            self.inflight.clear()

    # ---------- the session key: counted uses (a key is forgotten by the system only when nothing uses it) ----------
    @staticmethod
    def _blob_of(key) -> bytes | None:
        """The part of an OS key the system keeps (the Keychain name on macOS); None for a password key."""
        return key.head[3:] if key.kind == vault.OS else None

    def _retain(self, blob: bytes) -> None:
        with self.lock:
            self.key_refs[blob] = self.key_refs.get(blob, 0) + 1

    def _release(self, blob: bytes) -> None:
        with self.lock:
            if blob not in self.key_refs:
                return
            left = self.key_refs[blob] - 1
            if left > 0:
                self.key_refs[blob] = left
                return
            del self.key_refs[blob]
            if self.os_key is not None and self.os_key.head[3:] == blob:
                self.os_key = None  # (a new session key is made when one is needed again)
            os_layer.forget_key(blob)

    def _hold_doc(self, d, key) -> None:
        """An open unsaved file uses the session key from its first autosave until it is saved or closed."""
        with self.lock:
            blob = self._blob_of(key)
            if key is self.os_key and blob is not None and getattr(d, "key_blob", None) is None:
                d.key_blob = blob
                self._retain(blob)

    def _drop_doc_hold(self, d) -> None:
        with self.lock:
            blob = getattr(d, "key_blob", None)
            if blob is not None:
                d.key_blob = None
                self._release(blob)

    def _drop_all_holds(self) -> None:
        with self.lock:
            for d in list(self.ws.docs_list):
                self._drop_doc_hold(d)

    def _count_file(self, path: Path, blob: bytes | None) -> None:
        """The recovery file now uses blob (None: no session key)."""
        with self.lock:
            old = self.file_blobs.get(path)
            if path in self.file_blobs and old == blob:
                return
            self.file_blobs[path] = blob
            if blob is not None:
                self._retain(blob)
            if old is not None:
                self._release(old)

    def _track(self, path: Path) -> None:
        """Counts the key use of a recovery file once (read from the file when this run did not write it)."""
        with self.lock:
            if path in self.file_blobs:
                return
            blob = None
            try:
                data = vault.read_sealed(path)  # (at most the size cap: a crafted file is never read whole)
                if vault.kind_of(data) == vault.OS:
                    blob = vault._split(data)[1][3:]
            except (OSError, vault.VaultError):
                pass
            self._count_file(path, blob)

    def _delete(self, path):
        """Deletes a recovery file and its key use with it. If the file cannot be deleted, its use stays counted."""
        path = Path(path)
        with self.lock:
            self._track(path)
            try:
                path.unlink(missing_ok=True)
            except OSError:
                return
            self.mine.discard(path)
            blob = self.file_blobs.pop(path, None)
            if blob is not None:
                self._release(blob)

    # ---------- recovery at start ----------
    def scan(self):
        """At start: recovery files older than RECOVERY_DAYS are deleted; any others mean the last run did not close
        normally (recoveryFound)."""
        folder = recovery_dir()
        if not folder.is_dir():
            return 0
        files = sorted(folder.glob("*" + RECOVERY_SUFFIX), key=lambda p: p.stat().st_mtime)
        from engine.names import delete_leftovers

        delete_leftovers(folder)  # (half-written by a run that stopped while saving)
        with self.lock:
            if not self.recovery_on():
                for p in files:
                    self._delete(p)
                return 0
            now = time.time()
            self.found = []
            for p in files:
                self._track(p)  # (its key use is counted while the file is there)
                if now - p.stat().st_mtime > RECOVERY_DAYS * 86400:
                    self._delete(p)
                else:
                    self.found.append(p)
        if self.found:
            self.recoveryFound.emit(len(self.found))
        return len(self.found)

    @Slot()
    def discardRecovery(self):
        with self.lock:
            for p in self.found:
                self._delete(p)
        self.found = []

    @Slot()
    def restoreRecovery(self):
        self._restore_next()

    def _restore_next(self):
        if not self.found:
            return
        path = self.found[0]
        try:
            data = vault.read_sealed(path)
            needs_password = vault.kind_of(data) == vault.PASSWORD
        except (OSError, vault.VaultError):
            self.found.pop(0)
            self._delete(path)
            self._restore_next()
            return
        if needs_password:
            self.restoring = path
            self.passwordWanted.emit("restore", "", "")
        else:
            self._restore_one(path, None)

    def _restore_one(self, path, password):
        self._set_busy(True)

        def work():
            try:
                data, key = vault.read(path, password, os_layer.unprotect_key)
                model = project.unpack(data["model"])
                error = None
            except (vault.VaultError, project.ProjectError, KeyError, TypeError) as e:
                data, key, model, error = None, None, None, getattr(e, "kind", "damaged")
            except OSError:
                data, key, model, error = None, None, None, "damaged"
            on_ui(lambda: self._restored(path, data, key, model, error))

        background(work, name="restore")

    def _restored(self, path, data, key, model, error):
        self._set_busy(False)
        if error == "password":
            self.restoring = path
            self.passwordWanted.emit("restore", "", tr("That password is not right. Try again."))
            return
        self.restoring = None
        if self.found and self.found[0] == path:
            self.found.pop(0)
        if error is not None:
            self.studio.say(tr("Some of your last work could not be restored."))
            self._delete(path)
            self._restore_next()
            return
        saved_as = data.get("project")

        def show(media):
            self.recovering = False
            d = self._show(model, media, saved_as, key if saved_as else None, tr("Restored after a crash"))
            if d is not None:  # shown: its copy goes (if the file was not shown, its copy stays for next time)
                self._delete(path)
                d.autosave_due = True
                self.autosave_now()
            self._restore_next()

        self.recovering = True
        self._with_media(model, show, saved_as)
