import QtQuick
import QtQuick.Templates as T
import "../theme"

// A checkbox: a small square, accent with an white tick when on. For choices that are remembered ("from now on").
T.CheckBox {
    id: control
    // As wide as its words; given a narrower width (a panel), the words wrap and it grows taller. Never under 24 px.
    implicitWidth: indicator.width + (text.length ? labelText.implicitWidth + 10 : 0)
    implicitHeight: Math.max(24, text.length ? labelText.implicitHeight : 0)
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    Accessible.name: text

    indicator: Rectangle {
        width: 16
        height: 16
        y: (control.height - height) / 2
        radius: Theme.radius - 2
        opacity: control.enabled ? 1 : 0.4
        color: control.checked ? Theme.accent : control.down ? Theme.pressed : control.hovered ? Theme.hover : "transparent"
        border.width: 1
        border.color: control.checked ? Theme.accent : control.hovered ? Theme.text2 : Theme.borderStrong
        Behavior on color { ColorAnimation { duration: Motion.fast; easing.type: Motion.ease } }
        Icon { anchors.centerIn: parent; visible: control.checked; name: "check"; size: 12; color: Theme.textOnAccent }
        FocusRing { target: control; anchors.fill: parent; r: Theme.radius - 2 }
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
