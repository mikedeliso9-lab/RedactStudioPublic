"""One RedactStudio at a time. A second start (for example Explorer's "Open with") hands its files to the window that is
already open and exits. The channel is a local named pipe for this Windows user only (QLocalServer with
UserAccessOption): never a network port, nothing leaves the computer."""

import getpass
import hashlib
import json
import os
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtNetwork import QLocalServer, QLocalSocket

HANDOFF_WAIT_MS = 1500
MAX_MESSAGE = 8_000_000  # bytes one hand-over may carry (10,000 long file paths fit); more drops the connection
ANSWER_MAX = 1024  # the open window's answer is "ok"; anything longer is not an answer
OPEN_KINDS = ("photos", "videos")
BURST_QUIET_MS = 1000  # files that arrive within this time of each other belong together...
BURST_LONGEST_MS = 3000  # ...but a burst never waits longer than this after its first file


def channel_name(app="RedactStudio"):
    """A name only this user's RedactStudio uses (the user name is hashed, not written into the pipe's name). A test
    run with its own data folder (REDACTSTUDIO_DATA) gets its own channel, so it never talks to a real RedactStudio."""
    try:
        user = getpass.getuser()
    except Exception:
        user = "user"
    key = user + "|" + os.environ.get("REDACTSTUDIO_DATA", "")
    return f"{app}-{hashlib.sha256(key.encode('utf-8', 'replace')).hexdigest()[:16]}"


MAX_FILES = 10_000  # files one hand-off can bring (a whole folder of photos fits)


def local_files(names) -> list[str]:
    """The files a later start handed over, kept only if each is an existing file given by its full path (never a
    folder, a relative name or a name that doesn't exist; at most MAX_FILES). Anything else gives nothing. (Only this
    user's own programs can reach the channel, so a file on a network drive the user opened stays allowed.)"""
    if not isinstance(names, list):
        return []
    out = []
    for name in names[:MAX_FILES]:
        if not isinstance(name, str) or not name or "\x00" in name:
            continue
        try:
            path = Path(name)
            if path.is_absolute() and path.is_file():
                out.append(str(path.resolve()))
        except (OSError, ValueError):
            continue
    return out


def claim(name=None):
    """True if this start is THE RedactStudio (the first one) for this user and data folder, until it exits (the
    system lets go by itself if the app crashes). Two starts at the same moment can't both get it, which the local
    channel alone can't promise. Windows: a named mutex; macOS: a lock file (studio.platform)."""
    from .platform import current

    return current.claim_single_instance(name or channel_name())


def hand_off_patiently(files, seconds=15.0, open_kind=None):
    """For a start that lost the claim: the first RedactStudio is still starting, so keep trying until it answers."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if hand_off(files, open_kind=open_kind):
            return True
        time.sleep(0.1)
    return False


def open_request(argv):
    """ "photos" / "videos" when started with --open photos|videos (the jump list's tasks), else None."""
    if "--open" in argv:
        i = argv.index("--open")
        if i + 1 < len(argv) and argv[i + 1] in ("photos", "videos"):
            return argv[i + 1]
    return None


def parse_message(line: bytes) -> tuple[list[str], str | None] | None:
    """One hand-over line -> (files, open kind), or None when it is not a message (it is then ignored). Only a JSON
    object is a message; "files" keeps only the strings that are existing files (local_files)."""
    try:
        message = json.loads(line.decode("utf-8"))
    except (ValueError, RecursionError):  # a bad UTF-8 or JSON text is a ValueError too
        return None
    if not isinstance(message, dict):
        return None
    kind = message.get("open")
    return local_files(message.get("files", [])), (kind if isinstance(kind, str) and kind in OPEN_KINDS else None)


def hand_off(files, name=None, open_kind=None):
    """Give files to a RedactStudio that is already open. True if one answered (this start should then exit).
    open_kind: "photos" / "videos" asks it to show its Open dialog (the jump list's tasks)."""
    sock = QLocalSocket()
    sock.connectToServer(name or channel_name())
    if not sock.waitForConnected(300):
        return False
    sock.write((json.dumps({"files": [str(f) for f in files], "open": open_kind}) + "\n").encode("utf-8"))
    sock.flush()
    answer = b""
    # The open window answers "ok" once it has the files; only then has the hand-over worked
    while b"\n" not in answer and len(answer) <= ANSWER_MAX and sock.waitForReadyRead(HANDOFF_WAIT_MS):
        answer += bytes(sock.readAll())  # pyright: ignore[reportArgumentType] QByteArray supports the buffer protocol
    sock.disconnectFromServer()
    return answer.startswith(b"ok") and len(answer) <= ANSWER_MAX


class Burst(QObject):
    """Explorer starts one RedactStudio per selected file (right-click on a selection). Files that arrive close
    together are given out as one batch: one file opens in the workspace, several go to the export queue together.
    A start without files only brings the window forward, at once."""

    ready = Signal(list)

    def __init__(self, quiet_ms=BURST_QUIET_MS, longest_ms=BURST_LONGEST_MS):
        super().__init__()
        self.quiet_ms, self.longest_ms = quiet_ms, longest_ms
        self.files = []
        self.first = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._fire)

    def add(self, files):
        if not files:
            if not self.files:
                self.ready.emit([])
            return
        now = time.monotonic()
        if not self.files:
            self.first = now
        self.files += [f for f in files if f not in self.files]
        assert self.first is not None  # set when the batch started (above, or by an earlier add)
        left = self.longest_ms - (now - self.first) * 1000
        self.timer.start(int(max(0, min(self.quiet_ms, left))))

    def _fire(self):
        files, self.files, self.first = self.files, [], None
        self.ready.emit(files)


class Application(QGuiApplication):
    """The app object. macOS: Finder (double-click, Open With, a file dropped on the Dock icon) sends files to the
    running app as FileOpen events, one per file, also at start. They come out as filesOpened, which boot.py puts
    into the same Burst as files handed over by other starts: one file opens in the workspace, several go to the
    export queue. (Windows never sends these.) Only events for the app object itself come here, not every event."""

    filesOpened = Signal(list)

    def event(self, e):
        if e.type() == QEvent.Type.FileOpen:
            from pathlib import Path

            name = e.file() or e.url().toLocalFile()
            if name and Path(name).is_file():
                self.filesOpened.emit([str(Path(name).resolve())])
            return True
        return super().event(e)


class Listener(QObject):
    """In the first RedactStudio: receives files from later starts."""

    filesReceived = Signal(list)
    openRequested = Signal(str)  # "photos" / "videos": show the Open dialog

    def __init__(self, name=None):
        super().__init__()
        self.name = name or channel_name()
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._accept)
        self.buffers = {}

    def listen(self):
        if not self.server.listen(self.name):
            QLocalServer.removeServer(self.name)  # left behind by a RedactStudio that crashed
            return self.server.listen(self.name)
        return True

    def _accept(self):
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            self.buffers[sock] = b""
            sock.readyRead.connect(lambda s=sock: self._read(s))
            sock.disconnected.connect(lambda s=sock: self._drop(s))

    def _read(self, sock: QLocalSocket) -> None:
        """Handle every complete line once (one message each); keep only the unfinished end for the next read."""
        buf = self.buffers.get(sock, b"") + bytes(sock.readAll())  # pyright: ignore[reportArgumentType] QByteArray supports the buffer protocol
        if len(buf) > MAX_MESSAGE:  # too big to be a hand-over: drop this connection
            self.buffers.pop(sock, None)
            sock.abort()
            return
        *lines, tail = buf.split(b"\n")
        self.buffers[sock] = tail
        for line in lines:
            message = parse_message(line)
            if message is None:
                continue  # not a message: ignored, nothing answered
            files, kind = message
            sock.write(b"ok\n")
            sock.flush()
            self.filesReceived.emit(files)
            if kind:
                self.openRequested.emit(kind)

    def _drop(self, sock):
        self.buffers.pop(sock, None)
        sock.deleteLater()

    def close(self):
        self.server.close()
