import QtQuick
import "../theme"

// A "scrubby" number: drag left / right on it to change the value (Shift: finer), or click and type to set it.
// moved() fires live while dragging; committed() once at the end (one History step).
FocusScope {
    id: root
    property real value: 0
    property real from: 0
    property real to: 1
    property real step: 0.01
    property int decimals: 2
    property string suffix: ""
    property string name: ""
    signal moved(real value)
    signal committed()

    implicitWidth: Math.max(56, valueLabel.implicitWidth + 16)  // grows with bigger text (Windows "Make text bigger")
    implicitHeight: 24
    activeFocusOnTab: true
    Accessible.role: Accessible.SpinBox
    Accessible.name: name
    Accessible.description: valueLabel.text

    function clampStep(v) {
        v = Math.min(to, Math.max(from, v))
        return Math.round(v / step) * step
    }
    function nudge(k) { root.moved(clampStep(value + k * step)); root.committed() }
    Keys.onUpPressed: nudge(1)
    Keys.onDownPressed: nudge(-1)

    Rectangle {
        anchors.fill: parent
        radius: Theme.radius - 2
        color: editor.visible ? Theme.base : dragArea.containsMouse || dragArea.pressed ? Theme.hover : Theme.field
        border.width: 1
        border.color: editor.visible || root.activeFocus ? Theme.borderStrong : Theme.border
        Behavior on color { ColorAnimation { duration: Motion.fast } }
    }
    Txt {
        id: valueLabel
        anchors.fill: parent
        anchors.rightMargin: 8
        horizontalAlignment: Text.AlignRight
        numbers: true
        font.pixelSize: Theme.smallSize
        text: root.value.toFixed(root.decimals) + root.suffix
        visible: !editor.visible
    }
    TextInput {
        id: editor
        visible: false
        anchors.fill: parent
        anchors.rightMargin: 8
        horizontalAlignment: Text.AlignRight
        verticalAlignment: Text.AlignVCenter
        color: Theme.text
        selectionColor: Theme.accent
        selectedTextColor: Theme.textOnAccent
        font.family: Theme.font
        font.pixelSize: Theme.smallSize
        font.features: Theme.tabular
        validator: DoubleValidator { bottom: root.from; top: root.to; decimals: root.decimals }
        onAccepted: finish(true)
        onActiveFocusChanged: if (!activeFocus && visible) finish(true)
        Keys.onEscapePressed: finish(false)
        function finish(keep) {
            if (keep) {
                const v = parseFloat(text)
                if (!isNaN(v)) { root.moved(root.clampStep(v)); root.committed() }
            }
            visible = false
        }
    }
    MouseArea {
        id: dragArea
        anchors.fill: parent
        hoverEnabled: true
        enabled: !editor.visible
        cursorShape: Qt.SizeHorCursor
        property real startX: 0
        property real startValue: 0
        property bool scrubbed: false
        onPressed: (m) => { startX = m.x; startValue = root.value; scrubbed = false; root.forceActiveFocus() }
        onPositionChanged: (m) => {
            if (!pressed) return
            const dx = m.x - startX
            if (!scrubbed && Math.abs(dx) < 3) return
            scrubbed = true
            const perPixel = (root.to - root.from) / ((m.modifiers & Qt.ShiftModifier) ? 800 : 200)
            root.moved(root.clampStep(startValue + dx * perPixel))
        }
        onReleased: {
            if (scrubbed) { root.committed(); return }
            editor.text = root.value.toFixed(root.decimals)
            editor.visible = true
            editor.forceActiveFocus()
            editor.selectAll()
        }
    }
    Keys.onReturnPressed: { editor.text = root.value.toFixed(root.decimals); editor.visible = true; editor.forceActiveFocus(); editor.selectAll() }
    Keys.onEnterPressed: { editor.text = root.value.toFixed(root.decimals); editor.visible = true; editor.forceActiveFocus(); editor.selectAll() }
    FocusRing { target: root; r: Theme.radius - 2; shown: root.activeFocus && !editor.visible && !dragArea.pressed && root.keyFocus }
    property bool keyFocus: false
    onActiveFocusChanged: keyFocus = activeFocus && !dragArea.pressed
}
