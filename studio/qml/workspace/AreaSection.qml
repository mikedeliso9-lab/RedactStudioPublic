import QtQuick
import "../theme"
import "../components"

// AREA (in PROPERTIES while an area is selected): its place and size (picture pixels: drag on a number or type),
// rotation, shape (Oval or Rectangle, with rounded corners), its own style or the shared one, on videos "Follow this
// area" and its time, and Duplicate (Ctrl D) and Delete. Every change is one History step;
// the values are stored as parts of the picture (engine/areas.py), so they stay right at any resolution.
Column {
    id: sec
    readonly property var info: workspace.areaInfo
    readonly property bool has: info.id !== undefined
    readonly property int areaId: has ? info.id : -1
    readonly property real pw: has ? info.pictureW : 1
    readonly property real ph: has ? info.pictureH : 1
    visible: has
    spacing: 12
    Accessible.role: Accessible.Grouping
    Accessible.name: has ? info.description : ""

    // Strength and Hardened are not used by the opaque styles (Solid, Sticker)
    readonly property bool strengthUsed: has && info.ownStyle !== "solid" && info.ownStyle !== "sticker"

    function set(changes) { workspace.setArea(areaId, changes) }
    function commit(what) { workspace.commitArea(areaId, what) }
    function tc(frame) {
        const s = Math.floor(frame / Math.max(1, workspace.fps))
        return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0")
    }

    Item {
        width: parent.width
        height: 20
        Caps { text: sec.has ? sec.info.label : ""; color: Theme.text2; anchors.verticalCenter: parent.verticalCenter }
        Txt {
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            numbers: true
            font.pixelSize: Theme.tinySize
            color: Theme.text3
            text: sec.has ? qsTr("%1 of %2").arg(sec.info.index + 1).arg(sec.info.count) : ""
        }
    }

    // X, Y, Width, Height: picture pixels (the centre for X and Y)
    Grid {
        columns: 2
        columnSpacing: 12
        rowSpacing: 8
        width: parent.width
        Repeater {
            model: [
                {"key": "x", "label": qsTr("X"), "scale": sec.pw},
                {"key": "y", "label": qsTr("Y"), "scale": sec.ph},
                {"key": "w", "label": qsTr("Width"), "scale": sec.pw},
                {"key": "h", "label": qsTr("Height"), "scale": sec.ph}
            ]
            delegate: Item {
                required property var modelData
                width: (sec.width - 12) / 2
                height: 24
                Txt { text: modelData.label; font.pixelSize: Theme.smallSize; color: Theme.text2; anchors.verticalCenter: parent.verticalCenter }
                ScrubField {
                    anchors.right: parent.right
                    width: Math.max(72, implicitWidth)
                    name: modelData.label
                    value: sec.has ? sec.info[modelData.key] * modelData.scale : 0
                    from: modelData.key === "w" || modelData.key === "h" ? 8 : -modelData.scale
                    to: modelData.scale * 2
                    step: 1
                    decimals: 0
                    suffix: qsTr(" px")
                    onMoved: (v) => { const ch = {}; ch[modelData.key] = v / modelData.scale; sec.set(ch) }
                    onCommitted: sec.commit(modelData.key === "w" || modelData.key === "h" ? qsTr("size") : qsTr("move"))
                }
            }
        }
    }
    Item {
        width: parent.width
        height: 24
        Txt { text: qsTr("Rotation"); font.pixelSize: Theme.smallSize; color: Theme.text2; anchors.verticalCenter: parent.verticalCenter }
        ScrubField {
            anchors.right: parent.right
            width: Math.max(72, implicitWidth)
            name: qsTr("Rotation")
            value: sec.has ? sec.info.rotation : 0
            from: -180
            to: 180
            step: 1
            decimals: 0
            suffix: qsTr("°")
            onMoved: (v) => sec.set({"rotation": v})
            onCommitted: sec.commit(qsTr("rotation"))
        }
    }

    // Shape
    Segmented {
        width: parent.width
        name: qsTr("Shape")
        options: [qsTr("Oval (O)"), qsTr("Rectangle (R)")]
        values: ["oval", "rect"]
        value: sec.has ? sec.info.shape : "oval"
        onPicked: (v) => { sec.set({"shape": v}); sec.commit(qsTr("shape")) }
    }
    Column {
        visible: sec.has && sec.info.shape === "rect"
        width: parent.width
        spacing: 8
        Item {
            width: parent.width
            height: 20
            Txt { text: qsTr("Rounded corners"); font.pixelSize: Theme.smallSize; color: Theme.text2; anchors.verticalCenter: parent.verticalCenter }
            Txt { anchors.right: parent.right; numbers: true; font.pixelSize: Theme.smallSize; text: sec.has ? Math.round(sec.info.corner * 200) + qsTr("%") : ""; anchors.verticalCenter: parent.verticalCenter }
        }
        AppSlider {
            width: parent.width
            from: 0
            to: 0.5
            stepSize: 0.01
            value: sec.has ? sec.info.corner : 0
            onMoved: sec.set({"corner": value})
            onCommitted: sec.commit(qsTr("corners"))
            Accessible.name: qsTr("Rounded corners")
        }
    }

    // Style: the shared one, or its own
    AppSwitch {
        width: parent.width
        text: qsTr("Use its own style")
        checked: sec.has && sec.info.own
        onToggled: workspace.setAreaOwn(sec.areaId, checked)
    }
    Column {
        visible: sec.has && sec.info.own
        width: parent.width
        spacing: 8
        Segmented {
            width: parent.width
            name: qsTr("Its style")
            options: [qsTr("Blur"), qsTr("Pixelate"), qsTr("Solid"), qsTr("Sticker")]
            values: ["blur", "pixelate", "solid", "sticker"]
            value: sec.has ? sec.info.ownStyle : "blur"
            onPicked: (v) => workspace.setAreaStyle(sec.areaId, "style", v)
        }
        StickerPicker {
            visible: sec.has && sec.info.ownStyle === "sticker"
            width: parent.width
            chosen: sec.has ? sec.info.ownSticker : ""
            onPicked: (id) => workspace.setAreaStyle(sec.areaId, "sticker", id)
        }
        AppSwitch {
            width: parent.width
            visible: sec.strengthUsed
            text: qsTr("Hardened")
            checked: sec.has && sec.info.ownHardened
            onToggled: workspace.setAreaStyle(sec.areaId, "hardened", checked)
        }
        Txt { visible: sec.strengthUsed; text: sec.has && sec.info.ownStyle === "pixelate" ? qsTr("Block size") : qsTr("Strength"); font.pixelSize: Theme.smallSize; color: Theme.text2 }
        AppSlider {
            visible: sec.strengthUsed
            width: parent.width
            from: sec.has && sec.info.ownStyle === "pixelate" ? 0.25 : 0.15
            to: 0.5
            stepSize: 0.01
            value: sec.has ? sec.info.ownBlur : 0.3
            onMoved: workspace.setAreaStyle(sec.areaId, "blur", value)
            onCommitted: sec.commit(qsTr("strength"))
            Accessible.name: qsTr("Strength")
        }
        Txt { text: qsTr("Edge softness"); font.pixelSize: Theme.smallSize; color: Theme.text2 }
        AppSlider {
            width: parent.width
            from: 0.02
            to: 0.4
            stepSize: 0.01
            value: sec.has ? sec.info.ownFeather : 0.15
            onMoved: workspace.setAreaStyle(sec.areaId, "feather", value)
            onCommitted: sec.commit(qsTr("edge softness"))
            Accessible.name: qsTr("Edge softness")
        }
    }

    // Videos: its time, and following what is under it
    Column {
        visible: sec.has && workspace.isVideo
        width: parent.width
        spacing: 8
        Txt {
            width: parent.width
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
            numbers: true
            font.pixelSize: Theme.smallSize
            color: Theme.text2
            text: sec.has ? qsTr("From %1 to %2 (drag the ends of its lane)").arg(sec.tc(sec.info.start)).arg(sec.tc(sec.info.end)) : ""
        }
        AppSwitch {
            width: parent.width
            text: qsTr("Follow this area")
            checked: sec.has && sec.info.follow
            onToggled: workspace.followArea(sec.areaId, checked)
        }
        Txt {
            width: parent.width
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
            font.pixelSize: Theme.tinySize
            color: Theme.text3
            text: qsTr("Moves the area with what is under it, frame by frame, on this computer. If you move it at a frame, it follows from there.")
        }
        QuietButton { fitWidth: parent.width; text: qsTr("Split at the playhead (S)"); compact: true; onClicked: workspace.splitArea(sec.areaId) }
    }

    // The area itself
    Flow {
        width: parent.width
        spacing: 8
        QuietButton { text: qsTr("Duplicate"); tip: studio.keyWords(qsTr("Ctrl D")); compact: true; iconName: "plus"; onClicked: workspace.duplicateArea(sec.areaId) }
        QuietButton { text: qsTr("Delete"); tip: qsTr("Delete"); compact: true; iconName: "trash"; onClicked: workspace.deleteArea(sec.areaId) }
    }
    Rectangle { width: parent.width; height: 1; color: Theme.border }
}
