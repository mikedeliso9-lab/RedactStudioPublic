import QtQuick
import QtQuick.Dialogs
import "../theme"
import "../components"

// EXPORT QUEUE: files wait, export one after another, pause / resume / cancel. The right panel shows the selected
// file: a big percentage while working, then the RECEIPT (what was really removed, and the check on the saved file).
Item {
    id: queueScreen
    property bool cleanOnly: false

    FileDialog {
        id: addDialog
        title: qsTr("Add photos or videos")
        fileMode: FileDialog.OpenFiles
        currentFolder: studio.folderUrl("photos")
        nameFilters: [qsTr("Photos and videos (*.jpg *.jpeg *.png *.bmp *.webp *.heic *.heif *.mp4 *.mov *.avi *.mkv *.m4v)")]
        onAccepted: exportQueue.addFilesWith(selectedFiles, queueScreen.cleanOnly)
    }
    FolderDialog {
        id: folderDialog
        title: qsTr("Add a whole folder")
        currentFolder: studio.folderUrl("photos")
        onAccepted: exportQueue.addFilesWith([selectedFolder], queueScreen.cleanOnly)
    }
    DropArea {
        id: queueDrop
        anchors.fill: parent
        keys: ["text/uri-list"]
        onDropped: (d) => { if (d.hasUrls) { exportQueue.addFilesWith(d.urls, queueScreen.cleanOnly); d.acceptProposedAction() } }
    }
    DropOverlay {
        anchors.fill: parent
        shown: queueDrop.containsDrag
        title: qsTr("Drop to add to the queue")
        line: queueScreen.cleanOnly ? qsTr("They will be cleaned of hidden data; no face is redacted.")
                               : qsTr("Each file waits its turn, then is exported with its faces redacted.")
    }

    // ---------- header ----------
    Item {
        id: queueHeader
        anchors { left: parent.left; right: parent.right; top: parent.top; leftMargin: 40; rightMargin: 32; topMargin: 32 }
        // Narrow windows (or 150-200% screen scaling): the actions go under the title, and wrap, instead of
        // sliding over the title and the navigation
        readonly property real actionsWidth: {
            let w = 0
            for (const c of actions.children) if (c.visible) w += c.width + actions.spacing
            return Math.max(0, w - actions.spacing)
        }
        readonly property bool stacked: width < titleCol.implicitWidth + actionsWidth + 32
        height: stacked ? titleCol.height + 16 + actions.height : 64
        Column {
            id: titleCol
            spacing: 8
            Caps { text: qsTr("Export queue"); font.pixelSize: Theme.px(24) }
            Txt {
                text: exportQueue.total === 0 ? qsTr("Nothing waiting.") : qsTr("%1 of %2 done").arg(exportQueue.doneCount).arg(exportQueue.total)
                numbers: true
                color: Theme.text2
            }
        }
        Flow {
            id: actions
            width: queueHeader.stacked ? queueHeader.width : queueHeader.actionsWidth
            x: queueHeader.stacked ? 0 : queueHeader.width - width
            y: queueHeader.stacked ? titleCol.height + 16 : (queueHeader.height - height) / 2
            spacing: 12
            AppSwitch {
                height: 32
                text: qsTr("Remove hidden data only")
                checked: queueScreen.cleanOnly
                onToggled: queueScreen.cleanOnly = checked
                Tip { text: qsTr("Files added now are cleaned; no face is redacted"); shown: parent.hovered }
            }
            QuietButton { text: qsTr("Add files"); iconName: "plus"; onClicked: addDialog.open() }
            QuietButton { text: qsTr("Add folder"); iconName: "folder"; onClicked: folderDialog.open() }
            QuietButton { text: qsTr("Clear finished"); visible: exportQueue.doneCount > 0; onClicked: exportQueue.clearFinished() }
            PrimaryButton {
                text: exportQueue.running && !exportQueue.paused ? qsTr("Pause queue") : (exportQueue.paused ? qsTr("Resume queue") : qsTr("Start queue"))
                iconName: exportQueue.running && !exportQueue.paused ? "pause" : "play"
                enabled: exportQueue.pending > 0
                onClicked: exportQueue.toggleRunning()
            }
        }
    }

    // ---------- the rows ----------
    ListView {
        id: list
        anchors { left: parent.left; right: side.left; top: queueHeader.bottom; bottom: parent.bottom; leftMargin: 32; rightMargin: 16; topMargin: 20; bottomMargin: 20 }
        model: exportQueue.model
        spacing: 8
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        currentIndex: exportQueue.selectedIndex
        Accessible.role: Accessible.List
        Accessible.name: qsTr("Export queue")
        add: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Motion.base; easing.type: Motion.ease } }
        remove: Transition { NumberAnimation { property: "opacity"; to: 0; duration: Motion.fast } }
        displaced: Transition { NumberAnimation { property: "y"; duration: Motion.base; easing.type: Motion.ease } }

        delegate: Item {
            id: row
            required property int index
            required property string name
            required property string kind
            required property string status
            required property real progress
            required property string thumb
            required property string settingsLine
            required property bool clean
            required property string stage
            required property int faces
            width: ListView.view.width
            height: Math.max(84, info.implicitHeight + 24, statusBox.implicitHeight + 24)   // grows with wrapped text
            activeFocusOnTab: true
            readonly property bool chosen: exportQueue.selectedIndex === index
            // A narrow row (small window, 150-200% scaling): a smaller picture, the status under the name
            readonly property bool narrow: width < 440
            readonly property string statusText: status === "waiting" && stage === "analyzing" ? (faces === 1 ? qsTr("Analyzing  ·  1 face") : qsTr("Analyzing  ·  %1 faces").arg(faces))
                : status === "waiting" && stage === "analyzed" ? (faces === 1 ? qsTr("Analyzed  ·  1 face") : qsTr("Analyzed  ·  %1 faces").arg(faces))
                : ({ "waiting": qsTr("Waiting"), "exporting": qsTr("Exporting"), "paused": qsTr("Paused"), "done": qsTr("Done"), "failed": qsTr("Check failed"), "cancelled": qsTr("Cancelled") })[status] || ""
            Keys.onReturnPressed: exportQueue.select(index)
            Keys.onEnterPressed: exportQueue.select(index)
            Keys.onDeletePressed: status === "exporting" || status === "paused" ? exportQueue.cancel(index) : exportQueue.remove(index)
            Accessible.role: Accessible.ListItem
            Accessible.name: status === "exporting" ? qsTr("%1, %2, %3 percent").arg(name).arg(statusText).arg(Math.round(progress * 100)) : qsTr("%1, %2").arg(name).arg(statusText)

            Rectangle {
                anchors.fill: parent
                radius: Theme.radiusPanel
                color: row.chosen ? Theme.selected : area.containsMouse ? Theme.fg(0.05) : Theme.panel
                border.width: 1
                border.color: row.chosen ? Theme.borderStrong : Theme.border
                Behavior on color { ColorAnimation { duration: Motion.fast } }
            }
            MouseArea { id: area; anchors.fill: parent; hoverEnabled: true; onClicked: exportQueue.select(row.index) }

            Rectangle {
                id: pic
                x: 12
                anchors.verticalCenter: parent.verticalCenter
                width: row.narrow ? 64 : 96
                height: row.narrow ? 40 : 60
                radius: Theme.radius
                color: Theme.base
                clip: true
                Image { anchors.fill: parent; source: row.thumb; fillMode: Image.PreserveAspectCrop; cache: false }
                Icon {
                    visible: row.thumb === ""
                    anchors.centerIn: parent
                    name: row.clean ? "shield" : row.kind === "videos" ? "video" : "photo"
                    size: 20
                    color: Theme.text3
                }
            }
            Column {
                id: info
                anchors { left: pic.right; leftMargin: row.narrow ? 12 : 16; right: row.narrow ? actions.left : statusBox.left; rightMargin: row.narrow ? 8 : 16; verticalCenter: parent.verticalCenter }
                spacing: row.narrow ? 4 : 8
                Txt { text: row.name; width: parent.width; font.bold: true; numbers: true }
                Txt { visible: !row.narrow; text: row.settingsLine; width: parent.width; wrapMode: Text.WordWrap; elide: Text.ElideNone; numbers: true; font.pixelSize: Theme.tinySize; color: Theme.text3 }
                Caps { visible: row.narrow; text: row.statusText; width: parent.width; wrapMode: Text.WordWrap; elide: Text.ElideNone; font.pixelSize: Theme.px(10); color: row.status === "done" || row.status === "exporting" ? Theme.text : Theme.text2 }
                Row {
                    spacing: 12
                    ProgressLine {
                        width: Math.max(32, parent.parent.width - Theme.px(34) - 12)
                        barHeight: 4
                        progress: row.status === "done" ? 1 : row.progress
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    Txt {
                        text: qsTr("%1%").arg(Math.round((row.status === "done" ? 1 : row.progress) * 100))
                        numbers: true
                        font.pixelSize: Theme.tinySize
                        color: Theme.text2
                        width: Theme.px(34)   // "100%" at any text size
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }
            }
            Row {
                id: statusBox
                visible: !row.narrow
                anchors.right: actions.left
                anchors.rightMargin: 12
                anchors.verticalCenter: parent.verticalCenter
                spacing: 8
                Item {
                    width: 18; height: 18
                    anchors.verticalCenter: parent.verticalCenter
                    Rectangle {
                        id: checkDot
                        anchors.fill: parent
                        radius: 9
                        visible: row.status === "done"
                        color: Theme.accent
                        scale: visible ? 1 : 0.4
                        Behavior on scale { NumberAnimation { duration: Motion.check; easing.type: Motion.easePop; easing.overshoot: Motion.popOvershoot } }
                        Icon { anchors.centerIn: parent; name: "check"; size: 12; color: Theme.textOnAccent }
                    }
                    Icon { visible: row.status === "failed"; anchors.centerIn: parent; name: "warning"; size: 20; color: Theme.danger }
                }
                Caps {
                    width: 120
                    wrapMode: Text.WordWrap
                    elide: Text.ElideNone
                    text: row.statusText
                    color: row.status === "done" || row.status === "exporting" ? Theme.text : Theme.text2
                    font.pixelSize: Theme.px(10)
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
            Row {
                id: actions
                anchors.right: parent.right
                anchors.rightMargin: 12
                anchors.verticalCenter: parent.verticalCenter
                width: 32
                IconButton {
                    visible: row.status === "waiting" || row.status === "exporting" || row.status === "paused"
                    iconName: "close"; tip: qsTr("Cancel"); box: 28; iconSize: 16
                    onClicked: exportQueue.cancel(row.index)
                }
                IconButton {
                    visible: !(row.status === "waiting" || row.status === "exporting" || row.status === "paused")
                    iconName: "trash"; tip: qsTr("Remove from the list"); box: 28; iconSize: 16
                    onClicked: exportQueue.remove(row.index)
                }
            }
            FocusRing { target: row; r: Theme.radiusPanel; shown: row.activeFocus }
        }

        // Empty
        Column {
            visible: list.count === 0
            anchors.centerIn: parent
            width: Math.min(parent.width - 32, 420)  // the lines wrap in a narrow column instead of being cut off
            spacing: 12
            Icon { name: "queue"; size: 30; color: Theme.text3; anchors.horizontalCenter: parent.horizontalCenter }
            Txt { text: qsTr("Drop photos or videos here, or use ADD FILES."); color: Theme.text2; width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; elide: Text.ElideNone }
            Txt { text: qsTr("Files waiting here are saved with your current style and settings."); color: Theme.text3; font.pixelSize: Theme.smallSize; width: parent.width; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; elide: Text.ElideNone }
        }
    }

    // ---------- the selected file ----------
    Rectangle {
        id: side
        // At most 400, less in a narrow window (small screen, 150-200% scaling): the list keeps room for the names
        width: Math.round(Math.min(400, Math.max(240, parent.width * 0.42)))
        anchors { right: parent.right; top: queueHeader.bottom; bottom: parent.bottom; rightMargin: 32; topMargin: 20; bottomMargin: 20 }
        radius: Theme.radiusCard
        color: Theme.panel
        border.width: 1
        border.color: Theme.border
        readonly property var sel: exportQueue.selected
        readonly property var receipt: sel ? sel.receipt : null
        readonly property bool working: !!sel && (sel.status === "exporting" || sel.status === "paused" || sel.status === "waiting")

        Txt {
            visible: !side.sel
            anchors.centerIn: parent
            width: parent.width - 32
            wrapMode: Text.Wrap
            elide: Text.ElideNone
            horizontalAlignment: Text.AlignHCenter
            text: qsTr("Select a file to see its progress or receipt.")
            color: Theme.text3
        }

        // While working
        Column {
            visible: side.working
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 28 }
            spacing: 16
            Caps { text: side.sel ? (side.sel.status === "waiting" ? qsTr("Waiting") : side.sel.status === "paused" ? qsTr("Paused") : qsTr("Exporting")) : ""; color: Theme.text2 }
            Txt { text: side.sel ? side.sel.name : ""; width: parent.width; font.bold: true; numbers: true }
            Txt {
                text: side.sel ? qsTr("%1%").arg(Math.round(side.sel.progress * 100)) : ""
                numbers: true
                font.pixelSize: Theme.px(72)
                font.bold: true
            }
            ProgressLine { width: parent.width; barHeight: 10; name: qsTr("Saving"); progress: side.sel ? side.sel.progress : 0 }
            Txt {
                width: parent.width
                wrapMode: Text.WordWrap
                elide: Text.ElideNone
                text: side.sel && side.sel.kind === "videos" ? qsTr("Videos are followed frame by frame, then written again with the faces redacted. Your original is never changed.")
                                                              : qsTr("Your original is never changed.")
                color: Theme.text3
                font.pixelSize: Theme.smallSize
            }
            Row {
                spacing: 12
                QuietButton {
                    visible: !!side.sel && side.sel.status !== "waiting"
                    text: exportQueue.paused ? qsTr("Resume") : qsTr("Pause")
                    iconName: exportQueue.paused ? "play" : "pause"
                    onClicked: exportQueue.toggleRunning()
                }
                QuietButton { text: qsTr("Cancel"); iconName: "close"; onClicked: exportQueue.cancel(exportQueue.selectedIndex) }
            }
        }

        // The receipt
        Flickable {
            visible: side.receipt !== null && side.receipt !== undefined && !side.working
            anchors.fill: parent
            anchors.margins: 28
            contentHeight: receiptCol.height
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            Column {
                id: receiptCol
                width: parent.width
                spacing: 16
                readonly property var r: side.receipt || ({})
                readonly property bool passed: r.checkPassed === true

                // A failed check: no celebration, a clear warning
                Rectangle {
                    visible: !receiptCol.passed
                    width: parent.width
                    height: warn.implicitHeight + 32
                    radius: Theme.radiusPanel
                    color: Theme.danger
                    Column {
                        id: warn
                        x: 16; y: 16
                        width: parent.width - 32
                        spacing: 8
                        Row { spacing: 12; Icon { name: "warning"; size: 20; color: Theme.textOnDanger } Caps { color: Theme.textOnDanger; text: receiptCol.r.error ? qsTr("Not saved") : qsTr("Check failed"); font.pixelSize: Theme.px(13); anchors.verticalCenter: parent.verticalCenter } }
                        Txt {
                            width: parent.width
                            wrapMode: Text.WordWrap
                            elide: Text.ElideNone
                            color: Theme.textOnDanger
                            text: receiptCol.r.error ? receiptCol.r.error
                                 : (receiptCol.r.findings || []).length > 0 ? qsTr("The saved file did not pass the check. Do not share it. %1.").arg((receiptCol.r.findings || []).join("; ")) : qsTr("The saved file did not pass the check. Do not share it.")
                        }
                    }
                }

                Caps {
                    visible: receiptCol.passed
                    text: receiptCol.r.clean ? qsTr("Hidden data removed")
                        : (receiptCol.r.faces === 1 ? qsTr("1 face redacted") : qsTr("%1 faces redacted").arg(receiptCol.r.faces || 0))
                    font.pixelSize: Theme.px(26)
                    numbers: true
                    width: parent.width
                    wrapMode: Text.WordWrap
                    elide: Text.ElideNone
                }

                // The card, with a thin accent line on top
                Rectangle {
                    visible: !receiptCol.r.error
                    width: parent.width
                    height: card.implicitHeight + 24
                    radius: Theme.radiusPanel
                    color: Theme.fg(0.02)
                    border.width: 1
                    border.color: Theme.border
                    clip: true
                    Column {
                        id: card
                        width: parent.width
                        spacing: 0
                        ProgressLine {
                            width: parent.width
                            barHeight: 4
                            progress: 1
                            color: receiptCol.passed ? Theme.accent : Theme.fg(0.25)
                        }
                        Column {
                            x: 16
                            width: parent.width - 32
                            topPadding: 16
                            spacing: 12
                            Caps { text: qsTr("Receipt"); color: Theme.text2 }
                            ReceiptLine {
                                done: receiptCol.r.removed ? receiptCol.r.removed.location : false
                                yes: qsTr("Location removed"); no: qsTr("No location data")
                            }
                            ReceiptLine {
                                done: receiptCol.r.removed ? receiptCol.r.removed.camera : false
                                yes: qsTr("Camera and device details removed"); no: qsTr("No camera data")
                            }
                            ReceiptLine {
                                done: receiptCol.r.removed ? receiptCol.r.removed.date : false
                                yes: qsTr("Date and time removed"); no: qsTr("No date data")
                            }
                            ReceiptLine {
                                visible: !!receiptCol.r.removed && receiptCol.r.removed.other.length > 0
                                done: true
                                yes: qsTr("Also removed: %1").arg(receiptCol.r.removed ? receiptCol.r.removed.other.join(", ") : "")
                            }
                            Txt {
                                visible: receiptCol.r.metadataChecked === false
                                width: parent.width
                                wrapMode: Text.WordWrap
                                elide: Text.ElideNone
                                text: qsTr("The original's hidden data couldn't be listed (a bundled tool is missing). The saved file still has none.")
                                color: Theme.text3
                                font.pixelSize: Theme.smallSize
                            }
                            Rectangle { width: parent.width; height: 1; color: Theme.border }
                            ReceiptLine { done: receiptCol.r.originalUnchanged === true; yes: qsTr("Original unchanged"); no: qsTr("The original changed while saving") }
                            Item {
                                width: parent.width; height: 20
                                Txt { text: qsTr("Saved as"); color: Theme.text3; font.pixelSize: Theme.smallSize; anchors.verticalCenter: parent.verticalCenter }
                                // (as wide as the room left next to its label; a longer name: its end on hover)
                                Txt { anchors.right: parent.right; width: Math.min(implicitWidth, parent.width - 76); horizontalAlignment: Text.AlignRight; text: receiptCol.r.outName || ""; numbers: true; font.pixelSize: Theme.smallSize; anchors.verticalCenter: parent.verticalCenter }
                            }
                            Item {
                                width: parent.width; height: 20
                                Txt { text: qsTr("Size"); color: Theme.text3; font.pixelSize: Theme.smallSize; anchors.verticalCenter: parent.verticalCenter }
                                Txt { anchors.right: parent.right; text: receiptCol.r.size || ""; numbers: true; font.pixelSize: Theme.smallSize; anchors.verticalCenter: parent.verticalCenter }
                            }
                            Rectangle { width: parent.width; height: 1; color: Theme.border }
                            ReceiptLine {
                                done: receiptCol.passed
                                yes: qsTr("Check after saving: passed. The saved file was read again and carries no hidden data.")
                                no: qsTr("Check after saving: FAILED")
                            }
                            ReceiptLine {
                                visible: (receiptCol.r.leakCheck || "").length > 0
                                done: receiptCol.r.leakOk === true
                                yes: receiptCol.r.leakCheck || ""
                                no: receiptCol.r.leakCheck || ""
                            }
                            ReceiptLine {  // captions: redacted words were listened for again in the saved video
                                visible: (receiptCol.r.speechCheck || "").length > 0
                                done: receiptCol.r.speechOk === true
                                yes: receiptCol.r.speechCheck || ""
                                no: receiptCol.r.speechCheck || ""
                            }
                            ReceiptLine {  // silence: the saved sound was measured in every silenced stretch
                                visible: (receiptCol.r.silenceCheck || "").length > 0
                                done: receiptCol.r.silenceOk === true
                                yes: receiptCol.r.silenceCheck || ""
                                no: receiptCol.r.silenceCheck || ""
                            }
                            ReceiptLine {  // voice disguise: nothing to measure; said with its limit
                                visible: (receiptCol.r.disguiseNote || "").length > 0
                                done: true
                                yes: receiptCol.r.disguiseNote || ""
                            }
                            ReceiptLine {
                                visible: (receiptCol.r.captionFiles || []).length > 0
                                done: true
                                yes: qsTr("Caption files saved next to the video: %1").arg((receiptCol.r.captionFiles || []).join(", "))
                            }
                            Repeater {
                                model: receiptCol.r.notes || []
                                delegate: Txt { required property string modelData; width: parent.width; text: modelData; wrapMode: Text.WordWrap; elide: Text.ElideNone; color: Theme.text3; font.pixelSize: Theme.smallSize }
                            }
                            Item { width: 1; height: 4 }
                        }
                    }
                }

                Flow {
                    visible: !receiptCol.r.error
                    width: parent.width
                    spacing: 12
                    PrimaryButton { text: qsTr("Show in folder"); iconName: "folder"; onClicked: exportQueue.showInFolder(exportQueue.selectedIndex) }
                    QuietButton { text: qsTr("Open"); iconName: "external"; onClicked: exportQueue.openResult(exportQueue.selectedIndex) }
                }
            }
        }
    }

    component ReceiptLine: Row {
        property bool done: false
        property string yes
        property string no: ""
        width: parent ? parent.width : 300
        spacing: 12
        Rectangle {
            width: 16; height: 16; radius: 8
            color: parent.done ? Theme.accent : "transparent"
            border.width: parent.done ? 0 : 1
            border.color: Theme.borderStrong
            anchors.top: parent.top
            anchors.topMargin: 1
            Icon { visible: parent.parent.done; anchors.centerIn: parent; name: "check"; size: 12; color: Theme.textOnAccent }
        }
        Txt {
            width: parent.width - 26
            text: parent.done ? parent.yes : parent.no
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
            font.pixelSize: Theme.smallSize
            color: parent.done ? Theme.text : Theme.text2
        }
    }
}
