import QtQuick
import QtQuick.Controls.Basic
import "../theme"
import "../components"

// TIMELINE (videos): transport, timecode HH:MM:SS:FF and total, ruler, one lane per person (accent where hidden,
// faint where shown, empty where absent), CHECK moments as diamonds, and the playhead (drag it to scrub).
Rectangle {
    id: timeline
    objectName: "timeline"
    color: Theme.chrome
    Rectangle { anchors { left: parent.left; right: parent.right; top: parent.top } height: 1; color: Theme.border }
    Accessible.role: Accessible.Pane
    Accessible.name: qsTr("Timeline")

    // Trim / split (engine/edit.py): the track shows the EDITED video (removed parts closed up). Frames given to
    // xOf / taken from frameAt are SOURCE frames (as everywhere else); tStart, span and total are edited frames.
    readonly property var keep: workspace.keepRanges            // [] = the whole video, not split
    readonly property int sourceTotal: Math.max(1, workspace.frameCount)
    readonly property int total: keep.length ? Math.max(1, workspace.editTotal) : sourceTotal
    function toEdit(f) {
        if (!keep.length) return f
        let acc = 0
        for (const k of keep) {
            if (f < k[0]) return acc
            if (f < k[1]) return acc + (f - k[0])
            acc += k[1] - k[0]
        }
        return acc
    }
    function toSrc(e) {
        if (!keep.length) return e
        let acc = 0
        for (const k of keep) {
            if (e < acc + (k[1] - k[0])) return k[0] + Math.max(0, e - acc)
            acc += k[1] - k[0]
        }
        return keep[keep.length - 1][1] - 1
    }
    readonly property real fps: workspace.fps
    readonly property int labelWidth: 132
    readonly property real trackX: labelWidth
    readonly property real trackW: Math.max(10, width - labelWidth - 18)
    // The part of the video on the track: zoom 1 = the whole video. tStart = the first frame shown (left edge).
    property real tZoom: 1
    property real tStart: 0
    readonly property real span: Math.max(1, total - 1) / tZoom                  // frames across the track
    readonly property real maxZoom: Math.max(1, (total - 1) / Math.max(10, fps))  // at most: one second across
    function xOfE(e) { return trackX + ((e - tStart) / span) * trackW }   // an EDITED frame's place
    function xOf(frame) { return xOfE(toEdit(frame)) }                   // a SOURCE frame's place
    function frameAt(x) { return Math.round(toSrc(Math.round(Math.max(0, Math.min(total - 1, tStart + (x - trackX) / trackW * span))))) }
    function exactFrameAt(x) { return tStart + (x - trackX) / trackW * span }   // (edited frames: zoom and scroll)
    // What is outside the part shown is cut off at the track's ends (never over the lane names)
    function inTrack(x) { return x >= trackX - 0.5 && x <= trackX + trackW + 0.5 }
    function spanX(a) { return Math.max(trackX, xOf(a)) }
    function spanW(a, b) { return Math.min(trackX + trackW, xOf(b)) - Math.max(trackX, xOf(a)) }
    function setStart(f) { tStart = Math.max(0, Math.min(Math.max(1, total - 1) - span, f)) }
    function zoomTimeAround(k, x) {
        const f = exactFrameAt(x)
        tZoom = Math.max(1, Math.min(maxZoom, tZoom * k))
        setStart(f - (x - trackX) / trackW * span)
    }
    function scrollTime(dx) { setStart(tStart - dx / trackW * span) }   // the lanes follow the fingers
    onTotalChanged: { tZoom = 1; tStart = 0 }                            // another video: the whole of it
    // Playing past the right end of a zoomed track: the next part comes on (the playhead stays in view)
    Connections {
        target: workspace
        function onVideoChanged() {   // (frameIndex's signal)
            if (timeline.tZoom <= 1) return
            const x = timeline.xOf(workspace.frameIndex)
            if (x > timeline.trackX + timeline.trackW || x < timeline.trackX) timeline.setStart(timeline.toEdit(workspace.frameIndex) - timeline.span * 0.1)
        }
    }
    function tc(frame) {
        const f = Math.max(0, frame)
        const per = Math.max(1, Math.round(fps))
        const secs = Math.floor(f / per)
        const pad = (n) => (n < 10 ? "0" : "") + n
        return pad(Math.floor(secs / 3600)) + ":" + pad(Math.floor(secs / 60) % 60) + ":" + pad(secs % 60) + ":" + pad(f % per)
    }

    // ---------- transport ----------
    Item {
        id: transport
        anchors { left: parent.left; right: parent.right; top: parent.top; topMargin: 1 }
        height: 52
        Row {
            id: controls
            x: 12
            anchors.verticalCenter: parent.verticalCenter
            spacing: 4
            IconButton { iconName: "stepBack"; tip: qsTr("One frame back"); keys: "←"; autoRepeat: true; onClicked: workspace.step(-1) }
            IconButton {
                iconName: workspace.playing ? "pause" : "play"
                tip: workspace.playing ? qsTr("Pause") : qsTr("Play")
                keys: qsTr("Space")
                box: 36
                iconSize: 20
                checked: workspace.playing
                enabled: !workspace.busy
                onClicked: workspace.togglePlay()
            }
            IconButton { iconName: "stepForward"; tip: qsTr("One frame forward"); keys: "→"; autoRepeat: true; onClicked: workspace.step(1) }
            Item { width: 14; height: 1 }
            Txt {
                text: timeline.tc(Math.round(timeline.toEdit(workspace.frameIndex)))   // (the edited video's time)
                numbers: true
                font.pixelSize: Theme.px(22)
                font.bold: true
                anchors.verticalCenter: parent.verticalCenter
                Accessible.name: qsTr("Time ") + text
            }
            Txt {
                text: qsTr("  /  ") + timeline.tc(timeline.total - 1)
                numbers: true
                font.pixelSize: Theme.px(14)
                color: Theme.text3
                anchors.verticalCenter: parent.verticalCenter
            }
            Item { width: 14; height: 1 }
            Rectangle {
                visible: workspace.rate !== 0 && Math.abs(workspace.rate) !== 1
                anchors.verticalCenter: parent.verticalCenter
                width: rateText.implicitWidth + 14; height: 20; radius: 10
                color: Theme.fg(0.1)
                Txt { id: rateText; anchors.centerIn: parent; text: (workspace.rate < 0 ? "◀ " : "▶ ") + Math.abs(workspace.rate) + "×"; numbers: true; font.pixelSize: Theme.px(11) }
            }
            Item { width: 6; height: 1 }
            // The speed Space plays at (the pitch stays natural)
            QuietButton {
                objectName: "speedButton"
                text: (workspace.playSpeed === 1 ? "1" : workspace.playSpeed) + "×"
                compact: true
                outlined: false
                tip: qsTr("Playback speed")
                anchors.verticalCenter: parent.verticalCenter
                onClicked: speedMenu.popup()
                Accessible.name: qsTr("Playback speed ") + workspace.playSpeed + "×"
                AppMenu {
                    id: speedMenu
                    Repeater {
                        model: [0.25, 0.5, 1, 1.5, 2]
                        delegate: AppMenuItem {
                            required property real modelData
                            text: modelData + "×"
                            checkable: true
                            checked: workspace.playSpeed === modelData
                            onTriggered: {
                                workspace.setSpeed(modelData)
                                checked = Qt.binding(() => workspace.playSpeed === modelData)   // (a click toggles the tick: put the binding back)
                            }
                        }
                    }
                }
            }
            // Loop between the marks (I, O)
            IconButton {
                objectName: "loopButton"
                iconName: "loop"
                tip: workspace.markIn >= 0 && workspace.markOut > workspace.markIn ? qsTr("Loop between the marks") : qsTr("Set marks with I and O to loop")
                keys: qsTr("Ctrl L")
                checked: workspace.looping
                enabled: workspace.markIn >= 0 && workspace.markOut > workspace.markIn
                anchors.verticalCenter: parent.verticalCenter
                onClicked: workspace.toggleLoop()
            }
            // Sound: on / off (M) and the volume (this session only)
            IconButton {
                objectName: "muteButton"
                iconName: workspace.muted || workspace.volume === 0 ? "soundOff" : "sound"
                tip: workspace.muted ? qsTr("Sound on") : qsTr("Sound off")
                keys: "M"
                checked: workspace.muted
                anchors.verticalCenter: parent.verticalCenter
                onClicked: workspace.toggleMute()
                Accessible.name: workspace.muted ? qsTr("Sound on") : qsTr("Sound off")
            }
            AppSlider {
                objectName: "volumeSlider"
                implicitWidth: 96          // a short slider on purpose: the transport row is narrow
                width: implicitWidth
                anchors.verticalCenter: parent.verticalCenter
                from: 0
                to: 1
                value: workspace.muted ? 0 : workspace.volume
                onMoved: workspace.setVolume(value)
                Accessible.name: qsTr("Volume")
            }
            // While playing on a computer that can't keep up: smaller pictures (full quality again when paused)
            Rectangle {
                visible: workspace.playing && workspace.playQuality < 1
                anchors.verticalCenter: parent.verticalCenter
                width: qualityText.implicitWidth + 16; height: 20; radius: 10
                color: Theme.fg(0.1)
                Txt {
                    id: qualityText
                    anchors.centerIn: parent
                    text: workspace.playQuality >= 0.5 ? qsTr("Preview: half quality") : qsTr("Preview: quarter quality")
                    font.pixelSize: Theme.px(11)
                }
            }
        }
        Row {
            anchors.right: parent.right
            anchors.rightMargin: 16
            anchors.verticalCenter: parent.verticalCenter
            spacing: 12
            Txt {
                visible: studio.dev() && workspace.playing
                text: workspace.playFps.toFixed(0) + qsTr(" fps")
                numbers: true
                font.pixelSize: Theme.tinySize
                color: Theme.text3
                anchors.verticalCenter: parent.verticalCenter
            }
            Txt {
                // Only when there is room beside the transport (narrow windows, 150-200% scaling); the same keys are
                // in the shortcut sheet (Ctrl /)
                visible: transport.width - controls.width - 48 > implicitWidth
                text: qsTr("Space play   ·   J K L shuttle   ·   ← → one frame   ·   H hold to reveal")
                font.pixelSize: Theme.tinySize
                color: Theme.text3
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }

    // ---------- ruler, lanes, playhead ----------
    Item {
        id: body
        anchors { left: parent.left; right: parent.right; top: transport.bottom; bottom: parent.bottom; bottomMargin: 8 }

        // The ruler
        Item {
            id: ruler
            width: parent.width
            height: 26
            Rectangle { x: timeline.trackX; width: timeline.trackW; height: 1; y: parent.height - 1; color: Theme.border }
            // The marks (I, O): the part between them, and a flag at each one
            Rectangle {
                readonly property int a: workspace.markIn
                readonly property int b: workspace.markOut
                visible: a >= 0 && b > a && timeline.spanW(a, b + 1) > 0
                x: timeline.spanX(a)
                width: Math.max(2, timeline.spanW(a, b + 1))
                y: parent.height - 6
                height: 5
                radius: 2
                color: workspace.looping ? Theme.accent : Theme.fg(0.35)
            }
            Repeater {
                model: [workspace.markIn, workspace.markOut]
                delegate: Rectangle {
                    required property int modelData
                    required property int index
                    visible: modelData >= 0 && timeline.inTrack(timeline.xOf(modelData + index))
                    x: timeline.xOf(modelData + index) - 1
                    y: 2
                    width: 2
                    height: parent.height - 2
                    color: Theme.ink
                }
            }
            Repeater {
                model: {   // the seconds marked, over the part of the video shown
                    const per = Math.max(1, timeline.fps)
                    const secs = (timeline.tZoom <= 1 ? timeline.total : timeline.span) / per   // (the whole video: as before)
                    const from = timeline.tStart / per
                    const choices = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600]
                    let every = choices.find(c => secs / c <= Math.max(2, timeline.trackW / 90)) || 600
                    const out = []
                    for (let t = Math.ceil(from / every) * every; t <= from + secs; t += every)
                        if ((t - from) / secs < 0.97 || t === 0) out.push(t)
                    return out
                }
                delegate: Item {
                    required property var modelData
                    visible: timeline.inTrack(x)
                    x: timeline.xOfE(modelData * Math.max(1, timeline.fps))   // (the edited video's seconds; fps 0 = not known yet)
                    height: ruler.height
                    Rectangle { width: 1; height: 7; y: parent.height - 7; color: Theme.borderStrong }
                    Txt {
                        x: 4
                        y: 2
                        text: Math.floor(modelData / 60) + qsTr(":") + ((modelData % 60) < 10 ? qsTr("0") : "") + (modelData % 60)
                        numbers: true
                        font.pixelSize: Theme.px(10)
                        color: Theme.text3
                    }
                }
            }
            MouseArea {
                x: timeline.trackX - 8
                width: timeline.trackW + 16
                height: parent.height
                cursorShape: Qt.SizeHorCursor
                preventStealing: true
                onPressed: (m) => workspace.seek(timeline.frameAt(m.x + x), true)
                onPositionChanged: (m) => { if (pressed) workspace.seek(timeline.frameAt(m.x + x), true) }
                onReleased: workspace.endSeek()
            }
        }

        // The lanes, one per person
        Flickable {
            id: lanes
            anchors { left: parent.left; right: parent.right; top: ruler.bottom; topMargin: 8; bottom: parent.bottom }
            contentHeight: laneCol.height
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            Column {
                id: laneCol
                width: lanes.width
                spacing: 4
                VideoLane { }
                SoundLane { }
                CaptionsLane { tl: timeline }
                Repeater {
                    model: workspace.lanes
                    delegate: Item {
                        id: lane
                        required property var modelData
                        width: laneCol.width
                        height: 24
                        Accessible.role: Accessible.ListItem
                        Accessible.name: lane.modelData.label + qsTr(": ") + lane.modelData.segments.filter(s => s.hidden).length + qsTr(" redacted stretches")
                        Txt {
                            x: 14
                            width: timeline.labelWidth - 24
                            anchors.verticalCenter: parent.verticalCenter
                            text: lane.modelData.label
                            font.pixelSize: Theme.smallSize
                            color: Theme.text2
                        }
                        Rectangle { x: timeline.trackX; width: timeline.trackW; height: parent.height; radius: 3; color: Theme.fg(0.025) }
                        Repeater {
                            model: lane.modelData.segments
                            delegate: Rectangle {
                                required property var modelData
                                visible: timeline.spanW(modelData.a, modelData.b + 1) > 0
                                x: timeline.spanX(modelData.a)
                                width: Math.max(2, timeline.spanW(modelData.a, modelData.b + 1))
                                y: 3
                                height: lane.height - 6
                                radius: 2
                                color: modelData.hidden ? Theme.accent : Theme.fg(0.16)
                            }
                        }
                        Repeater {
                            model: workspace.checks.filter(c => c.id === lane.modelData.id)
                            delegate: Diamond {
                                required property var modelData
                                visible: timeline.inTrack(timeline.xOf(modelData.frame))
                                x: timeline.xOf(modelData.frame) - 6
                                anchors.verticalCenter: parent.verticalCenter
                                frame: modelData.frame
                                tipText: (modelData.reason === "unsure" ? qsTr("Check: not sure this is a face") : qsTr("Check: followed, not seen")) + "  ·  " + timeline.tc(modelData.frame)
                            }
                        }
                    }
                }
                // The areas drawn by hand: one lane each, from its start to its end. Drag an end to change it;
                // click the lane to select the area. Diamonds: where following it was unsure.
                Repeater {
                    model: workspace.areaList.length
                    delegate: Item {
                        id: areaLane
                        required property int index
                        readonly property var area: workspace.areaList[index] || ({"id": -1, "label": "", "follow": false, "start": 0, "end": 0, "unsure": []})
                        readonly property bool chosen: workspace.selectedArea === area.id
                        width: laneCol.width
                        height: 24
                        Accessible.role: Accessible.ListItem
                        Accessible.name: area.label + qsTr(": from ") + timeline.tc(area.start) + qsTr(" to ") + timeline.tc(area.end)
                        Txt {
                            x: 14
                            width: timeline.labelWidth - 24
                            anchors.verticalCenter: parent.verticalCenter
                            text: areaLane.area.label + (areaLane.area.follow ? qsTr("  ·  follows") : "")
                            font.pixelSize: Theme.smallSize
                            color: areaLane.chosen ? Theme.text : Theme.text2
                        }
                        Rectangle { x: timeline.trackX; width: timeline.trackW; height: parent.height; radius: 3; color: Theme.fg(0.025) }
                        Rectangle {
                            id: spanBar
                            visible: timeline.spanW(areaLane.area.start, areaLane.area.end + 1) > 0
                            x: timeline.spanX(areaLane.area.start)
                            width: Math.max(4, timeline.spanW(areaLane.area.start, areaLane.area.end + 1))
                            y: 3
                            height: areaLane.height - 6
                            radius: 2
                            color: Theme.accent
                            border.width: areaLane.chosen ? 1 : 0
                            border.color: Theme.ink
                            MouseArea {
                                anchors.fill: parent
                                anchors.leftMargin: 8
                                anchors.rightMargin: 8
                                anchors.topMargin: -3       // the lane's whole height (24 px)
                                anchors.bottomMargin: -3
                                cursorShape: Qt.PointingHandCursor
                                onClicked: workspace.selectedArea = areaLane.area.id
                            }
                            // its two ends
                            Repeater {
                                model: ["start", "end"]
                                delegate: MouseArea {
                                    required property string modelData
                                    // only when that end is in the part shown (a cut-off end is not the area's end)
                                    visible: timeline.tZoom <= 1 || timeline.inTrack(timeline.xOf(modelData === "start" ? areaLane.area.start : areaLane.area.end + 1))
                                    width: 24                // grabbed over 24 x 24, centred on the end
                                    height: areaLane.height
                                    y: -3
                                    // (centred on the end, but kept inside the lane at the timeline's edges)
                                    x: modelData === "start" ? Math.max(-12, timeline.trackX - spanBar.x - 12)
                                                             : Math.min(parent.width - 12, laneCol.width - spanBar.x - 24)
                                    cursorShape: Qt.SizeHorCursor
                                    preventStealing: true
                                    onPositionChanged: (m) => {
                                        if (!pressed) return
                                        const f = timeline.frameAt(mapToItem(body, m.x, 0).x)
                                        if (modelData === "start") workspace.setAreaTime(areaLane.area.id, Math.min(f, areaLane.area.end), areaLane.area.end)
                                        else workspace.setAreaTime(areaLane.area.id, areaLane.area.start, Math.max(f, areaLane.area.start))
                                    }
                                    onReleased: workspace.commitArea(areaLane.area.id, qsTr("time"))
                                    Accessible.role: Accessible.Slider
                                    Accessible.name: modelData === "start" ? qsTr("Start of ") + areaLane.area.label : qsTr("End of ") + areaLane.area.label
                                }
                            }
                        }
                        Repeater {
                            model: areaLane.area.unsure || []
                            delegate: Diamond {
                                required property int modelData
                                visible: timeline.inTrack(timeline.xOf(modelData))
                                x: timeline.xOf(modelData) - 6
                                anchors.verticalCenter: parent.verticalCenter
                                frame: modelData
                                tipText: qsTr("Check: following was unsure here") + "  ·  " + timeline.tc(modelData)
                            }
                        }
                    }
                }
            }
        }

        // Before the analysis
        Column {
            visible: !workspace.analyzed
            y: lanes.y + Math.min(laneCol.height, lanes.height) + 12
            x: timeline.trackX
            width: timeline.trackW
            spacing: 12
            Txt {
                text: workspace.analysisStale ? qsTr("Detection settings changed. Analyze again to see each person here.")
                    : qsTr("Analyze the video to find and follow the faces. Each person gets a lane here.")
                color: Theme.text3
                font.pixelSize: Theme.smallSize
                width: parent.width
                wrapMode: Text.WordWrap
                elide: Text.ElideNone
            }
            QuietButton {
                text: workspace.analysisStale ? qsTr("Analyze again") : qsTr("Analyze video")
                iconName: "face"
                enabled: !workspace.busy && workspace.loaded
                onClicked: Window.window.runCommand("analyze")  // confirmed first: face choices start over
            }
        }

        // The playhead: an white line with a accent head; drag it to scrub
        Item {
            id: playhead
            visible: timeline.inTrack(timeline.xOf(workspace.frameIndex))
            x: timeline.xOf(workspace.frameIndex) - 7
            y: 0
            width: 14
            height: body.height
            Rectangle { x: 6.25; y: 10; width: 1.5; height: parent.height - 10; color: Theme.ink }
            Rectangle {
                x: 1; y: 0
                width: 12; height: 14
                radius: 2
                color: Theme.accent
                border.width: headArea.containsMouse || headArea.pressed ? 1.5 : 0
                border.color: Theme.ink
            }
            MouseArea {
                id: headArea
                // its head and the ruler: 24 px wide; the line over the lanes lets their clicks through
                x: -5
                y: -4
                width: parent.width + 10
                height: ruler.height + 4
                hoverEnabled: true
                cursorShape: Qt.SizeHorCursor
                preventStealing: true
                onPositionChanged: (m) => { if (pressed) workspace.seek(timeline.frameAt(mapToItem(body, m.x, m.y).x), true) }
                onReleased: workspace.endSeek()
            }
        }
    }

    // ---------- moving through time: trackpad, Shift + wheel, pinch ----------
    // A sideways two-finger swipe (or Shift + wheel) moves the part of the video shown; a pinch (Ctrl + wheel on a
    // Windows trackpad) zooms it around the fingers. A plain mouse wheel keeps scrolling the lanes up and down.
    property int prefRev: 0
    Connections { target: studio; function onPrefsChanged() { timeline.prefRev++ } }
    readonly property real swipeSign: { prefRev; return studio.pref("pan_invert") === true ? -1 : 1 }   // Settings > Navigation
    // The VIDEO lane (trim / split): each kept part a block; click to select it (Shift Delete removes it), drag
    // its ends to trim it. A thin gap marks a split. One History step per drag.
    component VideoLane: Item {
        id: vlane
        objectName: "videoLane"
        width: laneCol.width
        height: 40
        // The small pictures along the lane (redacted, made by workspace.requestTimelineThumbs): one every thumbW
        // pixels over the part of the video shown; asked for again when the view or the edit changes
        readonly property real thumbW: Math.round((height - 4) * Math.max(0.5, workspace.frameAspect || 16 / 9))
        readonly property int thumbCount: Math.max(1, Math.ceil(timeline.trackW / thumbW))
        function wanted() {
            const out = []
            for (let j = 0; j < thumbCount; j++)
                out.push(Math.round(timeline.toSrc(Math.min(timeline.total - 1, timeline.tStart + (j + 0.5) * thumbW / timeline.trackW * timeline.span))))
            return out
        }
        // Only while the Timeline is on screen (Simple mode hides it: no pictures made for nothing)
        readonly property bool shown: timeline.visible && vlane.visible
        Timer { id: askLater; interval: 150; onTriggered: if (vlane.shown) workspace.requestTimelineThumbs(vlane.wanted(), vlane.height - 4) }
        function ask() { if (vlane.shown) askLater.restart() }
        Connections { target: timeline; function onTStartChanged() { vlane.ask() } function onTZoomChanged() { vlane.ask() }
                      function onKeepChanged() { vlane.ask() } function onTrackWChanged() { vlane.ask() }
                      function onVisibleChanged() { vlane.ask() } }
        Connections { target: workspace; function onLanesChanged() { vlane.ask() } function onSettingsChanged() { vlane.ask() }
                      function onAreasChanged() { vlane.ask() } function onDocChanged() { vlane.ask() } }
        Component.onCompleted: ask()
        readonly property var parts: timeline.keep.length ? timeline.keep : [[0, timeline.sourceTotal]]
        Accessible.role: Accessible.List
        Accessible.name: qsTr("Video: ") + parts.length + (parts.length === 1 ? qsTr(" part") : qsTr(" parts"))
        Txt {
            x: 14
            width: timeline.labelWidth - 24
            anchors.verticalCenter: parent.verticalCenter
            text: qsTr("Video")
            font.pixelSize: Theme.smallSize
            font.bold: true
            color: Theme.text2
        }
        Rectangle { x: timeline.trackX; width: timeline.trackW; height: parent.height; radius: 3; color: Theme.fg(0.025) }
        Item {
            x: timeline.trackX
            width: timeline.trackW
            height: parent.height
            clip: true
            Row {
                y: 2
                Repeater {
                    model: workspace.timelineThumbs
                    delegate: Image {
                        required property var modelData
                        width: vlane.thumbW
                        height: vlane.height - 4
                        source: modelData.url
                        fillMode: Image.PreserveAspectCrop
                        cache: false
                        asynchronous: true
                        opacity: 0.55
                    }
                }
            }
            Repeater {
                model: vlane.parts.length
                delegate: Item {
                    id: part
                    required property int index
                    readonly property var range: vlane.parts[index] || [0, 1]
                    readonly property real x0: timeline.xOf(range[0]) - timeline.trackX
                    readonly property real x1: timeline.xOf(range[1] - 1) - timeline.trackX   // (its last frame: the track's end)
                    readonly property bool chosen: workspace.selectedSegment === index
                    x: x0
                    width: Math.max(2, x1 - x0)
                    height: parent.height
                    Rectangle {
                        anchors.fill: parent
                        anchors.leftMargin: part.index > 0 ? 1 : 0   // (a thin gap where it was split)
                        radius: 3
                        color: part.chosen ? Theme.fg(0.16) : "transparent"
                        border.width: part.chosen ? 2 : 1
                        border.color: part.chosen ? Theme.ink : Theme.fg(0.35)
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: workspace.selectSegment(part.chosen ? -1 : part.index)
                        Accessible.role: Accessible.Button
                        Accessible.name: qsTr("Part ") + (part.index + 1) + (part.chosen ? qsTr(", selected") : "")
                    }
                    // The ends: drag to trim (a 24 px grab area over a 3 px handle)
                    Repeater {
                        model: ["start", "end"]
                        delegate: MouseArea {
                            id: edge
                            required property string modelData
                            objectName: "partEdge"
                            // (inside the track at its ends: never over the lane names or past the window)
                            x: modelData === "start" ? Math.max(-12, -part.x) : Math.min(part.width - 12, timeline.trackW - part.x - 24)
                            width: 24
                            height: part.height
                            cursorShape: Qt.SizeHorCursor
                            preventStealing: true
                            hoverEnabled: true
                            Rectangle {
                                anchors.horizontalCenter: parent.horizontalCenter
                                width: 3
                                height: parent.height - 6
                                anchors.verticalCenter: parent.verticalCenter
                                radius: 1.5
                                color: edge.containsMouse || edge.pressed ? Theme.ink : Theme.fg(0.45)
                            }
                            function at(m) { return timeline.frameAt(edge.mapToItem(timeline, m.x, 0).x) }
                            onPositionChanged: (m) => { if (pressed) workspace.setSegmentEdge(part.index, modelData, at(m), false) }
                            onReleased: (m) => workspace.setSegmentEdge(part.index, modelData, at(m), true)
                            Accessible.role: Accessible.Slider
                            Accessible.name: (modelData === "start" ? qsTr("Start of part ") : qsTr("End of part ")) + (part.index + 1)
                        }
                    }
                }
            }
        }
    }

    // The SOUND lane: how loud the sound is along the (edited) video, zoomed and scrolled with the lanes
    component SoundLane: Item {
        id: slane
        objectName: "soundLane"
        width: laneCol.width
        height: 28
        visible: workspace.waveform.length > 0
        Accessible.role: Accessible.Graphic
        Accessible.name: qsTr("Sound")
        Txt {
            x: 14
            width: timeline.labelWidth - 24
            anchors.verticalCenter: parent.verticalCenter
            text: qsTr("Sound")
            font.pixelSize: Theme.smallSize
            color: Theme.text2
        }
        Rectangle { x: timeline.trackX; width: timeline.trackW; height: parent.height; radius: 3; color: Theme.fg(0.025) }
        Canvas {
            id: wave
            x: timeline.trackX
            width: timeline.trackW
            height: parent.height
            onPaint: {
                const c = getContext("2d")
                c.reset()
                const w = workspace.waveform
                if (!w.length || width <= 0) return
                const rate = workspace.waveRate, fps = Math.max(1, timeline.fps), mid = height / 2
                c.fillStyle = Theme.fg(0.45)
                for (let px = 0; px < width; px += 2) {
                    const a = timeline.toSrc(timeline.tStart + px / width * timeline.span)
                    const b = timeline.toSrc(timeline.tStart + (px + 2) / width * timeline.span)
                    const i0 = Math.max(0, Math.floor(a / fps * rate)), i1 = Math.max(i0 + 1, Math.floor(b / fps * rate))
                    let peak = 0
                    for (let i = i0; i < i1 && i < w.length; i++) peak = Math.max(peak, w[i])
                    const h = Math.max(1, peak * (height - 4))
                    c.fillRect(px, mid - h / 2, 1.5, h)
                }
            }
            Connections { target: timeline; function onTStartChanged() { wave.requestPaint() } function onTZoomChanged() { wave.requestPaint() }
                          function onKeepChanged() { wave.requestPaint() } }
            // The colours come from the palette: a Light / Dark switch must draw the wave again
            Connections { target: Theme; function onDarkChanged() { wave.requestPaint() } function onPalChanged() { wave.requestPaint() } }
            Connections { target: workspace; function onWaveformChanged() { wave.requestPaint() } }
            onWidthChanged: requestPaint()
        }
    }

    component TimeGestures: Item {
        id: gest
        function trackX(w) { return gest.mapToItem(timeline, w.x, w.y).x }
        WheelHandler {   // sideways swipes
            acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
            target: null
            orientation: Qt.Horizontal
            acceptedModifiers: Qt.NoModifier
            onWheel: (w) => timeline.scrollTime(timeline.swipeSign * (w.pixelDelta.x !== 0 ? w.pixelDelta.x : w.angleDelta.x * 0.5))
        }
        WheelHandler {   // Shift + wheel (Qt may already have turned it sideways)
            acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
            target: null
            acceptedModifiers: Qt.ShiftModifier
            onWheel: (w) => timeline.scrollTime(timeline.swipeSign * (w.angleDelta.x !== 0 ? w.angleDelta.x : w.angleDelta.y) * 0.5)
        }
        WheelHandler {   // Ctrl + wheel, a Windows trackpad's pinch
            acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
            target: null
            acceptedModifiers: Qt.ControlModifier
            onWheel: (w) => timeline.zoomTimeAround(Math.pow(1.0018, w.angleDelta.y !== 0 ? w.angleDelta.y : w.angleDelta.x), gest.trackX(w))
        }
    }
    TimeGestures { parent: body; anchors.fill: parent; z: -1 }
    TimeGestures { parent: lanes; anchors.fill: parent; z: -1 }   // under the lanes, before the list's own scrolling
    PinchHandler {   // touchscreens, macOS trackpads: pinch zooms around the fingers, two fingers sideways move
        target: null
        property real last: 1
        property real lastX
        onActiveChanged: { last = 1; lastX = centroid.position.x }
        onActiveScaleChanged: { timeline.zoomTimeAround(activeScale / last, centroid.position.x); last = activeScale }
        onCentroidChanged: { if (active) { timeline.scrollTime(centroid.position.x - lastX); lastX = centroid.position.x } }
    }

    component Diamond: Item {
        id: dia
        property int frame
        property string tipText
        width: 12
        height: 12
        Rectangle {
            anchors.centerIn: parent
            width: 8; height: 8
            rotation: 45
            color: Theme.ink
            border.width: 1.5
            border.color: Theme.base
            scale: dArea.containsMouse ? 1.3 : 1
            Behavior on scale { NumberAnimation { duration: Motion.fast } }
        }
        MouseArea { id: dArea; anchors.fill: parent; anchors.margins: -6; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: workspace.seek(dia.frame, false) }
        Tip { text: dia.tipText; shown: dArea.containsMouse }
        Accessible.role: Accessible.Button
        Accessible.name: tipText
    }
}
