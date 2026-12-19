import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Templates as T
import "../theme"

// One title-bar menu (File, Edit, View, Help): its commands with their shortcuts, from the command list.
T.Button {
    id: control
    property string menuName
    // The menu's name in this language (the key "File" is never shown; the commands carry the names)
    readonly property string title: {
        const c = control.Window.window ? control.Window.window.commands.find(x => x.menu === control.menuName) : undefined
        return c ? c.menuName : control.menuName
    }
    signal command(string id)
    text: title
    implicitHeight: 28
    implicitWidth: labelText.implicitWidth + 20
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    Accessible.role: Accessible.ButtonMenu
    Accessible.name: qsTr("%1 menu").arg(title)

    background: Rectangle {
        radius: Theme.radius
        color: dropMenu.visible || control.down ? Theme.pressed : control.hovered ? Theme.hover : "transparent"
        Behavior on color { ColorAnimation { duration: Motion.fast } }
        FocusRing { target: control }
    }
    contentItem: Txt {
        id: labelText
        text: control.title
        horizontalAlignment: Text.AlignHCenter
        font.pixelSize: Theme.bodySize
        color: dropMenu.visible || control.hovered ? Theme.text : Theme.text2
    }
    onClicked: dropMenu.visible ? dropMenu.close() : dropMenu.open()

    Menu {
        id: dropMenu
        y: control.height + 6
        padding: 8
        // As wide as the longest line (label + keys) at the current text size, within the window
        readonly property var items: control.Window.window ? control.Window.window.commands.filter(c => c.menu === control.menuName) : []
        FontMetrics { id: bodyFont; font.family: Theme.font; font.pixelSize: Theme.bodySize }
        FontMetrics { id: keysFont; font.family: Theme.font; font.pixelSize: Theme.smallSize }
        readonly property real widest: {
            let w = bodyFont.font.pixelSize > 0 && keysFont.font.pixelSize > 0 ? 288 : 288   // (reads the fonts: measured again when they change)
            for (const c of items) w = Math.max(w, bodyFont.advanceWidth(c.label) + keysFont.advanceWidth(c.keys || "") + 40)
            return Math.ceil(w)
        }
        implicitWidth: Math.min(widest + 2 * padding, control.Window.window ? control.Window.window.width - 16 : widest + 2 * padding)
        enter: Transition {
            NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Motion.fast; easing.type: Motion.ease }
            NumberAnimation { property: "scale"; from: 0.98; to: 1; duration: Motion.fast; easing.type: Motion.ease }
        }
        exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: Motion.fast; easing.type: Motion.ease } }
        background: Rectangle {
            color: Theme.popup           // a solid colour: menus open over pictures
            radius: Theme.radiusPanel
            border.width: 1
            border.color: Theme.borderStrong
        }
        Instantiator {
            model: dropMenu.items
            delegate: MenuItem {
                id: menuItem
                required property var modelData
                text: modelData.label
                enabled: control.Window.window.commandAvailable(modelData.id)
                onTriggered: control.command(modelData.id)
                implicitHeight: 30
                implicitWidth: dropMenu.widest
                background: Rectangle {
                    radius: Theme.radius
                    color: menuItem.highlighted ? Theme.hover : "transparent"
                }
                contentItem: Item {
                    Txt {
                        anchors.left: parent.left
                        anchors.leftMargin: 8
                        anchors.verticalCenter: parent.verticalCenter
                        text: menuItem.text
                        font.pixelSize: Theme.bodySize
                        color: menuItem.enabled ? Theme.text : Theme.textDisabled
                    }
                    Txt {
                        anchors.right: parent.right
                        anchors.rightMargin: 4
                        anchors.verticalCenter: parent.verticalCenter
                        text: menuItem.modelData.keys
                        numbers: true
                        font.pixelSize: Theme.smallSize
                        color: menuItem.enabled ? Theme.text3 : Theme.textDisabled
                    }
                }
            }
            onObjectAdded: (index, object) => dropMenu.insertItem(index, object)
            onObjectRemoved: (index, object) => dropMenu.removeItem(object)
        }
    }
}
