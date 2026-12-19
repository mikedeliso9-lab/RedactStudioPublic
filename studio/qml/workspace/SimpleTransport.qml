import QtQuick
import "../theme"
import "../components"

// The simple play bar (Advanced off, videos): play / pause, a slider over the edited video and the time. It drives the
// same playback and seeking as the TIMELINE, so what plays is what is saved. Trimmed or split videos: the clock and
// the slider count only the KEPT parts (the same mapping as Timeline.qml: toEdit / toSrc).
Rectangle {
    id: bar
    objectName: "simpleTransport"
    color: Theme.chrome
    implicitHeight: Math.max(56, timeText.implicitHeight + 24)
    Rectangle { width: parent.width; height: 1; color: Theme.border }
    Accessible.role: Accessible.ToolBar
    Accessible.name: qsTr("Playback")

    readonly property var keep: workspace.keepRanges            // [] = the whole video, not cut
    readonly property int total: keep.length ? Math.max(1, workspace.editTotal) : Math.max(1, workspace.frameCount)
    // A SOURCE frame's place in the edited video, and the reverse
    function toEdit(f: int): int {
        if (!keep.length) return f
        let acc = 0
        for (const k of keep) {
            if (f < k[0]) return acc
            if (f < k[1]) return acc + (f - k[0])
            acc += k[1] - k[0]
        }
        return acc
    }
    function toSrc(e: int): int {
        if (!keep.length) return e
        let acc = 0
        for (const k of keep) {
            if (e < acc + (k[1] - k[0])) return k[0] + Math.max(0, e - acc)
            acc += k[1] - k[0]
        }
        return keep[keep.length - 1][1] - 1
    }
    readonly property int editFrame: Math.max(0, Math.min(total - 1, Math.round(toEdit(workspace.frameIndex))))

    function clock(frame: int): string {
        const fps = workspace.fps > 0 ? workspace.fps : 30
        const s = Math.max(0, Math.floor(frame / fps))
        const m = Math.floor(s / 60)
        return m + ":" + String(s % 60).padStart(2, "0")
    }

    IconButton {
        id: playButton
        objectName: "simplePlay"
        x: 16
        anchors.verticalCenter: parent.verticalCenter
        iconName: workspace.playing ? "pause" : "play"
        tip: workspace.playing ? qsTr("Pause") : qsTr("Play")
        keys: qsTr("Space")
        enabled: workspace.loaded && !workspace.busy
        onClicked: workspace.togglePlay()
        Accessible.name: workspace.playing ? qsTr("Pause") : qsTr("Play")
    }

    AppSlider {
        id: scrub
        objectName: "simpleScrub"
        anchors { left: playButton.right; leftMargin: 12; right: timeText.left; rightMargin: 16; verticalCenter: parent.verticalCenter }
        from: 0
        to: Math.max(1, bar.total - 1)
        stepSize: 1
        enabled: workspace.loaded && !workspace.busy
        // Follows the video unless the user is dragging it
        Binding on value { value: bar.editFrame; when: !scrub.pressed }
        onMoved: workspace.seek(bar.toSrc(Math.round(value)), true)
        onCommitted: workspace.endSeek()
        Accessible.name: qsTr("Position in the video")
    }

    Txt {
        id: timeText
        anchors { right: parent.right; rightMargin: 16; verticalCenter: parent.verticalCenter }
        numbers: true
        color: Theme.text2
        // (the last frame's time, as the TIMELINE's total)
        text: bar.clock(bar.editFrame) + " / " + bar.clock(bar.total - 1)
        Accessible.name: qsTr("Time %1 of %2").arg(bar.clock(bar.editFrame)).arg(bar.clock(bar.total - 1))
    }
}
