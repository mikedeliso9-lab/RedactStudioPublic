import QtQuick
import QtQuick.Shapes
import "../theme"

// A face being covered: a soft oval grows from the middle of the face to its edge (about 0.4 s), then the cover pops
// in (Pop.qml). Never played when the system's animations are off.
Item {
    id: sweep
    property real k: 1
    property var o: ({ cx: 0, cy: 0, rx: 1, ry: 1, angle: 0 })
    visible: false
    x: (o.cx - o.rx) * k
    y: (o.cy - o.ry) * k
    width: o.rx * 2 * k
    height: o.ry * 2 * k
    rotation: o.angle
    transformOrigin: Item.Center

    function play(oval) {
        if (Motion.sweep === 0) return
        o = oval
        visible = true
        grow.restart()
        done.restart()
    }
    function hide() { done.stop(); grow.stop(); visible = false }

    Shape {
        id: blob
        anchors.fill: parent
        transformOrigin: Item.Center
        scale: 0.2
        opacity: 0.0
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            fillColor: Theme.markCovered
            strokeColor: "transparent"
            PathAngleArc { centerX: sweep.width / 2; centerY: sweep.height / 2; radiusX: sweep.width / 2; radiusY: sweep.height / 2; startAngle: 0; sweepAngle: 360 }
        }
    }
    ParallelAnimation {
        id: grow
        NumberAnimation { target: blob; property: "scale"; from: 0.2; to: 1.0; duration: Motion.sweep; easing.type: Motion.ease }
        SequentialAnimation {
            NumberAnimation { target: blob; property: "opacity"; from: 0.0; to: 0.6; duration: Motion.sweep * 0.4; easing.type: Motion.ease }
            NumberAnimation { target: blob; property: "opacity"; to: 0.35; duration: Motion.sweep * 0.6; easing.type: Motion.ease }
        }
    }

    Timer { id: done; interval: Motion.sweep + 400; onTriggered: sweep.visible = false }   // at the latest
}
