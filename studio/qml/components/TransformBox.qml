import QtQuick
import "../theme"

// THE selection box for things placed on the picture: caption text boxes and redaction areas look and behave the
// same. A thin white frame, 8 square handles, a round rotation handle above the top edge, a faint outline on
// hover, and the cursors for each. It draws and reports; its user stores the values:
//   moving(dx, dy, mods)      the box's centre moved this far (layer pixels) since the press
//   resizing(box, mods)       {cx, cy, w, h} (layer pixels): the opposite edge stays put (Alt: the centre, when
//                             altFromCentre); Shift keeps the proportions (when shiftKeepsRatio)
//   turning(degrees)          Shift: 15 degree steps; turnReset() on a double-click
//   finished(what)            "move", "size", "rotation": one History step, only after a real move (a click is not one)
//   cancelled()               the system took the mouse during a drag: the users restore what they stored before the
//                             press (the moving / resizing / turning signals above also carry the start values); no step
//   resizeStarted()           a size or a turn started (its press): users keep the values from before it
//   keyMove / keyResize / keyTurn   arrows / Alt + arrows / Ctrl + arrows (pixels; Shift: 10, or 15 degrees)
// The layer it sits in is the picture on screen; cx, cy, bw, bh are in its pixels.
Item {
    id: tb
    property real cx: 0
    property real cy: 0
    property real bw: 20
    property real bh: 20
    property real angle: 0
    property bool selected: false
    property bool shiftKeepsRatio: true
    property bool altFromCentre: true
    property real minSize: 8                       // never smaller than this on screen
    property color frameColor: Theme.markShown
    property string accessibleName: ""
    property string accessibleHelp: ""
    property bool dragging: false
    property var overrideKeys: []                   // more keys this box takes before the app's shortcuts (O, R...)
    readonly property bool hovered: moveArea.containsMouse
    // The size when a handle was pressed (users that scale something with the box need it)
    property real startW: 0
    property real startH: 0
    property real startAngle: 0                     // the turn when the knob was pressed (a cancelled turn goes back)
    default property alias content: inner.data      // drawn inside the (turned) box: the shape, the text frame
    readonly property Item boxItem: box
    signal pressedBody(var mouse)
    signal resizeStarted()
    signal moving(real dx, real dy, int mods)
    signal resizing(var r, int mods)
    signal turning(real degrees)
    signal turnReset()
    signal finished(string what)
    signal cancelled()
    signal keyMove(real dx, real dy)
    signal keyResize(real dx, real dy)
    signal keyTurn(real degrees)
    signal keyOther(var event)
    signal escapePressed()

    Item {
        id: box
        width: tb.bw
        height: tb.bh
        x: tb.cx - width / 2
        y: tb.cy - height / 2
        rotation: tb.angle
        activeFocusOnTab: true
        Accessible.role: Accessible.Graphic
        Accessible.name: tb.accessibleName
        Accessible.description: tb.accessibleHelp

        Item { id: inner; anchors.fill: parent }

        // The thin frame: faint on hover, clear when selected
        Rectangle {
            anchors.fill: parent
            color: "transparent"
            border.width: 1
            border.color: tb.frameColor
            opacity: tb.selected ? 0.95 : (moveArea.containsMouse ? 0.45 : 0)
            Behavior on opacity { NumberAnimation { duration: Motion.fast } }
        }
        FocusRing { target: box; shown: box.activeFocus && !tb.selected }

        Keys.onEscapePressed: tb.escapePressed()
        Keys.onPressed: (e) => {
            const big = (e.modifiers & Qt.ShiftModifier) !== 0
            const step = big ? 10 : 1
            const dx = e.key === Qt.Key_Left ? -step : e.key === Qt.Key_Right ? step : 0
            const dy = e.key === Qt.Key_Up ? -step : e.key === Qt.Key_Down ? step : 0
            if (!dx && !dy) { tb.keyOther(e); return }
            e.accepted = true
            if (e.modifiers & Qt.ControlModifier) tb.keyTurn((dx || dy) > 0 ? (big ? 15 : 1) : (big ? -15 : -1))
            else if (e.modifiers & Qt.AltModifier) tb.keyResize(dx, -dy)
            else tb.keyMove(dx, dy)
        }
        Keys.onShortcutOverride: (e) => {  // the arrows move the box, not the video
            if ([Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down, Qt.Key_Escape].indexOf(e.key) >= 0) e.accepted = true
            else if (tb.overrideKeys.indexOf(e.key) >= 0 && !(e.modifiers & (Qt.ControlModifier | Qt.AltModifier))) e.accepted = true
        }

        // Move
        MouseArea {
            id: moveArea
            anchors.fill: parent
            // a small box (a far-away caption, a tiny area) still takes clicks over 24 x 24 around its middle
            anchors.leftMargin: Math.min(0, (parent.width - 24) / 2)
            anchors.rightMargin: Math.min(0, (parent.width - 24) / 2)
            anchors.topMargin: Math.min(0, (parent.height - 24) / 2)
            anchors.bottomMargin: Math.min(0, (parent.height - 24) / 2)
            hoverEnabled: true
            acceptedButtons: Qt.LeftButton
            cursorShape: tb.selected ? (pressed ? Qt.ClosedHandCursor : Qt.SizeAllCursor) : Qt.PointingHandCursor
            property point start
            onPressed: (m) => {
                start = mapToItem(tb, m.x, m.y)
                tb.pressedBody(m)
            }
            onPositionChanged: (m) => {
                if (!pressed || !tb.selected) return
                const p = mapToItem(tb, m.x, m.y)
                if (!tb.dragging && Math.abs(p.x - start.x) + Math.abs(p.y - start.y) < 3) return
                tb.dragging = true
                tb.moving(p.x - start.x, p.y - start.y, m.modifiers)
            }
            onReleased: {
                if (tb.dragging) { tb.dragging = false; tb.finished("move") }
            }
            onCanceled: {   // the system took the mouse: back to the press (no step)
                if (tb.dragging) { tb.moving(0, 0, 0); tb.dragging = false; tb.cancelled() }
            }
        }

        // Eight square handles: corners and edge middles
        Repeater {
            model: [[-1, -1], [0, -1], [1, -1], [1, 0], [1, 1], [0, 1], [-1, 1], [-1, 0]]
            delegate: Rectangle {
                id: sizeHandle
                required property var modelData
                readonly property int hx: modelData[0]
                readonly property int hy: modelData[1]
                visible: tb.selected && (hx !== 0 || box.width >= 48) && (hy !== 0 || box.height >= 48)
                width: 8; height: 8
                x: (hx + 1) / 2 * box.width - 4
                y: (hy + 1) / 2 * box.height - 4
                color: Theme.markShown
                border.width: 1
                border.color: Theme.markEdge
                MouseArea {
                    anchors.fill: parent
                    anchors.margins: -8         // the square shows 8 px; it is grabbed over 24 x 24
                    // the cursor follows the handle's direction once the box is turned
                    readonly property real dir: (Math.atan2(sizeHandle.hy, sizeHandle.hx) * 180 / Math.PI + tb.angle + 360) % 180
                    cursorShape: dir < 22.5 || dir >= 157.5 ? Qt.SizeHorCursor : dir < 67.5 ? Qt.SizeFDiagCursor
                               : dir < 112.5 ? Qt.SizeVerCursor : Qt.SizeBDiagCursor
                    property point start
                    property real cx0
                    property real cy0
                    property bool moved: false      // a real move (3 px), not a click
                    onPressed: (m) => {
                        start = mapToItem(tb, m.x, m.y)
                        tb.startW = tb.bw; tb.startH = tb.bh; cx0 = tb.cx; cy0 = tb.cy
                        moved = false
                        tb.resizeStarted()
                    }
                    onPositionChanged: (m) => {
                        if (!pressed) return
                        // measured in the layer (the box itself moves while it is resized), then turned into the
                        // box's own directions
                        const p = mapToItem(tb, m.x, m.y)
                        const a0 = tb.angle * Math.PI / 180
                        const ddx = p.x - start.x, ddy = p.y - start.y
                        if (!moved) {
                            if (Math.abs(ddx) + Math.abs(ddy) < 3) return
                            moved = true
                            tb.dragging = true
                        }
                        const lx = ddx * Math.cos(a0) + ddy * Math.sin(a0), ly = -ddx * Math.sin(a0) + ddy * Math.cos(a0)
                        const hx = sizeHandle.hx, hy = sizeHandle.hy
                        const centre = tb.altFromCentre && (m.modifiers & Qt.AltModifier)
                        const grow = centre ? 2 : 1
                        const w0 = tb.startW, h0 = tb.startH
                        let w = hx ? Math.max(tb.minSize, w0 + lx * hx * grow) : w0
                        let h = hy ? Math.max(tb.minSize, h0 + ly * hy * grow) : h0
                        if (tb.shiftKeepsRatio && (m.modifiers & Qt.ShiftModifier)) {
                            const k = hx && hy ? Math.max(w / w0, h / h0) : hx ? w / w0 : h / h0
                            w = Math.max(tb.minSize, w0 * k); h = Math.max(tb.minSize, h0 * k)
                        }
                        let ncx = cx0, ncy = cy0
                        if (!centre) {  // the opposite edge stays: the centre moves half the change, along the turn
                            const a = tb.angle * Math.PI / 180
                            const mx = hx ? hx * (w - w0) / 2 : 0
                            const my = hy ? hy * (h - h0) / 2 : 0
                            ncx = cx0 + mx * Math.cos(a) - my * Math.sin(a)
                            ncy = cy0 + mx * Math.sin(a) + my * Math.cos(a)
                        }
                        tb.resizing({"cx": ncx, "cy": ncy, "w": w, "h": h, "hx": hx, "hy": hy, "cx0": cx0, "cy0": cy0}, m.modifiers)
                    }
                    onReleased: {
                        if (moved) { tb.dragging = false; tb.finished("size") }
                        moved = false
                    }
                    onCanceled: {   // the system took the mouse: the size and place before the press (no step)
                        if (moved) {
                            tb.resizing({"cx": cx0, "cy": cy0, "w": tb.startW, "h": tb.startH, "hx": sizeHandle.hx,
                                         "hy": sizeHandle.hy, "cx0": cx0, "cy0": cy0}, 0)
                            tb.dragging = false
                            tb.cancelled()
                        }
                        moved = false
                    }
                }
            }
        }

        // The rotation handle: a short stem and a round knob above the top edge
        Rectangle { visible: tb.selected; width: 1; height: 16; color: Theme.markShown; x: box.width / 2; y: -16 }
        Rectangle {
            id: knob
            visible: tb.selected
            width: 12; height: 12; radius: 6
            x: box.width / 2 - 6; y: -28
            color: Theme.markShown
            border.width: 1
            border.color: Theme.markEdge
            Accessible.role: Accessible.Button
            Accessible.name: qsTr("Turn")
            MouseArea {
                anchors.fill: parent
                anchors.margins: -6             // the knob shows 12 px; it is grabbed over 24 x 24
                cursorShape: Qt.CrossCursor
                property point press
                property bool moved: false      // a real move (3 px), not a click
                onPressed: (m) => {
                    press = mapToItem(tb, m.x, m.y)
                    moved = false
                    tb.startAngle = tb.angle
                    tb.resizeStarted()
                }
                onPositionChanged: (m) => {
                    if (!pressed) return
                    const p = mapToItem(tb, m.x, m.y)
                    if (!moved) {
                        if (Math.abs(p.x - press.x) + Math.abs(p.y - press.y) < 3) return
                        moved = true
                        tb.dragging = true
                    }
                    let deg = Math.atan2(p.y - tb.cy, p.x - tb.cx) * 180 / Math.PI + 90
                    if (m.modifiers & Qt.ShiftModifier) deg = Math.round(deg / 15) * 15
                    deg = ((deg + 180) % 360 + 360) % 360 - 180
                    tb.turning(deg)
                }
                onReleased: {
                    if (moved) { tb.dragging = false; tb.finished("rotation") }
                    moved = false
                }
                onCanceled: {   // the system took the mouse: the turn before the press (no step)
                    if (moved) {
                        tb.turning(tb.startAngle)
                        tb.dragging = false
                        tb.cancelled()
                    }
                    moved = false
                }
                onDoubleClicked: tb.turnReset()
            }
        }
    }
    function focusBox() { box.forceActiveFocus() }
}
