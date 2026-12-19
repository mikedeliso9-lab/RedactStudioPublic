import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Window
import "../theme"
import "../components"

// The workspace (photos and videos): tool strip | MEDIA + HISTORY | canvas | PROPERTIES, with the TIMELINE below
// for videos. With Advanced off (the default, Settings > Look) it is simple: the picture, the review panel
// (SimplePanel) and, for videos, a play bar (SimpleTransport); MEDIA shows only when several files are open.
FocusScope {
    id: ws
    property Item revealHost
    property string tool: "select"
    readonly property bool simple: !studio.advanced
    onSimpleChanged: tool = "select"
    signal openRequested()
    // Panel sizes: dragged with the handles, remembered for next time
    property int leftWidth: studio.panel("left", Theme.leftPanelWidth)
    property int rightWidth: studio.panel("right", Theme.rightPanelWidth)
    property int timelineSize: studio.panel("timeline", Theme.timelineHeight)
    function zoomBy(k) { canvas.userZoomed = true; canvas.zoomBy(k) }
    function fit() { canvas.userZoomed = false; canvas.fit() }
    function actualSize() { canvas.userZoomed = true; canvas.actualSize() }
    // Captions commands (Main.qml): they open the TRANSCRIPT tab where the words are
    function toggleSafeAreas() { canvas.showSafeAreas = !canvas.showSafeAreas }
    function selectCaptionBox() { canvas.selectCaptionBox() }
    function makeCaptions() { props.show("transcript"); props.transcript.make() }
    function hasWordSelection() { return props.transcript.selFirst >= 0 }
    function redactSelectedWords() { props.transcript.redactSelection() }
    // Export: first a warning when sensitive words in the speech are not checked yet
    function requestExport() {
        if (workspace.isVideo && captionsCtl.hasCaptions && captionsCtl.unresolved > 0) speechWarning.open()
        else workspace.exportCurrent()
    }
    // Add a cover by hand: the next drag over the picture covers that face (Simple mode's "Missed one?")
    function addMissed() {
        workspace.selectedArea = -1
        ws.tool = "area"
        studio.say(qsTr("Drag over the face you want to cover."))
    }
    function nextSensitive(direction) { props.show("transcript"); props.transcript.nextSensitive(direction) }
    onToolChanged: if (tool === "area" && workspace.isVideo) tool = "select"

    // H: hold to reveal (the key held down; at most 3 seconds). Never fires while typing.
    Keys.onPressed: (e) => {
        if (e.key === Qt.Key_H && !e.isAutoRepeat && !(e.modifiers & (Qt.ControlModifier | Qt.AltModifier))) {
            workspace.revealStart(); e.accepted = true
        }
    }
    Keys.onReleased: (e) => { if (e.key === Qt.Key_H && !e.isAutoRepeat) { workspace.revealEnd(); e.accepted = true } }
    // Hiding comes back at once when the window loses focus
    readonly property bool windowActive: Window.active
    onWindowActiveChanged: if (!windowActive) workspace.endReveal()
    onVisibleChanged: if (!visible) workspace.endReveal()
    onActiveFocusChanged: if (!activeFocus) workspace.stop_reveal()  // (the H key's release would go elsewhere)

    DropArea {
        id: workDrop
        anchors.fill: parent
        keys: ["text/uri-list"]
        onDropped: (d) => { if (d.hasUrls) { studio.openInWorkspace(d.urls); d.acceptProposedAction() } }
    }
    DropOverlay {
        anchors.fill: parent
        shown: workDrop.containsDrag
        title: qsTr("Drop to open here")
        line: qsTr("Every file opens in the workspace and is listed under MEDIA.")
    }

    ToolStrip {
        id: strip
        width: ws.simple ? 0 : Theme.toolStripWidth
        anchors { left: parent.left; top: parent.top; bottom: parent.bottom }
        tool: ws.tool
        onToolPicked: (t) => ws.tool = t
        visible: !ws.simple
    }

    Item {
        id: main
        anchors { left: strip.right; right: parent.right; top: parent.top; bottom: ws.simple ? transport.top : timeline.top; bottomMargin: workspace.isVideo && !ws.simple ? 8 : 0 }

        Column {
            id: leftColumn
            visible: !ws.simple || workspace.docs.length > 1
            width: visible ? Math.min(ws.leftWidth, Math.max(170, ws.width * 0.2)) : 0
            anchors { left: parent.left; top: parent.top; bottom: parent.bottom; margins: 8 }
            spacing: 8
            MediaPanel {
                width: parent.width
                height: ws.simple ? parent.height : Math.min(260, Math.max(110, 64 + workspace.docs.length * 52))
                onOpenRequested: ws.Window.window.runCommand("open")
            }
            HistoryPanel {
                visible: !ws.simple
                width: parent.width
                height: parent.height - y
            }
        }

        CanvasView {
            id: canvas
            objectName: "canvasView"
            // (Simple mode with MEDIA hidden: the picture starts at the window's edge, no gutter)
            anchors { left: leftColumn.visible ? leftColumn.right : main.left; leftMargin: leftColumn.visible ? 8 : 0; right: ws.simple ? simplePanel.left : props.left; top: parent.top; bottom: parent.bottom }
            tool: ws.tool
            revealHost: ws.revealHost
            reserveBottom: saveCheck.visible ? saveCheck.height + 24 : 0
            focus: true
        }

        RightPanel {
            id: props
            visible: !ws.simple
            tool: ws.tool
            width: Math.min(ws.rightWidth, Math.max(240, ws.width * 0.27))
            anchors { right: parent.right; top: parent.top; bottom: parent.bottom }
        }

        SimplePanel {
            id: simplePanel
            visible: ws.simple
            width: Math.min(ws.rightWidth, Math.max(260, ws.width * 0.27))
            anchors { right: parent.right; top: parent.top; bottom: parent.bottom }
            onSaveAsked: saveCheck.begin()
            onAddMissedAsked: ws.addMissed()
        }

        // Simple mode's Save: every redacted face is checked first (SaveCheck), then the picture is saved
        SaveCheck {
            id: saveCheck
            width: Math.min(520, canvas.width - 48)
            anchors { horizontalCenter: canvas.horizontalCenter; bottom: canvas.bottom; bottomMargin: 24 }
            onZoomTo: (x, y, w, h) => canvas.zoomToBox(x, y, w, h)
            onFitAsked: ws.fit()
            onAddAsked: { ws.addMissed(); canvas.forceActiveFocus() }
            onFinished: { ws.requestExport(); canvas.forceActiveFocus() }
            onCancelled: canvas.forceActiveFocus()
        }
    }

    // Drag handles between the panels
    PanelHandle { visible: leftColumn.visible; x: strip.width + 8 + leftColumn.width; y: 0; width: 8; height: main.height; horizontal: true
        onMovedBy: (d) => ws.leftWidth = Math.max(200, Math.min(420, ws.leftWidth + d))
        onDone: studio.savePanel("left", ws.leftWidth) }
    PanelHandle { x: main.x + main.width - (ws.simple ? simplePanel : props).width - 6; y: 0; width: 8; height: main.height; horizontal: true
        onMovedBy: (d) => ws.rightWidth = Math.max(260, Math.min(480, ws.rightWidth - d))
        onDone: studio.savePanel("right", ws.rightWidth) }
    PanelHandle { visible: workspace.isVideo && !ws.simple; x: strip.width; y: timeline.y - 8; width: parent.width - strip.width; height: 8; horizontal: false
        onMovedBy: (d) => ws.timelineSize = Math.max(170, Math.min(ws.height * 0.6, ws.height - 320, timeline.height - d))
        onDone: studio.savePanel("timeline", ws.timelineSize) }

    Popup {
        id: speechWarning
        objectName: "speechWarning"
        parent: Overlay.overlay
        x: (parent.width - width) / 2
        y: (parent.height - height) / 2
        width: 420
        padding: 20
        modal: true
        focus: true
        background: Rectangle { color: Theme.popup; radius: Theme.radiusPanel; border.width: 1; border.color: Theme.borderStrong }
        contentItem: Column {
            spacing: 16
            Accessible.role: Accessible.AlertMessage
            Accessible.name: warnTitle.text
            Caps { id: warnTitle; text: qsTr("Words not checked"); color: Theme.text }
            Txt {
                width: 380
                text: captionsCtl.unresolved === 1
                      ? qsTr("1 sensitive word in the speech is not redacted and not marked OK to keep. People will hear it and read it in the captions.")
                      : captionsCtl.unresolved + qsTr(" sensitive words in the speech are not redacted and not marked OK to keep. People will hear them and read them in the captions.")
                wrapMode: Text.WordWrap
                elide: Text.ElideNone
                color: Theme.text2
            }
            Row {
                spacing: 8
                PrimaryButton {
                    text: qsTr("Check the words")
                    visible: studio.advanced   // the TRANSCRIPT tab is in Advanced only (Simple mode: Export anyway)
                    onClicked: { speechWarning.close(); props.show("transcript"); props.transcript.nextSensitive(1, -1) }  // the first one
                }
                QuietButton {
                    text: qsTr("Export anyway")
                    onClicked: { speechWarning.close(); workspace.exportCurrent() }
                }
            }
        }
    }

    component PanelHandle: MouseArea {
        id: panelHandle
        property bool horizontal: true
        signal movedBy(real d)
        signal done()
        property real last: 0
        hoverEnabled: true
        cursorShape: horizontal ? Qt.SizeHorCursor : Qt.SizeVerCursor
        onPressed: (m) => last = horizontal ? mapToItem(ws, m.x, 0).x : mapToItem(ws, 0, m.y).y
        onPositionChanged: (m) => {
            if (!pressed) return
            const now = horizontal ? mapToItem(ws, m.x, 0).x : mapToItem(ws, 0, m.y).y
            panelHandle.movedBy(now - last)
            last = now
        }
        onReleased: panelHandle.done()
        Rectangle {
            anchors.centerIn: parent
            width: panelHandle.horizontal ? 2 : 40
            height: panelHandle.horizontal ? 40 : 2
            radius: 1
            color: panelHandle.containsMouse || panelHandle.pressed ? Theme.accent : "transparent"
        }
    }

    Timeline {
        id: timeline
        anchors { left: strip.right; right: parent.right; bottom: parent.bottom }
        height: workspace.isVideo && !ws.simple ? Math.max(170, Math.min(ws.timelineSize, ws.height * 0.6, ws.height - 320)) : 0
        visible: workspace.isVideo && !ws.simple
    }

    // Simple mode: after one cover is drawn, taps choose faces again
    Connections {
        target: workspace
        function onAreasChanged() { if (ws.simple && ws.tool === "area" && workspace.selectedArea > 0) ws.tool = "select" }
        // "Add a cover" on a photo, then a video opened: the area tool is for photos only (as onToolChanged above)
        function onDocChanged() { if (ws.tool === "area" && workspace.isVideo) ws.tool = "select" }
    }

    SimpleTransport {
        id: transport
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
        height: workspace.isVideo && ws.simple ? implicitHeight : 0
        visible: workspace.isVideo && ws.simple
    }
}
