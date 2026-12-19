"""Every action in the app, with its shortcut. The menus, the command palette (Ctrl K) and the keyboard shortcuts
all come from this one list, so they always agree. The actions themselves run in Main.qml (runCommand)."""

from .i18n import tr

# (id, label, shortcut, menu, hint). The shortcut is a Qt key sequence ("" = none).
COMMANDS = [
    ("open", "Open files", "Ctrl+O", "File", ""),
    ("openProject", "Open project...", "Ctrl+Shift+O", "File", "A .redact project, with its password"),
    ("saveProject", "Save project", "Ctrl+S", "File", "Your edit, encrypted with a password; never the video"),
    ("saveProjectAs", "Save project as...", "Ctrl+Shift+S", "File", "A new project file"),
    ("export", "Export", "Ctrl+E", "File", "Add the file on screen to the export queue"),
    ("cleanOnly", "Remove hidden data only", "", "File", "Exports a clean copy; no face is redacted"),
    ("inspect", "Inspect hidden data...", "Ctrl+I", "File", "Lists every hidden item in the file on screen"),
    ("closeFile", "Close file", "Ctrl+W", "File", ""),
    ("openOutput", "Show saved files in folder", "", "File", ""),
    ("home", "Go to Home", "Ctrl+Shift+H", "File", ""),
    ("quit", "Quit RedactStudio", "Ctrl+Q", "File", ""),
    ("undo", "Undo", "Ctrl+Z", "Edit", ""),
    ("redo", "Redo", "Ctrl+Shift+Z", "Edit", ""),
    ("resetFaces", "Reset faces", "", "Edit", "Clear your face choices for this file"),
    ("duplicateArea", "Duplicate the area", "Ctrl+D", "Edit", "The selected area"),
    ("deleteArea", "Delete the area", "Delete", "Edit", "The selected area"),
    ("styleBlur", "Style: Blur", "B", "Edit", ""),
    ("stylePixelate", "Style: Pixelate", "P", "Edit", ""),
    ("styleSolid", "Style: Solid", "Shift+S", "Edit", ""),
    ("styleSticker", "Style: Sticker", "Shift+K", "Edit", ""),
    ("coverageDown", "Coverage smaller", "[", "Edit", ""),
    ("coverageUp", "Coverage bigger", "]", "Edit", ""),
    ("scopeFrame", "A click changes: this frame", "", "Edit", "Videos"),
    ("scopeFromHere", "A click changes: from here", "", "Edit", "Videos"),
    ("scopeAll", "A click changes: all frames", "", "Edit", "Videos"),
    ("analyze", "Analyze video", "", "Edit", "Follow every face through the whole video"),
    ("captionsMake", "Make captions", "Ctrl+Shift+C", "Edit", "Listens to the video on this computer"),
    ("captionsShow", "Show / hide captions", "C", "Edit", "Videos with captions"),
    ("redactWord", "Redact the selected words", "Ctrl+R", "Edit", "Select words in the TRANSCRIPT"),
    (
        "splitVideo",
        "Split at the playhead",
        "S",
        "Edit",
        "Videos: the video (then select a part), or the selected area",
    ),
    (
        "deleteSection",
        "Remove the part and close the gap",
        "Shift+Delete",
        "Edit",
        "Videos: between the marks I and O, or the part selected on the timeline",
    ),
    ("trimToMarks", "Keep only the part between the marks", "", "Edit", "Videos: set the marks with I and O"),
    ("resetTrim", "Put the whole video back", "", "Edit", "Videos: removes every cut and split"),
    ("splitCaption", "Split the caption at the playhead", "Alt+S", "Edit", "Videos with captions"),
    ("nextSensitive", "Next word to check", "F8", "Edit", "Sensitive words in the TRANSCRIPT"),
    ("previousSensitive", "Previous word to check", "Shift+F8", "Edit", "Sensitive words in the TRANSCRIPT"),
    ("preview", "Preview (without outlines)", "\\", "View", ""),
    ("safeAreas", "Show safe areas", "", "View", "The lines a caption box snaps to"),
    ("useProxies", "Use proxies on / off", "", "View", "Large videos: a small copy for quick editing (never exported)"),
    ("makeProxy", "Make a proxy of this video", "", "View", "A small copy for quick editing (never exported)"),
    ("reveal", "Hold to reveal the original", "H", "View", "Hold the key; at most 3 seconds"),
    ("toolSelect", "Tool: Select", "V", "View", ""),
    ("toolArea", "Tool: Add area", "R", "View", "Drag on the picture to redact an area (Shift: circle / square)"),
    ("toolCrop", "Tool: Crop", "X", "View", "Drag the box; choose its shape in PROPERTIES > CROP"),
    ("resetCrop", "Crop: the whole picture", "", "Edit", "Removes the crop"),
    ("toolHand", "Tool: Hand (pan)", "G", "View", ""),
    ("toolZoom", "Tool: Zoom", "Z", "View", ""),
    ("zoomIn", "Zoom in", "Ctrl+=", "View", ""),
    ("zoomOut", "Zoom out", "Ctrl+-", "View", ""),
    ("zoomFit", "Zoom to fit", "Ctrl+0", "View", ""),
    ("zoom100", "Actual size (100%)", "Ctrl+1", "View", ""),
    ("play", "Play / pause", "Space", "View", "Videos"),
    ("mute", "Sound on / off", "M", "View", "Videos: while playing"),
    ("shuttleBack", "Play backwards (faster each press)", "J", "View", "Videos"),
    ("shuttleStop", "Stop", "K", "View", "Videos"),
    ("shuttleForward", "Play forwards (faster each press)", "L", "View", "Videos"),
    ("frameBack", "One frame back", "Left", "View", "Videos"),
    ("frameForward", "One frame forward", "Right", "View", "Videos"),
    ("secondBack", "One second back", "Shift+Left", "View", "Videos"),
    ("secondForward", "One second forward", "Shift+Right", "View", "Videos"),
    ("markIn", "Mark in", "I", "View", "Videos: the start of a part to loop, keep or remove"),
    ("markOut", "Mark out", "O", "View", "Videos: the end of a part to loop, keep or remove"),
    ("clearMarks", "Clear the marks", "Alt+X", "View", "Videos"),
    ("loop", "Loop between the marks", "Ctrl+L", "View", "Videos: play the part between I and O again and again"),
    ("palette", "Search commands", "Ctrl+K", "View", ""),
    ("queue", "Export queue", "Ctrl+Shift+E", "Go", ""),
    ("startQueue", "Start or pause the queue", "", "Go", ""),
    ("settings", "Settings", "Ctrl+,", "Help", ""),
    ("guide", "Guide", "F1", "Help", ""),
    ("tutorial", "Tutorial", "", "Help", "The short introduction, again"),
    ("shortcuts", "Keyboard shortcuts", "Ctrl+/", "Help", "Every shortcut in one list"),
    ("privacy", "Privacy", "", "Help", "What RedactStudio does with your files"),
    ("about", "About RedactStudio", "", "Help", ""),
]

MENUS = ["File", "Edit", "View", "Go", "Help"]

# Simple mode (Advanced off) keeps only these commands: open, export, close, undo / redo, the four covers
# (SimplePanel's Cover with), deleting a cover and Esc (Simple adds covers to photos), zoom, Show saved files, Home,
# Hold to reveal, Sound, Play (SimpleTransport), Settings, quit and the Help items. Every other command is
# advanced-only: Main.qml's commandAvailable() refuses it, so its shortcut, menu item, Ctrl K entry and sheet line
# do nothing or are hidden. A new command is advanced-only until it is added here.
SIMPLE_COMMANDS = {
    "open",
    "export",
    "closeFile",
    "openOutput",
    "home",
    "deleteArea",
    "toolSelect",
    "zoomIn",
    "zoomOut",
    "zoomFit",
    "mute",
    "undo",
    "redo",
    "styleBlur",
    "stylePixelate",
    "styleSolid",
    "styleSticker",
    "reveal",
    "play",
    "settings",
    "guide",
    "tutorial",
    "shortcuts",
    "privacy",
    "about",
    "quit",
}

# macOS moves these to the app menu (RedactStudio > About, Settings..., Quit) with the system's own shortcuts
MENU_ROLES = {"about": "about", "settings": "settings", "quit": "quit"}


def menu_bar_shortcut(command):
    """The shortcut a macOS menu item carries: only ⌘ ones (a single letter there would also fire while typing in a
    text field). The others stay with the window's own shortcuts."""
    return command[2] if command[3] in MENUS and "Ctrl+" in command[2] else ""


def menu_bar():
    """The macOS menu bar: the same menus and actions as the title bar's menus on Windows."""
    return [
        {
            "name": menu,
            "title": tr(menu),
            "items": [
                {"id": c[0], "label": tr(c[1]), "shortcut": menu_bar_shortcut(c), "role": MENU_ROLES.get(c[0], "")}
                for c in COMMANDS
                if c[3] == menu
            ],
        }
        for menu in MENUS
    ]


def shortcut_text(sequence):
    """How a shortcut is shown: Windows Ctrl+Shift+Z -> Ctrl Shift Z; macOS -> ⇧ ⌘ Z (studio.platform)."""
    from .platform import current

    return current.shortcut_text(sequence)


def as_list():
    return [
        {
            "id": c[0],
            "label": tr(c[1]),
            "shortcut": c[2],
            "keys": shortcut_text(c[2]),
            "menu": c[3],
            "menuName": tr(c[3]),
            "hint": tr(c[4]) if c[4] else "",
            "menuBar": bool(menu_bar_shortcut(c)),  # macOS: the menu bar has this shortcut
            "advanced": c[0] not in SIMPLE_COMMANDS,  # hidden and refused in Simple mode (Main.qml commandAvailable)
        }
        for c in COMMANDS
    ]
