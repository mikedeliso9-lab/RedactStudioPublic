import QtQuick
import "../theme"

// A calm one-line message at the bottom of the window; it goes away by itself.
Rectangle {
    id: toast
    property string text: ""
    anchors.horizontalCenter: parent.horizontalCenter
    y: parent.height - height - 28 + (shown ? 0 : 10)
    width: Math.min(toastText.implicitWidth + 36, parent.width - 80)
    height: Math.max(38, toastText.implicitHeight + 20)
    radius: Theme.radius
    color: Theme.popup           // a solid colour so it stays readable over pictures
    border.width: 1
    border.color: Theme.borderStrong
    property bool shown: false
    opacity: shown ? 1 : 0
    visible: opacity > 0
    Behavior on opacity { NumberAnimation { duration: Motion.base; easing.type: Motion.ease } }
    Behavior on y { NumberAnimation { duration: Motion.base; easing.type: Motion.ease } }
    Accessible.role: Accessible.AlertMessage
    Accessible.name: text

    onTextChanged: if (text.length) { shown = true; timer.restart() }
    // a text set before this toast was built (the first note at start-up) is shown too
    Component.onCompleted: if (text.length) { shown = true; timer.restart() }
    Timer { id: timer; interval: 4500; onTriggered: toast.shown = false }
    Txt { id: toastText; anchors.centerIn: parent; text: toast.text; width: Math.min(implicitWidth, toast.width - 36); wrapMode: Text.WordWrap; elide: Text.ElideNone; horizontalAlignment: Text.AlignHCenter }
    MouseArea { anchors.fill: parent; onClicked: toast.shown = false }
}
