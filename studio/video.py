"""Video frames for the workspace: decoding (one decoder thread, newest request wins) and playback. Both run on their own
threads; the interface only ever receives finished pictures."""

import threading
from collections import OrderedDict

import cv2

import core
from engine.hdr import open_video


class Decoder:
    """Decodes frames on ONE background thread. Only the newest request counts: an older one still being decoded is
    dropped. The video stays open, recent frames are kept, and while idle the next frame is made ready, so stepping
    is quick both ways. Every answer says which frame it really is."""

    RECENT_BYTES = 300 * 1024 * 1024
    RECENT_BACK = 8
    AHEAD_READ = 30

    def __init__(self, deliver):
        self.deliver = deliver  # deliver(request, index, frame, faces, error), on this thread
        self.cond = threading.Condition()
        self.request = None
        self.path = None
        self.cap = None
        self.total = 0
        self.fps = 30.0
        self.next_pos = 0
        self.recent = OrderedDict()
        self.recent_bytes = 0
        self.detector = None
        self.closed = []  # paths closed, not yet let go of (the thread lets go of them first)
        self.alive = True
        threading.Thread(target=self.run, daemon=True, name="decoder").start()

    def ask(self, request):
        """request: dict with path, index, detect (bool), scales. Nothing is done once the decoder is stopped."""
        with self.cond:
            if not self.alive:
                return
            self.request = request
            self.cond.notify()

    def stop(self):
        """Stop the thread. It lets go of the open file on its own thread, once, on its way out."""
        with self.cond:
            self.alive = False
            self.request = None
            self.cond.notify()

    def waiting(self):
        """True when a newer request came in, the decoder stopped, or the open file was closed: the work so far is
        dropped."""
        with self.cond:
            return self.request is not None or not self.alive or self.path in self.closed

    def close(self, path):
        """A file was closed: let go of it (Windows can't move or delete a file that is open). The thread does it,
        once. A request for that file asked before this call is dropped; a later one opens the file again."""
        with self.cond:
            if not self.alive:
                return
            self.closed.append(path)
            if self.request is not None and self.request.get("path") == path:
                self.request = None
            self.cond.notify()

    def run(self):
        last = None
        try:
            while True:
                with self.cond:
                    if self.request is None and not self.closed and self.alive:
                        self.cond.wait(timeout=0.25)
                    if not self.alive:
                        break
                    closed, self.closed = self.closed, []
                    req, self.request = self.request, None
                for path in closed:
                    self.release(path)
                    last = None
                if req is None:
                    if last is not None and last[0] == self.path and last[1] + 1 < self.total:
                        try:
                            self.frame_at(last[1] + 1)
                        except Exception:
                            pass
                    last = None
                    continue
                try:
                    proxy = req.get("proxy")
                    if proxy is not None:  # the small encrypted copy (studio/proxies.py): quick, no seeking
                        frame = proxy.frame(req["index"])
                        if frame is not None:
                            self.deliver(req, req["index"], frame, None, None)
                            last = None
                            continue
                    self.open(req["path"])
                    index = max(0, min(req["index"], max(self.total - 1, 0)))
                    got = self.frame_at(index)
                    if got is None:
                        continue
                    index, frame = got
                    faces = None
                    if req.get("detect"):
                        s = core.Settings(score=0.2, follow_score=0.2, scales=req["scales"])
                        if self.detector is None:
                            self.detector = core.make_detector(s)
                        faces = core.detect_faces(frame, self.detector, s)
                        if self.waiting():
                            continue
                    self.deliver(req, index, frame, faces, None)
                    last = (req["path"], index)
                except Exception as error:
                    self.deliver(req, req.get("index", 0), None, None, str(error))
        finally:
            self.drop_capture()  # on the way out (stop): the open file is let go of, once

    def release(self, path):
        """Let go of the file at `path` if it is the one open (the decoder's thread only)."""
        if self.cap is not None and self.path == path:
            self.drop_capture()

    def drop_capture(self):
        """Let go of the open file (the decoder's thread only). The capture is forgotten first, so it is released once."""
        cap, self.cap, self.path = self.cap, None, None
        self.recent.clear()
        self.recent_bytes = 0
        if cap is not None:
            cap.release()

    def open(self, path):
        if path == self.path and self.cap is not None:
            return
        self.drop_capture()
        self.cap = open_video(path)  # (HDR: tone-mapped: engine/hdr.py)
        self.path = path
        if not self.cap.isOpened():
            self.cap = None
            raise ValueError("could not open that video")
        self.total = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.fps = self.cap.get(cv2.CAP_PROP_FPS) or 30.0
        self.next_pos = 0

    def keep(self, index, frame):
        if index in self.recent:
            return
        self.recent[index] = frame
        self.recent_bytes += frame.nbytes
        while self.recent_bytes > self.RECENT_BYTES and len(self.recent) > 1:
            _, old = self.recent.popitem(last=False)
            self.recent_bytes -= old.nbytes

    def frame_at(self, index):
        if index in self.recent:
            self.recent.move_to_end(index)
            return index, self.recent[index]
        cap = self.cap
        if cap is None:
            raise ValueError("could not open that video")
        if not self.next_pos <= index <= self.next_pos + self.AHEAD_READ:
            target = max(0, index - self.RECENT_BACK)
            cap.set(cv2.CAP_PROP_POS_FRAMES, target)
            self.next_pos = target
        frame = None
        while self.next_pos <= index:
            if self.waiting():
                return None
            ok, f = cap.read()
            if not ok:
                break
            self.keep(self.next_pos, f)
            frame = f
            self.next_pos += 1
        if frame is None:
            if self.recent:  # the frame count can be a little off at the end
                k = max(self.recent)
                return k, self.recent[k]
            raise ValueError("could not read a frame from that video")
        return self.next_pos - 1, frame


def display_scale(width, height, side):
    """The factor that fits a picture into side pixels on its long side (never enlarged)."""
    return min(1.0, side / max(width, height, 1))


# The player is studio/playback.py (smooth playback with sound); this name stays for tools that import it here
from .playback import Player  # noqa: E402, F401
