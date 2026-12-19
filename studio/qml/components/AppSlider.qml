import QtQuick
import QtQuick.Templates as T
import "../theme"

// A slider: accent for the filled part, an white handle. moved() fires on every change while dragging (the
// canvas updates live); committed() once when let go (one History step).
T.Slider {
    id: control
    signal committed()
    implicitHeight: 24
    implicitWidth: 120             // (a slider fits a narrow column: its width is set by where it sits)
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    live: true
    onPressedChanged: if (!pressed) committed()
    Keys.onReleased: (e) => { if (!e.isAutoRepeat && [Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down, Qt.Key_PageUp, Qt.Key_PageDown].indexOf(e.key) >= 0) committed() }

    background: Item {
        x: control.leftPadding
        y: control.topPadding + control.availableHeight / 2 - 1.5
        width: control.availableWidth
        height: 3
        Rectangle { anchors.fill: parent; radius: 1.5; color: Theme.track }
        Rectangle {
            width: control.visualPosition * parent.width
            height: parent.height
            radius: 1.5
            color: control.enabled ? Theme.accent : Theme.textDisabled
        }
    }
    handle: Rectangle {
        x: control.leftPadding + control.visualPosition * (control.availableWidth - width)
        y: control.topPadding + control.availableHeight / 2 - height / 2
        width: control.pressed ? 14 : control.hovered ? 13 : 12
        height: width
        radius: width / 2
        color: control.enabled ? Theme.knob : Theme.textDisabled
        border.width: control.pressed ? 3 : 1
        border.color: control.pressed ? Theme.accent : Theme.borderStrong
        Behavior on width { NumberAnimation { duration: Motion.fast; easing.type: Motion.ease } }
        FocusRing { target: control; anchors.fill: parent; r: width / 2; shown: control.visualFocus }
    }
}
