"""The platform interface: every function windows.py and mac.py both provide, with what it must do.

Rules for every function: it never raises (a missing system feature is not an error: return the "not possible"
value), never uses the network, and never writes a file name or the user's name anywhere.
"""

from __future__ import annotations

# name -> what it does (tests/test_platform.py checks both modules have every one)
INTERFACE = {
    "NAME": "'windows' or 'mac'",
    # privacy
    "block_captures": "(window, on) -> 'excluded' | 'black' | 'off' | None: keep the window out of screenshots and "
    "screen recordings (on) or allow them (off); None = not possible",
    "app_identity": "() -> None: the app shows as itself (Windows: own taskbar button; macOS: nothing to do)",
    # the window
    "style_window": "(window, dark) -> None: the window frame in the light or dark palette (Windows: title bar / Mica; macOS: aqua / darkAqua)",
    "Progress": "class (window) with .set(state, fraction): progress outside the window (Windows: taskbar button; "
    "macOS: Dock badge). state: 'none', 'normal', 'paused', 'error'",
    "notify": "(window, title, text, icon_path) -> bool: a system notification; False if not shown",
    "remove_notification": "(window) -> None",
    "attention": "(window) -> None: ask for attention without a notification (flash / Dock bounce)",
    "set_recent_tasks": "(exe, tasks, recent, icon, title) -> None: Windows jump list; macOS: nothing",
    # folders and files
    "known_folder": "(name) -> Path | None: 'pictures', 'videos', 'documents' as the system knows them",
    "settings_dir": "(app) -> Path: where an installed copy keeps its settings",
    "open_path": "(path) -> None: open a file or folder with the system's own app",
    "show_in_folder": "(path) -> None: show the file selected in the file manager",
    # accessibility and appearance
    "animations_on": "() -> bool: False when the user turned animations / motion off",
    "text_scale": "() -> float: how much bigger the user made text (Windows: Settings > Accessibility > Text size, "
    "1.0-2.25; macOS: 1.0, apps choose their own sizes)",
    "high_contrast_on": "() -> bool: Windows contrast themes / macOS Increase contrast",
    "system_colors": "() -> dict: the contrast theme's colours (Windows), or {}",
    # recovery files (engine/vault.py): a random key only this user on this computer can read back
    "protect_key": "(key: bytes) -> bytes | None: the key protected by the system for this user only (Windows DPAPI; "
    "macOS: kept in the login Keychain, the bytes returned only name it); None = not possible",
    "unprotect_key": "(blob) -> bytes | None: the key back; None for another user, another computer or a damaged blob",
    "forget_key": "(blob) -> None: the key is not needed any more (macOS: removed from the Keychain)",
    # one RedactStudio at a time
    "claim_single_instance": "(name) -> bool: True if this start is the first one (held until exit)",
    # text
    "shortcut_text": "(sequence) -> str: how a shortcut is shown ('Ctrl Z' on Windows, '⌘ Z' on macOS)",
    "key_words": "(text) -> str: shortcut names inside a sentence the way the system writes them ('Press Ctrl O' "
    "stays on Windows; macOS: 'Press ⌘ O', 'hold Command')",
    "user_paths": "() -> list[str]: path beginnings that hold the user's name (scrubbed from crash details)",
    # the machine
    "physical_cores": "() -> int: processor cores (not the logical processors of SMT / Hyper-Threading); "
    "os.cpu_count() if unknown",
}
