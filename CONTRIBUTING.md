# Contributing to RedactStudio

Thank you for helping. RedactStudio looks for faces in photos and videos, redacts them, and removes hidden data from
what it saves. It runs entirely on the user's own computer. Please keep that in mind in every change.

## Set up

RedactStudio runs on Windows with Python. From the project folder, in Command Prompt or PowerShell:

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt -r requirements-dev.txt
.venv\Scripts\python main.py
```

Optional: put `ffmpeg.exe` next to the app. Some tests and features need it, and they skip without it.
Speech captions need a separate model; tests that need it skip without it.

## Before you open a pull request

Run the full check. It must pass:

```
.venv\Scripts\python tools\check.py
```

It runs the format check and the linter (ruff), the design audit, pyright when it is installed, every test suite,
the zero-network test and the layout audit (`tools/ui_audit.py`). For a quick run of only the format, lint and type
checks, add `--quick`.

## Project rules

- **No network code.** No sockets, web addresses, telemetry, crash reporting or update checks. The zero-network test
  (`tests/test_no_network.py`) enforces this and must always pass.
- **Test with synthetic media only.** Never use photos or videos of real people. Make test files with
  `tools/make_test_media.py`.
- **Engine code goes in `engine/`.** `core.py` only re-exports it. Do not add code there.
- **Translatable text.** Every user-visible string in QML goes through `qsTr()`. Every sentence in Python goes through
  `studio.i18n.tr()`, with named `{placeholders}`.
- **Words.** Follow `GLOSSARY.md` for every word the user sees. Faces are *redacted* or *shown*. "Hidden" is only for
  hidden data.
- **The Guide.** `studio/qml/screens/Guide.qml` uses simple technical English. `tools/ste_check.py` checks it. Update
  the Guide when a feature changes.
- **Saved files carry no metadata.** Read and write images with `engine.common.imread` and `engine.common.imwrite`,
  not with OpenCV directly.
- **Save safely.** Write every saved file to the name from `engine.names.temp_name()` and rename it with `finish()`
  only when it is complete.
- **Changes to detection, redaction, metadata removal, colour conversion or saving** need a test that shows the new
  behaviour.

## Pull requests

- Keep each pull request small and focused on one change.
- Describe what changed and why. If the change affects what the user sees, say how you checked it.
- Include the result of `tools\check.py`, or say which part you could not run and why.

## Licence

RedactStudio is free software under the GNU General Public License, version 3 or later (see `LICENSE`). By
contributing, you agree that your contribution is released under GPL-3.0-or-later.

For security problems, do not open a public issue. See `SECURITY.md`.
