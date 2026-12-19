import QtQuick
import "../theme"

// The keyboard focus ring: an white line just outside the control. Shown for keyboard focus only.
Rectangle {
    property Item target: parent
    property bool shown: target && target.visualFocus === true
    property real r: Theme.radius
    anchors.fill: parent
    anchors.margins: -3
    radius: r + 3
    color: "transparent"
    border.width: Theme.focusWidth
    border.color: Theme.ink
    visible: shown
}
