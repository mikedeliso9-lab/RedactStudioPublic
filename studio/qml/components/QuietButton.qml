import QtQuick
import QtQuick.Templates as T
import "../theme"

// Everything that is not a main action: rounded and quiet. Hover, pressed, focus and checked states.
T.Button {
    id: control
    property string iconName: ""
    property bool outlined: true
    property bool compact: false
    property string tip: ""
    property color tint: Theme.text
    // When > 0: at most this wide (e.g. the width of the Flow it sits in); a longer label wraps onto more lines
    property real fitWidth: parent && parent.flow !== undefined ? parent.width : 0   // (in a Flow: its width)

    readonly property int baseHeight: compact ? 26 : Theme.controlHeight
    readonly property real iconRoom: iconName.length > 0 ? (compact ? 14 : 16) + (text.length ? 8 : 0) : 0
    implicitHeight: Math.max(baseHeight, labelText.height + 8)
    implicitWidth: Math.max(baseHeight, iconRoom + (text.length ? labelText.implicitWidth : 0) + (text.length ? 24 : 6))
    width: fitWidth > 0 ? Math.min(implicitWidth, fitWidth) : implicitWidth
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    Accessible.name: text.length ? text : tip

    background: Rectangle {
        radius: Theme.radius
        color: control.checked ? Theme.selected
             : control.down ? Theme.pressed
             : control.hovered ? Theme.hover : "transparent"
        border.width: control.outlined ? 1 : 0
        border.color: control.hovered || control.checked ? Theme.borderStrong : Theme.border
        opacity: control.enabled ? 1 : 0.45
        Behavior on color { ColorAnimation { duration: Motion.fast; easing.type: Motion.ease } }
        FocusRing { target: control }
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
                size: control.compact ? 14 : 16
                color: control.enabled ? control.tint : Theme.textDisabled
                anchors.verticalCenter: parent.verticalCenter
            }
            Caps {
                id: labelText
                visible: control.text.length > 0
                width: Math.min(Math.ceil(implicitWidth), control.width - 24 - control.iconRoom)
                wrapMode: Text.Wrap
                horizontalAlignment: lineCount > 1 ? Text.AlignHCenter : Text.AlignLeft
                text: control.text
                font.pixelSize: Theme.buttonSize
                font.letterSpacing: Theme.buttonSpacing
                color: control.enabled ? control.tint : Theme.textDisabled
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }
    scale: down ? Motion.press : 1
    Behavior on scale { NumberAnimation { duration: Motion.fast; easing.type: Motion.ease } }
    Tip { text: control.tip; shown: control.tip.length > 0 && control.hovered && control.tip !== control.text }
}
