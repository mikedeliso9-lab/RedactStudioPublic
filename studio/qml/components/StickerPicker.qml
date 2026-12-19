import QtQuick
import "../theme"

// The sticker picker: one round tile per sticker (workspace.stickers), the chosen one ringed in the accent. The
// tiles wrap by themselves. Keyboard: Tab to a tile, Space / Return / Enter picks it.
Flow {
    id: picker
    property string chosen: ""
    signal picked(string id)
    spacing: 8
    Accessible.role: Accessible.List
    Accessible.name: qsTr("Stickers")

    Repeater {
        model: workspace.stickers
        delegate: StickerTile { required property var modelData; sticker: modelData }
    }

    // One sticker: a round tile with its picture (or just the disc when the picture is missing)
    component StickerTile: Item {
        id: tile
        property var sticker: ({})
        readonly property bool isChosen: picker.chosen === String(sticker.id)
        readonly property string picture: sticker.url ? String(sticker.url) : ""
        width: 44
        height: 44
        activeFocusOnTab: true
        opacity: enabled ? 1 : 0.4
        Accessible.role: Accessible.RadioButton
        Accessible.name: String(sticker.name)
        Accessible.checked: isChosen
        Keys.onSpacePressed: pick()
        Keys.onReturnPressed: pick()
        Keys.onEnterPressed: pick()

        function pick(): void {
            picker.picked(String(sticker.id))
        }

        Rectangle {
            anchors.fill: parent
            radius: width / 2
            color: tile.isChosen ? Theme.ac(0.12) : tileArea.pressed ? Theme.pressed
                 : tileArea.containsMouse ? Theme.hover : Theme.panelRaised
            border.width: tile.isChosen ? 2 : 1
            border.color: tile.isChosen ? Theme.accent : Theme.border
            Behavior on color { ColorAnimation { duration: Motion.fast } }
        }
        Image {
            anchors.centerIn: parent
            width: 32
            height: 32
            visible: tile.picture.length > 0
            source: tile.picture
            sourceSize: Qt.size(64, 64)
            asynchronous: false
            fillMode: Image.PreserveAspectFit
        }
        MouseArea {
            id: tileArea
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: tile.pick()
        }
        FocusRing { target: tile; r: tile.width / 2; shown: tile.activeFocus }
    }
}
