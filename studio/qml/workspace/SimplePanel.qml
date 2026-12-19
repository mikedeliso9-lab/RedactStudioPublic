import QtQuick
import QtQuick.Controls.Basic
import "../theme"
import "../components"

// The simple review panel (Advanced off): how many faces, who stays visible, how faces are covered, how strongly,
// and SAVE / SHARE. Everything it changes goes through the same workspace calls as PROPERTIES, so History, the
// preview and the saved file agree.
Rectangle {
    id: simple
    objectName: "simplePanel"
    color: Theme.chrome
    Rectangle { anchors { left: parent.left; top: parent.top; bottom: parent.bottom } width: 1; color: Theme.border }
    Accessible.role: Accessible.Pane
    Accessible.name: qsTr("Review")
    enabled: workspace.hasDoc
    signal saveAsked()
    signal addMissedAsked()

    // Legacy "a..." ids (manual areas from old projects) are not faces: never listed
    readonly property var people: workspace.faces.filter(f => !String(f.id).startsWith("a"))
    readonly property var mainPeople: people.filter(f => !f.brief)
    // FACES, videos: people on screen for less than a second in all, listed together (workspace.py BRIEF_SECONDS)
    readonly property var briefPeople: people.filter(f => f.brief)
    readonly property bool briefHidden: briefPeople.length > 0 && briefPeople.every(f => f.hidden)
    property bool showBrief: false
    readonly property int coveredCount: people.filter(f => f.hidden).length
    readonly property int visibleCount: people.length - coveredCount
    readonly property bool strengthUsed: workspace.style === "blur" || workspace.style === "pixelate"
    // Still looking (a photo loading, a video not analyzed yet): say so, do not call it "No faces found"
    readonly property bool scanning: workspace.isVideo ? (!workspace.analyzed || workspace.analyzing) : !workspace.loaded

    Flickable {
        id: scroll
        objectName: "simpleScroll"
        anchors { left: parent.left; leftMargin: 1; right: parent.right; top: parent.top; bottom: actions.top }
        contentHeight: col.height + 24
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: AppScrollBar {}
        clip: true

        Column {
            id: col
            x: 16
            y: 16
            width: parent.width - 32
            spacing: 20

            // ---------- how many faces ----------
            Column {
                width: parent.width
                spacing: 4
                Txt {
                    width: parent.width
                    wrapMode: Text.WordWrap
                    elide: Text.ElideNone
                    font.pixelSize: Theme.px(20)
                    font.bold: true
                    Accessible.role: Accessible.Heading
                    text: simple.scanning ? qsTr("Looking for faces…")
                        : simple.people.length === 0 ? (workspace.isVideo ? qsTr("No face found in this video") : qsTr("No faces found"))
                        : simple.people.length === 1 ? qsTr("1 face found")
                        : qsTr("%1 faces found").arg(simple.people.length)
                }
                Txt {
                    width: parent.width
                    wrapMode: Text.WordWrap
                    elide: Text.ElideNone
                    color: Theme.text2
                    visible: !simple.scanning
                    text: simple.people.length === 0
                          ? (workspace.isVideo ? qsTr("Nothing is covered in this video.") : qsTr("If you can see a face, add a cover yourself."))
                          : simple.visibleCount === 0 ? qsTr("Every face is covered.")
                          : simple.coveredCount === 0 ? (simple.people.length === 1 ? qsTr("The face stays visible.") : qsTr("Every face stays visible."))
                          : simple.visibleCount === 1 ? qsTr("1 face stays visible. The others are covered.")
                          : qsTr("%1 faces stay visible. The others are covered.").arg(simple.visibleCount)
                }
            }

            // ---------- who stays visible ----------
            Column {
                width: parent.width
                spacing: 8
                visible: simple.people.length > 0
                Heading { text: qsTr("Faces") }
                Txt {
                    width: parent.width
                    wrapMode: Text.WordWrap
                    elide: Text.ElideNone
                    font.pixelSize: Theme.smallSize
                    color: Theme.text3
                    text: qsTr("Tap a face on the picture to keep it visible, for example your own. Tap it again to cover it.")
                }
                Repeater {
                    model: simple.mainPeople.length
                    delegate: FaceChip { required property int index; face: simple.mainPeople[index]; width: col.width }
                }
                // Brief faces (videos): one switch for them all, as the Advanced FACES list
                Item {
                    objectName: "simpleBriefFaces"
                    visible: workspace.isVideo && simple.briefPeople.length > 0
                    width: parent.width
                    height: visible ? Math.max(42, briefText.implicitHeight + 16, briefSwitch.height + 12) : 0   // (grows with bigger text)
                    Accessible.role: Accessible.Grouping
                    Accessible.name: qsTr("Brief faces, %1 people").arg(simple.briefPeople.length)
                    Rectangle {
                        anchors.fill: parent
                        radius: Theme.radius
                        color: Theme.panelRaised
                        border.width: 1
                        border.color: Theme.border
                    }
                    Rectangle {
                        x: 12
                        anchors.verticalCenter: parent.verticalCenter
                        width: 12; height: 12; radius: 6
                        color: simple.briefHidden ? Theme.accent : "transparent"
                        border.width: simple.briefHidden ? 0 : 1.5
                        border.color: Theme.text2
                    }
                    Txt {
                        id: briefText
                        x: 32
                        anchors.verticalCenter: parent.verticalCenter
                        width: parent.width - 32 - briefSwitch.width - 16
                        text: qsTr("Brief faces  ·  ") + simple.briefPeople.length
                        numbers: true
                        font.pixelSize: Theme.smallSize
                        wrapMode: Text.WordWrap
                        elide: Text.ElideNone
                    }
                    AppSwitch {
                        id: briefSwitch
                        anchors.right: parent.right
                        anchors.rightMargin: 8
                        anchors.verticalCenter: parent.verticalCenter
                        checked: simple.briefHidden
                        onToggled: workspace.setBriefHidden(checked)
                        Accessible.name: qsTr("Brief faces covered")
                    }
                }
                QuietButton {
                    objectName: "simpleListBrief"
                    visible: workspace.isVideo && simple.briefPeople.length > 0
                    compact: true
                    text: simple.showBrief ? qsTr("Hide the brief faces") : qsTr("List the brief faces")
                    onClicked: simple.showBrief = !simple.showBrief
                }
                Repeater {
                    model: simple.showBrief ? simple.briefPeople.length : 0
                    delegate: FaceChip { required property int index; face: simple.briefPeople[index]; width: col.width }
                }
                // Faces kept visible by a tap: cover them all again in one step (undo brings them back)
                QuietButton {
                    objectName: "coverEveryone"
                    visible: simple.visibleCount > 0
                    compact: true
                    text: qsTr("Cover everyone again")
                    onClicked: workspace.redactEveryone()
                }
            }

            // ---------- missed a face ----------
            QuietButton {
                objectName: "addMissed"
                visible: !workspace.isVideo   // (videos: hand-drawn covers are an Advanced tool)
                text: qsTr("Missed a face? Add a cover")
                iconName: "plus"
                fitWidth: parent.width
                onClicked: simple.addMissedAsked()
            }

            // ---------- how faces are covered ----------
            Column {
                width: parent.width
                spacing: 8
                Heading { text: qsTr("Cover with") }
                Grid {
                    id: styles
                    width: parent.width
                    // Four tiles: one row when the panel is wide, else two rows of two (never 3 + 1)
                    columns: width >= Theme.px(64) * 4 + 24 ? 4 : 2
                    spacing: 8
                    Repeater {
                        model: [["blur", qsTr("Blur")], ["pixelate", qsTr("Pixelate")], ["solid", qsTr("Solid")], ["sticker", qsTr("Sticker")]]
                        delegate: StyleTile {
                            required property var modelData
                            value: modelData[0]
                            label: modelData[1]
                            width: (styles.width - (styles.columns - 1) * 8) / styles.columns
                        }
                    }
                }
                // The sticker picker (Sticker style only)
                StickerPicker {
                    objectName: "simpleStickers"
                    visible: workspace.style === "sticker"
                    width: parent.width
                    chosen: workspace.sticker
                    onPicked: (id) => workspace.setSticker(id, true)
                }
                Txt {
                    visible: workspace.style === "sticker"
                    width: parent.width
                    wrapMode: Text.WordWrap
                    elide: Text.ElideNone
                    font.pixelSize: Theme.smallSize
                    color: Theme.text3
                    text: qsTr("Covers each face with a sticker on a solid oval.")
                }
            }

            // ---------- how strongly (Blur and Pixelate) ----------
            Column {
                width: parent.width
                spacing: 8
                visible: simple.strengthUsed
                Heading { text: qsTr("Strength") }
                Segmented {
                    objectName: "strength"
                    width: parent.width
                    name: qsTr("Strength")
                    options: [qsTr("Light"), qsTr("Strong"), qsTr("Maximum")]
                    values: ["light", "strong", "maximum"]
                    value: workspace.strengthPreset
                    onPicked: (v) => workspace.setStrengthPreset(v)
                }
                Txt {
                    width: parent.width
                    wrapMode: Text.WordWrap
                    elide: Text.ElideNone
                    font.pixelSize: Theme.smallSize
                    color: Theme.text3
                    text: workspace.strengthPreset === "light" ? qsTr("Softer to look at. Use Strong or Maximum for anything sensitive.")
                        : workspace.strengthPreset === "maximum" ? qsTr("The strongest setting. For anything sensitive, Solid or a sticker covers the most.")
                        : workspace.strengthPreset === "strong" ? qsTr("A good choice for most photos and videos.")
                        : qsTr("Set by hand in Advanced.")
                }
            }

            // ---------- peek ----------
            QuietButton {
                objectName: "peek"
                text: qsTr("Hold to peek at the original")
                iconName: "eye"
                fitWidth: parent.width
                enabled: workspace.hasDoc
                onPressed: workspace.revealStart()
                onReleased: workspace.revealEnd()
                onCanceled: workspace.revealEnd()
                // Never left on: let go anywhere (also dragged off the button), hidden or switched off while held
                onPressedChanged: if (!pressed) workspace.stop_reveal()
                onVisibleChanged: if (!visible) workspace.stop_reveal()
                onEnabledChanged: if (!enabled) workspace.stop_reveal()
                Accessible.description: qsTr("Shows the picture without covers while you hold it, 3 seconds at most. Saved files are always covered.")
            }
        }
    }

    // ---------- SAVE / SHARE ----------
    Rectangle {
        id: actions
        anchors { left: parent.left; leftMargin: 1; right: parent.right; bottom: parent.bottom }
        height: actionCol.implicitHeight + 32
        color: Theme.chrome
        Rectangle { width: parent.width; height: 1; color: Theme.border }
        Column {
            id: actionCol
            x: 16
            y: 16
            width: parent.width - 32
            spacing: 8
            Row {
                spacing: 8
                Icon { name: "shield"; size: 16; color: Theme.accent; anchors.verticalCenter: parent.verticalCenter }
                Txt {
                    width: actionCol.width - 24
                    wrapMode: Text.WordWrap
                    elide: Text.ElideNone
                    font.pixelSize: Theme.smallSize
                    color: Theme.text2
                    text: qsTr("Location and hidden data are removed when you save.")
                }
            }
            Flow {
                width: parent.width
                spacing: 8
                PrimaryButton {
                    objectName: "simpleSave"
                    text: qsTr("Save")
                    iconName: "check"
                    enabled: workspace.loaded && !workspace.busy   // (not while a job is running)
                    onClicked: simple.saveAsked()
                }
            }
        }
    }

    // ---------- pieces ----------
    component Heading: Txt {
        font.pixelSize: Theme.titleSize
        font.bold: true
        color: Theme.text
        Accessible.role: Accessible.Heading
    }

    // One face (photos) or one person (videos): covered or kept visible
    component FaceChip: Item {
        id: chip
        property var face
        height: Math.max(40, chipText.implicitHeight + 12)
        Rectangle {
            anchors.fill: parent
            radius: Theme.radius
            color: chipArea.containsMouse ? Theme.hover : Theme.panelRaised
            border.width: 1
            border.color: Theme.border
        }
        Rectangle {
            x: 12
            anchors.verticalCenter: parent.verticalCenter
            width: 12; height: 12; radius: 6
            color: chip.face.hidden ? Theme.accent : "transparent"
            border.width: chip.face.hidden ? 0 : 1.5
            border.color: Theme.text2
        }
        Column {
            id: chipText
            x: 32
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width - 32 - toggle.width - 16
            Txt { text: chip.face.label; width: parent.width; wrapMode: Text.Wrap; elide: Text.ElideNone; font.pixelSize: Theme.smallSize }
        }
        MouseArea {
            id: chipArea
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: workspace.isVideo ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: if (workspace.isVideo) workspace.seek(chip.face.first, false)
        }
        QuietButton {
            id: toggle
            anchors.right: parent.right
            anchors.rightMargin: 8
            anchors.verticalCenter: parent.verticalCenter
            compact: true
            text: chip.face.hidden ? qsTr("Covered") : qsTr("Visible")
            checked: !chip.face.hidden
            onClicked: workspace.setFaceHidden(chip.face.id, !chip.face.hidden)
            Accessible.name: chip.face.hidden ? qsTr("%1 is covered. Keep it visible").arg(chip.face.label)
                                              : qsTr("%1 is visible. Cover it").arg(chip.face.label)
        }
    }

    // A cover style: a big friendly tile with a little picture of the style
    component StyleTile: Item {
        id: tile
        property string value
        property string label
        readonly property bool chosen: workspace.style === value
        height: Theme.px(64) + 24
        activeFocusOnTab: true
        Accessible.role: Accessible.RadioButton
        Accessible.name: label
        Accessible.checked: chosen
        Keys.onSpacePressed: workspace.setStyle(value, true)
        Keys.onReturnPressed: workspace.setStyle(value, true)
        Keys.onEnterPressed: workspace.setStyle(value, true)
        Rectangle {
            anchors.fill: parent
            radius: Theme.radiusPanel
            color: tile.chosen ? Theme.ac(0.12) : tileArea.containsMouse ? Theme.hover : Theme.panelRaised
            border.width: tile.chosen ? 2 : 1
            border.color: tile.chosen ? Theme.accent : Theme.border
            Behavior on color { ColorAnimation { duration: Motion.fast } }
        }
        Column {
            anchors.centerIn: parent
            spacing: 4
            StyleSwatch { style: tile.value; anchors.horizontalCenter: parent.horizontalCenter }
            Txt { text: tile.label; font.pixelSize: Theme.smallSize; font.bold: tile.chosen; anchors.horizontalCenter: parent.horizontalCenter }
        }
        MouseArea { id: tileArea; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: workspace.setStyle(tile.value, true) }
        FocusRing { target: tile; r: Theme.radiusPanel; shown: tile.activeFocus }
    }

    // The little picture on a style tile: a round "face" with the style on it
    component StyleSwatch: Item {
        property string style
        width: 36; height: 36
        Rectangle { anchors.fill: parent; radius: width / 2; color: "#e8b48f"; visible: parent.style === "blur"; opacity: 0.55 }
        Rectangle { anchors.centerIn: parent; width: 28; height: 28; radius: 14; color: "#e8b48f"; visible: parent.style === "blur"; opacity: 0.6 }
        Grid {
            visible: parent.style === "pixelate"
            anchors.centerIn: parent
            columns: 3
            Repeater {
                model: ["#d9a582", "#e8b48f", "#c98e6b", "#e8b48f", "#b77c5c", "#e0ab86", "#c98e6b", "#d9a582", "#e8b48f"]
                delegate: Rectangle { required property string modelData; width: 12; height: 12; color: modelData }
            }
        }
        Rectangle { anchors.fill: parent; radius: width / 2; color: "#1b1b1b"; border.width: 1; border.color: Theme.border; visible: parent.style === "solid" }
        // Sticker: a solid disc with the first sticker's picture on it
        readonly property string picture: workspace.stickers.length > 0 && workspace.stickers[0].url ? String(workspace.stickers[0].url) : ""
        Rectangle {
            anchors.fill: parent
            radius: width / 2
            color: Theme.field
            border.width: 1
            border.color: Theme.border
            visible: parent.style === "sticker"
            Image {
                anchors.centerIn: parent
                width: 28
                height: 28
                visible: parent.parent.picture.length > 0
                source: parent.parent.picture
                sourceSize: Qt.size(56, 56)
                asynchronous: false
                fillMode: Image.PreserveAspectFit
            }
        }
    }
}
