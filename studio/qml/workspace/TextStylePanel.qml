import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import "../theme"
import "../components"

// TEXT STYLE: the gallery (every style drawn LIVE on the current video frame), then Font, Color, Effects,
// Animation and Position. Every control changes the picture at once; letting go makes one History step.
Rectangle {
    id: panel
    objectName: "textStylePanel"
    color: Theme.chrome
    Accessible.role: Accessible.Pane
    Accessible.name: qsTr("Text style")
    readonly property var st: captionsCtl.style
    function set(name, value) { captionsCtl.setStyle(name, value) }
    function commit(name) { captionsCtl.commitStyle(name) }
    // The text box of the caption on screen (the same as the box on the picture)
    readonly property real now: workspace.frameIndex / Math.max(1, workspace.fps)
    // (only while the panel is on screen: the layout runs on every frame of a playing video; {} when hidden or no video)
    readonly property var box: visible ? captionsCtl.boxAt(now, captionsCtl.boxVersion) : ({})
    function setBox(changes) { if (box.index !== undefined) captionsCtl.setBox(changes, box.index, box.own === true) }
    function commitBox(what) { captionsCtl.commitBox(what) }
    function showPosition() { showSection(positionSection) }
    // Scroll a section into view (screenshots, and the gallery's own links)
    function showSection(item) { scroll.contentY = Math.max(0, Math.min(item.y + col.y - 8, scroll.contentHeight - scroll.height)) }
    function showEffects() { showSection(effectsSection) }
    onVisibleChanged: if (visible) styleStudio.refreshGallery()
    Connections {
        target: workspace
        function onFrameArrived() { if (panel.visible) refreshTimer.restart() }
    }
    Connections { target: captionsCtl; function onStylesChanged() { styleStudio.refreshGallery() } }
    Timer { id: refreshTimer; interval: 400; onTriggered: styleStudio.refreshGallery() }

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
            spacing: 24

            Txt {
                visible: !captionsCtl.hasCaptions
                width: parent.width
                text: qsTr("Make captions first (TRANSCRIPT). The styles show on the video as soon as there are captions.")
                wrapMode: Text.WordWrap
                elide: Text.ElideNone
                color: Theme.text3
                font.pixelSize: Theme.smallSize
            }

            // ---------- GALLERY ----------
            Section {
                title: qsTr("Styles")
                Grid {
                    id: gallery
                    width: parent.width
                    columns: 2
                    spacing: 8
                    Repeater {
                        model: captionsCtl.presets
                        delegate: Rectangle {
                            id: tile
                            required property var modelData
                            required property int index
                            readonly property bool chosen: panel.st.name === modelData.name
                            width: (gallery.width - 8) / 2
                            height: thumb.height + tileName.implicitHeight + 12   // the name wraps (bigger text sizes)
                            radius: Theme.radius
                            color: Theme.panel
                            border.width: chosen ? 2 : 1
                            border.color: chosen ? Theme.accent : (tileArea.containsMouse || activeFocus ? Theme.borderStrong : Theme.border)
                            activeFocusOnTab: true
                            Accessible.role: Accessible.Button
                            Accessible.name: qsTr("Style ") + modelData.name + (chosen ? qsTr(", chosen") : "")
                            Keys.onReturnPressed: captionsCtl.applyPreset(modelData.name)
                            Keys.onEnterPressed: captionsCtl.applyPreset(modelData.name)
                            Keys.onSpacePressed: captionsCtl.applyPreset(modelData.name)
                            FocusRing { target: tile; shown: tile.activeFocus }
                            Image {
                                id: thumb
                                x: 2; y: 2
                                width: parent.width - 4
                                height: width * 9 / 16
                                source: "image://thumbs/style" + tile.index + "?v=" + styleStudio.galleryVersion
                                fillMode: Image.PreserveAspectCrop
                                cache: false
                                asynchronous: true
                            }
                            Skeleton { anchors.fill: thumb; visible: thumb.status !== Image.Ready; radius: 0 }
                            Txt {
                                id: tileName
                                anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 4; leftMargin: 8 }
                                wrapMode: Text.Wrap
                                elide: Text.ElideNone
                                text: tile.modelData.name + (tile.modelData.mine ? qsTr("  ·  mine") : "")
                                font.pixelSize: Theme.tinySize
                                color: tile.chosen ? Theme.text : Theme.text2
                            }
                            MouseArea {
                                id: tileArea
                                anchors.fill: parent
                                hoverEnabled: true
                                acceptedButtons: Qt.LeftButton | Qt.RightButton
                                cursorShape: Qt.PointingHandCursor
                                onClicked: (m) => {
                                    if (m.button === Qt.RightButton && tile.modelData.mine) { mineMenu.name = tile.modelData.name; mineMenu.popup() }
                                    else captionsCtl.applyPreset(tile.modelData.name)
                                }
                            }
                            // Hover: a bigger preview, left of the panel, always inside the window
                            Popup {
                                visible: tileArea.containsMouse && thumb.status === Image.Ready
                                parent: Overlay.overlay
                                readonly property point at: visible ? tile.mapToItem(null, 0, 0) : Qt.point(0, 0)
                                x: Math.max(8, at.x - width - 12)
                                y: Math.max(8, Math.min(at.y - 40, (parent ? parent.height : 0) - height - 8))
                                width: Math.min(400, Math.max(160, at.x - 20))
                                height: (width - 8) * 9 / 16 + 8
                                padding: 4
                                closePolicy: Popup.NoAutoClose
                                background: Rectangle { color: Theme.popup; radius: Theme.radiusPanel; border.width: 1; border.color: Theme.borderStrong }
                                contentItem: Image { source: thumb.source; fillMode: Image.PreserveAspectFit; cache: false }
                            }
                        }
                    }
                }
                // Wraps onto a second line in a narrow panel (a Row ran past the panel and cut EXPORT off)
                Flow {
                    objectName: "styleActions"
                    width: parent.width
                    spacing: 8
                    QuietButton { text: qsTr("Save as my style"); compact: true; onClicked: { nameDialog.mode = "save"; nameDialog.open() } }
                    QuietButton { text: qsTr("Import"); compact: true; onClicked: importDialog.open() }
                    QuietButton { objectName: "styleExport"; text: qsTr("Export"); compact: true; onClicked: exportDialog.open() }
                }
            }

            // ---------- FONT ----------
            Section {
                title: qsTr("Font")
                FontPicker {
                    objectName: "fontPicker"
                    width: parent.width
                    family: panel.st.font
                    sample: captionsCtl.blocks.length ? captionsCtl.blocks[0].text.replace(/\n/g, " ") : qsTr("Your caption looks like this")
                    onPicked: (f) => { panel.set("font", f); panel.commit(qsTr("font")) }
                }
                Segmented {
                    width: parent.width
                    name: qsTr("Weight")
                    readonly property var faces: styleStudio.fontFaces(panel.st.font)
                    options: faces.weights.map(w => ({100: qsTr("Thin"), 200: qsTr("XLight"), 300: qsTr("Light"), 400: qsTr("Regular"), 500: qsTr("Medium"), 600: qsTr("Semi"), 700: qsTr("Bold"), 800: qsTr("XBold"), 900: qsTr("Black")})[w] || String(w)).slice(0, 5)
                    values: faces.weights.slice(0, 5)
                    value: panel.st.weight
                    onPicked: (v) => { panel.set("weight", v); panel.commit(qsTr("weight")) }
                }
                AppSwitch {
                    width: parent.width
                    text: qsTr("Italic")
                    enabled: styleStudio.fontFaces(panel.st.font).italic || panel.st.italic
                    checked: panel.st.italic
                    onToggled: { panel.set("italic", checked); panel.commit(qsTr("italic")) }
                }
                StyleSlider { name: "size"; label: qsTr("Size"); from: 0.025; to: 0.12; step: 0.005 }
                StyleSlider { name: "letter_spacing"; label: qsTr("Letter spacing"); from: -2; to: 12; step: 0.5 }
                StyleSlider { name: "line_height"; label: qsTr("Line height"); from: 0.9; to: 1.8; step: 0.05 }
                Segmented {
                    width: parent.width
                    name: qsTr("Case")
                    options: ["Aa", "AA", "aa"]
                    values: ["as_is", "upper", "lower"]
                    value: panel.st["case"]
                    onPicked: (v) => { panel.set("case", v); panel.commit(qsTr("case")) }
                }
                Segmented {
                    width: parent.width
                    name: qsTr("Alignment")
                    options: [qsTr("Left"), qsTr("Centre"), qsTr("Right")]
                    values: ["left", "center", "right"]
                    value: panel.st.align
                    onPicked: (v) => { panel.set("align", v); panel.commit(qsTr("alignment")) }
                }
            }

            // ---------- COLOR ----------
            Section {
                title: qsTr("Color")
                ColorPicker {
                    objectName: "fillColor"
                    width: parent.width
                    label: qsTr("Text")
                    value: panel.st.color
                    showOpacity: true
                    opacityValue: panel.st.opacity
                    onChanged: (hex) => panel.set("color", hex)
                    onOpacityChangedBy: (v) => panel.set("opacity", v)
                    onCommitted: panel.commit(qsTr("colour"))
                }
                AppSwitch {
                    width: parent.width
                    text: qsTr("Gradient fill")
                    checked: panel.st.gradient.length > 0
                    onToggled: { panel.set("gradient", checked ? [panel.st.color, "#2ed1bf"] : []); panel.commit(qsTr("gradient")) }
                }
                Repeater {
                    model: panel.st.gradient.length
                    delegate: ColorPicker {
                        required property int index
                        width: col.width
                        label: qsTr("Stop ") + (index + 1)
                        value: panel.st.gradient[index]
                        onChanged: (hex) => { const g = panel.st.gradient.slice(); g[index] = hex; panel.set("gradient", g) }
                        onCommitted: panel.commit(qsTr("gradient"))
                    }
                }
                Row {
                    visible: panel.st.gradient.length > 0
                    spacing: 8
                    QuietButton {
                        text: panel.st.gradient.length < 3 ? qsTr("Add a stop") : qsTr("Remove a stop")
                        compact: true
                        onClicked: { const g = panel.st.gradient.slice(); if (g.length < 3) g.push("#ffffff"); else g.pop(); panel.set("gradient", g); panel.commit(qsTr("gradient")) }
                    }
                }
                StyleSlider { visible: panel.st.gradient.length > 0; name: "gradient_angle"; label: qsTr("Gradient angle"); from: 0; to: 360; step: 5 }
            }

            // ---------- EFFECTS (each one stacks on the others) ----------
            Section {
                id: effectsSection
                title: qsTr("Effects")
                SubTitle { text: qsTr("Outline") }
                StyleSlider { name: "outline"; label: qsTr("Width"); from: 0; to: 12; step: 0.5 }
                ColorPicker { width: parent.width; label: qsTr("Colour"); value: panel.st.outline_color; onChanged: (h) => panel.set("outline_color", h); onCommitted: panel.commit(qsTr("outline")) }
                AppSwitch { width: parent.width; text: qsTr("Inside the letters"); checked: panel.st.outline_inside; onToggled: { panel.set("outline_inside", checked); panel.commit(qsTr("outline")) } }

                SubTitle { text: qsTr("Drop shadow") }
                StyleSlider { name: "shadow"; label: qsTr("Blur"); from: 0; to: 30; step: 1 }
                StyleSlider { name: "shadow_dx"; label: qsTr("Offset across"); from: -20; to: 20; step: 1 }
                StyleSlider { name: "shadow_dy"; label: qsTr("Offset down"); from: -20; to: 20; step: 1 }
                ColorPicker { width: parent.width; label: qsTr("Colour"); value: panel.st.shadow_color; showOpacity: true; opacityValue: panel.st.shadow_opacity
                    onChanged: (h) => panel.set("shadow_color", h); onOpacityChangedBy: (v) => panel.set("shadow_opacity", v); onCommitted: panel.commit(qsTr("shadow")) }

                SubTitle { text: qsTr("Glow") }
                StyleSlider { name: "glow"; label: qsTr("Size"); from: 0; to: 40; step: 1 }
                ColorPicker { width: parent.width; label: qsTr("Colour"); value: panel.st.glow_color; showOpacity: true; opacityValue: panel.st.glow_opacity
                    onChanged: (h) => panel.set("glow_color", h); onOpacityChangedBy: (v) => panel.set("glow_opacity", v); onCommitted: panel.commit(qsTr("glow")) }

                SubTitle { text: qsTr("Background") }
                Segmented {
                    width: parent.width
                    name: qsTr("Background")
                    options: [qsTr("None"), qsTr("Bar"), qsTr("Box"), qsTr("Pill"), qsTr("Band")]
                    values: ["none", "bar", "rounded", "pill", "band"]
                    value: panel.st.box
                    onPicked: (v) => { panel.set("box", v); panel.commit(qsTr("background")) }
                }
                StyleSlider { visible: panel.st.box !== "none"; name: "box_padding"; label: qsTr("Padding"); from: 0; to: 40; step: 1 }
                StyleSlider { visible: panel.st.box === "rounded"; name: "box_radius"; label: qsTr("Corner radius"); from: 0; to: 30; step: 1 }
                ColorPicker { visible: panel.st.box !== "none"; width: parent.width; label: qsTr("Colour"); value: panel.st.box_color; showOpacity: true; opacityValue: panel.st.box_opacity
                    onChanged: (h) => panel.set("box_color", h); onOpacityChangedBy: (v) => panel.set("box_opacity", v); onCommitted: panel.commit(qsTr("background")) }

                SubTitle { text: qsTr("3D") }
                StyleSlider { name: "extrude"; label: qsTr("Depth"); from: 0; to: 16; step: 1 }
                StyleSlider { visible: panel.st.extrude > 0; name: "extrude_angle"; label: qsTr("Angle"); from: 0; to: 360; step: 5 }
                ColorPicker { visible: panel.st.extrude > 0; width: parent.width; label: qsTr("Colour"); value: panel.st.extrude_color
                    onChanged: (h) => panel.set("extrude_color", h); onCommitted: panel.commit(qsTr("3D")) }

                SubTitle { text: qsTr("The word being spoken") }
                Segmented {
                    width: parent.width
                    name: qsTr("The word being spoken")
                    options: [qsTr("Plain"), qsTr("Colour"), qsTr("Box")]
                    values: ["none", "color", "box"]
                    value: panel.st.highlight
                    onPicked: (v) => { panel.set("highlight", v); panel.commit(qsTr("highlight")) }
                }
                ColorPicker { visible: panel.st.highlight !== "none"; width: parent.width; label: qsTr("Colour"); value: panel.st.highlight_color
                    onChanged: (h) => panel.set("highlight_color", h); onCommitted: panel.commit(qsTr("highlight")) }
            }

            // ---------- ANIMATION (burned-in captions only) ----------
            Section {
                title: qsTr("Animation")
                Segmented {
                    width: parent.width
                    name: qsTr("Animation")
                    options: [qsTr("None"), qsTr("Fade"), qsTr("Pop line"), qsTr("Pop word")]
                    values: ["none", "fade", "pop_line", "pop_word"]
                    value: panel.st.animation
                    onPicked: (v) => { panel.set("animation", v); panel.commit(qsTr("animation")) }
                }
                Segmented {
                    width: parent.width
                    name: qsTr("More animations")
                    options: [qsTr("Typewriter"), qsTr("Slide up"), qsTr("Bounce")]
                    values: ["typewriter", "slide_up", "bounce"]
                    value: panel.st.animation
                    onPicked: (v) => { panel.set("animation", v); panel.commit(qsTr("animation")) }
                }
                StyleSlider { visible: panel.st.animation !== "none"; name: "speed"; label: qsTr("Speed"); from: 0.25; to: 3; step: 0.25 }
                Note { text: qsTr("Animations are drawn into the video (burned in). Caption tracks and .srt files show plain text. With animations off in the system settings, the preview shows the last frame of each animation; the export always animates.") }
            }

            // ---------- POSITION & SIZE (the text box; also dragged on the picture) ----------
            Section {
                id: positionSection
                title: qsTr("Position & size")
                Segmented {
                    width: parent.width
                    name: qsTr("Position")
                    options: [qsTr("Bottom"), qsTr("Top"), qsTr("Custom")]
                    values: ["bottom", "top", "custom"]
                    value: panel.box.custom ? "custom" : panel.st.position
                    onPicked: (v) => {
                        if (v === "custom") { panel.setBox({"x": panel.box.x, "y": panel.box.y}); panel.commitBox(qsTr("position")) }
                        else { panel.set("position", v); panel.commit(qsTr("position")) }
                    }
                }
                // X Y W H as parts of the frame (shown in %); drag a number or type it
                Grid {
                    id: boxFields
                    columns: col.width >= Theme.px(64) * 4 + 24 ? 4 : 2   // two rows when "100.0%" would not fit
                    columnSpacing: 8
                    rowSpacing: 8
                    Repeater {
                        model: [["x", qsTr("X")], ["y", qsTr("Y")], ["w", qsTr("W")], ["h", qsTr("H")]]
                        delegate: Column {
                            required property var modelData
                            spacing: 4
                            Txt { text: modelData[1]; font.pixelSize: Theme.tinySize; color: Theme.text3 }
                            ScrubField {
                                width: (col.width - 8 * (boxFields.columns - 1)) / boxFields.columns
                                name: qsTr("Caption box ") + modelData[1]
                                value: (panel.box[modelData[0]] || 0) * 100
                                from: modelData[0] === "w" ? 8 : modelData[0] === "h" ? 4 : 0
                                to: 100
                                step: 0.5
                                decimals: 1
                                suffix: "%"
                                onMoved: (v) => { const ch = {}; ch[modelData[0]] = v / 100; panel.setBox(ch) }
                                onCommitted: panel.commitBox(qsTr("size"))
                            }
                        }
                    }
                }
                Row {
                    spacing: 8
                    Column {
                        spacing: 4
                        Txt { text: qsTr("Rotation"); font.pixelSize: Theme.tinySize; color: Theme.text3 }
                        ScrubField {
                            width: (col.width - 24) / 4
                            name: qsTr("Rotation")
                            value: panel.box.rotation || 0
                            from: -180; to: 180; step: 1; decimals: 0
                            suffix: "°"
                            onMoved: (v) => panel.setBox({"rotation": v})
                            onCommitted: panel.commitBox(qsTr("rotation"))
                        }
                    }
                    QuietButton { anchors.bottom: parent.bottom; text: qsTr("Fit the text"); compact: true
                        enabled: panel.box.fixedHeight === true
                        tip: qsTr("The box is as tall as the text")
                        onClicked: { panel.setBox({"h": 0}); panel.commitBox(qsTr("size")) } }
                }
                Flow {
                    width: parent.width
                    spacing: 8
                    QuietButton { text: qsTr("Centre horizontally"); compact: true
                        onClicked: { panel.setBox({"x": 0.5}); panel.commitBox(qsTr("move")) } }
                    QuietButton { text: qsTr("Centre vertically"); compact: true
                        onClicked: { panel.setBox({"y": 0.5}); panel.commitBox(qsTr("move")) } }
                    QuietButton { text: qsTr("Reset"); compact: true
                        tip: panel.box.own ? qsTr("Back to the shared box") : qsTr("Back to the bottom of the picture")
                        onClicked: { if (panel.box.index !== undefined) captionsCtl.resetBox(panel.box.index) } }
                }
                Txt { text: qsTr("Text in the box"); font.pixelSize: Theme.smallSize; color: Theme.text2 }
                Segmented {
                    width: parent.width
                    name: qsTr("Text in the box, up and down")
                    options: [qsTr("Top"), qsTr("Middle"), qsTr("Bottom")]
                    values: ["top", "middle", "bottom"]
                    value: panel.box.valign || "middle"
                    onPicked: (v) => { panel.setBox({"valign": v}); panel.commitBox(qsTr("alignment")) }
                }
                AppSwitch {
                    width: parent.width
                    text: qsTr("Apply to this caption only")
                    enabled: panel.box.index >= 0
                    checked: panel.box.own === true
                    onToggled: checked ? captionsCtl.boxThisCaption(panel.box.index) : captionsCtl.resetBox(panel.box.index)
                }
                AppSwitch { width: parent.width; visible: !panel.box.custom; text: qsTr("Move up off redacted faces"); checked: panel.st.avoid_faces
                    onToggled: { panel.set("avoid_faces", checked); panel.commit(qsTr("position")) } }
                Note { text: studio.keyWords(qsTr("Drag the box on the picture to move it. Drag a square to change its size (hold Alt to make the text grow with it). Drag the round handle to turn it. Hold Ctrl to move it without snapping.")) }
                Note { visible: panel.box.custom === true; text: qsTr("A box you place stays where you put it, also over a face. The picture shows \"Covers a redaction\" when it does.") }
            }
        }
    }

    // ---------- pieces ----------
    component Section: Column {
        property string title
        default property alias items: inner.data
        width: col.width
        spacing: 12
        Caps { text: parent.title; color: Theme.text2; width: parent.width; wrapMode: Text.Wrap }
        Column { id: inner; width: parent.width; spacing: 12 }
    }
    component SubTitle: Txt { font.pixelSize: Theme.smallSize; font.bold: true; color: Theme.text; topPadding: 4 }
    component Note: Txt { width: col.width; wrapMode: Text.WordWrap; elide: Text.ElideNone; font.pixelSize: Theme.tinySize; color: Theme.text3 }
    component StyleSlider: Column {
        id: ss
        property string name
        property string label
        property real from: 0
        property real to: 1
        property real step: 0.01
        width: col.width
        spacing: 4
        Item {
            width: parent.width
            height: 24
            Txt { text: ss.label; font.pixelSize: Theme.smallSize; color: Theme.text2; anchors.verticalCenter: parent.verticalCenter }
            ScrubField {
                anchors.right: parent.right
                name: ss.label
                value: panel.st[ss.name]
                from: ss.from
                to: ss.to
                step: ss.step
                onMoved: (v) => panel.set(ss.name, v)
                onCommitted: panel.commit(ss.label)
            }
        }
        AppSlider {
            width: parent.width
            from: ss.from
            to: ss.to
            stepSize: ss.step
            value: panel.st[ss.name]
            onMoved: panel.set(ss.name, value)
            onCommitted: panel.commit(ss.label)
            Accessible.name: ss.label
        }
    }

    AppMenu {
        id: mineMenu
        property string name
        AppMenuItem { text: qsTr("Rename…"); onTriggered: { nameDialog.mode = "rename"; nameDialog.old = mineMenu.name; nameDialog.open() } }
        AppMenuItem { text: qsTr("Delete"); onTriggered: captionsCtl.deleteMyStyle(mineMenu.name) }
    }
    Popup {
        id: nameDialog
        objectName: "styleNameDialog"
        property string mode: "save"
        property string old: ""
        parent: Overlay.overlay
        x: (parent.width - width) / 2
        y: (parent.height - height) / 2
        width: 360
        padding: 16
        modal: true
        focus: true
        onOpened: { nameField.text = mode === "rename" ? old : panel.st.name + qsTr(" (mine)"); nameField.forceActiveFocus(); nameField.selectAll() }
        background: Rectangle { color: Theme.popup; radius: Theme.radiusPanel; border.width: 1; border.color: Theme.borderStrong }
        contentItem: Column {
            spacing: 12
            Caps { text: nameDialog.mode === "rename" ? qsTr("Rename style") : qsTr("Save as my style") }
            TextField {
                id: nameField
                width: 328
                color: Theme.text
                font.family: Theme.font
                background: Rectangle { color: Theme.field; radius: Theme.radius; border.width: 1; border.color: Theme.border }
                Accessible.name: qsTr("Style name")
                onAccepted: okName.clicked()
            }
            PrimaryButton {
                id: okName
                text: qsTr("Save")
                onClicked: {
                    if (nameDialog.mode === "rename") captionsCtl.renameMyStyle(nameDialog.old, nameField.text)
                    else captionsCtl.saveMyStyle(nameField.text)
                    nameDialog.close()
                }
            }
        }
    }
    FileDialog {
        id: importDialog
        title: qsTr("Import styles")
        nameFilters: [qsTr("RedactStudio styles (*.json)")]
        onAccepted: studio.say(captionsCtl.importStyles(selectedFile.toString()))
    }
    FileDialog {
        id: exportDialog
        title: qsTr("Export my styles")
        fileMode: FileDialog.SaveFile
        defaultSuffix: "json"
        nameFilters: [qsTr("RedactStudio styles (*.json)")]
        onAccepted: { const e = captionsCtl.exportStyles(selectedFile.toString()); if (e) studio.say(e) }
    }
}
