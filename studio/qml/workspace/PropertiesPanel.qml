import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import "../theme"
import "../components"

// PROPERTIES: STYLE, ADJUST (slider + scrubby number, live while dragging), what a click on a face changes (videos),
// DETECTION, and the FACES list with a switch for each (videos: "Same person?" suggestions, and Merge with / Separate
// for each person: its menu button or a right-click).
Rectangle {
    id: props
    color: Theme.chrome
    Rectangle { anchors { left: parent.left; top: parent.top; bottom: parent.bottom } width: 1; color: Theme.border }
    Accessible.role: Accessible.Pane
    Accessible.name: qsTr("Properties")
    enabled: workspace.hasDoc
    property bool showTitle: true
    property string tool: "select"   // (the workspace's tool: the Crop tool shows CROP)
    // FACES: on videos, people on screen for less than a second are listed apart (workspace.py BRIEF_SECONDS)
    readonly property var mainFaces: workspace.faces.filter(f => !f.brief)
    readonly property var briefFaces: workspace.faces.filter(f => f.brief)
    readonly property bool briefHidden: briefFaces.length > 0 && briefFaces.every(f => f.hidden)
    property bool showBrief: false

    // One row of FACES: a person (videos) or a face (photos), its switch and, on videos, its menu button
    component FaceRow: Item {
        id: faceRow
        signal menuAsked(real x, real y)
        required property var modelData
        width: parent.width
        height: Math.max(42, faceText.implicitHeight + 12)   // the words wrap (narrow panel, big text)
        Rectangle {
            anchors.fill: parent
            radius: Theme.radius
            color: rowArea.containsMouse ? Theme.hover : Theme.panel
            border.width: 1
            border.color: Theme.border
        }
        Rectangle {
            x: 10
            anchors.verticalCenter: parent.verticalCenter
            width: 10; height: 10; radius: 5
            color: faceRow.modelData.hidden ? Theme.accent : "transparent"
            border.width: faceRow.modelData.hidden ? 0 : 1.5
            border.color: Theme.ink
        }
        Column {
            id: faceText
            x: 30
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width - (workspace.isVideo ? 126 : 90)
            Txt { text: faceRow.modelData.label; font.pixelSize: Theme.smallSize; width: parent.width; wrapMode: Text.Wrap; elide: Text.ElideNone; color: faceRow.modelData.here === false ? Theme.text2 : Theme.text }
            Txt { text: faceRow.modelData.range; numbers: true; font.pixelSize: Theme.tinySize; color: Theme.text3; width: parent.width; wrapMode: Text.Wrap; elide: Text.ElideNone }
        }
        MouseArea {
            id: rowArea
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: workspace.isVideo ? Qt.PointingHandCursor : Qt.ArrowCursor
            acceptedButtons: Qt.LeftButton | Qt.RightButton
            onClicked: (m) => {
                if (!workspace.isVideo) return
                if (m.button === Qt.RightButton) faceRow.menuAsked(m.x, m.y)
                else workspace.seek(faceRow.modelData.first, false)
            }
        }
        IconButton {
            visible: workspace.isVideo
            anchors.right: parent.right
            anchors.rightMargin: 60
            anchors.verticalCenter: parent.verticalCenter
            iconName: "layers"
            box: 28
            iconSize: 16
            tip: qsTr("Merge or separate")
            onClicked: faceRow.menuAsked(x, y + height)
            Accessible.name: qsTr("Merge or separate ") + faceRow.modelData.label
        }
        AppSwitch {
            anchors.right: parent.right
            anchors.rightMargin: 12
            anchors.verticalCenter: parent.verticalCenter
            checked: faceRow.modelData.hidden
            onToggled: workspace.setFaceHidden(faceRow.modelData.id, checked)
            Accessible.name: faceRow.modelData.label + qsTr(" redacted")
        }
    }

    Flickable {
        id: scroll
        objectName: "propertiesScroll"
        anchors.fill: parent
        anchors.leftMargin: 1
        contentHeight: col.height + 24
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: AppScrollBar {}
        clip: true
        layer.enabled: true  // line icons (curve renderer) are not cut off by clip alone: the layer cuts them

        Column {
            id: col
            x: 16
            y: 14
            width: parent.width - 32
            spacing: 20

            Caps { visible: props.showTitle; text: qsTr("Properties"); color: Theme.text; font.pixelSize: Theme.px(12) }

            // ---------- AREA (an area is selected on the picture) ----------
            AreaSection { width: parent.width }

            // ---------- CROP (the Crop tool, or a crop is set) ----------
            CropSection { width: parent.width; toolOn: props.tool === "crop" }

            // ---------- STYLE ----------
            Section {
                title: qsTr("Style")
                Segmented {
                    width: parent.width
                    name: qsTr("Style")
                    options: [qsTr("Blur"), qsTr("Pixelate"), qsTr("Solid"), qsTr("Sticker")]
                    values: ["blur", "pixelate", "solid", "sticker"]
                    value: workspace.style
                    onPicked: (v) => workspace.setStyle(v, true)
                }
                Txt {
                    width: parent.width
                    text: workspace.style === "blur" ? qsTr("Softens each face.")
                        : workspace.style === "pixelate" ? qsTr("Turns each face into blocks.")
                        : workspace.style === "sticker" ? qsTr("Covers each face with a sticker on a solid oval.")
                        : qsTr("Covers each face with a dark oval.")
                    font.pixelSize: Theme.smallSize
                    color: Theme.text3
                }
                StickerPicker {
                    visible: workspace.style === "sticker"
                    width: parent.width
                    chosen: workspace.sticker
                    onPicked: (id) => workspace.setSticker(id, true)
                }
                HardenedCard { width: parent.width }
            }

            // ---------- ADJUST ----------
            Section {
                title: qsTr("Adjust")
                Adjust {
                    name: "blur"
                    label: workspace.strengthLabel
                    value: workspace.blur
                    from: workspace.strengthMin
                    to: workspace.strengthMax
                    enabled: workspace.style !== "solid" && workspace.style !== "sticker"
                    hint: workspace.style === "solid" ? qsTr("Not used by Solid: the face is covered completely.")
                        : workspace.style === "sticker" ? qsTr("Not used by Sticker: the face is covered completely.") : ""
                }
                Adjust { name: "feather"; label: qsTr("Edge softness"); value: workspace.feather; from: 0.02; to: 0.4 }
                Adjust { name: "coverage"; label: qsTr("Coverage"); value: workspace.coverage; from: 0.7; to: 1.6; step: 0.05; keys: "[  ]" }
            }

            // ---------- A CLICK ON A FACE CHANGES (videos) ----------
            Section {
                visible: workspace.isVideo
                title: qsTr("A click on a face changes")
                Segmented {
                    width: parent.width
                    name: qsTr("A click on a face changes")
                    options: [qsTr("Frame"), qsTr("From here"), qsTr("All")]
                    values: ["frame", "fromHere", "all"]
                    value: workspace.scope
                    onPicked: (v) => workspace.scope = v
                }
            }

            // ---------- DETECTION ----------
            Section {
                title: qsTr("Detection")
                Adjust {
                    name: "score"; label: qsTr("How sure"); value: workspace.score; from: 0.2; to: 0.95; step: 0.05
                    hint: qsTr("Faces at least this sure start redacted. Lower redacts more.")
                }
                Adjust {
                    visible: workspace.isVideo
                    name: "follow"; label: qsTr("Keep following"); value: workspace.follow; from: 0.2; to: 0.9; step: 0.05
                    hint: qsTr("Lower keeps following a face that is hard to see. Needs a new analysis.")
                }
                AppSwitch {
                    width: parent.width
                    text: qsTr("Find more faces")
                    checked: workspace.thorough
                    onToggled: workspace.setValue("thorough", checked)
                }
                Txt { width: parent.width; text: qsTr("About 3 times slower. Finds smaller and more distant faces."); font.pixelSize: Theme.smallSize; color: Theme.text3; wrapMode: Text.WordWrap; elide: Text.ElideNone }
                Column {
                    visible: workspace.isVideo
                    width: parent.width
                    spacing: 8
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
                        text: qsTr("Best looks for faces in every frame and is the safest.")
                        font.pixelSize: Theme.smallSize
                        color: Theme.text3
                        wrapMode: Text.WordWrap
                        elide: Text.ElideNone
                    }
                    QuietButton {
                        width: parent.width
                        text: workspace.analysisStale ? qsTr("Analyze again") : workspace.analyzed ? qsTr("Analyzed") : qsTr("Analyze video")
                        iconName: workspace.analyzed && !workspace.analysisStale ? "check" : "face"
                        enabled: !workspace.busy && (!workspace.analyzed || workspace.analysisStale)
                        onClicked: Window.window.runCommand("analyze")  // confirmed first: face choices start over
                    }
                }
            }

            // ---------- FACES ----------
            Section {
                title: workspace.isVideo ? qsTr("Faces  ·  ") + workspace.faces.length : qsTr("Faces  ·  ") + workspace.faces.length
                SamePeopleCard {}
                Repeater {
                    model: props.mainFaces
                    delegate: FaceRow {
                        id: mainRow
                        onMenuAsked: (x, y) => personMenu.openFor(mainRow.modelData, mainRow, x, y)
                    }
                }
                // Brief faces (videos): everyone on screen for less than a second in all, one switch for them all
                Item {
                    objectName: "briefFaces"
                    visible: workspace.isVideo && props.briefFaces.length > 0
                    width: parent.width
                    height: visible ? 42 : 0
                    Accessible.role: Accessible.Grouping
                    Accessible.name: qsTr("Brief faces, %1 people").arg(props.briefFaces.length)
                    Rectangle {
                        anchors.fill: parent
                        radius: Theme.radius
                        color: Theme.panel
                        border.width: 1
                        border.color: Theme.border
                    }
                    Rectangle {
                        x: 10
                        anchors.verticalCenter: parent.verticalCenter
                        width: 10; height: 10; radius: 5
                        color: props.briefHidden ? Theme.accent : "transparent"
                        border.width: props.briefHidden ? 0 : 1.5
                        border.color: Theme.ink
                    }
                    Column {
                        x: 30
                        anchors.verticalCenter: parent.verticalCenter
                        width: parent.width - 90
                        Txt { text: qsTr("Brief faces  ·  ") + props.briefFaces.length; numbers: true; font.pixelSize: Theme.smallSize; width: parent.width }
                        Txt {
                            text: qsTr("%1 redacted").arg(props.briefFaces.filter(f => f.hidden).length)
                            numbers: true
                            font.pixelSize: Theme.tinySize
                            color: Theme.text3
                            width: parent.width
                        }
                    }
                    AppSwitch {
                        anchors.right: parent.right
                        anchors.rightMargin: 12
                        anchors.verticalCenter: parent.verticalCenter
                        checked: props.briefHidden
                        onToggled: workspace.setBriefHidden(checked)
                        Accessible.name: qsTr("Brief faces redacted")
                    }
                }
                QuietButton {
                    visible: workspace.isVideo && props.briefFaces.length > 0
                    compact: true
                    text: props.showBrief ? qsTr("Hide the brief faces") : qsTr("List the brief faces")
                    onClicked: props.showBrief = !props.showBrief
                }
                Repeater {
                    model: props.showBrief ? props.briefFaces : []
                    delegate: FaceRow {
                        id: briefRow
                        onMenuAsked: (x, y) => personMenu.openFor(briefRow.modelData, briefRow, x, y)
                    }
                }
                Txt {
                    visible: workspace.faces.length === 0
                    width: parent.width
                    wrapMode: Text.WordWrap
                    elide: Text.ElideNone
                    text: workspace.isVideo && !workspace.analyzed ? qsTr("Analyze the video to list every person in it.")
                        : workspace.loaded ? qsTr("No face found. On a photo, drag with Add area to redact one by hand.") : ""
                    font.pixelSize: Theme.smallSize
                    color: Theme.text3
                }
                QuietButton {
                    visible: workspace.faces.length > 0
                    text: qsTr("Reset faces")
                    compact: true
                    onClicked: workspace.resetFaces()
                }
            }

            Txt {
                visible: workspace.metadataNote.length > 0
                width: parent.width
                text: workspace.metadataNote
                wrapMode: Text.WordWrap
                elide: Text.ElideNone
                font.pixelSize: Theme.tinySize
                color: Theme.text3
            }
        }
    }

    // HARDENED: shield, title, switch and one line. A faint accent wash while it is on; quiet for Solid (not used).
    component HardenedCard: Rectangle {
        id: card
        readonly property bool used: workspace.style !== "solid" && workspace.style !== "sticker"
        readonly property bool on: workspace.hardened && used
        height: cardCol.height + 24
        radius: Theme.radiusPanel
        color: card.on ? Theme.ac(0.10) : Theme.panelRaised
        border.width: 1
        border.color: card.on ? Theme.ac(0.45) : Theme.border
        Behavior on color { ColorAnimation { duration: Motion.base; easing.type: Motion.ease } }
        Behavior on border.color { ColorAnimation { duration: Motion.base; easing.type: Motion.ease } }
        Accessible.role: Accessible.Grouping
        Accessible.name: qsTr("Hardened")

        Column {
            id: cardCol
            x: 12
            y: 12
            width: parent.width - 24
            spacing: 8
            Item {
                width: parent.width
                height: 22
                Icon {
                    id: shieldIcon
                    name: "shield"
                    size: 18
                    color: card.on ? Theme.accent : Theme.text3
                    anchors.verticalCenter: parent.verticalCenter
                    Behavior on color { ColorAnimation { duration: Motion.base; easing.type: Motion.ease } }
                }
                Caps {
                    text: qsTr("Hardened")
                    color: card.used ? Theme.text : Theme.textDisabled
                    anchors.left: shieldIcon.right
                    anchors.leftMargin: 8
                    anchors.verticalCenter: parent.verticalCenter
                }
                AppSwitch {
                    id: hardSwitch
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    enabled: card.used
                    checked: workspace.hardened
                    onToggled: workspace.setValue("hardened", checked)
                    Accessible.name: workspace.isVideo ? qsTr("Hardened video redaction") : qsTr("Hardened photo redaction")
                }
            }
            Txt {
                width: parent.width
                text: !card.used ? (workspace.style === "sticker" ? qsTr("Not needed for Sticker: the face is covered completely.") : qsTr("Not needed for Solid: the face is covered completely."))
                    : workspace.hardened ? qsTr("Each face is shrunk and mixed with random noise first, so it is much harder to sharpen back or match to a guess.")
                    : qsTr("Off: a plain %1. It may be possible to partly undo it.").arg(workspace.style === "blur" ? qsTr("blur") : qsTr("pixelation"))
                wrapMode: Text.WordWrap
                elide: Text.ElideNone
                font.pixelSize: Theme.tinySize
                color: Theme.text3
            }
        }
    }

    component Section: Column {
        property string title
        default property alias items: inner.data
        width: col.width
        spacing: 12
        Caps { text: parent.title; color: Theme.text2; width: parent.width; wrapMode: Text.Wrap }
        Column { id: inner; width: parent.width; spacing: 12 }
    }

    // One adjustment: label, scrubby number, slider; live while dragging, one History step when let go
    component Adjust: Column {
        id: adj
        property string name
        property string label
        property real value
        property real from: 0
        property real to: 1
        property real step: 0.01
        property string hint: ""
        property string keys: ""
        width: parent ? parent.width : 200
        spacing: 8
        opacity: enabled ? 1 : 0.5
        Item {
            width: parent.width
            height: 24
            Txt { text: adj.label; font.pixelSize: Theme.smallSize; color: Theme.text2; anchors.verticalCenter: parent.verticalCenter }
            Txt { visible: adj.keys.length > 0; text: adj.keys; font.pixelSize: Theme.tinySize; color: Theme.text3; anchors.right: field.left; anchors.rightMargin: 12; anchors.verticalCenter: parent.verticalCenter }
            ScrubField {
                id: field
                anchors.right: parent.right
                name: adj.label
                value: adj.value
                from: adj.from
                to: adj.to
                step: adj.step
                onMoved: (v) => workspace.setValue(adj.name, v)
                onCommitted: workspace.commit(adj.name)
            }
        }
        AppSlider {
            width: parent.width
            from: adj.from
            to: adj.to
            stepSize: adj.step
            value: adj.value
            onMoved: workspace.setValue(adj.name, value)
            onCommitted: workspace.commit(adj.name)
            Accessible.name: adj.label
        }
        Txt {
            visible: adj.hint.length > 0
            width: parent.width
            text: adj.hint
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
            font.pixelSize: Theme.tinySize
            color: Theme.text3
        }
    }

    // A person's menu (videos): merge with another person (never one on screen at the same time), or separate
    // a merged person again. Each is one History step.
    AppMenu {
        id: personMenu
        property var person: null
        property var choices: []
        function openFor(person, item, x, y) {
            personMenu.person = person
            personMenu.choices = workspace.mergeChoices(person.id)
            const at = item.mapToItem(props, x, y)
            personMenu.popup(props, at.x, at.y)
        }
        AppMenuItem {
            id: separateRow
            text: qsTr("Separate the merged faces")
            enabled: personMenu.person !== null && personMenu.person.parts > 1
            onTriggered: workspace.separatePerson(personMenu.person.id)
        }
        AppMenuItem {
            id: noneRow
            text: qsTr("No other person can be merged with this one")
            enabled: false
            visible: personMenu.choices.length === 0
            height: visible ? implicitHeight : 0
        }
        Instantiator {
            model: personMenu.choices
            delegate: AppMenuItem {
                id: mergeRow
                required property var modelData
                text: qsTr("Merge with %1").arg(modelData.label)
                onTriggered: workspace.mergePeople(personMenu.person.id, modelData.id)
            }
            onObjectAdded: (index, object) => personMenu.insertItem(index + 2, object)
            onObjectRemoved: (index, object) => personMenu.removeItem(object)
        }
    }
}
