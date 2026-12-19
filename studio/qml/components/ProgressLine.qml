import QtQuick
import "../theme"

// A plain progress bar: a rounded track, filled with the accent from the left. progress 0-1. The fill eases to each
// new value without overshooting (it is data: no bounce). Screen readers hear it as a progress bar.
Item {
    id: root
    property real progress: 0
    property real barHeight: 6
    property color color: Theme.accent
    property color trackColor: Theme.track
    property string name: ""            // for screen readers ("Finding faces")
    implicitWidth: 120
    implicitHeight: barHeight
    Accessible.role: Accessible.ProgressBar
    Accessible.name: name
    Accessible.description: Math.round(Math.max(0, Math.min(1, progress)) * 100) + "%"

    Rectangle {
        anchors.fill: parent
        radius: height / 2
        color: root.trackColor
    }
    Rectangle {
        height: parent.height
        radius: height / 2
        color: root.color
        width: Math.max(progress > 0 ? height : 0, parent.width * Math.max(0, Math.min(1, root.progress)))
        Behavior on width { NumberAnimation { duration: Motion.base; easing.type: Motion.easeData } }
    }
}
