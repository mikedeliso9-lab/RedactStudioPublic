import QtQuick
import QtQuick.Controls.Basic
import "../theme"
import "../components"

// TRANSCRIPT: make captions, read the full text (the word being spoken is highlighted; click a word to go there;
// search), sensitive words with their reason, and per-word Redact / OK to keep. Then the speech redaction choices
// and what the export makes. Transcripts stay in memory only.
Rectangle {
    id: panel
    color: Theme.chrome
    Accessible.role: Accessible.Pane
    Accessible.name: qsTr("Transcript")
    readonly property var words: captionsCtl.words
    readonly property var opts: captionsCtl.options
    readonly property real now: workspace.frameIndex / Math.max(1, workspace.fps)
    property int selFirst: -1
    property int selLast: -1
    property string query: ""
    readonly property var selWords: selFirst < 0 ? [] : words.slice(selFirst, selLast + 1)
    readonly property bool selRedacted: selWords.length > 0 && selWords.every(w => w.redacted)
    function select(i, extend) {
        if (extend && selFirst >= 0) { selFirst = Math.min(selFirst, i); selLast = Math.max(selLast, i) }
        else { selFirst = i; selLast = i }
        // a flagged word selects its whole flagged run (a name of two words, an address...)
        if (!extend && words[i].reason) {
            let a = i, b = i
            while (a > 0 && words[a - 1].reason === words[i].reason) a--
            while (b < words.length - 1 && words[b + 1].reason === words[i].reason) b++
            selFirst = a; selLast = b
        }
    }
    function goTo(t) { if (t >= 0) workspace.seek(Math.round(t * workspace.fps), false) }
    function make() { captionsCtl.generate(lang.currentValue) }
    function redactSelection() { if (selFirst >= 0) captionsCtl.redact(selFirst, selLast, !selRedacted) }
    // F8 / Shift F8: go to the next word to check and select it, so Ctrl R redacts it
    function nextSensitive(direction, from) {
        // from the selected word when there is one (the playhead is on a frame, a little before the word)
        const t = captionsCtl.nextSensitive(from !== undefined ? from : selFirst >= 0 ? words[selFirst].start : now, direction)
        if (t < 0) return
        const w = words.find(x => Math.abs(x.start - t) < 0.001)
        if (w) select(w.i, false)
        goTo(t)
    }
    // One kind's stretches (voice disguise or silence): the whole video, or some stretches set from the playhead.
    // Each stretch shows its start and end; Start here and End here move one edge to the playhead.
    component RangeEditor: Column {
        id: editor
        required property string kind
        readonly property var ranges: kind === "disguise" ? panel.opts.disguise_ranges : panel.opts.silence_ranges
        readonly property bool parts: ranges !== null && ranges !== undefined
        spacing: 8

        // m:ss.s from whole tenths of a second (no rounding to 60.0)
        function clock(t) {
            const tenths = Math.round(Math.max(0, t) * 10)
            const m = Math.floor(tenths / 600)
            const sec = Math.floor((tenths - m * 600) / 10)
            return m + ":" + (sec < 10 ? "0" : "") + sec + "." + (tenths % 10)
        }

        Txt {
            text: editor.kind === "disguise" ? qsTr("Voice disguise applies to") : qsTr("Silence applies to")
            font.pixelSize: Theme.smallSize
            color: Theme.text2
        }
        Segmented {
            width: parent.width
            name: editor.kind === "disguise" ? qsTr("Voice disguise applies to") : qsTr("Silence applies to")
            options: [qsTr("Whole video"), qsTr("Some stretches")]
            values: ["all", "parts"]
            value: editor.parts ? "parts" : "all"
            onPicked: (v) => captionsCtl.setReach(editor.kind, v)
        }
        Repeater {
            model: editor.parts ? editor.ranges.length : 0
            delegate: Flow {
                id: stretchRow
                required property int index
                readonly property int at: index
                readonly property var bounds: editor.parts && at < editor.ranges.length ? editor.ranges[at] : [0, 0]
                width: editor.width
                spacing: 8
                Txt {
                    numbers: true
                    text: editor.clock(stretchRow.bounds[0]) + " – " + editor.clock(stretchRow.bounds[1])
                    font.pixelSize: Theme.smallSize
                    color: Theme.text
                }
                QuietButton {
                    text: qsTr("Start here")
                    compact: true
                    onClicked: captionsCtl.setStretch(editor.kind, stretchRow.at, panel.now, Math.max(panel.now + 0.5, stretchRow.bounds[1]))
                }
                QuietButton {
                    text: qsTr("End here")
                    compact: true
                    onClicked: captionsCtl.setStretch(editor.kind, stretchRow.at, Math.min(stretchRow.bounds[0], panel.now - 0.5), panel.now)
                }
                IconButton {
                    iconName: "close"
                    tip: qsTr("Remove this stretch")
                    box: 28
                    iconSize: 16
                    enabled: editor.parts && editor.ranges.length > 1  // the last stretch stays
                    onClicked: captionsCtl.removeStretch(editor.kind, stretchRow.at)
                }
            }
        }
        QuietButton {
            visible: editor.parts
            text: qsTr("Add a stretch here")
            compact: true
            onClicked: captionsCtl.addStretch(editor.kind, panel.now, panel.now + 5)
        }
    }

    Connections { target: captionsCtl; function onChanged() { if (panel.selLast >= panel.words.length) { panel.selFirst = -1; panel.selLast = -1 } } }

    Flickable {
        id: scroll
        anchors.fill: parent
        contentHeight: col.height + 32
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: AppScrollBar {}
        clip: true
        Column {
            id: col
            x: 16
            y: 16
            width: scroll.width - 32
            spacing: 20

            // ---------- not installed ----------
            Txt {
                visible: !captionsCtl.available
                width: parent.width
                text: qsTr("Captions need the captions pack. Install it with the RedactStudio installer.")
                wrapMode: Text.WordWrap
                elide: Text.ElideNone
                color: Theme.text2
            }

            // ---------- make captions ----------
            Column {
                visible: captionsCtl.available
                width: parent.width
                spacing: 12
                Caps { text: qsTr("Captions"); color: Theme.text2 }
                AppCombo {
                    id: lang
                    objectName: "languageCombo"
                    width: parent.width
                    model: captionsCtl.languages
                    textRole: "name"
                    valueRole: "code"
                    Accessible.name: qsTr("Language")
                }
                QuietButton {
                    text: captionsCtl.hasCaptions ? qsTr("Make again") : qsTr("Make captions")
                    iconName: "file"
                    enabled: workspace.loaded && !workspace.busy
                    tip: qsTr("Listens to the whole video on this computer")
                    onClicked: panel.make()
                }
                Txt {
                    width: parent.width
                    visible: !captionsCtl.hasCaptions
                    text: qsTr("The app listens to the video on this computer and writes every word with its time. Nothing is uploaded. Long videos take a while; you can stop it.")
                    wrapMode: Text.WordWrap
                    elide: Text.ElideNone
                    font.pixelSize: Theme.smallSize
                    color: Theme.text3
                }
                AppSwitch {
                    width: parent.width
                    visible: captionsCtl.hasCaptions
                    text: qsTr("Show captions on the video")
                    checked: captionsCtl.shown
                    onToggled: captionsCtl.setShown(checked)
                }
                Txt {
                    visible: captionsCtl.hasCaptions && captionsCtl.language !== "" && captionsCtl.language !== "English"
                    width: parent.width
                    text: qsTr("Names, places and dates are found in English only. For this language only patterns are found (phone numbers, e-mail and web addresses, street addresses, number plates, ID numbers, handles).")
                    wrapMode: Text.WordWrap
                    elide: Text.ElideNone
                    font.pixelSize: Theme.tinySize
                    color: Theme.text3
                }
            }

            // ---------- the transcript ----------
            Column {
                visible: captionsCtl.hasCaptions
                width: parent.width
                spacing: 12
                Item {
                    width: parent.width
                    height: 24
                    Caps { text: qsTr("Transcript"); color: Theme.text2; anchors.verticalCenter: parent.verticalCenter }
                    Txt {
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        text: captionsCtl.unresolved > 0 ? captionsCtl.unresolved + qsTr(" to check") : qsTr("All checked")
                        font.pixelSize: Theme.tinySize
                        color: captionsCtl.unresolved > 0 ? Theme.text : Theme.text3
                    }
                }
                Row {
                    spacing: 8
                    TextField {
                        id: searchField
                        width: col.width - 2 * 32 - 16
                        height: Math.max(28, Theme.px(28))
                        // (a narrow panel or big text: the short word, so the hint is never cut)
                        FontMetrics { id: hintFont; font: searchField.font }
                        placeholderText: hintFont.advanceWidth(qsTr("Search the transcript")) + 24 <= width ? qsTr("Search the transcript") : qsTr("Search")
                        color: Theme.text
                        placeholderTextColor: Theme.text3
                        font.family: Theme.font
                        font.pixelSize: Theme.smallSize
                        background: Rectangle { color: Theme.field; radius: Theme.radius; border.width: 1; border.color: searchField.activeFocus ? Theme.borderStrong : Theme.border }
                        Accessible.name: qsTr("Search the transcript")
                        onTextChanged: panel.query = text.toLowerCase()
                        onAccepted: {
                            const hit = panel.words.find(w => w.start > panel.now + 0.05 && w.text.toLowerCase().indexOf(panel.query) >= 0)
                                     || panel.words.find(w => w.text.toLowerCase().indexOf(panel.query) >= 0)
                            if (hit) { panel.select(hit.i, false); panel.goTo(hit.start) }
                        }
                    }
                    IconButton { iconName: "chevronLeft"; tip: qsTr("Previous word to check"); keys: "Shift F8"; box: 28; iconSize: 16
                        onClicked: panel.nextSensitive(-1) }
                    IconButton { iconName: "chevronRight"; tip: qsTr("Next word to check"); keys: "F8"; box: 28; iconSize: 16
                        onClicked: panel.nextSensitive(1) }
                }
                // The words: the one being spoken has an white bar; flagged words are tinted accent with their
                // reason; redacted words are a black bar
                Flow {
                    id: wordFlow
                    width: parent.width
                    spacing: 4
                    Repeater {
                        model: panel.words
                        delegate: Rectangle {
                            id: wd
                            required property var modelData
                            readonly property bool speaking: panel.now >= modelData.start && panel.now < modelData.end
                            readonly property bool selected: modelData.i >= panel.selFirst && modelData.i <= panel.selLast
                            readonly property bool found: panel.query.length > 1 && modelData.text.toLowerCase().indexOf(panel.query) >= 0
                            width: Math.max(24, labelText.implicitWidth + 8)   // a short word is still a 24 x 24 target
                            height: Math.max(24, labelText.implicitHeight + 4)
                            radius: 3
                            color: modelData.redacted ? Theme.base
                                 : selected ? Theme.ink
                                 : modelData.reason && !modelData.keep ? Theme.ac(0.22)
                                 : found ? Theme.fg(0.18) : "transparent"
                            border.width: modelData.redacted ? 1 : (speaking ? 1 : 0)
                            border.color: modelData.redacted ? Theme.accent : Theme.ink
                            Accessible.role: Accessible.Button
                            Accessible.name: modelData.text + (modelData.redacted ? qsTr(", redacted") : "")
                                             + (modelData.reason ? qsTr(", ") + modelData.reason : "") + (modelData.keep ? qsTr(", OK to keep") : "")
                            Txt {
                                id: labelText
                                anchors.centerIn: parent
                                text: wd.modelData.text
                                font.pixelSize: Theme.smallSize
                                font.strikeout: wd.modelData.redacted
                                color: wd.selected && !wd.modelData.redacted ? Theme.base : (wd.modelData.redacted ? Theme.text3 : Theme.text)
                            }
                            MouseArea {
                                id: wordArea
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: (m) => { panel.select(wd.modelData.i, m.modifiers & Qt.ShiftModifier); panel.goTo(wd.modelData.start) }
                            }
                            Tip { text: wd.modelData.reason ? qsTr("Sensitive: ") + wd.modelData.reason : ""; shown: wordArea.containsMouse }
                        }
                    }
                }
                // What to do with the selected words
                Column {
                    visible: panel.selFirst >= 0
                    width: parent.width
                    spacing: 8
                    Txt {
                        width: parent.width
                        text: qsTr("Selected: ") + panel.selWords.map(w => w.text).join(" ")
                              + (panel.selWords.length && panel.selWords[0].reason ? "  ·  " + panel.selWords[0].reason : "")
                        wrapMode: Text.WordWrap
                        elide: Text.ElideNone
                        font.pixelSize: Theme.smallSize
                        color: Theme.text2
                    }
                    Flow {
                        width: parent.width
                        spacing: 8
                        QuietButton {
                            text: panel.selRedacted ? qsTr("Show again") : qsTr("Redact")
                            compact: true
                            tip: qsTr("Hidden in the captions, and muted or bleeped in the sound")
                            onClicked: panel.redactSelection()
                        }
                        QuietButton {
                            text: qsTr("Redact everywhere")
                            compact: true
                            tip: qsTr("Every place these words are said")
                            onClicked: captionsCtl.redactAllOf(panel.selFirst, panel.selLast)
                        }
                        QuietButton {
                            text: qsTr("OK to keep")
                            compact: true
                            onClicked: captionsCtl.keep(panel.selFirst, panel.selLast, true)
                        }
                    }
                }
            }

            // ---------- speech redaction ----------
            Column {
                visible: captionsCtl.hasCaptions
                width: parent.width
                spacing: 12
                Caps { text: qsTr("Speech redaction"); color: Theme.text2 }
                Txt { width: parent.width; wrapMode: Text.WordWrap; elide: Text.ElideNone; text: qsTr("Redacted words in captions"); font.pixelSize: Theme.smallSize; color: Theme.text2 }
                Segmented {
                    width: parent.width
                    name: qsTr("Redacted words in captions")
                    options: ["■■■", "[redacted]"]
                    values: ["bar", "word"]
                    value: panel.opts.redact_as
                    onPicked: (v) => captionsCtl.setOption("redact_as", v)
                }
                Txt { width: parent.width; wrapMode: Text.WordWrap; elide: Text.ElideNone; text: qsTr("Redacted words in the sound"); font.pixelSize: Theme.smallSize; color: Theme.text2 }
                Segmented {
                    width: parent.width
                    name: qsTr("Redacted words in the sound")
                    options: [qsTr("Mute"), qsTr("Bleep")]
                    values: ["mute", "bleep"]
                    value: panel.opts.audio_mode
                    onPicked: (v) => captionsCtl.setOption("audio_mode", v)
                }
                AppSwitch {
                    width: parent.width
                    text: qsTr("Voice disguise")
                    checked: panel.opts.disguise
                    onToggled: captionsCtl.setOption("disguise", checked)
                }
                Txt {
                    visible: panel.opts.disguise
                    width: parent.width
                    text: qsTr("Can sometimes be reversed. For a voice that must not be recognised, use silence.")
                    wrapMode: Text.WordWrap
                    elide: Text.ElideNone
                    font.pixelSize: Theme.tinySize
                    font.bold: true
                    color: Theme.text
                }
                OptionSlider { visible: panel.opts.disguise; name: "pitch"; label: qsTr("Pitch (semitones)"); from: -8; to: 8; step: 1 }
                OptionSlider { visible: panel.opts.disguise; name: "formant"; label: qsTr("Voice colour (semitones)"); from: -6; to: 6; step: 1 }
                RangeEditor { kind: "disguise"; visible: panel.opts.disguise; width: parent.width }
                AppSwitch {
                    width: parent.width
                    text: qsTr("Replace the voice with silence")
                    checked: panel.opts.silence
                    onToggled: captionsCtl.setOption("silence", checked)
                }
                Txt {
                    width: parent.width
                    text: qsTr("The captions stay. Silence is the strongest option.")
                    wrapMode: Text.WordWrap
                    elide: Text.ElideNone
                    font.pixelSize: Theme.tinySize
                    color: Theme.text3
                }
                RangeEditor { kind: "silence"; visible: panel.opts.silence; width: parent.width }
            }

            // ---------- what the export makes ----------
            Column {
                visible: captionsCtl.hasCaptions
                width: parent.width
                spacing: 12
                Caps { text: qsTr("Export captions as"); color: Theme.text2 }
                AppSwitch { width: parent.width; text: qsTr("Burned into the video (with the text style)"); checked: panel.opts.burn; onToggled: captionsCtl.setOption("burn", checked) }
                AppSwitch { width: parent.width; text: qsTr("A caption track viewers can switch on"); checked: panel.opts.track; onToggled: captionsCtl.setOption("track", checked) }
                Segmented {
                    visible: panel.opts.track
                    width: parent.width
                    name: qsTr("Video file type")
                    options: ["MP4", "MKV"]
                    values: [".mp4", ".mkv"]
                    value: panel.opts.container
                    onPicked: (v) => captionsCtl.setOption("container", v)
                }
                AppSwitch { width: parent.width; text: qsTr(".srt and .vtt files next to the video"); checked: panel.opts.files; onToggled: captionsCtl.setOption("files", checked) }
                Txt {
                    width: parent.width
                    text: qsTr("Caption tracks and .srt / .vtt files keep the words and times only: no fonts, colours or effects. Only a language tag is added; no other data.")
                    wrapMode: Text.WordWrap
                    elide: Text.ElideNone
                    font.pixelSize: Theme.tinySize
                    color: Theme.text3
                }
            }
        }
    }

    component OptionSlider: Column {
        id: os
        property string name
        property string label
        property real from: 0
        property real to: 1
        property real step: 1
        width: col.width
        spacing: 4
        Item {
            width: parent.width
            height: 24
            Txt { text: os.label; font.pixelSize: Theme.smallSize; color: Theme.text2; anchors.verticalCenter: parent.verticalCenter }
            Txt { anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; text: String(panel.opts[os.name]); numbers: true; font.pixelSize: Theme.smallSize }
        }
        AppSlider {
            width: parent.width
            from: os.from
            to: os.to
            stepSize: os.step
            value: panel.opts[os.name]
            onMoved: captionsCtl.setOption(os.name, value)
            Accessible.name: os.label
        }
    }
}
