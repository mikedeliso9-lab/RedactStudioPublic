# Building and running RedactStudio on macOS

Everything Mac-specific was **written on Windows and has not run on a Mac yet**. The checklist at the end is what
to check on a first run.

Target: macOS 14 (Sonoma) or later, Apple silicon (arm64) only. macOS 14 because onnxruntime 1.31 (the captions
pack) has no wheel for older macOS; `tools/mac_wheels.py` checks every package.

## Setting up

```bash
# in the project folder (git clone)
python3 --version                 # 3.12 (python.org installer); the app is tested on 3.12
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r requirements-captions.txt -r requirements-dev.txt -r requirements-build.txt
.venv/bin/python tools/fetch_models.py        # the speech model, 1.5 GB, every file checked by SHA-256
.venv/bin/python main.py                      # the app
.venv/bin/python tools/check.py               # every check
```

## FFmpeg

RedactStudio needs `ffmpeg` (the sound of exported videos, cleaning video metadata, captions). The Mac build bundles
a **static arm64** ffmpeg: one file that uses nothing outside macOS itself (no Homebrew libraries).
`build/mac/release_mac.sh` refuses any other (it checks `file` and `otool -L`).

- Where from: a static arm64 build whose maker publishes the exact source and build script (for example
  www.osxexperts.net or ffmpeg.martin-riedl.de). Pick one with x264 (the app writes H.264 videos). Use the same
  FFmpeg version as Windows if there is one (`version.FFMPEG_VERSION`, now 9.0.2).
- Licence: such builds are GPL (because of x264). That is allowed: ffmpeg is a separate program next to the app,
  not part of RedactStudio's own code. But the GPL needs the **complete source** to go out with every copy:
  - FFmpeg's own source at the exact version or commit of the build (`FFMPEG_SOURCE`, shipped next to the .dmg by
    release_mac.sh), and
  - the sources of the libraries built into it (x264 and the others the build lists), in one archive
    (`FFMPEG_LIBS_SOURCE`, also shipped next to the .dmg), and the build settings (release_mac.sh writes
    `ffmpeg -buildconf` to ffmpeg-build-settings.txt). release_mac.sh and build/release.py stop without either
    archive.
- The Mac's own wording: `version.ffmpeg_source_note()` and `tools/notices.py` describe the Mac build when they run
  on a Mac. `release_mac.sh` runs `tools/notices.py` before building, with the bundled ffmpeg's own version line
  (REDACTSTUDIO_FFMPEG_BUILD), so THIRD-PARTY-NOTICES.txt and RELEASE-NOTES-mac.txt name it. Written on Windows:
  check the text in the built app's About > Licences.
- For development only, `ffmpeg` on the PATH works too (engine.common.find_ffmpeg looks next to the app first).

## What is different on a Mac (all in studio/platform/mac.py)

| What | Windows | macOS |
|---|---|---|
| Keep the window out of screenshots | SetWindowDisplayAffinity | NSWindow sharingType = none (macOS 15 and later: some system captures may still see it) |
| Dark window frame | DWM dark mode / Mica | NSAppearance darkAqua |
| Progress outside the window | taskbar button | a badge on the Dock icon ("42%") |
| A long export finished | a notification | the Dock icon bounces once (notifications need a signed app) |
| Saved photos / videos | Pictures\RedactStudio, Videos\RedactStudio | ~/Pictures/RedactStudio, ~/Movies/RedactStudio |
| Settings | %APPDATA%\RedactStudio | ~/Library/Application Support/RedactStudio |
| Show in folder / open | Explorer /select, os.startfile | open -R, open |
| Animations off | "Show animations in Windows" | Reduce motion |
| High contrast | Contrast themes | Increase contrast |
| One RedactStudio at a time | a named mutex | a lock file in $TMPDIR |
| Menus | in the title bar | the menu bar at the top of the screen (MacMenuBar.qml); About, Settings (⌘ ,), Quit (⌘ Q) in the RedactStudio menu |
| Shortcut text | Ctrl Shift Z | ⇧ ⌘ Z; sentences say "hold Command", "hold Option" |
| Files from the file manager | command line, hand-over pipe | Finder FileOpen events (studio.instance.Application) into the same batch |
| Crash details | C:\Users\name taken out | /Users/name, /Volumes, /private/var/folders taken out too |
| Recovery copies' key (unsaved work) | DPAPI, this Windows user only | the login Keychain (service "RedactStudio recovery", a random account name per run; removed on a normal exit). WRITTEN WITHOUT A MAC |
| Graphics card (engine/render.py) | OpenCL (NVIDIA, Intel, AMD) | OpenCL is deprecated on macOS: Automatic should pick the processor; check what it measures |

## Building a release

```bash
FFMPEG=/path/to/ffmpeg FFMPEG_SOURCE=/path/to/its-source.tar.xz FFMPEG_LIBS_SOURCE=/path/to/its-libraries.tar.xz \
    build/mac/release_mac.sh
```

The app icon: release_mac.sh makes dist/mac-icon/RedactStudio.icns from the largest PNG in assets/ (not
assets/samples), unless assets/RedactStudio.icns exists. Building the spec by hand needs that file first.
The photo types Finder offers (Info.plist in the spec): JPEG, PNG, BMP, WebP, HEIC and HEIF.

It checks everything first, runs `tools/check.py`, builds RedactStudio.app with and without captions
(`build/mac/RedactStudio-mac.spec`), starts each built app once, makes the two .dmg files (`build/mac/make_dmg.sh`)
and writes dist/release-mac/ with the FFmpeg source, RELEASE-NOTES-mac.txt and SHA256SUMS.txt.

Signing: none yet. PyInstaller gives the app the ad-hoc signature Apple
silicon needs to start it at all; that is not a developer ID. So testers see "RedactStudio cannot be opened because
Apple cannot check it" (macOS 14: Control-click the app in Applications, choose Open, then Open; macOS 15 and
later: System Settings > Privacy & Security, Open Anyway, then Open). A public release needs an
Apple Developer ID and notarization.

## First run on a Mac: what to check

Work through this in order. Fix what fails before anything else.

1. `tools/mac_wheels.py` result matches a real `pip install` (every package installs; nothing compiles from source).
2. `tools/check.py`: every test. Expected trouble spots: `tests/test_no_network.py` (now uses `lsof -i`; check the
   control "a real local socket listed by the system" is True), the transcription tests (speed on Apple silicon),
   `tools/make_speech.py` (uses Windows' voices: on a Mac use `say -o file.aiff` instead).
3. The app starts from `.venv/bin/python main.py`: dark frame, no crash, the Mac menu bar shows File / Edit / View /
   Help, and RedactStudio > About / Settings… / Quit work with ⌘ , and ⌘ Q.
4. Type in a text field (the transcript, a caption, a file name) and press ⌘ Z, ⌘ C, ⌘ V, ⌘ A: they must edit the
   text, not run the app's Undo. Single letters (B, P, C, S, Space) must type, not run commands.
5. The window has no title-bar buttons of its own on a Mac (it is frameless): check that moving, minimising (the
   window's own buttons), maximising, full screen (green button missing: decide if needed) and ⌘ M behave. This is
   the biggest open design question for macOS.
6. Capture protection (off by default): turn the switch on in Settings, then take a screenshot (⇧ ⌘ 4, then Space,
   click the window) and a screen recording: the window must be missing or blank. Turn the switch off in Settings:
   it must show again.
7. Trackpad (written on Windows): on a zoomed photo AND a zoomed video (paused and playing),
   two fingers move the picture 1:1 and the glide after a fast swipe goes on smoothly (macOS sends it as
   ScrollMomentum: CanvasView's WheelHandler, not a MouseArea, because Qt Quick gives a MouseArea only the
   begin and end of a swipe with phases); pinch (a native magnify gesture) zooms around the fingers; Settings >
   Navigation "Glide on after a fast swipe" off stops the glide; "Reverse the swipe direction" flips it
   (macOS "natural scrolling" is already in the deltas: check the default feels right). The mouse wheel zooms.
   Over the timeline: two fingers sideways move through the video, pinch zooms it. Hold Space and drag pans,
   a tap on Space still plays; Option + arrow keys pan; the navigator (lower right) moves the view.
8. Finder: double-click a photo with "Open With > RedactStudio" (packaged app), drop 3 files on the Dock icon (they
   go to the export queue together), open a file while the app is open (it comes to the front).
9. Export a photo and a video: saved in ~/Pictures/RedactStudio and ~/Movies/RedactStudio (installed-style run) with
   no hidden data (the receipt and Inspect hidden data); the video has sound (ffmpeg found).
10. Captions: make captions for a synthetic speech video; burn them in; check the preview equals the export.
11. Fonts: the ⌘ ⇧ ⌥ symbols show in the key caps (the bundled font may not have them; macOS should fall back).
12. Reduce motion and Increase contrast (System Settings > Accessibility > Display): the app follows them after a
    restart.
13. Recovery (1.3): open a video, change the style, wait 30 s, then force quit (Option ⌘ Esc). Start again: "Restore
    your last work?" must appear and RESTORE must bring the work back. Keychain Access: the item "RedactStudio
    recovery" exists while the app runs and is gone after a normal quit. Also save a project (.redact) and open it.
14. Settings > Graphics card: write down what it says it measured; preview a video with Use it and Do not use it.
15. Playback with sound (written on Windows): play a synthetic speech video: the sound plays
    (sounddevice's universal2 wheel, Core Audio), the picture stays in step with it, M and the volume slider work,
    2x keeps the voice's pitch, bleeped words bleep. macOS must NOT ask for the microphone (only an output
    stream is opened). A 4K clip: if the CPU can't keep up, the decoder switches to hardware decoding (VideoToolbox
    through OpenCV's VIDEO_ACCELERATION_ANY); write down whether it did (Player.hardware) and the frame rate.
    PyInstaller: check that _sounddevice_data/portaudio-binaries/libportaudio.dylib is in the .app.
16. Captions progress on the Dock (written on Windows): make captions for a 2-minute speech
    video and switch to another app: the Dock tile shows the progress (studio/platform/mac.py Progress), and
    "Captions complete." comes as a notification when it took 10 s or more. Settings > Captions says "Using the
    processor" (no CUDA on a Mac). ANALYZE with "Also make captions": "Captions at the same time" shows a percentage
    while the analysis runs; write down both times.
17. Build with release_mac.sh; open the .dmg; drag to Applications; start it (the Gatekeeper note above); repeat 3-9 on
    the packaged app.
