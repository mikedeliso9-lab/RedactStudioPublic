import QtQuick
import "../theme"
import "../components"

// Anything that takes longer than 0.2 s shows this: what is happening, a progress bar, and the
// percentage. Cancel when the work can be stopped.
Rectangle {
    id: card
    property bool wanted: workspace.busy
    property bool shown: false
    width: Math.min(380, parent.width - 32)   // narrow windows: the words wrap
    height: col.implicitHeight + 40
    radius: Theme.radiusCard
    color: Theme.popup
    border.width: 1
    border.color: Theme.borderStrong
    visible: opacity > 0
    opacity: shown ? 1 : 0
    Behavior on opacity { NumberAnimation { duration: Motion.base; easing.type: Motion.ease } }
    onWantedChanged: if (wanted) delayTimer.restart(); else { delayTimer.stop(); shown = false }
    Component.onCompleted: if (wanted) delayTimer.restart()   // already busy when created: start the delay now
    Timer { id: delayTimer; interval: 200; onTriggered: card.shown = card.wanted }
    Accessible.role: Accessible.ProgressBar
    Accessible.name: workspace.busyText
    Accessible.description: workspace.busyProgress >= 0 ? Math.round(workspace.busyProgress * 100) + qsTr(" percent") : ""

    // The same words as the analysis screen (AnalyzeScreen.qml); shown only once there is an estimate.
    function timeLeft(seconds) {
        if (seconds < 60) return qsTr("About %1 s left").arg(Math.max(1, Math.round(seconds)))
        return qsTr("About %1 min left").arg(Math.round(seconds / 60))
    }

    Column {
        id: col
        x: 20
        y: 20
        width: parent.width - 40
        spacing: 12
        Row {
            width: parent.width
            Txt { text: workspace.busyText; width: parent.width - pct.width; wrapMode: Text.WordWrap; elide: Text.ElideNone }
            Txt {
                id: pct
                visible: workspace.busyProgress >= 0
                text: Math.round(workspace.busyProgress * 100) + qsTr("%")
                numbers: true
                font.bold: true
            }
        }
        ProgressLine {
            width: parent.width
            barHeight: 6
            progress: workspace.busyProgress >= 0 ? workspace.busyProgress : wave.value
        }
        Txt {
            visible: workspace.busySeconds >= 0
            width: parent.width
            text: card.timeLeft(workspace.busySeconds)
            numbers: true
            color: Theme.text2
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
        }
        QtObject {
            id: wave
            property real value: 0
            property var anim: NumberAnimation {
                target: wave; property: "value"; from: 0; to: 1; duration: 1200; loops: Animation.Infinite
                running: card.shown && workspace.busyProgress < 0 && Motion.enabled
            }
        }
        QuietButton {
            visible: workspace.canCancel
            text: qsTr("Stop")
            iconName: "close"
            onClicked: workspace.cancelJob()
        }
    }
}
