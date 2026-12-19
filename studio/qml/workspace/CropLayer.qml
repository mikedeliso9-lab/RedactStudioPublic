import QtQuick
import QtQuick.Shapes
import "../theme"
import "../components"

// The crop (engine/crop.py) on the picture while editing: what is outside the box is darkened (the export and
// Preview show only the box), and with the Crop tool the box itself is in the shared selection box
// (components/TransformBox.qml): drag to move, the squares resize (a fixed shape keeps its proportions), the round
// handle turns it (straightens the picture; Shift: 15 degrees). It never leaves the picture (workspace.setCrop keeps
// it inside). One History step per drag (workspace.commitCrop). Values are parts of the picture.
Item {
    id: cropLayer
    property real pw: 1                       // the picture on screen (CanvasView's stage)
    property real ph: 1
    property real picW: 1                     // the picture in pixels
    property real picH: 1
    property bool editing: false              // the Crop tool is chosen
    readonly property var c: workspace.crop
    readonly property bool shown: c.set === true || editing
    readonly property var whatNames: ({"move": qsTr("move"), "size": qsTr("size"), "rotation": qsTr("rotation")})
    property real sx
    property real sy

    // Outside the box: darkened (one shape with a hole, so a turned box works too)
    Shape {
        anchors.fill: parent
        visible: cropLayer.shown
        ShapePath {
            fillRule: ShapePath.OddEvenFill
            strokeWidth: -1
            fillColor: Qt.rgba(0, 0, 0, cropLayer.editing ? 0.6 : 0.72)
            startX: 0; startY: 0
            PathLine { x: cropLayer.pw; y: 0 }
            PathLine { x: cropLayer.pw; y: cropLayer.ph }
            PathLine { x: 0; y: cropLayer.ph }
            PathLine { x: 0; y: 0 }
            PathMove { x: cropLayer.corner(0).x; y: cropLayer.corner(0).y }
            PathLine { x: cropLayer.corner(1).x; y: cropLayer.corner(1).y }
            PathLine { x: cropLayer.corner(2).x; y: cropLayer.corner(2).y }
            PathLine { x: cropLayer.corner(3).x; y: cropLayer.corner(3).y }
            PathLine { x: cropLayer.corner(0).x; y: cropLayer.corner(0).y }
        }
    }
    function corner(i) {
        const a = (c.rotation || 0) * Math.PI / 180
        const hw = (c.w || 1) * pw / 2, hh = (c.h || 1) * ph / 2
        const d = [[-hw, -hh], [hw, -hh], [hw, hh], [-hw, hh]][i]
        return Qt.point((c.x || 0.5) * pw + d[0] * Math.cos(a) - d[1] * Math.sin(a),
                        (c.y || 0.5) * ph + d[0] * Math.sin(a) + d[1] * Math.cos(a))
    }

    TransformBox {
        id: box
        objectName: "cropBox"
        anchors.fill: parent
        visible: cropLayer.editing
        cx: (cropLayer.c.x || 0.5) * cropLayer.pw
        cy: (cropLayer.c.y || 0.5) * cropLayer.ph
        bw: (cropLayer.c.w || 1) * cropLayer.pw
        bh: (cropLayer.c.h || 1) * cropLayer.ph
        angle: cropLayer.c.rotation || 0
        selected: true
        shiftKeepsRatio: true
        accessibleName: qsTr("Crop box, %1 by %2 pixels").arg(cropLayer.c.outW || 0).arg(cropLayer.c.outH || 0)
        accessibleHelp: studio.keyWords(qsTr("Arrow keys move it. Alt and the arrow keys change its size. Ctrl and the arrow keys turn it."))
        // Thirds, to place what matters
        Repeater {
            model: 4
            delegate: Rectangle {
                required property int index
                readonly property bool across: index < 2
                x: across ? 0 : (index - 1) * box.bw / 3
                y: across ? (index + 1) * box.bh / 3 : 0
                width: across ? box.bw : 1
                height: across ? 1 : box.bh
                color: Theme.fg(0.35)
            }
        }
        onPressedBody: { cropLayer.sx = cropLayer.c.x; cropLayer.sy = cropLayer.c.y; box.focusBox() }
        onMoving: (dx, dy, mods) => workspace.setCrop({"x": cropLayer.sx + dx / cropLayer.pw, "y": cropLayer.sy + dy / cropLayer.ph})
        onResizing: (r, mods) => workspace.setCrop({"x": r.cx / cropLayer.pw, "y": r.cy / cropLayer.ph,
                                                    "w": r.w / cropLayer.pw, "h": r.h / cropLayer.ph})
        onTurning: (deg) => workspace.setCrop({"rotation": deg})
        onTurnReset: { workspace.setCrop({"rotation": 0}); workspace.commitCrop(qsTr("rotation")) }
        onFinished: (what) => workspace.commitCrop(cropLayer.whatNames[what] || what)
        onCancelled: workspace.cancelCrop()   // the system took the mouse: back to before the drag (no step)
        onKeyMove: (dx, dy) => {
            workspace.setCrop({"x": cropLayer.c.x + dx / cropLayer.picW, "y": cropLayer.c.y + dy / cropLayer.picH})
            workspace.commitCrop(qsTr("move"))
        }
        onKeyResize: (dx, dy) => {
            workspace.setCrop({"w": cropLayer.c.w + dx / cropLayer.picW, "h": cropLayer.c.h + dy / cropLayer.picH})
            workspace.commitCrop(qsTr("size"))
        }
        onKeyTurn: (d) => { workspace.setCrop({"rotation": (cropLayer.c.rotation || 0) + d}); workspace.commitCrop(qsTr("rotation")) }
    }
}
