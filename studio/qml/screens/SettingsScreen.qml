import QtQuick
import QtQuick.Controls.Basic
import "../theme"
import "../components"

// SETTINGS: the look (light / dark, Advanced), saved file names, screenshots, defaults, where files are saved.
// Sections marked advancedOnly show only when Advanced is on (Settings > Look).
Item {
    id: settingsScreen
    property int rev: 0                  // re-reads settings.json values when they change
    Connections { target: studio; function onPrefsChanged() { settingsScreen.rev++ } function onCaptureChanged() { settingsScreen.rev++ } }
    function pref(key, fallback) { rev; const v = studio.pref(key); return v === undefined || v === null ? fallback : v }

    Flickable {
        objectName: "settingsList"
        id: scroll
        anchors.fill: parent
        contentHeight: col.height + 96
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: AppScrollBar {}
        clip: true

        Column {
            id: col
            x: 56
            y: 44
            width: Math.min(720, scroll.width - 112)
            spacing: 28

            Caps { text: qsTr("Settings"); font.pixelSize: Theme.px(24) }

            // ---------- the look, and the advanced tools ----------
            Block {
                objectName: "lookBlock"
                title: qsTr("Look")
                Label2 { text: qsTr("Appearance") }
                Segmented {
                    objectName: "appearanceChoice"
                    width: parent.width
                    name: qsTr("Appearance")
                    options: [studio.system() === "mac" ? qsTr("Same as macOS") : qsTr("Same as Windows"), qsTr("Light"), qsTr("Dark")]
                    values: ["system", "light", "dark"]
                    value: { settingsScreen.rev; return studio.appearance() }
                    onPicked: (v) => studio.setAppearance(v)
                }
                AppSwitch {
                    objectName: "advancedSwitch"
                    width: parent.width
                    text: qsTr("Show advanced tools")
                    checked: studio.advanced
                    onToggled: studio.setAdvanced(checked)
                }
                Note { text: qsTr("Advanced tools add the timeline, captions, areas, crop, history and more settings. RedactStudio remembers your choice.") }
            }

            // ---------- saved file names ----------
            Block {
                title: qsTr("Saved file names")
                Segmented {
                    width: parent.width
                    name: qsTr("Saved file names")
                    options: [qsTr("Like a phone photo"), qsTr("Random letters"), qsTr("Custom start")]
                    values: ["phone", "random", "custom"]
                    value: settingsScreen.pref("name_style", "phone")
                    onPicked: (v) => studio.setPref("name_style", v)
                }
                Row {
                    visible: settingsScreen.pref("name_style", "phone") === "custom"
                    spacing: 12
                    Txt { text: qsTr("Start"); color: Theme.text2; anchors.verticalCenter: parent.verticalCenter }
                    Rectangle {
                        width: 220; height: 30
                        radius: Theme.radius
                        color: Theme.field
                        border.width: 1
                        border.color: start.activeFocus ? Theme.borderStrong : Theme.border
                        TextInput {
                            id: start
                            anchors.fill: parent
                            anchors.leftMargin: 12
                            verticalAlignment: Text.AlignVCenter
                            color: Theme.text
                            font.family: Theme.font
                            font.pixelSize: Theme.bodySize
                            selectionColor: Theme.accent
                            selectedTextColor: Theme.textOnAccent
                            maximumLength: 16
                            text: settingsScreen.pref("custom_start", "")
                            validator: RegularExpressionValidator { regularExpression: /[A-Za-z0-9_-]{0,16}/ }
                            onTextEdited: studio.setPref("custom_start", studio.cleanStart(text))
                            Accessible.role: Accessible.EditableText
                            Accessible.name: qsTr("Custom start of saved names")
                            Txt { visible: start.text.length === 0; text: qsTr("Family"); color: Theme.textDisabled; anchors.verticalCenter: parent.verticalCenter }
                        }
                    }
                }
                Note {
                    text: qsTr("Example: %1. A name never contains the date, the time, the original file name or the app's name.").arg(studio.exampleName(settingsScreen.pref("name_style", "phone"), settingsScreen.pref("custom_start", "")))
                          + (settingsScreen.pref("name_style", "phone") === "custom" ? " " + qsTr("Letters, numbers, _ and - only, at most 16.") : "")
                }
            }

            // ---------- privacy ----------
            Block {
                title: qsTr("Screenshots")
                AppSwitch {
                    width: parent.width
                    text: qsTr("Block screenshots and screen recordings of this window")
                    checked: { settingsScreen.rev; return studio.captureBlock() }
                    onToggled: studio.setCaptureBlock(checked)
                }
                Note { text: { settingsScreen.rev; return studio.captureNote() } }
            }

            // ---------- autosave and crash recovery (studio/projects.py) ----------
            Block {
                title: qsTr("Autosave and recovery")
                AppSwitch {
                    width: parent.width
                    objectName: "recoverySwitch"
                    text: qsTr("Keep a copy of my work, to restore it after a crash")
                    checked: settingsScreen.pref("recovery", true) !== false
                    onToggled: projects.setRecovery(checked)
                }
                Label2 { text: qsTr("Autosave after a change") }
                Segmented {
                    width: parent.width
                    enabled: settingsScreen.pref("recovery", true) !== false
                    name: qsTr("Autosave after a change")
                    options: [qsTr("15 s"), qsTr("30 s"), qsTr("1 min"), qsTr("2 min"), qsTr("5 min")]
                    values: [15, 30, 60, 120, 300]
                    value: settingsScreen.pref("autosave_seconds", 30)
                    onPicked: (v) => projects.setInterval(v)
                }
                Note { text: qsTr("The copy is encrypted. Work on a saved project uses the project's password; other work uses a key that only your user account on this computer can unlock. It holds your choices, never the video or photo. It is deleted when RedactStudio closes normally, and after 7 days. Turning this off deletes the copies now.") }
            }

            // ---------- the render back end (engine/render.py) ----------
            Block {
                title: qsTr("Graphics card")
                advancedOnly: true
                Segmented {
                    objectName: "gpuChoice"
                    width: parent.width
                    name: qsTr("Graphics card")
                    options: [qsTr("Automatic"), qsTr("Use it"), qsTr("Do not use it")]
                    values: ["auto", "on", "off"]
                    value: settingsScreen.pref("gpu", "auto")
                    onPicked: (v) => studio.setGpu(v)
                }
                Note {
                    id: gpuNote
                    property int changes: 0
                    Connections { target: studio; function onGpuChanged() { gpuNote.changes++ } }
                    text: { changes; settingsScreen.rev; return qsTr("Automatic measures once when RedactStudio starts and uses the faster one. Pictures look the same either way: what is redacted never changes.") + " " + studio.gpuNote() }
                }
            }

            // ---------- captions (engine/transcribe.py) ----------
            Block {
                objectName: "captionsBlock"
                title: qsTr("Captions")
                advancedOnly: true
                visible: captionsCtl.available && (!advancedOnly || studio.advanced)   // both: the block's own rule too
                AppSwitch {
                    objectName: "captionsGpuSwitch"
                    width: parent.width
                    text: qsTr("Use the graphics card when available")
                    checked: settingsScreen.pref("captions_gpu", true) !== false
                    onToggled: studio.setPref("captions_gpu", checked)
                }
                Note { text: { settingsScreen.rev; return captionsCtl.backendWords() + " " + qsTr("An NVIDIA graphics card makes captions many times faster. A few words can be different. It needs the installer part \"Faster captions on NVIDIA graphics\".") } }
            }

            // ---------- playback quality (studio/playback.py) ----------
            Block {
                title: qsTr("Playback quality")
                advancedOnly: true
                Segmented {
                    objectName: "playbackQualityChoice"
                    width: parent.width
                    name: qsTr("Playback quality")
                    options: [qsTr("Automatic"), qsTr("Full"), qsTr("Half"), qsTr("Quarter")]
                    values: ["auto", "full", "half", "quarter"]
                    value: settingsScreen.pref("playback_quality", "auto")
                    onPicked: (v) => studio.setPref("playback_quality", v)
                }
                AppSwitch {
                    width: parent.width
                    text: qsTr("Short sound while you drag the playhead")
                    checked: settingsScreen.pref("scrub_sound", true) !== false
                    onToggled: studio.setPref("scrub_sound", checked)
                }
                Note { text: qsTr("The size of the pictures while a video plays. Automatic plays smaller pictures only when this computer can't keep up, and shows \"Preview: half quality\" while it does. A paused video and every export always use full quality.") }
            }

            // ---------- preview memory (studio/render_cache.py) ----------
            Block {
                title: qsTr("Preview memory")
                advancedOnly: true
                Segmented {
                    objectName: "cacheChoice"
                    width: parent.width
                    name: qsTr("Preview memory")
                    options: [qsTr("Off"), qsTr("256 MB"), qsTr("512 MB"), qsTr("1 GB"), qsTr("2 GB")]
                    values: [0, 256, 512, 1024, 2048]
                    value: settingsScreen.pref("render_cache_mb", 512)
                    onPicked: (v) => workspace.setCacheLimit(v)
                }
                Note { text: qsTr("Frames you have seen are kept, redacted, so moving back over them is instant. They are kept in memory only, never on the disk, and are gone when you change a setting or close the file.") }
            }

            // ---------- hardened ----------
            Block {
                title: qsTr("Hardened redaction")
                advancedOnly: true
                AppSwitch {
                    width: parent.width
                    text: qsTr("Hardened Blur and Pixelate")
                    checked: settingsScreen.pref("hardened", true) !== false
                    onToggled: studio.setPref("hardened", checked)
                }
                Note { text: qsTr("Before blurring or pixelating, each face is shrunk a lot and covered with random noise that is new every time, so the result is much harder to sharpen back or to match against a guessed face. It looks the same at normal viewing, and in a video each face keeps one pattern, so it doesn't flicker. This is the default for new files; each file has its own Hardened switch under Style in Properties. For high-risk material, use Solid.") }
            }

            // ---------- notifications ----------
            Block {
                title: qsTr("Notifications")
                AppSwitch {
                    width: parent.width
                    text: qsTr("Tell me when a long export finishes while RedactStudio is in the background")
                    checked: settingsScreen.pref("notify_done", true) !== false
                    onToggled: studio.setPref("notify_done", checked)
                }
                Note { text: studio.system() === "mac"
                    ? qsTr("The RedactStudio icon in the Dock jumps once. It never shows the names of your files. Nothing leaves this computer.")
                    : qsTr("A Windows notification says \"Export complete\": never the names of your files. Nothing leaves this computer.") }
            }

            // ---------- the check after saving ----------
            Block {
                title: qsTr("Leak check")
                AppSwitch {
                    width: parent.width
                    text: qsTr("After saving, search the saved file for faces still visible")
                    checked: settingsScreen.pref("leak_check", true) !== false
                    onToggled: studio.setPref("leak_check", checked)
                }
                Note { text: qsTr("Every frame of a saved video (and every saved photo) is searched again. A face found outside the redacted areas, that you did not choose to show, is reported on the receipt with its time. It makes saving a video take longer.") }
            }

            // ---------- video ----------
            Block {
                title: qsTr("Video")
                advancedOnly: true
                Note { text: qsTr("A video opens first on the Analyze video screen: RedactStudio looks for the faces before you choose.") }
                AppSwitch {
                    width: parent.width
                    text: qsTr("Start the analysis automatically when a video opens")
                    checked: settingsScreen.pref("analyze_auto", false) === true
                    onToggled: studio.setPref("analyze_auto", checked)
                }
                AppSwitch {
                    id: alsoCaptions
                    width: parent.width
                    visible: captionsCtl.available
                    text: qsTr("Also make captions during the analysis")
                    checked: settingsScreen.pref("analyze_captions", false) === true
                    onToggled: studio.setPref("analyze_captions", checked)
                }
                Column {
                    visible: alsoCaptions.visible && alsoCaptions.checked
                    width: parent.width
                    spacing: 8
                    Label2 { text: qsTr("Language") }
                    AppCombo {
                        id: captionLanguage
                        width: parent.width
                        model: captionsCtl.languages
                        textRole: "name"
                        valueRole: "code"
                        Accessible.name: qsTr("Language")
                        currentIndex: {
                            const code = settingsScreen.pref("analyze_captions_language", "") || ""
                            for (let i = 0; i < captionsCtl.languages.length; i++) {
                                if (captionsCtl.languages[i].code === code) return i
                            }
                            return 0
                        }
                        onActivated: studio.setPref("analyze_captions_language", currentValue)
                    }
                }
            }

            // ---------- navigation (studio/qml/workspace/CanvasView.qml, Timeline.qml) ----------
            Block {
                objectName: "navigationBlock"
                title: qsTr("Navigation")
                advancedOnly: true
                Label2 { text: qsTr("Mouse wheel") }
                Segmented {
                    objectName: "wheelMouseChoice"
                    width: parent.width
                    name: qsTr("Mouse wheel")
                    options: [qsTr("Zoom"), qsTr("Scroll")]
                    values: ["zoom", "scroll"]
                    value: settingsScreen.pref("wheel_mouse", "zoom")
                    onPicked: (v) => studio.setPref("wheel_mouse", v)
                }
                Note { text: studio.keyWords(qsTr("Mouse wheel over the picture. Zoom: zoom in and out around the pointer. Scroll: move the picture up and down. Hold Ctrl to zoom and Shift to move sideways either way.")) }
                Label2 { text: qsTr("Trackpad swipe") }
                Segmented {
                    objectName: "wheelTrackpadChoice"
                    width: parent.width
                    name: qsTr("Trackpad swipe")
                    options: [qsTr("Move"), qsTr("Zoom")]
                    values: ["pan", "zoom"]
                    value: settingsScreen.pref("wheel_trackpad", "pan")
                    onPicked: (v) => studio.setPref("wheel_trackpad", v)
                }
                Note { text: qsTr("Two fingers on a trackpad. Move: the picture follows your fingers. Zoom: swiping zooms. Pinch always zooms.") }
                AppSwitch {
                    width: parent.width
                    text: qsTr("Glide on after a fast swipe")
                    checked: settingsScreen.pref("pan_momentum", true) !== false
                    enabled: studio.animations()
                    onToggled: studio.setPref("pan_momentum", checked)
                }
                AppSwitch {
                    width: parent.width
                    text: qsTr("Reverse the swipe direction")
                    checked: settingsScreen.pref("pan_invert", false) === true
                    onToggled: studio.setPref("pan_invert", checked)
                }
                Note { text: studio.keyWords(qsTr("Gliding needs animations (see Motion below). On a zoomed picture you can also drag an empty part with the mouse, hold Space and drag, or use Alt and the arrow keys.")) }
            }

            // ---------- defaults ----------
            Block {
                title: qsTr("Defaults for new files")
                advancedOnly: true
                Note { text: qsTr("Files you open next, and files added straight to the export queue, start with these. Changes you make in the workspace update them.") }
                Label2 { text: qsTr("Style") }
                Segmented {
                    width: parent.width
                    name: qsTr("Default style")
                    options: [qsTr("Blur"), qsTr("Pixelate"), qsTr("Solid")]
                    values: ["Blur", "Pixelate", "Solid"]
                    value: settingsScreen.pref("style", "Blur")
                    onPicked: (v) => studio.setPref("style", v)
                }
                DefaultSlider { key: "blur"; label: settingsScreen.pref("style", "Blur") === "Pixelate" ? qsTr("Block size") : qsTr("Blur strength"); from: settingsScreen.pref("style", "Blur") === "Pixelate" ? 0.25 : 0.15; to: 0.5; fallback: 0.3 }
                DefaultSlider { key: "feather"; label: qsTr("Edge softness"); from: 0.02; to: 0.4; fallback: 0.15 }
                DefaultSlider { key: "coverage"; label: qsTr("Coverage"); from: 0.7; to: 1.6; step: 0.05; fallback: 1.0 }
                DefaultSlider { key: "score"; label: qsTr("How sure"); from: 0.2; to: 0.95; step: 0.05; fallback: 0.6; hint: qsTr("Faces the app is at least this sure of start redacted. Lower redacts more, but may also redact things that are not faces.") }
                DefaultSlider { key: "follow"; label: qsTr("Keep following (videos)"); from: 0.2; to: 0.9; step: 0.05; fallback: 0.4; hint: qsTr("Lower keeps following a face when it is hard to see.") }
                AppSwitch {
                    width: parent.width
                    text: qsTr("Find more faces (about 3 times slower; finds smaller and more distant faces)")
                    checked: settingsScreen.pref("thorough", false) === true
                    onToggled: studio.setPref("thorough", checked)
                }
                Label2 { text: qsTr("Video analysis speed") }
                Segmented {
                    width: parent.width
                    name: qsTr("Video analysis speed")
                    options: [qsTr("Best"), qsTr("Faster"), qsTr("Fastest")]
                    values: ["Best", "Faster", "Fastest"]
                    value: settingsScreen.pref("video_speed", "Best")
                    onPicked: (v) => studio.setPref("video_speed", v)
                }
                Note { text: qsTr("Best looks for faces in every frame and is the safest. Faster looks in every 2nd frame, Fastest in every 3rd, and both follow the faces between them.") }
            }

            // ---------- files ----------
            Block {
                title: qsTr("Where files are saved")
                Note { text: qsTr("Saved copies go to an Output folder, in the folders shown below. Your original files are never changed.") }
                Txt { text: studio.libraryPath(); numbers: true; font.pixelSize: Theme.smallSize; color: Theme.text2; width: parent.width; wrapMode: Text.WrapAtWordBoundaryOrAnywhere; elide: Text.ElideNone }
                QuietButton { text: qsTr("Open the RedactStudio folder"); iconName: "folder"; onClicked: studio.openFolder("library") }
            }

            Block {
                title: qsTr("Motion")
                Note { text: studio.system() === "mac"
                    ? (studio.animations()
                        ? qsTr("Animations follow the macOS setting \"Reduce motion\" (System Settings > Accessibility > Display). Reduce motion is off, so the app animates.")
                        : qsTr("Animations follow the macOS setting \"Reduce motion\" (System Settings > Accessibility > Display). Reduce motion is on, so the app does not animate."))
                    : qsTr("Animations follow the Windows setting \"Show animations in Windows\" (Settings > Accessibility > Visual effects). ") + (studio.animations() ? qsTr("It is on.") : qsTr("It is off, so the app does not animate.")) }
            }
        }
    }

    component Block: Column {
        property string title
        property bool advancedOnly: false
        visible: !advancedOnly || studio.advanced
        default property alias items: inner.data
        width: col.width
        spacing: 12
        Caps { text: parent.title; color: Theme.text2 }
        Rectangle {
            width: parent.width
            height: inner.height + 36
            radius: Theme.radiusPanel
            color: Theme.panel
            border.width: 1
            border.color: Theme.border
            Column { id: inner; x: 18; y: 18; width: parent.width - 36; spacing: 12 }
        }
    }
    component Note: Txt {
        width: parent ? parent.width : 400
        wrapMode: Text.WordWrap
        elide: Text.ElideNone
        font.pixelSize: Theme.smallSize
        color: Theme.text3
    }
    component Label2: Txt { font.pixelSize: Theme.smallSize; color: Theme.text2 }
    component DefaultSlider: Column {
        id: ds
        property string key
        property string label
        property real from
        property real to
        property real step: 0.01
        property real fallback
        property string hint: ""
        readonly property real value: Number(settingsScreen.pref(key, fallback))
        width: parent ? parent.width : 400
        spacing: 8
        Item {
            width: parent.width; height: 24
            Txt { text: ds.label; font.pixelSize: Theme.smallSize; color: Theme.text2; anchors.verticalCenter: parent.verticalCenter }
            ScrubField {
                anchors.right: parent.right
                name: ds.label
                value: ds.value; from: ds.from; to: ds.to; step: ds.step
                onMoved: (v) => studio.setPref(ds.key, v)
            }
        }
        AppSlider {
            width: parent.width
            from: ds.from; to: ds.to; stepSize: ds.step
            value: ds.value
            onMoved: studio.setPref(ds.key, value)
            Accessible.name: ds.label
        }
        Note { visible: ds.hint.length > 0; text: ds.hint }
    }
}
