import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Effects
import "../theme"

// Ctrl K: every action with its shortcut. Type to filter; Up / Down and Enter to run; Esc to close.
// The frosted glass is made ONLY from the app's own content (glassSource), which never holds an original:
// Hold to reveal draws outside it and is ended before the palette opens.
Popup {
    id: cmd
    property Item glassSource
    property var commands: []
    property var isAvailable: (id) => true
    signal run(string id)

    function toggle() { opened ? close() : open() }

    parent: Overlay.overlay
    modal: true
    focus: true
    width: Math.min(640, parent ? parent.width - 80 : 640)
    height: Math.min(460, list.contentHeight + 76, parent ? parent.height - y - 16 : 460)   // inside a short window
    x: parent ? (parent.width - width) / 2 : 0
    y: parent ? Math.max(70, parent.height * 0.16) : 0
    padding: 0
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

    property string query: ""
    readonly property var matches: {
        const q = query.trim().toLowerCase()
        const words = q.length ? q.split(/\s+/) : []
        // Simple mode lists only the commands it keeps (the advanced ones are not shown at all)
        return commands.filter(c => c.id !== "palette" && (studio.advanced || !c.advanced)
                               && words.every(w => (c.label + " " + c.menuName + " " + c.hint).toLowerCase().indexOf(w) >= 0))
    }
    onAboutToShow: { query = ""; field.text = ""; list.currentIndex = 0 }
    onOpened: field.forceActiveFocus()

    Overlay.modal: Rectangle {
        color: Theme.scrim
        Behavior on opacity { NumberAnimation { duration: Motion.base } }
    }
    enter: Transition {
        NumberAnimation { property: "opacity"; from: 0; to: 1; duration: Motion.base; easing.type: Motion.ease }
        NumberAnimation { property: "scale"; from: 0.97; to: 1; duration: Motion.base; easing.type: Motion.ease }
    }
    exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: Motion.fast; easing.type: Motion.ease } }

    background: Item {
        // Frosted glass: a blurred copy of the content behind the palette
        ShaderEffectSource {
            id: behind
            anchors.fill: parent
            sourceItem: cmd.glassSource
            sourceRect: cmd.glassSource ? Qt.rect(cmd.x, cmd.y, cmd.width, cmd.height) : Qt.rect(0, 0, 0, 0)
            live: cmd.visible && !Theme.useSys
            visible: false
        }
        MultiEffect {
            anchors.fill: parent
            visible: !Theme.useSys   // high contrast: no blur, the solid window colour is used
            source: behind
            autoPaddingEnabled: false
            blurEnabled: true
            blurMax: 48
            blur: 1.0
            saturation: -0.3
            maskEnabled: true
            maskSource: glassMask
        }
        Item {
            id: glassMask
            anchors.fill: parent
            layer.enabled: true
            visible: false
            Rectangle { anchors.fill: parent; radius: Theme.radiusCard }
        }
        Rectangle {          // the app's glass (light or dark); solid under Windows contrast themes
            anchors.fill: parent
            radius: Theme.radiusCard
            color: Theme.useSys ? Theme.popup : Theme.glass(Theme.dark ? 0.82 : 0.88)
        }
        Rectangle {          // a faint veil of the ink colour, the frost (off under contrast themes)
            anchors.fill: parent
            radius: Theme.radiusCard
            color: Theme.fg(0.05)
            visible: !Theme.useSys
        }
        Rectangle {          // the border is drawn last, so it sits on top in every mode
            anchors.fill: parent
            radius: Theme.radiusCard
            color: "transparent"
            border.width: 1
            border.color: Theme.borderStrong
        }
    }

    contentItem: Item {
        Item {
            id: head
            width: parent.width
            height: 52
            Icon { id: glass; name: "search"; size: 20; color: Theme.text2; x: 18; anchors.verticalCenter: parent.verticalCenter }
            TextInput {
                id: field
                anchors { left: glass.right; leftMargin: 12; right: escHint.left; rightMargin: 12; verticalCenter: parent.verticalCenter }
                color: Theme.text
                font.family: Theme.font
                font.pixelSize: Theme.px(16)
                selectionColor: Theme.accent
                selectedTextColor: Theme.textOnAccent
                onTextChanged: { cmd.query = text; list.currentIndex = 0 }
                Keys.onDownPressed: list.currentIndex = Math.min(list.count - 1, list.currentIndex + 1)
                Keys.onUpPressed: list.currentIndex = Math.max(0, list.currentIndex - 1)
                Keys.onReturnPressed: cmd.runAt(list.currentIndex)
                Keys.onEnterPressed: cmd.runAt(list.currentIndex)
                Accessible.role: Accessible.EditableText
                Accessible.name: qsTr("Search commands")
                Txt {
                    visible: field.text.length === 0
                    text: qsTr("Type a command…")
                    color: Theme.text3
                    font.pixelSize: Theme.px(16)
                    anchors.verticalCenter: parent.verticalCenter
                }
            }
            Kbd { id: escHint; keys: qsTr("Esc"); anchors.right: parent.right; anchors.rightMargin: 16; anchors.verticalCenter: parent.verticalCenter }
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.border }
        }
        ListView {
            id: list
            anchors { top: head.bottom; left: parent.left; right: parent.right; bottom: parent.bottom; margins: 8 }
            clip: true
            model: cmd.matches
            boundsBehavior: Flickable.StopAtBounds
            highlightMoveDuration: Motion.fast
            keyNavigationEnabled: false
            Accessible.role: Accessible.List
            delegate: Item {
                id: row
                required property int index
                required property var modelData
                readonly property bool available: cmd.isAvailable(modelData.id)
                width: ListView.view.width
                height: 36
                Rectangle {
                    anchors.fill: parent
                    radius: Theme.radius
                    color: row.ListView.isCurrentItem ? Theme.hover : "transparent"
                }
                Rectangle {
                    visible: row.ListView.isCurrentItem
                    width: 2; height: 16; radius: 1; color: Theme.accent
                    anchors.left: parent.left; anchors.verticalCenter: parent.verticalCenter
                }
                Txt {
                    x: 14
                    anchors.verticalCenter: parent.verticalCenter
                    text: row.modelData.label
                    color: row.available ? Theme.text : Theme.textDisabled
                    width: parent.width - 200
                }
                Txt {
                    anchors.right: keysChip.left
                    anchors.rightMargin: 12
                    anchors.verticalCenter: parent.verticalCenter
                    text: row.modelData.menuName
                    font.pixelSize: Theme.tinySize
                    color: Theme.text3
                }
                Kbd { id: keysChip; keys: row.modelData.keys; anchors.right: parent.right; anchors.rightMargin: 12; anchors.verticalCenter: parent.verticalCenter }
                MouseArea {
                    anchors.fill: parent
                    hoverEnabled: true
                    onEntered: list.currentIndex = row.index
                    onClicked: cmd.runAt(row.index)
                }
                Accessible.role: Accessible.ListItem
                Accessible.name: row.modelData.keys ? qsTr("%1, %2").arg(row.modelData.label).arg(row.modelData.keys) : row.modelData.label
            }
            Txt {
                visible: list.count === 0
                anchors.centerIn: parent
                text: qsTr("No command matches.")
                color: Theme.text3
            }
        }
    }

    function runAt(i) {
        if (i < 0 || i >= matches.length) return
        const id = matches[i].id
        if (!isAvailable(id)) return
        close()
        run(id)
    }
}
