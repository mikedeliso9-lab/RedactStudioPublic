# RedactStudio

Share photos and videos of your family without sharing your children's faces.

RedactStudio is a Windows app that covers faces in photos and videos and removes hidden data (location, date, camera)
from what it saves. It works entirely on your own computer: no account, no upload, and no network at all. A macOS
version is written but not yet tested on a Mac.

## For parents and everyone else

RedactStudio looks for the faces in a photo or video and covers them. You choose which faces stay visible (yours,
for example) and how the others are covered: a soft blur, blocks, a solid oval or a friendly sticker. When you save,
the app also removes the hidden data a phone puts in every picture: the place it was taken, the date and time, and
the phone it was taken with.

Everything happens on your own computer. Nothing is uploaded, there is no account, and the app never connects to
the internet.

### How it works

1. Open a photo or a video.
2. The app covers each face it finds. Tap a face to keep it visible; tap it again to cover it.
3. Choose how faces are covered: Blur, Pixelate, Solid or Sticker.
4. Press Save. The app takes you through each covered face, close up, so you can check it. Missed one? Add a
   cover by hand.
5. The saved copy has no location, no date and no camera details. Your original is never changed.

Videos are analyzed first. The app follows each person through the whole video, so a face stays covered when it
moves.

### Good to know

- **The app can miss a face.** Small faces, faces far away, faces turned away, in shadow or partly covered are the
  hardest. Look at each face before you share. The check before saving helps you do that.
- **Solid and Sticker cover a face completely.** Blur and Pixelate are much harder to undo, because the face is
  shrunk and mixed with random noise first. When it matters most, use Solid or a sticker.
- **Your photos stay yours.** There are no analytics, no automatic crash reports and no update checks.

The full guide to every screen, setting and file type is inside the app (the Guide screen). The end-user readme
for the Windows download is [README.txt](README.txt) in the zip.

## Privacy

- Nothing leaves the computer. Not your photos, not your videos, not their names.
- No telemetry, no crash reports and no update checks. If something goes wrong, the app shows a calm message. Its
  details reach the clipboard only when you press COPY DETAILS, and your file names, folders and user name are
  taken out first.
- A test, [tests/test_no_network.py](tests/test_no_network.py), runs the main workflow with every network attempt
  blocked and recorded. It fails if the app tries to connect.
- The only channel the app opens is a local, per-user pipe between two RedactStudio windows on the same computer.

## For developers

### Requirements

- Windows 10 or 11 (64-bit), Python 3.14.
- FFmpeg is optional for development. Put `ffmpeg.exe` next to `main.py`, or on the PATH. Without it, the sound of
  exported videos and the cleaning of video metadata do not work, and the tests that need FFmpeg are skipped.

### Setup

```bat
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt -r requirements-dev.txt
```

The pinned versions are in [requirements.txt](requirements.txt) (runtime) and [requirements-dev.txt](requirements-dev.txt)
(developer tools).

### Run

```bat
.venv\Scripts\python main.py
```

### Checks

```bat
.venv\Scripts\python tools\check.py
```

This runs, in order: the format check and the lint check (ruff), the design audit, the plain-English check of the
Guide, pyright when it is installed, every test suite, the zero-network test and the UI layout audit. Use
`tools\check.py --quick` for the format, lint and type checks only.

### Optional: the captions pack

Captions and speech redaction need the extra packages in [requirements-captions.txt](requirements-captions.txt) and
the speech model. The model is not a pip package. Fetch it with:

```bat
.venv\Scripts\python -m pip install -r requirements-captions.txt
.venv\Scripts\python tools\fetch_models.py
```

[tools/fetch_models.py](tools/fetch_models.py) is for development only. It and `tools/get_fonts.py` are the only
scripts that use the network, and both check every file they download against its SHA-256. The model is about 1.5 GB. The app itself never downloads
anything.

### Building

- **Folder build (PyInstaller):** `.venv\Scripts\python -m PyInstaller --noconfirm RedactStudio.spec`. The build
  goes into `dist\RedactStudio\`. Build tools are listed in [requirements-build.txt](requirements-build.txt).
- **Installer:** [build/installer/RedactStudio.iss](build/installer/RedactStudio.iss) is the Inno Setup 6 script.
- **Release:** `.venv\Scripts\python build\release.py` runs the checks, builds the app and the installer, and writes
  the release files. It needs the environment variable `FFMPEG_SOURCE`, set to the exact source archive of the
  bundled `ffmpeg.exe`. The bundled FFmpeg build is GPL v3, so its source code must ship with every release. The
  script stops at once without it.

### macOS

The macOS build is written but has not run on a Mac yet. The setup and build steps are in
[docs/BUILDING-MAC.md](docs/BUILDING-MAC.md).

### Project layout

- `engine/`: the work itself (detection, tracking, redaction, saving, metadata). No user interface.
- `studio/`: the window, written with PySide6 and QML.
- `tests/`: the test suites.
- `tools/`: checks, audits, benchmarks and helper scripts.
- `build/`: the PyInstaller, Nuitka and installer build files, and the release script.
- `docs/`: documentation.

### Sample media

"Try a sample" media is not part of this repository. The app works without it.

## Contributing

Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Please report security problems privately, as
described in [SECURITY.md](SECURITY.md). Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md).
How the code fits together is in [ARCHITECTURE.md](ARCHITECTURE.md); settled design choices, and why, are in
[docs/DESIGN-DECISIONS.md](docs/DESIGN-DECISIONS.md).

## Licence

RedactStudio is free software under the GNU General Public License, version 3 or later
([LICENSE](LICENSE)). [LICENSE-EXCEPTION.txt](LICENSE-EXCEPTION.txt) adds a permission for the optional NVIDIA
libraries. The third-party parts, including FFmpeg (GPL v3), are listed in
[THIRD-PARTY-NOTICES.txt](THIRD-PARTY-NOTICES.txt).

The program is distributed without warranty. See the licence for the details.
