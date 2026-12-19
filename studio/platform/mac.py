"""macOS: the platform interface (studio/platform/base.py) with AppKit through the Objective-C runtime (ctypes,
no extra libraries). Nothing is loaded until a function is called, so this module imports on any system (the tests
check it on Windows). WRITTEN WITHOUT A MAC: see docs/BUILDING-MAC.md for what to check on the first run on a Mac.

Every call fails silently. Nothing here uses the network.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import math
import os
import re
import secrets
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, cast

NAME = "mac"

# ---------- the Objective-C runtime ----------
# Loaded libraries, cached. Every load and every prototype is set up once, under _LOCK, before anything else uses it.
_OBJC: dict[str, Any] = {}
_LOCK = threading.Lock()


def _runtime() -> Any:
    """libobjc with AppKit loaded (so NSApplication, NSWindow... exist)."""
    with _LOCK:
        if "lib" not in _OBJC:
            lib = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc") or "/usr/lib/libobjc.A.dylib")
            lib.objc_getClass.restype = ctypes.c_void_p
            lib.objc_getClass.argtypes = [ctypes.c_char_p]
            lib.sel_registerName.restype = ctypes.c_void_p
            lib.sel_registerName.argtypes = [ctypes.c_char_p]
            ctypes.cdll.LoadLibrary(
                ctypes.util.find_library("AppKit") or "/System/Library/Frameworks/AppKit.framework/AppKit"
            )
            _OBJC["lib"] = lib
        return _OBJC["lib"]


def _send(obj: Any, selector: str, *args: Any, restype: Any = ctypes.c_void_p, argtypes: Any = ()) -> Any:
    """[obj selector:args...]: objc_msgSend called with the exact types (required on Apple silicon)."""
    lib = _runtime()
    fn = ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p, *argtypes)(
        cast(int, ctypes.cast(lib.objc_msgSend, ctypes.c_void_p).value)
    )
    return fn(obj, lib.sel_registerName(selector.encode()), *args)


def _cls(name):
    return _runtime().objc_getClass(name.encode())


def _nsstring(text):
    return _send(_cls("NSString"), "stringWithUTF8String:", text.encode("utf-8"), argtypes=(ctypes.c_char_p,))


def _app():
    return _send(_cls("NSApplication"), "sharedApplication")


def _nswindow(window):
    """The NSWindow of a Qt window (winId() is its NSView)."""
    view = ctypes.c_void_p(int(window.winId()))
    return _send(view, "window")


# ---------- privacy ----------
NS_WINDOW_SHARING_NONE = 0
NS_WINDOW_SHARING_READ_ONLY = 1


def block_captures(window, on):
    """NSWindow.sharingType = none: the window is left out of screenshots and screen recordings made by other apps
    (macOS 15 may still let a few system captures see it; docs/BUILDING-MAC.md)."""
    try:
        win = _nswindow(window)
        if not win:
            return None
        value = NS_WINDOW_SHARING_NONE if on else NS_WINDOW_SHARING_READ_ONLY
        _send(win, "setSharingType:", value, restype=None, argtypes=(ctypes.c_ulong,))
        return "excluded" if on else "off"
    except Exception:
        return None


def app_identity():
    """Nothing to do: a .app bundle is its own app in the Dock."""


# ---------- the window ----------
def style_window(window, dark=True):
    """The dark (darkAqua) or light (aqua) appearance for the window frame and system controls."""
    try:
        name = "NSAppearanceNameDarkAqua" if dark else "NSAppearanceNameAqua"
        appearance = _send(_cls("NSAppearance"), "appearanceNamed:", _nsstring(name),
                           argtypes=(ctypes.c_void_p,))  # fmt: skip
        win = _nswindow(window)
        if appearance and win:
            _send(win, "setAppearance:", appearance, restype=None, argtypes=(ctypes.c_void_p,))
    except Exception:
        pass


def _badge(state: str, fraction: float) -> str:
    """The Dock badge: "" (none) when idle or busy (the length is unknown: no number), "!" on error, else the
    percentage, clamped to 0-100 (NaN counts as 0)."""
    if state == "error":
        return "!"
    if state in ("none", "busy") or not state:
        return ""
    value = float(fraction)
    if not math.isfinite(value):
        value = 0.0
    return f"{int(round(min(max(value, 0.0), 1.0) * 100))}%"


class Progress:
    """Progress on the Dock icon: a badge with the percentage (no badge when idle or busy)."""

    def __init__(self, window: Any) -> None:
        self._last: str | None = None

    def set(self, state: str, fraction: float = 0.0) -> None:
        label = _badge(state, fraction)
        if label == self._last:
            return
        self._last = label
        try:
            tile = _send(_app(), "dockTile")
            _send(tile, "setBadgeLabel:", _nsstring(label) if label else None, restype=None,
                  argtypes=(ctypes.c_void_p,))  # fmt: skip
        except Exception:
            pass


def is_signed():
    """True if this is a signed .app (notifications need one). An unsigned build skips them."""
    exe = Path(sys.executable).resolve()
    bundle = next((p for p in exe.parents if p.suffix == ".app"), None)
    return bool(bundle and (bundle / "Contents" / "_CodeSignature" / "CodeResources").exists())


def notify(window, title, text, icon_path=None):
    """Notifications need a signed app (UNUserNotificationCenter). Builds are not signed yet (docs/BUILDING-MAC.md), so this
    returns False and the app asks for attention with the Dock instead."""
    return False


def remove_notification(window):
    pass


NS_INFORMATIONAL_REQUEST = 10


def attention(window):
    """The Dock icon bounces once."""
    try:
        _send(_app(), "requestUserAttention:", NS_INFORMATIONAL_REQUEST, restype=ctypes.c_long,
              argtypes=(ctypes.c_ulong,))  # fmt: skip
    except Exception:
        pass


def set_recent_tasks(exe, tasks, recent, icon, title):
    """Windows only (jump list). macOS: nothing."""


# ---------- folders and files ----------
KNOWN = {"pictures": "Pictures", "videos": "Movies", "documents": "Documents"}


def known_folder(name, home=None):
    """~/Pictures, ~/Movies, ~/Documents."""
    return Path(home or Path.home()) / KNOWN[name]


def settings_dir(app="RedactStudio", home=None):
    return Path(home or Path.home()) / "Library" / "Application Support" / app


def _absolute(path: Any) -> str:
    """The full path: `open` never reads it as an option (a name that starts with "-" stays a file name)."""
    return str(Path(path).resolve())


def open_path(path: Any) -> None:
    subprocess.Popen(["open", _absolute(path)])


def show_in_folder(path: Any) -> None:
    """Finder with the file selected."""
    subprocess.Popen(["open", "-R", _absolute(path)])


# ---------- accessibility and appearance ----------
def _workspace_flag(selector):
    try:
        ws = _send(_cls("NSWorkspace"), "sharedWorkspace")
        return bool(_send(ws, selector, restype=ctypes.c_bool))
    except Exception:
        return None


def animations_on():
    """False when "Reduce motion" is on (System Settings > Accessibility > Display)."""
    reduce = _workspace_flag("accessibilityDisplayShouldReduceMotion")
    return not reduce if reduce is not None else True


def text_scale():
    """macOS has no system-wide text size for apps (each app has its own): always 1.0."""
    return 1.0


def high_contrast_on():
    """ "Increase contrast" (System Settings > Accessibility > Display)."""
    return bool(_workspace_flag("accessibilityDisplayShouldIncreaseContrast"))


def system_colors():
    return {}


# ---------- one RedactStudio at a time ----------
_CLAIM: dict[str, Any] = {}  # one held lock per name


def claim_single_instance(name: str) -> bool:
    """A lock file in this user's own folder (Application Support: never a shared temporary folder, where another
    user could put a link in its place), held until exit (macOS lets go of it by itself if the app crashes)."""
    if name in _CLAIM:
        return True
    try:
        import fcntl

        # (a developer run with REDACTSTUDIO_DATA keeps its lock there too, as studio/paths.py does its settings)
        folder = Path(os.environ["REDACTSTUDIO_DATA"]) if os.environ.get("REDACTSTUDIO_DATA") else settings_dir()
        folder.mkdir(parents=True, exist_ok=True)
        # O_NOFOLLOW: a link at this name is an error, never followed
        nofollow = getattr(os, "O_NOFOLLOW", 0)  # (macOS has it; the name is not in Windows' os module)
        fd = os.open(folder / f"{name}.lock", os.O_RDWR | os.O_CREAT | nofollow, 0o600)
        f = os.fdopen(fd, "r+")
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)  # pyright: ignore[reportAttributeAccessIssue] fcntl.flock is macOS (this file is also checked on Windows)
        except OSError:
            f.close()
            return False
        _CLAIM[name] = f
        return True
    except Exception:
        return True


# ---------- recovery keys (the login Keychain; WRITTEN WITHOUT A MAC, see docs/BUILDING-MAC.md) ----------
KEYCHAIN_SERVICE = b"RedactStudio recovery"


def _security() -> Any:
    """The Security framework with every function used here declared once (argument and return types), under _LOCK."""
    with _LOCK:
        if "security" not in _OBJC:
            sec = ctypes.cdll.LoadLibrary(
                ctypes.util.find_library("Security") or "/System/Library/Frameworks/Security.framework/Security"
            )
            c_void, c_u32, c_i32 = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int32
            find = sec.SecKeychainFindGenericPassword
            find.restype = c_i32
            find.argtypes = [c_void, c_u32, ctypes.c_char_p, c_u32, ctypes.c_char_p,
                             ctypes.POINTER(c_u32), ctypes.POINTER(c_void), ctypes.POINTER(c_void)]  # fmt: skip
            add = sec.SecKeychainAddGenericPassword
            add.restype = c_i32
            add.argtypes = [c_void, c_u32, ctypes.c_char_p, c_u32, ctypes.c_char_p, c_u32, ctypes.c_char_p,
                            ctypes.POINTER(c_void)]  # fmt: skip
            free = sec.SecKeychainItemFreeContent
            free.restype = c_i32
            free.argtypes = [c_void, c_void]
            delete = sec.SecKeychainItemDelete
            delete.restype = c_i32
            delete.argtypes = [c_void]
            cf = ctypes.cdll.LoadLibrary(
                ctypes.util.find_library("CoreFoundation")
                or "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
            )
            cf.CFRelease.restype = None
            cf.CFRelease.argtypes = [c_void]
            _OBJC["security"] = sec
            _OBJC["corefoundation"] = cf
        return _OBJC["security"]


def _release(ref: int | None) -> None:
    """CFRelease of a reference the Keychain returned to us (each one is released exactly once)."""
    if ref:
        _security()
        _OBJC["corefoundation"].CFRelease(ctypes.c_void_p(ref))


def _lookup(account: bytes) -> tuple[int, bytes | None, int | None]:
    """(status, key bytes or None, item reference or None) of this recovery key. The caller releases the item."""
    sec = _security()
    length, data, item = ctypes.c_uint32(0), ctypes.c_void_p(), ctypes.c_void_p()
    status = sec.SecKeychainFindGenericPassword(None, len(KEYCHAIN_SERVICE), KEYCHAIN_SERVICE, len(account), account,
                                                ctypes.byref(length), ctypes.byref(data), ctypes.byref(item))  # fmt: skip
    if status != 0:
        return status, None, None
    try:
        key = ctypes.string_at(data.value, length.value) if data.value else b""
    finally:
        if data.value:
            sec.SecKeychainItemFreeContent(None, data)
    return status, key, item.value


def protect_key(key: bytes) -> bytes | None:
    """The key goes into this user's login Keychain under a random name; the file keeps only that name."""
    try:
        account = secrets.token_hex(12).encode()
        sec = _security()
        status = sec.SecKeychainAddGenericPassword(None, len(KEYCHAIN_SERVICE), KEYCHAIN_SERVICE, len(account),
                                                   account, len(key), bytes(key), None)  # fmt: skip
        return b"kc:" + account if status == 0 else None
    except Exception:
        return None


def unprotect_key(blob: bytes) -> bytes | None:
    try:
        if not blob.startswith(b"kc:"):
            return None
        status, key, item = _lookup(bytes(blob[3:]))
        _release(item)
        return key if status == 0 else None
    except Exception:
        return None


def forget_key(blob: bytes) -> None:
    try:
        if blob.startswith(b"kc:"):
            status, _, item = _lookup(bytes(blob[3:]))
            try:
                if status == 0 and item:
                    _security().SecKeychainItemDelete(ctypes.c_void_p(item))
            finally:
                _release(item)
    except Exception:
        pass


# ---------- text ----------
KEYS = {"Ctrl": "⌘", "Meta": "⌃", "Alt": "⌥", "Shift": "⇧", "Left": "←", "Right": "→", "Up": "↑", "Down": "↓"}


MODIFIER_ORDER = ["Meta", "Alt", "Shift", "Ctrl"]


def _keys(mods: list[str], key: str) -> str:
    mods = sorted((m for m in mods if m in MODIFIER_ORDER), key=MODIFIER_ORDER.index)
    return " ".join([KEYS[m] for m in mods] + [KEYS.get(key, key)])


def shortcut_text(sequence: str) -> str:
    """macOS style: Ctrl+Shift+Z -> ⇧ ⌘ Z (Qt's Ctrl is the Command key on macOS; the order is the Mac one)."""
    parts = sequence.split("+")  # (no shortcut in commands.py uses the + key itself; Ctrl+= is shown as ⌘ +)
    return _keys(parts[:-1], {"=": "+", "-": "−"}.get(parts[-1], parts[-1]))


# "Ctrl Shift Z", "Ctrl +", "Shift F8" inside a sentence: modifier names, then one key
_COMBO = re.compile(r"\b((?:(?:Ctrl|Shift|Alt) )+)(F\d{1,2}\b|[A-Z0-9](?!\w)|[,/+−=\-])")


def key_words(text):
    """The app's sentences name Windows keys ("Press Ctrl Shift Z", "hold Alt"). On macOS: "Press ⇧ ⌘ Z",
    "hold Option". A word on its own (Shift-click) stays."""
    text = _COMBO.sub(lambda m: _keys(m.group(1).split(), m.group(2)), text)
    text = re.sub(r"\b(?:Ctrl|Control)\b", "Command", text)
    return re.sub(r"\bAlt\b", "Option", text)


def user_paths():
    home = str(Path.home())
    return [home, "/Users/" + os.environ.get("USER", "")] if os.environ.get("USER") else [home]


def physical_cores():
    """sysctl hw.physicalcpu (Apple silicon has no SMT: the same as the logical count there)."""
    try:
        out = subprocess.run(["sysctl", "-n", "hw.physicalcpu"], capture_output=True, text=True, timeout=5).stdout
        return max(1, int(out.strip()))
    except Exception:
        return os.cpu_count() or 1
