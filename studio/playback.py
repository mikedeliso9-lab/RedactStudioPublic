"""Playback while editing: smooth pictures and sound (docs/decisions/playback.md).

- The picture: ONE decoder thread reads frames ahead (on the CPU; hardware decoding only when the CPU can't keep up),
  a few worker threads redact them through engine/render.py (the ONE render path: the same pictures as the preview
  and the export), and the presenter (this player's own thread) hands each finished picture to the interface at its
  time. A frame that is late is dropped (the last redacted picture stays on screen); a frame is NEVER shown before it
  went through the redaction.
- The sound: the bundled FFmpeg decodes it in blocks from the play position (48 kHz floats, as the export), each
  block is changed by engine/speech.py exactly as the export changes that part (muted / bleeped words, voice
  disguise, silence), and it plays through the default output device. The sound card's clock is the master: the
  picture follows it. No sound track (or no output device): the system clock.
- Memory: a few frames and about two seconds of sound are kept, never more; nothing is written to the disk.
- Privacy: the sound library (sounddevice, PortAudio) is imported only when sound starts and opens an OUTPUT stream
  only. No input device is ever opened."""

from __future__ import annotations

import collections
import os
import queue
import subprocess
import threading
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

import core
from engine import render, speech
from engine.common import FFMPEG_PIPE_INPUT, SOUND_ON_PICTURE_CLOCK, ffmpeg_input, find_ffmpeg

from .frames import qimage_from_bgr

RATE = speech.RATE  # 48 kHz, stereo, float32: the same samples as the export
BLOCK = RATE // 20  # 50 ms of sound per block
SOUND_AHEAD = 2.0  # seconds of sound decoded ahead, at most
QUALITIES = {"full": 1.0, "half": 0.5, "quarter": 0.25}


def workers():
    """Threads that redact frames side by side (OpenCV works outside Python's lock)."""
    return max(2, min(6, (os.cpu_count() or 4) // 3))


def tempo_chain(rate):
    """FFmpeg filters that change the speed and keep the pitch (no chipmunk voices): atempo takes 0.5 to 2 per step."""
    steps, r = [], float(rate)
    while r > 2.0:
        steps.append("atempo=2.0")
        r /= 2.0
    while r < 0.5:
        steps.append("atempo=0.5")
        r /= 0.5
    steps.append(f"atempo={r:.6f}")
    return ",".join(steps)


def _popen(cmd, stdin=None):
    return subprocess.Popen(
        cmd,
        stdin=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _end(proc: subprocess.Popen[bytes]) -> None:
    """Stop one FFmpeg process: kill it (which also ends any read or write still waiting on its pipes), close its
    pipes, then wait for it to exit (at most 5 s). Errors are ignored: the process is gone either way."""
    try:
        proc.kill()
    except Exception:
        pass
    for pipe in (proc.stdin, proc.stdout, proc.stderr):
        if pipe is not None:
            try:
                pipe.close()
            except Exception:
                pass
    try:
        proc.wait(timeout=5)
    except Exception:
        pass


class SoundOut:
    """Where the sound goes. The default output device through sounddevice (imported here, at the first sound), or,
    with REDACTSTUDIO_SOUND=null (the tests: nothing is heard at night), a silent device that takes the samples at real
    speed (it keeps nothing: the tests read Sound.tap; keeping every block grew the memory ~0.4 MB a second)."""

    def __init__(self, callback):
        self.callback = callback
        self.stream = None
        self.null = os.environ.get("REDACTSTUDIO_SOUND", "") == "null"
        self.alive = False

    def start(self):
        self.alive = True
        if self.null:
            threading.Thread(target=self._null_run, daemon=True, name="sound-null").start()
            return
        import sounddevice  # PortAudio starts here (never at app start)

        self.stream = sounddevice.OutputStream(
            samplerate=RATE, channels=2, dtype="float32", blocksize=BLOCK // 2, callback=self._device_callback
        )
        self.stream.start()

    def _device_callback(self, outdata, frames, info, status):
        latency = max(0.0, float(info.outputBufferDacTime - info.currentTime)) if info.outputBufferDacTime else 0.0
        self.callback(outdata, frames, latency)

    def _null_run(self):
        n = BLOCK // 2
        due = time.perf_counter()
        while self.alive:
            out = np.zeros((n, 2), np.float32)
            self.callback(out, n, 0.0)
            due += n / RATE
            time.sleep(max(0.0, due - time.perf_counter()))

    def stop(self):
        self.alive = False
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None


class Sound:
    """The sound of a video from `start` seconds at `rate`, changed by `plan` exactly as the export changes it.
    clock() is the time in the video being heard now (None until the first sample is heard)."""

    def __init__(self, path, start, rate=1.0, plan=None, volume=lambda: 1.0, length=None):
        self.path, self.start_at, self.rate, self.plan, self.volume = str(path), float(start), float(rate), plan, volume
        self.length = None if length is None else int(length * RATE)  # samples, or None: to the end
        self.blocks = collections.deque()
        self.cond = threading.Condition()
        self.buffered = 0
        self.ended = False
        self.alive = True
        self.lock = threading.Lock()  # guards procs and closed (FFmpeg starts and close() can run on different threads)
        self.closed = False  # once True no FFmpeg process is started again
        self.procs: list[subprocess.Popen[bytes]] = []
        self.played = 0  # samples given to the device (output samples: after any speed change)
        self.stamp = None  # (perf_counter at the device's request, samples given before it, latency)
        self.out = None
        self.error = None
        self.tap = None  # the tests set a list here
        self.first = self._probe()

    def _probe(self):
        """The first block of sound, or None: no sound track (or FFmpeg missing) -> the system clock."""
        self.ffmpeg = find_ffmpeg()
        if self.ffmpeg is None:
            return None
        self.source = self._source_cmd(disguised=False)
        proc = self._start(self.source)
        if proc is None:  # closed before it started (cannot happen here: nothing has closed this sound yet)
            return None
        self.proc = proc
        first = self.proc.stdout.read(BLOCK * 8)  # pyright: ignore[reportOptionalMemberAccess] _popen always makes the pipe
        if not first:
            self.close()
            return None
        return first

    def _source_cmd(self, disguised):
        cmd = [self.ffmpeg, "-v", "error", "-nostdin", "-ss", f"{self.start_at:.6f}", *ffmpeg_input(self.path), "-vn"]
        if disguised:
            assert self.plan is not None  # the disguised source is only asked for with a plan
            cmd += ["-af", SOUND_ON_PICTURE_CLOCK + "," + speech.disguise_chain(self.plan.pitch, self.plan.formant)]
        else:
            cmd += ["-af", SOUND_ON_PICTURE_CLOCK]
        return cmd + ["-ac", "2", "-ar", str(RATE), "-f", "f32le", "-"]

    def _start(self, cmd: Sequence[str | None], stdin: int | None = None) -> subprocess.Popen[bytes] | None:
        """Start one FFmpeg process and keep it for close(). None (nothing started) once the sound is closed: the check
        and the start happen under the lock, so a process can never start after close() has taken the list."""
        with self.lock:
            if self.closed:
                return None
            proc = _popen(cmd, stdin=stdin)
            self.procs.append(proc)
            return proc

    @property
    def has_sound(self):
        return self.first is not None

    def begin(self):
        """Start decoding and playing. False if no sound can be played (then the picture uses the system clock)."""
        if not self.has_sound:
            return False
        threading.Thread(target=self._decode, daemon=True, name="sound-decode").start()
        try:
            self.out = SoundOut(self._fill)
            self.out.start()
        except Exception as error:  # no output device, a broken driver: play without sound
            self.error = str(error)
            self.close()
            return False
        return True

    # ---------- decoding, changing, speed ----------
    def _decode(self):
        p = self.plan if (self.plan is not None and self.plan.changes_audio()) else None
        disguised = None
        if p is not None and p.disguise:
            disguised = self._start(self._source_cmd(disguised=True))  # None once closed: the change is skipped
        tempo = None
        if abs(self.rate - 1.0) > 1e-6:
            tempo = self._start([self.ffmpeg, "-v", "error", "-f", "f32le", "-ar", str(RATE), "-ac", "2", *FFMPEG_PIPE_INPUT,
                                 "-af", tempo_chain(self.rate), "-f", "f32le", "-"], stdin=subprocess.PIPE)  # fmt: skip
            if tempo is not None:
                threading.Thread(target=self._read_tempo, args=(tempo,), daemon=True, name="sound-tempo").start()
        at = int(round(self.start_at * RATE))  # where the next block is in the whole sound (samples)
        pending = self.first
        try:
            while self.alive:
                raw = pending if pending is not None else self.proc.stdout.read(BLOCK * 8)  # pyright: ignore[reportOptionalMemberAccess] _popen always makes the pipe
                pending = None
                if not raw:
                    break
                block = np.frombuffer(raw[: len(raw) // 8 * 8], np.float32).reshape(-1, 2).copy()
                if self.length is not None:  # a short snippet (dragging the playhead): fade out at its end
                    left = self.length - (at - int(round(self.start_at * RATE)))
                    if left <= 0:
                        break
                    block = block[:left]
                    if len(block) == left:
                        k = min(len(block), RATE // 100)
                        block[-k:] *= np.linspace(1, 0, k, dtype=np.float32)[:, None]
                if p is not None:
                    block = self._change(block, at, p, disguised)
                at += len(block)
                if tempo is not None:
                    try:
                        tempo.stdin.write(block.tobytes())  # pyright: ignore[reportOptionalMemberAccess] _popen always makes the pipe
                    except (BrokenPipeError, OSError, ValueError):  # (ValueError: close() shut the pipe)
                        break
                else:
                    self._put(block)
        except (OSError, ValueError):  # a pipe that close() shut while this thread read it: normal at the end
            if self.alive:
                raise
        finally:
            if tempo is not None:
                try:
                    tempo.stdin.close()  # pyright: ignore[reportOptionalMemberAccess] _popen always makes the pipe
                except OSError:
                    pass
            else:
                with self.cond:
                    self.ended = True
                    self.cond.notify_all()

    def _change(self, block, at, p, disguised):
        """One block, changed as the export changes the same samples (engine/speech.py, apply_plan's order)."""
        if p.disguise and disguised is not None:  # disguise first, then silence: a silenced stretch stays silent
            got = disguised.stdout.read(len(block) * 8)
            changed = np.frombuffer(got[: len(got) // 8 * 8], np.float32).reshape(-1, 2)
            if len(changed) < len(block):
                changed = np.concatenate([changed, np.zeros((len(block) - len(changed), 2), np.float32)])
            block = speech.blend_disguise(block, changed, p.disguise_ranges, start=at, total=1 << 62)
        if p.silence:
            block = speech.silence(block, p.silence_ranges, start=at)
        if p.redact:
            block = speech.redact_words(block, p.redact, p.mode, start=at, total=1 << 62)
        return block

    def _read_tempo(self, proc):
        try:
            while self.alive:
                raw = proc.stdout.read(BLOCK * 8)
                if not raw:
                    break
                self._put(np.frombuffer(raw[: len(raw) // 8 * 8], np.float32).reshape(-1, 2).copy())
        except (OSError, ValueError):  # the pipe close() shut while this thread read it
            if self.alive:
                raise
        finally:
            with self.cond:
                self.ended = True
                self.cond.notify_all()

    def _put(self, block):
        with self.cond:
            while self.alive and self.buffered > SOUND_AHEAD * RATE:
                self.cond.wait(0.1)
            self.blocks.append(block)
            self.buffered += len(block)
            self.cond.notify_all()

    # ---------- the device asks for samples (its own thread) ----------
    def _fill(self, out, frames, latency):
        now = time.perf_counter()
        given = 0
        with self.cond:
            while given < frames and self.blocks:
                b = self.blocks[0]
                take = min(frames - given, len(b))
                out[given : given + take] = b[:take]
                if take == len(b):
                    self.blocks.popleft()
                else:
                    self.blocks[0] = b[take:]
                self.buffered -= take
                given += take
            self.cond.notify_all()
        if given < frames:
            out[given:] = 0  # ran dry: silence, and the clock waits (it counts only real samples)
        v = float(self.volume())
        if v != 1.0:
            out *= v
        if self.tap is not None:  # the tests: exactly the samples played
            self.tap.append(out[:given].copy())
        self.stamp = (now, self.played, latency)
        self.played += given

    def clock(self):
        """The time in the video being heard now, or None before the first sample is heard."""
        s = self.stamp
        if s is None:
            return None
        at, before, latency = s
        heard = before / RATE - latency + (time.perf_counter() - at)
        if heard < 0:
            return None
        heard = min(heard, self.played / RATE)  # never past what was really played (it waits when the sound runs dry)
        return self.start_at + heard * self.rate

    def drained(self):
        with self.cond:
            return self.ended and not self.blocks

    def close(self):
        self.alive = False
        with self.cond:
            self.cond.notify_all()
        if self.out is not None:
            self.out.stop()
        with self.lock:  # from now on _start starts nothing; the list is taken once
            self.closed = True
            procs, self.procs = self.procs, []
        for p in procs:
            _end(p)


class Capture:
    """Reads frames in order, with each frame's time (for videos whose frame rate varies). Starts on the CPU; if
    decoding the first frames is too slow for the frame rate, it goes on with hardware decoding (same frames)."""

    PROBE = 20

    def __init__(self, path, start, fps):
        self.path, self.fps = str(path), fps
        self.hardware = False
        self.tonemapped = False
        self.times = []
        self.cap = self._open([], start)

    def _open(self, params, index):
        from engine.hdr import ToneMapped, open_video

        cap = open_video(self.path, cv2.CAP_FFMPEG, params) if params else open_video(self.path)
        if isinstance(cap, ToneMapped):
            self.tonemapped = True  # (HDR: FFmpeg tone-maps it; never switched to OpenCV's hardware decoding)
        if index > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, index)
        return cap

    def read(self, index):
        t0 = time.perf_counter()
        ok, frame = self.cap.read()
        if not ok:
            return None, None
        ms = self.cap.get(cv2.CAP_PROP_POS_MSEC)
        took = time.perf_counter() - t0
        if not self.hardware and not self.tonemapped and len(self.times) < self.PROBE:
            self.times.append(took)
            if len(self.times) == self.PROBE and sorted(self.times)[self.PROBE // 2] > 0.8 / self.fps:
                self._go_hardware(index + 1)
        return frame, (ms / 1000.0 if ms and ms > 0 else index / self.fps)

    def _go_hardware(self, next_index):
        if self.hardware or self.tonemapped:
            return
        try:
            cap = self._open([cv2.CAP_PROP_HW_ACCELERATION, cv2.VIDEO_ACCELERATION_ANY], next_index)
            if cap.isOpened() and cap.get(cv2.CAP_PROP_HW_ACCELERATION) > 0:
                self.cap.release()
                self.cap, self.hardware = cap, True
            else:
                cap.release()
        except cv2.error:
            pass

    def release(self):
        self.cap.release()


class ProxyCapture:
    """Frames from a finished proxy, in order (decrypted chunk by chunk): no seeking in the original."""

    hardware = False

    def __init__(self, proxy, fps):
        self.proxy, self.fps = proxy, fps

    def read(self, index):
        frame = self.proxy.frame(index)
        return (frame, index / self.fps) if frame is not None else (None, None)

    def release(self):
        pass


class Player:
    """Plays a video from a frame, redacted as it will be saved, with its sound. Each frame uses the choices of that
    moment (live()). show(index, picture, revealed, hidden) gets each frame (on this player's thread); ended(player,
    last, shown, seconds) when it stops. Measures what the benchmark and the quality setting need."""

    def __init__(self, path, analysis, start, rate, side, live, show, ended, sound=None, quality="auto", until=None,
                 proxy=None):  # fmt: skip
        self.path, self.analysis, self.start, self.rate = path, analysis, start, rate
        self.side, self.live, self.show, self.ended = side, live, show, ended
        self.sound_for = sound  # sound(t) -> a Sound from t seconds (the first frame's own time), or None: no sound
        self.quality = quality
        self.until = until  # stop before this frame (a loop's end), or None: the end of the analysis
        self.proxy = proxy  # a finished proxy (studio/proxies.py): frames from it (quick for 4K and HDR), or None
        self.scale = QUALITIES.get(quality, 1.0)  # Automatic starts at full quality
        self.sound = None
        self._sys = None
        self.alive = True
        self.dropped = 0
        self.offsets = collections.deque(maxlen=3000)  # (clock - frame time) of the recent frames shown, s
        self.hardware = False
        threading.Thread(target=self.run, daemon=True, name="player").start()

    def stop(self):
        self.alive = False

    def clock(self):
        """The time in the video now: the sound being heard, or (no sound) the system clock from the first frame."""
        if self.sound is not None:
            return self.sound.clock()
        if self._sys is None:
            return None
        at, t0 = self._sys
        return t0 + (time.perf_counter() - at) * self.rate

    # ---------- one frame, on a worker ----------
    def _work(self, index, frame, scale):
        live = self.live()
        w, h = self.analysis.size
        k = min(1.0, self.side / max(w, h, 1)) * scale
        src = frame.shape[1] / w if w and frame.shape[1] < w else 1.0  # (a proxy's frame: smaller than the video)
        k = min(1.0, k / src)  # (of this frame: a proxy's frame is shown at its own size at most)
        if live["reveal"]:
            small = render.shrink(frame, k)
        else:  # the ONE render path, as in the preview and the export (engine/render.py)
            scene = render.Scene(live["s"], analysis=self.analysis, edits=live["edits"], overlay=live.get("captions"),
                                 crop=live.get("crop"))  # fmt: skip
            done = render.render(frame, scene, index, k, src)
            small = done.picture
            # (scrubbing back over it is instant; a stopped player stores nothing: its file may be another now)
            if self.alive and live.get("cache") is not None and scale == 1.0 and src == 1.0:
                cache, doc_id, side, state = live["cache"]
                hidden_now = sum(1 for c in done.covers if c.shape == "face")  # (as the preview counts)
                cache.put((doc_id, index, side, state), small, (done.redacted, hidden_now))
        hidden = len(core.hidden_boxes(self.analysis, index, live["s"], live["edits"]))
        return qimage_from_bgr(small), live["reveal"], hidden

    def run(self):
        fps = getattr(self.analysis, "fps", None) or 30.0
        frame_time = 1.0 / (fps * max(self.rate, 1e-6))
        stop_at = self.analysis.stop if self.until is None else min(self.analysis.stop, self.until)
        items = queue.Queue(workers() + 2)  # (index, time in the video, future): bounded
        pool = ThreadPoolExecutor(workers(), thread_name_prefix="player-render")
        proxy = self.proxy
        began = time.perf_counter()
        try:
            capture = ProxyCapture(proxy, fps) if proxy is not None else Capture(self.path, self.start, fps)
        except Exception:  # (the file can't be opened: playback still ends, so the interface stops waiting for it)
            import traceback

            traceback.print_exc()
            self.alive = False
            pool.shutdown(wait=False)
            self.ended(self, self.start, 0, time.perf_counter() - began)
            return
        shown, last, first_time = 0, self.start, None

        def read():
            # This thread OWNS the capture: it is the only one that reads it, and the only one that releases it, after
            # its last read() has returned (releasing a capture during read() can crash the process).
            i = self.start
            try:
                while self.alive and i < stop_at:
                    frame, t = capture.read(i)
                    if frame is None or not self.alive:
                        break
                    future = pool.submit(self._work, i, frame, self.scale)
                    while self.alive:
                        try:
                            items.put((i, t, future), timeout=0.1)
                            break
                        except queue.Full:
                            pass
                    i += 1
            finally:
                self.hardware = capture.hardware
                try:
                    capture.release()
                finally:
                    items.put(None)

        sound = None
        reader = threading.Thread(target=read, daemon=True, name="player-read")
        started = False
        try:
            reader.start()
            started = True
            recent = collections.deque(maxlen=30)  # dropped (True) / shown (False), for Automatic quality
            calm = 0
            clock = self.clock
            while self.alive:
                item = items.get()
                if item is None:
                    break
                i, t, future = item
                if first_time is None:
                    first_time = t
                    if self.sound_for is not None:  # the sound starts at the first frame's own time
                        sound = self.sound_for(t)
                        if sound is not None and not sound.begin():
                            sound = None
                    self.sound = sound
                    if sound is None:  # no sound: the system clock, from the first frame
                        self._sys = (time.perf_counter(), t)
                # Wait for the redacted picture; give up on it once it is late (the last picture stays on screen)
                late = False
                while self.alive and not future.done():
                    now = clock()
                    if now is not None and now > t + 1.5 * frame_time * self.rate and i + 1 < stop_at:
                        late = True
                        break
                    time.sleep(0.002)
                if not self.alive:
                    break
                if late:
                    self.dropped += 1
                    recent.append(True)
                    continue
                picture, revealed, hidden = future.result()
                # Wait for its time (the sound's clock)
                while self.alive:
                    now = clock()
                    if now is not None and now >= t - 0.002:
                        break
                    time.sleep(min(0.004, frame_time / 4))
                now = clock()
                if now is not None and now > t + 1.5 * frame_time * self.rate and i + 1 < stop_at:
                    self.dropped += 1  # it came too late after all
                    recent.append(True)
                    continue
                if not self.alive:
                    break
                self.show(i, picture, revealed, hidden)
                if now is not None:
                    self.offsets.append(now - t)
                shown += 1
                last = i
                recent.append(False)
                # Automatic quality: smaller pictures while frames are dropped, full again once it keeps up
                if self.quality == "auto" and len(recent) == recent.maxlen:
                    if sum(recent) > 3 and self.scale > 0.25:
                        self.scale /= 2
                        recent.clear()
                        calm = 0
                    elif sum(recent) == 0:
                        calm += 1
                        if calm > 90 and self.scale < 1.0:
                            self.scale *= 2
                            recent.clear()
                            calm = 0
            if self.alive and sound is not None:  # let the last of the sound play
                end = time.perf_counter() + 1.0
                while self.alive and not sound.drained() and time.perf_counter() < end:
                    time.sleep(0.01)
        except Exception:
            import traceback

            traceback.print_exc()
        finally:
            self.alive = False
            if sound is not None:
                sound.close()
            while True:  # let the reader finish
                try:
                    if items.get(timeout=0.2) is None:
                        break
                except queue.Empty:
                    break
            pool.shutdown(wait=True, cancel_futures=True)
            if not started:  # the reading thread never ran, so nothing reads the capture: release it here
                capture.release()
            self.ended(self, last, shown, time.perf_counter() - began)
