import QtQuick
import QtQuick.Controls.Basic
import "../theme"

// A colour control: a swatch with the colour's name; it opens a picker with the app's swatches first, a saturation /
// value square and a hue slider, hex and R / G / B fields, opacity (optional), recent colours and an eyedropper
// (a colour from the video frame). Keyboard: Tab between parts; arrows move the square's point and the hue.
Item {
    id: root
    property string label
    property color value: "#ffffff"
    property real opacityValue: 1.0
    property bool showOpacity: false
    signal changed(string hex)                 // while choosing
    signal opacityChangedBy(real value)
    signal committed()                          // one History step
    function openPopup() { pickerPopup.open() }
    implicitWidth: 240
    implicitHeight: 28
    Accessible.role: Accessible.Button
    Accessible.name: label + qsTr(", colour ") + root.value.toString()

    readonly property var swatches: ["#000000", "#ffffff", "#0b7268", "#2ed1bf", "#fff6e8", "#ffe14d", "#ff5f6d",
                                     "#ffc371", "#2bd4ff", "#ff2bd6", "#3ddc84", "#7a7a7a"]
    property var recent: []
    function remember(hex) {
        const r = [hex].concat(recent.filter(x => x !== hex)).slice(0, 8)
        recent = r
        studio.setPref("recent_colors", r)
    }
    Component.onCompleted: { const r = studio.pref("recent_colors"); if (r) recent = r }

    // "#rrggbb" from a colour. Qt writes a colour with alpha as "#aarrggbb": the RGB part is characters 3 to 8.
    // (This picker has no alpha of its own: the opacity field does that job.)
    function hexOf(c) {
        const t = c.toString()
        return t.length === 9 ? "#" + t.substring(3, 9) : t.substring(0, 7)
    }

    Txt { text: root.label; font.pixelSize: Theme.smallSize; color: Theme.text2; anchors.verticalCenter: parent.verticalCenter }
    Rectangle {
        id: swatch
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        width: 96
        height: 24
        radius: Theme.radius
        color: Theme.field
        border.width: 1
        border.color: swatchArea.containsMouse || root.activeFocus ? Theme.borderStrong : Theme.border
        Rectangle { x: 4; y: 4; width: 16; height: 16; radius: 3; color: root.value; border.width: 1; border.color: Theme.fg(0.3) }
        Txt { x: 26; anchors.verticalCenter: parent.verticalCenter; text: root.hexOf(root.value).toUpperCase(); numbers: true; font.pixelSize: Theme.tinySize }
        MouseArea { id: swatchArea; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: pickerPopup.open() }
    }
    activeFocusOnTab: true
    Keys.onReturnPressed: pickerPopup.open()
    Keys.onEnterPressed: pickerPopup.open()
    Keys.onSpacePressed: pickerPopup.open()
    FocusRing { target: swatch; shown: root.activeFocus }

    Popup {
        id: pickerPopup
        parent: Overlay.overlay
        x: Math.max(8, Math.min((parent ? parent.width : 800) - width - 8, root.mapToItem(null, 0, 0).x - width + root.width))
        y: Math.max(8, Math.min((parent ? parent.height : 600) - height - 8, root.mapToItem(null, 0, 0).y + root.height + 4))
        width: 272
        padding: 12
        modal: false
        focus: true
        // While the eyedropper waits, a click on the picture is the colour: it must not close the popup first
        closePolicy: canvasPick.active ? Popup.CloseOnEscape : (Popup.CloseOnEscape | Popup.CloseOnPressOutside)
        // One History step, and only when something changed
        property string before: ""
        property real opacityBefore: 1
        onClosed: {
            canvasPick.active = false     // closed while picking (Esc, or the popup's own close): stop the eyedropper
            if (root.hexOf(root.value) === before && root.opacityValue === opacityBefore) return
            root.remember(root.hexOf(root.value))
            root.committed()
        }
        onOpened: {
            before = root.hexOf(root.value); opacityBefore = root.opacityValue
            const c = root.value; h = c.hsvHue < 0 ? 0 : c.hsvHue; s = c.hsvSaturation; v = c.hsvValue; square.forceActiveFocus()
        }
        property real h: 0
        property real s: 0
        property real v: 1
        function emit() { const c = Qt.hsva(h, s, v, 1); root.changed(root.hexOf(c)) }
        background: Rectangle { color: Theme.popup; radius: Theme.radiusPanel; border.width: 1; border.color: Theme.borderStrong }
        contentItem: Column {
            spacing: 12
            // the app's swatches first, then recent colours
            Flow {
                width: 248
                spacing: 8
                Repeater {
                    model: root.swatches.concat(root.recent.filter(x => root.swatches.indexOf(x) < 0))
                    delegate: Rectangle {
                        required property string modelData
                        width: 20; height: 20; radius: Theme.radius - 2   // (clicked over 24 x 24: its mouse area reaches 2 px out)
                        color: modelData
                        border.width: root.hexOf(root.value) === modelData ? 2 : 1
                        border.color: root.hexOf(root.value) === modelData ? Theme.ink : Theme.fg(0.25)
                        activeFocusOnTab: true
                        Accessible.role: Accessible.Button
                        Accessible.name: modelData
                        Keys.onReturnPressed: root.changed(modelData)
                        Keys.onEnterPressed: root.changed(modelData)
                        Keys.onSpacePressed: root.changed(modelData)
                        FocusRing { target: parent; shown: parent.activeFocus }
                        MouseArea { anchors.fill: parent; anchors.margins: -2; cursorShape: Qt.PointingHandCursor; onClicked: root.changed(parent.modelData) }
                    }
                }
            }
            // Saturation / value square
            Rectangle {
                id: square
                width: 248
                height: 140
                radius: Theme.radius - 2
                color: Qt.hsva(pickerPopup.h, 1, 1, 1)
                activeFocusOnTab: true
                Accessible.role: Accessible.Slider
                Accessible.name: qsTr("Saturation and brightness")
                Rectangle { anchors.fill: parent; radius: Theme.radius - 2; gradient: Gradient { orientation: Gradient.Horizontal; GradientStop { position: 0; color: "#ffffff" } GradientStop { position: 1; color: "transparent" } } }
                Rectangle { anchors.fill: parent; radius: Theme.radius - 2; gradient: Gradient { GradientStop { position: 0; color: "transparent" } GradientStop { position: 1; color: "#000000" } } }
                Rectangle {
                    x: pickerPopup.s * parent.width - 7
                    y: (1 - pickerPopup.v) * parent.height - 7
                    width: 14; height: 14; radius: 7
                    color: "transparent"
                    border.width: 2
                    border.color: pickerPopup.v > 0.5 ? "#000000" : "#ffffff"
                }
                FocusRing { target: square; shown: square.activeFocus }
                Keys.onLeftPressed: { pickerPopup.s = Math.max(0, pickerPopup.s - 0.02); pickerPopup.emit() }
                Keys.onRightPressed: { pickerPopup.s = Math.min(1, pickerPopup.s + 0.02); pickerPopup.emit() }
                Keys.onUpPressed: { pickerPopup.v = Math.min(1, pickerPopup.v + 0.02); pickerPopup.emit() }
                Keys.onDownPressed: { pickerPopup.v = Math.max(0, pickerPopup.v - 0.02); pickerPopup.emit() }
                MouseArea {
                    anchors.fill: parent
                    function at(m) { pickerPopup.s = Math.max(0, Math.min(1, m.x / width)); pickerPopup.v = 1 - Math.max(0, Math.min(1, m.y / height)); pickerPopup.emit() }
                    onPressed: (m) => at(m)
                    onPositionChanged: (m) => { if (pressed) at(m) }
                }
            }
            // Hue
            Rectangle {
                id: hue
                width: 248
                height: 14                  // (dragged over 24 px: its mouse area reaches 5 px out)
                radius: 7
                activeFocusOnTab: true
                Accessible.role: Accessible.Slider
                Accessible.name: qsTr("Hue")
                gradient: Gradient {
                    orientation: Gradient.Horizontal
                    GradientStop { position: 0.0; color: "#ff0000" } GradientStop { position: 0.17; color: "#ffff00" }
                    GradientStop { position: 0.33; color: "#00ff00" } GradientStop { position: 0.5; color: "#00ffff" }
                    GradientStop { position: 0.67; color: "#0000ff" } GradientStop { position: 0.83; color: "#ff00ff" }
                    GradientStop { position: 1.0; color: "#ff0000" }
                }
                Rectangle { x: pickerPopup.h * parent.width - 6; y: -2; width: 12; height: 18; radius: 3; color: "transparent"; border.width: 2; border.color: "#ffffff" }
                FocusRing { target: hue; shown: hue.activeFocus }
                Keys.onLeftPressed: { pickerPopup.h = Math.max(0, pickerPopup.h - 0.01); pickerPopup.emit() }
                Keys.onRightPressed: { pickerPopup.h = Math.min(1, pickerPopup.h + 0.01); pickerPopup.emit() }
                MouseArea {
                    anchors.fill: parent
                    anchors.topMargin: -5
                    anchors.bottomMargin: -5
                    function at(m) { pickerPopup.h = Math.max(0, Math.min(1, m.x / width)); pickerPopup.emit() }
                    onPressed: (m) => at(m)
                    onPositionChanged: (m) => { if (pressed) at(m) }
                }
            }
            // Hex and R G B
            Row {
                spacing: 8
                Field {
                    id: hexField
                    width: 88
                    label: qsTr("Hex")
                    text: root.hexOf(root.value).toUpperCase()
                    onEdited: (t) => { const x = t.startsWith("#") ? t : "#" + t; if (/^#[0-9a-fA-F]{6}$/.test(x)) root.changed(x.toLowerCase()) }
                }
                Repeater {
                    model: [["R", "r"], ["G", "g"], ["B", "b"]]
                    delegate: Field {
                        required property var modelData
                        width: 44
                        label: modelData[0]
                        text: String(Math.round(root.value[modelData[1]] * 255))
                        onEdited: (t) => {
                            const n = Math.max(0, Math.min(255, parseInt(t) || 0)) / 255
                            const c = root.value
                            const r = modelData[1] === "r" ? n : c.r, g = modelData[1] === "g" ? n : c.g, b = modelData[1] === "b" ? n : c.b
                            root.changed(root.hexOf(Qt.rgba(r, g, b, 1)))
                        }
                    }
                }
            }
            // Opacity
            Row {
                visible: root.showOpacity
                spacing: 8
                Txt { text: qsTr("Opacity"); font.pixelSize: Theme.smallSize; color: Theme.text2; anchors.verticalCenter: parent.verticalCenter; width: 64 }
                AppSlider {
                    width: 176
                    from: 0; to: 1; stepSize: 0.05
                    value: root.opacityValue
                    onMoved: root.opacityChangedBy(value)
                    Accessible.name: qsTr("Opacity")
                }
            }
            // Eyedropper: take a colour from the video frame
            QuietButton {
                text: canvasPick.active ? qsTr("Click the picture…") : qsTr("Pick from the video")
                iconName: "eye"
                compact: true
                onClicked: canvasPick.active = !canvasPick.active
            }
        }
    }

    // While picking: the next click on the picture gives its colour (QML in the workspace reads this flag)
    // (the eyedropper's waiting flag follows this flag at every change, so it is never left on)
    QtObject {
        id: canvasPick
        property bool active: false
        onActiveChanged: captionsEyedropper.waiting = active
    }
    Connections {
        target: canvasPick.active ? captionsEyedropper : null
        function onPicked(fx, fy) {
            const hex = styleStudio.pickColor(fx, fy)
            canvasPick.active = false
            if (!hex) return
            // a picked colour is one step, like a colour chosen in the picker (remembered too)
            pickerPopup.before = root.hexOf(Qt.color(hex))
            root.changed(hex)
            root.remember(hex)
            root.committed()
        }
    }

    component Field: Column {
        id: fld
        property string label
        property alias text: input.text
        signal edited(string t)
        spacing: 2
        Txt { text: fld.label; font.pixelSize: Theme.tinySize; color: Theme.text3 }
        TextField {
            id: input
            width: fld.width
            height: 24
            padding: 4
            color: Theme.text
            font.family: Theme.font
            font.pixelSize: Theme.smallSize
            selectByMouse: true
            background: Rectangle { color: Theme.field; radius: Theme.radius - 2; border.width: 1; border.color: input.activeFocus ? Theme.borderStrong : Theme.border }
            Accessible.name: fld.label
            onEditingFinished: fld.edited(text)
        }
    }
}
