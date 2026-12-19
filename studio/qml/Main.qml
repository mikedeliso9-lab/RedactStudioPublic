import QtQuick
import QtQuick.Controls
import QtQuick.Window
import QtQuick.Dialogs
import "theme"
import "components"
import "screens"
import "workspace"

ApplicationWindow {
    id: win
    width: 1440
    height: 900
    // Never bigger than the screen (at 150-200% scaling a small screen has little room)
    minimumWidth: Math.min(1120, Screen.desktopAvailableWidth)
    minimumHeight: Math.min(720, Screen.desktopAvailableHeight)
    visible: true
    title: qsTr("RedactStudio")
    color: Theme.window
    flags: Qt.Window | Qt.FramelessWindowHint
    font.family: Theme.font

    readonly property var commands: studio.commandList()
    readonly property var advancedIds: commands.filter(c => c.advanced).map(c => c.id)   // Simple mode refuses these
    readonly property bool inWorkspace: studio.screen === "workspace"
    readonly property bool nativeMenus: studio.nativeMenus()     // macOS: the menu bar at the top of the screen
    readonly property bool menusFree: !commandPalette.opened
    property bool ready: false

    Component.onCompleted: {
        Theme.font = studio.fontFamily()
        Theme.textScale = studio.textScale()   // Windows "Make text bigger": every text size follows it
        Motion.enabled = studio.animations()
        Theme.sys = studio.systemColors()
        Theme.highContrast = studio.highContrast()
        Theme.dark = Qt.binding(() => studio.darkMode)   // Settings > Appearance, or the system's light / dark
        ready = true
    }

    function toggleMaximized() { visibility === Window.Maximized ? showNormal() : showMaximized() }

    // Remembered for next time (window.ini): the size and place when not maximized, and whether it was maximized
    property rect normalRect: Qt.rect(x, y, width, height)
    function noteNormal() { if (visibility === Window.Windowed) normalRect = Qt.rect(x, y, width, height) }
    onXChanged: noteNormal()
    onYChanged: noteNormal()
    onWidthChanged: noteNormal()
    onHeightChanged: noteNormal()
    onClosing: studio.saveWindow(normalRect.x, normalRect.y, normalRect.width, normalRect.height, visibility === Window.Maximized)

    // ---------- every action (menus, Ctrl K and keys all come here) ----------
    // THE one place that decides: shortcuts, menus, Ctrl K and the shortcut sheet all ask this. Simple mode
    // (studio.advanced off) refuses every advanced-only command (commands.py SIMPLE_COMMANDS).
    function commandAvailable(id) {
        if (!studio.advanced && advancedIds.indexOf(id) >= 0) return false
        const ws = inWorkspace && workspace.hasDoc
        const video = ws && workspace.isVideo
        switch (id) {
        case "export": case "closeFile": case "resetFaces": case "preview": case "reveal": case "inspect":
        case "styleBlur": case "stylePixelate": case "styleSolid": case "styleSticker": case "coverageDown": case "coverageUp":
        case "toolSelect": case "toolHand": case "toolZoom": case "zoomIn": case "zoomOut": case "zoomFit": case "zoom100":
        case "cleanOnly": case "saveProject": case "saveProjectAs":
            return ws
        case "toolArea": return ws
        case "toolCrop": return ws
        case "resetCrop": return ws && workspace.crop.set === true
        case "undo": return ws && workspace.canUndo
        case "redo": return ws && workspace.canRedo
        case "play": case "mute": case "secondBack": case "secondForward": case "markIn": case "markOut":
        case "clearMarks": case "loop": case "shuttleBack": case "shuttleStop": case "shuttleForward": case "frameBack": case "frameForward":
        case "scopeFrame": case "scopeFromHere": case "scopeAll":
            return video
        case "analyze":  // ANALYZE screen: start it; workspace: analyze again (confirmed first)
            return video || (studio.screen === "analyze" && workspace.needsAnalysis && !workspace.analyzing)
        case "safeAreas": return video
        case "splitVideo": return video
        case "deleteSection": return video && ((workspace.markIn >= 0 && workspace.markOut > workspace.markIn) || workspace.selectedSegment >= 0)
        case "trimToMarks": return video && workspace.markIn >= 0 && workspace.markOut > workspace.markIn
        case "resetTrim": return video && workspace.keepRanges.length > 0
        case "useProxies": return true
        case "makeProxy": return video
        case "duplicateArea": case "deleteArea": return ws && workspace.selectedArea >= 0
        case "captionsMake": return video && captionsCtl.available && !workspace.busy
        case "captionsShow": case "splitCaption": case "nextSensitive": case "previousSensitive":
            return video && captionsCtl.hasCaptions
        case "redactWord": return video && captionsCtl.hasCaptions && workspaceScreen.hasWordSelection()
        default: return true
        }
    }

    function runCommand(id) {
        if (!commandAvailable(id)) return
        switch (id) {
        case "open": openDialog.openFor("any"); break
        case "openProject": openProjectDialog.openFor(); break
        case "saveProject": projects.hasProject() ? projects.save() : saveProjectDialog.openFor(); break
        case "saveProjectAs": saveProjectDialog.openFor(); break
        case "export": workspaceScreen.requestExport(); break
        case "cleanOnly": workspace.cleanCurrent(); break
        case "inspect": inspector.show(workspace.docPath); break
        case "closeFile": workspace.closeCurrent(); break
        case "openOutput": studio.openFolder(workspace.isVideo ? "videos" : "photos"); break
        case "home": studio.go("home"); break
        case "quit": Qt.quit(); break
        case "undo": workspace.undo(); break
        case "redo": workspace.redo(); break
        case "resetFaces": workspace.resetFaces(); break
        case "duplicateArea": workspace.duplicateArea(workspace.selectedArea); break
        case "deleteArea": workspace.deleteArea(workspace.selectedArea); break
        case "styleBlur": workspace.setStyle("blur", true); break
        case "stylePixelate": workspace.setStyle("pixelate", true); break
        case "styleSolid": workspace.setStyle("solid", true); break
        case "styleSticker": workspace.setStyle("sticker", true); break
        case "coverageDown": workspace.nudgeCoverage(-1); break
        case "coverageUp": workspace.nudgeCoverage(1); break
        case "scopeFrame": workspace.scope = "frame"; break
        case "scopeFromHere": workspace.scope = "fromHere"; break
        case "scopeAll": workspace.scope = "all"; break
        case "analyze": studio.screen === "analyze" ? workspace.startAnalysis() : analyzeAgain.open(); break
        case "captionsMake": workspaceScreen.makeCaptions(); break
        case "captionsShow": captionsCtl.setShown(!captionsCtl.shown); break
        case "redactWord": workspaceScreen.redactSelectedWords(); break
        case "splitCaption": captionsCtl.splitAt(workspace.frameIndex / Math.max(1, workspace.fps)); break
        case "nextSensitive": workspaceScreen.nextSensitive(1); break
        case "previousSensitive": workspaceScreen.nextSensitive(-1); break
        case "preview": workspace.previewOn = !workspace.previewOn; break
        case "safeAreas": workspaceScreen.toggleSafeAreas(); break
        case "splitVideo": workspace.splitVideo(); break
        case "deleteSection": workspace.deleteSection(); break
        case "trimToMarks": workspace.trimToMarks(); break
        case "resetTrim": workspace.resetTrim(); break
        case "useProxies": workspace.toggleProxies(); break
        case "makeProxy": workspace.makeProxy(); break
        case "reveal": workspace.revealFor(1500); break       // from the palette: a short look
        case "toolSelect": workspaceScreen.tool = "select"; break
        case "toolArea": workspaceScreen.tool = "area"; break
        case "toolCrop": workspaceScreen.tool = "crop"; break
        case "resetCrop": workspace.resetCrop(); break
        case "toolHand": workspaceScreen.tool = "hand"; break
        case "toolZoom": workspaceScreen.tool = "zoom"; break
        case "zoomIn": workspaceScreen.zoomBy(1.25); break
        case "zoomOut": workspaceScreen.zoomBy(0.8); break
        case "zoomFit": workspaceScreen.fit(); break
        case "zoom100": workspaceScreen.actualSize(); break
        case "play": workspace.togglePlay(); break
        case "mute": workspace.toggleMute(); break
        case "secondBack": workspace.stepSeconds(-1); break
        case "secondForward": workspace.stepSeconds(1); break
        case "markIn": workspace.setMarkIn(); break
        case "markOut": workspace.setMarkOut(); break
        case "clearMarks": workspace.clearMarks(); break
        case "loop": workspace.toggleLoop(); break
        case "shuttleBack": workspace.shuttle(-1); break
        case "shuttleStop": workspace.shuttle(0); break
        case "shuttleForward": workspace.shuttle(1); break
        case "frameBack": workspace.step(-1); break
        case "frameForward": workspace.step(1); break
        case "palette": commandPalette.toggle(); break
        case "queue": studio.go("queue"); break
        case "startQueue": exportQueue.toggleRunning(); break
        case "settings": studio.go("settings"); break
        case "guide": studio.go("guide"); break
        case "tutorial": tutorial.start(); break
        case "shortcuts": shortcutSheet.toggle(); break
        case "about": studio.go("about"); break
        case "privacy": studio.go("privacy"); break
        }
    }

    // macOS: the menu bar, from the same list; it carries the ⌘ shortcuts (so they are not set twice below). Loaded
    // by its file name and only on macOS: naming the type here would load its Qt labs plugin on Windows too, and that
    // plugin needs Qt6Widgets, which the Windows build leaves out (the app would not start; tests/test_platform.py).
    Loader {
        id: macMenuBar
        Component.onCompleted: if (win.nativeMenus) setSource("components/MacMenuBar.qml", { host: win })
    }

    // Keyboard shortcuts, from the same list. Single letters do nothing while typing in a text field.
    Instantiator {
        model: win.commands
        delegate: Shortcut {
            required property var modelData
            sequence: modelData.shortcut
            enabled: modelData.shortcut.length > 0 && modelData.id !== "reveal" && !commandPalette.opened
                     && win.commandAvailable(modelData.id) && !(win.nativeMenus && modelData.menuBar)
            context: Qt.ApplicationShortcut
            autoRepeat: ["frameBack", "frameForward", "secondBack", "secondForward", "coverageDown", "coverageUp", "undo", "redo", "zoomIn", "zoomOut"].indexOf(modelData.id) >= 0
            onActivated: win.runCommand(modelData.id)
        }
    }
    Shortcut { sequence: "Ctrl+K"; enabled: commandPalette.opened && !win.nativeMenus; onActivated: commandPalette.close() }

    // Open: native Windows dialog, starting in Pictures (or Videos). One file opens; several go to the queue
    // from Home, or all open in MEDIA from the workspace.
    FileDialog {
        id: openDialog
        property string kind: "any"
        // The folder is set here, each time: a binding to a Python slot would never be asked again
        function openFor(k) {
            kind = k
            currentFolder = studio.folderUrl(k)  // the same key the folder is saved under (rememberFolder)
            open()
        }
        title: kind === "videos" ? qsTr("Open a video") : kind === "photos" ? qsTr("Open a photo") : qsTr("Open photos or videos")
        fileMode: FileDialog.OpenFiles
        nameFilters: kind === "videos" ? [qsTr("Videos (*.mp4 *.mov *.avi *.mkv *.m4v)")]
                   : kind === "photos" ? [qsTr("Photos (*.jpg *.jpeg *.png *.bmp *.webp *.heic *.heif)")]
                   : [qsTr("Photos and videos (*.jpg *.jpeg *.png *.bmp *.webp *.heic *.heif *.mp4 *.mov *.avi *.mkv *.m4v)")]
        onAccepted: {
            if (selectedFiles.length) studio.rememberFolder(kind, selectedFiles[0])
            win.inWorkspace ? studio.openInWorkspace(selectedFiles) : studio.openUrls(selectedFiles)
        }
    }

    // Projects (studio/projects.py): the file, then its password (PasswordDialog); a moved video is found again
    FileDialog {
        id: saveProjectDialog
        title: qsTr("Save project")
        fileMode: FileDialog.SaveFile
        defaultSuffix: "redact"
        nameFilters: [qsTr("RedactStudio projects (*.redact)")]
        onAccepted: projects.chooseTarget(selectedFile)
        // The folder and the suggested name are set each time (a binding to a Python slot is never asked again)
        function openFor() {
            currentFolder = projects.folderUrl()
            selectedFile = currentFolder + "/" + projects.suggestedName()
            open()
        }
    }
    FileDialog {
        id: openProjectDialog
        title: qsTr("Open project")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("RedactStudio projects (*.redact)")]
        onAccepted: projects.askOpen(selectedFile)
        function openFor() {
            currentFolder = projects.folderUrl()
            open()
        }
    }
    FileDialog {
        id: relinkDialog
        property string name
        title: qsTr("Find %1").arg(name)
        fileMode: FileDialog.OpenFile
        onAccepted: projects.relink(selectedFile)
        onRejected: projects.relinkCancelled()
    }
    Connections {
        target: projects
        function onPasswordWanted(mode, name, message) { passwordDialog.ask(mode, name, message) }
        function onRelinkWanted(name) { relinkNote.name = name; relinkNote.open() }
        function onRecoveryFound(count) { recoveryDialog.open() }
    }

    // ---------- everything on screen (the glass of the palette samples only this) ----------
    Item {
        id: contentRoot
        anchors.fill: parent
        Rectangle { anchors.fill: parent; color: Theme.window }   // so the glass copy is solid

        TitleBar {
            id: titleBar
            anchors { left: parent.left; right: parent.right; top: parent.top }
            workspaceMode: win.inWorkspace
            onPaletteRequested: commandPalette.toggle()
            onCommand: (id) => win.runCommand(id)
        }

        Item {
            id: body
            anchors { left: parent.left; right: parent.right; top: titleBar.bottom; bottom: parent.bottom }

            NavRail {
                id: nav
                width: Theme.navWidth
                anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
                visible: !win.inWorkspace
            }

            Item {
                id: pages
                anchors { left: win.inWorkspace ? parent.left : nav.right; right: parent.right; top: parent.top; bottom: parent.bottom }

                Page { name: "home"; Home { anchors.fill: parent; onOpenRequested: (kind) => openDialog.openFor(kind) } }
                Page { name: "analyze"; AnalyzeScreen { anchors.fill: parent } }
                Page { name: "queue"; ExportQueueScreen { anchors.fill: parent } }
                Page { name: "guide"; Guide { anchors.fill: parent } }
                Page { name: "settings"; SettingsScreen { anchors.fill: parent } }
                Page { name: "about"; About { anchors.fill: parent } }
                Page { name: "licences"; Licences { anchors.fill: parent } }
                Page { name: "privacy"; PrivacyScreen { anchors.fill: parent } }
            }
            Page {
                name: "workspace"
                anchors.fill: parent
                springIn: true  // after ANALYZE: the workspace settles in
                WorkspaceScreen { id: workspaceScreen; objectName: "workspaceScreen"; anchors.fill: parent; revealHost: revealLayer }
            }
        }
    }

    // Hold to reveal draws the ORIGINAL here, outside contentRoot, so no glass effect can ever sample it
    Item { id: revealLayer; anchors.fill: parent }

    Toast { id: toast; text: studio.notice }

    Inspector { id: inspector; objectName: "inspector" }

    // "Analyze again" (the detection settings changed): the faces of the new analysis are new faces
    ConfirmDialog {
        id: analyzeAgain
        objectName: "analyzeAgain"
        title: qsTr("Analyze again?")
        text: qsTr("The faces are found again with the current settings. Your face choices for this video start over, and History starts from here. The areas you drew stay.")
        confirmText: qsTr("Analyze again")
        onAccepted: workspace.analyze()
    }
    ShortcutSheet { id: shortcutSheet; commands: win.commands }
    PasswordDialog {
        id: passwordDialog
        onAccepted: (password) => projects.passwordGiven(password)
        onCancelled: projects.passwordCancelled()
    }
    // A project's video (or photo) is not where it was, and not next to the project
    ConfirmDialog {
        id: relinkNote
        objectName: "relinkNote"
        property string name
        title: qsTr("Find the video")
        text: qsTr("%1 is not where it was when the project was saved. Find it to open the project. RedactStudio checks that it is the same file.").arg(name)
        confirmText: qsTr("Find the file")
        onAccepted: { relinkDialog.name = name; relinkDialog.open() }
        onCancelled: projects.relinkCancelled()
        onDismissed: projects.relinkCancelled()
    }
    // After a crash or a power cut: the work autosaved before it (recovery files, encrypted)
    ConfirmDialog {
        id: recoveryDialog
        objectName: "recoveryDialog"
        title: qsTr("Recover your work")
        text: qsTr("RedactStudio closed unexpectedly. Restore your last work?")
        confirmText: qsTr("Restore")
        cancelText: qsTr("Discard")
        onAccepted: projects.restoreRecovery()
        onCancelled: projects.discardRecovery()  // the Discard button only
        // Esc or a click outside: nothing is deleted; the recovery copies are offered again at the next start
    }
    // The jump list's "Open photo" / "Open video"
    Connections {
        target: studio
        function onOpenDialogRequested(kind) { win.requestActivate(); openDialog.openFor(kind) }
    }
    WhatsNew { id: whatsNew; objectName: "whatsNew" }
    Tutorial { id: tutorial; objectName: "tutorial" }
    // First run: the tutorial (it counts as this version's "What's new" too). Later: "What's new" after an update.
    Timer { interval: 600; running: win.ready; onTriggered: studio.tutorialPending() ? tutorial.start() : whatsNew.showIfNew() }

    CommandPalette {
        id: commandPalette
        glassSource: contentRoot
        commands: win.commands
        isAvailable: (id) => win.commandAvailable(id)
        onRun: (id) => win.runCommand(id)
        onAboutToShow: workspace.endReveal()
    }

    ResizeEdges { anchors.fill: parent; enabled: win.visibility !== Window.Maximized }

    // A page: fades and slides a little when it comes into view
    component Page: Item {
        property string name
        property bool springIn: false
        anchors.fill: parent
        readonly property bool current: studio.screen === name
        visible: opacity > 0
        opacity: current ? 1 : 0
        enabled: current
        transform: Translate { y: current ? 0 : 8; Behavior on y { NumberAnimation { duration: Motion.slow; easing.type: Motion.ease } } }
        Behavior on opacity { NumberAnimation { duration: Motion.slow; easing.type: Motion.ease } }
        // A page that springs in grows from just under full size (no animation when animations are off)
        scale: springIn && !current ? Motion.springFrom : 1
        Behavior on scale { enabled: Motion.enabled; SpringAnimation { spring: Motion.spring; damping: Motion.springDamping; epsilon: 0.002 } }
    }
}
