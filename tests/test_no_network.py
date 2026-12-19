"""Zero-network proof: the whole workflow runs with every network attempt intercepted, and fails on any attempt.

What is checked, while RedactStudio (the real Qt app, in this process) opens, edits and exports a photo and a video,
inspects hidden data, runs the leak check and visits every screen:
1. Python: creating, connecting, binding or sending on any socket, and every name lookup (DNS), are intercepted and
   recorded; any attempt fails the test. This covers socket.socket and the low-level _socket module underneath it.
   (The single-instance channel is a local named pipe, not a socket, so it is not part of this.)
2. Watched while it runs: the system's own list of network endpoints for this process and for every program it
   starts (Windows: netstat -ano; macOS: lsof -i) is polled a few times a second. Any TCP or UDP endpoint owned by
   one of them fails the test, so connections made below Python (Qt's C++ code) are caught too. The list is checked
   again at the end.
3. Ways out that are not sockets: os.system, os.startfile (Windows), webbrowser.open (any call fails), and Qt's
   QDesktopServices.openUrl. A call whose argument is an http, https, ftp, ws or wss address fails the test.
4. Programs the app starts (FFmpeg): every command line is recorded; none may contain a web address or a file
   address with a host (a network share).
5. QML: no file under studio/qml loads anything from http(s) / ftp, and the app's URL guard refuses remote URLs.
Synthetic media only. The captions part (Windows offline voices, tools/make_speech.py) is skipped on other systems.

Run:  .venv\\Scripts\\python tests/test_no_network.py
"""

import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import webbrowser
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from hard_exit import hard_exit  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("REDACTSTUDIO_DEV", None)
DATA = tempfile.mkdtemp(prefix="rs_nonet_")
os.environ["REDACTSTUDIO_DATA"] = DATA

ATTEMPTS: list[tuple[str, str]] = []  # every network attempt seen: (what, details)
COMMANDS: list[list[str]] = []  # every program started: its command line
CHILD_PIDS: list[int] = []  # the process ids of the programs started (FFmpeg)
ENDPOINTS_SEEN: set[str] = set()  # endpoints the system listed for us while the workflow ran
CHECK_ERRORS: list[str] = []  # the endpoint check itself failed (then the run cannot pass)
PIDS_LOCK = threading.Lock()
_quiet = threading.local()  # set while this test asks the system a question (not the app's own programs)

REMOTE = re.compile(r"\b(?:https?|ftp|wss?)://", re.IGNORECASE)  # a web address
SHARE = re.compile(r"file:(?:[/\\]{2}(?![/\\])|[/\\]{4})", re.IGNORECASE)  # file://host or \\host (a network share)


def address_problem(text: str) -> bool:
    """True for a web address, or a file address that names a computer (a network share)."""
    return bool(REMOTE.search(text) or SHARE.search(text))


# ---------- 1. intercept every socket and every name lookup, BEFORE anything else is imported ----------
import _socket  # noqa: E402

_REAL_RAW_SOCKET = _socket.socket  # the real class, kept for the controls only


class NoNetworkSocket(socket.socket):
    def __init__(self, family=-1, type=-1, proto=-1, fileno=None):
        ATTEMPTS.append(("socket created", f"family={family} type={type}"))
        super().__init__(family, type, proto, fileno)

    def connect(self, address):
        ATTEMPTS.append(("connect", repr(address)))
        raise OSError("network blocked by test_no_network")

    def connect_ex(self, address):
        ATTEMPTS.append(("connect", repr(address)))
        return 1

    def bind(self, address):
        ATTEMPTS.append(("bind", repr(address)))
        raise OSError("network blocked by test_no_network")

    def sendto(self, *args):
        ATTEMPTS.append(("sendto", repr(args[-1])))
        raise OSError("network blocked by test_no_network")


class RawNoNetworkSocket(_REAL_RAW_SOCKET):  # type: ignore[misc, valid-type]
    """The same checks for code that uses the low-level _socket module directly."""

    def __init__(self, family=-1, type=-1, proto=-1, fileno=None):
        ATTEMPTS.append(("_socket.socket created", f"family={family} type={type}"))
        super().__init__(family, type, proto, fileno)

    def connect(self, address):
        ATTEMPTS.append(("_socket connect", repr(address)))
        raise OSError("network blocked by test_no_network")

    def connect_ex(self, address):
        ATTEMPTS.append(("_socket connect", repr(address)))
        return 1

    def bind(self, address):
        ATTEMPTS.append(("_socket bind", repr(address)))
        raise OSError("network blocked by test_no_network")

    def sendto(self, *args):
        ATTEMPTS.append(("_socket sendto", repr(args[-1])))
        raise OSError("network blocked by test_no_network")


def blocked(name):
    def stop(*args, **kwargs):
        ATTEMPTS.append((name, repr(args)[:200]))
        raise OSError("network blocked by test_no_network")

    return stop


NAME_LOOKUPS = (
    "create_connection",
    "getaddrinfo",
    "gethostbyname",
    "gethostbyname_ex",
    "gethostbyaddr",
    "getnameinfo",
    "create_server",
    "socketpair",
    "fromfd",
)
socket.socket = NoNetworkSocket
for name in NAME_LOOKUPS:
    setattr(socket, name, blocked(name))
_socket.socket = RawNoNetworkSocket  # type: ignore[misc]
for name in NAME_LOOKUPS + ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostbyaddr", "getnameinfo"):
    if hasattr(_socket, name):  # the low-level module's own copies
        setattr(_socket, f"{name}", blocked(f"_socket.{name}"))

# ---------- 2. record every program started (its pid too, for the endpoint watch) ----------
_real_popen_init = subprocess.Popen.__init__


def recording_popen(self, args, *rest, **kwargs):
    quiet = getattr(_quiet, "on", False)
    if not quiet:
        COMMANDS.append([str(a) for a in (args if isinstance(args, (list, tuple)) else [args])])
    _real_popen_init(self, args, *rest, **kwargs)
    if not quiet:
        with PIDS_LOCK:
            CHILD_PIDS.append(self.pid)


subprocess.Popen.__init__ = recording_popen

# ---------- 3. ways out that are not sockets ----------
# Each one that is asked to open a web address (or, for webbrowser, at all) is recorded and refused.
REFUSED_RESULT: dict[str, Any] = {}


def watched(name, real, refused, any_call=False):
    def wrapper(*args, **kwargs):
        if any_call or any(address_problem(str(a)) for a in args):
            ATTEMPTS.append((name, repr(args)[:200]))
            return refused
        return real(*args, **kwargs)

    return wrapper


os.system = watched("os.system", os.system, 1)  # type: ignore[assignment]
if hasattr(os, "startfile"):  # Windows only
    os.startfile = watched("os.startfile", os.startfile, None)  # type: ignore[attr-defined]
for name in ("open", "open_new", "open_new_tab"):
    setattr(webbrowser, name, watched(f"webbrowser.{name}", getattr(webbrowser, name), False, any_call=True))
try:
    from PySide6.QtGui import QDesktopServices

    QDesktopServices.openUrl = staticmethod(  # type: ignore[method-assign]
        watched("QDesktopServices.openUrl", QDesktopServices.openUrl, False)
    )
except ImportError:  # pragma: no cover - PySide6 is always installed for this app
    pass

import cv2  # noqa: E402
import make_test_media  # noqa: E402


def wait(cond, seconds=60):
    from PySide6.QtCore import QCoreApplication

    end = time.time() + seconds
    while time.time() < end and not cond():
        QCoreApplication.processEvents()
        time.sleep(0.02)
    return cond()


def settle(seconds):
    wait(lambda: False, seconds)


def owned_endpoints(pids):
    """Network endpoints the system lists for these processes (TCP and UDP, IPv4 and IPv6)."""
    wanted = {str(p) for p in pids}
    _quiet.on = True  # this check is not the app's own program, so it is not recorded
    try:
        found: list[str] = []
        if sys.platform != "win32":  # macOS: lsof lists the process's internet sockets (its first line is a heading)
            for pid in sorted(wanted):
                out = subprocess.run(["lsof", "-nP", "-a", "-p", pid, "-i"], capture_output=True, text=True, timeout=60)
                found += [line.strip() for line in out.stdout.splitlines()[1:] if line.strip()]
            return found
        out = subprocess.run(
            ["netstat", "-ano"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    finally:
        _quiet.on = False
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[0] in ("TCP", "UDP") and parts[-1] in wanted:
            found.append(line.strip())
    return found


def watched_pids() -> list[int]:
    with PIDS_LOCK:
        return [os.getpid(), *CHILD_PIDS]


class EndpointWatch(threading.Thread):
    """Looks at the endpoints of this process and its programs a few times a second, while the workflow runs."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.finished = threading.Event()
        self.looks = 0

    def run(self) -> None:
        while not self.finished.is_set():
            try:
                ENDPOINTS_SEEN.update(owned_endpoints(watched_pids()))
                self.looks += 1
            except Exception as exc:  # the check itself could not run: reported as a failure
                CHECK_ERRORS.append(repr(exc))
                return
            self.finished.wait(0.25)


def run_app_part():
    from studio.app import App

    app = App(["test"])
    a: Any = app
    a.studio.setPref("tutorial_seen", True)
    a.studio.setPref("advanced", True)
    work = Path(tempfile.mkdtemp(prefix="rs_nonet_media_"))
    photo = work / "faces.jpg"
    cv2.imwrite(str(photo), make_test_media.photo())
    video = work / "walk.mp4"
    make_test_media.make_video(video, 960, 540, 30, 3)

    # Every screen
    for screen in ("home", "queue", "guide", "settings", "privacy", "about", "licences", "workspace", "home"):
        a.studio.go(screen)
        settle(0.3)

    # A photo: open, switch a face, inspect, export (with the check and the leak check)
    a.workspace.openFiles([str(photo)])
    assert wait(
        lambda: a.workspace.loaded and not a.workspace.busy and a.workspace.history and a.workspace.overlay, 30
    ), "photo did not open"
    first = a.workspace.overlay[0]["id"]
    a.workspace.toggleFace(first)
    settle(1)
    a.studio.inspect(str(photo))
    settle(1)
    a.workspace.exportCurrent()
    assert wait(lambda: a.queue._model.rows and a.queue._model.rows[-1]["status"] in ("done", "failed"), 60)
    photo_row = a.queue._model.rows[-1]
    assert photo_row["status"] == "done", photo_row

    # A video: open, analyze, play a moment, export (FFmpeg adds the sound back and cleans it; the leak check runs)
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:  # the test video is made with FFmpeg: the video steps are skipped, the rest still runs
        print("note: video part SKIPPED: needs FFmpeg (the test video and the sound step)", flush=True)
        settle(1)
        return app, photo_row, {"status": "skipped (needs FFmpeg)"}, work
    a.workspace.openFiles([str(video)])
    assert wait(lambda: a.workspace.loaded and not a.workspace.busy and a.workspace.history, 30), "video did not open"
    a.workspace.analyze()
    assert wait(lambda: a.workspace.analyzed and not a.workspace.busy, 120), "video was not analyzed"
    # Playing opens the real sound output (PortAudio) here, muted: it must not reach the network either
    os.environ.pop("REDACTSTUDIO_SOUND", None)
    a.workspace.toggleMute()
    a.workspace.togglePlay()
    settle(1)
    a.workspace.togglePlay()
    a.workspace.toggleMute()
    a.workspace.exportCurrent()
    assert wait(lambda: a.queue._model.rows[-1]["status"] in ("done", "failed"), 180)
    video_row = a.queue._model.rows[-1]
    assert video_row["status"] == "done", video_row

    # Clean only (remove hidden data, hide nothing)
    a.queue.addFiles([str(photo)], True)
    a.queue.start()
    assert wait(lambda: a.queue._model.rows[-1]["status"] in ("done", "failed"), 60)
    settle(1)
    return app, photo_row, video_row, work


def captions_part(a: Any, work: Path) -> str:
    """Listen, find names, redact one, export with a burned-in caption, a caption track, .srt / .vtt files and a
    bleep; the speech check listens to the saved video again. Needs the captions pack and Windows' offline voices."""
    if sys.platform != "win32":
        note = "SKIPPED: the speech media needs Windows' offline voices (tools/make_speech.py)"
        print(f"note: captions part {note.split(': ', 1)[1]}", flush=True)
        return note
    from engine import transcribe

    if not transcribe.available():
        return "SKIPPED: the captions pack is not installed"
    import make_speech

    speech, _ = make_speech.speech_video(work / "speech.mp4")
    a.workspace.openFiles([str(speech)])
    assert wait(lambda: a.workspace.loaded and not a.workspace.busy and a.workspace.history, 30), "no speech video"
    a.captions.generate("en")
    assert wait(lambda: a.captions.hasCaptions and not a.workspace.busy, 300), "captions were not made"
    words = a.captions.words
    flagged = [w for w in words if w["reason"]]
    assert flagged, "no sensitive word was found"
    a.captions.redact(flagged[0]["i"], flagged[0]["i"], True)
    for name, value in (("track", True), ("files", True), ("audio_mode", "bleep")):
        a.captions.setOption(name, value)
    a.workspace.exportCurrent()
    assert wait(lambda: a.queue._model.rows[-1]["status"] in ("done", "failed"), 300)
    row = a.queue._model.rows[-1]
    assert row["status"] == "done", row
    assert row["receipt"].get("speechCheck") and row["receipt"].get("captionFiles"), row["receipt"]
    return str(row["receipt"]["speechCheck"])


def run_workflow():
    watch = EndpointWatch()
    watch.start()
    try:
        app, photo_row, video_row, work = run_app_part()
        a: Any = app
        captions = captions_part(a, work)
        return app, photo_row, video_row, captions
    finally:
        watch.finished.set()
        watch.join(timeout=90)
        RUN_WATCH.append(watch)


RUN_WATCH: list[EndpointWatch] = []


def qml_remote_urls():
    """Any http(s) / ftp / ws address in the QML sources (comments included: there should be none at all)."""
    hits = []
    for f in sorted((ROOT / "studio" / "qml").rglob("*.qml")):
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"\b(https?|ftp|wss?)://", line):
                hits.append(f"{f.relative_to(ROOT)}:{n}: {line.strip()[:100]}")
    return hits


def controls():
    """Proof the detectors work, each one on its own: a blocked name lookup, a socket made through the low-level
    _socket module, a webbrowser.open call, and a real local socket that the system's endpoint check lists. All
    are cleaned up again."""
    try:
        socket.getaddrinfo("example.com", 443)
    except OSError:
        pass
    lookup_seen = bool(ATTEMPTS)
    ATTEMPTS.clear()
    try:
        _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM).close()
    except OSError:
        pass
    raw_seen = bool(ATTEMPTS)
    ATTEMPTS.clear()
    webbrowser.open("https://example.com/control")
    browser_seen = bool(ATTEMPTS)
    ATTEMPTS.clear()
    raw = _REAL_RAW_SOCKET(_socket.AF_INET, _socket.SOCK_DGRAM)
    raw.bind(("127.0.0.1", 0))
    listed = bool(owned_endpoints([os.getpid()]))
    raw.close()
    return lookup_seen, raw_seen, browser_seen, listed


def main():
    failures = []
    lookup_seen, raw_seen, browser_seen, listed = controls()
    print(
        f"controls: blocked lookup recorded {lookup_seen}; _socket socket recorded {raw_seen}; "
        f"webbrowser.open recorded {browser_seen}; a real local socket listed by the system {listed}",
        flush=True,
    )
    if not (lookup_seen and raw_seen and browser_seen and listed):
        failures.append("the detectors themselves did not work (controls failed)")
    try:
        app, photo_row, video_row, captions = run_workflow()
        print(
            "workflow: photo",
            photo_row["status"],
            "| video",
            video_row["status"],
            "| clean-only",
            app.queue._model.rows[-1]["status"],
            "| captions:",
            captions,
            flush=True,
        )
        # The app's own guard refuses remote URLs in QML (the existing privacy test does this in depth)
        from studio import privacy

        guard = privacy.LocalOnly() if hasattr(privacy, "LocalOnly") else None
        if guard is not None:
            from PySide6.QtCore import QUrl
            from PySide6.QtQml import QQmlAbstractUrlInterceptor

            out = guard.intercept(QUrl("https://example.com/x.png"), QQmlAbstractUrlInterceptor.DataType.UrlString)
            if out.scheme() in ("http", "https"):
                failures.append("the QML URL guard let a remote URL through")
            for share in ("file://server/share/x.png", "file:////server/share/x.png"):  # another computer's files
                if not guard.intercept(QUrl(share), QQmlAbstractUrlInterceptor.DataType.UrlString).isEmpty():
                    failures.append(f"the QML URL guard let a network share through: {share}")
            if guard.intercept(QUrl("file:///C:/app/x.png"), QQmlAbstractUrlInterceptor.DataType.UrlString).isEmpty():
                failures.append("the QML URL guard refused a local file")
    except Exception:
        failures.append("the workflow did not finish:\n" + traceback.format_exc())
    if ATTEMPTS:
        failures.append(
            f"{len(ATTEMPTS)} network attempt(s) from Python or the system: "
            + "; ".join(f"{w} {d}" for w, d in ATTEMPTS[:10])
        )
    watch_looks = sum(w.looks for w in RUN_WATCH)
    if CHECK_ERRORS:
        failures.append("the endpoint check could not run during the workflow: " + "; ".join(CHECK_ERRORS[:3]))
    elif not watch_looks:
        failures.append("the endpoint watch did not look at the system even once")
    eps = owned_endpoints(watched_pids())
    everything = sorted(ENDPOINTS_SEEN | set(eps))
    if everything:
        failures.append(
            f"the system listed network endpoints for this process or its programs ({len(everything)} seen):\n  "
            + "\n  ".join(everything[:20])
        )
    urls = [c for c in COMMANDS if any(address_problem(part) for part in c)]
    if urls:
        failures.append("a program was started with a web address or a network share: " + repr(urls[:3]))
    remote = qml_remote_urls()
    if remote:
        failures.append("QML mentions remote addresses:\n  " + "\n  ".join(remote))
    programs = sorted({Path(c[0]).name for c in COMMANDS if c})
    print(
        f"programs started: {programs} ({len(COMMANDS)} times)" + ("" if urls else ", none with a web address"),
        flush=True,
    )
    print(
        f"Python and system network attempts: {len(ATTEMPTS)}; endpoints listed while running: {len(everything)} "
        f"(endpoint looks: {watch_looks}); remote URLs in QML: {len(remote)}",
        flush=True,
    )
    print()
    if failures:
        print("FAIL zero network")
        for f in failures:
            print(" -", f)
    else:
        print("PASS zero network: the full workflow made no network attempt")
    sys.stdout.flush()
    if sys.platform != "win32":  # macOS: os._exit ends at once too, without unloading anything
        hard_exit(1 if failures else 0)
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32
    # Typed: untyped, the pseudo-handle -1 is cut to 32 bits, the call fails and the run ends with 0 (a failure
    # would then look like a pass)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateProcess(kernel32.GetCurrentProcess(), 1 if failures else 0)


if __name__ == "__main__":
    main()
