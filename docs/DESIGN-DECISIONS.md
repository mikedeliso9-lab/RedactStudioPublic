# Design decisions

Settled choices, and why. Please read this before changing one of these areas; if a change needs one of them to
move, say so in the pull request.

## Privacy and safety (never weaken these)

- **Nothing leaves the computer.** No sockets, URLs, telemetry, crash reports or update checks.
  `tests/test_no_network.py` must pass. The only channel is a local per-user pipe between two RedactStudio windows
  (a second start hands its files to the first).
- **Saved files carry no hidden data.** Every saved photo and video is stripped of all metadata (EXIF, GPS, XMP,
  IPTC, colour profiles, video tags and dates). FFmpeg runs with `-map_metadata -1`.
- **Colours are converted to sRGB before saving**, and no colour profile is kept, so the result looks the same
  everywhere.
- **Photo cleaning goes by the file's content** (its first bytes), not its name. A file whose content does not match
  its name, a BMP, or an unknown kind is saved again as pixels only.
- **Preview equals export.** Every picture shown or saved comes from `engine/render.py` `render()`. The mask that
  decides what is covered is always made on the processor, so the graphics card can never change coverage. If the
  graphics card fails during a render step, the app uses the processor for the rest of the session.
- **Every original video is opened with `engine/hdr.open_video`** (it tone-maps HDR), never `cv2.VideoCapture`
  directly.
- **Saving is atomic.** Every file is written to a temporary name (`engine.names.temp_name`) and renamed only when
  complete; leftovers are deleted at the next start. Images are read and written with `engine.common.imread` /
  `imwrite` (OpenCV's own functions fail on non-English names and long paths on Windows).
- **Projects and recovery copies are always encrypted** (`engine/vault.py`: AES-256-GCM, scrypt). The edit is never
  written unencrypted, and transcripts exist on disk only inside an encrypted project or recovery copy (or as
  captions the user exports). Editing proxies are encrypted with a key held in memory only.
- **A video export never writes a frame its analysis has not seen.**
- **The check after saving** searches the saved file for faces. A found face counts as covered only if it fits its
  cover (1.3x room), so a small bar over the eyes still reports the face. Pictures over 1280 px are also searched at
  full resolution in tiles (photos always, videos every 0.5 s).
- **Face following stays permissive.** Optical-flow following only checks that the tracked points agree sideways:
  a stricter rule refuses more follows, which could leave a face uncovered.

## Covers

- Styles: Blur, Pixelate, Solid and Sticker. Each face is covered on its own, sized from its own width.
- Hardened (on by default): Blur shrinks and adds fresh random noise before blurring; Pixelate gets random block
  colour changes. For high-risk material, use Solid or Sticker.
- **Sticker** = an opaque disc plus an emoji (Noto Emoji, Apache 2.0), cut to exactly Solid's oval, so it covers as
  much as Solid. The emoji is enlarged inside the drawing step, never copied at the face's size. An unknown sticker
  falls back to the default one; a missing picture falls back to the plain disc.
- Simple mode's Strength: Light 0.2, Strong 0.3, Maximum 0.5 (Pixelate 0.25 / 0.35 / 0.5), Hardened on; all within
  each style's limits.
- Only blur strength and soft edge may be animated with keyframes, and never in a way that uncovers a face.

## Sound and captions

- Captions are made on the device (faster-whisper medium): on an NVIDIA graphics card when the optional libraries
  are installed and Settings > Captions allows it, otherwise on the processor.
- Sound is always read on the picture's clock: silence is added in front of sound that starts 10 ms or more after
  the picture, so the transcript, speech redaction, cuts, export and preview agree.

## Platform and tools

- Windows is the main target. macOS code exists (`studio/platform/mac.py`, `docs/BUILDING-MAC.md`) but has not run
  on a Mac yet. Everything that differs between systems goes through `studio/platform/`.
- Python: development, tests and Windows builds use Python 3.14. The code must also run on 3.12 (the macOS builds),
  so nothing 3.13+-only.
- Interface: PySide6 with Qt Quick (QML), package `studio` (not `redactstudio`: Windows ignores capital letters, so
  it would be the same folder as the `RedactStudio` media folder).
- Dependencies: `requirements*.txt` hold the direct pins; `requirements-lock.txt` pins every package as tested.
- Video export encodes once: the covered frames go straight into FFmpeg (H.264). Without FFmpeg, OpenCV's writer is
  the fallback.
- pyright reports 0 errors in the whole project, and `tools/pyright_baseline.json` stays empty.
- `.gitattributes` stays minimal (`*.sh eol=lf`).
- Saved names never contain the date, time, original name or app name.

## Licences

- RedactStudio is GPL-3.0-or-later (`LICENSE`), with an additional permission for the NVIDIA CUDA / cuDNN libraries
  (`LICENSE-EXCEPTION.txt`). Every bundled part is compatible; see `THIRD-PARTY-NOTICES.txt`.
- Qt stays as separate, replaceable libraries (LGPL). HEIC support uses pi-heif (decode only, LGPL); pillow-heif is
  not used because its wheels carry the GPL x265 encoder.
- The bundled FFmpeg (an "essentials" build) is GPL v3 and runs as its own program. Every release ships its complete
  source (FFmpeg, the libraries built into it, and the build settings) next to the installer.
- PyAV is left out of every build (it carries a second FFmpeg with GPL encoders and is never used).
- The sticker PNGs stay byte-identical to the Noto Emoji originals, so the SHA-256 values in
  `assets/stickers/SOURCES.txt` prove where they come from.
- Sample media are not part of this repository.

## Look

- One theme layer: `studio/qml/theme/Theme.qml` (colours, type, shapes) and `studio/brand.py` (name, words, logo,
  font files, app IDs).
- Light and dark palettes (Settings > Appearance: System / Light / Dark); teal accent; text meets WCAG AA in both.
  Windows contrast themes use their own colours.
- Marks on the picture (covered faces, handles) look the same in both modes, so they read on any photo.
- Typeface: Nunito (OFL, bundled). Sentence case for titles and buttons.
- Motion rules live in `studio/qml/theme/Motion.qml` (short ease-out, covers come back instantly, all motion off
  when the system says so).
- Words: `GLOSSARY.md`. Faces are *covered* or *redacted*; "hidden" is only for hidden data.
