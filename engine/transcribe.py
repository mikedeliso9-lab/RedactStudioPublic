"""Transcription on this computer: faster-whisper with the Whisper MEDIUM model (CTranslate2 format, int8 on the CPU),
with a time for every word and automatic language detection (or a chosen language).

The model is loaded ONLY from the local models/whisper-medium folder, with every download switched off: nothing is
ever fetched. The transcript stays in memory (a list of Words); nothing is written to disk."""

from __future__ import annotations

import os
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

from engine.captions import Word
from engine.common import FROZEN, RESOURCE_DIR, PathLike, no_socket_probe

MODEL_DIR = RESOURCE_DIR / "models" / "whisper-medium"
LANGUAGES = {  # the languages offered in the app (Whisper knows ~100; these are the common ones)
    "": "Find automatically",
    "en": "English",
    "nl": "Dutch",
    "de": "German",
    "fr": "French",
    "es": "Spanish",
    "it": "Italian",
    "pt": "Portuguese",
    "pl": "Polish",
    "tr": "Turkish",
    "ar": "Arabic",
    "zh": "Chinese",
    "ja": "Japanese",
}


def offline():
    """Make sure no library behind faster-whisper tries the network (set before the model is loaded)."""
    for key in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_DATASETS_OFFLINE", "HF_HUB_DISABLE_TELEMETRY"):
        os.environ[key] = "1"


def without_pyav() -> None:
    """faster-whisper imports PyAV (`av`) only to decode a sound FILE; RedactStudio decodes the sound itself with the
    bundled FFmpeg and hands over samples, so PyAV is never called. The builds leave PyAV out (its wheel carries a
    second FFmpeg, with the GPL x264 / x265 encoders, ~80 MB): without it, a stand-in lets faster-whisper import,
    and refuses any use (never reached)."""
    import importlib.util
    import sys
    import types

    if "av" in sys.modules or importlib.util.find_spec("av") is not None:
        return
    stand_in = types.ModuleType("av")
    stand_in.__doc__ = "A stand-in: RedactStudio never decodes sound with PyAV (engine/transcribe.py)."

    def refuse(name: str):
        raise RuntimeError(f"PyAV is not part of RedactStudio (av.{name}): sound is decoded with FFmpeg")

    stand_in.__getattr__ = refuse  # type: ignore[attr-defined]  (module-level __getattr__, PEP 562)
    sys.modules["av"] = stand_in


offline()  # at import too: the switches are set before huggingface_hub can be imported anywhere (idempotent)
_CUDA_LOCK = threading.Lock()  # the CUDA check, once (the DLL folders are added to PATH exactly once)
_LOCK = threading.RLock()  # one load at a time: the model (about 0.8 GB) and the CUDA check are loaded once


def available(model_dir: PathLike = MODEL_DIR) -> bool:
    """True if the captions pack is installed: the Whisper model, and the libraries (not in a build without it)."""
    import importlib.util

    d = Path(model_dir)
    model = (d / "model.bin").exists() and (d / "config.json").exists()
    return model and importlib.util.find_spec("faster_whisper") is not None


_MODEL = {}


@dataclass(frozen=True)
class Backend:
    """How the model runs. The model is always Whisper MEDIUM (the same weights), beam 5."""

    device: str = "cpu"  # "cpu" or "cuda" (an NVIDIA graphics card)
    compute_type: str = "int8"  # "int8" on the CPU, "float16" on CUDA
    batched: bool = False  # faster-whisper's BatchedInferencePipeline (several stretches of speech at once)
    batch_size: int = 8
    threads: int = 0  # CPU threads; 0 = one fewer than the logical processors (the app passes its physical cores)

    def words(self) -> str:
        """The backend in plain words (Settings > Captions)."""
        return "Using NVIDIA graphics" if self.device == "cuda" else "Using the processor"


CPU = Backend()


def cuda_folders() -> list[Path]:
    """Folders holding NVIDIA's CUDA libraries for the speech model (cuBLAS, cuDNN): the installer's optional part
    "Faster captions on NVIDIA graphics" (RESOURCE_DIR/cuda), or in development NVIDIA's pip packages."""
    found = []
    packaged = RESOURCE_DIR / "cuda"
    if (packaged / "cublas64_12.dll").exists():
        found.append(packaged)
    if FROZEN:  # the packaged app loads only its own copy, never libraries from other folders on the computer
        return found
    import site

    for root in site.getsitepackages() + [site.getusersitepackages()]:
        nv = Path(root) / "nvidia"
        if nv.is_dir():
            found += [b for b in sorted(nv.glob("*/bin")) if b.is_dir()]
    return found


_CUDA = {}


def cuda_ready() -> bool:
    """True if an NVIDIA graphics card with a working driver AND the CUDA libraries are here (checked once). The
    library folders are made known to Windows' DLL search first."""
    if "ok" in _CUDA:  # (known: no lock, so the interface never waits while a model loads under _LOCK)
        return _CUDA["ok"]
    with _CUDA_LOCK:  # (its own lock: the first check never waits for a model load either)
        if "ok" not in _CUDA:
            _CUDA["ok"] = _probe_cuda()
        return _CUDA["ok"]


def _probe_cuda() -> bool:
    """The CUDA check itself (called once, under _LOCK: the DLL folders are added to PATH exactly once)."""
    ok = False
    try:
        folders = cuda_folders()
        if any((f / "cublas64_12.dll").exists() for f in folders):
            for f in folders:
                if hasattr(os, "add_dll_directory"):
                    os.add_dll_directory(str(f))
                os.environ["PATH"] = str(f) + os.pathsep + os.environ.get("PATH", "")
            import ctranslate2

            ok = ctranslate2.get_cuda_device_count() > 0
    except Exception:
        ok = False
    return ok


def choose(prefer_gpu: bool = True) -> Backend:
    """The backend to use: the NVIDIA graphics card when it is there and allowed (Settings > Captions), else the
    processor. (What each one does to speed and accuracy: benchmarks/captions_bench.py.)"""
    if prefer_gpu and cuda_ready():
        return Backend(device="cuda", compute_type="float16")
    return CPU


def load_model(model_dir: PathLike = MODEL_DIR, threads: int | None = None, backend: Backend | None = None):
    """The Whisper model, loaded once per backend (local files only). A graphics card that fails to load it falls
    back to the processor. Thread-safe: two calls at once wait for one load and share its result."""
    offline()
    with _LOCK:
        if backend is None and not threads:  # (any copy on the processor will do: the speech check after an export)
            for k, m in _MODEL.items():
                if k[0] == str(model_dir) and k[1] == "cpu":
                    return m
        backend = backend or CPU
        if threads:
            backend = Backend(**{**backend.__dict__, "threads": threads})
        key = (str(model_dir), backend.device, backend.compute_type, backend.threads)
        if key not in _MODEL:
            # One copy per device (about 0.8 GB each): a new thread count replaces the old copy
            for old in [k for k in _MODEL if k[1] == backend.device]:
                del _MODEL[old]
            no_socket_probe()
            without_pyav()
            from faster_whisper import WhisperModel

            try:
                _MODEL[key] = WhisperModel(
                    str(model_dir),
                    device=backend.device,
                    compute_type=backend.compute_type,
                    cpu_threads=backend.threads or max(1, (os.cpu_count() or 4) - 1),  # one core stays free (interface)
                    local_files_only=True,
                )
            except Exception:
                if backend.device == "cpu":
                    raise
                _CUDA["ok"] = False  # the card can't run it: the processor from now on
                return load_model(model_dir, threads, CPU)  # (re-entrant: _LOCK is an RLock)
        return _MODEL[key]


class _Options(TypedDict):
    """The keyword arguments shared by both faster-whisper calls below (typed, so each one is checked)."""

    language: str | None
    word_timestamps: bool
    vad_filter: bool
    beam_size: int


def transcribe(
    path: PathLike,
    language: str = "",
    progress: Callable[[float], None] | None = None,
    stop=None,
    model_dir: PathLike = MODEL_DIR,
    partial: Callable[[list[Word]], None] | None = None,
    backend: Backend | None = None,
) -> tuple[list[Word], str] | None:
    """All spoken words of a video (or sound file) with their times, and the language. None if stopped.
    progress(0-1) follows the time of the last segment heard. partial(words so far) after each segment (a copy),
    so captions can fill in while the rest is still being heard; it changes nothing in the result."""
    backend = backend or CPU
    model = load_model(model_dir, backend=backend)
    # The sound is decoded with the bundled FFmpeg (16 kHz mono, in memory) and handed over as samples
    from engine.speech import read_audio

    samples = read_audio(path, rate=16000, channels=1)
    if samples is None:
        return [], ""
    options: _Options = {
        "language": language or None,
        "word_timestamps": True,
        "vad_filter": True,  # skip long silences (faster, fewer invented words in quiet parts)
        "beam_size": 5,
    }
    if backend.batched:
        without_pyav()
        from faster_whisper import BatchedInferencePipeline

        segments, info = BatchedInferencePipeline(model).transcribe(
            samples[:, 0], batch_size=backend.batch_size, **options
        )
    else:
        segments, info = model.transcribe(
            samples[:, 0],
            condition_on_previous_text=False,
            **options,  # fewer repeated lines on long videos
        )
    total = max(1e-6, float(info.duration or 0.0))
    words: list[Word] = []
    for seg in segments:  # a generator: the work happens while we read it
        if stop is not None and stop.is_set():
            return None
        for w in seg.words or []:
            words.append(Word(w.word, float(w.start), float(w.end), float(w.probability)))
        if partial is not None and seg.words:
            partial(list(words))
        if progress:
            progress(min(1.0, float(seg.end) / total))
    if progress:
        progress(1.0)
    return words, info.language
