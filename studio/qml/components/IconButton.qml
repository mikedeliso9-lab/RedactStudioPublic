import QtQuick
import QtQuick.Templates as T
import "../theme"

// A square button with a line icon and a tooltip (tool strip, zoom, transport, window controls).
T.Button {
    id: control
    property string iconName
    property string tip: ""
    property string keys: ""          // its shortcut, shown in the tooltip
    property real iconSize: 20
    property real box: 32
    property color tint: Theme.text
    property color hoverFill: Theme.hover
    property color activeFill: Theme.ink
    implicitWidth: Math.max(24, box)     // (a click area of at least 24 x 24, whatever the box asks)
    implicitHeight: Math.max(24, box)
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    Accessible.name: tip

    background: Rectangle {
        radius: Theme.radius
        color: control.checked ? control.activeFill
             : control.down ? Theme.pressed
             : control.hovered ? control.hoverFill : "transparent"
        Behavior on color { ColorAnimation { duration: Motion.fast; easing.type: Motion.ease } }
        FocusRing { target: control }
    }
    contentItem: Item {
        Icon {
            anchors.centerIn: parent
            name: control.iconName
            size: control.iconSize
            color: !control.enabled ? Theme.textDisabled : control.checked ? Theme.base : control.tint
        }
    }
    scale: down ? Motion.press : 1
    Behavior on scale { NumberAnimation { duration: Motion.fast; easing.type: Motion.ease } }
    Tip { text: control.tip; keys: control.keys; shown: control.hovered && control.tip.length > 0 }
}
