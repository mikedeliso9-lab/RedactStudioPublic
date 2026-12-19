"""Proxies in the app (engine/proxy.py makes and reads them): one per large video, made in the background after it
opens (MEDIA shows the progress), used for the pictures while editing when View > Use proxies is on. The export
ALWAYS reads the original.

The key: 32 random bytes made when the app starts, in memory only. A proxy is deleted when its file is closed and when
the app closes; one left by a run that did not close normally is unreadable (its key is gone) and is deleted at the
next start. A saved project does NOT keep its proxy: it is made again when the project is opened (decided for 1.3:
nothing derived from the frames stays on disk between runs, and nothing to protect with the project's password)."""

from __future__ import annotations

import threading

from engine import proxy as engine_proxy

from . import paths
from .jobs import Throttle, on_ui

Job = tuple[engine_proxy.Proxy, threading.Event, threading.Thread]  # (proxy, stop, build thread)


class Proxies:
    JOIN_SECONDS = 10.0  # how long remove() / shutdown() wait for a build to stop before its files go

    def __init__(self, on_change):
        self.key = engine_proxy.new_key()
        self.root = paths.PROXY_DIR
        self.on_change = on_change  # called on the interface thread when a proxy moved on (MEDIA, the picture)
        self.jobs: dict[object, Job] = {}  # doc id -> its job
        self.lock = threading.Lock()  # guards jobs (the build threads drop a failed job from it)
        engine_proxy.remove_all(self.root)  # (left by a run that did not close normally: unreadable now)

    def wanted(self, d) -> bool:
        return bool(d.video and d.width and d.height and engine_proxy.wanted(d.width, d.height))

    def start(self, d) -> None:
        """Make the proxy of this video (in the background). Again after remove(), or after a build failed: a new
        folder."""
        with self.lock:
            if d.id in self.jobs or not d.video:
                return
            try:
                folder = engine_proxy.new_folder(self.root)
            except OSError:
                return
            stop = threading.Event()
            made = engine_proxy.Proxy(folder, self.key, max(1, d.total), d.width, d.height)
            moved = Throttle(lambda _f: on_ui(lambda: self.on_change(d)))

            def work() -> None:
                result = None
                try:
                    result = engine_proxy.build(d.path, folder, self.key, moved, stop, proxy=made)
                except Exception:
                    made.remove()
                with self.lock:
                    job = self.jobs.get(d.id)
                    if job is not None and job[1] is stop and result is None:
                        del self.jobs[d.id]  # failed or stopped: a later request may build it again
                on_ui(lambda: self.on_change(d))

            # (The job is recorded BEFORE its thread starts, so a build that fails at once is always dropped.)
            thread = threading.Thread(target=work, daemon=True, name="proxy")
            self.jobs[d.id] = (made, stop, thread)
        thread.start()

    def get(self, d):
        """The proxy of this video (being made or done), or None."""
        with self.lock:
            job = self.jobs.get(d.id)
        return job[0] if job is not None else None

    def progress(self, d) -> float:
        """0-1 while being made, 1 when done, -1 when there is none."""
        p = self.get(d)
        if p is None:
            return -1.0
        return min(1.0, p.made / max(1, p.total))

    def remove(self, d) -> None:
        with self.lock:
            job = self.jobs.pop(d.id, None)
        if job is not None:
            self._stop(job)

    def shutdown(self) -> None:
        with self.lock:
            jobs = list(self.jobs.values())
            self.jobs.clear()
        for job in jobs:
            job[1].set()  # all stop at once, then each is waited for
        for job in jobs:
            self._stop(job)
        engine_proxy.remove_all(self.root)

    def _stop(self, job: Job) -> None:
        """Stop a build, wait for its thread to end (so it cannot write after this), then delete its files."""
        made, stop, thread = job
        stop.set()
        if thread.is_alive() and thread is not threading.current_thread():
            thread.join(self.JOIN_SECONDS)
        made.remove()
