# Architecture

RedactStudio has two halves: `engine/`, plain Python with no user interface, and `studio/`, the PySide6 + Qt Quick
(QML) window. `core.py` re-exports the whole engine, so `import core` works everywhere; engine code itself is
written in `engine/`. Settled choices and their reasons are in [docs/DESIGN-DECISIONS.md](docs/DESIGN-DECISIONS.md).

## The engine (`engine/`)

One module per job:

| Module | Job |
|---|---|
| `detection.py` | Face detection with OpenCV YuNet (`face_detection_yunet_2023mar.onnx`), searched at several scales. |
| `tracking.py` | Video analysis: a search on a 720 px copy (plus a sharper one for small faces), a tracker with optical-flow following, backward following of new faces, scene cuts, steady ovals. The result is an `Analysis` with placed boxes per frame. |
| `identity.py` | A few "looks" (SFace features) per face, so one person's faces can be merged. In memory only, never written to a file. |
| `redaction.py` | Covering: Blur, Pixelate, Solid, Sticker. Each face is covered on its own, sized from its own width, inside a soft oval. Hardened mode adds fresh random noise. |
| `stickers.py` | The Sticker style: an opaque disc plus an emoji, cut to exactly Solid's oval. |
| `areas.py` | Areas drawn by hand (oval or rectangle), with "Follow this area" for videos. |
| `render.py` | **The render path**: every picture shown or saved comes from `render(frame, scene, index, scale)`. |
| `photo_io.py`, `video_io.py`, `export.py` | Reading and saving photos and videos. Videos are encoded once by FFmpeg (H.264). |
| `hdr.py` | Opens every original video; tone-maps HDR (PQ / HLG) through an FFmpeg pipe. |
| `metadata.py` | Finds and removes hidden data (EXIF, GPS, XMP, IPTC, colour profiles, video tags, MP4 boxes); the inspector. |
| `leak.py` | The check after saving: the saved file is searched for faces again. |
| `names.py` | Saved file names (never the date, time, original name or app name) and temporary names for atomic saving. |
| `edit.py`, `crop.py`, `reframe.py`, `keys.py` | Trim and split, crop, reframe (a moving crop), keyframes. |
| `captions.py`, `transcribe.py`, `sensitive.py`, `speech.py`, `speech_check.py`, `caption_style.py`, `caption_box.py` | Captions made on the device (faster-whisper), sensitive words (names, places, numbers), mute / bleep / voice disguise, and caption styles. |
| `project.py`, `vault.py`, `proxy.py` | The edit model; encrypted project files and recovery copies (AES-256-GCM, scrypt); encrypted editing proxies. |
| `common.py` | Shared helpers: finding FFmpeg, `imread` / `imwrite` that work with any file name. |

### The render path

`engine/render.py` is the single place where a picture is redacted. The preview, scrubbing, playback, photo and
video export and thumbnails all call `render()`, so what you see is what is saved. `render.coverage()` decides
what is covered; the mask is always made on the processor, and the heavy steps may run on the graphics card
(OpenCL), so the graphics card can never change what is covered. With a crop, the whole frame is redacted first,
then cut, then captions are drawn.

### The edit model

`engine/project.py` describes one edit: the source (path, SHA-256 fingerprint, size, kind, dimensions, frame
rate; never the media itself), the user's choices (style, face choices, areas, captions, trim, crop), the faces or
the analysis, and the app version. Undo / redo, autosave, recovery and project files all store exactly this. A new
feature adds its field here, with a migration step and a new schema number.

## The interface (`studio/`)

- `boot.py` shows the splash at once and loads OpenCV, NumPy and the engine on a background thread; `app.py` then
  builds the window (screens, Recent, settings).
- `workspace.py` holds the open files, face choices, history, live rendering on a background thread, Hold to
  reveal, analysis and playback. `analyzer.py` runs every video analysis, one at a time.
- `export_queue.py` (the queue and receipts), `projects.py` (save, open, autosave, recovery), `playback.py` and
  `video.py` (decoding ahead on its own thread, sound), `captions_ctl.py` and `caption_render.py` (the one caption
  renderer, used by preview and export alike), `render_cache.py` (finished preview pictures in memory only).
- `frames.py` serves pictures to QML through image providers. Python never runs on Qt's render thread; heavy work
  runs on threads and comes back to the interface thread with `jobs.on_ui()`.
- `commands.py` is the one list of commands behind the menus, the command palette and the shortcuts.
- QML lives in `studio/qml`: `theme/` (colours, type, sizes, motion rules, icons), `components/`, `screens/`,
  `workspace/`. Simple mode (the default) shows one review panel; Settings > Show advanced tools brings the full
  editor (timeline, captions, areas, crop).
- Everything that differs between Windows and macOS goes through `studio/platform/` (`base.py` lists the
  interface; `windows.py` and `mac.py` provide it).

## The privacy model

- **No network.** The app opens no network connection of any kind. A URL interceptor allows only `file:`, `qrc:` and
  `image:` in QML, Qt's network access is replaced by one that refuses everything, and shader / QML disk caches are
  off. `tests/test_no_network.py` runs the app and fails on any network attempt. The only channel is a local
  per-user pipe between two RedactStudio windows.
- **Originals are never changed.** Results are written to a temporary name and renamed only when complete.
- **Saved files carry no hidden data**, and colours are converted to sRGB with no profile kept. The receipt lists
  what was removed, and the check after saving searches the saved file for faces again.
- **Nothing personal is written in the open.** Projects and recovery copies are encrypted; their recovery keys are
  protected by the system (DPAPI on Windows, the Keychain on macOS). Face "looks" and transcripts stay in memory
  (transcripts are saved only inside an encrypted project, or as captions the user exports). Editing proxies are
  encrypted with a key held in memory only and deleted on close.
- **Errors stay on the computer.** The error window's details are scrubbed of paths, file names and the user name,
  and reach the clipboard only when the user presses COPY DETAILS.

## Tests and tools

`tools/check.py` runs everything: ruff, the design audit (`tools/design_audit.py`), the Guide's wording check
(`tools/ste_check.py`), pyright, every test suite in `tests/`, the zero-network test and the layout audit
(`tools/ui_audit.py`). `tools/make_test_media.py` makes synthetic test media (drawn faces, fake GPS and camera
data); real people's photos are never used for testing. `tools/golden.py` and `tools/golden_render.py` check that a
change to drawing code changes no pixels.
