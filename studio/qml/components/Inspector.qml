import QtQuick
import QtQuick.Controls.Basic
import "../theme"

// "Inspect hidden data...": every hidden item in the file on screen, grouped, in plain names.
Popup {
    id: inspectorBox
    property string fileName: ""
    property var items: []
    property bool reading: false
    function show(path) {
        if (!path) return
        items = []
        fileName = ""
        reading = true
        open()
        studio.inspect(path)
    }
    Connections {
        target: studio
        function onInspected(name, list) { inspectorBox.fileName = name; inspectorBox.items = list; inspectorBox.reading = false }
    }

    parent: Overlay.overlay
    modal: true
    focus: true
    width: Math.min(720, parent ? parent.width - 80 : 720)
    height: Math.min(560, parent ? parent.height - 120 : 560)
    x: parent ? (parent.width - width) / 2 : 0
    y: parent ? (parent.height - height) / 2 : 0
    padding: 0
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    Overlay.modal: Rectangle { color: Theme.scrim }
    enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Motion.base; easing.type: Motion.ease } }
    exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: Motion.fast } }
    background: Rectangle { color: Theme.popup; radius: Theme.radiusCard; border.width: 1; border.color: Theme.borderStrong }
    contentItem: Item {
        Accessible.role: Accessible.Dialog
        Accessible.name: qsTr("Hidden data in ") + inspectorBox.fileName
        Item {
            id: head
            width: parent.width
            height: Math.max(64, headCol.implicitHeight + 20)   // a long file name wraps
            Column {
                id: headCol
                x: 22
                width: parent.width - 22 - 60
                anchors.verticalCenter: parent.verticalCenter
                spacing: 4
                Caps { text: qsTr("Hidden data"); font.pixelSize: Theme.px(13) }
                Txt {
                    text: inspectorBox.reading ? qsTr("Reading...") : inspectorBox.fileName + qsTr("  ·  ") + (inspectorBox.items.length === 0 ? qsTr("nothing found") : inspectorBox.items.length + (inspectorBox.items.length === 1 ? qsTr(" item") : qsTr(" items")))
                    width: parent.width
                    wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                    elide: Text.ElideNone
                    numbers: true
                    font.pixelSize: Theme.smallSize
                    color: Theme.text2
                }
            }
            IconButton { anchors.right: parent.right; anchors.rightMargin: 12; anchors.verticalCenter: parent.verticalCenter; iconName: "close"; tip: qsTr("Close"); keys: qsTr("Esc"); onClicked: inspectorBox.close() }
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.border }
        }
        ListView {
            id: list
            anchors { top: head.bottom; left: parent.left; right: parent.right; bottom: foot.top; margins: 12 }
            clip: true
            model: inspectorBox.items
            boundsBehavior: Flickable.StopAtBounds
            section.property: "group"
            section.delegate: Caps {
                required property string section
                text: section
                color: Theme.text2
                topPadding: 12
                bottomPadding: 8
                leftPadding: 12
            }
            delegate: Item {
                required property var modelData
                width: ListView.view.width
                height: 26
                Txt { x: 10; width: parent.width * 0.38; text: modelData.name; font.pixelSize: Theme.smallSize; anchors.verticalCenter: parent.verticalCenter }
                Txt { x: parent.width * 0.4; width: parent.width * 0.42; text: modelData.value; numbers: true; font.pixelSize: Theme.smallSize; color: Theme.text2; anchors.verticalCenter: parent.verticalCenter }
                Txt { anchors.right: parent.right; anchors.rightMargin: 8; width: parent.width * 0.16; horizontalAlignment: Text.AlignRight; text: modelData.where; font.pixelSize: Theme.tinySize; color: Theme.text3; anchors.verticalCenter: parent.verticalCenter }
                Accessible.role: Accessible.ListItem
                Accessible.name: modelData.name + qsTr(": ") + modelData.value
            }
            Txt {
                visible: !inspectorBox.reading && inspectorBox.items.length === 0
                anchors.centerIn: parent
                text: qsTr("No hidden data found.")
                color: Theme.text3
            }
        }
        Txt {
            id: foot
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 16 }
            text: qsTr("All of this is removed from everything the app saves. Your original file is not changed.")
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
            font.pixelSize: Theme.smallSize
            color: Theme.text3
        }
    }
}
