import QtQuick
import QtQuick.Controls.Basic as Basic
import "../theme"

// The vertical scroll bar of every panel and screen that scrolls: attach it with `ScrollBar.vertical: AppScrollBar {}`.
// Shown only when the content is taller than the view. Thin when idle (4 px), wider and darker under the mouse or
// while it is dragged (8 px). It fades out a moment after scrolling stops. Its hit area (24 px) sits over the
// content's right margin, so it never takes room from, or covers, the text and controls.
Basic.ScrollBar {
    id: bar
    policy: Basic.ScrollBar.AsNeeded
    orientation: Qt.Vertical
    hoverEnabled: true
    width: 24
    padding: 0
    // Only when there is something to scroll AND room for a 24 px handle (a panel squeezed very short: none)
    visible: size < 1 && height >= 24
    // At least 24 px long, however long the content is (a fraction of the track)
    minimumSize: height > 0 ? Math.min(1, 24 / height) : 0.1
    Accessible.name: qsTr("Scroll bar")

    // Awake while the mouse is on it, it is dragged or the view is moving; otherwise it fades after a short pause
    readonly property bool engaged: hovered || pressed || active
    property bool faded: true
    onEngagedChanged: {
        if (engaged) {
            faded = false;
            fadeTimer.stop();
        } else {
            fadeTimer.restart();
        }
    }
    Timer {
        id: fadeTimer
        interval: 900
        onTriggered: bar.faded = true
    }

    contentItem: Item {
        implicitWidth: 24
        implicitHeight: 24
        opacity: bar.engaged || !bar.faded ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: bar.faded ? Motion.slow : Motion.fast; easing.type: Motion.ease } }

        Rectangle {
            anchors { right: parent.right; rightMargin: 4; top: parent.top; bottom: parent.bottom }
            width: bar.hovered || bar.pressed ? 8 : 4
            radius: width / 2
            opacity: bar.enabled ? 1 : 0.4
            color: bar.pressed ? Theme.fg(0.6) : bar.hovered ? Theme.fg(0.5) : Theme.fg(0.3)
            Behavior on width { NumberAnimation { duration: Motion.fast; easing.type: Motion.ease } }
            Behavior on color { ColorAnimation { duration: Motion.fast; easing.type: Motion.ease } }
        }
    }

    background: Item {
        implicitWidth: 24
        implicitHeight: 24
    }
}
