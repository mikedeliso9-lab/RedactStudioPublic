"""The export queue's worker (studio/export_queue.py): cancel before any work, a cancelled or unchecked saved file is
removed (the same rule as a cancel during encoding), the receipt says what really happened, the worker waits with a
timeout, and "running" ends when the last row is removed. Synthetic media only; the interface thread is simulated.

Run:  .venv/Scripts/python -m pytest tests/test_export_queue.py -q
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("REDACTSTUDIO_DEV", None)
os.environ["REDACTSTUDIO_ANIMATIONS"] = "0"
os.environ["REDACTSTUDIO_DATA"] = tempfile.mkdtemp(prefix="rs_test_export_queue_")  # never the user's real folders

import pytest  # noqa: E402
from make_test_media import make_video  # noqa: E402  # type: ignore[import-not-found]

import core  # noqa: E402
from engine.names import TEMP_PREFIX  # noqa: E402
from studio import export_queue, paths  # noqa: E402
from studio.jobs import PauseStop  # noqa: E402


class FakeStudio:
    def __init__(self) -> None:
        self.prefs: dict = {"leak_check": True}
        self.said: list[str] = []

    def say(self, text: str) -> None:
        self.said.append(text)

    def go(self, screen: str) -> None:
        pass


class FakeThumbs:
    def put(self, key, picture) -> None:
        pass

    def drop(self, key) -> None:
        pass


@pytest.fixture
def folders(tmp_path, monkeypatch):
    """The Input / Output folders of the export, inside pytest's temporary folder."""
    made = {
        "photos": (tmp_path / "pin", tmp_path / "pout"),
        "videos": (tmp_path / "vin", tmp_path / "vout"),
    }
    monkeypatch.setattr(paths, "FOLDERS", made)
    return made


@pytest.fixture
def queue(monkeypatch):
    """A queue whose interface-thread calls run at once (no event loop in a test)."""
    monkeypatch.setattr(export_queue, "on_ui", lambda fn: fn())
    monkeypatch.setattr(export_queue, "background", lambda fn, *args, name=None: None)
    q = export_queue.ExportQueue(FakeStudio(), FakeThumbs())
    yield q
    q.shutdown()


def make_row(path: Path, **extra) -> dict:
    row = {
        "jobId": 1,
        "name": path.name,
        "path": str(path),
        "kind": "videos",
        "settings": core.Settings(),
        "override": None,
        "edits": None,
        "analysis": None,
        "clean": False,
        "status": "exporting",
        "progress": 0.0,
        "thumb": "",
        "receipt": None,
        "stage": "",
        "faces": 0,
    }
    row.update(extra)
    return row


def saved_files(folder: Path) -> list[Path]:
    """The finished files in an Output folder (temporary ones excluded)."""
    if not folder.exists():
        return []
    return [p for p in folder.iterdir() if not p.name.startswith(TEMP_PREFIX)]


def small_video(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "walk.mp4"
    make_video(path, w=320, h=240, fps=30, seconds=1)
    assert path.exists()
    return path


def test_a_row_cancelled_while_it_waits_for_its_analysis_does_no_work(queue, folders, monkeypatch):
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        pytest.skip("needs ffmpeg")

    src = small_video(folders["videos"][0])
    calls: list[str] = []

    def fake_process(*args, **kwargs):
        calls.append("process_video")
        return True

    monkeypatch.setattr(core, "process_video", fake_process)
    stop = PauseStop()
    stop.cancel()  # the user cancelled while the analysis was still running
    row = make_row(src, analysis_done=threading.Event())  # never set: the analysis never ended
    queue._export(row, stop)

    assert calls == [], "a cancelled row went on to the sound / captions / encode steps"
    assert row["status"] == "cancelled"
    assert saved_files(folders["videos"][1]) == []


def test_a_cancelled_leak_check_removes_the_saved_file(queue, folders, monkeypatch):
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        pytest.skip("needs ffmpeg")

    src = small_video(folders["videos"][0])
    monkeypatch.setattr(export_queue, "run_leak_check", lambda *args, **kwargs: None)  # cancelled during the check
    row = make_row(src)
    queue._export(row, PauseStop())

    assert row["status"] == "cancelled", row
    assert saved_files(folders["videos"][1]) == [], "an unchecked saved video was left behind"


def test_a_failed_check_after_saving_removes_the_file_and_says_not_saved(queue, folders, monkeypatch):
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        pytest.skip("needs ffmpeg")

    src = small_video(folders["videos"][0])

    def broken_check(path):
        raise RuntimeError("check broke")

    monkeypatch.setattr(core, "check_saved", broken_check)
    row = make_row(src)
    queue._export(row, PauseStop())

    assert row["status"] == "failed"
    assert "not saved" in row["receipt"]["error"]
    assert saved_files(folders["videos"][1]) == [], "the receipt says 'not saved' but a file is there"


def test_an_error_after_the_final_name_is_given_removes_the_file(queue, folders, monkeypatch):
    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        pytest.skip("needs ffmpeg")

    src = small_video(folders["videos"][0])

    def fake_process(path, output_dir, s, log, progress, stop, analysis=None, edits=None, report=None, extras=None):
        # the saved file got its final name, then the step after it failed (as when the temporary video's removal fails)
        out = Path(output_dir) / "IMG_0001.mp4"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"\x00" * 16)
        assert report is not None
        report["path"] = out  # (the engine records the file as soon as it has its final name: video_io)
        raise OSError("disk hiccup")

    monkeypatch.setattr(core, "process_video", fake_process)
    row = make_row(src)
    queue._export(row, PauseStop())

    assert row["status"] == "failed"
    assert "not saved" in row["receipt"]["error"]
    assert saved_files(folders["videos"][1]) == [], "the receipt says 'not saved' but a file is there"


def test_an_error_removes_only_the_file_this_export_saved(queue, folders, monkeypatch):
    """Another new result in Output (the workspace saves there too) is never removed by a failed queue export."""

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        pytest.skip("needs ffmpeg")
    src = small_video(folders["videos"][0])
    other = Path(folders["videos"][1]) / "IMG_0002.mp4"

    def fake_process(path, output_dir, s, log, progress, stop, analysis=None, edits=None, report=None, extras=None):
        other.parent.mkdir(parents=True, exist_ok=True)
        other.write_bytes(b"\x00" * 16)  # saved meanwhile by someone else
        raise OSError("disk hiccup")

    monkeypatch.setattr(core, "process_video", fake_process)
    row = make_row(src)
    queue._export(row, PauseStop())

    assert row["status"] == "failed"
    assert other.exists(), "a failed export deleted another result"


def test_a_worker_waiting_on_the_interface_thread_ends_when_the_app_closes(monkeypatch):
    """The interface never answers (on_ui does nothing): the worker still ends once the queue is shut down."""
    before = set(threading.enumerate())
    monkeypatch.setattr(export_queue, "on_ui", lambda fn: None)
    q = export_queue.ExportQueue(FakeStudio(), FakeThumbs())
    workers = [t for t in threading.enumerate() if t not in before and t.name == "export"]
    assert len(workers) == 1
    time.sleep(1.2)  # (the worker's first wait is 0.5 s): now it is waiting for the interface thread
    q.shutdown()
    workers[0].join(timeout=5)
    assert not workers[0].is_alive(), "the worker waits for the interface thread forever"


def test_running_ends_when_the_last_row_is_removed(queue):
    queue._running = True
    queue._maybe_finished()  # no row left at all (the worker's check, after the last row was removed)
    assert queue.running is False, "the queue still says it is running with no rows"


def test_a_cancel_after_the_export_is_done_keeps_the_checked_file(folders, monkeypatch):
    """Cancel pressed at 99%: the worker already decided "done" (saved AND checked), the UI thread's finish() runs
    later. The good result must stay, and the row must not say cancelled."""

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        pytest.skip("needs ffmpeg")
    later: list = []
    monkeypatch.setattr(export_queue, "on_ui", later.append)  # the interface thread runs after the worker
    monkeypatch.setattr(export_queue, "background", lambda fn, *args, name=None: None)
    q = export_queue.ExportQueue(FakeStudio(), FakeThumbs())
    try:
        q.studio.prefs["leak_check"] = False  # (fast: the check itself is not what this tests)
        src = small_video(folders["videos"][0])
        stop = PauseStop()
        row = make_row(src)
        q._export(row, stop)
        stop.cancel()  # too late: the export is done
        for fn in later:
            fn()
    finally:
        q.shutdown()
    assert row["status"] != "cancelled", "a cancel after the export was done threw the result away"
    assert [p.suffix for p in saved_files(folders["videos"][1])] == [".mp4"], "the checked result was deleted"


def test_a_failed_export_leaves_no_caption_files_behind(queue, folders, monkeypatch):
    """The .srt / .vtt are written next to the video before the speech check: if a later step fails, they go with
    the video (a "not saved" receipt with transcript files named like a result would be wrong)."""

    from engine.common import find_ffmpeg

    if find_ffmpeg() is None:
        pytest.skip("needs ffmpeg")
    src = small_video(folders["videos"][0])

    def fake_process(path, output_dir, s, log, progress, stop, analysis=None, edits=None, report=None, extras=None):
        out = Path(output_dir) / "IMG_0003.mp4"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"\x00" * 16)
        out.with_suffix(".srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nhello\n", encoding="utf-8")
        out.with_suffix(".vtt").write_text("WEBVTT\n", encoding="utf-8")
        assert report is not None
        report["path"] = out
        raise RuntimeError("the speech check failed")

    monkeypatch.setattr(core, "process_video", fake_process)
    row = make_row(src)
    queue._export(row, PauseStop())
    assert row["status"] == "failed"
    assert saved_files(folders["videos"][1]) == [], "caption files stayed behind a 'not saved' receipt"
