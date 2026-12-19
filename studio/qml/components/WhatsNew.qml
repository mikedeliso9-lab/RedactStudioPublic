import QtQuick
import QtQuick.Controls.Basic
import "../theme"

// "What's new": shown once after RedactStudio's version changes (the notes come from CHANGELOG.md).
Popup {
    id: box
    property string version: ""
    property var notes: []
    function showIfNew() {
        const info = studio.whatsNew()
        if (!info || !info.notes || info.notes.length === 0) return
        version = info.version
        notes = info.notes
        open()
    }
    onClosed: studio.markWhatsNewSeen()

    parent: Overlay.overlay
    modal: true
    focus: true
    width: Math.min(620, parent ? parent.width - 80 : 620)
    height: Math.min(col.implicitHeight + 120, parent ? parent.height - 80 : 600)
    x: parent ? (parent.width - width) / 2 : 0
    y: parent ? (parent.height - height) / 2 : 0
    padding: 0
    closePolicy: Popup.CloseOnEscape
    Overlay.modal: Rectangle { color: Theme.scrim }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Motion.slow; easing.type: Motion.ease } }
    exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: Motion.fast } }
    background: Rectangle { color: Theme.popup; radius: Theme.radiusCard; border.width: 1; border.color: Theme.borderStrong }

    contentItem: Item {
        Accessible.role: Accessible.Dialog
        Accessible.name: qsTr("What's new in RedactStudio ") + box.version
        Flickable {
            anchors { fill: parent; margins: 24; bottomMargin: 76 }
            contentHeight: col.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            Column {
                id: col
                width: parent.width
                spacing: 12
                Caps { text: qsTr("What's new  ·  ") + box.version; numbers: true; font.pixelSize: Theme.px(15) }
                Repeater {
                    model: box.notes
                    delegate: Row {
                        required property string modelData
                        width: col.width
                        spacing: 12
                        Rectangle { width: 6; height: 6; radius: 3; color: Theme.accent; y: 7 }
                        Txt { width: parent.width - 16; text: modelData; textFormat: Text.StyledText; wrapMode: Text.WordWrap; elide: Text.ElideNone; lineHeight: 1.2; verticalAlignment: Text.AlignTop }
                    }
                }
            }
        }
        PrimaryButton {
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.margins: 20
            text: qsTr("Start")
            onClicked: box.close()
        }
    }
}
