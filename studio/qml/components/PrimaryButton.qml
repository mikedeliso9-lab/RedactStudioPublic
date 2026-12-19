import QtQuick
import QtQuick.Templates as T
import "../theme"

// The main action on a screen (Save, Start queue, Show in folder): a pill filled with the accent.
T.Button {
    id: control
    property string iconName: ""
    // When > 0: at most this wide (the Flow or panel it sits in); a longer label wraps onto more lines
    property real fitWidth: parent && parent.flow !== undefined ? parent.width : 0   // (in a Flow: its width)
    readonly property real iconRoom: iconName.length > 0 ? 15 + 8 : 0
    implicitHeight: Math.max(Theme.primaryHeight, labelText.height + 10)
    implicitWidth: iconRoom + labelText.implicitWidth + 30
    width: fitWidth > 0 ? Math.min(implicitWidth, fitWidth) : implicitWidth
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    Accessible.name: text

    background: Rectangle {
        radius: Math.min(Theme.radiusPrimary, height / 2)
        color: !control.enabled ? Theme.fg(0.08) : control.down || control.hovered ? Theme.accentStrong : Theme.accent
        Behavior on color { ColorAnimation { duration: Motion.fast; easing.type: Motion.ease } }
        // A thin light edge when pressed, so pressing reads on the stronger accent too
        Rectangle {
            anchors.fill: parent
            radius: parent.radius
            color: "transparent"
            border.width: 1
            border.color: !control.enabled ? Theme.disabledEdge : Theme.fg(control.down ? 0.35 : 0)
        }
        FocusRing { target: control; r: Math.min(Theme.radiusPrimary, control.height / 2) }
    }
    contentItem: Item {
        implicitWidth: row.implicitWidth
        implicitHeight: row.implicitHeight
        Row {
            id: row
            anchors.centerIn: parent
            spacing: 8
            Icon {
                visible: control.iconName.length > 0
                name: control.iconName
                size: 15
                color: control.enabled ? Theme.textOnAccent : Theme.textDisabled
                anchors.verticalCenter: parent.verticalCenter
            }
            Caps {
                id: labelText
                width: Math.min(Math.ceil(implicitWidth), control.width - 30 - control.iconRoom)
                wrapMode: Text.Wrap
                horizontalAlignment: lineCount > 1 ? Text.AlignHCenter : Text.AlignLeft
                text: control.text
                font.pixelSize: Theme.buttonSize + 1
                font.letterSpacing: Theme.buttonSpacing
                color: control.enabled ? Theme.textOnAccent : Theme.textDisabled
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }
    scale: down ? Motion.press : 1
    Behavior on scale { NumberAnimation { duration: Motion.fast; easing.type: Motion.ease } }
}
