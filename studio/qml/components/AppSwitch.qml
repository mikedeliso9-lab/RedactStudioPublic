import QtQuick
import QtQuick.Templates as T
import "../theme"

// An on / off switch. On = accent track with an white knob.
T.Switch {
    id: control
    // As wide as its words; given a narrower width (a panel), the words wrap and it grows taller. Never under 24 px.
    implicitWidth: indicator.width + (text.length ? labelText.implicitWidth + 10 : 0)
    implicitHeight: Math.max(24, text.length ? labelText.implicitHeight : 0)
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    Accessible.name: text

    indicator: Rectangle {
        width: 30
        height: 18
        opacity: control.enabled ? 1 : 0.4      // disabled: the whole switch fades, not only its label
        y: (control.height - height) / 2
        radius: 9
        color: control.checked ? Theme.accent : control.hovered ? Theme.borderStrong : Theme.track
        Behavior on color { ColorAnimation { duration: Motion.base; easing.type: Motion.ease } }
        Rectangle {
            width: control.down ? 16 : 12      // pressed: the knob stretches a little
            height: 12
            radius: 6
            y: 3
            x: control.checked ? parent.width - width - 3 : 3
            Behavior on width { NumberAnimation { duration: Motion.fast; easing.type: Motion.ease } }
            color: Theme.knob
            border.width: 1
            border.color: Theme.borderStrong
            Behavior on x { NumberAnimation { duration: Motion.base; easing.type: Motion.ease } }
        }
        FocusRing { target: control; anchors.fill: parent; r: 9 }
    }
    contentItem: Txt {
        id: labelText
        leftPadding: control.indicator.width + 10
        text: control.text
        wrapMode: Text.WordWrap
        elide: Text.ElideNone
        font.pixelSize: Theme.smallSize
        color: control.enabled ? Theme.text : Theme.textDisabled
    }
}
