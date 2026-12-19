import QtQuick
import "../theme"

// Shown while files are dragged over a screen: what will happen when they are let go. Black glass, a dashed red
// frame, the drop icon, a bold caps title and one plain line. It never takes the drop itself (the screen's DropArea
// does); it only says what the drop will do.
Item {
    id: overlay
    property bool shown: false
    property string title
    property string line
    z: 1000
    visible: opacity > 0
    opacity: shown ? 1 : 0
    Behavior on opacity { NumberAnimation { duration: Motion.fast; easing.type: Motion.ease } }
    Accessible.role: Accessible.AlertMessage
    Accessible.name: title + ". " + line

    Rectangle { anchors.fill: parent; color: Theme.glass(0.86) }
    Canvas {
        id: frame
        anchors.fill: parent
        anchors.margins: 16
        onPaint: {
            const c = getContext("2d")
            c.reset()
            c.strokeStyle = Theme.accent
            c.lineWidth = 2
            c.setLineDash([8, 6])
            c.beginPath()
            c.roundedRect(1, 1, width - 2, height - 2, Theme.radiusCard, Theme.radiusCard)
            c.stroke()
        }
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
    }
    // The border is drawn in the accent: draw it again when the theme changes
    Connections {
        target: Theme
        function onAccentChanged() { frame.requestPaint() }
    }
    Column {
        anchors.centerIn: parent
        spacing: 12
        width: Math.min(parent.width - 80, 560)
        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            width: 64
            height: 64
            radius: 32
            color: Theme.accent
            Icon { anchors.centerIn: parent; name: "drop"; size: 28; color: Theme.textOnAccent }
        }
        Caps {
            anchors.horizontalCenter: parent.horizontalCenter
            text: overlay.title
            font.pixelSize: Theme.px(20)
        }
        Txt {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            text: overlay.line
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
            color: Theme.text2
        }
    }
}
