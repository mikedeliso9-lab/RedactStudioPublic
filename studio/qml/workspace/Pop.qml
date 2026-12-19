import QtQuick
import QtQuick.Shapes
import QtQuick.Effects
import "../theme"

// The small "pop" when a redaction appears: the new (already hidden) patch and its red outline grow into place.
// The picture under it is already hidden, so nothing of the face can show during the pop.
Item {
    id: pop
    property real k: 1
    property Item source
    property Item stageItem
    property real cx: 0
    property real cy: 0
    property real rx: 1
    property real ry: 1
    property real angle: 0
    visible: false
    x: (cx - rx) * k
    y: (cy - ry) * k
    width: rx * 2 * k
    height: ry * 2 * k
    rotation: angle
    transformOrigin: Item.Center

    function play(ocx, ocy, orx, ory, oangle) {
        if (Motion.pop === 0) return
        cx = ocx; cy = ocy; rx = orx; ry = ory; angle = oangle
        visible = true
        anim.restart()
    }

    ShaderEffectSource {
        id: patch
        anchors.fill: parent
        sourceItem: pop.source
        sourceRect: pop.stageItem ? Qt.rect(pop.stageItem.x + pop.x, pop.stageItem.y + pop.y, pop.width, pop.height) : Qt.rect(0, 0, 0, 0)
        live: false
        visible: false
    }
    MultiEffect {
        anchors.fill: parent
        source: patch
        maskEnabled: true
        maskSource: popMask
    }
    Item {
        id: popMask
        anchors.fill: parent
        layer.enabled: true
        visible: false
        Shape {
            anchors.fill: parent
            ShapePath {
                fillColor: "white"
                strokeColor: "transparent"
                PathAngleArc { centerX: pop.width / 2; centerY: pop.height / 2; radiusX: pop.width / 2; radiusY: pop.height / 2; startAngle: 0; sweepAngle: 360 }
            }
        }
    }
    Shape {
        anchors.fill: parent
        ShapePath {
            strokeColor: Theme.markCovered
            strokeWidth: 2.25
            fillColor: "transparent"
            PathAngleArc { centerX: pop.width / 2; centerY: pop.height / 2; radiusX: pop.width / 2; radiusY: pop.height / 2; startAngle: 0; sweepAngle: 360 }
        }
    }
    SequentialAnimation {
        id: anim
        ScriptAction { script: patch.scheduleUpdate() }
        ParallelAnimation {
            NumberAnimation { target: pop; property: "scale"; from: Motion.popFrom; to: 1; duration: Motion.pop; easing.type: Motion.easePop; easing.overshoot: Motion.popOvershoot }
        }
        ScriptAction { script: pop.visible = false }
    }
}
