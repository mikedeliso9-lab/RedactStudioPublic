"""Windows touches: a dark window frame (Mica backdrop on Windows 11), progress on the taskbar button, and a local
notification when a long export finishes while the window is in the background. Everything is local Windows API
(nothing is sent anywhere) and every call fails silently: on an older Windows the app simply looks as before."""

import ctypes
import os
from ctypes import wintypes
from typing import cast

from . import brand

# ---------- the window frame ----------
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_BORDER_COLOR = 34
DWMWA_CAPTION_COLOR = 35
DWMWA_SYSTEMBACKDROP_TYPE = 38
DWMSBT_MAINWINDOW = 2  # Mica


# The window's background in each palette (studio/qml/theme/Theme.qml base), as Windows COLORREF 0x00BBGGRR
FRAME_COLORS = {False: 0x00F7F6F4, True: 0x00191612}


def dark_frame(hwnd, dark=True):
    """The frame Windows draws (border, resize shadow, the brief moment before the first frame) in the colours of the
    app's palette: dark or light mode, a border and caption of the window's background colour (Windows 10 2004+ / 11),
    and the Mica backdrop (Windows 11 22H2+). The app draws its own title bar. Returns what was applied, for the
    log."""
    applied = []
    try:
        dwm = ctypes.windll.dwmapi
    except OSError:
        return applied
    for attr, value, name in (
        (DWMWA_USE_IMMERSIVE_DARK_MODE, 1 if dark else 0, "dark mode" if dark else "light mode"),
        (DWMWA_BORDER_COLOR, FRAME_COLORS[bool(dark)], "border"),
        (DWMWA_CAPTION_COLOR, FRAME_COLORS[bool(dark)], "caption"),
        (DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_MAINWINDOW, "mica"),
    ):
        v = ctypes.c_int(value)
        try:
            if dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), attr, ctypes.byref(v), ctypes.sizeof(v)) == 0:
                applied.append(name)
        except Exception:
            pass
    return applied


# ---------- progress on the taskbar button (ITaskbarList3) ----------
TBPF_NOPROGRESS, TBPF_INDETERMINATE, TBPF_NORMAL, TBPF_ERROR, TBPF_PAUSED = 0, 1, 2, 4, 8
STATES = {"none": TBPF_NOPROGRESS, "busy": TBPF_INDETERMINATE, "normal": TBPF_NORMAL, "error": TBPF_ERROR,
          "paused": TBPF_PAUSED}  # fmt: skip


class GUID(ctypes.Structure):
    _fields_ = [("data", ctypes.c_ubyte * 16)]

    @classmethod
    def of(cls, text):
        import uuid

        g = cls()
        ctypes.memmove(g.data, uuid.UUID(text).bytes_le, 16)
        return g


CLSID_TaskbarList = "{56FDF344-FD6D-11d0-958A-006097C9A090}"
IID_ITaskbarList3 = "{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}"


class Taskbar:
    """The taskbar button of one window: set(state, fraction). Silent if Windows doesn't offer it."""

    def __init__(self, hwnd):
        self.hwnd = wintypes.HWND(hwnd)
        self.obj = None
        self.last = None
        try:
            ole32 = ctypes.windll.ole32
            ole32.CoInitialize(None)
            obj = ctypes.c_void_p()
            clsid, iid = GUID.of(CLSID_TaskbarList), GUID.of(IID_ITaskbarList3)
            if ole32.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(obj)) == 0:
                self.obj = obj
                self._call(3, [])  # HrInit
        except Exception:
            self.obj = None

    def _call(self, index, args, types=()):
        vtable = ctypes.cast(cast(ctypes.c_void_p, self.obj), ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(vtable[index])
        return fn(self.obj, *args)

    def set(self, state, fraction=0.0):
        """state: none, busy, normal, paused, error; fraction 0-1 (ignored for none / busy)."""
        if self.obj is None:
            return
        value = int(max(0.0, min(1.0, fraction)) * 1000)
        if (state, value) == self.last:
            return
        self.last = (state, value)
        try:
            self._call(10, [self.hwnd, STATES.get(state, 0)], (wintypes.HWND, ctypes.c_int))  # SetProgressState
            if state in ("normal", "paused", "error"):
                self._call(9, [self.hwnd, value, 1000], (wintypes.HWND, ctypes.c_ulonglong, ctypes.c_ulonglong))
        except Exception:
            self.obj = None


# ---------- a local notification (a tray balloon, shown by Windows as a notification) ----------
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_ICON, NIF_TIP, NIF_INFO = 0x2, 0x4, 0x10
NIIF_USER, NIIF_NOSOUND = 0x4, 0x10


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


def notify(hwnd, title, text, icon_path=None):
    """Show a Windows notification (title + one line; NEVER a file name). The tray entry it needs is removed again
    by remove_notification(). Returns True if Windows took it."""
    try:
        shell32, user32 = ctypes.windll.shell32, ctypes.windll.user32
        data = NOTIFYICONDATAW()
        data.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        data.hWnd = wintypes.HWND(hwnd)
        data.uID = 7177
        data.uFlags = NIF_ICON | NIF_TIP | NIF_INFO
        icon = None
        if icon_path and os.path.exists(icon_path):
            user32.LoadImageW.restype = wintypes.HANDLE
            icon = user32.LoadImageW(None, str(icon_path), 1, 0, 0, 0x10 | 0x40)  # IMAGE_ICON, LOADFROMFILE|DEFAULTSIZE
        user32.LoadIconW.restype = wintypes.HICON  # (a handle: 64 bits, never cut to an int)
        data.hIcon = icon or user32.LoadIconW(None, wintypes.LPCWSTR(32512))
        data.szTip = "RedactStudio"
        data.szInfoTitle = title[:63]
        data.szInfo = text[:255]
        data.dwInfoFlags = NIIF_USER | NIIF_NOSOUND
        data.hBalloonIcon = data.hIcon
        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(data))
        added = bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(data)))
        if icon:  # (Windows keeps its own copy; the one loaded from the file is ours to free. Never the system's)
            user32.DestroyIcon(wintypes.HICON(icon))
        return added
    except Exception:
        return False


def remove_notification(hwnd):
    try:
        data = NOTIFYICONDATAW()
        data.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        data.hWnd = wintypes.HWND(hwnd)
        data.uID = 7177
        ctypes.windll.shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(data))
    except Exception:
        pass


class FLASHWINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("hwnd", wintypes.HWND),
        ("dwFlags", wintypes.DWORD),
        ("uCount", wintypes.UINT),
        ("dwTimeout", wintypes.DWORD),
    ]


def flash_taskbar(hwnd):
    """Flash the taskbar button until the window is brought forward (when a notification can't be shown)."""
    try:
        info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), wintypes.HWND(hwnd), 0x2 | 0xC, 0, 0)  # FLASHW_TRAY | TIMERNOFG
        ctypes.windll.user32.FlashWindowEx(ctypes.byref(info))
        return True
    except Exception:
        return False


# ---------- the jump list (right-click on the taskbar button) ----------
APP_ID = brand.APP_USER_MODEL_ID
CLSID_DestinationList = "{77F10CF0-3DB5-4966-B520-B7C54FD35ED6}"
IID_ICustomDestinationList = "{6332DEBF-87B5-4670-90C0-5E57B408A49E}"
CLSID_EnumerableObjectCollection = "{2D3468C1-36A7-43B6-AC24-D3F02FD9607A}"
IID_IObjectCollection = "{5632B1A4-E38A-400A-928A-D4CD63230295}"
IID_IObjectArray = "{92CA9DCD-5622-4BBA-A805-5E9F541BD8C9}"
CLSID_ShellLink = "{00021401-0000-0000-C000-000000000046}"
IID_IShellLinkW = "{000214F9-0000-0000-C000-000000000046}"
IID_IPropertyStore = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"
PKEY_Title_fmtid, PKEY_Title_pid = "{F29F85E0-4FF9-1068-AB91-08002B27B3D9}", 2


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                ("pwszVal", ctypes.c_wchar_p), ("pad", ctypes.c_void_p)]  # fmt: skip


def _com(obj, index, types, *args):
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(vtable[index])(obj, *args)


def _create(clsid, iid):
    obj = ctypes.c_void_p()
    hr = ctypes.windll.ole32.CoCreateInstance(
        ctypes.byref(GUID.of(clsid)), None, 1, ctypes.byref(GUID.of(iid)), ctypes.byref(obj)
    )
    if hr != 0:
        raise OSError(f"CoCreateInstance {hr:#x}")
    return obj


def _release(obj):
    if obj:
        _com(obj, 2, ())


def _link(exe, arguments, title, icon_path, description=""):
    """An IShellLink that starts `exe arguments`, shown as `title` in the jump list."""
    link = _create(CLSID_ShellLink, IID_IShellLinkW)
    _com(link, 20, (ctypes.c_wchar_p,), exe)  # SetPath
    _com(link, 11, (ctypes.c_wchar_p,), arguments)  # SetArguments
    if description:
        _com(link, 7, (ctypes.c_wchar_p,), description)  # SetDescription
    _com(link, 17, (ctypes.c_wchar_p, ctypes.c_int), icon_path or exe, 0)  # SetIconLocation
    store = ctypes.c_void_p()
    hr = _com(
        link,
        0,
        (ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)),
        ctypes.byref(GUID.of(IID_IPropertyStore)),
        ctypes.byref(store),
    )  # fmt: skip  (QueryInterface)
    if hr != 0 or not store:
        _release(link)
        raise OSError(f"QueryInterface {hr & 0xFFFFFFFF:#x}")
    key = PROPERTYKEY(GUID.of(PKEY_Title_fmtid), PKEY_Title_pid)
    value = PROPVARIANT(31, 0, 0, 0, title, None)  # VT_LPWSTR
    _com(store, 6, (ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT)), ctypes.byref(key), ctypes.byref(value))
    _com(store, 7, ())  # Commit
    _release(store)
    return link


def set_jump_list(exe, tasks, recent, icon_path=None, recent_title="Recent results"):
    """tasks: [(title, arguments)]; recent: [(title, path of a SAVED copy)] (never originals). Returns True if
    Windows took the list."""
    links = []
    dest = None
    try:
        ctypes.windll.ole32.CoInitialize(None)
        dest = _create(CLSID_DestinationList, IID_ICustomDestinationList)
        _com(dest, 3, (ctypes.c_wchar_p,), APP_ID)  # SetAppID
        slots = wintypes.UINT()
        removed = ctypes.c_void_p()
        hr = _com(dest, 4, (ctypes.POINTER(wintypes.UINT), ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)),
                  ctypes.byref(slots), ctypes.byref(GUID.of(IID_IObjectArray)), ctypes.byref(removed))  # fmt: skip
        if hr != 0:
            return False
        _release(removed)
        if recent:
            coll = _create(CLSID_EnumerableObjectCollection, IID_IObjectCollection)
            for title, path in recent[: max(0, int(slots.value) - len(tasks))]:
                link = _link(str(path), "", title, None, "A saved copy")
                links.append(link)
                _com(coll, 5, (ctypes.c_void_p,), link)  # AddObject
            _com(dest, 5, (ctypes.c_wchar_p, ctypes.c_void_p), recent_title, coll)  # AppendCategory
            _release(coll)
        coll = _create(CLSID_EnumerableObjectCollection, IID_IObjectCollection)
        for title, arguments in tasks:
            link = _link(exe, arguments, title, icon_path)
            links.append(link)
            _com(coll, 5, (ctypes.c_void_p,), link)
        _com(dest, 7, (ctypes.c_void_p,), coll)  # AddUserTasks
        _release(coll)
        return _com(dest, 8, ()) == 0  # CommitList
    except Exception:
        return False
    finally:
        for link in links:
            _release(link)
        _release(dest)


def clear_jump_list():
    try:
        ctypes.windll.ole32.CoInitialize(None)
        dest = _create(CLSID_DestinationList, IID_ICustomDestinationList)
        _com(dest, 10, (ctypes.c_wchar_p,), APP_ID)  # DeleteList
        _release(dest)
        return True
    except Exception:
        return False
