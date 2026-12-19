import QtQuick
import "../theme"
import "../components"

// The caption text box on the picture: click it to select it, then drag to move, drag a square handle to resize
// (Wrap: the text wraps again; hold Alt for Scale: the text grows with the box), drag the round handle to turn it
// (Shift: 15 degree steps; double-click: straight again). It snaps to the centre lines, the safe areas and the edges
// (accent guides); hold Ctrl to move freely. Esc lets it go. Keyboard: Tab reaches it; arrows move it 1 px (Shift: 10),
// Alt + arrows resize it. Everything is stored as parts of the frame (engine/caption_box.py) and drawn on the video by
// the same renderer as the export; this item only shows the frame and the handles.
Item {
    id: boxLayer
    property real pw: 1                  // the picture on screen (CanvasView's stage)
    property real ph: 1
    readonly property real now: workspace.frameIndex / Math.max(1, workspace.fps)
    // (only while on screen and with captions: the layout runs on every frame; {} otherwise, so nothing is drawn)
    readonly property var info: visible && captionsCtl.hasCaptions ? captionsCtl.boxAt(now, captionsCtl.boxVersion) : ({})
    readonly property bool has: info.w !== undefined
    property bool selected: false
    readonly property bool own: info.own === true  // this caption has its own box: changes go there
    property bool showSafe: false        // View > Show safe areas
    property var activeGuides: []
    property bool dragging: false
    readonly property real zoom: pw / Math.max(1, info.frameW || 1)
    // Covers a redacted face: the point of the (turned) box nearest to each redacted face's centre is inside the
    // face's oval
    readonly property bool coversFace: {
        if (!has) return false
        const bx = info.x * pw, by = info.y * ph, bw = info.w * pw / 2, bh = info.h * ph / 2
        const a = (info.rotation || 0) * Math.PI / 180, cos = Math.cos(a), sin = Math.sin(a)
        const k = pw / Math.max(1, workspace.pictureWidth)
        for (const o of workspace.overlay) {
            if (!o.hidden) continue
            const ox = o.cx * k - bx, oy = o.cy * k - by
            // the face's centre in the box's own directions, the nearest point of the box, back to the picture
            const lx = Math.max(-bw, Math.min(bw, ox * cos + oy * sin))
            const ly = Math.max(-bh, Math.min(bh, -ox * sin + oy * cos))
            const px = lx * cos - ly * sin - ox, py = lx * sin + ly * cos - oy
            if ((px * px) / Math.pow(o.rx * k, 2) + (py * py) / Math.pow(o.ry * k, 2) <= 1) return true
        }
        return false
    }
    function apply(changes) { captionsCtl.setBox(changes, info.index, own) }
    function commit(what) { captionsCtl.commitBox(what) }
    function deselect() { selected = false; activeGuides = [] }
    function focusBox() { tbox.focusBox() }

    // ---------- the safe areas (View > Show safe areas, and while dragging) ----------
    Repeater {
        model: [0.05, 0.10]
        delegate: Rectangle {
            required property real modelData
            visible: boxLayer.showSafe || boxLayer.dragging
            x: boxLayer.pw * modelData; y: boxLayer.ph * modelData
            width: boxLayer.pw * (1 - 2 * modelData); height: boxLayer.ph * (1 - 2 * modelData)
            color: "transparent"
            border.width: 1
            border.color: Theme.fg(modelData < 0.08 ? 0.35 : 0.22)
        }
    }
    // ---------- the guides the box snapped to (accent) ----------
    Repeater {
        model: boxLayer.activeGuides
        delegate: Rectangle {
            required property var modelData
            color: Theme.markCovered
            x: modelData.axis === "x" ? modelData.at * boxLayer.pw - 0.5 : 0
            y: modelData.axis === "y" ? modelData.at * boxLayer.ph - 0.5 : 0
            width: modelData.axis === "x" ? 1 : boxLayer.pw
            height: modelData.axis === "y" ? 1 : boxLayer.ph
        }
    }

    // ---------- the box: the shared selection box (components/TransformBox.qml) ----------
    readonly property var whatNames: ({"move": qsTr("move"), "size": qsTr("size"), "rotation": qsTr("rotation")})
    TransformBox {
        id: tbox
        anchors.fill: parent
        visible: boxLayer.has
        cx: (boxLayer.info.x || 0) * boxLayer.pw
        cy: (boxLayer.info.y || 0) * boxLayer.ph
        bw: (boxLayer.info.w || 0) * boxLayer.pw
        bh: (boxLayer.info.h || 0) * boxLayer.ph
        angle: boxLayer.info.rotation || 0
        selected: boxLayer.selected
        shiftKeepsRatio: false   // captions: Shift is for 15 degree turns...
        altFromCentre: false     // ...and Alt makes the text grow with the box (Scale)
        frameColor: boxLayer.coversFace ? Theme.danger : Theme.markShown
        accessibleName: boxLayer.info.label || qsTr("Caption box")
        accessibleHelp: qsTr("Arrow keys move it. Alt and the arrow keys change its size.")
        property real sx
        property real sy
        property var from: ({})
        onDraggingChanged: boxLayer.dragging = dragging
        onPressedBody: { boxLayer.selected = true; tbox.focusBox(); sx = boxLayer.info.x; sy = boxLayer.info.y; from = Object.assign({}, boxLayer.info) }
        // The system took the mouse: the box goes back to how it was before the drag. Nothing is saved (no step).
        onCancelled: {
            boxLayer.activeGuides = []
            if (from.x === undefined) return
            boxLayer.apply({"x": from.x, "y": from.y, "w": from.w, "h": from.h, "rotation": from.rotation, "textScale": from.textScale})
        }
        onMoving: (dx, dy, mods) => {
            const s = captionsCtl.snapBox(sx + dx / boxLayer.pw, sy + dy / boxLayer.ph, boxLayer.info.w, boxLayer.info.h,
                                          boxLayer.zoom, mods & Qt.ControlModifier)
            boxLayer.activeGuides = s.guides
            boxLayer.apply({"x": s.x, "y": s.y})
        }
        onResizeStarted: from = Object.assign({}, boxLayer.info)
        onResizing: (r, mods) => {
            let w = r.w, h = r.h, cx = r.cx, cy = r.cy
            const ch = {}
            if (mods & Qt.AltModifier) {  // Scale: box and text grow together
                const k = r.hx ? w / startW : h / startH
                w = startW * k; h = startH * k
                const a = (boxLayer.info.rotation || 0) * Math.PI / 180
                const mx = r.hx * (w - startW) / 2, my = r.hy * (h - startH) / 2
                cx = r.cx0 + mx * Math.cos(a) - my * Math.sin(a)
                cy = r.cy0 + mx * Math.sin(a) + my * Math.cos(a)
                ch.textScale = from.textScale * k
                ch.fit = "scale"
                if (from.fixedHeight) ch.h = h / boxLayer.ph
            } else {
                ch.fit = "wrap"
                if (r.hy) ch.h = h / boxLayer.ph
            }
            ch.w = w / boxLayer.pw
            ch.x = cx / boxLayer.pw
            ch.y = cy / boxLayer.ph
            boxLayer.apply(ch)
        }
        onTurning: (deg) => boxLayer.apply({"rotation": deg})
        onTurnReset: { boxLayer.apply({"rotation": 0}); boxLayer.commit(qsTr("rotation")) }
        onFinished: (what) => { boxLayer.activeGuides = []; boxLayer.commit(boxLayer.whatNames[what] || what) }
        onKeyMove: (dx, dy) => {
            boxLayer.apply({"x": boxLayer.info.x + dx / boxLayer.info.frameW, "y": boxLayer.info.y + dy / boxLayer.info.frameH})
            boxLayer.commit(qsTr("move"))
        }
        onKeyResize: (dx, dy) => {  // 1% (Shift: 5%) of the frame
            const k = Math.max(Math.abs(dx), Math.abs(dy)) >= 10 ? 0.05 : 0.01
            const ch = {}
            if (dx) ch.w = boxLayer.info.w + Math.sign(dx) * k
            if (dy) ch.h = Math.max(0.04, boxLayer.info.h + Math.sign(dy) * k)
            boxLayer.apply(ch)
            boxLayer.commit(qsTr("size"))
        }
        onKeyTurn: (d) => { boxLayer.apply({"rotation": (boxLayer.info.rotation || 0) + d}); boxLayer.commit(qsTr("rotation")) }
        onEscapePressed: boxLayer.deselect()
    }

    // The size while dragging, and the warning when the box covers a redacted face
    Rectangle {
        visible: boxLayer.has && (boxLayer.dragging || boxLayer.coversFace) && boxLayer.selected
        x: Math.max(0, Math.min(boxLayer.pw - width, tbox.cx - width / 2))
        y: Math.min(boxLayer.ph - height, tbox.cy + tbox.bh / 2 + 12)
        width: sizeText.implicitWidth + 16
        height: 24
        radius: Theme.radius
        color: boxLayer.coversFace && !boxLayer.dragging ? Theme.danger : Theme.popup
        Txt {
            id: sizeText
            anchors.centerIn: parent
            numbers: true
            font.pixelSize: Theme.smallSize
            color: boxLayer.coversFace && !boxLayer.dragging ? Theme.textOnDanger : Theme.text
            text: boxLayer.coversFace && !boxLayer.dragging ? qsTr("Covers a redaction")
                : Math.round(boxLayer.info.w * boxLayer.info.frameW) + " × " + Math.round(boxLayer.info.h * boxLayer.info.frameH) + " px"
                  + (Math.abs(boxLayer.info.rotation) > 0.05 ? "  ·  " + Math.round(boxLayer.info.rotation) + "°" : "")
        }
    }
}
