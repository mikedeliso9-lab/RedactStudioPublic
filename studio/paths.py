"""Folders next to the app, settings.json, and the move from the old folders."""

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

import core

BASE = core.APP_DIR


def known_folder(name):
    """The user's Documents / Pictures / Videos (macOS: Movies) folder, wherever the system keeps it."""
    from .platform import current

    return current.known_folder(name)


def documents_folder():
    return known_folder("documents")


def _writable(folder):
    try:
        probe = folder / f".write_test_{os.getpid()}"
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


# Installed (the installer leaves installed.flag next to the app; or anywhere the app can't write, like Program
# Files): photos go to Pictures/RedactStudio, videos to Videos/RedactStudio (each with Input and Output) and settings
# to %APPDATA%/RedactStudio. Unzipped ("portable"): everything stays next to the app, as before. The uninstaller
# always removes the settings; the photos and videos only if the user ticks "Also delete my saved photos and videos".
# A packaged Mac app is always installed: its folder (RedactStudio.app/Contents/MacOS) is often writable for an admin,
# but writing photos or settings inside the app would break its signature and lose them on the next update.
INSTALLED = (
    (BASE / "installed.flag").exists() or (sys.platform == "darwin" and bool(core.FROZEN)) or not _writable(BASE)
)
# Developer only: REDACTSTUDIO_DATA puts the media folders and settings.json somewhere else, so a test run never
# shows (or touches) the user's real results.
if os.environ.get("REDACTSTUDIO_DATA"):
    DATA = Path(os.environ["REDACTSTUDIO_DATA"])
    SETTINGS_DIR = DATA
elif INSTALLED:
    DATA = None
    from .platform import current as _os_layer

    SETTINGS_DIR = _os_layer.settings_dir("RedactStudio")  # %APPDATA% / ~/Library/Application Support
else:
    DATA = BASE
    SETTINGS_DIR = BASE


def installed_libraries(pictures, videos):
    """Where an installed copy keeps photos and videos: <Pictures>/RedactStudio and <Videos>/RedactStudio."""
    return {"photos": Path(pictures) / "RedactStudio", "videos": Path(videos) / "RedactStudio"}


def portable_libraries(data):
    """Where an unzipped copy (and every test run) keeps them: <data>/RedactStudio/Photos and .../Videos."""
    return {"photos": Path(data) / "RedactStudio" / "Photos", "videos": Path(data) / "RedactStudio" / "Videos"}


LIBRARIES = (
    installed_libraries(known_folder("pictures"), known_folder("videos")) if DATA is None else portable_libraries(DATA)
)
LIBRARY = LIBRARIES["photos"].parent if DATA is not None else LIBRARIES["photos"]  # "the RedactStudio folder"
FOLDERS = {kind: (folder / "Input", folder / "Output") for kind, folder in LIBRARIES.items()}
OLD_FOLDERS = {  # the folders before the rename to RedactStudio (2026-10-21)
    "input_pic": FOLDERS["photos"][0],
    "output_pic": FOLDERS["photos"][1],
    "input_vid": FOLDERS["videos"][0],
    "output_vid": FOLDERS["videos"][1],
}
SETTINGS_FILE = SETTINGS_DIR / "settings.json"


def _cache_root() -> Path:
    """Large files that are only needed while the app runs (proxies): an installed copy keeps them in the local,
    never-roaming folder (Windows %LOCALAPPDATA%, macOS ~/Library/Caches); otherwise next to the settings."""
    if DATA is not None:
        return SETTINGS_DIR
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "RedactStudio"
    local = os.environ.get("LOCALAPPDATA")
    return Path(local) / "RedactStudio" if local else SETTINGS_DIR


PROXY_DIR = _cache_root() / "Proxies"  # encrypted proxies of large videos (studio/proxies.py); deleted at exit


def move_old_folders():
    """Move everything from the old folders (input_pic...) into the new ones, without opening any file.
    A name already in the new folder is left where it is. Returns a note, or None."""
    moved, left = 0, 0
    for old_name, new in OLD_FOLDERS.items():
        assert DATA is not None  # prepare_folders() calls this only when DATA is set
        old = DATA / old_name
        if not old.is_dir():
            continue
        new.mkdir(parents=True, exist_ok=True)
        for item in old.iterdir():
            if (new / item.name).exists():
                left += 1
                continue
            try:
                shutil.move(str(item), str(new / item.name))
                moved += 1
            except OSError:
                left += 1
        try:
            old.rmdir()  # only works once it is empty
        except OSError:
            pass
    if left:
        return (
            f"Moved {moved} file(s) into the RedactStudio folder. {left} file(s) are still in the old "
            "folders (input_pic, output_pic, input_vid, output_vid) because a file with the same name "
            "was already there."
        )
    if moved:
        return f"Moved {moved} file(s) from the old folders into the RedactStudio folder."
    return None


def prepare_folders():
    """At start: move old folders, make the four folders, delete half-written exports. Returns a note or None."""
    note = None if DATA is None else move_old_folders()
    SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
    for pair in FOLDERS.values():
        for folder in pair:
            folder.mkdir(parents=True, exist_ok=True)
    for kind in FOLDERS:
        core.delete_leftovers(FOLDERS[kind][1])
    return note


def library_folder(kind):
    """The user's Pictures (kind "photos") or Videos folder, wherever Windows keeps it (OneDrive included).
    This is only where the file picker starts."""
    from .platform import current

    folder = current.known_folder("pictures" if kind == "photos" else "videos")
    return folder if folder.is_dir() else FOLDERS[kind][0]


_known: dict[str, Any] | None = None  # the settings this run last read or wrote (kept if the file can't be read)


def _read_prefs() -> dict[str, Any] | None:
    """settings.json as a dict. {} when there is no file, or it is not a JSON object or is damaged (the next save
    replaces it). None when the file exists but can't be read right now (locked, no access): then nothing is written
    from an empty dict."""
    try:
        text = SETTINGS_FILE.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):  # ValueError: text that is not UTF-8
        return None
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_atomic(path: Path, text: str) -> None:
    """Write to a temporary file next to the target, flush it to disk, then replace the target in one step: a crash
    or a full disk leaves the old file whole, never half of a new one."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def load_prefs() -> dict[str, Any]:
    """The settings, or {} when they can't be used (then the defaults apply). Nothing is written here."""
    global _known
    prefs = _read_prefs()
    if prefs is None:
        return dict(_known) if _known is not None else {}
    _known = dict(prefs)
    return prefs


def save_prefs(changes: dict[str, Any]) -> None:
    """Update settings.json with the given values, keeping the others. Written atomically, always as UTF-8. If the file
    can't be read right now, the settings this run knows are used instead; if it can't be read and this run knows none,
    nothing is written at all (an unreadable file is never replaced by an empty one)."""
    global _known
    prefs = _read_prefs()
    if prefs is None:
        if _known is None:
            return
        prefs = dict(_known)
    prefs = {**prefs, **changes}
    try:
        _write_atomic(SETTINGS_FILE, json.dumps(prefs, ensure_ascii=False))
    except (OSError, TypeError, ValueError):
        return
    _known = dict(prefs)


def kind_of(path):
    """ "photos", "videos" or None for a file the app can't open."""
    suffix = Path(path).suffix.lower()
    if suffix in core.IMAGE_EXTENSIONS:
        return "photos"
    if suffix in core.VIDEO_EXTENSIONS:
        return "videos"
    return None
