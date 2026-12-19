import QtQuick
import QtQuick.Shapes
import "../theme"
import "../components"

// The areas drawn by hand (Add area) on the picture, each in the shared selection box (components/TransformBox.qml).
// Their shape is drawn in accent exactly where it is redacted (an oval fills its box; a rectangle is its box, with
// rounded corners if set). Select tool: a click selects an area (one over a face first; clicking it again goes to the
// face). Drag to move (snaps to the picture's centre and edges and to the other areas, accent guides; Ctrl: free), the
// squares resize (Shift keeps the proportions, Alt from the centre), the round handle turns (Shift: 15 degrees,
// double-click: straight). Keys: arrows move 1 px (Shift 10), Alt + arrows resize, Ctrl + arrows turn, O oval,
// R rectangle, Delete / Backspace remove, S splits (videos), Esc lets go. Values are parts of the picture
// (engine/areas.py); every change made here is one History step (workspace.commitArea).
Item {
    id: areaLayer
    property real pw: 1                       // the picture on screen (CanvasView's stage)
    property real ph: 1
    property real picW: 1                     // the picture in pixels
    property real picH: 1
    property var faceAt: function (x, y) { return null }   // (CanvasView) the face oval at this picture point
    property var activeGuides: []
    readonly property int sel: workspace.selectedArea
    signal faceClicked(real px, real py)       // a click on the selected area that goes on to the face under it
    readonly property var whatNames: ({"move": qsTr("move"), "size": qsTr("size"), "rotation": qsTr("rotation")})

    function select(id) { workspace.selectedArea = id }
    function focusSelected() {
        for (let i = 0; i < areas.count; i++) {
            const item = areas.itemAt(i)
            if (item && item.areaId === sel) { item.focusBox(); return }
        }
    }
    property int lastSel: -1
    Connections {
        target: workspace
        function onAreasChanged() {
            if (areaLayer.sel !== areaLayer.lastSel) {
                areaLayer.lastSel = areaLayer.sel
                if (areaLayer.sel >= 0) Qt.callLater(areaLayer.focusSelected)  // a new or chosen area takes the keys
            }
        }
    }

    // The guides the area snapped to (accent)
    Repeater {
        model: areaLayer.activeGuides
        delegate: Rectangle {
            required property var modelData
            color: Theme.markCovered
            x: modelData.axis === "x" ? modelData.at * areaLayer.pw - 0.5 : 0
            y: modelData.axis === "y" ? modelData.at * areaLayer.ph - 0.5 : 0
            width: modelData.axis === "x" ? 1 : areaLayer.pw
            height: modelData.axis === "y" ? 1 : areaLayer.ph
        }
    }

    Repeater {
        id: areas
        // A count, not the list: the boxes stay (and keep the mouse and the keys) while their values change
        model: workspace.areaList.length
        delegate: TransformBox {
            id: ab
            required property int index
            readonly property var modelData: workspace.areaList[index] || ({"id": -1, "x": 0, "y": 0, "w": 0, "h": 0, "rotation": 0, "active": false,
                                                                            "shape": "oval", "corner": 0, "description": ""})
            readonly property int areaId: modelData.id
            anchors.fill: parent
            visible: modelData.active
            cx: modelData.x * areaLayer.pw
            cy: modelData.y * areaLayer.ph
            bw: modelData.w * areaLayer.pw
            bh: modelData.h * areaLayer.ph
            angle: modelData.rotation
            selected: areaLayer.sel === modelData.id
            accessibleName: modelData.description
            accessibleHelp: studio.keyWords(qsTr("Arrow keys move it. Alt and the arrow keys change its size. Ctrl and the arrow keys turn it. O makes it an oval, R a rectangle. Delete removes it."))
            property real sx
            property real sy
            property var before: ({})       // the area as it was when the press (or turn / resize) started

            // The shape, exactly where it is redacted
            Shape {
                anchors.fill: parent
                visible: ab.modelData.shape === "oval"
                ShapePath {
                    strokeColor: Theme.markCovered
                    strokeWidth: 1.5
                    fillColor: "transparent"
                    PathAngleArc { centerX: ab.bw / 2; centerY: ab.bh / 2; radiusX: ab.bw / 2; radiusY: ab.bh / 2; startAngle: 0; sweepAngle: 360 }
                }
            }
            Rectangle {
                anchors.fill: parent
                visible: ab.modelData.shape === "rect"
                radius: ab.modelData.corner * Math.min(ab.bw, ab.bh)
                color: "transparent"
                border.width: 1.5
                border.color: Theme.markCovered
            }

            onPressedBody: (m) => {
                if (areaLayer.sel === areaId) {
                    // The area is chosen already: a click over a face goes on to the face (then the face is chosen)
                    const p = ab.boxItem.mapToItem(areaLayer, m.x, m.y)
                    const px = p.x / areaLayer.pw * areaLayer.picW, py = p.y / areaLayer.ph * areaLayer.picH
                    if (areaLayer.faceAt(px, py)) { areaLayer.select(-1); areaLayer.faceClicked(px, py); return }
                }
                areaLayer.select(areaId)
                ab.focusBox()
                sx = modelData.x; sy = modelData.y
                before = Object.assign({}, modelData)
            }
            onResizeStarted: before = Object.assign({}, modelData)   // (a size or a turn starts)
            onDraggingChanged: if (!dragging) areaLayer.activeGuides = []
            // The system took the mouse: the area goes back to how it was before the drag. Nothing is saved (no step).
            onCancelled: {
                areaLayer.activeGuides = []
                if (before.x === undefined) return
                workspace.setArea(areaId, {"x": before.x, "y": before.y, "w": before.w, "h": before.h, "rotation": before.rotation})
            }
            onMoving: (dx, dy, mods) => {
                const s = workspace.snapArea(areaId, sx + dx / areaLayer.pw, sy + dy / areaLayer.ph, modelData.w, modelData.h,
                                             (mods & Qt.ControlModifier) !== 0)
                areaLayer.activeGuides = s.guides
                workspace.setArea(areaId, {"x": s.x, "y": s.y})
            }
            onResizing: (r, mods) => workspace.setArea(areaId, {"x": r.cx / areaLayer.pw, "y": r.cy / areaLayer.ph,
                                                                "w": r.w / areaLayer.pw, "h": r.h / areaLayer.ph})
            onTurning: (deg) => workspace.setArea(areaId, {"rotation": deg})
            onTurnReset: { workspace.setArea(areaId, {"rotation": 0}); workspace.commitArea(areaId, qsTr("rotation")) }
            onFinished: (what) => workspace.commitArea(areaId, areaLayer.whatNames[what] || what)
            // Keys: picture pixels (1, Shift: 10); turning 1 degree (Shift: 15)
            onKeyMove: (dx, dy) => {
                workspace.setArea(areaId, {"x": modelData.x + dx / areaLayer.picW, "y": modelData.y + dy / areaLayer.picH})
                workspace.commitArea(areaId, qsTr("move"))
            }
            onKeyResize: (dx, dy) => {
                workspace.setArea(areaId, {"w": Math.max(8 / areaLayer.picW, modelData.w + dx / areaLayer.picW),
                                           "h": Math.max(8 / areaLayer.picH, modelData.h + dy / areaLayer.picH)})
                workspace.commitArea(areaId, qsTr("size"))
            }
            onKeyTurn: (d) => { workspace.setArea(areaId, {"rotation": modelData.rotation + d}); workspace.commitArea(areaId, qsTr("rotation")) }
            onKeyOther: (e) => {
                if (e.modifiers & (Qt.ControlModifier | Qt.AltModifier)) return
                if (e.key === Qt.Key_O) { workspace.setArea(areaId, {"shape": "oval"}); workspace.commitArea(areaId, qsTr("shape")); e.accepted = true }
                else if (e.key === Qt.Key_R) { workspace.setArea(areaId, {"shape": "rect"}); workspace.commitArea(areaId, qsTr("shape")); e.accepted = true }
                else if (e.key === Qt.Key_Delete || e.key === Qt.Key_Backspace) { workspace.deleteArea(areaId); e.accepted = true }
                else if (e.key === Qt.Key_S && workspace.isVideo) { workspace.splitArea(areaId); e.accepted = true }
            }
            onEscapePressed: areaLayer.select(-1)
            overrideKeys: [Qt.Key_O, Qt.Key_R, Qt.Key_S, Qt.Key_Delete, Qt.Key_Backspace]
        }
    }
}
