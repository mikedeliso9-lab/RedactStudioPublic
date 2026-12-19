import QtQuick
import "../theme"
import "../components"

// ANALYZE: a video opens here first, never straight into the workspace. The video large (its faces already
// hidden, and it plays), its details, and one main action: ANALYZE VIDEO (Enter). While it runs: a progress bar,
// progress, the percentage, time left, faces found so far and a filmstrip of recent frames (every face found is
// hidden in it). CANCEL comes back here with nothing changed. When it is done, the workspace takes over.
Item {
    id: analyzeScreen
    objectName: "analyzeScreen"
    readonly property var job: workspace.analysisJob
    readonly property string phase: job.status === "running" ? "running" : job.status === "waiting" ? "waiting" : "options"
    property bool moreOptions: false

    // The filmstrip frames shrink together so the row fits the width (at most 6 frames, 72 px tall at full size)
    readonly property var stripFrames: analyzeScreen.job.strip || []
    readonly property real stripGap: 8
    readonly property real stripScale: {
        let natural = 0
        for (const f of stripFrames) natural += 72 * f.aspect
        const room = leftPart.width - stripGap * Math.max(0, stripFrames.length - 1)
        return natural > room && room > 0 ? Math.max(0.2, room / natural) : 1
    }

    function timeLeft(seconds) {
        if (typeof seconds !== "number" || isNaN(seconds)) return ""   // no estimate yet: show nothing
        if (seconds < 0) return qsTr("Working out the time left…")
        if (seconds < 60) return qsTr("About %1 s left").arg(Math.max(1, Math.round(seconds)))
        return qsTr("About %1 min left").arg(Math.round(seconds / 60))
    }
    function tc(frame) {
        const s = Math.floor(frame / Math.max(1, workspace.fps))
        return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0")
    }
    function begin() { if (analyzeScreen.phase === "options") workspace.startAnalysis() }

    // Enter starts it (the button has the focus when the screen opens)
    Keys.onReturnPressed: begin()
    Keys.onEnterPressed: begin()
    onVisibleChanged: if (visible) focusTimer.restart()
    onPhaseChanged: if (phase === "options" && visible) focusTimer.restart()
    Timer { id: focusTimer; interval: 50; onTriggered: if (analyzeScreen.visible && analyzeScreen.phase === "options") startButton.forceActiveFocus() }

    Flickable {
        id: scroll
        anchors.fill: parent
        contentHeight: body.height + 88
        boundsBehavior: Flickable.StopAtBounds
        clip: true

        Column {
            id: body
            x: 48
            y: 40
            width: scroll.width - 96
            spacing: 24

            // ---------- the file ----------
            Column {
                width: parent.width
                spacing: 8
                Caps { text: qsTr("Analyze video"); color: Theme.text2 }
                Txt { width: parent.width; text: workspace.docName; font.pixelSize: Theme.px(22); font.bold: true }
                Txt {
                    width: parent.width
                    numbers: true
                    font.pixelSize: Theme.smallSize
                    color: Theme.text3
                    text: workspace.loaded
                          ? qsTr("%1   ·   %2 × %3   ·   %4 fps").arg(analyzeScreen.tc(workspace.frameCount)).arg(workspace.pictureWidth).arg(workspace.pictureHeight).arg(workspace.fps.toFixed(2))
                          : qsTr("Opening…")
                }
            }

            Flow {
                id: parts
                width: parent.width
                spacing: 32
                readonly property bool stacked: width < 860
                readonly property real sideWidth: stacked ? width : 340

                // ---------- the video: large, playable, faces hidden ----------
                Column {
                    id: leftPart
                    width: parts.stacked ? parts.width : parts.width - parts.sideWidth - parts.spacing
                    spacing: 12
                    Rectangle {
                        id: frameBox
                        width: parent.width
                        height: Math.min(width * 9 / 16, Math.max(220, analyzeScreen.height - 300))
                        radius: Theme.radiusCard
                        color: Theme.base
                        border.width: 1
                        border.color: Theme.border
                        clip: true
                        Image {
                            anchors.fill: parent
                            anchors.margins: 1
                            source: workspace.mainFrame.url
                            fillMode: Image.PreserveAspectFit
                            cache: false
                            asynchronous: false
                            smooth: true
                        }
                        Skeleton { anchors.fill: parent; visible: !workspace.loaded }
                        Accessible.role: Accessible.Graphic
                        Accessible.name: qsTr("The video, faces hidden")
                    }
                    Row {
                        width: parent.width
                        spacing: 12
                        visible: analyzeScreen.phase === "options"
                        IconButton {
                            id: playButton
                            iconName: workspace.previewPlaying ? "pause" : "play"
                            tip: workspace.previewPlaying ? qsTr("Pause") : qsTr("Play (faces stay hidden)")
                            box: 28
                            iconSize: 16
                            enabled: workspace.loaded
                            onClicked: workspace.previewPlaying ? workspace.previewStop() : workspace.previewPlay()
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Item {
                            width: parent.width - playButton.width - timeText.width - 24
                            height: 24
                            anchors.verticalCenter: parent.verticalCenter
                            Rectangle { y: 11; width: parent.width; height: 2; radius: 1; color: Theme.track }
                            Rectangle { y: 11; width: parent.width * workspace.frameIndex / Math.max(1, workspace.frameCount - 1); height: 2; radius: 1; color: Theme.ink }
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                enabled: workspace.loaded
                                onClicked: (m) => { workspace.previewStop(); workspace.seek(Math.round(m.x / width * (workspace.frameCount - 1)), false) }
                            }
                        }
                        Txt { id: timeText; numbers: true; font.pixelSize: Theme.tinySize; color: Theme.text3; text: analyzeScreen.tc(workspace.frameIndex) + " / " + analyzeScreen.tc(workspace.frameCount); anchors.verticalCenter: parent.verticalCenter }
                    }

                    // The filmstrip: recent frames, every face found hidden, outlined as it is found
                    Row {
                        id: strip
                        visible: analyzeScreen.phase === "running"
                        spacing: 8
                        height: 72 * analyzeScreen.stripScale
                        Repeater {
                            model: analyzeScreen.stripFrames
                            delegate: Rectangle {
                                required property var modelData
                                width: 72 * modelData.aspect * analyzeScreen.stripScale
                                height: 72 * analyzeScreen.stripScale
                                radius: Theme.radius
                                color: Theme.base
                                clip: true
                                Image { id: shot; anchors.fill: parent; source: modelData.url; cache: false; fillMode: Image.Stretch }
                                Repeater {
                                    model: modelData.ovals
                                    delegate: Rectangle {
                                        required property var modelData
                                        x: (modelData.cx - modelData.rx) * shot.width
                                        y: (modelData.cy - modelData.ry) * shot.height
                                        width: modelData.rx * 2 * shot.width
                                        height: modelData.ry * 2 * shot.height
                                        radius: Math.min(width, height) / 2
                                        rotation: modelData.angle
                                        color: "transparent"
                                        border.width: 1.5
                                        border.color: Theme.accent
                                    }
                                }
                            }
                        }
                    }
                }

                // ---------- the action ----------
                Column {
                    id: side
                    width: parts.sideWidth
                    spacing: 20

                    // Options: ANALYZE VIDEO first
                    Column {
                        visible: analyzeScreen.phase === "options"
                        width: parent.width
                        spacing: 16
                        Txt {
                            width: parent.width
                            wrapMode: Text.WordWrap
                            elide: Text.ElideNone
                            color: Theme.text2
                            text: qsTr("RedactStudio looks for the faces in the video and follows each one it finds. Then you choose which faces to redact.")
                        }
                        PrimaryButton {
                            id: startButton
                            objectName: "analyzeButton"
                            width: parent.width
                            height: 44
                            text: qsTr("Analyze video")
                            iconName: "face"
                            enabled: workspace.loaded
                            onClicked: analyzeScreen.begin()
                            Keys.onReturnPressed: analyzeScreen.begin()
                            Keys.onEnterPressed: analyzeScreen.begin()
                        }
                        AppCheck {
                            width: parent.width
                            text: qsTr("Start automatically from now on")
                            checked: { analyzeScreen.visible; return studio.pref("analyze_auto") === true }  // (read again when shown: Settings can change it)
                            onToggled: studio.setPref("analyze_auto", checked)
                        }
                        QuietButton {
                            outlined: false
                            compact: true
                            text: qsTr("More options")
                            iconName: analyzeScreen.moreOptions ? "chevronDown" : "chevronRight"
                            onClicked: analyzeScreen.moreOptions = !analyzeScreen.moreOptions
                        }
                        Column {
                            visible: analyzeScreen.moreOptions
                            width: parent.width
                            spacing: 12
                            Txt { text: qsTr("Analysis speed"); font.pixelSize: Theme.smallSize; color: Theme.text2 }
                            Segmented {
                                width: parent.width
                                name: qsTr("Analysis speed")
                                options: [qsTr("Best"), qsTr("Faster"), qsTr("Fastest")]
                                values: ["Best", "Faster", "Fastest"]
                                value: workspace.speed
                                onPicked: (v) => workspace.setValue("speed", v)
                            }
                            Txt {
                                width: parent.width
                                wrapMode: Text.WordWrap
                                elide: Text.ElideNone
                                font.pixelSize: Theme.tinySize
                                color: Theme.text3
                                text: qsTr("Best looks for faces in every frame and is the safest. Faster looks in every 2nd frame, Fastest in every 3rd.")
                            }
                            Item {
                                width: parent.width
                                height: 24
                                Txt { text: qsTr("How sure before hiding a face"); font.pixelSize: Theme.smallSize; color: Theme.text2; anchors.verticalCenter: parent.verticalCenter }
                                Txt { anchors.right: parent.right; text: workspace.score.toFixed(2); numbers: true; font.pixelSize: Theme.smallSize; color: Theme.text; anchors.verticalCenter: parent.verticalCenter }
                            }
                            AppSlider {
                                width: parent.width
                                from: 0.2
                                to: 0.95
                                stepSize: 0.05
                                value: workspace.score
                                onMoved: workspace.setValue("score", value)
                                onCommitted: workspace.commit("score")
                                Accessible.name: qsTr("How sure before hiding a face")
                            }
                            Txt {
                                width: parent.width
                                wrapMode: Text.WordWrap
                                elide: Text.ElideNone
                                font.pixelSize: Theme.tinySize
                                color: Theme.text3
                                text: qsTr("Lower hides more faces, but may also hide things that are not faces.")
                            }
                            AppCheck {
                                id: alsoCaptions
                                visible: captionsCtl.available && studio.advanced   // Simple mode: no captions
                                width: parent.width
                                text: qsTr("Also make captions")
                                checked: { analyzeScreen.visible; return studio.pref("analyze_captions") === true }
                                onToggled: studio.setPref("analyze_captions", checked)
                            }
                            Column {
                                visible: alsoCaptions.visible && alsoCaptions.checked
                                width: parent.width
                                spacing: 8
                                Txt {
                                    text: qsTr("Language")
                                    font.pixelSize: Theme.tinySize
                                    color: Theme.text2
                                }
                                AppCombo {
                                    id: captionLanguage
                                    width: parent.width
                                    model: captionsCtl.languages
                                    textRole: "name"
                                    valueRole: "code"
                                    Accessible.name: qsTr("Language")
                                    currentIndex: {
                                        analyzeScreen.visible
                                        const code = studio.pref("analyze_captions_language") || ""
                                        for (let i = 0; i < captionsCtl.languages.length; i++) {
                                            if (captionsCtl.languages[i].code === code) return i
                                        }
                                        return 0
                                    }
                                    onActivated: studio.setPref("analyze_captions_language", currentValue)
                                }
                                Txt {
                                    width: parent.width
                                    wrapMode: Text.WordWrap
                                    elide: Text.ElideNone
                                    font.pixelSize: Theme.tinySize
                                    color: Theme.text3
                                    text: qsTr("Find automatically works for most videos. Choose the language if the captions come out in the wrong one.")
                                }
                            }
                        }
                    }

                    // Waiting for another video
                    Column {
                        visible: analyzeScreen.phase === "waiting"
                        width: parent.width
                        spacing: 16
                        Caps { text: qsTr("Waiting"); color: Theme.text2 }
                        Txt {
                            width: parent.width
                            wrapMode: Text.WordWrap
                            elide: Text.ElideNone
                            color: Theme.text2
                            text: qsTr("Another video is analyzed first: %1. This one starts after it.").arg(analyzeScreen.job.waitingFor || "")
                        }
                        QuietButton { text: qsTr("Cancel"); iconName: "close"; onClicked: workspace.cancelAnalysis() }
                    }

                    // Running
                    Column {
                        visible: analyzeScreen.phase === "running"
                        width: parent.width
                        spacing: 16
                        Caps { text: qsTr("Analyzing"); color: Theme.text2 }
                        ProgressLine {
                            width: parent.width
                            barHeight: 8
                            name: qsTr("Finding faces")
                            progress: analyzeScreen.job.progress || 0
                        }
                        Txt {
                            text: Math.floor((analyzeScreen.job.progress || 0) * 100) + qsTr("%")
                            numbers: true
                            font.pixelSize: Theme.px(72)
                            font.bold: true
                            Accessible.role: Accessible.ProgressBar
                            Accessible.name: qsTr("Analysis progress")
                        }
                        Txt { text: analyzeScreen.timeLeft(analyzeScreen.job.secondsLeft); numbers: true; color: Theme.text2 }
                        Txt { text: qsTr("Faces found so far: %1").arg(analyzeScreen.job.faces || 0); numbers: true; color: Theme.text }
                        // "Also make captions": heard at the same time
                        Txt {
                            objectName: "captionsAlongside"
                            visible: captionsCtl.jobProgress >= 0
                            text: qsTr("Captions at the same time: %1%").arg(Math.floor(Math.max(0, captionsCtl.jobProgress) * 100))
                            numbers: true
                            color: Theme.text2
                        }
                        Txt {
                            width: parent.width
                            wrapMode: Text.WordWrap
                            elide: Text.ElideNone
                            font.pixelSize: Theme.tinySize
                            color: Theme.text3
                            text: qsTr("You can go to Home or open other files: the analysis goes on.")
                        }
                        Row {
                            spacing: 12
                            QuietButton { text: qsTr("Cancel"); iconName: "close"; onClicked: workspace.cancelAnalysis() }
                            QuietButton {
                                visible: analyzeScreen.job.auto === true
                                outlined: false
                                compact: true
                                text: qsTr("Change settings")
                                onClicked: { workspace.cancelAnalysis(); analyzeScreen.moreOptions = true }
                                anchors.verticalCenter: parent.verticalCenter
                            }
                        }
                    }
                }
            }
        }
    }
}
