import QtQuick
import "../theme"

// A segmented choice (Blur / Pixelate / Solid). The selected segment is filled with the accent, and the fill
// slides to it. Keyboard: Tab to it, Left / Right to change.
FocusScope {
    id: root
    property var options: []            // labels
    property var values: options        // what each option means
    property var value
    property string name: ""            // for screen readers
    signal picked(var value)

    readonly property int index: Math.max(0, values.indexOf(value))
    // The widest label decides: as many segments in a row as fit (all of them when they do), the rest wrap below.
    // A label is never cut, shrunk or run into its neighbour.
    FontMetrics {
        id: labelFont
        font.family: Theme.font
        font.pixelSize: Theme.buttonSize - 1
        font.bold: true
    }
    readonly property real widest: {
        // (a method call is not a dependency: read the font, so a later text size or font is measured again)
        let w = labelFont.font.pixelSize > 0 && labelFont.font.family !== null ? 0 : 0
        for (const o of options) { const t = String(o); w = Math.max(w, labelFont.advanceWidth(t) + 1.2 * t.length) }
        return w
    }
    readonly property int perRow: Math.max(1, Math.min(options.length, Math.floor((width - 4) / Math.max(1, widest + 16))))
    readonly property int rows: Math.ceil(options.length / perRow)
    readonly property real cellW: (width - 4) / perRow
    // Even one to a row too narrow (a very narrow panel, big text): the words wrap and the rows grow
    readonly property int lines: {
        let most = 1
        const room = cellW - 8
        if (widest <= room) return 1
        for (const o of options) {
            let n = 1, line = 0
            for (const word of String(o).split(" ")) {
                const w = labelFont.advanceWidth(word + " ") + 1.2 * (word.length + 1)
                if (line > 0 && line + w > room) { n++; line = w } else line += w
            }
            most = Math.max(most, n)
        }
        return most
    }
    readonly property real cellH: Math.max(24, lines * Math.ceil(labelFont.height) + 8)
    implicitHeight: rows * cellH + 4
    implicitWidth: 240
    activeFocusOnTab: true
    opacity: enabled ? 1 : 0.4          // disabled: faded, and no hover / press
    Accessible.role: Accessible.PageTabList
    Accessible.name: name

    Keys.onLeftPressed: if (index > 0) root.picked(values[index - 1])
    Keys.onRightPressed: if (index < values.length - 1) root.picked(values[index + 1])

    Rectangle {
        id: frame
        anchors.fill: parent
        radius: Theme.radius
        color: Theme.field
        border.width: 1
        border.color: Theme.border
    }
    Rectangle {
        id: thumb
        width: root.cellW
        height: root.cellH
        x: 2 + (root.index % root.perRow) * root.cellW
        y: 2 + Math.floor(root.index / root.perRow) * root.cellH
        radius: Theme.radius - 2
        color: Theme.accent
        visible: root.values.indexOf(root.value) >= 0
        Behavior on x { NumberAnimation { duration: Motion.base; easing.type: Motion.ease } }
        Behavior on y { NumberAnimation { duration: Motion.base; easing.type: Motion.ease } }
    }
    Grid {
        anchors.fill: parent
        anchors.margins: 2
        columns: root.perRow
        Repeater {
            model: root.options
            delegate: Item {
                required property int index
                required property var modelData
                width: root.cellW
                height: root.cellH
                readonly property bool chosen: root.values[index] === root.value
                Rectangle {
                    anchors.fill: parent
                    radius: Theme.radius - 2
                    color: parent.chosen ? "transparent" : area.pressed ? Theme.pressed : area.containsMouse ? Theme.hover : "transparent"
                    Behavior on color { ColorAnimation { duration: Motion.fast } }
                }
                Caps {
                    anchors.centerIn: parent
                    width: Math.min(Math.ceil(implicitWidth), parent.width - 4)
                    wrapMode: Text.Wrap
                    horizontalAlignment: Text.AlignHCenter
                    text: modelData
                    font.pixelSize: Theme.buttonSize - 1
                    font.letterSpacing: Theme.buttonSpacing
                    color: parent.chosen ? Theme.textOnAccent : Theme.text2
                    Behavior on color { ColorAnimation { duration: Motion.fast } }
                }
                MouseArea {
                    id: area
                    anchors.fill: parent
                    hoverEnabled: root.enabled
                    enabled: root.enabled
                    cursorShape: Qt.PointingHandCursor
                    onClicked: { root.viaMouse = true; root.forceActiveFocus(); root.picked(root.values[index]) }
                }
                Accessible.role: Accessible.PageTab
                Accessible.name: modelData
                Accessible.selected: chosen
            }
        }
    }
    property bool viaMouse: false
    onActiveFocusChanged: if (!activeFocus) viaMouse = false
    FocusRing { target: root; shown: root.activeFocus && !root.viaMouse }
}
