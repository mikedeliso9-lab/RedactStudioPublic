import QtQuick
import "../theme"

// A placeholder while something loads (a thumbnail, the Recent list): a quiet block with a soft sheen that sweeps
// across it. Still (no sheen) when Windows animations are off.
Rectangle {
    id: sk
    radius: Theme.radius
    color: Theme.fg(0.05)
    clip: true
    Accessible.role: Accessible.Animation
    Accessible.name: qsTr("Loading")
    Rectangle {
        id: sheen
        visible: Motion.enabled
        width: sk.width * 0.6
        height: sk.height
        x: -width
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: "transparent" }
            GradientStop { position: 0.5; color: Theme.fg(0.06) }
            GradientStop { position: 1; color: "transparent" }
        }
        NumberAnimation on x {
            running: Motion.enabled && sk.visible
            from: -sheen.width
            to: sk.width
            duration: 1300
            loops: Animation.Infinite
            easing.type: Easing.InOutSine
        }
    }
}
