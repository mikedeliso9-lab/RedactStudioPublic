"""Thread safety in the engine: the crop detectors are one per thread, render.measure() puts the
OpenCL switch back as it was (and never divides by zero), a card error falls back to the processor, and two threads
loading the Whisper model at once load it once. Synthetic data only; the Whisper model is replaced by a fake.

Run:  .venv\\Scripts\\python tests/test_engine_threads.py [words in test names]
"""

import importlib
import os
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from hard_exit import hard_exit  # noqa: E402

os.environ.setdefault("REDACTSTUDIO_SOUND", "null")
os.environ["REDACTSTUDIO_DATA"] = tempfile.mkdtemp(prefix="rs_test_threads_")  # never the user's real folders

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from engine import render, tracking, transcribe  # noqa: E402

tests = []


def test(fn):
    tests.append(fn)
    return fn


def run_together(fns) -> list[Any]:
    """Start every function on its own thread at the same moment; return their results in order."""
    barrier = threading.Barrier(len(fns))
    results: list[Any] = [None] * len(fns)
    errors: list[BaseException] = []

    def runner(i, fn):
        try:
            barrier.wait()
            results[i] = fn()
        except BaseException as e:  # noqa: BLE001 - reported below
            errors.append(e)

    threads = [threading.Thread(target=runner, args=(i, fn)) for i, fn in enumerate(fns)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    if errors:
        raise errors[0]
    return results


# ---------- 1. the crop detectors ----------


@test
def crop_detectors_are_one_per_thread():
    def ask():
        # Keep the object: an id is only unique while its object is alive
        return [tracking._crop_detectors.get(64, 64)]

    # One thread after the other (so the result does not depend on a race): the second thread must still get its
    # own detector, not the one the first thread was given
    a = run_together([ask])[0]
    b = run_together([ask])[0]
    assert a[0] is not b[0], "two threads got the same face detector (OpenCV's detectors are not thread-safe)"


@test
def one_thread_gets_the_same_crop_detector_back():
    first = tracking._crop_detectors.get(96, 80)
    again = tracking._crop_detectors.get(96, 80)
    assert first is again, "a thread should keep and reuse its own detector"


# ---------- 2. render.measure and the card ----------


@test
def measure_leaves_opencl_as_it_was():
    before = cv2.ocl.useOpenCL()
    try:
        cv2.ocl.setUseOpenCL(False)
        times = render.measure(1)
        assert cv2.ocl.useOpenCL() is False, "measure() switched OpenCL on for the whole app"
        assert times["cpu"] is not None and times["cpu"] > 0
        cv2.ocl.setUseOpenCL(True)
        render.measure(1)
        assert cv2.ocl.useOpenCL() is True, "measure() did not restore OpenCL to on"
    finally:
        cv2.ocl.setUseOpenCL(before)


@test
def measure_survives_zero_frames():
    before = cv2.ocl.useOpenCL()
    try:
        times = render.measure(0)  # used to divide by zero
        assert times["cpu"] is not None and times["cpu"] > 0
        assert times["faster"] in ("cpu", "gpu")
        assert cv2.ocl.useOpenCL() == before
    finally:
        cv2.ocl.setUseOpenCL(before)


@test
def a_card_error_falls_back_to_the_processor():
    img = np.full((120, 160, 3), 90, np.uint8)
    expected = cv2.resize(img, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    real_umat = cv2.UMat

    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise cv2.error("simulated card failure")

    try:
        with mock.patch.object(cv2, "UMat", broken):
            out = render._accel("resize", img, None, 0.5, cv2.INTER_AREA)
            assert np.array_equal(out, expected), "the fallback must give the processor's picture"
            # After one failure every later step goes straight to the processor (no card call at all)
            blurred = render._accel("blur", img, 2.0)
            assert np.array_equal(blurred, cv2.GaussianBlur(img, (0, 0), 2.0))
        flag = getattr(render, "_ACCEL_FAILED", {})
        assert flag.get("failed") is True, "a card error must be remembered"
    finally:
        getattr(render, "_ACCEL_FAILED", {}).update(failed=False)
        cv2.UMat = real_umat


# ---------- 3. the Whisper model ----------


class FakeWhisper:
    """A stand-in for faster_whisper.WhisperModel: slow to build, counts how often it is built."""

    builds = 0
    lock = threading.Lock()

    def __init__(self, *_args: Any, **_kwargs: Any) -> None:
        time.sleep(0.4)  # a real load takes seconds: the other thread must arrive meanwhile
        with FakeWhisper.lock:
            FakeWhisper.builds += 1


@test
def load_model_from_two_threads_loads_once():
    fake = mock.MagicMock()
    fake.WhisperModel = FakeWhisper
    FakeWhisper.builds = 0
    with mock.patch.dict(sys.modules, {"faster_whisper": fake}), mock.patch.dict(transcribe._MODEL, clear=True):
        model_dir = Path(tempfile.mkdtemp(prefix="rs_fake_model_"))
        results = run_together([lambda: transcribe.load_model(model_dir), lambda: transcribe.load_model(model_dir)])
    assert FakeWhisper.builds == 1, f"the model was loaded {FakeWhisper.builds} times"
    assert results[0] is results[1], "both threads should get the same loaded model"


@test
def offline_switches_are_set_when_transcribe_is_imported():
    keys = ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_DATASETS_OFFLINE", "HF_HUB_DISABLE_TELEMETRY")
    saved = {k: os.environ.pop(k, None) for k in keys}
    try:
        importlib.reload(transcribe)  # runs the module body again, as a fresh import does
        for k in keys:
            assert os.environ.get(k) == "1", f"{k} is not set after importing engine.transcribe"
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


if __name__ == "__main__":
    failed = 0
    only = sys.argv[1:]
    chosen = [fn for fn in tests if not only or any(o in fn.__name__ for o in only)]
    for fn in chosen:
        try:
            fn()
            print("PASS", fn.__name__, flush=True)
        except Exception:
            failed += 1
            print("FAIL", fn.__name__, flush=True)
            traceback.print_exc()
    print()
    print(f"{len(chosen) - failed} of {len(chosen)} passed")
    hard_exit(1 if failed else 0)
