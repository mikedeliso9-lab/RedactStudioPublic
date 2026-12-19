import QtQuick
import QtQuick.Controls.Basic
import "../theme"
import "../components"

// CAPTIONS on the timeline: one block per caption. Drag a block to move it, drag its edges to trim it,
// double-click to change its text, right-click for split / merge / own style. A small accent mark: this caption has
// its own style. Times are seconds; the timeline (tl) turns frames into x.
Item {
    id: lane
    required property var tl
    width: parent ? parent.width : 0
    height: 28
    visible: captionsCtl.hasCaptions
    Accessible.role: Accessible.List
    Accessible.name: qsTr("Captions lane, ") + captionsCtl.blocks.length + qsTr(" captions")

    readonly property real rate: Math.max(1, tl.fps)   // frames per second (0 while unknown: never stack every caption at one place)
    function xs(t) { return tl.xOf(t * lane.rate) }
    function ts(x) { return tl.frameAt(x) / lane.rate }

    Txt {
        x: 14
        width: tl.labelWidth - 24
        anchors.verticalCenter: parent.verticalCenter
        text: qsTr("Captions")
        font.pixelSize: Theme.smallSize
        font.bold: true
        color: Theme.text2
    }
    Rectangle { x: tl.trackX; width: tl.trackW; height: parent.height; radius: 3; color: Theme.fg(0.025) }

    Repeater {
        model: captionsCtl.blocks
        delegate: Rectangle {
            id: block
            required property var modelData
            property real dragStart: modelData.start
            property real dragEnd: modelData.end
            readonly property bool here: workspace.frameIndex / lane.rate >= modelData.start
                                         && workspace.frameIndex / lane.rate < modelData.end
            // never past the track's ends (a zoomed timeline shows a part of the video: the rest is cut off)
            visible: lane.xs(dragEnd) > tl.trackX && lane.xs(dragStart) < tl.trackX + tl.trackW
            x: Math.max(tl.trackX, Math.min(lane.xs(dragStart), tl.trackX + tl.trackW - 4))
            width: Math.max(4, Math.min(lane.xs(dragEnd), tl.trackX + tl.trackW) - x)
            y: 2
            height: lane.height - 4
            radius: 3
            color: here ? Theme.fg(0.22) : Theme.fg(0.12)
            border.width: here ? 1 : 0
            border.color: Theme.ink
            // (not clipped: its text is shortened inside it, and its end handles reach out past its edges)
            Accessible.role: Accessible.ListItem
            Accessible.name: modelData.text
            Txt {
                anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; leftMargin: 8; rightMargin: 8 }
                text: block.modelData.text.replace(/\n/g, " ")
                font.pixelSize: Theme.tinySize
                color: Theme.text
            }
            Rectangle {  // its own style
                visible: block.modelData.own
                width: 6; height: 6; radius: 3
                color: Theme.accent
                anchors { right: parent.right; top: parent.top; margins: 3 }
            }
            // move
            MouseArea {
                id: moveArea
                anchors { fill: parent; leftMargin: 8; rightMargin: 8 }
                acceptedButtons: Qt.LeftButton | Qt.RightButton
                cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                preventStealing: true
                property real grabX
                property real grabStart
                property real grabEnd
                onPressed: (m) => {
                    if (m.button === Qt.RightButton) { blockMenu.index = block.modelData.i; blockMenu.popup(); return }
                    grabX = mapToItem(lane, m.x, 0).x
                    grabStart = block.modelData.start
                    grabEnd = block.modelData.end
                    workspace.seek(Math.round(block.modelData.start * lane.rate), false)
                }
                onPositionChanged: (m) => {
                    if (!pressed || m.buttons !== Qt.LeftButton) return
                    const dt = lane.ts(mapToItem(lane, m.x, 0).x) - lane.ts(grabX)
                    block.dragStart = grabStart + dt
                    block.dragEnd = grabEnd + dt
                }
                onReleased: (m) => {
                    if (m.button !== Qt.LeftButton) return
                    if (block.dragStart === block.modelData.start && !workspace.playing)
                        workspace.playFromSeconds(block.modelData.start)   // a click (no drag): play this caption
                    if (block.dragStart !== block.modelData.start)
                        captionsCtl.retime(block.modelData.i, block.dragStart, block.dragEnd)
                    block.dragStart = Qt.binding(() => block.modelData.start)
                    block.dragEnd = Qt.binding(() => block.modelData.end)
                }
                // a cancelled drag (the system took the mouse): back to the caption's own times, nothing saved
                onCanceled: {
                    block.dragStart = Qt.binding(() => block.modelData.start)
                    block.dragEnd = Qt.binding(() => block.modelData.end)
                }
                onDoubleClicked: { editor.index = block.modelData.i; editor.text = block.modelData.text.replace(/\n/g, " "); editor.open() }
            }
            // trim: the two edges
            Repeater {
                model: ["left", "right"]
                delegate: MouseArea {
                    required property string modelData
                    // a zoomed timeline: an edge that is cut off stays in view, held at the end of the shown part
                    visible: block.visible
                    width: 24                        // grabbed over 24 x 24, centred on the edge
                    height: block.height
                    x: {
                        const edge = modelData === "left" ? block.x : block.x + block.width
                        const lo = tl.trackX, hi = tl.trackX + tl.trackW - width
                        return Math.max(lo, Math.min(hi, edge - width / 2)) - block.x
                    }
                    cursorShape: Qt.SizeHorCursor
                    preventStealing: true
                    onDoubleClicked: { editor.index = block.modelData.i; editor.text = block.modelData.text.replace(/\n/g, " "); editor.open() }
                    onPositionChanged: (m) => {
                        if (!pressed) return
                        const t = lane.ts(mapToItem(lane, m.x, 0).x)
                        if (modelData === "left") block.dragStart = Math.min(t, block.dragEnd - 0.2)
                        else block.dragEnd = Math.max(t, block.dragStart + 0.2)
                    }
                    onReleased: {
                        captionsCtl.retime(block.modelData.i, block.dragStart, block.dragEnd)
                        block.dragStart = Qt.binding(() => block.modelData.start)
                        block.dragEnd = Qt.binding(() => block.modelData.end)
                    }
                    onCanceled: {
                        block.dragStart = Qt.binding(() => block.modelData.start)
                        block.dragEnd = Qt.binding(() => block.modelData.end)
                    }
                }
            }
        }
    }

    AppMenu {
        id: blockMenu
        property int index: -1
        AppMenuItem { text: qsTr("Play this caption"); onTriggered: { const c = captionsCtl.blocks[blockMenu.index]; if (c) workspace.playFromSeconds(c.start) } }
        AppMenuItem { text: qsTr("Loop this caption"); onTriggered: { const c = captionsCtl.blocks[blockMenu.index]; if (c) workspace.loopSeconds(c.start, c.end) } }
        AppMenuItem { text: studio.keyWords(qsTr("Split at the playhead (Alt+S)")); onTriggered: captionsCtl.splitAt(workspace.frameIndex / lane.rate) }
        AppMenuItem { text: qsTr("Merge with the next caption"); onTriggered: captionsCtl.merge(blockMenu.index) }
        AppMenuItem { text: qsTr("Change the text…"); onTriggered: { editor.index = blockMenu.index; editor.text = captionsCtl.blocks[blockMenu.index].text.replace(/\n/g, " "); editor.open() } }
        AppMenuItem { text: qsTr("Use the current style for this caption only"); onTriggered: captionsCtl.styleThisCaption(blockMenu.index) }
        AppMenuItem { text: qsTr("Reset to the shared style"); onTriggered: captionsCtl.resetCaptionStyle(blockMenu.index) }
    }

    // Change the text of one caption (in place, over the lane)
    Popup {
        id: editor
        objectName: "captionEditor"
        property int index: -1
        property alias text: field.text
        x: lane.width / 2 - width / 2
        y: -height - 8
        width: Math.min(560, lane.width - 40)
        padding: 12
        margins: 8  // never past the window edge (the lane can be wider than the window)
        modal: true
        focus: true
        background: Rectangle { color: Theme.popup; radius: Theme.radiusPanel; border.width: 1; border.color: Theme.borderStrong }
        onOpened: { field.forceActiveFocus(); field.selectAll() }
        contentItem: Row {
            spacing: 8
            TextField {
                id: field
                width: editor.width - 24 - okButton.width - 8
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.bodySize
                background: Rectangle { color: Theme.field; radius: Theme.radius; border.width: 1; border.color: Theme.border }
                Accessible.name: qsTr("Caption text")
                onAccepted: { captionsCtl.editText(editor.index, text); editor.close() }
            }
            PrimaryButton { id: okButton; text: qsTr("Done"); onClicked: { captionsCtl.editText(editor.index, field.text); editor.close() } }
        }
    }
}
