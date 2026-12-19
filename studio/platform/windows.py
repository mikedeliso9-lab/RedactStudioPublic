"""Windows: the platform interface (studio/platform/base.py) with Windows' own API (ctypes, no extra libraries).
Moved here unchanged from motion.py, privacy.py, paths.py, instance.py and app.py; native.py holds the taskbar,
notification and jump list code. Every call fails silently."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, cast

from studio import brand

NAME = "windows"

if sys.platform == "win32":  # the structures are defined once, here (not on every call)
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("data", ctypes.c_ubyte * 16)]

    class DataBlob(ctypes.Structure):
        """DATA_BLOB (DPAPI): a byte count and a pointer to the bytes."""

        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


# The Windows DLLs this module calls: each one is a handle of its own (never the shared ctypes.windll objects, whose
# argument types another thread could change while this one calls them), with its prototypes set once, under _WIN_LOCK.
_WIN: dict[str, Any] = {}
_WIN_LOCK = threading.Lock()


def _dll(name: str) -> Any:
    with _WIN_LOCK:
        if name not in _WIN:
            dll = ctypes.WinDLL(name, use_last_error=True)
            _set_prototypes(name, dll)
            _WIN[name] = dll
        return _WIN[name]


def _set_prototypes(name: str, dll: Any) -> None:
    if name == "user32":
        dll.SetWindowDisplayAffinity.restype = wintypes.BOOL
        dll.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    elif name == "shell32":
        fn = dll.SHGetKnownFolderPath
        fn.restype = ctypes.c_long
        fn.argtypes = [ctypes.POINTER(GUID), wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
    elif name == "ole32":
        dll.CoTaskMemFree.restype = None
        dll.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    elif name == "crypt32":
        for fn in (dll.CryptProtectData, dll.CryptUnprotectData):
            fn.restype = wintypes.BOOL
            fn.argtypes = [ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                           ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DataBlob)]  # fmt: skip
    elif name == "kernel32":
        dll.CreateMutexW.restype = ctypes.c_void_p
        dll.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        dll.CloseHandle.restype = wintypes.BOOL
        dll.CloseHandle.argtypes = [ctypes.c_void_p]
        dll.LocalFree.restype = ctypes.c_void_p
        dll.LocalFree.argtypes = [ctypes.c_void_p]


# ---------- privacy ----------
WDA_NONE = 0x00  # shown normally in captures
WDA_MONITOR = 0x01  # black in captures (every Windows since 7)
WDA_EXCLUDEFROMCAPTURE = 0x11  # left out of captures (Windows 10 2004 and later)


def block_captures(window, on):
    """Keep this window out of screenshots and screen recordings (on), or let them see it (off).
    Returns "excluded", "black", "off" or None (not possible)."""
    try:
        from ctypes import wintypes

        user32 = _dll("user32")
        hwnd = wintypes.HWND(int(window.winId()))
        if not on:
            return "off" if user32.SetWindowDisplayAffinity(hwnd, WDA_NONE) else None
        if user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE):
            return "excluded"
        if user32.SetWindowDisplayAffinity(hwnd, WDA_MONITOR):
            return "black"
    except Exception:
        pass
    return None


def app_identity():
    """Tell Windows this is its own app, so the taskbar shows our icon, not Python's."""
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(brand.APP_USER_MODEL_ID)
    except Exception:
        pass


# ---------- the window ----------
def style_window(window, dark=True):
    """The window frame in the app's light or dark palette (Mica backdrop on Windows 11)."""
    from .. import native

    native.dark_frame(int(window.winId()), dark)


class Progress:
    """Progress on the taskbar button."""

    def __init__(self, window):
        from .. import native

        self._bar = native.Taskbar(int(window.winId()))

    def set(self, state, fraction=0.0):
        self._bar.set(state, fraction)


def notify(window, title, text, icon_path=None):
    from .. import native

    return native.notify(int(window.winId()), title, text, icon_path)


def remove_notification(window):
    from .. import native

    native.remove_notification(int(window.winId()))


def attention(window):
    from .. import native

    native.flash_taskbar(int(window.winId()))


def set_recent_tasks(exe, tasks, recent, icon, title):
    from .. import native

    native.set_jump_list(exe, tasks, recent, icon, title)


# ---------- folders and files ----------
# Windows known folders (KNOWNFOLDERID): found with SHGetKnownFolderPath, so a moved folder or one kept in OneDrive works
KNOWN_FOLDERS = {
    "documents": ("{FDD39AD0-238F-46AF-ADB4-6C85480369C7}", "Documents"),
    "pictures": ("{33E28130-4E1E-4676-835A-98395C3BC3BB}", "Pictures"),
    "videos": ("{18989B1D-99B5-455B-841C-AB7C74E4DDFC}", "Videos"),
}


def known_folder(name):
    """The user's Documents / Pictures / Videos folder, wherever Windows keeps it. Falls back to the home folder."""
    guid, fallback = KNOWN_FOLDERS[name]
    try:
        import uuid

        g = GUID()
        ctypes.memmove(g.data, uuid.UUID(guid).bytes_le, 16)
        out = ctypes.c_wchar_p()
        if _dll("shell32").SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)) == 0:
            try:
                folder = Path(cast(str, out.value))
            finally:
                _dll("ole32").CoTaskMemFree(ctypes.cast(out, ctypes.c_void_p))
            if folder.is_dir():
                return folder
    except Exception:
        pass
    return Path.home() / fallback


def settings_dir(app="RedactStudio"):
    return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / app


def open_path(path):
    os.startfile(str(path))


def show_in_folder(path):
    """Open Explorer with the file selected."""
    subprocess.Popen(["explorer", "/select,", str(Path(path))])


# ---------- accessibility and appearance ----------
SPI_GETCLIENTAREAANIMATION = 0x1042
SPI_GETHIGHCONTRAST = 0x0042
HCF_HIGHCONTRASTON = 0x1


def animations_on():
    """False when the user turned animations off ("Show animations in Windows")."""
    try:
        import ctypes
        from ctypes import wintypes

        value = wintypes.BOOL(True)
        if ctypes.windll.user32.SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(value), 0):
            return bool(value.value)
    except Exception:
        pass
    return True


def text_scale():
    """Windows' "Text size" (Settings > Accessibility): HKCU\\Software\\Microsoft\\Accessibility TextScaleFactor, in
    percent (100-225; missing = 100)."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Accessibility") as k:
            value, _ = winreg.QueryValueEx(k, "TextScaleFactor")
        return min(max(int(value), 100), 225) / 100.0
    except Exception:
        return 1.0


def high_contrast_on():
    """True when Windows' high contrast mode (Contrast themes) is on."""
    try:
        import ctypes
        from ctypes import wintypes

        class HIGHCONTRAST(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwFlags", wintypes.DWORD), ("lpszDefaultScheme", wintypes.LPWSTR)]

        hc = HIGHCONTRAST()
        hc.cbSize = ctypes.sizeof(HIGHCONTRAST)
        if ctypes.windll.user32.SystemParametersInfoW(SPI_GETHIGHCONTRAST, hc.cbSize, ctypes.byref(hc), 0):
            return bool(hc.dwFlags & HCF_HIGHCONTRASTON)
    except Exception:
        pass
    return False


# GetSysColor indexes: what a Windows contrast theme sets
SYS_COLORS = {
    "window": 5,
    "text": 8,
    "highlight": 13,
    "highlightText": 14,
    "buttonFace": 15,
    "grayText": 17,
    "buttonText": 18,
    "hotlight": 26,
}


def system_colors():
    """The current Windows system colours as "#rrggbb" (in a contrast theme: the theme's own colours)."""
    try:
        import ctypes

        get = ctypes.windll.user32.GetSysColor
        out = {}
        for name, index in SYS_COLORS.items():
            v = get(index)  # 0x00BBGGRR
            out[name] = f"#{v & 0xFF:02x}{(v >> 8) & 0xFF:02x}{(v >> 16) & 0xFF:02x}"
        return out
    except Exception:
        return {}


# ---------- recovery keys (DPAPI) ----------
CRYPTPROTECT_UI_FORBIDDEN = 0x01


def _dpapi(data, protect):
    """CryptProtectData / CryptUnprotectData for the current user (no description, no extra entropy, never a
    prompt). Returns bytes or None."""
    buffer = None
    try:
        crypt32, kernel32 = _dll("crypt32"), _dll("kernel32")
        buffer = ctypes.create_string_buffer(bytes(data), len(data))
        source = DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
        out = DataBlob()
        call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
        if not call(ctypes.byref(source), None, None, None, None, CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out)):
            return None
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            # the output holds the key (decrypt): zeroed before Windows frees it
            if out.pbData and out.cbData:
                ctypes.memset(ctypes.cast(out.pbData, ctypes.c_void_p), 0, out.cbData)
            kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))
    except Exception:
        return None
    finally:
        if buffer is not None:  # our own copy of the input (the key, when protecting) is cleared too
            ctypes.memset(ctypes.addressof(buffer), 0, len(data))


def protect_key(key):
    """DPAPI, this Windows user only: another user (or this file copied to another computer) can't read it back."""
    return _dpapi(key, True)


def unprotect_key(blob):
    return _dpapi(blob, False)


def forget_key(blob):
    """Nothing to do: the key lives only inside the recovery file."""


# ---------- one RedactStudio at a time ----------
_CLAIM: dict[str, int] = {}  # one held mutex per name


def claim_single_instance(name: str) -> bool:
    """A named Windows mutex for this user and data folder, held until exit (Windows lets go of it by itself if the
    app crashes). Two starts at the same moment can't both get it. Each name keeps its own handle."""
    if name in _CLAIM:
        return True
    try:
        # (use_last_error: ctypes keeps the error of THIS call; GetLastError() could read another call's)
        kernel32 = _dll("kernel32")
        handle = kernel32.CreateMutexW(None, False, "Local\\" + name)
        already = ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
    except Exception:
        return True  # no mutex: behave as before (first come, first served)
    if not handle:
        return True  # (the per-user pipe still hands files over: studio/instance.py)
    if already:
        kernel32.CloseHandle(handle)
        return False
    _CLAIM[name] = handle
    return True


# ---------- text ----------
SHORTCUT_TEXT = {"Ctrl+=": "Ctrl +", "Ctrl+-": "Ctrl −", "Left": "←", "Right": "→", "Ctrl+/": "Ctrl /"}


def shortcut_text(sequence):
    """How a shortcut is shown: Ctrl+Shift+Z -> Ctrl Shift Z, Ctrl+= -> Ctrl +."""
    return SHORTCUT_TEXT.get(sequence, sequence.replace("+", " "))


def key_words(text):
    """Sentences are written with Windows key names already."""
    return text


def user_paths():
    home = os.environ.get("USERPROFILE") or str(Path.home())
    return [home, home.replace("\\", "/")]


def physical_cores():
    """GetLogicalProcessorInformationEx(RelationProcessorCore): one record per core, whatever SMT does."""
    try:
        import ctypes

        k32 = ctypes.windll.kernel32
        size = ctypes.c_ulong(0)
        k32.GetLogicalProcessorInformationEx(0, None, ctypes.byref(size))
        buf = ctypes.create_string_buffer(size.value)
        if not size.value or not k32.GetLogicalProcessorInformationEx(0, buf, ctypes.byref(size)):
            return os.cpu_count() or 1
        cores, off = 0, 0
        while off < size.value:
            # each record: Relationship (DWORD), Size (DWORD), then the relationship's data
            rel = int.from_bytes(buf.raw[off : off + 4], "little")
            n = int.from_bytes(buf.raw[off + 4 : off + 8], "little")
            if n <= 0:
                break
            cores += rel == 0
            off += n
        return cores or (os.cpu_count() or 1)
    except Exception:
        return os.cpu_count() or 1
