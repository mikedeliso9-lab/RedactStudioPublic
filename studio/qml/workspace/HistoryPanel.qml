import QtQuick
import QtQuick.Controls.Basic
import "../theme"
import "../components"

// HISTORY: every change, newest on top and highlighted. Click a step to go back to it. Undo: Ctrl Z, Redo: Ctrl Shift Z.
Panel {
    id: panel
    title: qsTr("History")
    tools: [
        IconButton { iconName: "undo"; tip: qsTr("Undo"); keys: qsTr("Ctrl Z"); box: 24; iconSize: 16; enabled: workspace.canUndo; onClicked: workspace.undo() },
        IconButton { iconName: "redo"; tip: qsTr("Redo"); keys: qsTr("Ctrl Shift Z"); box: 24; iconSize: 16; enabled: workspace.canRedo; onClicked: workspace.redo() }
    ]

    ListView {
        id: list
        width: parent.width
        height: parent.height
        clip: true
        spacing: 2
        model: workspace.history
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: AppScrollBar {}
        Accessible.role: Accessible.List
        Accessible.name: qsTr("History")
        add: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Motion.base; easing.type: Motion.ease } }
        delegate: Item {
            id: row
            required property var modelData
            required property int index
            width: ListView.view.width - 16   // room for the scroll bar
            height: 30
            activeFocusOnTab: true
            Keys.onReturnPressed: workspace.jumpHistory(modelData.index)
            Keys.onEnterPressed: workspace.jumpHistory(modelData.index)
            Accessible.role: Accessible.ListItem
            Accessible.name: modelData.label + (modelData.current ? qsTr(", current") : modelData.undone ? qsTr(", undone") : "")
            Rectangle {
                anchors.fill: parent
                radius: Theme.radius
                color: row.modelData.current ? Theme.selected : area.containsMouse ? Theme.hover : "transparent"
                Behavior on color { ColorAnimation { duration: Motion.fast } }
            }
            Rectangle {
                visible: row.modelData.current
                width: 2; height: 14; radius: 1
                color: Theme.accent
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
            }
            Txt {
                id: stepText
                x: 12
                width: parent.width - 20
                anchors.verticalCenter: parent.verticalCenter
                fullOnHover: false
                text: row.modelData.label
                numbers: true
                font.pixelSize: Theme.smallSize
                font.strikeout: false
                color: row.modelData.current ? Theme.text : row.modelData.undone ? Theme.textDisabled : Theme.text2
            }
            MouseArea { id: area; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: workspace.jumpHistory(row.modelData.index) }
            FullText { text: stepText.truncated && area.containsMouse ? row.modelData.label : "" }
            FocusRing { target: row; shown: row.activeFocus }
        }
    }
    Txt {
        visible: workspace.history.length === 0
        text: qsTr("Changes show up here.")
        color: Theme.text3
        font.pixelSize: Theme.smallSize
    }
}
