# Decision: the playback engine (2026-11-05)

## The question
Playback while editing was choppy and had no sound at all. Two ways to fix it:

- (a) Qt Multimedia: QMediaPlayer decodes (Qt's own FFmpeg build), a QVideoSink hands us each frame, we redact it
  and show it; QAudioOutput plays the sound.
- (b) Our own decoder (OpenCV's FFmpeg back end, which the app already uses, with hardware decoding) on a background
  thread, our redaction on worker threads, and the sound decoded by the bundled FFmpeg, changed by the app's own
  speech-redaction code and played through a small audio-output library with our own clock.

## What was checked
| Requirement | (a) Qt Multimedia | (b) own decoder + sound output |
|---|---|---|
| In the app today | No: PySide6-Essentials has no QtMultimedia. It needs PySide6-Addons (about 200 MB more, mostly modules the app never uses), at the exact PySide6 version | OpenCV 5.0 is there; one new package for the sound (sounddevice 0.5.6, about 0.5 MB with PortAudio) |
| Hardware decoding | Yes (Qt's FFmpeg: D3D11VA, VideoToolbox) | Yes: OpenCV's FFmpeg back end with CAP_PROP_HW_ACCELERATION (D3D11 on Windows, VideoToolbox on macOS; checked here), CPU fallback |
| Sound we can change BEFORE it is heard (mute / bleep / disguise preview = export) | No: QMediaPlayer plays the file's sound itself. Changing it means decoding the sound a second time ourselves anyway | Yes: the same engine/speech.py code as the export, on blocks of the sound |
| Frame-accurate seeking, every frame redacted before it shows | QVideoSink frames carry times, not frame numbers; seeking is to key frames then forward, inside Qt | Our decoder already gives exact frame numbers (the Decoder and the analysis use them) |
| Offline | Yes | Yes |
| Licences | Qt Multimedia LGPL-3; Qt's FFmpeg build LGPL (shared libraries) | sounddevice MIT; PortAudio MIT-style (its own licence); FFmpeg stays the separate bundled ffmpeg.exe (GPL, source shipped: option C unchanged) |
| Zero network | Qt Multimedia can open URLs (would need the same guards as QML) | Nothing that can open a URL |
| Mac | Works | sounddevice has a universal2 macOS wheel (CoreAudio); untested here |

## Decision: (b)
Our own decoder with hardware decoding, redaction rendered through engine/render.py (the ONE render path) on a few
worker threads, the interface thread only shows finished pictures. Sound: the bundled FFmpeg decodes it in blocks
(48 kHz floats, as the export), engine/speech.py changes each block exactly as it changes the export (one
implementation for both), and sounddevice plays it. The sound card's clock is the master; the picture follows it.

Why: it is the only way to HEAR what will be exported (redacted words muted or bleeped in the preview), it keeps
frame-exact, redaction-first pictures in our hands (the safety rule), it adds about 0.5 MB instead of about 200 MB,
and it adds no new FFmpeg build to the licence picture.

## Hardware decoding: measured, then used only where it helps
OpenCV's FFmpeg back end opens D3D11 hardware decoding on the development PC (CAP_PROP_HW_ACCELERATION = 2), but every frame
has to come back to main memory for the redaction (the mask is always made on the CPU: engine/render.py). Decoding
alone, frames back in memory (milliseconds per frame, synthetic clips, other work running on the machine):

| Clip | CPU | D3D11 (RTX 3070) |
|---|---|---|
| 1080p H.264 | 10.4 | 15.4 |
| 4K H.264 | 15.0 | 18.8 |
| 4K HEVC | 16.9 | 20.1 |

So on this 16-thread processor the CPU is faster. The decoder therefore starts on the CPU and switches to hardware
decoding by itself only when CPU decoding can't keep up with the frame rate (slower laptops, 4K 60 fps): it measures
the first frames it decodes. Both give the same frames to the same redaction.

## Privacy
- sounddevice starts PortAudio when it is imported, so it is imported only when playback with sound starts; it
  opens an OUTPUT stream only. No input stream is ever opened: no microphone access.
- Decoded frames and sound stay in memory (bounded buffers), never in temporary files.
- tests/test_no_network.py covers the new code.
