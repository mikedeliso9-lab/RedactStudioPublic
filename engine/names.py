"""Saved file names: never the date, the time, the original name or the app's name (the Android rules)."""

from __future__ import annotations

import os
import re
import secrets
from collections.abc import Callable
from pathlib import Path

from engine.common import PathLike, Settings, os_path

# ---------- saved file names ----------
# Never the date, the time, the original file name or the app's name
# (the same rules as the Android app's SavedNames.kt).

NAME_STYLES = {  # Settings value -> what the user sees
    "phone": "Like a phone photo",  # IMG_4821.jpg / VID_4821.mp4 (the default)
    "random": "Random letters",  # a8f3c2e1.jpg
    "custom": "Custom start",  # Family_a8f3c2e1.jpg
}
CUSTOM_START_MAX = 16  # the custom start: at most this many characters...
NAME_TRIES = 20  # ...and a name already in the folder gets new random characters, this many times
_LETTERS = "abcdefghijklmnopqrstuvwxyz0123456789"
TEMP_PREFIX = "~export_"  # files being written; renamed when complete, deleted if the app stopped before that
_EXTENSION = re.compile(r"\.[A-Za-z0-9]{1,10}")  # a real extension only: no separator, no "..", no ":" (streams)


def clean_custom_start(text: str) -> str:
    """The custom start as it can be used: A-Z, a-z, 0-9, _ and - only, at most 16 characters, and never a
    leading "-" (other programs could read the name as an option)."""
    allowed = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
    return "".join(c for c in text if c in allowed).lstrip("-")[:CUSTOM_START_MAX]


def new_file_name(
    style: str,
    custom_start: str,
    video: bool,
    extension: str,
    taken: Callable[[str], bool] = lambda name: False,
    rng=None,
) -> str:
    """A new file name in this style, with its extension (".jpg"). taken says whether a
    name is already in the folder; a taken name gets new random characters."""
    rng = rng or secrets.SystemRandom()
    start = clean_custom_start(custom_start)
    if _EXTENSION.fullmatch(extension) is None:  # not a plain extension: the safe default for this kind
        extension = ".mp4" if video else ".jpg"

    def letters(n):
        return "".join(rng.choice(_LETTERS) for _ in range(n))

    def one():
        if style == "custom" and start:
            return f"{start}_{letters(8)}"
        if style in ("random", "custom"):
            return letters(8)
        return ("VID_" if video else "IMG_") + f"{rng.randrange(10000):04d}"

    for _ in range(NAME_TRIES):
        name = one() + extension
        if not taken(name):
            return name
    return letters(12) + extension


def example_file_name(style: str, custom_start: str) -> str:
    """An example for the settings ("IMG_4821.jpg"), always the same one."""
    import random

    return new_file_name(style, custom_start, False, ".jpg", rng=random.Random(4821))


def saved_path(output_dir: PathLike, s: Settings, video: bool, suffix: str) -> Path:
    """Where to save a new result in output_dir, with a neutral name from the settings."""
    output_dir = Path(output_dir)
    # (.jpeg is saved as .jpg; HEIC / HEIF photos are saved as JPG: the app writes no HEIF)
    extension = ".jpg" if suffix.lower() in (".jpeg", ".heic", ".heif", ".hif") else suffix.lower()
    # A name is taken when ANY file there has the same name part, whatever its extension: a result's caption
    # files (IMG_0001.srt / .vtt next to IMG_0001.mp4) must never be another export's (overwritten or removed)
    try:
        stems = {Path(name).stem.casefold() for name in os.listdir(os_path(output_dir))}
    except OSError:
        stems = set()

    def taken(name: str) -> bool:
        return Path(name).stem.casefold() in stems or os.path.exists(os_path(output_dir / name))

    return output_dir / new_file_name(s.name_style, s.custom_start, video, extension, taken=taken)


def temp_name(final: PathLike) -> Path:
    """A temporary name next to `final` (same type, so the writer picks the right format). Files with it are never
    shown as results and are deleted at the next start if the app stopped while writing."""
    final = Path(final)
    return final.with_name(f"{TEMP_PREFIX}{secrets.token_hex(4)}{final.suffix}")


def finish(temp: PathLike, final: PathLike) -> None:
    """The file is complete: give it its real name in one step (a saved copy is never seen half-written)."""
    os.replace(os_path(temp), os_path(final))


def delete_leftovers(folder: PathLike) -> None:
    """Delete half-written videos left behind if the app was closed during an export. Each file is tried on its
    own: one that is locked (another program has it open) is kept, and the others are still deleted."""
    try:
        with os.scandir(os_path(folder)) as entries:
            leftovers = [e.name for e in entries if e.name.startswith(TEMP_PREFIX) and e.is_file(follow_symlinks=False)]
    except OSError:
        return
    for name in leftovers:
        try:
            os.remove(os_path(Path(folder) / name))
        except OSError:
            pass  # locked or in use: left for the next start (its name still starts with TEMP_PREFIX)


def path_key(path: PathLike) -> str:
    """A consistent way to refer to a file, used to remember choices made for it."""
    return os.path.normcase(os.path.abspath(str(path)))
